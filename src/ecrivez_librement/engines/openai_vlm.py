"""OpenAI-compatible Vision Language Model backend (Ollama, llama.cpp, LM Studio, Cloud BYOK)."""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlparse

import httpx

from ..config import AppConfig, build_languages_description
from ..ink.renderer import png_bytes_to_data_url
from .base import (
    MODE_MULTILINGUAL,
    RecognitionResult,
    RecognizerBackend,
    build_prompts,
    clean_model_output,
)


class OpenAICompatibleVLMBackend(RecognizerBackend):
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._reasoning_effort_unsupported = False

    def _endpoint(self, suffix: str) -> str:
        base = self.config.api_base_url.strip().rstrip("/")
        if not base:
            raise ValueError("尚未配置 API Base URL，请点击右上角「设置」填写本地 Ollama 地址或云端接口。")
        if base.endswith("/chat/completions"):
            if suffix == "/chat/completions":
                return base
            base = base[: -len("/chat/completions")]
        return f"{base}{suffix}"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        key = self.config.api_key.strip()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _is_local_url(self, url: str) -> bool:
        host = (urlparse(url).hostname or "").lower()
        return host in ("localhost", "127.0.0.1", "::1")

    def _should_disable_reasoning(self, url: str) -> bool:
        if self._reasoning_effort_unsupported:
            return False
        if self.config.provider_preset == "lm_studio":
            return True
        parsed = urlparse(url)
        return self._is_local_url(url) and parsed.port == 1234

    def _make_client(self, url: str, timeout: float) -> httpx.Client:
        # Bypass Windows system HTTP proxy (Clash/v2ray/etc.) for local servers
        return httpx.Client(timeout=timeout, trust_env=not self._is_local_url(url))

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
        model = self.config.model.strip()
        if not model:
            raise ValueError("尚未配置模型名称，请先在「设置」中填写视觉模型名（如 qwen2.5vl:3b）。")

        url = self._endpoint("/chat/completions")
        active_scripts = self.config.selected_scripts if selected_scripts is None else selected_scripts
        system_prompt, user_prompt = build_prompts(
            mode=mode,
            languages_hint=languages_hint or build_languages_description(self.config),
            context_text=context_text,
            selected_scripts=active_scripts,
            visual_hints=visual_hints,
        )
        data_url = png_bytes_to_data_url(image_png)

        payload: dict[str, Any] = {
            "model": model,
            "temperature": 0.0,
            "max_tokens": 512,
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": data_url}},
                        {"type": "text", "text": user_prompt},
                    ],
                },
            ],
        }

        sent_reasoning_effort = self._should_disable_reasoning(url)
        if sent_reasoning_effort:
            # LM Studio 0.4.x + Qwen3.5: disable CoT reasoning to avoid ~15x latency & empty content
            payload["reasoning_effort"] = "none"

        t0 = time.perf_counter()
        try:
            with self._make_client(url, self.config.timeout_sec) as client:
                resp = client.post(url, headers=self._headers(), json=payload)
                if resp.status_code == 400 and sent_reasoning_effort:
                    self._reasoning_effort_unsupported = True
                    fallback_payload = dict(payload)
                    fallback_payload.pop("reasoning_effort", None)
                    resp = client.post(url, headers=self._headers(), json=fallback_payload)
        except httpx.ConnectError as exc:
            raise RuntimeError(
                f"无法连接接口 ({url})。若使用本地 LM Studio / llama.cpp / Ollama，请先确认服务已启动。"
            ) from exc
        except httpx.TimeoutException as exc:
            raise RuntimeError(
                f"识别超时（>{self.config.timeout_sec:.0f}s）。若为 LM Studio JIT 首次冷加载或大模型启动，请稍后重试或在设置中调大超时。"
            ) from exc
        except httpx.HTTPError as exc:
            raise RuntimeError(f"网络请求失败：{exc}") from exc

        latency_ms = (time.perf_counter() - t0) * 1000.0
        if resp.status_code >= 400:
            raise RuntimeError(self._format_http_error(resp))

        data = resp.json()
        raw_text = self._extract_content(data)
        cleaned = clean_model_output(raw_text, mode=mode, math_wrap=math_wrap)
        return RecognitionResult(
            text=cleaned,
            raw_text=raw_text,
            latency_ms=latency_ms,
            model=model,
        )

    def test_connection(self) -> tuple[bool, str]:
        try:
            models_url = self._endpoint("/models")
        except ValueError as exc:
            return False, str(exc)

        t0 = time.perf_counter()
        try:
            with self._make_client(models_url, min(10.0, self.config.timeout_sec)) as client:
                resp = client.get(models_url, headers=self._headers())
            elapsed = (time.perf_counter() - t0) * 1000.0
            if resp.status_code == 200:
                payload = resp.json()
                items = payload.get("data") if isinstance(payload, dict) else None
                model_ids = [m.get("id", "") for m in items if isinstance(m, dict)] if isinstance(items, list) else []
                target = self.config.model.strip()
                if target and model_ids and target not in model_ids:
                    sample = ", ".join(model_ids[:5])
                    return (
                        True,
                        f"接口连通正常（{elapsed:.0f}ms），但模型列表中未见「{target}」。可用示例：{sample}",
                    )
                return True, f"连接成功！（{elapsed:.0f}ms，检测到 {len(model_ids)} 个可用模型）"
            if resp.status_code in (401, 403):
                return False, self._format_http_error(resp)
            # Some providers disable /models; fallback to lightweight ping via /chat/completions
            chat_url = self._endpoint("/chat/completions")
            with self._make_client(chat_url, min(12.0, self.config.timeout_sec)) as client:
                ping = client.post(
                    chat_url,
                    headers=self._headers(),
                    json={
                        "model": self.config.model.strip(),
                        "max_tokens": 8,
                        "messages": [{"role": "user", "content": "ping"}],
                    },
                )
            elapsed = (time.perf_counter() - t0) * 1000.0
            if ping.status_code == 200:
                return True, f"连接成功！（chat/completions 响应 {elapsed:.0f}ms）"
            return False, self._format_http_error(ping)
        except httpx.ConnectError:
            return False, f"无法连接到 {self.config.api_base_url}，请检查地址或确认本地 Ollama / LM Studio 已运行。"
        except httpx.TimeoutException:
            return False, "连接超时，请检查网络、代理或服务状态。"
        except Exception as exc:
            return False, f"测试失败：{exc}"

    @staticmethod
    def _extract_content(data: dict[str, Any]) -> str:
        choices = data.get("choices") or []
        if not choices:
            return ""
        msg = choices[0].get("message") or {}
        content = msg.get("content", "")
        if isinstance(content, list):
            parts = [
                item.get("text", "")
                for item in content
                if isinstance(item, dict) and item.get("type") == "text"
            ]
            return "".join(parts)
        return str(content)

    @staticmethod
    def _format_http_error(resp: httpx.Response) -> str:
        detail = ""
        try:
            body = resp.json()
            if isinstance(body, dict):
                err = body.get("error")
                if isinstance(err, dict):
                    detail = err.get("message") or str(err)
                elif err:
                    detail = str(err)
        except Exception:
            detail = resp.text[:180].strip()

        if resp.status_code == 401:
            return f"认证失败 (401)：请检查 API Key 是否正确。{detail}"
        if resp.status_code == 404:
            return f"接口或模型不存在 (404)：请检查 Base URL 与模型名称。{detail}"
        if resp.status_code == 429:
            return f"请求频率受限或额度不足 (429)。{detail}"
        return f"接口返回错误 ({resp.status_code})：{detail}"
