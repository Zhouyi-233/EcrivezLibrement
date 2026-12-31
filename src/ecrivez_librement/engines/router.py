"""Pluggable recognition backend router (VLM-first with custom backend extension API)."""

from __future__ import annotations

from collections.abc import Callable

from ..config import AppConfig
from .base import RecognizerBackend
from .openai_vlm import OpenAICompatibleVLMBackend

ENGINE_VLM = "vlm"

BackendFactory = Callable[[AppConfig], RecognizerBackend]
_CUSTOM_BACKENDS: dict[str, BackendFactory] = {}


def register_backend(name: str, factory: BackendFactory) -> None:
    """Register a custom RecognizerBackend factory for plugins or extensions."""
    key = (name or "").strip()
    if not key or key == ENGINE_VLM:
        raise ValueError("Custom backend name must be non-empty and not 'vlm'.")
    _CUSTOM_BACKENDS[key] = factory


def unregister_backend(name: str) -> None:
    """Remove a previously registered custom backend."""
    _CUSTOM_BACKENDS.pop((name or "").strip(), None)


def list_registered_backends() -> list[str]:
    """Return available backend keys, always starting with 'vlm'."""
    return [ENGINE_VLM, *sorted(_CUSTOM_BACKENDS.keys())]


def create_backend(config: AppConfig) -> RecognizerBackend:
    engine_key = (config.engine_type or ENGINE_VLM).strip()
    factory = _CUSTOM_BACKENDS.get(engine_key)
    if factory is not None:
        return factory(config)
    return OpenAICompatibleVLMBackend(config)


def backend_display_label(config: AppConfig, fallback_unset: str = "no model") -> str:
    engine_key = (config.engine_type or ENGINE_VLM).strip()
    if engine_key in _CUSTOM_BACKENDS:
        return engine_key
    return config.model or fallback_unset
