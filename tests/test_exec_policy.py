"""Load-time self-tests and strictest-wins semantics for the exec policy."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from core.domain.execution_security import (
    ExecutionSecurityProfile,
    normalize_permission_rules,
)
from core.harness import exec_policy
from core.harness.command_guard import screen_all
from core.harness.exec_policy import (
    ALLOW,
    FORBID,
    PROMPT,
    ExecPolicyError,
    PrefixRule,
    command_decision,
    evaluate,
    forbid_reason,
    load_policy_file,
    load_policy_text,
)
from core.harness.approval_scope import is_covered, session_scope
from core.harness.permissions import (
    ApprovalPolicy,
    PermissionEngine,
    PermissionMode,
    make_engine,
)
from core.harness.policy import build_permission_engine

BASIC = """
[[rule]]
pattern = ["git", ["push", "pull"]]
decision = "prompt"
justification = "network side effect"
match = [["git", "push"], "git pull --rebase"]
not_match = [["git", "status"], "git  pullx"]
"""


def test_alternatives_and_prefix_match() -> None:
    rules = load_policy_text(BASIC)
    assert evaluate("git push origin main", rules).decision == PROMPT
    assert evaluate("git pull --rebase", rules).decision == PROMPT
    assert evaluate("git status", rules).decision is None


def test_strictest_decision_wins_regardless_of_order() -> None:
    broad = PrefixRule(
        pattern=("deploy",),
        decision=ALLOW,
        match=(("deploy", "prod"),),
    )
    narrow = PrefixRule(
        pattern=("deploy", "prod"),
        decision=FORBID,
        justification="production is not scriptable",
        match=(("deploy", "prod", "--force"),),
    )
    for rules in ([broad, narrow], [narrow, broad]):
        decision = evaluate("deploy prod --force", rules)
        assert decision.decision == FORBID
        assert decision.blocked is True
        assert decision.matched_prefix == ("deploy", "prod")


def test_a_stray_quote_is_not_a_way_past_a_rule() -> None:
    rules = load_policy_text(BASIC)
    # The shell's rules cannot split these; the words are still read.
    assert evaluate("git push # don't", rules).decision == PROMPT
    assert evaluate("git pull 'unclosed", rules).decision == PROMPT
    assert evaluate("git 'unclosed", rules).decision is None  # no rule for it
    # Quoting stuck to a word: the shell hands the program "push".
    assert evaluate("git push\\", rules).decision == PROMPT
    assert evaluate("git push'' origin main # don't", rules).decision == PROMPT
    assert evaluate('git "pu"sh # don\'t', rules).decision == PROMPT
    assert evaluate("git push`` origin", rules).decision == PROMPT
    # An expansion stuck to a word may leave the word as it is.
    for glued in ("push$X", "push${X}", 'push"$@"', "push{,}", "push*", "push$()"):
        assert evaluate(f"git {glued} origin", rules).decision == PROMPT, glued
    assert evaluate("git pushx origin", rules).decision is None


def test_a_very_long_command_is_still_read_and_quickly() -> None:
    import time

    rules = load_policy_text(BASIC)
    started = time.monotonic()

    assert evaluate("git push " + "x" * 1_000_000, rules).decision == PROMPT
    assert evaluate('git push"" ' + "y " * 20_000, rules).decision == PROMPT
    assert time.monotonic() - started < 2.0


@pytest.mark.parametrize(
    "element",
    [
        '"drop table users"',
        '"it\'s"',
        '["push", "pull --rebase"]',
        '"C:\\\\x"',
        '"$HOME"',
        '"*.py"',
    ],
)
def test_a_pattern_element_no_command_word_can_equal_is_refused(element) -> None:
    # It would pass the rule's own examples and never match a command, which
    # is read word by word.
    text = f"""
[[rule]]
pattern = ["psql", {element}]
decision = "forbid"
match = [["psql", "anything"]]
"""
    with pytest.raises(ExecPolicyError, match="must be one plain word"):
        load_policy_text(text)


def test_an_example_is_read_as_the_words_a_command_gives() -> None:
    rules = load_policy_text(
        """
[[rule]]
pattern = ["psql", "-c", "drop"]
decision = "forbid"
match = [["psql", "-c", "drop table users"], "psql -c 'drop table users'"]
not_match = [["psql", "-c", "select 1"]]
"""
    )

    assert rules[0].match == (("psql", "-c", "drop", "table", "users"),) * 2
    assert evaluate("psql -c 'drop table users'", rules).decision == FORBID


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (BASIC.replace("[[rule]]", "[[rules]]"), "unknown key 'rules'"),
        (BASIC.replace("decision =", "decison ="), "unknown key 'decison'"),
        (BASIC.replace('"prompt"', '["prompt"]'), "decision ['prompt'] must be"),
        (
            BASIC.replace(
                'match = [["git", "push"], "git pull --rebase"]', "match = 5"
            ),
            "rule[0].match: must be a list of examples",
        ),
        (BASIC + "\nversion = 2\n", "unknown key"),
    ],
)
def test_a_file_that_would_load_as_something_else_is_refused(text, problem) -> None:
    # Each of these used to load: as no rules, as a rule that allows, or as
    # an error other than the one a policy file reports.
    with pytest.raises(ExecPolicyError) as raised:
        load_policy_text(text)
    assert problem in str(raised.value)


def test_match_example_that_does_not_match_fails_at_load() -> None:
    broken = """
[[rule]]
pattern = ["git", "push"]
match = [["git", "pull"]]
"""
    with pytest.raises(ExecPolicyError, match="does not match the pattern"):
        load_policy_text(broken)


def test_not_match_example_that_matches_fails_at_load() -> None:
    broken = """
[[rule]]
pattern = ["git", "push"]
not_match = [["git", "push", "--force"]]
"""
    with pytest.raises(ExecPolicyError, match="unexpectedly matches"):
        load_policy_text(broken)


def test_rule_without_examples_is_rejected() -> None:
    with pytest.raises(ExecPolicyError, match="at least one"):
        load_policy_text("""
[[rule]]
pattern = ["rm"]
decision = "forbid"
""")


def test_unknown_decision_is_rejected() -> None:
    broken = """
[[rule]]
pattern = ["rm"]
decision = "maybe"
match = [["rm", "-rf", "/"]]
"""
    with pytest.raises(ExecPolicyError, match="decision"):
        load_policy_text(broken)


def test_invalid_toml_is_reported_not_swallowed() -> None:
    with pytest.raises(ExecPolicyError, match="invalid TOML"):
        load_policy_text("[[rule]\npattern = ")


def test_policy_file_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "policy.toml"
    path.write_text(BASIC, encoding="utf-8")
    rules = load_policy_file(path)
    assert evaluate("git push", rules).decision == PROMPT


def test_forbid_reason_carries_the_justification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = tmp_path / "policy.toml"
    policy.write_text(
        """
[[rule]]
pattern = ["terraform", "apply"]
decision = "forbid"
justification = "apply through the pipeline, not from an agent"
match = [["terraform", "apply", "-auto-approve"]]
not_match = [["terraform", "plan"]]
""",
        encoding="utf-8",
    )
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(policy))
    reason = forbid_reason("terraform apply -auto-approve")
    assert reason is not None
    assert "apply through the pipeline" in reason
    assert forbid_reason("terraform plan") is None


def test_unset_env_means_no_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(exec_policy.POLICY_ENV, raising=False)
    assert exec_policy.active_policy() == ()
    assert forbid_reason("terraform apply") is None


def test_active_policy_has_no_rules_for_a_file_that_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(tmp_path / "missing.toml"))
    assert exec_policy.active_policy() == ()


def test_edited_policy_is_picked_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = tmp_path / "policy.toml"
    policy.write_text(BASIC, encoding="utf-8")
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(policy))
    assert forbid_reason("git push") is None  # prompt, not forbid
    policy.write_text(
        BASIC.replace('decision = "prompt"', 'decision = "forbid"'), encoding="utf-8"
    )
    os.utime(policy, (0, 0))
    assert forbid_reason("git push") is not None


def test_command_decision_reports_forbid_and_prompt_with_their_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = tmp_path / "mixed.toml"
    policy.write_text(
        BASIC
        + """
[[rule]]
pattern = ["echo", "blocked"]
decision = "forbid"
match = [["echo", "blocked"]]
""",
        encoding="utf-8",
    )
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(policy))

    assert command_decision("git push origin main") == (
        PROMPT,
        "The command policy rule `git push` asks before this runs: network side effect",
    )
    assert command_decision("echo blocked now") == (
        FORBID,
        "Blocked by the command policy rule `echo blocked`.",
    )
    assert command_decision("git status") is None
    # The shallow screen still refuses a forbidden command, and only that.
    assert screen_all("echo blocked") is not None
    assert screen_all("echo blocked # don't") is not None
    assert screen_all("git push") is None


def _broken(tmp_path: Path) -> Path:
    broken = tmp_path / "broken.toml"
    broken.write_text(
        BASIC.replace('not_match = [["git", "status"]', 'not_match = [["git", "push"]'),
        encoding="utf-8",
    )
    return broken


def test_a_policy_file_that_cannot_be_loaded_asks_about_every_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Which commands its rules refuse is not known, and running them
    # unchecked would make damaging the file a way to switch the policy off.
    broken = _broken(tmp_path)
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(broken))

    for command in ("git push", "ls", "git push"):
        kind, reason = command_decision(command)
        assert kind == PROMPT
        assert reason == (
            f"The command policy file {broken} could not be loaded (rule[0]: "
            "`not_match` example 'git push' unexpectedly matches). Every "
            "command asks first until whoever keeps that file has fixed it."
        )
    # The screen only ever adds a refusal, and has none to add.
    assert forbid_reason("git push") is None
    assert screen_all("git push") is None
    assert exec_policy.active_policy() == ()
    # Named once per version of the file, not once per command.
    notices = [m for m in caplog.messages if "could not be loaded" in m]
    assert len(notices) == 1 and str(broken) in notices[0]


def test_a_policy_file_is_reported_each_time_it_goes_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    policy = tmp_path / "policy.toml"
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(policy))

    assert command_decision("ls")[0] == PROMPT
    assert command_decision("ls")[0] == PROMPT
    policy.write_text(BASIC, encoding="utf-8")
    assert command_decision("ls") is None  # back in force
    assert command_decision("git push")[0] == PROMPT
    policy.unlink()
    assert "could not be loaded" in command_decision("ls")[1]

    assert len([m for m in caplog.messages if "could not be loaded" in m]) == 2


@pytest.mark.parametrize(
    "content",
    [
        b"\xff\xfe not text",
        b"[[rule",
        b"rule = 3\n",
        b"[[rule]]\npattern = ['a']\nmatch = 5\n",
        b"[[rule]]\npattern = ['a']\ndecision = ['forbid']\nmatch = [['a']]\n",
        b"[[rule]]\npattern = [['a', 1]]\nmatch = [['a']]\n",
    ],
)
def test_no_shape_of_file_gets_out_as_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: bytes
) -> None:
    policy = tmp_path / "policy.toml"
    policy.write_bytes(content)
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(policy))

    kind, reason = command_decision("ls")
    assert kind == PROMPT and reason.count(str(policy)) == 1
    with pytest.raises(ExecPolicyError):
        load_policy_file(policy)
    assert screen_all("ls") is None
    engine = _engine("full_access", tmp_path)
    assert _bash(engine, "ls")[0] == "deny"  # nobody to ask there


def test_a_file_is_read_once_per_version_whether_or_not_it_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = _broken(tmp_path)
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(broken))
    reads: list[str] = []
    read = exec_policy._read_policy
    monkeypatch.setattr(
        exec_policy, "_read_policy", lambda path: reads.append(path) or read(path)
    )

    engine = _engine("ask", tmp_path, bash="allow")
    assert _bash(engine, " && ".join(["ls"] * 200))[0] == "ask"
    assert len(reads) == 1

    broken.write_text(BASIC, encoding="utf-8")  # fixed: read again, once
    assert _bash(engine, " && ".join(["ls"] * 200))[0] == "allow"
    assert len(reads) == 2


def test_a_file_that_could_not_be_read_is_tried_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # Unlike a file whose text is wrong, a read that failed says nothing
    # about the next one: a passing error must not be remembered.
    policy = tmp_path / "policy.toml"
    policy.write_text(BASIC, encoding="utf-8")
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(policy))
    read = exec_policy._read_policy
    failures = [
        OSError(24, "Too many open files"),
        PermissionError(13, "Permission denied"),
    ]

    def flaky(path):
        if failures:
            raise failures.pop()
        return read(path)

    monkeypatch.setattr(exec_policy, "_read_policy", flaky)

    assert "cannot read it: Permission denied" in command_decision("ls")[1]
    assert "cannot read it: Too many open files" in command_decision("ls")[1]
    assert command_decision("ls") is None
    assert command_decision("git push")[0] == PROMPT
    assert len([m for m in caplog.messages if "could not be loaded" in m]) == 2


def test_an_edit_that_keeps_the_size_and_time_is_seen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = tmp_path / "policy.toml"
    policy.write_text(BASIC, encoding="utf-8")
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(policy))
    assert command_decision("git push")[0] == PROMPT
    before = policy.stat()

    replacement = tmp_path / "next.toml"  # as an editor saves: a new file
    replacement.write_text(BASIC.replace('"prompt"', '"forbid"'), encoding="utf-8")
    os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
    os.replace(replacement, policy)

    after = policy.stat()
    assert (after.st_mtime_ns, after.st_size) == (before.st_mtime_ns, before.st_size)
    assert command_decision("git push")[0] == FORBID


def test_a_file_saved_with_a_byte_order_mark_loads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = tmp_path / "policy.toml"
    policy.write_bytes(b"\xef\xbb\xbf" + BASIC.encode("utf-8"))
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(policy))

    assert command_decision("git push")[0] == PROMPT
    assert load_policy_file(policy) == exec_policy.active_policy()


def test_what_a_broken_file_is_quoted_for_is_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The reason is shown in every approval and sent to the model.
    policy = tmp_path / "policy.toml"
    policy.write_text(
        BASIC.replace('"git  pullx"', '"git push ' + "s3cr3t " * 5_000 + '"'),
        encoding="utf-8",
    )
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(policy))

    kind, reason = command_decision("ls")

    assert kind == PROMPT and len(reason) < 600 + len(str(policy))


def test_an_error_nobody_foresaw_still_asks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = tmp_path / "policy.toml"
    policy.write_text(BASIC, encoding="utf-8")
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(policy))

    def bug(text, *, source):
        raise RuntimeError("parser bug")

    monkeypatch.setattr(exec_policy, "load_policy_text", bug)

    assert command_decision("ls") == (
        PROMPT,
        f"The command policy file {policy} could not be loaded (RuntimeError: "
        "parser bug). Every command asks first until whoever keeps that file "
        "has fixed it.",
    )
    assert screen_all("ls") is None


def test_without_a_policy_the_screen_does_no_work(monkeypatch) -> None:
    monkeypatch.delenv(exec_policy.POLICY_ENV, raising=False)
    monkeypatch.setattr(
        exec_policy, "tokenize", lambda command: pytest.fail("looked at the command")
    )

    assert forbid_reason("git push " + "x" * 100_000) is None
    assert forbid_reason(None) is None  # as before there was a policy to ask


# ---- the policy is applied where a shell call is permitted -------------------


POLICY = """
[[rule]]
pattern = ["terraform", "apply"]
decision = "prompt"
justification = "changes live infrastructure"
match = [["terraform", "apply", "-auto-approve"]]
not_match = [["terraform", "plan"]]

[[rule]]
pattern = ["kubectl", "delete"]
decision = "forbid"
justification = "deletions go through the release pipeline"
match = [["kubectl", "delete", "pod", "x"]]
"""
ASKS = (
    "The command policy rule `terraform apply` asks before this runs: "
    "changes live infrastructure"
)
FORBIDS = (
    "Blocked by the command policy rule `kubectl delete`: "
    "deletions go through the release pipeline"
)


@pytest.fixture
def site_policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    policy = tmp_path / "site.toml"
    policy.write_text(POLICY, encoding="utf-8")
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(policy))
    return policy


def _engine(preset: str, tmp_path: Path, **rules: object) -> PermissionEngine:
    """The engine a Turn gets under ``preset`` with the user's ``rules``."""
    return build_permission_engine(
        None,
        cwd=str(tmp_path),
        execution_security_profile=ExecutionSecurityProfile.for_preset(
            preset, permission_rules=normalize_permission_rules(rules or None)
        ),
    )


def _bash(engine: PermissionEngine, command: str) -> tuple[str, str]:
    decision, reason = engine.evaluate("bash", {"command": command})
    return decision.value, reason


@pytest.mark.parametrize(
    "command",
    [
        "terraform apply -auto-approve",
        "cd infra && terraform apply",
        "/usr/local/bin/terraform apply",
        "TF_LOG=1 terraform apply",
        "bash -c 'terraform apply'",
        "echo start; terraform apply | tee apply.log",
        'echo "$(terraform apply)"',
        "echo `terraform apply`",
        "ls\nterraform apply",
        # A quote the shell's rules cannot pair up, anywhere in the line.
        "terraform apply -auto-approve # don't worry",
        'cd . && terraform apply -var "owner=o\'brien"',
        'TF_LOG=1 terraform apply -var "msg=it\'s"',
        '/usr/local/bin/terraform apply -var "msg=it\'s"',
        "terraform apply -var x=1\\",
        # Quoting stuck to the rule's own words, on a line the shell's rules
        # cannot split (a stray quote, a last backslash, 20,000 characters).
        "terraform apply\\",
        "bash -c 'terraform apply\\'",
        "terraform apply'' -auto-approve # don't",
        pytest.param(
            'terraform apply"" -auto-approve # ' + "x" * 21_000,
            id="over-20000-characters",  # an id is printed in CI's log
        ),
    ],
)
def test_a_prompt_rule_asks_even_where_the_users_rules_allow(
    site_policy, tmp_path, command
) -> None:
    engine = _engine("ask", tmp_path, bash="allow")

    assert _bash(engine, command) == ("ask", ASKS)
    assert _bash(engine, "terraform plan")[0] == "allow"


def test_a_prompt_rule_refuses_where_nobody_can_be_asked(site_policy, tmp_path) -> None:
    full_access = _engine("full_access", tmp_path)
    unattended = make_engine(
        "default",
        rules_config={"bash": "allow"},
        cwd=str(tmp_path),
        approval_policy=ApprovalPolicy.NEVER,
        command_policy=exec_policy.active_command_policy(),
    )

    for engine in (full_access, unattended):
        assert _bash(engine, "terraform apply") == (
            "deny",
            f"{ASKS}; approval policy is never, so the request is denied",
        )
        # Other commands still run without asking.
        assert _bash(engine, "terraform plan")[0] == "allow"


@pytest.mark.parametrize(
    "command",
    [
        "kubectl delete pod web-1",
        "cd deploy && kubectl delete pod web-1",
        "kubectl delete pod web-1 # can't wait",
        "kubectl delete'' pod web-1 # don't",
        # An expansion stuck to the rule's word, which may come to nothing.
        "kubectl delete$() pod web-1",
        "kubectl delete$X pod web-1",
        "kubectl delete${X} pod web-1",
        'kubectl delete"$@" pod web-1',
        "kubectl delete{,} pod web-1",
        "kubectl delete* pod web-1",
        "cd deploy && kubectl delete`` pod web-1",
        # bash's extended patterns, switched on by an earlier line.
        "shopt -s extglob\nkubectl delete@() pod web-1",
        "kubectl delete+() pod web-1",
        "kubectl delete!(x) pod web-1",
        # With a command the policy asks about: the refusal decides.
        "terraform apply && kubectl delete pod web-1",
    ],
)
def test_a_forbid_rule_denies_every_command_of_a_line(
    site_policy, tmp_path, command
) -> None:
    for preset in ("ask", "full_access"):
        engine = _engine(preset, tmp_path, bash="allow")
        assert _bash(engine, command) == ("deny", FORBIDS)


def test_the_policy_never_loosens_the_users_own_decision(site_policy, tmp_path) -> None:
    denied = _engine("ask", tmp_path, bash={"terraform *": "deny"})
    assert _bash(denied, "terraform apply") == (
        "deny",
        "Blocked by your permission rule `bash terraform *`.",
    )
    asked = _engine("ask", tmp_path, bash={"terraform *": "ask"})
    assert _bash(asked, "terraform apply") == (
        "ask",
        "Your permission rule `bash terraform *` asks before this runs.",
    )
    # A rule of the user's that asks about another command of the line keeps
    # its reason; the call asks either way.
    other = _engine("ask", tmp_path, bash={"*": "allow", "ls*": "ask"})
    assert _bash(other, "ls && terraform apply") == (
        "ask",
        "Your permission rule `bash ls*` asks before this runs.",
    )
    # Without a rule the Ask preset asks anyway, and says why the policy cares.
    assert _bash(_engine("ask", tmp_path), "terraform apply") == ("ask", ASKS)
    assert _bash(_engine("ask", tmp_path), "terraform plan") == (
        "ask",
        "Running a command needs your approval.",
    )


def test_an_allow_rule_says_nothing_and_the_first_asking_rule_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = tmp_path / "policy.toml"
    policy.write_text(
        POLICY
        + """
[[rule]]
pattern = ["terraform", "plan"]
decision = "allow"
match = [["terraform", "plan"]]

[[rule]]
pattern = ["helm", "upgrade"]
decision = "prompt"
match = [["helm", "upgrade", "web"]]
""",
        encoding="utf-8",
    )
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(policy))
    engine = _engine("full_access", tmp_path)

    assert _bash(engine, "terraform plan")[0] == "allow"
    decision, reason = _bash(engine, "helm upgrade web && terraform apply")
    assert decision == "deny"  # nobody to ask under Full access
    assert reason.startswith("The command policy rule `helm upgrade` asks before")


def test_a_forbid_rule_decides_before_a_link_to_a_protected_file_asks(
    site_policy, tmp_path
) -> None:
    try:
        os.symlink(tmp_path / ".env", tmp_path / "video.mp4")
    except (OSError, NotImplementedError) as exc:  # Windows without privilege
        pytest.skip(f"cannot create symlink here: {exc}")
    (tmp_path / ".env").write_text("KEY=1", encoding="utf-8")
    engine = _engine("ask", tmp_path, bash="allow")

    assert _bash(engine, "cp x video.mp4")[0] == "ask"  # the link alone asks
    assert _bash(engine, "kubectl delete -f video.mp4") == ("deny", FORBIDS)


def test_the_policy_is_asked_about_shell_commands_only(tmp_path) -> None:
    asked: list[tuple[str, ...]] = []
    engine = PermissionEngine(
        mode=PermissionMode.FULL_AUTO,
        cwd=str(tmp_path),
        command_policy=lambda words: asked.append(tuple(words)),
    )

    # Another tool's argument may be called "command" and hold anything.
    engine.evaluate("write", {"file_path": "notes.md", "command": "terraform apply"})
    engine.evaluate("spawn_agent", {"task": "run terraform apply"})
    assert asked == []

    engine.evaluate("bash", {"command": "cd infra && /opt/bin/terraform apply"})
    engine.evaluate("mcp_remote_bash", {"cmd": "terraform plan"})
    assert set(asked) == {
        ("cd", "infra"),
        ("/opt/bin/terraform", "apply"),
        ("terraform", "apply"),
        ("terraform", "plan"),
    }


def test_without_a_policy_file_the_engine_has_no_command_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(exec_policy.POLICY_ENV, raising=False)

    engine = _engine("full_access", tmp_path)

    assert engine.command_policy is None
    assert _bash(engine, "terraform apply")[0] == "allow"


def _raises(words):
    raise TypeError("policy bug")


@pytest.mark.parametrize(
    ("policy", "reason"),
    [
        (
            _raises,
            "The command policy could not be asked (TypeError), so this asks first.",
        ),
        (
            lambda words: "prompt",
            "The command policy gave an answer that cannot be used, so this asks first.",
        ),
        (
            lambda words: ("allow", "fine"),
            "The command policy gave an answer that cannot be used, so this asks first.",
        ),
    ],
)
def test_a_policy_that_misbehaves_fails_closed_to_ask(policy, reason) -> None:
    engine = PermissionEngine(mode=PermissionMode.FULL_AUTO, command_policy=policy)

    assert _bash(engine, "ls") == ("ask", reason)


def test_an_earlier_always_allow_does_not_answer_the_policys_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = tmp_path / "policy.toml"
    policy.write_text(
        '[[rule]]\npattern = ["rm", "-rf"]\ndecision = "prompt"\n'
        'match = [["rm", "-rf", "build"]]\n',
        encoding="utf-8",
    )

    def scope(command: str):
        return session_scope("bash", {"command": command}, str(tmp_path))

    # "Always allow `rm …` this Session", answered for a harmless call.
    always_rm = [("bash", scope("rm notes.txt").keys)]
    assert is_covered(scope("rm -rf build"), always_rm)  # no policy: covered

    monkeypatch.setenv(exec_policy.POLICY_ENV, str(policy))
    assert is_covered(scope("rm other.txt"), always_rm)
    assert not is_covered(scope("rm -rf build"), always_rm)
    assert not is_covered(scope("cd out && rm -rf build"), always_rm)
    assert not is_covered(scope("rm -rf build # don't ask"), always_rm)
    # "Always" answered to the policy's own prompt covers that line only.
    asked = scope("  rm -rf build \n")
    assert asked.keys == ("cmd=rm -rf build",)
    # A call whose command the engine found under another key is keyed by it.
    odd = session_scope("bash", {"file_path": "rm -rf build"}, str(tmp_path))
    assert odd.keys == ("cmd=rm -rf build",)
    # A very long line is not parsed again for this: it is keyed by its text.
    long_line = "ls " + "x" * 25_000
    assert scope(long_line).keys == (f"cmd={long_line}",)
    assert is_covered(scope("rm -rf build"), [*always_rm, ("bash", asked.keys)])
    assert not is_covered(
        scope("rm -rf build dist"), [*always_rm, ("bash", asked.keys)]
    )


def test_a_line_with_a_substitution_is_not_parsed_again_for_its_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, site_policy
) -> None:
    import time

    from core.harness import approval_scope

    # The approval is written with the database held, and the engine has
    # already taken seconds over a line like this one. It is keyed by its
    # whole text whether or not the policy is asked.
    line = "echo " + "$(" * 9_990
    monkeypatch.setattr(
        approval_scope,
        "shell_command_policy_opinion",
        lambda *_: pytest.fail("parsed the line again"),
    )
    started = time.monotonic()

    scope = session_scope("bash", {"command": line}, str(tmp_path))
    odd = session_scope("bash", {"file_path": "echo `terraform apply`"}, str(tmp_path))

    assert scope.keys == (f"cmd={line}",)
    assert odd.keys == ("cmd=echo `terraform apply`",)
    assert time.monotonic() - started < 1.0


def test_shallow_screen_honours_forbid_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = tmp_path / "policy.toml"
    policy.write_text(
        """
[[rule]]
pattern = ["rm"]
decision = "allow"
match = [["rm", "-rf", "/"]]
""",
        encoding="utf-8",
    )
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(policy))
    # A policy allow must never suppress the built-in destructive screen.
    assert screen_all("rm -rf /") is not None


def test_shallow_screen_reports_the_policy_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = tmp_path / "policy.toml"
    policy.write_text(
        """
[[rule]]
pattern = ["echo", "deploy"]
decision = "forbid"
justification = "deploys go through CI"
match = [["echo", "deploy", "prod"]]
""",
        encoding="utf-8",
    )
    monkeypatch.setenv(exec_policy.POLICY_ENV, str(policy))
    reason = screen_all("echo deploy prod")
    assert reason is not None
    assert "deploys go through CI" in reason
    assert screen_all("echo hello") is None
