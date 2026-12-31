"""Persistent user configuration stored outside the repository."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from . import APP_SLUG
from .platform.win32_secret import decrypt_secret, encrypt_secret

DEFAULT_PRESET_ID = "lm_studio"

PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    "lm_studio": {
        "api_base_url": "http://localhost:1234/v1",
        "model": "qwen3.5-4b",
    },
    "llama_cpp": {
        "api_base_url": "http://localhost:8080/v1",
        "model": "qwen3.5-4b",
    },
    "ollama": {
        "api_base_url": "http://localhost:11434/v1",
        "model": "qwen3-vl:4b",
    },
    "siliconflow": {
        "api_base_url": "https://api.siliconflow.cn/v1",
        "model": "Qwen/Qwen2.5-VL-7B-Instruct",
    },
    "gemini": {
        "api_base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.5-flash",
    },
    "openai": {
        "api_base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
    "custom": {
        "api_base_url": "",
        "model": "",
    },
}

LEGACY_PRESET_MAP: dict[str, str] = {
    "llama.cpp (本地 Vulkan 推荐)": "llama_cpp",
    "Ollama (本地免费)": "ollama",
    "LM Studio (本地免费)": "lm_studio",
    "硅基流动 SiliconFlow": "siliconflow",
    "Gemini (OpenAI 兼容接口)": "gemini",
    "OpenAI": "openai",
    "自定义 (Custom)": "custom",
}


SCRIPT_PRESETS: list[tuple[str, str, str]] = [
    ("zh_hans", "简体中文", "Simplified Chinese (简体中文)"),
    ("zh_hant", "繁體中文", "Traditional Chinese (繁體中文)"),
    (
        "fr",
        "Français (é è ê ë ï ü ç œ)",
        "French (é è ê ë à â ç î ï ô ù û ü œ æ)",
    ),
    (
        "eo",
        "Esperanto (ĉ ĝ ĥ ĵ ŝ ŭ)",
        "Esperanto (ĉ ĝ ĥ ĵ ŝ ŭ Ĉ Ĝ Ĥ Ĵ Ŝ Ŭ)",
    ),
    ("en", "English", "English"),
    ("ja", "日本語", "Japanese (日本語: 漢字・ひらがな・カタカナ)"),
]

DEFAULT_SCRIPTS: list[str] = ["zh_hans", "fr", "eo", "en"]


@dataclass
class AppConfig:
    engine_type: str = "vlm"  # Default "vlm"; extensible via engines.router.register_backend()
    provider_preset: str = DEFAULT_PRESET_ID
    api_base_url: str = "http://localhost:1234/v1"
    api_key: str = ""
    model: str = "qwen3.5-4b"
    llama_cpp_dir: str = ""
    llama_cpp_port: int = 8080
    llama_cpp_ctx_size: int = 2048
    ui_language: str = "zh"  # "zh" | "fr" | "en"
    mode: str = "multilingual"  # "multilingual" | "math_latex"
    selected_scripts: list[str] = field(default_factory=lambda: list(DEFAULT_SCRIPTS))
    languages_hint: str = ""  # Optional custom extra script/vocabulary hint
    auto_commit: bool = True
    debounce_ms: int = 800
    right_click_submit: bool = True
    scribble_erase: bool = True
    sound_preset: str = "ding"  # "ding" | "crystal" | "pop" | "custom" | "none"
    custom_sound_path: str = ""
    sound_volume: float = 0.72
    inject_strategy: str = "auto"  # "auto" | "unicode" | "clipboard"
    math_wrap: str = "inline"  # "inline" ($...$) | "block" ($$...$$) | "raw"
    math_auto_return: bool = False
    context_enabled: bool = False
    timeout_sec: float = 30.0
    canvas_opacity: float = 0.94
    fullscreen_opacity: float = 0.22
    fullscreen_auto_hide: bool = True
    fullscreen_click_to_place: bool = False
    debug_logging: bool = False
    canvas_width: int = 680
    canvas_height: int = 240
    canvas_x: int = -1
    canvas_y: int = -1
    ink_color: str = "#111827"
    stroke_width: float = 3.8


def build_languages_description(cfg: AppConfig) -> str:
    """Build a neutral, explicit script description from checked presets + custom hint."""
    preset_map = {code: desc for code, _label, desc in SCRIPT_PRESETS}
    parts = [preset_map[code] for code in cfg.selected_scripts if code in preset_map]
    extra = (cfg.languages_hint or "").strip()
    if extra:
        parts.append(extra)
    if not parts:
        return "Any handwritten script faithfully transcribed without coercion"
    return ", ".join(parts)


def get_config_path() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        base = Path(appdata)
    else:
        base = Path.home() / ".config"
    return base / APP_SLUG / "config.json"


def load_config(path: Path | None = None) -> AppConfig:
    cfg_path = path or get_config_path()
    if not cfg_path.exists():
        return AppConfig()
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return AppConfig()
        valid_keys = {f.name for f in fields(AppConfig)}
        filtered = {k: v for k, v in raw.items() if k in valid_keys}
        if "selected_scripts" not in filtered or not isinstance(filtered.get("selected_scripts"), list):
            filtered["selected_scripts"] = list(DEFAULT_SCRIPTS)
            # Clear legacy hardcoded French-only default hint so new checkboxes take over cleanly
            old_hint = str(filtered.get("languages_hint", ""))
            if "é/è/ê/ë/à/ç/ô/ù/œ" in old_hint:
                filtered["languages_hint"] = ""
        if filtered.get("engine_type") == "rapidocr":
            filtered["engine_type"] = "vlm"
        if "api_key" in filtered:
            filtered["api_key"] = decrypt_secret(str(filtered.get("api_key") or ""))
        raw_preset = str(filtered.get("provider_preset", ""))
        if raw_preset in LEGACY_PRESET_MAP:
            filtered["provider_preset"] = LEGACY_PRESET_MAP[raw_preset]
        elif raw_preset and raw_preset not in PROVIDER_PRESETS:
            filtered["provider_preset"] = "custom"
        return AppConfig(**filtered)
    except Exception:
        return AppConfig()


def save_config(cfg: AppConfig, path: Path | None = None) -> Path:
    cfg_path = path or get_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    data = asdict(cfg)
    data["api_key"] = encrypt_secret(str(data.get("api_key") or ""))
    cfg_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return cfg_path
