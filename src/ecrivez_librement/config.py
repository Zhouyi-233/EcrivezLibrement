"""Persistent user configuration stored outside the repository."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from . import APP_SLUG

PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    "llama.cpp (本地 Vulkan 推荐)": {
        "api_base_url": "http://localhost:8080/v1",
        "model": "qwen3.5-4b",
    },
    "Ollama (本地免费)": {
        "api_base_url": "http://localhost:11434/v1",
        "model": "qwen3-vl:4b",
    },
    "LM Studio (本地免费)": {
        "api_base_url": "http://localhost:1234/v1",
        "model": "qwen2.5-vl-3b-instruct",
    },
    "硅基流动 SiliconFlow": {
        "api_base_url": "https://api.siliconflow.cn/v1",
        "model": "Qwen/Qwen2.5-VL-7B-Instruct",
    },
    "Gemini (OpenAI 兼容接口)": {
        "api_base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.5-flash",
    },
    "OpenAI": {
        "api_base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
    "自定义 (Custom)": {
        "api_base_url": "",
        "model": "",
    },
}


@dataclass
class AppConfig:
    provider_preset: str = "llama.cpp (本地 Vulkan 推荐)"
    api_base_url: str = "http://localhost:8080/v1"
    api_key: str = ""
    model: str = "qwen3.5-4b"
    ui_language: str = "zh"  # "zh" | "fr" | "en"
    mode: str = "multilingual"  # "multilingual" | "math_latex"
    languages_hint: str = "简体中文、法语草体（含重音符号 é/è/ê/ë/à/ç/ô/ù/œ 等）、英文"
    auto_commit: bool = True
    debounce_ms: int = 800
    right_click_submit: bool = True
    inject_strategy: str = "auto"  # "auto" | "unicode" | "clipboard"
    math_wrap: str = "inline"  # "inline" ($...$) | "block" ($$...$$) | "raw"
    context_enabled: bool = True
    timeout_sec: float = 20.0
    canvas_opacity: float = 0.94
    fullscreen_opacity: float = 0.22
    canvas_width: int = 680
    canvas_height: int = 240
    canvas_x: int = -1
    canvas_y: int = -1
    ink_color: str = "#111827"
    stroke_width: float = 3.8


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
        return AppConfig(**filtered)
    except Exception:
        return AppConfig()


def save_config(cfg: AppConfig, path: Path | None = None) -> Path:
    cfg_path = path or get_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(
        json.dumps(asdict(cfg), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return cfg_path
