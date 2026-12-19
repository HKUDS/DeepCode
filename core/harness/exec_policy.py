"""Declarative command policy whose rules test themselves at load time.

:mod:`core.harness.command_guard` is a *hard-coded* set of screens: Python
functions that know what a recursive force delete or a reckless ``chmod`` looks
like. That is the right shape for a built-in floor, but it cannot express site
policy ("never run ``terraform apply`` here", "``kubectl delete`` always asks a
human") and — more importantly — a hard-coded screen has no way to *prove* what
it does and does not catch. Every new heuristic is an unreviewable edit that can
silently start matching something it should not.

This module borrows the shape of the reference CLI's exec policy: rules are
**data**, they carry a decision, and each rule declares the invocations it must
match and the ones it must not. Those examples are checked when the file loads,
so a rule that over- or under-matches fails at load rather than in production::

    [[rule]]
    pattern = ["git", ["push", "pull"]]
    decision = "forbid"
    justification = "Remote updates must go through the release pipeline."
    match = [["git", "push"], "git pull --rebase"]
    not_match = [["git", "status"]]

Matching is an ordered prefix over argv tokens. Any pattern element may be a
list of alternatives. The decision is the strictest one across all matching
rules (``forbid`` > ``prompt`` > ``allow``), so adding a broad ``allow`` rule
can never weaken a narrow ``forbid`` one.

Scope and honesty boundaries:

* This is **advisory friction, not the boundary**. The sandbox
  (:mod:`core.harness.sandbox`) is what enforces execution confinement.
* A policy can *add* a block or an approval but can never *remove* one: an
  ``allow`` rule does not override the built-in destructive-command screen,
  the user's permission rules or the access mode.
* ``forbid`` and ``prompt`` are applied where a shell call is permitted
  (:class:`core.harness.permissions.PermissionEngine`, through
  :func:`words_decision`), for each command of a compound line. ``prompt``
  asks the user like any other approval; where nobody can be asked (Full
  access, an unattended run) it is refused. The shallow screen
  (:func:`core.harness.command_guard.screen_all`) also consults this module
  for ``forbid`` when the command is about to run.
* A rule is matched against words (:func:`command_words`): split at
  whitespace, without their quote characters and backslashes. That is what a
  shell hands the program for ordinary commands, and it keeps a quote stuck
  to a word (``git push''``, ``git push\\``) from being a way past a rule.
  What the permission engine's own parser cannot follow on a line the
  shell's rules cannot split (a nested ``bash -c``, a substitution) is not
  seen here either.
* Loading is opt-in via the ``DEEPCODE_EXEC_POLICY`` environment variable
  pointing at a policy file. With the variable unset every code path here is a
  no-op.
* A file that is named but cannot be loaded is not the same as no policy:
  which commands its rules refuse is then unknown, so every command asks
  first and the reason names the file's problem. Running them unchecked would
  make damaging the file a way to switch the policy off.
"""

from __future__ import annotations

import logging
import os
import re
import shlex
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

ALLOW = "allow"
PROMPT = "prompt"
FORBID = "forbid"

#: Strictness order. A rule set's effective decision is the maximum of its
#: matching rules, so a later broad rule cannot loosen an earlier narrow one.
_SEVERITY: Mapping[str, int] = {ALLOW: 0, PROMPT: 1, FORBID: 2}

#: Environment variable naming the policy file. Unset means "no policy".
POLICY_ENV = "DEEPCODE_EXEC_POLICY"

_TOKEN = str | tuple[str, ...]

# shlex slows down sharply on very long words; past this, split at whitespace.
_SHLEX_MAX_CHARS = 20_000

_RULE_KEYS = ("pattern", "decision", "justification", "match", "not_match")

# What a broken file's problem is cut to where it is shown: it quotes the file.
_PROBLEM_MAX_CHARS = 300

_QUOTING = str.maketrans("", "", "'\"`\\")
# Where a word stops being its own text and becomes what the shell puts
# there: a variable or substitution, braces, a file-name pattern (bash's
# extended ones, ``@(…)`` ``+(…)`` ``!(…)``, included).
_EXPANSION = re.compile(r"[$*?\[{]|[@+!]\(")


def command_words(tokens: Sequence[str]) -> tuple[str, ...]:
    """The words a rule is matched against, from the tokens of one command.

    Split at whitespace, with quote characters and backslashes taken out.
    Tokens come in two shapes: split and unquoted by the shell's rules, or,
    for a line those rules cannot split, cut at spaces with the quoting still
    on them. Both give the same words here.

    A word is cut where the shell would put something else into it:
    ``delete$X``, ``delete{,}`` and ``delete*`` can all reach the program as
    ``delete``, so each is read as ``delete``. Words with nothing left are
    dropped.

    A rule's own pattern and examples are held to the same shape, so what is
    tested when the file loads is what is matched when a command runs.
    """

    words: list[str] = []
    for token in tokens:
        for word in str(token).translate(_QUOTING).split():
            word = _EXPANSION.split(word, maxsplit=1)[0]
            if word:
                words.append(word)
    return tuple(words)


class ExecPolicyError(ValueError):
    """A policy file is malformed, or one of its rules failed its own test."""


@dataclass(frozen=True, slots=True)
class PrefixRule:
    """One ordered-prefix rule plus the examples that pin its behaviour."""

    pattern: tuple[_TOKEN, ...]
    decision: str = ALLOW
    justification: str | None = None
    match: tuple[tuple[str, ...], ...] = ()
    not_match: tuple[tuple[str, ...], ...] = ()

    def matched_prefix(self, tokens: Sequence[str]) -> tuple[str, ...] | None:
        """The tokens this rule consumes when it matches, else ``None``."""

        if len(tokens) < len(self.pattern):
            return None
        consumed: list[str] = []
        for expected, actual in zip(self.pattern, tokens):
            alternatives = (expected,) if isinstance(expected, str) else expected
            if actual not in alternatives:
                return None
            consumed.append(actual)
        return tuple(consumed)

    def matches(self, tokens: Sequence[str]) -> bool:
        return self.matched_prefix(tokens) is not None


@dataclass(frozen=True, slots=True)
class ExecDecision:
    """The strictest decision across the rules that matched ``command``."""

    command: str
    decision: str | None
    justification: str | None
    matched_prefix: tuple[str, ...] | None

    @property
    def blocked(self) -> bool:
        """Whether the shallow screen should refuse the command."""

        return self.decision == FORBID


def tokenize(command: str) -> tuple[str, ...] | None:
    """The words of ``command`` (:func:`command_words`), or ``None`` if none.

    Only the *first* simple command is considered: policy is a prefix language,
    so ``a && b`` is evaluated as ``a``. Reparsing shell control operators is
    :mod:`core.harness.permissions`' job, which hands each command of a line
    to :func:`words_decision`; duplicating that here would create two sources
    of truth.

    A command the shell's rules cannot split (quotes that do not balance, as
    in ``apply # don't``), or one too long to split by them in good time, is
    cut at whitespace instead.
    """

    tokens: Sequence[str] | None = None
    if len(command) <= _SHLEX_MAX_CHARS:
        try:
            tokens = shlex.split(command, posix=True)
        except ValueError:
            pass
    if tokens is None:
        tokens = command.split()
    return command_words(tokens) or None


def _strictest(
    tokens: Sequence[str], rules: Sequence[PrefixRule]
) -> tuple[PrefixRule, tuple[str, ...]] | None:
    """The strictest rule matching ``tokens`` and the words it matched."""

    best: tuple[PrefixRule, tuple[str, ...]] | None = None
    for rule in rules:
        prefix = rule.matched_prefix(tokens)
        if prefix is None:
            continue
        if best is None or _SEVERITY[rule.decision] > _SEVERITY[best[0].decision]:
            best = rule, prefix
    return best


def evaluate(command: str, rules: Sequence[PrefixRule]) -> ExecDecision:
    """Evaluate ``command`` against ``rules``, strictest decision first."""

    tokens = tokenize(command)
    found = _strictest(tokens, rules) if tokens else None
    if found is None:
        return ExecDecision(command, None, None, None)
    rule, prefix = found
    return ExecDecision(command, rule.decision, rule.justification, prefix)


def _as_tokens(value: Any, *, where: str) -> tuple[str, ...]:
    """Normalise one example invocation (string or token list) to tokens."""

    if isinstance(value, str):
        tokens = tokenize(value)
        if tokens is None:
            raise ExecPolicyError(f"{where}: example {value!r} is empty")
        return tokens
    if isinstance(value, (list, tuple)) and value:
        if not all(isinstance(item, str) for item in value):
            raise ExecPolicyError(
                f"{where}: example {value!r} must be a list of strings"
            )
        # As the words a command gives when it runs: an argument with a space
        # in it is several of them.
        words = command_words(value)
        if not words:
            raise ExecPolicyError(f"{where}: example {value!r} is empty")
        return words
    raise ExecPolicyError(
        f"{where}: example {value!r} must be a string or a non-empty list"
    )


def _parse_pattern(value: Any, *, where: str) -> tuple[_TOKEN, ...]:
    if not isinstance(value, (list, tuple)) or not value:
        raise ExecPolicyError(f"{where}: pattern must be a non-empty list")
    pattern: list[_TOKEN] = []
    for element in value:
        if isinstance(element, str):
            if not element:
                raise ExecPolicyError(f"{where}: pattern elements must not be empty")
            _one_word(element, where=where)
            pattern.append(element)
        elif isinstance(element, (list, tuple)) and element:
            if not all(isinstance(alt, str) and alt for alt in element):
                raise ExecPolicyError(
                    f"{where}: alternatives must be non-empty strings"
                )
            for alternative in element:
                _one_word(alternative, where=where)
            pattern.append(tuple(element))
        else:
            raise ExecPolicyError(
                f"{where}: pattern element {element!r} must be a string or a list of strings"
            )
    return tuple(pattern)


def _one_word(element: str, *, where: str) -> None:
    """Refuse a pattern element no command word can equal.

    A command is matched word by word (:func:`command_words`), so
    ``"drop table"``, ``"it's"`` or ``"*.py"`` in a pattern would pass the
    rule's own examples and never match a command.
    """

    if command_words([element]) != (element,):
        raise ExecPolicyError(
            f"{where}: pattern element {element!r} must be one plain word: no "
            "spaces, quotes, backslashes or shell expansions ($ { * ? [); give "
            "each word its own element"
        )


def _parse_rule(raw: Mapping[str, Any], index: int) -> PrefixRule:
    where = f"rule[{index}]"
    if not isinstance(raw, Mapping):
        raise ExecPolicyError(f"{where}: must be a table")
    # A misspelt key would otherwise be skipped, and ``decison = "forbid"``
    # load as a rule that allows.
    unknown = sorted(set(raw) - set(_RULE_KEYS))
    if unknown:
        raise ExecPolicyError(
            f"{where}: unknown key {unknown[0]!r}; a rule has {', '.join(_RULE_KEYS)}"
        )

    decision = raw.get("decision", ALLOW)
    if not isinstance(decision, str) or decision not in _SEVERITY:
        raise ExecPolicyError(
            f"{where}: decision {decision!r} must be one of {sorted(_SEVERITY)}"
        )

    justification = raw.get("justification")
    if justification is not None and not isinstance(justification, str):
        raise ExecPolicyError(f"{where}: justification must be a string")

    examples: dict[str, tuple[tuple[str, ...], ...]] = {}
    for name in ("match", "not_match"):
        values = raw.get(name, ())
        if not isinstance(values, (list, tuple)):
            raise ExecPolicyError(f"{where}.{name}: must be a list of examples")
        examples[name] = tuple(
            _as_tokens(value, where=f"{where}.{name}") for value in values
        )
    if not examples["match"] and not examples["not_match"]:
        # A rule without examples is an unreviewable edit. Requiring at least
        # one is the whole point of the format.
        raise ExecPolicyError(
            f"{where}: declare at least one `match` or `not_match` example so the "
            "rule is tested when it loads"
        )

    rule = PrefixRule(
        pattern=_parse_pattern(raw.get("pattern"), where=where),
        decision=decision,
        justification=justification,
        match=examples["match"],
        not_match=examples["not_match"],
    )
    _self_test(rule, where=where)
    return rule


def _self_test(rule: PrefixRule, *, where: str) -> None:
    """Fail the load if the rule does not do what its own examples claim."""

    for tokens in rule.match:
        if not rule.matches(tokens):
            raise ExecPolicyError(
                f"{where}: `match` example {' '.join(tokens)!r} does not match the pattern"
            )
    for tokens in rule.not_match:
        if rule.matches(tokens):
            raise ExecPolicyError(
                f"{where}: `not_match` example {' '.join(tokens)!r} unexpectedly matches"
            )


def load_policy_text(text: str, *, source: str = "<policy>") -> tuple[PrefixRule, ...]:
    """Parse and self-test a TOML policy document."""

    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ExecPolicyError(f"{source}: invalid TOML: {exc}") from exc

    # ``[[rules]]`` for ``[[rule]]`` would otherwise be a file with no rules.
    unknown = sorted(set(document) - {"rule"})
    if unknown:
        raise ExecPolicyError(
            f"{source}: unknown key {unknown[0]!r}; rules are written as "
            "`[[rule]]` tables"
        )
    raw_rules = document.get("rule", ())
    if not isinstance(raw_rules, (list, tuple)):
        raise ExecPolicyError(f"{source}: `rule` must be an array of tables")
    return tuple(_parse_rule(raw, index) for index, raw in enumerate(raw_rules))


def _read_policy(path: str | os.PathLike[str]) -> str:
    """The text of a policy file. A byte order mark some editors add is not
    part of it."""

    return Path(path).read_text(encoding="utf-8-sig")


def load_policy_file(path: str | os.PathLike[str]) -> tuple[PrefixRule, ...]:
    """Read, parse and self-test the policy file at ``path``."""

    try:
        text = _read_policy(path)
    except (OSError, UnicodeError) as exc:
        raise ExecPolicyError(f"{path}: cannot read policy file: {exc}") from exc
    return load_policy_text(text, source=str(path))


@dataclass(frozen=True, slots=True)
class _NamedPolicy:
    """The file :data:`POLICY_ENV` names, as it loaded."""

    path: str
    rules: tuple[PrefixRule, ...] = ()
    problem: str | None = None  # why its rules could not be loaded


# What the file's text loaded as, keyed on what tells one version of the file
# from the next: an edited policy is picked up without restarting the process,
# and the common case (unchanged file, many shell calls) parses once, whether
# or not it loads. A file that could not be read is not kept: the next call
# tries again, so a passing error or a permission since put right is not
# remembered.
_Version = tuple[int, int, int, int]
_CACHE: dict[tuple[str, _Version], _NamedPolicy] = {}

# path -> the problem last logged for it, so a broken file is named once per
# problem and not on every shell call.
_REPORTED: dict[str, object] = {}


def _named_policy() -> _NamedPolicy | None:
    """The file :data:`POLICY_ENV` names as it loads now; ``None`` when unset."""

    path = os.environ.get(POLICY_ENV, "").strip()
    if not path:
        return None
    try:
        stat = os.stat(path)
        version = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino)
        cached = _CACHE.get((path, version))
        if cached is not None:
            return cached
        text = _read_policy(path)
    except OSError as exc:
        why = exc.strerror or type(exc).__name__
        return _not_loaded(path, f"cannot read it: {why}", seen=why)
    except UnicodeError:
        named = _not_loaded(path, "it is not UTF-8 text", seen=version)
    else:
        try:
            named = _NamedPolicy(path, load_policy_text(text, source=path))
        except ExecPolicyError as exc:
            named = _not_loaded(path, str(exc), seen=version)
        except Exception as exc:  # noqa: BLE001 - a shape the checks did not foresee
            named = _not_loaded(path, f"{type(exc).__name__}: {exc}", seen=version)
        else:
            _REPORTED.pop(path, None)
    _CACHE.clear()
    _CACHE[(path, version)] = named
    return named


def _not_loaded(path: str, problem: str, *, seen: object) -> _NamedPolicy:
    """The named file with no rules, its problem logged once per ``seen``."""

    problem = problem.removeprefix(f"{path}: ")
    if len(problem) > _PROBLEM_MAX_CHARS:
        problem = problem[:_PROBLEM_MAX_CHARS] + "…"
    if _REPORTED.get(path) != seen:
        _REPORTED[path] = seen
        logging.getLogger(__name__).warning(
            "The command policy file %s could not be loaded (%s). Until it is "
            "fixed, every shell command asks for approval first.",
            path,
            problem,
        )
    return _NamedPolicy(path, problem=problem)


def active_policy() -> tuple[PrefixRule, ...]:
    """The rules of the policy :data:`POLICY_ENV` names.

    ``()`` when the variable is unset, and when the file cannot be read or
    does not pass its own tests; :func:`words_decision` tells those apart.
    """

    named = _named_policy()
    return named.rules if named is not None else ()


def words_decision(words: Sequence[str]) -> tuple[str, str] | None:
    """What the named policy decides for the argv ``words`` of one command.

    ``(FORBID, reason)`` or ``(PROMPT, reason)``; ``None`` when no rule
    matches, the rule allows, or no policy is named. The reason is written
    for the user who reads the approval prompt or the refusal.

    ``words`` are read as :func:`command_words` reads them. A policy file
    that cannot be loaded asks about every command (see the module
    docstring); the problem is also logged, once per version of the file.
    """

    named = _named_policy()
    if named is None:
        return None
    if named.problem is not None:
        return PROMPT, (
            f"The command policy file {named.path} could not be loaded "
            f"({named.problem}). Every command asks first until whoever keeps "
            "that file has fixed it."
        )
    found = _strictest(command_words(words), named.rules)
    if found is None or found[0].decision not in (FORBID, PROMPT):
        return None
    rule, prefix = found
    name = f"`{' '.join(prefix)}`"
    why = f": {rule.justification}" if rule.justification else "."
    if rule.decision == FORBID:
        return FORBID, f"Blocked by the command policy rule {name}{why}"
    return PROMPT, f"The command policy rule {name} asks before this runs{why}"


def command_decision(command: str) -> tuple[str, str] | None:
    """:func:`words_decision` for the first simple command of ``command``."""

    if not os.environ.get(POLICY_ENV, "").strip():
        return None  # before the command is looked at: no policy, no work
    return words_decision(tokenize(command) or ())


def active_command_policy() -> Callable[[Sequence[str]], tuple[str, str] | None] | None:
    """:func:`words_decision` when :data:`POLICY_ENV` names a file, else ``None``.

    For the permission engine and the approval scopes, which are handed the
    policy as a value and do not read the environment themselves.
    """

    return words_decision if os.environ.get(POLICY_ENV, "").strip() else None


def forbid_reason(command: str) -> str | None:
    """Why ``command`` is forbidden by the named policy, else ``None``.

    Only ``forbid`` is reported: the shallow screen may add a block but must
    never be the thing that grants one, and it is not where a command asks.
    """

    decision = command_decision(command)
    if decision is None or decision[0] != FORBID:
        return None
    return decision[1]
