"""OpenAI-compatible Vision Language Model backend (Ollama, llama.cpp, LM Studio, Cloud BYOK)."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from ..config import AppConfig
from ..i18n import tr
from ..ink.renderer import png_bytes_to_data_url
from ..platform.win32_secret import DPAPI_PREFIX
from .base import (
    MODE_MULTILINGUAL,
    RecognitionResult,
    RecognizerBackend,
    build_allowed_gbnf_grammar,
    build_prompts,
    build_script_correction_prompt,
    clean_model_output,
    find_forbidden_script_chars,
)


@dataclass(frozen=True)
class ProviderCapabilities:
    disable_reasoning: bool = False
    use_gbnf_grammar: bool = False
    skip_auth_on_local: bool = False


PROVIDER_CAPABILITIES: dict[str, ProviderCapabilities] = {
    "lm_studio": ProviderCapabilities(disable_reasoning=True, skip_auth_on_local=True),
    "llama_cpp": ProviderCapabilities(use_gbnf_grammar=True, skip_auth_on_local=True),
    "ollama": ProviderCapabilities(disable_reasoning=True, skip_auth_on_local=True),
    "gemini": ProviderCapabilities(disable_reasoning=True),
    "openai": ProviderCapabilities(),
    "siliconflow": ProviderCapabilities(),
    "custom": ProviderCapabilities(),
}


@dataclass
class _EndpointCompatState:
    reasoning_effort_unsupported: bool = False
    grammar_unsupported: bool = False
    use_max_completion_tokens: bool = False
    omit_temperature: bool = False


_ENDPOINT_COMPAT_CACHE: dict[tuple[str, str, str], _EndpointCompatState] = {}


def clear_endpoint_compat_cache() -> None:
    """Reset learned per-endpoint HTTP 400 compatibility flags (primarily for tests)."""
    _ENDPOINT_COMPAT_CACHE.clear()


class OpenAICompatibleVLMBackend(RecognizerBackend):
    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def _capabilities(self) -> ProviderCapabilities:
        return PROVIDER_CAPABILITIES.get(self.config.provider_preset, ProviderCapabilities())

    def _compat_state(self, url: str) -> _EndpointCompatState:
        key = (
            self.config.provider_preset,
            url.strip().rstrip("/"),
            self.config.model.strip(),
        )
        state = _ENDPOINT_COMPAT_CACHE.get(key)
        if state is None:
            if len(_ENDPOINT_COMPAT_CACHE) >= 64:
                _ENDPOINT_COMPAT_CACHE.clear()
            state = _EndpointCompatState()
            _ENDPOINT_COMPAT_CACHE[key] = state
        return state

    def _t(self, key: str, **kwargs: object) -> str:
        return tr(self.config.ui_language, key, **kwargs)

    def _endpoint(self, suffix: str) -> str:
        base = self.config.api_base_url.strip().rstrip("/")
        if not base:
            raise ValueError(self._t("err_no_base_url"))
        if base.endswith("/chat/completions"):
            if suffix == "/chat/completions":
                return base
            base = base[: -len("/chat/completions")]
        return f"{base}{suffix}"

    def _headers(self, url: str = "") -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        # Never leak cloud API keys to local loopback inference presets
        if url and self._is_local_url(url) and self._capabilities().skip_auth_on_local:
            return headers
        key = self.config.api_key.strip()
        if key and not key.startswith(DPAPI_PREFIX):
            headers["Authorization"] = f"Bearer {key}"
        return headers

    def _is_local_url(self, url: str) -> bool:
        host = (urlparse(url).hostname or "").lower()
        return host in ("localhost", "127.0.0.1", "::1")

    def _should_disable_reasoning(self, url: str) -> bool:
        if self._compat_state(url).reasoning_effort_unsupported:
            return False
        if self._capabilities().disable_reasoning:
            return True
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if host == "generativelanguage.googleapis.com" or host.endswith(".googleapis.com"):
            return True
        return self._is_local_url(url) and parsed.port in (1234, 11434)

    def _should_use_gbnf_grammar(self, url: str, mode: str) -> bool:
        if self._compat_state(url).grammar_unsupported or mode != MODE_MULTILINGUAL:
            return False
        if self._capabilities().use_gbnf_grammar:
            return True
        parsed = urlparse(url)
        return self._is_local_url(url) and parsed.port == 8080

    def _post_with_compat_fallback(
        self,
        client: httpx.Client,
        url: str,
        payload: dict[str, Any],
    ) -> httpx.Response:
        headers = self._headers(url)
        compat = self._compat_state(url)
        current_payload = dict(payload)
        resp = client.post(url, headers=headers, json=current_payload)
        for _ in range(2):
            if resp.status_code != 400:
                return resp
            err_lower = (resp.text or "").lower()
            mutated = False
            fallback_payload = dict(current_payload)

            if "max_tokens" in fallback_payload and (
                "max_completion_tokens" in err_lower
                or ("max_tokens" in err_lower and "unsupported" in err_lower)
            ):
                compat.use_max_completion_tokens = True
                fallback_payload["max_completion_tokens"] = fallback_payload.pop("max_tokens")
                mutated = True

            if "temperature" in fallback_payload and (
                "temperature" in err_lower
                and ("unsupported" in err_lower or "default" in err_lower or "not support" in err_lower)
            ):
                compat.omit_temperature = True
                fallback_payload.pop("temperature", None)
                mutated = True

            if not mutated:
                if "grammar" in fallback_payload:
                    compat.grammar_unsupported = True
                    fallback_payload.pop("grammar", None)
                    mutated = True
                if "reasoning_effort" in fallback_payload:
                    compat.reasoning_effort_unsupported = True
                    fallback_payload.pop("reasoning_effort", None)
                    mutated = True

            if not mutated:
                return resp
            current_payload = fallback_payload
            resp = client.post(url, headers=headers, json=current_payload)
        return resp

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
            raise ValueError(self._t("err_no_model"))

        url = self._endpoint("/chat/completions")
        active_scripts = self.config.selected_scripts if selected_scripts is None else selected_scripts
        custom_hint = (self.config.languages_hint or "").strip()
        system_prompt, user_prompt = build_prompts(
            mode=mode,
            languages_hint=(languages_hint or "").strip() or custom_hint,
            context_text=context_text,
            selected_scripts=active_scripts,
            visual_hints=visual_hints,
        )
        data_url = png_bytes_to_data_url(image_png)

        compat = self._compat_state(url)

        def _build_payload(prompt_text: str) -> dict[str, Any]:
            body: dict[str, Any] = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": data_url}},
                            {"type": "text", "text": prompt_text},
                        ],
                    },
                ],
            }
            if not compat.omit_temperature:
                body["temperature"] = 0.0
            if compat.use_max_completion_tokens:
                body["max_completion_tokens"] = 512
            else:
                body["max_tokens"] = 512
            if self._should_disable_reasoning(url):
                # Disable CoT thinking on LM Studio / Gemini 2.5 / Ollama Qwen3 to keep latency low
                body["reasoning_effort"] = "none"
            if self._should_use_gbnf_grammar(url, mode):
                grammar = build_allowed_gbnf_grammar(active_scripts, custom_hint)
                if grammar:
                    body["grammar"] = grammar
            return body

        t0 = time.perf_counter()
        try:
            with self._make_client(url, self.config.timeout_sec) as client:
                resp = self._post_with_compat_fallback(client, url, _build_payload(user_prompt))
                if resp.status_code >= 400:
                    raise RuntimeError(self._format_http_error(resp))

                data = resp.json()
                raw_text = self._extract_content(data)
                cleaned = clean_model_output(raw_text, mode=mode, math_wrap=math_wrap)

                # Universal forbidden-script guard (protects LM Studio / Ollama / Cloud BYOK
                # from emitting disabled scripts like Russian Cyrillic on French cursive)
                if mode == MODE_MULTILINGUAL and cleaned:
                    forbidden = find_forbidden_script_chars(cleaned, active_scripts, custom_hint)
                    if forbidden:
                        retry_prompt = build_script_correction_prompt(
                            bad_text=cleaned,
                            forbidden_chars=forbidden,
                            selected_scripts=active_scripts,
                            visual_hints=visual_hints,
                        )
                        retry_resp = self._post_with_compat_fallback(
                            client, url, _build_payload(retry_prompt)
                        )
                        if retry_resp.status_code < 400:
                            retry_raw = self._extract_content(retry_resp.json())
                            retry_cleaned = clean_model_output(
                                retry_raw, mode=mode, math_wrap=math_wrap
                            )
                            if not find_forbidden_script_chars(
                                retry_cleaned, active_scripts, custom_hint
                            ):
                                raw_text = retry_raw
                                cleaned = retry_cleaned
                            else:
                                # Hard safety net: never inject disabled-script garbage into user doc
                                raw_text = retry_raw
                                cleaned = ""
                        else:
                            cleaned = ""
        except httpx.ConnectError as exc:
            raise RuntimeError(self._t("err_connect", url=url)) from exc
        except httpx.TimeoutException as exc:
            raise RuntimeError(self._t("err_timeout", timeout=f"{self.config.timeout_sec:.0f}")) from exc
        except httpx.HTTPError as exc:
            raise RuntimeError(self._t("err_network", detail=exc)) from exc

        latency_ms = (time.perf_counter() - t0) * 1000.0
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
                resp = client.get(models_url, headers=self._headers(models_url))
            elapsed = (time.perf_counter() - t0) * 1000.0
            if resp.status_code == 200:
                payload = resp.json()
                items = payload.get("data") if isinstance(payload, dict) else None
                model_ids = [m.get("id", "") for m in items if isinstance(m, dict)] if isinstance(items, list) else []
                normalized_ids = {mid for mid in model_ids if mid} | {
                    mid.removeprefix("models/") for mid in model_ids if mid
                }
                target = self.config.model.strip()
                target_norm = target.removeprefix("models/")
                if target and model_ids and target not in normalized_ids and target_norm not in normalized_ids:
                    sample = ", ".join(model_ids[:5])
                    return (
                        True,
                        self._t(
                            "conn_ok_model_missing",
                            ms=f"{elapsed:.0f}",
                            target=target,
                            sample=sample,
                        ),
                    )
                return True, self._t("conn_ok_models", ms=f"{elapsed:.0f}", count=len(model_ids))
            if resp.status_code in (401, 403):
                return False, self._format_http_error(resp)
            # Some providers disable /models; fallback to lightweight ping via /chat/completions
            chat_url = self._endpoint("/chat/completions")
            with self._make_client(chat_url, min(12.0, self.config.timeout_sec)) as client:
                ping = client.post(
                    chat_url,
                    headers=self._headers(chat_url),
                    json={
                        "model": self.config.model.strip(),
                        "max_tokens": 8,
                        "messages": [{"role": "user", "content": "ping"}],
                    },
                )
            elapsed = (time.perf_counter() - t0) * 1000.0
            if ping.status_code == 200:
                return True, self._t("conn_ok_chat", ms=f"{elapsed:.0f}")
            return False, self._format_http_error(ping)
        except httpx.ConnectError:
            return False, self._t("conn_err_connect", url=self.config.api_base_url)
        except httpx.TimeoutException:
            return False, self._t("conn_err_timeout")
        except Exception as exc:
            return False, self._t("conn_err_failed", detail=exc)

    @staticmethod
    def _extract_content(data: dict[str, Any]) -> str:
        choices = data.get("choices") or []
        if not choices:
            return ""
        msg = choices[0].get("message") or {}
        content = msg.get("content", "")
        if content is None:
            return ""
        if isinstance(content, list):
            parts = [
                item.get("text", "")
                for item in content
                if isinstance(item, dict) and item.get("type") == "text"
            ]
            return "".join(parts)
        return str(content)

    def _format_http_error(self, resp: httpx.Response) -> str:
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

        secret = self.config.api_key.strip()
        if secret and detail:
            detail = detail.replace(secret, "***")

        if resp.status_code == 401:
            return self._t("err_http_401", detail=detail)
        if resp.status_code == 404:
            return self._t("err_http_404", detail=detail)
        if resp.status_code == 429:
            return self._t("err_http_429", detail=detail)
        return self._t("err_http_generic", code=resp.status_code, detail=detail)
