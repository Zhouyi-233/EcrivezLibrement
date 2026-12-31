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
            "4. Preserve mathematical symbols, fractions, integrals, limits, subscripts, and superscripts faithfully."
        )
        user_prompt = "Transcribe this handwritten math formula into strict standard LaTeX:"
        return system_prompt, user_prompt

    enabled = [code for code in (selected_scripts or []) if code in SCRIPT_PROMPT_LABELS]
    hint_clean = (languages_hint or "").strip()
    if hint_clean:
        enabled_scripts_line = hint_clean
    elif enabled:
        enabled_scripts_line = ", ".join(SCRIPT_PROMPT_LABELS[c] for c in enabled)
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
            "4. If no legible writing is present, output an empty string.",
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
