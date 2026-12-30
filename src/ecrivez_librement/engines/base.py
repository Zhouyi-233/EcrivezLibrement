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
            "3. Preserve mathematical symbols, fractions, integrals, subscripts, and superscripts faithfully."
        )
        user_prompt = "Transcribe this handwritten math formula into raw LaTeX."
        return system_prompt, user_prompt

    system_prompt = (
        "You are an expert multilingual handwriting recognition engine specialized in messy, wild, "
        "expressive, and cursive handwriting (including Simplified/Traditional Chinese and French cursive "
        "with exact diacritics such as é, è, ê, ë, à, â, ç, î, ï, ô, ù, û, œ, æ).\n"
        "Rules:\n"
        "1. Output ONLY the exact transcribed plain text. Zero explanation, zero commentary, zero markdown fences.\n"
        "2. Preserve mixed languages faithfully in their original scripts; NEVER translate.\n"
        "3. Use natural spelling and linguistic context to resolve messy cursive strokes accurately.\n"
        "4. If the image has no legible writing, output an empty string."
    )
    parts = [f"Expected languages/scripts: {languages_hint or '中文、法语草体、英文'}."]
    cleaned_ctx = context_text.strip()
    if cleaned_ctx:
        parts.append(
            f"Preceding text for context disambiguation ONLY (do NOT repeat it in your output): {cleaned_ctx[-30:]}"
        )
    parts.append("Transcribe the handwriting in the image:")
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
