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


def build_prompts(
    mode: str,
    languages_hint: str,
    context_text: str = "",
) -> tuple[str, str]:
    """Build (system_prompt, user_prompt) tuned for messy cursive or math LaTeX."""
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

    system_prompt = (
        "You are an exact, script-neutral multilingual handwriting transcription engine specialized in "
        "expressive, cursive, and messy handwriting.\n"
        "Rules:\n"
        "1. Output ONLY the exact transcribed plain text. Zero explanation, zero commentary, zero markdown fences.\n"
        "2. Do NOT assume a single default language; faithfully match whichever enabled script(s) appear in the ink and NEVER translate.\n"
        "3. Diacritics are MANDATORY — NEVER simplify accented Unicode letters into plain ASCII even if the plain word is more frequent (e.g. if two dots ¨ are drawn over a letter, keep the trema: maïs ≠ mais, Noël ≠ Noel, über ≠ uber):\n"
        "   - Distinguish circumflex (^), breve (˘), diaeresis/trema (¨), acute (´), grave (`), and cedilla (¸) strictly as drawn; a single dot or tiny flick above 'i'/'j' is plain 'i'/'j', while a clear ^ hat is 'î'.\n"
        "   - Whenever TWO separate dots (¨) appear above a letter, ALWAYS preserve the diaeresis ¨ by stroke count: 2 vertical peaks joined by a bottom U-cup (even if narrow in cursive) + ¨ = 'ü'; 1 single vertical stem + ¨ = 'ï'; curved/looped 'e' + ¨ = 'ë'.\n"
        "   - In French/Latin cursive, distinguish bottom-rounded cups ('u', 'v', 'w') from dotted 'i' and top-arched 'n'/'m'/'M': a lowercase French cursive 'u' starts with a diagonal upward lead-in stroke (trait d'attaque) on the left, curves through ONE rounded bottom U-cup to a second peak, and ends with a small bottom-right exit hook — do NOT misread that left entry stroke + cup + exit stroke as uppercase 'M' or 'W'.\n"
        "   - NEVER coerce or 'autocorrect' Esperanto letters (ĉ, ĝ, ĥ, ĵ, ŝ, ŭ) into French, German, or plain ASCII letters.\n"
        "4. If the image has no legible writing, output an empty string."
    )
    parts = [f"Enabled scripts/languages: {languages_hint or 'Multilingual handwriting'}."]
    cleaned_ctx = context_text.strip()
    if cleaned_ctx:
        parts.append(
            f"Preceding text for disambiguation ONLY (do NOT repeat it in your output): {cleaned_ctx[-30:]}"
        )
    parts.append("Transcribe the exact characters/words drawn in the image (faithfully preserving every drawn diacritic):")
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
    ) -> RecognitionResult:
        """Recognize handwritten ink from PNG bytes."""

    @abstractmethod
    def test_connection(self) -> tuple[bool, str]:
        """Verify connectivity and credentials."""
