"""Base interfaces, prompt engineering, and output sanitization."""

from __future__ import annotations

import re
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass

MODE_MULTILINGUAL = "multilingual"
MODE_MATH_LATEX = "math_latex"

_THINK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"^```(?:[a-zA-Z0-9_-]+[ \t]*\r?\n|\r?\n)?(.*?)\r?\n?```$", re.DOTALL)
_PREFIX_RE = re.compile(
    r"^(?:识别结果|转写结果|结果|输出|transcription|recognized\s*text|output|latex)\s*[:：]\s*",
    re.IGNORECASE,
)

# FROZEN (v1.x maintenance policy): do not endlessly append model-specific phrases here;
# address chattiness of future models via prompts or model selection instead.
# VLM refusal / prompt-echo / blank-image meta-responses that must NEVER be injected into user apps
_REFUSAL_META_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Exact empty/blank placeholders (never match bare words like "empty"/"none"/"blank")
    re.compile(r'^(?:""|\'\'|``|\(\s*\)|\[\s*\])$'),
    re.compile(
        r"^[\(\[\<]\s*(?:empty(?:\s+string)?|blank(?:\s+image)?|no\s+(?:legible\s+)?(?:text|writing|handwriting)|unreadable|illegible|nothing)\s*[\)\]\>]$",
        re.IGNORECASE,
    ),
    re.compile(r"^(?:output\s+an?\s+)?empty\s+string\.?$", re.IGNORECASE),
    # English OCR refusal / no-legible-writing replies (including echoes of system prompt rule 4)
    re.compile(
        r"^(?:there\s+(?:is|are)\s+)?no\s+"
        r"(?:legible\s+|readable\s+|recognizable\s+|visible\s+|handwritten\s+|clear\s+)?"
        r"(?:writing|text|handwriting|characters?|content|words?|formula|math|equation|expression)"
        r"(?:\s+(?:is|was|are|were))?"
        r"(?:\s+(?:present|found|detected|visible|recognizable|legible|readable|shown))?"
        r"(?:\s+in\s+(?:the|this)\s+image)?\s*[.!。]?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:the|this)\s+image\s+"
        r"(?:is\s+(?:blank|empty)|(?:contains?|has|shows?)\s+no\s+"
        r"(?:legible\s+|readable\s+|recognizable\s+|visible\s+|handwritten\s+)?"
        r"(?:writing|text|handwriting|characters?|content|formula|equation))"
        r"[^.!?\n]{0,40}[.!。]?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:(?:i\s+)?(?:cannot|can't|am\s+unable\s+to|could\s+not)|unable\s+to)\s+"
        r"(?:read|recognize|transcribe|decipher|identify|detect)\s+"
        r"(?:any\s+|the\s+|this\s+)?(?:legible\s+|readable\s+|handwritten\s+)?"
        r"(?:writing|text|handwriting|characters?|formula|equation|image)"
        r"[^.!?\n]{0,40}[.!。]?$",
        re.IGNORECASE,
    ),
    re.compile(r"^nothing\s+to\s+(?:transcribe|read|recognize)\.?$", re.IGNORECASE),
    # Chinese OCR refusal / blank-image replies
    re.compile(
        r"^(?:图片中|图像中|图中)?(?:没有|无)(?:检测到|发现|识别到)?(?:任何)?"
        r"(?:可读|可识别|清晰|有效)?(?:的)?(?:手写)?(?:文字|字迹|内容|公式|文本)[。！!.?？]?$"
    ),
    re.compile(
        r"^(?:空白图片|空白图像|空字符串|无法识别(?:该|此)?(?:图片|图像|内容|字迹|文字|公式)?)[。！!.?？]?$"
    ),
    # French OCR refusal replies
    re.compile(
        r"^(?:il\s+n['’]y\s+a\s+)?(?:aucun\s+texte|aucune\s+écriture)\s+"
        r"(?:lisible|détectée?|présente?|reconnaissable)(?:\s+n['’]est\s+présente?)?\.?$",
        re.IGNORECASE,
    ),
)


# Multi-line/verbose VLM meta-refusal phrases that echo our system prompt instead of transcribing
_VERBOSE_REFUSAL_MARKERS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:not\s+part\s+of|outside)\s+the\s+enabled\s+scripts\b", re.IGNORECASE),
    re.compile(
        r"\b(?:per\s+the\s+rules|according\s+to\s+the\s+rules)\b.{0,40}\boutput\s+(?:nothing|an?\s+empty\s+string)\b",
        re.IGNORECASE | re.DOTALL,
    ),
    re.compile(r"\b(?:i\s+must|should)\s+output\s+(?:nothing|an?\s+empty\s+string)\b", re.IGNORECASE),
)


def is_refusal_or_empty_meta(text: str) -> bool:
    """Return True if model output is an OCR refusal / blank-image / prompt-echo meta-message."""
    cleaned = (text or "").strip()
    if not cleaned:
        return True
    if any(pat.search(cleaned) for pat in _VERBOSE_REFUSAL_MARKERS):
        return True
    if len(cleaned) > 160 or "\n" in cleaned:
        return False
    # Strip a single pair of surrounding quotes if the model wrapped its own refusal
    if len(cleaned) >= 4 and cleaned[0] == cleaned[-1] and cleaned[0] in ('"', "'"):
        inner = cleaned[1:-1].strip()
        if any(pat.match(inner) for pat in _REFUSAL_META_PATTERNS):
            return True
    return any(pat.match(cleaned) for pat in _REFUSAL_META_PATTERNS)


@dataclass
class RecognitionResult:
    text: str
    raw_text: str
    latency_ms: float
    model: str


SCRIPT_PROMPT_LABELS: dict[str, str] = {
    "zh_hans": "Simplified Chinese (简体中文)",
    "zh_hant": "Traditional Chinese (繁體中文)",
    "fr": "French (é è ê ë à â ç î ï ô ù û ü œ æ)",
    "eo": "Esperanto (ĉ ĝ ĥ ĵ ŝ ŭ Ĉ Ĝ Ĥ Ĵ Ŝ Ŭ)",
    "en": "English",
    "ja": "Japanese (日本語: 漢字・ひらがな・カタカナ)",
}


DIAERESIS_VISUAL_HINT = (
    "Hint: Two horizontal dots (¨) were drawn above a letter. "
    "If Latin, keep the diaeresis (ï, ë, ü; e.g., maïs, Noël) and do not simplify to plain ASCII."
)

_ESPERANTO_EXTRA_CHARS = frozenset("ĈĉĜĝĤĥĴĵŜŝŬŭ")
_FRENCH_LATIN_EXTRA_CHARS = frozenset(
    "ÀÂÄÆÇÉÈÊËÎÏÔÖŒÙÛÜŸàâäæçéèêëîïôöœùûüÿ"
)


def _is_cyrillic(ch: str) -> bool:
    cp = ord(ch)
    return (0x0400 <= cp <= 0x052F) or (0x2DE0 <= cp <= 0x2DFF) or (0xA640 <= cp <= 0xA69F)


def _is_cjk_hanzi(ch: str) -> bool:
    cp = ord(ch)
    return (
        (0x3400 <= cp <= 0x4DBF)
        or (0x4E00 <= cp <= 0x9FFF)
        or (0xF900 <= cp <= 0xFAFF)
    )


def _is_kana(ch: str) -> bool:
    cp = ord(ch)
    return (
        (0x3040 <= cp <= 0x309F)
        or (0x30A0 <= cp <= 0x30FF)
        or (0x31F0 <= cp <= 0x31FF)
        or (0xFF65 <= cp <= 0xFF9F)
    )


def _is_ascii_latin(ch: str) -> bool:
    cp = ord(ch)
    return (0x41 <= cp <= 0x5A) or (0x61 <= cp <= 0x7A)


def find_forbidden_script_chars(
    text: str,
    selected_scripts: list[str] | tuple[str, ...] | None,
    custom_languages_hint: str = "",
) -> list[str]:
    """Return unique letters in `text` that belong to scripts not enabled by the user.

    Disabled automatically when `custom_languages_hint` is non-empty (user opted into
    custom languages) or when `selected_scripts` is empty.
    """
    if not text or (custom_languages_hint or "").strip():
        return []
    enabled = {code for code in (selected_scripts or []) if code in SCRIPT_PROMPT_LABELS}
    if not enabled:
        return []

    allow_cjk = bool(enabled & {"zh_hans", "zh_hant", "ja"})
    allow_kana = "ja" in enabled
    allow_fr = "fr" in enabled
    allow_eo = "eo" in enabled

    forbidden: list[str] = []
    seen: set[str] = set()
    for ch in text:
        if ch in seen:
            continue
        cat = unicodedata.category(ch)
        if not cat.startswith("L"):
            # Digits, punctuation, whitespace, math/currency symbols are always allowed
            continue

        allowed = False
        if _is_ascii_latin(ch):
            # Basic ASCII letters stay allowed even in Chinese-only mode (e.g., OK / AI / cm)
            allowed = True
        elif ch in _ESPERANTO_EXTRA_CHARS:
            allowed = allow_eo
        elif ch in _FRENCH_LATIN_EXTRA_CHARS:
            allowed = allow_fr
        elif _is_cjk_hanzi(ch):
            allowed = allow_cjk
        elif _is_kana(ch):
            allowed = allow_kana
        else:
            # Any other script letter (Cyrillic, Arabic, Greek, Hangul, Thai, Vietnamese, etc.)
            allowed = False

        if not allowed:
            seen.add(ch)
            forbidden.append(ch)
    return forbidden


def build_script_correction_prompt(
    bad_text: str,
    forbidden_chars: list[str],
    selected_scripts: list[str] | tuple[str, ...] | None,
    visual_hints: list[str] | tuple[str, ...] | None = None,
) -> str:
    """Build a single-turn corrective user prompt that breaks wrong-script anchoring."""
    enabled = [code for code in (selected_scripts or []) if code in SCRIPT_PROMPT_LABELS]
    enabled_desc = ", ".join(SCRIPT_PROMPT_LABELS[c] for c in enabled) or "enabled scripts"
    has_cyrillic = any(_is_cyrillic(ch) for ch in forbidden_chars)
    sample_bad = (bad_text or "").strip()[:24]

    parts: list[str] = []
    if has_cyrillic:
        msg = (
            f"CRITICAL CORRECTION: '{sample_bad}' uses forbidden Cyrillic/Russian letters. "
            "Russian/Cyrillic is NOT enabled. "
        )
        if "fr" in enabled:
            msg += (
                "Re-read these exact handwritten strokes strictly as French/English Latin cursive "
                "(note: French cursive p/e/u/r often resemble Russian р/е/ш/ч)"
            )
            if "zh_hans" in enabled or "zh_hant" in enabled:
                msg += " or Chinese"
            msg += ". "
        else:
            msg += f"Re-read the strokes strictly within: {enabled_desc}. "
        msg += "NEVER output Cyrillic letters. Output ONLY valid characters from the enabled scripts:"
        parts.append(msg)
    else:
        bad_chars_str = "".join(forbidden_chars[:8])
        parts.append(
            f"CRITICAL CORRECTION: '{sample_bad}' contains forbidden characters ({bad_chars_str}) "
            f"outside the enabled scripts ({enabled_desc}). "
            "Re-transcribe the exact strokes strictly using ONLY characters from the enabled scripts:"
        )

    if visual_hints:
        for hint in visual_hints:
            h_clean = (hint or "").strip()
            if h_clean:
                parts.append(h_clean)
    return "\n".join(parts)


def build_allowed_gbnf_grammar(
    selected_scripts: list[str] | tuple[str, ...] | None,
    custom_languages_hint: str = "",
) -> str | None:
    """Build a llama.cpp GBNF whitelist grammar matching enabled scripts (or None if unrestricted)."""
    if (custom_languages_hint or "").strip():
        return None
    enabled = {code for code in (selected_scripts or []) if code in SCRIPT_PROMPT_LABELS}
    if not enabled:
        return None

    # Always allow newline, basic printable ASCII, common typographic punctuation & Euro/degree signs
    ranges = [
        r"\x0A\x20-\x7E",
        r"\u00A0\u00AB\u00B0\u00BB\u2010-\u2026\u20AC",
    ]
    if "fr" in enabled:
        ranges.append(r"\u00C0-\u00FF\u0152\u0153\u0178")
    if "eo" in enabled:
        ranges.append(r"\u0108\u0109\u011C\u011D\u0124\u0125\u0134\u0135\u015C\u015D\u016C\u016D")
    if enabled & {"zh_hans", "zh_hant", "ja"}:
        ranges.append(r"\u3000-\u303F\u3400-\u4DBF\u4E00-\u9FFF\uFF00-\uFFEF")
    if "ja" in enabled:
        ranges.append(r"\u3040-\u30FF\u31F0-\u31FF")

    return f"root ::= [{''.join(ranges)}]*"


def build_prompts(
    mode: str,
    languages_hint: str,
    context_text: str = "",
    selected_scripts: list[str] | tuple[str, ...] | None = None,
    visual_hints: list[str] | tuple[str, ...] | None = None,
) -> tuple[str, str]:
    """Build concise (system_prompt, user_prompt) with strictly decoupled enabled scripts."""
    if mode == MODE_MATH_LATEX:
        system_prompt = (
            "You are a precise handwritten mathematics OCR engine. "
            "Convert the handwritten mathematical expression or equation in the image into clean, standard LaTeX. "
            "Rules:\n"
            "1. Output ONLY the raw LaTeX expression.\n"
            "2. Do NOT include markdown code fences, explanations, or surrounding prose.\n"
            "3. ALWAYS use standard LaTeX backslash commands (\\frac, \\sqrt, \\pm, \\int, \\sum, \\lim, \\sin, \\cos, \\log, \\ln, \\infty, \\pi, \\to, etc.) — NEVER output Unicode shortcuts (√, ±, ∫, ², π) and NEVER omit the leading backslash on operators like \\lim.\n"
            "4. Preserve mathematical symbols, fractions, integrals, limits, subscripts, and superscripts faithfully.\n"
            "5. If no legible formula is present, output literally nothing (0 characters) — NEVER write explanatory sentences."
        )
        user_prompt = "Transcribe this handwritten math formula into strict standard LaTeX:"
        return system_prompt, user_prompt

    enabled = [code for code in (selected_scripts or []) if code in SCRIPT_PROMPT_LABELS]
    hint_clean = (languages_hint or "").strip()
    if enabled:
        base_desc = ", ".join(SCRIPT_PROMPT_LABELS[c] for c in enabled)
        if not hint_clean or hint_clean == base_desc or hint_clean in base_desc:
            enabled_scripts_line = base_desc
        elif hint_clean.startswith(base_desc + ", "):
            extra_hint = hint_clean[len(base_desc) + 2 :].strip()
            enabled_scripts_line = f"{base_desc}, {extra_hint}" if extra_hint else base_desc
        else:
            enabled_scripts_line = f"{base_desc}, {hint_clean}"
    elif hint_clean:
        enabled_scripts_line = hint_clean
    else:
        enabled_scripts_line = "Any handwritten script"

    rule_3 = "3. Preserve all drawn diacritics strictly; never simplify accented words to plain ASCII"
    if "fr" in enabled:
        rule_3 += " (e.g., maïs ≠ mais, où ≠ ou, dû ≠ du)."
    else:
        rule_3 += "."

    system_prompt = "\n".join(
        [
            "Transcribe handwritten text into exact plain text.",
            "Rules:",
            "1. Output ONLY the transcribed text. No markdown, quotes, or explanations.",
            "2. Do NOT translate. Output ONLY characters from the enabled scripts (plus digits and punctuation).",
            rule_3,
            "4. If the image is blank or illegible, output literally nothing (0 characters).",
            f"Enabled scripts: {enabled_scripts_line}",
        ]
    )

    parts: list[str] = []
    cleaned_ctx = context_text.strip()
    if cleaned_ctx:
        parts.append(
            f"Recent context (weak hint only; never repeat it or override clear strokes): {cleaned_ctx[-30:]}"
        )
    if visual_hints:
        for hint in visual_hints:
            h_clean = (hint or "").strip()
            if h_clean:
                parts.append(h_clean)
    parts.append("Transcribe the handwritten text in the image:")
    return system_prompt, "\n".join(parts)


def clean_model_output(raw: str, mode: str, math_wrap: str = "inline") -> str:
    """Strip reasoning tags, chatty wrappers/code fences and apply LaTeX wrapping when requested."""
    text = (raw or "").strip()
    if not text:
        return ""

    text = _THINK_RE.sub("", text).strip()

    fence_match = _FENCE_RE.match(text)
    if fence_match:
        text = fence_match.group(1).strip()

    text = _PREFIX_RE.sub("", text).strip()

    if is_refusal_or_empty_meta(text):
        return ""

    if mode == MODE_MATH_LATEX:
        # Normalize any delimiters the model may have emitted before applying user preference
        inner = text
        for left, right in (("$$", "$$"), ("\\[", "\\]"), ("\\(", "\\)"), ("$", "$")):
            if inner.startswith(left) and inner.endswith(right) and len(inner) > len(left) + len(right):
                inner = inner[len(left) : -len(right)].strip()
                break
        if not inner:
            return ""
        if math_wrap == "inline":
            return f"${inner}$"
        if math_wrap == "block":
            return f"$${inner}$$"
        return inner

    return text


class RecognizerBackend(ABC):
    @abstractmethod
    def recognize(
        self,
        image_png: bytes,
        mode: str = MODE_MULTILINGUAL,
        languages_hint: str = "",
        context_text: str = "",
        math_wrap: str = "inline",
        selected_scripts: list[str] | None = None,
        visual_hints: list[str] | None = None,
    ) -> RecognitionResult:
        """Recognize handwritten ink from PNG bytes."""

    @abstractmethod
    def test_connection(self) -> tuple[bool, str]:
        """Verify connectivity and credentials."""
