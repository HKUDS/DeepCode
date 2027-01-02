"""Three-valued permission engine for tool calls.

Mechanism, not policy: this module *decides* allow / ask / deny for a tool
invocation. It never prompts, executes, or talks to a model — callers wire
the decision into the kernel (see ``AgentRunSpec.permission_checker``) and
turn ``ASK`` into whatever their surface needs (auto-deny in headless runs,
a real prompt in interactive ones).

Design distilled from the reference harnesses (see
docs/P1_SECURITY_BASE.md), adapted rather than copied:

* **Central sensitive-path protection** (OpenHarness): credential stores
  (``.ssh``, ``.aws/credentials``, ``.env`` …) are blocked ahead of rules in
  legacy, Ask, and Read-only profiles. The explicit Full Access preset disables
  this boundary together with the command sandbox, matching its honest
  unrestricted-filesystem promise.
* **Two-dimensional wildcard rules, last-match-wins** (opencode): a rule
  matches on both the permission name (usually the tool name) and an
  argument pattern (e.g. the bash command string or the target path), so
  ``{"bash": {"git push *": "ask", "*": "allow"}}`` is expressible. Later
  rules override earlier ones for each command or path. A call touching
  several commands or paths keeps the strictest decision.
* **Three modes**: ``default`` (mutating tools ask), ``plan`` (mutating
  tools denied — read-only exploration), ``full_auto`` (rules only, no
  implicit ask; used by non-interactive workflows).

Evaluation precedence (first decisive wins):
  1. sensitive-path protection          → DENY   (when enabled)
  2. canonical Read only upper bound    → DENY   (mutating tools)
  3. the user's own settings file       → DENY   (mutating tools, every
     preset: the file holds the rules below)
  4. explicit rule match (last-wins per command/path) → its action. A
     project's rules are matched apart from the user's, and the stricter of
     the two results applies.
  5. an optional site command policy, for shell tools: ``forbid`` → DENY,
     ``prompt`` → ASK where the steps above did not already ask or deny
  6. mode default for unmatched commands/paths; where that default is
     ``allow``, an optional risk evaluator may raise it to ``ask`` (never
     the other way)
"""

from __future__ import annotations

import fnmatch
import os
import re
import shlex
import sys
import time
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote, urlparse

from core.domain.execution_security import (
    ApprovalPolicy,
    ExecutionPermissionRuleSnapshot,
    ExecutionPermissionRuleSource,
    normalize_permission_rules,
)
from core.harness.exec_policy import FORBID, PROMPT
from core.harness.risk_evaluator import RiskEvaluator


# What a site command policy decides for the argv words of one simple
# command: ``(FORBID, reason)``, ``(PROMPT, reason)`` or ``None`` (see
# :func:`core.harness.exec_policy.words_decision`).
CommandPolicy = Callable[[Sequence[str]], "tuple[str, str] | None"]


class PermissionDecision(str, Enum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


class PermissionMode(str, Enum):
    DEFAULT = "default"
    PLAN = "plan"
    FULL_AUTO = "full_auto"


# Credential / secret locations protected by every profile except the explicit
# Full Access preset. Rules cannot override this boundary while it is enabled.
# Patterns are matched against normalized absolute
# paths with fnmatch (``*`` spans path separators here, which is what we want:
# ``*/.ssh/*`` should catch any depth). Kept deliberately small and auditable.
# A credential directory is listed by itself too, since a search given the
# directory reads everything in it.
SENSITIVE_PATH_PATTERNS: tuple[str, ...] = (
    "/.vol/*",  # macOS: a file by its number, which hides its name
    "*/.ssh",
    "*/.ssh/*",
    "*/.aws",
    "*/.aws/*",
    "*/.config/gcloud",
    "*/.config/gcloud/*",
    "*/.azure",
    "*/.azure/*",
    "*/.gnupg",
    "*/.gnupg/*",
    "*/.docker/config.json",
    "*/.kube/config",
    "*/.netrc",
    "*/.npmrc",
    "*/.pypirc",
    "*/.git-credentials",
    "*/.deepcode/credentials*",
    "*/.deepcode/auth",  # MCP sign-ins and keys
    "*/.deepcode/auth/*",
    "*.sqlite3.service",  # the local service's access token
    "*.sqlite3.service/*",
    "*/deepcode_config.json",
    "*/deepcode_config.json.bak*",
    "*/secrets.json",
    "*/.env",
    "*/.env.*",
    "*.pem",
    "*.key",
    "*id_rsa*",
    "*id_ed25519*",
)

# The stores above that sit at fixed places in the home directory. The OS
# sandbox cannot match patterns, so bash and code mode are kept out of these
# paths instead. Name patterns (.env, *.pem, *.key …) stay with the tools:
# builds read files like those (certifi's cacert.pem, a project's .env). So
# does ~/.npmrc, which also says which registry npm installs from.
_SENSITIVE_HOME_PATHS: tuple[str, ...] = (
    ".ssh",
    ".aws",
    ".config/gcloud",
    ".azure",
    ".gnupg",
    ".docker/config.json",
    ".kube/config",
    ".netrc",
    ".pypirc",
    ".git-credentials",
)
# What in ~/.ssh is not secret and lets ssh reach a host through an agent
# (SSH_AUTH_SOCK): its config, the host keys it trusts and public keys. Every
# other file there, private keys whatever their name, stays out of reach.
_SSH_PUBLIC_FILES = ("config", "config.d/*", "known_hosts*", "*.pub")

# Argument keys whose value a permission rule pattern is matched against.
_PATH_ARG_KEYS = ("file_path", "path", "root", "workspace_path", "target", "filename")
# For the protected-path check an argument names a path when its key says so,
# at any depth: MCP tools spell paths many ways (paths, source, destination,
# output_dir ...). Values under other keys (content, pattern, query ...) are
# left alone; text that merely mentions .env is not a path.
_PATH_KEY = re.compile(
    r"path|file|dir|folder|root|source|src|dest|dst|target|location|cwd",
    re.IGNORECASE,
)
_PATCH_PATH_PREFIXES = (
    "*** Add File: ",
    "*** Update File: ",
    "*** Delete File: ",
    "*** Move to: ",
)

# Tool names that read state, or are otherwise side-effect-free w.r.t. the
# workspace and security posture; safe to auto-allow in default mode and never
# blocked by plan mode. Bare names + common MCP suffixes are matched.
_READ_ONLY_TOOLS = frozenset(
    {
        "read_file",
        "read_multiple_files",
        "read_code_mem",
        "get_file_structure",
        "search_code",
        "search_code_references",
        "get_indexes_overview",
        "get_operation_history",
        "grep",
        "glob",
        "ls",
        "list_dir",
        "web_fetch",
        "update_plan",  # self-maintained TODO plan — pure session state
    }
)


@dataclass(frozen=True)
class PermissionRule:
    """A single ``(permission, pattern) -> action`` rule.

    ``permission`` matches the tool name; ``pattern`` matches the argument
    string (command line or path). Both use fnmatch; ``*`` matches anything.
    """

    permission: str
    pattern: str
    action: PermissionDecision
    # A rule from the project's settings file. It is read apart from the
    # user's rules and can only make their decision stricter (see
    # ``PermissionEngine._evaluate``).
    from_project: bool = False

    def matches(self, tool_name: str, argument: str) -> bool:
        return fnmatch.fnmatch(tool_name, self.permission) and fnmatch.fnmatch(
            argument, self.pattern
        )


# A ``file:`` URL holds no raw whitespace (a space is written ``%20``), which
# tells it apart from text that merely starts with "file:".
_FILE_URL = re.compile(r"file:\S*", re.IGNORECASE)


def _strip_file_scheme(raw: str) -> str:
    """Return the filesystem path a ``file:`` URL denotes; other strings pass through.

    A tool argument carrying a ``file:`` URL (``url="file:///home/u/.ssh/id_rsa"``,
    the shape browser- and fetch-style MCP tools accept) would otherwise
    resolve as a cwd-relative literal and miss every credential pattern.
    Decoding mirrors what the consuming tool does before it opens the file, so
    ``%69d_rsa`` cannot smuggle ``id_rsa`` past the probe either. A non-local
    netloc stays a UNC-style ``//host/path``.
    """
    url = raw.strip()
    if _FILE_URL.fullmatch(url) is None:
        return raw
    try:
        parts = urlparse(url)
    except ValueError:
        return raw
    path = unquote(parts.path or "")
    if parts.netloc and parts.netloc.lower() not in ("localhost", "127.0.0.1", "::1"):
        path = f"//{parts.netloc}{path}"
    if re.match(r"^/[A-Za-z]:", path):
        # Windows drive form: file:///C:/x -> /C:/x -> C:/x.
        path = path[1:]
    return path or raw


# What macOS lets stand before a path without changing the file it names: the
# data volume's own place, and prefixes about following links.
_MAC_PREFIXES = re.compile(
    r"^(?:/(?=/)|(?:/System/Volumes/Data|/\.nofollow|/\.resolve/\d+)(?=/))+",
    re.IGNORECASE,
)


def _plain_path(path: str) -> str:
    """The absolute ``path`` in one spelling, so that two can be compared."""
    if sys.platform != "darwin":
        return path
    return unicodedata.normalize("NFC", _MAC_PREFIXES.sub("", path))


def _any_case(path: str) -> str:
    """``path`` as Unicode compares it where case does not count."""
    decomposed = unicodedata.normalize("NFD", path)
    return unicodedata.normalize("NFC", decomposed.casefold())


def _opened_paths(raw: str, cwd: str | None) -> tuple[set[str], set[str]]:
    """Every absolute path a tool may open for ``raw``: as written, and real.

    Tools differ in what one spelling means. Some take ``..`` out before they
    follow a link and some after; some read a ``file:`` URL and some take it for
    a path through a folder of that name. A project can hold both the link and
    the folder, so a protected place counts as reached when any reading does.
    """
    try:
        base = cwd or os.getcwd()
        readings = {_strip_file_scheme(raw)}
        if os.path.lexists(os.path.join(base, raw.partition("/")[0])):
            readings.add(raw)
        written: set[str] = set()
        real: set[str] = set()
        for reading in readings:
            joined = os.path.join(base, os.path.expanduser(reading))
            tidy = os.path.abspath(joined)
            written.add(_plain_path(tidy))
            real |= {_plain_path(os.path.realpath(path)) for path in {tidy, joined}}
        return written, real
    except (OSError, ValueError):
        return {raw}, {raw}


def _path_rule_matches(
    pattern: str, raw: str, cwd: str | None, *, any_case: bool = False
) -> bool:
    """Compare relative rules below cwd, without matching cwd's own name.

    ``any_case`` is for a rule that forbids or asks: on macOS ``Private`` opens
    ``private`` too.
    """
    # As written first: without case, "?" need not fit a letter, nor "[A-Z]".
    keys = (str, _any_case) if any_case and sys.platform == "darwin" else (str,)
    try:
        expanded = os.path.expanduser(_strip_file_scheme(pattern))
        written, real = _opened_paths(raw, cwd)
        if os.path.isabs(expanded):
            rules = set().union(*_opened_paths(pattern, cwd))
            return any(
                fnmatch.fnmatch(key(path), key(rule))
                for key in keys
                for path in written | real
                for rule in rules
            )
        expanded = _plain_path(expanded)
        base = _plain_path(os.path.abspath(cwd or os.getcwd()))
        real_base = _plain_path(os.path.realpath(base))
        real_rule = _plain_path(os.path.realpath(os.path.join(base, expanded)))
        for key in keys:
            relative_paths = {
                os.path.relpath(key(path), key(start))
                for paths, start in ((written, base), (real, real_base))
                for path in paths
            }
            rules = {
                key(os.path.normpath(expanded)),
                os.path.relpath(key(real_rule), key(real_base)),
            }
            # A lexical spelling and a resolved alias may each match a relative
            # rule. Neither includes an unrelated directory in the cwd prefix.
            if any(
                fnmatch.fnmatch(path, rule) for path in relative_paths for rule in rules
            ):
                return True
        return False
    except (OSError, ValueError):
        return fnmatch.fnmatch(raw, pattern)


def is_sensitive_path(raw: str, cwd: str | None = None) -> bool:
    """Whether ``raw`` names a protected credential location.

    The path is checked as written and with symlinks resolved, so a link in
    the workspace cannot reach ``~/.ssh/id_rsa`` (see :func:`_opened_paths`),
    and without regard to case, since the default macOS and Windows
    filesystems ignore it.

    Windows also drops trailing dots and spaces from path components at open
    time while ``os.path.normpath`` keeps them (the literal name ``.env.``
    opens ``.env`` yet a literal compare misses), so a stripped variant is
    checked too. The strip is only a match probe — the reported path stays
    as written.
    """
    written, real = _opened_paths(raw, cwd)
    if any(_names_sensitive_path(path) for path in written | real):
        return True
    # A store may itself be a link, as dotfile managers make them, and a link in
    # the workspace that leads to it names neither. Looked up every 2 seconds.
    stores = _store_targets(int(time.monotonic() // 2), str(Path.home()))
    return any(_store_key(path).startswith(stores) for path in real)


def _store_key(path: str) -> str:
    return _any_case(path.replace(os.sep, "/")) + "/"


@lru_cache(maxsize=4)
def _store_targets(_moment: int, _home: str) -> tuple[str, ...]:
    """Where the credential stores of this machine really are."""
    return tuple(
        _store_key(_plain_path(os.path.realpath(store)))
        for store in sensitive_locations()
    )


def _names_sensitive_path(path: str) -> bool:
    """Whether the absolute ``path``, as given, matches a protected pattern.

    Case is ignored, and a variant with trailing dots and spaces stripped from
    each component is tried too (see :func:`is_sensitive_path`). DeepCode's own
    folder is known by any name: ``$DEEPCODE_HOME`` may give it another.
    """
    from core.config import deepcode_home  # lazy: core.config is heavy

    probe = _any_case(path.replace(os.sep, "/"))
    own = _any_case(_plain_path(str(deepcode_home())).replace(os.sep, "/")) + "/"
    if probe.startswith(own):
        probe = "/.deepcode/" + probe.removeprefix(own)
    # Keep "." and ".." components intact (rstrip would blank them).
    for variant in {probe, "/".join(p.rstrip(" .") or p for p in probe.split("/"))}:
        name = variant.rsplit("/", 1)[-1]
        for pattern in SENSITIVE_PATH_PATTERNS:
            if fnmatch.fnmatchcase(variant, pattern) or fnmatch.fnmatchcase(
                name, pattern
            ):
                return True
    return False


# The files ``core.harness.hooks.discovery`` reads handlers from: the
# user-level and workspace-level ``hooks.json``, plus the workspace
# ``.claude/settings.json``. They are not secrets — reads stay free — but a
# written-in handler runs commands in a later session, so a file-tool write
# to one of them is surfaced for confirmation (see
# ``PermissionEngine._evaluate``).
_HOOK_CONFIG_SUFFIXES = ("/.deepcode/hooks.json", "/.claude/settings.json")


def is_hook_config_path(raw: str, cwd: str | None = None) -> bool:
    """Whether ``raw`` names one of the hook-discovery files.

    Matched by suffix on the normalized, casefolded path, with symlinks
    resolved and the same trailing-dot/space probe as
    :func:`is_sensitive_path` (Windows drops those at open time, so
    ``.claude/settings.json.`` still names the real file).
    """
    written, real = _opened_paths(raw, cwd)
    for candidate in written | real:
        probe = candidate.replace(os.sep, "/").casefold()
        probes = {probe, "/".join(p.rstrip(" .") or p for p in probe.split("/"))}
        if any(p.endswith(_HOOK_CONFIG_SUFFIXES) for p in probes):
            return True
    return False


# No path a system call accepts is this long once ``.`` and ``..`` are taken
# out of it. A longer string under a path-like key is text (a notebook cell,
# a file's content), and walking it would cost a file lookup per ``/``.
_PATH_MAX_CHARS = 8_192


def is_user_settings_path(raw: str, cwd: str | None = None) -> bool:
    """Whether ``raw`` names the user's own DeepCode settings file.

    The file holds the user's permission rules and default access, so a tool
    that could rewrite it could undo them for the next session.

    The answer goes by the file, not by how its path is spelled: two paths
    name one file when they lead to the same place on disk (through a link,
    another mount point of the volume, another case or Unicode form of a
    name), whether or not the file or its directory exists yet. A path inside
    the settings path counts too: while the file is absent, a folder made
    there would keep it from ever being written. ``raw`` is read both ways a
    tool may read it: as a path, and as a ``file:`` URL.
    """
    from core.config import home_config_path  # lazy: core.config is heavy

    try:
        settings_path = os.path.normpath(str(home_config_path()))
        # The path itself, and what it leads to when it is a link whose
        # target is not there yet.
        settings = {
            _file_identity(settings_path),
            _file_identity(os.path.realpath(settings_path)),
        }
        inside = tuple(
            {
                _file_name_key(spelling) + "/"
                for spelling in (settings_path, os.path.realpath(settings_path))
            }
        )
    except (OSError, ValueError, RuntimeError):
        return False
    for reading in {raw, _strip_file_scheme(raw)}:
        try:
            expanded = os.path.expanduser(reading)
            if os.path.isabs(expanded):
                joined = expanded
            else:
                # Only a relative path needs the working directory; without
                # one it cannot be placed, and an absolute path still can.
                joined = os.path.join(cwd or os.getcwd(), expanded)
            tidy = os.path.normpath(joined)
            if len(tidy) > _PATH_MAX_CHARS:
                continue
            # As the kernel resolves it, as a tool that tidies it first would,
            # and with links followed even when their target is not there yet.
            for spelling in {joined, tidy, os.path.realpath(joined)}:
                if _file_identity(spelling) in settings or _file_name_key(
                    spelling
                ).startswith(inside):
                    return True
        except (OSError, ValueError):
            continue
    return False


def _file_identity(path: str) -> tuple[object, ...]:
    """Something equal for two paths exactly when they name one file.

    The nearest part of the path that exists is known by its device and
    inode, which no spelling changes; the names after it, of a file or
    folders not there yet, are compared as the common filesystems compare
    names. Where a filesystem does not give its files inode numbers, the
    spelling of the whole path is all there is to go by.
    """
    missing: list[str] = []
    current = path
    while True:
        try:
            found = os.stat(current)
        except (OSError, ValueError):
            parent, name = os.path.split(current)
            if not name or parent == current:
                # Nothing of it exists, or it cannot be asked: its spelling.
                return ("unresolved", _file_name_key(path))
            missing.append(_file_name_key(name))
            current = parent
            continue
        if not found.st_ino:
            return ("unresolved", _file_name_key(os.path.realpath(path)))
        return (found.st_dev, found.st_ino, *reversed(missing))


def _file_name_key(name: str) -> str:
    """A name as the common filesystems compare it: without regard to case or
    Unicode form, without the trailing dots and spaces Windows drops, and on
    Windows without a stream suffix (``name::$DATA``)."""
    folded = unicodedata.normalize("NFC", name.replace(os.sep, "/")).casefold()
    if os.name == "nt":
        folded = "/".join(part.split(":", 1)[0] or part for part in folded.split("/"))
    return "/".join(part.rstrip(" .") or part for part in folded.split("/"))


def sensitive_locations() -> tuple[str, ...]:
    """The credential stores on this machine a sandboxed command may not read."""
    from core.config import deepcode_home  # lazy: core.config is heavy

    home = Path.home()
    deepcode = deepcode_home()
    return (
        *(str(home / name) for name in _SENSITIVE_HOME_PATHS),
        str(deepcode / "credentials.json"),
        str(deepcode / "deepcode_config.json"),
        *map(str, deepcode.glob("credentials.json.bak*")),
        *map(str, deepcode.glob("deepcode_config.json.bak*")),
        str(deepcode / "auth"),
        str(deepcode / "state" / "deepcode.sqlite3.service"),
    )


def public_files_in_sensitive_locations() -> tuple[str, ...]:
    """Glob patterns for files in :func:`sensitive_locations` that a sandboxed
    command may still read (never write)."""
    ssh = Path.home() / ".ssh"
    return tuple(str(ssh / name) for name in _SSH_PUBLIC_FILES)


def _path_values(arguments: Mapping[str, object]):
    """Strings under path-like keys in ``arguments``, nested ones included.

    A ``file:`` URL names a filesystem path by construction, so it counts
    under *any* key (``url``, ``uri``, ``href`` …). Only a value that is a
    whole URL counts, never text that mentions or starts with one.
    """
    for name, value in arguments.items():
        name = str(name)
        items = value if isinstance(value, (list, tuple)) else [value]
        for item in items:
            if isinstance(item, Mapping):
                yield from _path_values(item)
            elif (
                isinstance(item, str)
                and item.strip()
                and (_PATH_KEY.search(name) or _FILE_URL.fullmatch(item.strip()))
            ):
                yield item


_SHELL_TOOL_NAMES = ("bash", "exec", "execute_bash", "execute_commands")


def _is_shell_tool(tool_name: str) -> bool:
    return tool_name in _SHELL_TOOL_NAMES or any(
        tool_name.endswith(f"_{name}") for name in _SHELL_TOOL_NAMES
    )


# Shell operators are split off the words around them. A newline ends a
# command as ``;`` does, so a second line or a here-document body is read too.
_SHELL_OPERATORS = "();<>|&\n"
_SHELL_OPERATOR_CHARS = frozenset(_SHELL_OPERATORS)
# shlex slows down sharply on very long words; past this, split by pattern.
_SHLEX_MAX_CHARS = 20_000
_SHELL_WORD_RE = re.compile(r"[();<>|&\n]+|[^\s();<>|&]+")
# Command text inside a word (``bash -c '…'``, ``"$(…)"``) is read this deep.
_NESTED_COMMAND_DEPTH = 2


def _shell_words(command: str) -> list[str]:
    """Split a command into words, with shell operators as words of their own.

    ``echo x >out`` and ``echo x>out`` both yield ``[..., ">", "out"]``, so a
    redirection target is a word like any other operand. ``#`` is an ordinary
    character, as it is for bash anywhere but the start of a word. Unbalanced
    quotes and very long commands are split by a pattern instead.
    """
    if len(command) <= _SHLEX_MAX_CHARS:
        try:
            lexer = shlex.shlex(command, posix=True, punctuation_chars=_SHELL_OPERATORS)
            lexer.whitespace = " \t\r"
            lexer.whitespace_split = True
            lexer.commenters = ""
            return list(lexer)
        except ValueError:
            pass
    return _SHELL_WORD_RE.findall(command)


# What stands in a command for a substitution taken out of it.
_SUBSTITUTION_MARK = "__substitution__"


def _mask_command_substitutions(command: str) -> tuple[str, list[str]]:
    """Keep executable substitutions, leaving single-quoted text literal."""
    masked: list[str] = []
    nested: list[str] = []
    quote: str | None = None
    index = 0
    while index < len(command):
        char = command[index]
        if char == "\\" and quote != "'" and index + 1 < len(command):
            masked.append(command[index : index + 2])
            index += 2
            continue
        if char in ("'", '"'):
            if quote is None:
                quote = char
            elif quote == char:
                quote = None
        if quote != "'" and command.startswith("$(", index):
            start = index + 2
            level = 1
            inner_quote: str | None = None
            end = start
            while end < len(command) and level:
                current = command[end]
                if current == "\\" and inner_quote != "'":
                    end += 2
                    continue
                if current in ("'", '"'):
                    if inner_quote is None:
                        inner_quote = current
                    elif inner_quote == current:
                        inner_quote = None
                elif inner_quote is None:
                    if current == "(":
                        level += 1
                    elif current == ")":
                        level -= 1
                end += 1
            if level == 0:
                nested.append(command[start : end - 1])
                masked.append(_SUBSTITUTION_MARK)
                index = end
                continue
        if quote != "'" and char == "`":
            end = index + 1
            while end < len(command):
                if command[end] == "\\":
                    end += 2
                elif command[end] == "`":
                    break
                else:
                    end += 1
            if end < len(command):
                nested.append(command[index + 1 : end])
                masked.append(_SUBSTITUTION_MARK)
                index = end + 1
                continue
        masked.append(char)
        index += 1
    return "".join(masked), nested


def _shell_c_operand(tokens: list[str]) -> str | None:
    """Only shell options before a script operand may supply -c's command."""
    index = 1
    while index < len(tokens):
        token = tokens[index]
        if token == "--":
            break
        if token in ("--rcfile", "--init-file", "-o", "-O", "+o", "+O"):
            index += 2
            continue
        if token.startswith("--"):
            index += 1
            continue
        if token.startswith("-") and token != "-":
            if "c" in token[1:]:
                return tokens[index + 1] if index + 1 < len(tokens) else None
            index += 1
            continue
        break
    return None


def _command_rule_forms(command: str, depth: int = 0) -> list[set[str]]:
    """Return alternative spellings for each command that can run."""
    masked, substitutions = _mask_command_substitutions(command)
    words = _shell_words(masked)
    segments: list[list[str]] = []
    segment: list[str] = []
    for word in words:
        if (
            word
            and set(word) <= _SHELL_OPERATOR_CHARS
            and any(ch in ";|&()\n" for ch in word)
        ):
            if segment:
                segments.append(segment)
                segment = []
        else:
            segment.append(word)
    if segment:
        segments.append(segment)

    result: list[set[str]] = []
    for segment in segments:
        tokens = segment[:]
        while tokens:
            head = tokens[0]
            if head in (
                "!",
                "time",
                "if",
                "elif",
                "while",
                "until",
                "then",
                "do",
                "{",
                "}",
            ):
                tokens.pop(0)
                if head == "time" and tokens and tokens[0] == "-p":
                    tokens.pop(0)
            elif head in ("<", ">", "<<", ">>", "<<<", "<>", ">&", "<&"):
                tokens = tokens[2:]
            elif (
                len(tokens) > 2 and head.isdigit() and tokens[1].startswith(("<", ">"))
            ):
                tokens = tokens[3:]
            elif head == "env":
                tokens.pop(0)
                split_expansions = 0
                while tokens:
                    option = tokens[0]
                    if option == "--":
                        tokens.pop(0)
                        break
                    if (
                        option in ("-S", "--split-string")
                        and len(tokens) > 1
                        and split_expansions < 2
                    ):
                        split_expansions += 1
                        try:
                            tokens = shlex.split(tokens[1]) + tokens[2:]
                        except ValueError:
                            tokens = tokens[2:]
                    elif option in ("-S", "--split-string"):
                        tokens = tokens[2:]
                    elif option in ("-u", "-C", "--unset", "--chdir"):
                        tokens = tokens[2:]
                    elif option.startswith("-") or _ASSIGNMENT.fullmatch(option):
                        tokens.pop(0)
                    else:
                        break
            elif head == "command" and len(tokens) > 1 and tokens[1] in ("-v", "-V"):
                break  # Query only; the following word is not executed.
            elif head == "command":
                tokens.pop(0)
                if tokens and tokens[0] == "-p":
                    tokens.pop(0)
            elif head == "exec":
                tokens.pop(0)
                while tokens and tokens[0] in ("-c", "-l", "-a"):
                    flag = tokens.pop(0)
                    if flag == "-a" and tokens:
                        tokens.pop(0)
            elif head == "builtin" or _ASSIGNMENT.fullmatch(head):
                tokens.pop(0)
            else:
                break
        if not tokens:
            continue
        executable = tokens[0].replace("\\", "/").rsplit("/", 1)[-1]
        result.append({" ".join(tokens), " ".join([executable, *tokens[1:]])})
        if depth < _NESTED_COMMAND_DEPTH and executable in (
            "sh",
            "bash",
            "dash",
            "zsh",
        ):
            nested = _shell_c_operand(tokens)
            if nested is not None:
                result.extend(_command_rule_forms(nested, depth + 1))

    if len(segments) == 1 and result:
        result[0].add(command)
    if depth < _NESTED_COMMAND_DEPTH:
        for nested in substitutions:
            result.extend(_command_rule_forms(nested, depth + 1))
    return result or [{command}]


_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*=.*")


def _shell_operands(command: str, depth: int = 0) -> Iterable[str]:
    """The words of ``command`` that may name a file, as written.

    ``argv[0]`` is the program, not an operand. ``--opt=value``, ``if=value``
    and curl's ``@file`` name a file by their value. A word that itself holds
    command text is read again, so ``bash -c 'cat video.mp4'`` and
    ``"$(cat video.mp4)"`` reach ``video.mp4``.
    """
    words = _shell_words(command)
    for index, word in enumerate(words):
        if not word or set(word) <= _SHELL_OPERATOR_CHARS:
            continue
        if depth < _NESTED_COMMAND_DEPTH and (
            "$(" in word or "`" in word or any(ch.isspace() for ch in word)
        ):
            nested = word.replace("$(", " ( ").replace("`", " ")
            yield from _shell_operands(nested, depth + 1)
        if word.startswith("-"):
            values = [word.partition("=")[2]]
        elif "=" in word:
            values = [word, word.partition("=")[2]]
        else:
            values = [word]
        for value in values:
            # Strip shell punctuation that wraps a path (``a.mp4;``, ``(x)``).
            cleaned = value.strip("'\"`").rstrip(";,&|)").lstrip("@")
            if not cleaned:
                continue
            if (
                index == 0
                and value is word
                and "/" not in cleaned
                and "\\" not in cleaned
            ):
                continue
            yield cleaned


def shell_command_symlink_alias(
    command: str, cwd: str | None = None
) -> tuple[str, str] | None:
    """Return ``(alias, target)`` when a command word reaches a secret through a link.

    A shell tool carries its operands inside the command string, under a key no
    path rule names, so ``_path_values`` never sees them. Screening every word
    would make ordinary commands impossible to approve, though: ``cp
    .env.example .env``, ``source .env`` and ``git add .env.example`` would all
    become denials that no rule can override, and builds legitimately read
    files with those names.

    The shape that actually hides a target from the approval prompt is narrower:
    a word whose own path says nothing, but which resolves through a symlink --
    the file itself or a directory on the way (``data/credentials`` with
    ``data`` linked to ``~/.aws``) -- to a protected path. The prompt then shows
    ``video.mp4`` while the write lands on ``.env``. Only that shape is
    returned here.

    A word that reaches no link is left alone: a plain ``.env`` is already
    governed by the sandbox, which keeps shell commands away from the home
    credential stores. A word whose own path is already sensitive is also left
    to the ordinary path check, so this helper never weakens it.

    Redirections count as operands: ``echo x >video.mp4`` and ``cat
    <video.mp4`` touch the link as surely as ``cp video.mp4 out/``. A word-based
    reading cannot follow ``cd`` or expand globs and variables; the sandbox
    remains the boundary.
    """
    try:
        base = os.path.abspath(cwd) if cwd else os.getcwd()
        real_base = os.path.realpath(base)
    except (OSError, ValueError):
        return None
    # Directories resolve once per scan: most words share a directory, and a
    # word that is no link then costs one lstat.
    real_dirs: dict[str, str] = {}
    seen: set[str] = set()
    for word in _shell_operands(command):
        if word in seen:
            continue
        seen.add(word)
        try:
            expanded = os.path.expanduser(_strip_file_scheme(word))
            relative = not os.path.isabs(expanded)
            joined = os.path.join(base, expanded) if relative else expanded
            parent, name = os.path.split(joined)
            real_parent = real_dirs.get(parent)
            if real_parent is None:
                # ``..`` is resolved after the link before it, as the OS does.
                real_parent = real_dirs[parent] = os.path.realpath(parent)
            reached = os.path.join(real_parent, name)
            # A Windows directory junction is a link too, though not to islink().
            target = (
                os.path.realpath(reached)
                if os.path.islink(reached) or os.path.isjunction(reached)
                else os.path.normpath(reached)
            )
        except (OSError, ValueError):
            continue
        # The workspace's own location is the user's choice, not a disguise: a
        # relative word is measured from the workspace's resolved path.
        expected = os.path.normpath(
            os.path.join(real_base, expanded) if relative else expanded
        )
        if target == expected:
            continue  # no link on the way
        # "Own path" is judged without resolving the link, by the same rules
        # as the target; is_sensitive_path() would resolve it and answer for
        # the TARGET, skipping the one shape this helper exists to report.
        if _names_sensitive_path(os.path.normpath(joined)):
            continue
        if _names_sensitive_path(target):
            return word, target
    return None


def is_shell_tool(tool_name: str) -> bool:
    """Whether ``tool_name`` runs a shell command."""

    return _is_shell_tool(tool_name)


def command_policy_opinion(
    command_forms: Iterable[set[str]], policy: CommandPolicy
) -> tuple[str, str] | None:
    """The strictest thing a site policy says about the commands of a line.

    ``command_forms`` is what :func:`_command_rule_forms` gives: every command
    of the line, in each spelling a permission rule would match (with and
    without the program's folder), so ``cd build && terraform apply`` and
    ``/usr/bin/terraform apply`` are both seen as ``terraform apply``. The
    policy is handed each as words split at spaces: the forms are already
    unquoted, and splitting them by the shell's rules again would fail on an
    apostrophe in an argument. The policy reads them without the quote
    characters a line the shell's rules could not split still has on them
    (:func:`core.harness.exec_policy.command_words`). ``(FORBID, reason)`` for
    a forbidden command, ``(PROMPT, reason)`` for one the policy wants
    confirmed, else ``None``.

    Failures are contained and fail closed, like the risk evaluator: a policy
    that raises or answers with something else yields a ``PROMPT``.
    """

    ask: str | None = None
    for forms in command_forms:
        for form in sorted(forms):
            # A substitution glued to a word (``delete$(…)``) is whatever
            # it prints, which may be nothing: the word is read without it.
            words = tuple(word.split(_SUBSTITUTION_MARK, 1)[0] for word in form.split())
            try:
                opinion = policy(words)
                trimmed = _without_pattern_sign(words)
                if opinion is None and trimmed:
                    opinion = policy(trimmed)
            except Exception as exc:  # noqa: BLE001 - a site policy must never crash the gate
                opinion = (
                    PROMPT,
                    f"The command policy could not be asked ({type(exc).__name__}), "
                    "so this asks first.",
                )
            if opinion is None:
                continue
            if (
                not isinstance(opinion, tuple)
                or len(opinion) != 2
                or opinion[0] not in (FORBID, PROMPT)
                or not isinstance(opinion[1], str)
            ):
                opinion = (
                    PROMPT,
                    "The command policy gave an answer that cannot be used, "
                    "so this asks first.",
                )
            kind, why = opinion
            if kind == FORBID:
                return FORBID, why
            ask = ask or why
    return (PROMPT, ask) if ask is not None else None


def _without_pattern_sign(words: tuple[str, ...]) -> tuple[str, ...]:
    """``words`` with a ``@``, ``+`` or ``!`` taken off the end of the last one.

    ``delete@(…)`` is a file-name pattern where bash's extended patterns are
    on, and can reach the program as ``delete``. The parenthesis ended the
    command for the parser here, which leaves ``delete@`` as its last word.
    Nothing when the last word does not end that way.
    """

    if not words or words[-1][-1:] not in ("@", "+", "!"):
        return ()
    return (*words[:-1], words[-1][:-1])


def shell_command_policy_opinion(
    command: str, policy: CommandPolicy
) -> tuple[str, str] | None:
    """:func:`command_policy_opinion` for a shell command line."""

    return command_policy_opinion(_command_rule_forms(command), policy)


def evaluated_command(tool_name: str, arguments: Mapping[str, object]) -> str:
    """The text the engine reads as a shell call's command.

    For code that has to judge a call the way the engine did, such as the
    scope of an approval the engine asked for.
    """

    return PermissionEngine._argument_string(tool_name, arguments)


# Tools whose only effect is changing files: DeepCode's own, and the names
# file-editing MCP servers commonly use.
_FILE_EDIT_TOOL_NAMES = ("write", "edit", "apply_patch", "notebook_edit")
_FILE_EDIT_TOOL_SUFFIXES = ("write_file", "edit_file", "create_file")


def is_file_edit_tool(tool_name: str) -> bool:
    """Whether ``tool_name`` changes files and nothing else."""

    return (
        tool_name in _FILE_EDIT_TOOL_NAMES
        or tool_name in _FILE_EDIT_TOOL_SUFFIXES
        or any(tool_name.endswith(f"_{name}") for name in _FILE_EDIT_TOOL_SUFFIXES)
    )


def confirmation_reason(tool_name: str) -> str:
    """Why a call waits for the user, in words every client can show.

    The approval prompt shows this sentence (the TUI under its heading, the
    Desktop and Web card as its body) and a denied call reports it to the
    model, so it names the action, not the engine's internals.
    """

    if _is_shell_tool(tool_name):
        return "Running a command needs your approval."
    if is_file_edit_tool(tool_name):
        return "Changing files needs your approval."
    return f"{tool_name} can make changes, so it needs your approval."


@dataclass
class PermissionEngine:
    """Evaluate tool calls to allow / ask / deny.

    Parameters
    ----------
    mode:
        Governs the implicit decision when no rule matches.
    rules:
        Ordered rules; later rules override earlier ones (last-match-wins).
        Rules marked ``from_project`` are matched among themselves the same
        way, and the stricter of the two results applies: a project rule can
        turn the user's ``allow`` into ``ask`` or ``deny``, never the reverse.
    read_only_tools:
        Extra tool names to treat as read-only (merged with the built-ins).
    cwd:
        Base directory used to resolve relative paths before denylist checks.
    approval_policy:
        Controls whether an ``ask`` decision can be surfaced to an approver.
    protect_sensitive_paths:
        Enables the central credential-path boundary.
    enforce_read_only:
        Makes mutating-tool denial an upper bound that rules cannot broaden.
        This is enabled only by the canonical Read only product preset; the
        default remains false for legacy rule compatibility.
    bypass_origin_approval:
        Skips an origin-specific confirmation gate after the shared policy has
        allowed a call. This is enabled only by the canonical Full Access
        preset; explicit permission rules still run first and can deny or ask.
    protect_hook_configs:
        Makes a write to a hook-discovery file ask. Off only for the canonical
        Full Access preset: there ``approval_policy`` is ``never``, which would
        turn the ask into a deny nobody can answer, and Full Access runs
        commands outside the sandbox anyway — a shell command can write the
        same file. Everywhere else a hook write keeps asking.
    command_policy:
        Optional site policy for shell commands, asked about each command of
        a line. It can only make the decision stricter: ``forbid`` denies the
        call, and ``prompt`` turns an ``allow`` into ``ask`` (and so into a
        deny where nobody can be asked). Off by default (``None``); the
        policy layer wires in the operator's policy file when
        ``DEEPCODE_EXEC_POLICY`` names one. A policy that raises fails closed
        to ``ask``.
    risk_evaluator:
        Optional, strictness-only advisor. When set, it runs *only* on calls
        the mode default (step 6) would allow and may turn that ``allow`` into
        ``ask``; it can never loosen a ``deny``, override a rule, or touch the
        sensitive-path / read-only boundaries. Off by default (``None``); this
        module never reads the environment — the policy layer
        (:func:`core.harness.policy.build_permission_engine`) wires in the
        built-in evaluator when ``DEEPCODE_RISK_EVALUATOR`` is enabled, except
        under Full Access. A raising / misbehaving evaluator is contained and
        fails closed to ``ask``.
    """

    mode: PermissionMode = PermissionMode.DEFAULT
    rules: list[PermissionRule] = field(default_factory=list)
    read_only_tools: frozenset[str] = field(default_factory=frozenset)
    cwd: str | None = None
    approval_policy: ApprovalPolicy = ApprovalPolicy.ON_REQUEST
    protect_sensitive_paths: bool = True
    enforce_read_only: bool = False
    bypass_origin_approval: bool = False
    protect_hook_configs: bool = True
    command_policy: CommandPolicy | None = None
    risk_evaluator: RiskEvaluator | None = None

    def is_read_only(self, tool_name: str) -> bool:
        known = _READ_ONLY_TOOLS | self.read_only_tools
        if tool_name in known:
            return True
        # ``mcp_<server>_<tool>`` names embed both a server and a tool name,
        # each of which may contain underscores/dashes, so a single "bare
        # name" split is ambiguous. Match by suffix instead (the same way the
        # alias layer resolves bare names): the wrapped name ends with the
        # known read-only tool name.
        if tool_name.startswith("mcp_"):
            return any(tool_name.endswith(f"_{name}") for name in known)
        return False

    def _candidate_paths(self, arguments: Mapping[str, object]) -> list[str]:
        paths = list(_path_values(arguments))
        # apply_patch carries paths in a structured patch envelope rather than
        # separate JSON fields. Extract only its declarative path directives so
        # the same central protection applies without a tool-name special case.
        paths.extend(self._patch_paths(arguments))
        return paths

    @staticmethod
    def _patch_paths(arguments: Mapping[str, object]) -> list[str]:
        """The files an ``apply_patch`` payload names, read as its parser does.

        Lines end at a newline only (``core.harness.tools.patch.parse_patch``):
        ``str.splitlines`` would also cut at a form feed or a Unicode line
        separator, and lose a path written after one.
        """
        patch = arguments.get("patch")
        if not isinstance(patch, str):
            return []
        paths: list[str] = []
        for line in patch.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            for prefix in _PATCH_PATH_PREFIXES:
                if line.startswith(prefix):
                    candidate = line[len(prefix) :].strip()
                    if candidate:
                        paths.append(candidate)
                    break
        return paths

    def hits_sensitive_path(self, arguments: Mapping[str, object]) -> str | None:
        """Return the offending raw path if any argument targets a secret."""
        for raw in self._candidate_paths(arguments):
            if is_sensitive_path(raw, self.cwd):
                return raw
        return None

    def shell_symlink_alias(
        self, tool_name: str, arguments: Mapping[str, object]
    ) -> tuple[str, str] | None:
        """Return ``(alias, target)`` for a shell word that links to a secret.

        Shell operands live inside the command string, so no path-keyed rule
        sees them; the aliasing shape is described on
        :func:`shell_command_symlink_alias`. Kept separate from
        :meth:`hits_sensitive_path` because the two answer different questions:
        that one is a non-overridable deny, this one is a named confirmation.
        """
        if not tool_name or not _is_shell_tool(tool_name):
            return None
        for key in ("command", "cmd", "commands", "script"):
            value = arguments.get(key)
            if isinstance(value, str):
                found = shell_command_symlink_alias(value, self.cwd)
                if found is not None:
                    return found
            elif isinstance(value, (list, tuple)):
                for item in value:
                    if not isinstance(item, str):
                        continue
                    found = shell_command_symlink_alias(item, self.cwd)
                    if found is not None:
                        return found
        return None

    def hits_user_settings_path(self, arguments: Mapping[str, object]) -> str | None:
        """Return the raw path if a path argument names the user's settings file.

        This reads the arguments a tool declares as paths, so it stops a call
        before it runs and covers tools DeepCode did not write. DeepCode's own
        file tools ask again of the path they resolve
        (``core.harness.tools.files._settings_refusal``), which no spelling
        of an argument gets around.
        """
        for raw in self._candidate_paths(arguments):
            if is_user_settings_path(raw, self.cwd):
                return raw
        return None

    def hits_hook_config_path(self, arguments: Mapping[str, object]) -> str | None:
        """Return the raw path if any argument targets a hook-discovery file."""
        for raw in self._candidate_paths(arguments):
            if is_hook_config_path(raw, self.cwd):
                return raw
        return None

    @staticmethod
    def _argument_string(tool_name: str, arguments: Mapping[str, object]) -> str:
        """Best-effort string a pattern rule matches against.

        For shell tools it is the command; otherwise the first path-like arg,
        falling back to the whole argument repr so ``*`` rules still work.
        """
        if _is_shell_tool(tool_name):
            for key in ("command", "cmd", "commands", "script"):
                value = arguments.get(key)
                if isinstance(value, str):
                    return value
                if isinstance(value, (list, tuple)):
                    return " ".join(str(v) for v in value)
        for key in _PATH_ARG_KEYS:
            value = arguments.get(key)
            if isinstance(value, str) and value.strip():
                return value
        return " ".join(f"{k}={v}" for k, v in sorted(arguments.items()))

    def evaluate(
        self, tool_name: str, arguments: Mapping[str, object] | None = None
    ) -> tuple[PermissionDecision, str]:
        return self._evaluate(tool_name, arguments, read_only_override=None)

    def evaluate_tool(
        self,
        tool_name: str,
        arguments: Mapping[str, object] | None = None,
        *,
        read_only: bool | None = None,
        approval_mode: str | None = None,
    ) -> tuple[PermissionDecision, str]:
        """Evaluate a concrete Tool and then apply an origin-specific gate.

        MCP approval modes are restrictions only: they may turn a global
        ``allow`` into ``ask``, but can never widen a global ``ask`` or
        ``deny``. Tool metadata therefore composes with the product security
        profile instead of creating a second permission engine.
        """

        decision, reason = self._evaluate(
            tool_name,
            arguments,
            read_only_override=read_only,
        )
        if decision is not PermissionDecision.ALLOW or approval_mode is None:
            return decision, reason
        if self.bypass_origin_approval:
            return decision, reason
        mode = str(getattr(approval_mode, "value", approval_mode)).casefold()
        if mode in {"auto", "approve"}:
            return decision, reason
        if mode == "prompt":
            return self._apply_approval_policy(
                PermissionDecision.ASK,
                "MCP tool policy requires confirmation",
            )
        if mode == "writes":
            if read_only is True:
                return decision, reason
            return self._apply_approval_policy(
                PermissionDecision.ASK,
                "MCP tool is not declared read-only and requires confirmation",
            )
        return PermissionDecision.DENY, "unknown MCP approval policy (fail-closed)"

    def _evaluate(
        self,
        tool_name: str,
        arguments: Mapping[str, object] | None,
        *,
        read_only_override: bool | None,
    ) -> tuple[PermissionDecision, str]:
        """Return ``(decision, reason)`` for a tool call.

        ``reason`` is a short human/model-readable string; when a call is
        denied the kernel surfaces it back to the model as the tool result
        (errors-as-data), so it must explain *why* and hint a legal path.
        """
        arguments = arguments or {}

        offending = (
            self.hits_sensitive_path(arguments)
            if self.protect_sensitive_paths
            else None
        )
        if offending is not None:
            return (
                PermissionDecision.DENY,
                (
                    f"Access to '{offending}' is blocked: it matches the "
                    "non-overridable sensitive-path denylist (credentials / "
                    "secrets). Permission rules cannot override this boundary."
                ),
            )

        # A shell word that is a link to a secret hides its target from the
        # approval prompt: the operator reads ``video.mp4`` and the write lands
        # on ``.env``. This is a named confirmation, not a deny -- the denylist
        # above stays reserved for paths that are secret by their own name.
        symlink_alias = (
            self.shell_symlink_alias(tool_name, arguments)
            if self.protect_sensitive_paths
            else None
        )

        read_only = (
            self.is_read_only(tool_name)
            if read_only_override is None
            else read_only_override
        )
        if self.enforce_read_only and not read_only:
            return (
                PermissionDecision.DENY,
                "read-only access preset: mutating tools cannot be enabled by rules",
            )

        # The user's settings file holds the permission rules themselves. A
        # write to it is refused under every preset, so a rule cannot be
        # removed for the next session by the tool it restricts.
        settings_path = None if read_only else self.hits_user_settings_path(arguments)
        if settings_path is not None:
            return (
                PermissionDecision.DENY,
                (
                    f"'{settings_path}' is the user's DeepCode settings file, "
                    "which holds their permission rules, so a tool that can "
                    "change files is not given it. Only the user changes it, "
                    "in Settings or with the deepcode commands; permission "
                    "rules cannot override this."
                ),
            )

        # A write to a file hooks are discovered from installs handlers that
        # run commands in a later session. Downgrade every write that would
        # otherwise be allowed to a confirmation: reads are never gated here,
        # and a decision that is already stricter (deny rule, plan mode, the
        # read-only preset above) keeps its strength — an ask only meets allow.
        # ``protect_hook_configs`` is off only under Full Access (see the
        # dataclass field), where the ask would become an unanswerable deny.
        hook_config = (
            None
            if read_only or not self.protect_hook_configs
            else self.hits_hook_config_path(arguments)
        )

        argument = self._argument_string(tool_name, arguments)
        if _is_shell_tool(tool_name):
            probes = [(forms, False) for forms in _command_rule_forms(argument)]
        else:
            paths = self._candidate_paths(arguments)
            probes = (
                [({path}, True) for path in paths] if paths else [({argument}, False)]
            )

        if self.mode is PermissionMode.PLAN:
            default_action = (
                PermissionDecision.ALLOW if read_only else PermissionDecision.DENY
            )
            default_reason = (
                "plan mode: read-only tool allowed"
                if read_only
                else "plan mode: mutating tools are denied; only read-only "
                "exploration is permitted until the plan is approved."
            )
        elif self.mode is PermissionMode.FULL_AUTO:
            default_action = PermissionDecision.ALLOW
            default_reason = "full_auto mode: no implicit gate"
        elif read_only:
            default_action = PermissionDecision.ALLOW
            default_reason = "default mode: read-only tool allowed"
        else:
            default_action = PermissionDecision.ASK
            default_reason = confirmation_reason(tool_name)

        priority = {
            PermissionDecision.ALLOW: 0,
            PermissionDecision.ASK: 1,
            PermissionDecision.DENY: 2,
        }
        decision = PermissionDecision.ALLOW
        reason = default_reason
        used_default = False
        decided_by_rule = False
        for forms, is_path in probes:
            matched: PermissionRule | None = None
            project_rule: PermissionRule | None = None
            for rule in self.rules:  # last match wins within this one command/path
                if not fnmatch.fnmatch(tool_name, rule.permission):
                    continue
                if is_path:
                    matches = any(
                        _path_rule_matches(
                            rule.pattern,
                            path,
                            self.cwd,
                            any_case=rule.action is not PermissionDecision.ALLOW,
                        )
                        for path in forms
                        # Which file it opens is open: no rule allows that.
                        if rule.action is not PermissionDecision.ALLOW
                        or len(_opened_paths(path, self.cwd)[1]) == 1
                    )
                else:
                    matches = any(fnmatch.fnmatch(form, rule.pattern) for form in forms)
                if not matches:
                    continue
                if rule.from_project:
                    project_rule = rule
                else:
                    matched = rule
            if matched is None:
                action = default_action
                item_reason = default_reason
                used_default = True
            else:
                action = matched.action
                rule = f"{matched.permission} {matched.pattern}"
                item_reason = {
                    PermissionDecision.ALLOW: f"Allowed by your permission rule `{rule}`.",
                    PermissionDecision.ASK: f"Your permission rule `{rule}` asks before this runs.",
                    PermissionDecision.DENY: f"Blocked by your permission rule `{rule}`.",
                }[action]
            by_rule = matched is not None
            # The project's rule applies only where it is stricter than what
            # the user's rules and access mode already decided.
            if (
                project_rule is not None
                and priority[project_rule.action] > priority[action]
            ):
                action = project_rule.action
                rule = f"{project_rule.permission} {project_rule.pattern}"
                item_reason = (
                    f"Blocked by this project's permission rule `{rule}`."
                    if action is PermissionDecision.DENY
                    else f"This project's permission rule `{rule}` asks before this runs."
                )
                by_rule = True
            if priority[action] > priority[decision] or (
                priority[action] == priority[decision] and by_rule
            ):
                decision, reason, decided_by_rule = action, item_reason, by_rule

        if decision is PermissionDecision.DENY:
            return self._apply_approval_policy(decision, reason)
        policy_ask: str | None = None
        if self.command_policy is not None and _is_shell_tool(tool_name):
            opinion = self._command_policy_opinion(probes)
            if opinion is not None and opinion[0] is PermissionDecision.DENY:
                return opinion
            policy_ask = opinion[1] if opinion is not None else None
        if symlink_alias is not None:
            return self._apply_approval_policy(
                PermissionDecision.ASK,
                self._alias_reason(symlink_alias),
            )
        if decision is PermissionDecision.ASK:
            # The access mode would ask anyway; the policy's reason says more
            # than "a command needs approval". A rule's own reason is kept.
            if policy_ask is not None and not decided_by_rule:
                reason = policy_ask
            return self._apply_approval_policy(decision, reason)
        if policy_ask is not None:
            return self._apply_approval_policy(PermissionDecision.ASK, policy_ask)
        if hook_config is not None:
            return self._apply_approval_policy(
                PermissionDecision.ASK,
                (
                    f"Writing '{hook_config}' requires confirmation: hook "
                    "handlers run commands in a later session"
                ),
            )
        if used_default:
            return self._mode_default_allow(tool_name, arguments, reason)
        return self._apply_approval_policy(decision, reason)

    def _command_policy_opinion(
        self, probes: list[tuple[set[str], bool]]
    ) -> tuple[PermissionDecision, str] | None:
        """What the site policy says about a shell call: deny, ask or nothing."""

        assert self.command_policy is not None
        # A shell tool's probes are its commands, none of them a path.
        opinion = command_policy_opinion(
            (forms for forms, _is_path in probes), self.command_policy
        )
        if opinion is None:
            return None
        kind, why = opinion
        return (
            PermissionDecision.DENY if kind == FORBID else PermissionDecision.ASK,
            why,
        )

    def _mode_default_allow(
        self,
        tool_name: str,
        arguments: Mapping[str, object],
        reason: str,
        *,
        symlink_alias: tuple[str, str] | None = None,
    ) -> tuple[PermissionDecision, str]:
        """Return the mode-default ``allow``, after an optional risk second look.

        This is the single place the strictness-only risk evaluator plugs in:
        a call that the mode default (step 6) would allow is offered to the
        evaluator, which may raise it to ``ask`` (and thence to ``deny`` under a
        ``never`` approval policy, via :meth:`_apply_approval_policy`). The
        sensitive-path denylist, the read-only upper bound, and explicit rules
        have all already decided above, so the evaluator can only ever make the
        engine *more* careful — never less.

        With no evaluator wired in, this returns the plain ``allow`` unchanged,
        so every decision and reason is identical to the engine without the
        feature.
        """

        if symlink_alias is not None:
            return self._apply_approval_policy(
                PermissionDecision.ASK,
                self._alias_reason(symlink_alias),
            )

        if self.risk_evaluator is None:
            return PermissionDecision.ALLOW, reason

        risk_reason = self._risk_opinion(tool_name, arguments)
        if risk_reason is None:
            return PermissionDecision.ALLOW, reason
        return self._apply_approval_policy(
            PermissionDecision.ASK,
            f"risk evaluator flagged this call: {risk_reason}",
        )

    @staticmethod
    def _alias_reason(symlink_alias: tuple[str, str]) -> str:
        """Name both ends of the link: the visible word and the real target."""
        alias, target = symlink_alias
        return (
            f"'{alias}' links to '{target}', a protected path; confirm before this runs"
        )

    def _risk_opinion(
        self, tool_name: str, arguments: Mapping[str, object]
    ) -> str | None:
        """Ask the evaluator for an opinion on this exact call.

        Not cached: the rules-only evaluator is cheap, and a cache keyed on
        anything other than the exact input the evaluator inspects could hand
        one call another call's verdict.

        Failures are contained and fail closed: an evaluator that raises, or
        returns anything other than ``None`` or a non-empty string, yields an
        ``ask`` reason rather than crashing the permission path or silently
        allowing. The operator opted in to a second look, so a broken advisor
        must not quietly waive it.
        """

        if self.risk_evaluator is None:
            return None
        try:
            opinion = self.risk_evaluator(tool_name, arguments)
        except Exception:  # noqa: BLE001 - advisory evaluator must never crash the gate
            return "evaluator error (fail-closed)"
        if opinion is not None and not (isinstance(opinion, str) and opinion.strip()):
            return "evaluator returned an unusable opinion (fail-closed)"
        return opinion

    def _apply_approval_policy(
        self,
        decision: PermissionDecision,
        reason: str,
    ) -> tuple[PermissionDecision, str]:
        """Make ``never`` fail closed instead of silently auto-approving ASK.

        Full Access uses ``FULL_AUTO`` so ordinary calls do not ask.  An
        explicit user rule may still resolve to ASK, however, and a headless or
        otherwise non-interactive profile must not turn that into permission.
        """

        if (
            decision is PermissionDecision.ASK
            and self.approval_policy is ApprovalPolicy.NEVER
        ):
            return (
                PermissionDecision.DENY,
                f"{reason}; approval policy is never, so the request is denied",
            )
        return decision, reason


def rules_from_config(
    config: Mapping[str, object] | None,
) -> list[PermissionRule]:
    """Build an ordered ruleset from a nested ``{perm: {pattern: action}}`` map.

    Also accepts the shorthand ``{perm: "allow"}`` (pattern ``*``). Unknown
    action strings raise ``ValueError`` so typos fail loudly.
    """
    return rules_from_snapshots(normalize_permission_rules(config))


def rules_from_snapshots(
    rules: Iterable[ExecutionPermissionRuleSnapshot],
) -> list[PermissionRule]:
    """Adapt immutable domain snapshots to the harness evaluator type."""

    return [
        PermissionRule(
            permission=rule.permission,
            pattern=rule.pattern,
            action=PermissionDecision(rule.action.value),
            from_project=rule.source is ExecutionPermissionRuleSource.PROJECT,
        )
        for rule in rules
    ]


def make_engine(
    mode: str | PermissionMode = PermissionMode.DEFAULT,
    *,
    rules_config: Mapping[str, object] | None = None,
    extra_read_only: Iterable[str] | None = None,
    cwd: str | None = None,
    approval_policy: ApprovalPolicy = ApprovalPolicy.ON_REQUEST,
    protect_sensitive_paths: bool = True,
    enforce_read_only: bool = False,
    risk_evaluator: RiskEvaluator | None = None,
    command_policy: CommandPolicy | None = None,
) -> PermissionEngine:
    """Convenience constructor from loosely-typed inputs (config/CLI).

    ``risk_evaluator`` and ``command_policy`` are used only when passed
    explicitly; the environment is never consulted here.
    """
    resolved_mode = mode if isinstance(mode, PermissionMode) else PermissionMode(mode)
    return PermissionEngine(
        mode=resolved_mode,
        rules=rules_from_config(rules_config),
        read_only_tools=frozenset(extra_read_only or ()),
        cwd=cwd,
        approval_policy=approval_policy,
        protect_sensitive_paths=protect_sensitive_paths,
        enforce_read_only=enforce_read_only,
        risk_evaluator=risk_evaluator,
        command_policy=command_policy,
    )
