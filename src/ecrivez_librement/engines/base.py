"""Base interfaces, prompt engineering, and output sanitization."""

from __future__ import annotations

import re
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


@dataclass
class RecognitionResult:
    text: str
    raw_text: str
    latency_ms: float
    model: str


SCRIPT_PROMPT_RULES: dict[str, str] = {
    "zh_hans": (
        "- Simplified Chinese (简体中文): transcribe Chinese characters into standard Simplified Chinese faithfully."
    ),
    "zh_hant": (
        "- Traditional Chinese (繁體中文): transcribe Chinese characters into standard Traditional Chinese faithfully."
    ),
    "fr": (
        "- French cursive & diacritics (é, è, ê, ë, à, â, ç, î, ï, ô, ù, û, ü, œ, æ): "
        "diacritics are MANDATORY — NEVER simplify accented French words into plain ASCII even if the plain word is more frequent "
        "(e.g. keep trema ¨: maïs ≠ mais, Noël ≠ Noel; où ≠ ou, dû ≠ du). "
        "Distinguish circumflex (^: î/ê/â/ô/û), diaeresis (¨: ï/ë/ü), acute (´: é), grave (`: è/à/ù), and cedilla (¸: ç) strictly as drawn; "
        "a single dot or tiny flick above 'i'/'j' is plain 'i'/'j', while a clear ^ hat is 'î'. "
        "When TWO separate dots (¨) appear above a letter, choose the base letter by stroke count: "
        "2 vertical peaks joined by a bottom U-cup (even if narrow in cursive) + ¨ = 'ü'; "
        "1 single vertical stem + ¨ = 'ï'; curved/looped 'e' + ¨ = 'ë'. "
        "In French cursive, a lowercase 'u' starts with a diagonal upward lead-in stroke (trait d'attaque) on the left, "
        "curves through ONE rounded bottom U-cup to a second peak, and ends with a small bottom-right exit hook — "
        "do NOT misread it as uppercase 'M' or 'W'."
    ),
    "eo": (
        "- Esperanto (ĉ, ĝ, ĥ, ĵ, ŝ, ŭ, Ĉ, Ĝ, Ĥ, Ĵ, Ŝ, Ŭ): strictly preserve circumflex (^) on c/g/h/j/s "
        "and breve (˘) on u exactly as drawn; NEVER coerce Esperanto letters into French, German, or plain ASCII letters."
    ),
    "en": (
        "- English: transcribe standard Latin words and letters faithfully without adding non-English diacritics."
    ),
    "ja": (
        "- Japanese (日本語): faithfully preserve kanji, hiragana, katakana, dakuten (゛), and handakuten (゜) as drawn."
    ),
}


DIAERESIS_VISUAL_HINT = (
    "Visual hint from stroke coordinates: Two distinct horizontal floating dots (diaeresis/tréma ¨) "
    "were explicitly drawn above a letter. If this is a Latin word/letter, you MUST preserve the diaeresis ¨ "
    "(never simplify to plain ASCII like 'mais' or 'i') AND match the exact base letter by stroke shape: "
    "2 vertical peaks joined by a bottom U-cup + ¨ -> 'ü'; "
    "1 single vertical stem + ¨ -> 'ï' (e.g. maïs, naïf); "
    "curved/looped 'e' + ¨ -> 'ë' (e.g. Noël). "
    "If it is a Chinese character, transcribe normally."
)


def build_prompts(
    mode: str,
    languages_hint: str,
    context_text: str = "",
    selected_scripts: list[str] | tuple[str, ...] | None = None,
    visual_hints: list[str] | tuple[str, ...] | None = None,
) -> tuple[str, str]:
    """Build (system_prompt, user_prompt) with strictly decoupled per-script rules."""
    if mode == MODE_MATH_LATEX:
        system_prompt = (
            "You are a precise handwritten mathematics OCR engine. "
            "Convert the handwritten mathematical expression or equation in the image into clean, standard LaTeX. "
            "Rules:\n"
            "1. Output ONLY the raw LaTeX expression.\n"
            "2. Do NOT include markdown code fences, explanations, or surrounding prose.\n"
            "3. ALWAYS use standard LaTeX backslash commands (\\frac, \\sqrt, \\pm, \\int, \\sum, \\lim, \\sin, \\cos, \\log, \\ln, \\infty, \\pi, \\to, etc.) — NEVER output Unicode shortcuts (√, ±, ∫, ², π) and NEVER omit the leading backslash on operators like \\lim.\n"
            "4. Preserve mathematical symbols, fractions, integrals, limits, subscripts, and superscripts faithfully."
        )
        user_prompt = "Transcribe this handwritten math formula into strict standard LaTeX:"
        return system_prompt, user_prompt

    enabled = [code for code in (selected_scripts or []) if code in SCRIPT_PROMPT_RULES]
    rule_lines: list[str] = [
        "You are an exact, script-neutral multilingual handwriting transcription engine specialized in "
        "expressive, cursive, and messy handwriting.",
        "Rules:",
        "1. Output ONLY the exact transcribed plain text. Zero explanation, zero commentary, zero markdown fences.",
        "2. Do NOT translate. Match whichever enabled script(s) appear in the ink.",
    ]

    if enabled:
        rule_lines.append(
            "3. STRICT SCRIPT BOUNDARY: Output ONLY characters belonging to the enabled scripts below "
            "(plus standard digits and punctuation). NEVER invent or output special accented letters from disabled scripts."
        )
        rule_lines.append("Enabled script rules:")
        for code in enabled:
            rule_lines.append(SCRIPT_PROMPT_RULES[code])
        rule_lines.append("4. If the image has no legible writing, output an empty string.")
    else:
        rule_lines.append(
            "3. Preserve every drawn character and diacritic faithfully without coercing or translating."
        )
        rule_lines.append("4. If the image has no legible writing, output an empty string.")

    system_prompt = "\n".join(rule_lines)

    parts = [f"Enabled scripts/languages: {languages_hint or 'Multilingual handwriting'}."]
    if visual_hints:
        for hint in visual_hints:
            h_clean = (hint or "").strip()
            if h_clean:
                parts.append(h_clean)
    cleaned_ctx = context_text.strip()
    if cleaned_ctx:
        parts.append(
            f"Optional recent text (weak hint ONLY if strokes are genuinely ambiguous AND in the SAME language; "
            f"NEVER override clear drawn strokes and NEVER repeat it): {cleaned_ctx[-30:]}"
        )
    parts.append("Transcribe the exact characters/words drawn in the image:")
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
