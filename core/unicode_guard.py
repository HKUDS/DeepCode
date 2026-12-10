"""Invisible-instruction guard for Skill text.

Skills are supply-chain input: a reviewed ``SKILL.md`` can still carry
instructions the reviewer cannot see. The best-documented carrier is the
Unicode Tag block (U+E0000-U+E007F): its code points render as nothing but map
one-to-one onto ASCII, so ``U+E0041`` is an invisible ``A`` and a run of them is
a hidden sentence that several model families have been shown to follow.

This module is the single source of truth for:

* :func:`scan_text` - findings for the audit/scan CLI (tag runs are decoded);
* :func:`strip_instruction_chars` - the runtime defence used by the Skill
  parser: Unicode Tag characters and bidi controls are removed before the text
  becomes model-visible instructions.

What is deliberately *not* stripped at runtime: zero-width characters and
variation selectors. They have legitimate uses (ZWJ emoji sequences, Indic and
Arabic orthography, emoji presentation selectors), so removing them silently
would corrupt normal Skills. They are reported by the scanner instead, and the
tag/bidi classes carry the actual instruction channel.

Severity follows the disclosure's own calibration: a consecutive Tag run is
where a real sentence lives, so runs are escalated; a lone Tag code point is
still high because nothing legitimate emits one in prose.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

TAG_FIRST = 0xE0000
TAG_LAST = 0xE007F
# A run this long encodes at least a short word; the referenced scanner treats
# >10 as critical, but any decodable run is already an instruction carrier.
TAG_CRITICAL_RUN = 4

BIDI_CONTROLS = frozenset(
    {0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)}
)
ZERO_WIDTH = frozenset(
    {0x200B, 0x200C, 0x200D, 0x2060, 0x2061, 0x2062, 0x2063, 0x2064, 0xFEFF}
)
VARIATION_SELECTORS = frozenset({*range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0)})

_STRIP = frozenset({*range(TAG_FIRST, TAG_LAST + 1), *BIDI_CONTROLS})

_SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}

# Characters that are near-indistinguishable from a Latin letter. This is the
# attack alphabet; a Greek pi in a math note is not a homoglyph, and treating
# every mixed-script token as suspicious made legitimate bilingual/math text
# fail the scanner (2026-12-01: harmony-next's Decimal reference).
_CONFUSABLE_CHARS = frozenset(
    {
        # Cyrillic lowercase / uppercase lookalikes
        "\u0430",
        "\u0435",
        "\u043e",
        "\u0440",
        "\u0441",
        "\u0443",
        "\u0445",
        "\u0456",
        "\u0458",
        "\u0455",
        "\u0410",
        "\u0415",
        "\u041e",
        "\u0420",
        "\u0421",
        "\u0423",
        "\u0425",
        "\u0406",
        "\u0408",
        "\u0405",
        # Greek lowercase lookalikes
        "\u03b1",
        "\u03bf",
        "\u03c1",
        "\u03bd",
        "\u03b9",
        "\u03ba",
        "\u03c4",
        "\u03c5",
        "\u03c7",
        # Greek uppercase lookalikes
        "\u0391",
        "\u0392",
        "\u0395",
        "\u0396",
        "\u0397",
        "\u0399",
        "\u039a",
        "\u039c",
        "\u039d",
        "\u039f",
        "\u03a1",
        "\u03a4",
        "\u03a5",
        "\u03a7",
    }
)
_LATIN = "LATIN"


@dataclass(frozen=True)
class Finding:
    """One suspicious code point / run in a text."""

    line: int
    column: int
    category: str
    severity: str
    codepoint: str
    detail: str
    decoded: str = ""

    def as_dict(self) -> dict:
        return {
            "line": self.line,
            "column": self.column,
            "category": self.category,
            "severity": self.severity,
            "codepoint": self.codepoint,
            "detail": self.detail,
            "decoded": self.decoded,
        }


def is_tag(char: str) -> bool:
    return TAG_FIRST <= ord(char) <= TAG_LAST


def tag_run_text(run: str) -> str:
    """Decode a run of Unicode Tag characters into the ASCII it hides."""
    return "".join(chr(ord(ch) - TAG_FIRST) for ch in run)


def _category(char: str) -> tuple[str, str, str] | None:
    """(category, severity, detail) for a suspicious char, else None."""
    value = ord(char)
    if TAG_FIRST <= value <= TAG_LAST:
        return ("unicode-tag", "high", "invisible Tag code point (maps to ASCII)")
    if value in BIDI_CONTROLS:
        return (
            "bidi-control",
            "high",
            "bidirectional control can reorder visible text",
        )
    if value in ZERO_WIDTH:
        return (
            "zero-width",
            "low",
            "zero-width character (legit in emoji/orthography)",
        )
    if value in VARIATION_SELECTORS:
        return ("variation-selector", "info", "variation selector (legit after emoji)")
    if value < 0x20 and char not in "\t\n\r":
        return ("c0-control", "medium", "literal control character")
    return None


def _script_of(char: str) -> str | None:
    """Return LATIN / CYRILLIC / GREEK for a letter, else None."""
    if not char.isalpha():
        return None
    name = unicodedata.name(char, "")
    for script in (_LATIN, "CYRILLIC", "GREEK"):
        if name.startswith(script):
            return script
    return None


def _scan_mixed_script(text: str) -> list[Finding]:
    """Flag tokens that mix Latin with a confusable script.

    Token-level is the deliberate boundary: "hello Привет" is two words in two
    scripts (legitimate), while "pаypal" is one word whose second letter is
    Cyrillic (an attack). Flagging at document level would make every bilingual
    file a finding.
    """
    findings: list[Finding] = []
    line, column = 1, 1
    token: list[tuple[str, int, int]] = []

    def flush() -> None:
        if not token:
            return
        scripts = {script for _ch, _ln, _co in token if (script := _script_of(_ch))}
        confusable = [(ch, ln, co) for ch, ln, co in token if ch in _CONFUSABLE_CHARS]
        if _LATIN in scripts and confusable:
            ch, ln, co = confusable[0]
            word = "".join(item[0] for item in token)
            findings.append(
                Finding(
                    ln,
                    co,
                    "mixed-script",
                    "medium" if len(confusable) == 1 else "high",
                    f"U+{ord(ch):04X}",
                    f"token {word!r} mixes Latin with a confusable letter "
                    f"({len(confusable)} confusable char(s))",
                )
            )
        token.clear()

    for char in text:
        if char == "\n":
            flush()
            line += 1
            column = 1
            continue
        if char.isalpha():
            token.append((char, line, column))
        else:
            flush()
        column += 1
    flush()
    return findings


def scan_text(text: str, *, source: str = "") -> list[Finding]:
    """Return findings for one text, decoding consecutive Tag runs.

    ``source`` is accepted for call-site symmetry with the scanner; findings
    do not embed it so callers can group by file themselves.
    """
    del source
    findings: list[Finding] = []
    line, column = 1, 1
    i = 0
    while i < len(text):
        char = text[i]
        if char == "\n":
            line += 1
            column = 1
            i += 1
            continue
        if char == "\r":
            column += 1
            i += 1
            continue
        hit = _category(char)
        if hit is None:
            column += 1
            i += 1
            continue
        category, severity, detail = hit
        if category == "unicode-tag":
            start = i
            while i < len(text) and is_tag(text[i]):
                i += 1
            run = text[start:i]
            decoded = tag_run_text(run)
            if len(run) >= TAG_CRITICAL_RUN:
                severity = "critical"
                detail = f"consecutive Unicode Tag run (len {len(run)}) decodes to hidden ASCII"
            else:
                detail = f"Unicode Tag code point; run decodes to {decoded!r}"
            findings.append(
                Finding(
                    line,
                    column,
                    category,
                    severity,
                    f"U+{ord(run[0]):04X}",
                    detail,
                    decoded,
                )
            )
            column += len(run)
            continue
        findings.append(
            Finding(line, column, category, severity, f"U+{ord(char):04X}", detail)
        )
        column += 1
        i += 1
    findings.extend(_scan_mixed_script(text))
    findings.sort(key=lambda item: (item.line, item.column))
    return findings


def strip_instruction_chars(text: str) -> tuple[str, int]:
    """Remove Unicode Tag characters and bidi controls.

    Returns ``(cleaned, removed)``. Zero-width and variation selectors are kept:
    they have legitimate uses, and the tag/bidi classes are the ones that carry
    instructions. Callers should surface ``removed`` as a warning rather than
    failing the Skill - an existing good Skill that happens to contain a Tag
    code point should still load, but never with the hidden text intact.
    """
    if not text:
        return text, 0
    kept: list[str] = []
    removed = 0
    for char in text:
        if ord(char) in _STRIP:
            removed += 1
            continue
        kept.append(char)
    return "".join(kept), removed


def normalize_for_display(text: str) -> str:
    """NFKC + explicit escapes, for findings and tests without terminal tricks."""
    return unicodedata.normalize("NFKC", text)


def has_high_severity(findings: list[Finding]) -> bool:
    return any(_SEVERITY_RANK.get(f.severity, 0) >= 3 for f in findings)
