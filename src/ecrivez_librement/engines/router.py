"""Pluggable recognition backend router."""

from __future__ import annotations

from ..config import AppConfig
from .base import RecognizerBackend
from .openai_vlm import OpenAICompatibleVLMBackend
from .rapid_ocr import RapidOCRBackend

ENGINE_VLM = "vlm"
ENGINE_RAPIDOCR = "rapidocr"


def create_backend(config: AppConfig) -> RecognizerBackend:
    if (config.engine_type or ENGINE_VLM) == ENGINE_RAPIDOCR:
        return RapidOCRBackend()
    return OpenAICompatibleVLMBackend(config)


def backend_display_label(config: AppConfig, fallback_unset: str = "no model") -> str:
    if (config.engine_type or ENGINE_VLM) == ENGINE_RAPIDOCR:
        return "RapidOCR CPU"
    return config.model or fallback_unset
