"""Unit tests for core non-UI modules of Écrivez Librement."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from ecrivez_librement.config import (
    AppConfig,
    build_languages_description,
    load_config,
    save_config,
)
from ecrivez_librement.engines.base import (
    MODE_MATH_LATEX,
    MODE_MULTILINGUAL,
    build_prompts,
    clean_model_output,
)
from ecrivez_librement.i18n import tr
from ecrivez_librement.ink.renderer import png_bytes_to_data_url, render_strokes_to_png
from ecrivez_librement.ink.stroke import Stroke, StrokeHistory, union_bbox


def test_stroke_history_undo_redo_and_restore() -> None:
    hist = StrokeHistory()
    s1 = Stroke()
    s1.add_point(10, 20, 0.0, 0.5)
    s1.add_point(50, 20, 0.1, 0.6)
    s2 = Stroke()
    s2.add_point(30, 5, 0.2, 0.7)
    s2.add_point(30, 45, 0.3, 0.7)

    hist.add_stroke(s1)
    hist.add_stroke(s2)
    assert hist.has_ink()
    assert union_bbox(hist.strokes) == (10, 5, 50, 45)

    assert hist.undo()
    assert len(hist.strokes) == 1
    assert hist.redo()
    assert len(hist.strokes) == 2

    snap = hist.snapshot_and_clear()
    assert len(snap) == 2
    assert not hist.has_ink()

    assert hist.restore_last_submitted()
    assert len(hist.strokes) == 2


def test_render_strokes_tight_crop_and_valid_png() -> None:
    s = Stroke()
    s.add_point(200, 100, 0.0, 0.4)
    s.add_point(260, 120, 0.1, 0.8)
    s.add_point(310, 115, 0.2, 0.6)

    png = render_strokes_to_png([s])
    assert png.startswith(b"\x89PNG\r\n\x1a\n")

    img = Image.open(io.BytesIO(png))
    assert img.width >= 64
    assert img.height >= 96
    # Verify non-white ink pixels actually exist
    extrema = img.convert("L").getextrema()
    assert extrema[0] < 100

    data_url = png_bytes_to_data_url(png)
    assert data_url.startswith("data:image/png;base64,")


def test_render_empty_strokes_raises() -> None:
    with pytest.raises(ValueError):
        render_strokes_to_png([])


def test_prompt_and_output_cleaning_multilingual() -> None:
    cfg = AppConfig(selected_scripts=["zh_hans", "fr", "eo"], languages_hint="")
    desc = build_languages_description(cfg)
    assert "Esperanto" in desc and "ĉ" in desc and "French" in desc

    sys_p, user_p = build_prompts(
        mode=MODE_MULTILINGUAL,
        languages_hint=desc,
        context_text="今天去买了",
        selected_scripts=cfg.selected_scripts,
    )
    assert "Esperanto" in sys_p and "ï" in sys_p and "ü" in sys_p
    assert "Enabled scripts:" in sys_p and "Enabled scripts" not in user_p
    assert "今天去买了" in user_p

    # Strict script decoupling: disabling Esperanto removes ALL Esperanto rules/letters
    cfg_no_eo = AppConfig(selected_scripts=["zh_hans", "fr", "en"], languages_hint="")
    sys_no_eo, user_no_eo = build_prompts(
        mode=MODE_MULTILINGUAL,
        languages_hint=build_languages_description(cfg_no_eo),
        selected_scripts=cfg_no_eo.selected_scripts,
    )
    for forbidden in ("Esperanto", "ĉ", "ĝ", "ĥ", "ĵ", "ŝ", "ŭ", "breve"):
        assert forbidden not in sys_no_eo
        assert forbidden not in user_no_eo
    assert "French" in sys_no_eo and "ü" in sys_no_eo and "maïs" in sys_no_eo

    # Disabling French removes ALL French examples/letters while keeping zh_hans + en clean
    cfg_zh_en = AppConfig(selected_scripts=["zh_hans", "en"], languages_hint="")
    sys_zh_en, user_zh_en = build_prompts(
        mode=MODE_MULTILINGUAL,
        languages_hint=build_languages_description(cfg_zh_en),
        selected_scripts=cfg_zh_en.selected_scripts,
    )
    for forbidden in ("French", "maïs", "Esperanto", "ĉ", "ü"):
        assert forbidden not in sys_zh_en
        assert forbidden not in user_zh_en

    # SCRIPT_PROMPT_LABELS is the single source of truth; custom extra hint appends without duplication
    sys_extra, _ = build_prompts(
        mode=MODE_MULTILINGUAL,
        languages_hint="German (ä ö ü ß)",
        selected_scripts=["zh_hans", "fr"],
    )
    assert "Simplified Chinese (简体中文), French (é è ê ë à â ç î ï ô ù û ü œ æ), German (ä ö ü ß)" in sys_extra
    assert "No legible writing is present" not in sys_extra
    assert "If the image is blank or illegible, output literally nothing (0 characters)." in sys_extra

    raw = "<think>Looks like French and Chinese cursive.</think>\n```text\n识别结果：un café 很好喝\n```"
    assert clean_model_output(raw, MODE_MULTILINGUAL) == "un café 很好喝"


def test_output_cleaning_math_latex_wrappers() -> None:
    raw = "```latex\n$$\\int_0^1 x^2 dx = \\frac{1}{3}$$\n```"
    assert clean_model_output(raw, MODE_MATH_LATEX, "inline") == "$\\int_0^1 x^2 dx = \\frac{1}{3}$"
    assert clean_model_output(raw, MODE_MATH_LATEX, "block") == "$$\\int_0^1 x^2 dx = \\frac{1}{3}$$"
    assert clean_model_output(raw, MODE_MATH_LATEX, "raw") == "\\int_0^1 x^2 dx = \\frac{1}{3}"


def test_config_roundtrip(tmp_path: Path) -> None:
    import json
    import sys
    from ecrivez_librement.platform.win32_secret import DPAPI_PREFIX, decrypt_secret

    cfg_file = tmp_path / "config.json"
    cfg = AppConfig(
        api_base_url="https://example.com/v1",
        api_key="sk-test-123",
        model="qwen2.5vl:3b",
        ui_language="fr",
        fullscreen_opacity=0.18,
        debounce_ms=650,
    )
    save_config(cfg, cfg_file)

    # On Windows, API key on disk MUST be DPAPI-encrypted (never plaintext)
    raw_disk = json.loads(cfg_file.read_text(encoding="utf-8"))
    if sys.platform == "win32":
        assert raw_disk["api_key"].startswith(DPAPI_PREFIX)
        assert "sk-test-123" not in cfg_file.read_text(encoding="utf-8")

    loaded = load_config(cfg_file)
    assert loaded.api_base_url == "https://example.com/v1"
    assert loaded.api_key == "sk-test-123"
    assert loaded.ui_language == "fr"
    assert loaded.fullscreen_opacity == pytest.approx(0.18)
    assert loaded.debounce_ms == 650
    assert loaded.debug_logging is False

    dbg_file = tmp_path / "debug_on.json"
    save_config(AppConfig(debug_logging=True), dbg_file)
    assert load_config(dbg_file).debug_logging is True

    # Empty API key stays empty string (clean for local-only users)
    empty_file = tmp_path / "empty.json"
    save_config(AppConfig(api_key=""), empty_file)
    assert json.loads(empty_file.read_text(encoding="utf-8"))["api_key"] == ""

    # Legacy plaintext config still loads and corrupted dpapi blob fails safe to ""
    legacy_file = tmp_path / "legacy.json"
    legacy_file.write_text(json.dumps({"api_key": "sk-legacy-plain"}), encoding="utf-8")
    assert load_config(legacy_file).api_key == "sk-legacy-plain"
    assert decrypt_secret(f"{DPAPI_PREFIX}not-valid-base64!!!") == ""


def test_trilingual_placeholders_and_i18n() -> None:
    assert tr("zh", "placeholder_multilingual") == "自由书写"
    assert tr("fr", "placeholder_multilingual") == "Écrivez librement"
    assert tr("en", "placeholder_multilingual") == "Write freely"
    assert tr("unknown", "placeholder_multilingual") == "自由书写"


def test_find_editable_control_point_empty() -> None:
    from ecrivez_librement.platform.win32_input import find_editable_control_point

    pt, ct = find_editable_control_point([])
    assert pt is None and ct == 0


def test_scribble_to_erase_detection_and_atomic_undo() -> None:
    from ecrivez_librement.ink.gestures import detect_scribble_erase, is_scribble_stroke

    hist = StrokeHistory()
    # Two existing strokes forming a cross at x=100..160, y=80..140
    s1 = Stroke()
    s1.add_point(100, 100, 0.0)
    s1.add_point(160, 100, 0.1)
    s2 = Stroke()
    s2.add_point(130, 80, 0.2)
    s2.add_point(130, 140, 0.3)
    # One untouched stroke far away at x=300..360
    s3 = Stroke()
    s3.add_point(300, 100, 0.4)
    s3.add_point(360, 100, 0.5)
    hist.add_stroke(s1)
    hist.add_stroke(s2)
    hist.add_stroke(s3)

    # Normal cursive 'm' (progresses rightwards, only 2 arches -> must NOT be treated as scribble)
    cursive_m = Stroke()
    for i, (x, y) in enumerate([(95, 110), (105, 85), (115, 110), (125, 85), (135, 110), (145, 85), (155, 110)]):
        cursive_m.add_point(float(x), float(y), i * 0.02)
    assert not is_scribble_stroke(cursive_m)
    assert detect_scribble_erase(cursive_m, hist.strokes) == []

    # Connected French cursive 'jour' following 'bon' (many Y oscillations, j-tail grazing s1/s2)
    # Must NEVER trigger scribble-to-erase!
    cursive_jour = Stroke()
    jour_pts = [
        # j stem down + bottom loop grazing x=155, then up into o-u-r moving rightward
        (170, 95), (168, 155), (155, 158), (158, 130), (185, 102),
        (195, 95), (188, 118), (206, 118), (205, 96), (218, 118),
        (228, 96), (232, 118), (245, 96), (250, 118), (265, 95), (275, 118), (290, 112),
    ]
    for i, (x, y) in enumerate(jour_pts):
        cursive_jour.add_point(float(x), float(y), i * 0.02)
    assert not is_scribble_stroke(cursive_jour)
    assert detect_scribble_erase(cursive_jour, hist.strokes) == []

    # Deliberate back-and-forth horizontal scribble over s1 & s2 (6 passes, 5 reversals)
    scribble = Stroke()
    zig = [
        (95, 92), (165, 95), (95, 103), (165, 108),
        (95, 116), (165, 122), (95, 130),
    ]
    for i, (x, y) in enumerate(zig):
        scribble.add_point(float(x), float(y), i * 0.02)
    assert is_scribble_stroke(scribble)

    hits = detect_scribble_erase(scribble, hist.strokes)
    assert hits == [0, 1]

    erased = hist.erase_indices(hits)
    assert erased == 2
    assert len(hist.strokes) == 1  # Only s3 remains

    # Single Undo atomically restores BOTH erased strokes!
    assert hist.undo()
    assert len(hist.strokes) == 3


def test_engine_router_extension_interface_and_legacy_fallback(tmp_path: Path) -> None:
    from ecrivez_librement.engines.base import RecognitionResult, RecognizerBackend
    from ecrivez_librement.engines.openai_vlm import OpenAICompatibleVLMBackend
    from ecrivez_librement.engines.router import (
        ENGINE_VLM,
        backend_display_label,
        create_backend,
        list_registered_backends,
        register_backend,
        unregister_backend,
    )

    assert isinstance(create_backend(AppConfig(engine_type=ENGINE_VLM)), OpenAICompatibleVLMBackend)

    class _DummyCustomBackend(RecognizerBackend):
        def recognize(
            self,
            image_png,
            mode="multilingual",
            languages_hint="",
            context_text="",
            math_wrap="inline",
            selected_scripts=None,
            visual_hints=None,
        ):
            return RecognitionResult(text="ok", raw_text="ok", latency_ms=1.0, model="dummy")

        def test_connection(self):
            return True, "ok"

    try:
        register_backend("custom_plugin", lambda _cfg: _DummyCustomBackend())
        assert "custom_plugin" in list_registered_backends()
        assert isinstance(create_backend(AppConfig(engine_type="custom_plugin")), _DummyCustomBackend)
        assert backend_display_label(AppConfig(engine_type="custom_plugin")) == "custom_plugin"
    finally:
        unregister_backend("custom_plugin")

    # Legacy configs that stored "rapidocr" or Chinese preset titles migrate cleanly
    cfg_file = tmp_path / "legacy_rapidocr.json"
    save_config(
        AppConfig(
            engine_type="rapidocr",
            provider_preset="llama.cpp (本地 Vulkan 推荐)",
            scribble_erase=False,
            math_auto_return=True,
        ),
        cfg_file,
    )
    loaded = load_config(cfg_file)
    assert loaded.engine_type == ENGINE_VLM
    assert loaded.provider_preset == "llama_cpp"
    assert loaded.scribble_erase is False
    assert loaded.math_auto_return is True
    assert isinstance(create_backend(loaded), OpenAICompatibleVLMBackend)


def test_sound_presets_volume_and_custom_hook(tmp_path: Path) -> None:
    from ecrivez_librement.ui.sound import (
        SOUND_CRYSTAL,
        SOUND_CUSTOM,
        SOUND_DING,
        SOUND_POP,
        _scale_wav_volume,
        clear_commit_sound_hooks,
        ensure_bundled_preset_wavs,
        play_commit_sound,
        register_commit_sound_hook,
        synthesize_preset_wav,
    )

    for preset in (SOUND_DING, SOUND_CRYSTAL, SOUND_POP):
        wav = synthesize_preset_wav(preset)
        assert wav.startswith(b"RIFF") and b"WAVE" in wav[:16]
        scaled = _scale_wav_volume(wav, 0.5)
        assert scaled.startswith(b"RIFF") and len(scaled) == len(wav)

    written = ensure_bundled_preset_wavs(tmp_path)
    assert len(written) == 3
    assert all(p.exists() and p.stat().st_size > 1000 for p in written)

    # Verify custom sound hook extension interface overrides playback cleanly
    called: list[str] = []

    def my_hook(cfg: AppConfig) -> bool:
        called.append(cfg.sound_preset)
        return True

    clear_commit_sound_hooks()
    register_commit_sound_hook(my_hook)
    try:
        assert play_commit_sound(AppConfig(sound_preset=SOUND_CUSTOM))
        assert called == [SOUND_CUSTOM]
    finally:
        clear_commit_sound_hooks()

    # On Windows, verify real async playback path returns True (no SND_MEMORY|SND_ASYNC RuntimeError)
    import sys
    if sys.platform == "win32":
        assert play_commit_sound(AppConfig(sound_preset=SOUND_DING, sound_volume=0.05))


def test_online_diaeresis_detection_and_anti_merge_rendering() -> None:
    from ecrivez_librement.engines.base import DIAERESIS_VISUAL_HINT
    from ecrivez_librement.ink.gestures import detect_diaeresis_pairs

    def _s(pts):
        st = Stroke()
        for i, (x, y) in enumerate(pts):
            st.add_point(float(x), float(y), i * 0.015, 0.55)
        return st

    # 1. 'maïs' (2 micro-dab dots above i) -> detected
    mais_2 = [
        _s([(40, 180), (46, 130), (54, 180), (62, 130), (70, 180), (78, 130), (86, 180)]),
        _s([(124, 140), (108, 134), (98, 155), (104, 180), (120, 178), (126, 140), (128, 180)]),
        _s([(148, 152), (156, 132), (156, 180), (168, 174)]),
        _s([(148, 108), (149, 109)]),
        _s([(164, 108), (165, 109)]),
        _s([(194, 136), (178, 134), (176, 152), (194, 162), (194, 178), (176, 180)]),
    ]
    pairs = detect_diaeresis_pairs(mais_2)
    assert pairs == [(3, 4)]

    # 2. 'mais' (single dot) -> NOT detected
    mais_1 = mais_2[:3] + [_s([(156, 108)])] + mais_2[5:]
    assert detect_diaeresis_pairs(mais_1) == []

    # 3. 'naïf' (tall 'f' rises higher than the two dots, local slice still detects ¨) -> detected
    naif_2 = [
        _s([(40, 180), (46, 132), (56, 180), (66, 132), (76, 180)]),
        _s([(114, 140), (98, 134), (88, 155), (94, 180), (110, 178), (116, 140), (118, 180)]),
        _s([(138, 152), (146, 132), (146, 180), (158, 174)]),
        _s([(138, 108)]),
        _s([(154, 108)]),
        _s([(188, 92), (176, 92), (174, 132), (174, 192)]),
        _s([(164, 142), (188, 142)]),
    ]
    assert detect_diaeresis_pairs(naif_2) == [(3, 4)]

    # 4. 'midi' (two 'i' dots separated by tall 'd' ascender) -> NOT detected
    midi = [
        _s([(40, 180), (50, 135), (60, 180), (70, 135), (80, 180)]),
        _s([(96, 135), (96, 180)]),
        _s([(96, 112)]),  # first i dot
        _s([(118, 135), (108, 155), (118, 180), (120, 90), (120, 180)]),  # tall 'd' ascender
        _s([(138, 135), (138, 180)]),
        _s([(138, 112)]),  # second i dot
    ]
    assert detect_diaeresis_pairs(midi) == []

    # 5. 'ici' & 'finir' (two separate 'i' dots) -> NOT detected
    ici = [
        _s([(80, 135), (80, 180)]),
        _s([(80, 112)]),
        _s([(126, 138), (108, 138), (102, 158), (108, 180), (128, 178)]),
        _s([(150, 135), (150, 180)]),
        _s([(150, 112)]),
    ]
    assert detect_diaeresis_pairs(ici) == []

    finir = [
        _s([(55, 102), (44, 104), (42, 135), (42, 185)]),  # f
        _s([(34, 140), (58, 140)]),  # f bar
        _s([(74, 135), (74, 180)]),  # first i
        _s([(74, 112)]),  # first i dot (idx 3)
        _s([(90, 180), (96, 138), (106, 180), (116, 138), (124, 180)]),  # n
        _s([(138, 135), (138, 180)]),  # second i
        _s([(138, 112)]),  # second i dot (idx 6, non-adjacent & wide gap)
        _s([(154, 138), (154, 180), (168, 140)]),  # r
    ]
    assert detect_diaeresis_pairs(finir) == []

    # 5b. Steeply tilted dots (> 25 deg), touching body stem, and hover-pressure noise -> NOT detected
    tilted_dots = [
        _s([(100, 124), (100, 190)]),
        _s([(92, 102)]),
        _s([(106, 90)]),  # dy=12, dx=14 -> 40.6 deg > 25 deg
    ]
    assert detect_diaeresis_pairs(tilted_dots) == []

    touching_stem = [
        _s([(100, 100), (100, 190)]),
        _s([(100, 100)]),  # touches body stem directly
        _s([(114, 100)]),
    ]
    assert detect_diaeresis_pairs(touching_stem) == []

    hover_noise = Stroke()
    hover_noise.add_point(92.0, 96.0, 10.0, 0.02)  # ultra-light hover pressure < 0.08
    hover_pair = [
        _s([(100, 124), (100, 190)]),
        hover_noise,
        _s([(110, 96)]),
    ]
    assert detect_diaeresis_pairs(hover_pair) == []

    # 5c. Non-adjacent dots exercise StrokePoint.t timestamp window (<= 1.2s passes, > 1.2s rejects)
    def _st(pts, t0):
        st = Stroke()
        for i, (x, y) in enumerate(pts):
            st.add_point(float(x), float(y), t0 + i * 0.015, 0.55)
        return st

    non_adj_close = [
        _st([(84, 130), (88, 180), (104, 190), (122, 178), (126, 130)], 0.5),
        _st([(98, 104)], 1.0),  # dot 1 (idx 1)
        _st([(150, 130), (150, 188)], 1.2),  # intervening body stroke (idx 2)
        _st([(112, 104)], 1.5),  # dot 2 (idx 3, gap=0.5s <= 1.2s)
    ]
    assert detect_diaeresis_pairs(non_adj_close) == [(1, 3)]

    non_adj_far = [
        _st([(84, 130), (88, 180), (104, 190), (122, 178), (126, 130)], 0.5),
        _st([(98, 104)], 1.0),  # dot 1 (idx 1)
        _st([(150, 130), (150, 188)], 2.0),  # intervening body stroke (idx 2)
        _st([(112, 104)], 3.5),  # dot 2 (idx 3, gap=2.5s > 1.2s)
    ]
    assert detect_diaeresis_pairs(non_adj_far) == []

    # 6. Anti-merge rendering keeps crisp white gap between ultra-tight dots & injects visual hint cleanly
    tight_u = [
        _s([(84, 130), (88, 180), (104, 190), (122, 178), (126, 130)]),
        _s([(102, 104)]),
        _s([(108, 104)]),
    ]
    tight_pairs = detect_diaeresis_pairs(tight_u)
    assert tight_pairs == [(1, 2)]
    png = render_strokes_to_png(tight_u, diaeresis_pairs=tight_pairs)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")

    sys_p, user_p = build_prompts(
        mode=MODE_MULTILINGUAL,
        languages_hint="French",
        selected_scripts=["zh_hans", "fr", "en"],
        visual_hints=[DIAERESIS_VISUAL_HINT],
    )
    assert "Hint: Two horizontal dots (¨)" in user_p
    assert "Esperanto" not in sys_p


def test_lm_studio_defaults_and_reasoning_effort_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx
    from ecrivez_librement.config import DEFAULT_PRESET_ID, PROVIDER_PRESETS
    from ecrivez_librement.engines.openai_vlm import OpenAICompatibleVLMBackend

    cfg_default = AppConfig()
    assert DEFAULT_PRESET_ID == "lm_studio"
    assert cfg_default.provider_preset == "lm_studio"
    assert cfg_default.api_base_url == "http://localhost:1234/v1"
    assert cfg_default.model == "qwen3.5-4b"
    assert cfg_default.timeout_sec == pytest.approx(30.0)
    assert PROVIDER_PRESETS["lm_studio"]["model"] == "qwen3.5-4b"

    sent_payloads: list[dict] = []

    class _FakeResp:
        def __init__(self, status_code: int, body: dict) -> None:
            self.status_code = status_code
            self._body = body
            self.text = str(body)

        def json(self) -> dict:
            return self._body

    class _FakeClient:
        def __init__(self, responses: list[_FakeResp]) -> None:
            self._responses = responses

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            sent_payloads.append(dict(json or {}))
            return self._responses.pop(0)

    # 1. LM Studio preset sends reasoning_effort="none"
    backend = OpenAICompatibleVLMBackend(AppConfig(provider_preset="lm_studio"))
    ok_body = {"choices": [{"message": {"content": "maïs"}}]}
    monkeypatch.setattr(
        backend,
        "_make_client",
        lambda url, timeout: _FakeClient([_FakeResp(200, ok_body)]),
    )
    res = backend.recognize(b"\x89PNG\r\n\x1a\nfake")
    assert res.text == "maïs"
    assert sent_payloads[-1].get("reasoning_effort") == "none"

    # 2. HTTP 400 fallback strips reasoning_effort and remembers unsupported state
    sent_payloads.clear()
    backend_fb = OpenAICompatibleVLMBackend(
        AppConfig(provider_preset="custom", api_base_url="http://127.0.0.1:1234/v1", model="qwen3.5-9b")
    )
    monkeypatch.setattr(
        backend_fb,
        "_make_client",
        lambda url, timeout: _FakeClient([_FakeResp(400, {"error": "unknown field"}), _FakeResp(200, ok_body)]),
    )
    res_fb = backend_fb.recognize(b"\x89PNG\r\n\x1a\nfake")
    assert res_fb.text == "maïs"
    assert len(sent_payloads) == 2
    assert sent_payloads[0].get("reasoning_effort") == "none"
    assert "reasoning_effort" not in sent_payloads[1]

    # Next call skips reasoning_effort immediately without extra 400 roundtrip
    sent_payloads.clear()
    monkeypatch.setattr(
        backend_fb,
        "_make_client",
        lambda url, timeout: _FakeClient([_FakeResp(200, ok_body)]),
    )
    backend_fb.recognize(b"\x89PNG\r\n\x1a\nfake")
    assert len(sent_payloads) == 1
    assert "reasoning_effort" not in sent_payloads[0]

    # 3. Cloud preset does NOT send reasoning_effort
    sent_payloads.clear()
    backend_cloud = OpenAICompatibleVLMBackend(
        AppConfig(
            provider_preset="openai",
            api_base_url="https://api.openai.com/v1",
            api_key="sk-x",
            model="gpt-4o-mini",
        )
    )
    monkeypatch.setattr(
        backend_cloud,
        "_make_client",
        lambda url, timeout: _FakeClient([_FakeResp(200, ok_body)]),
    )
    backend_cloud.recognize(b"\x89PNG\r\n\x1a\nfake")
    assert "reasoning_effort" not in sent_payloads[0]


def test_forbidden_script_guard_retry_and_gbnf_grammar(monkeypatch: pytest.MonkeyPatch) -> None:
    from ecrivez_librement.engines.base import (
        build_allowed_gbnf_grammar,
        find_forbidden_script_chars,
    )
    from ecrivez_librement.engines.openai_vlm import OpenAICompatibleVLMBackend

    # 1. Script detector catches Cyrillic, unchecked Esperanto, unchecked Kana, unchecked CJK
    assert find_forbidden_script_chars("几个 maïs ü ï œ «» 123!", ["zh_hans", "fr", "en"]) == []
    assert find_forbidden_script_chars("речь", ["zh_hans", "fr", "en"]) == ["р", "е", "ч", "ь"]
    assert find_forbidden_script_chars("ĉu ĝi", ["zh_hans", "fr", "en"]) == ["ĉ", "ĝ"]
    assert find_forbidden_script_chars("ĉu ĝi", ["eo", "en"]) == []
    assert find_forbidden_script_chars("あいう", ["zh_hans", "fr", "en"]) == ["あ", "い", "う"]
    assert find_forbidden_script_chars("あいう", ["ja"]) == []
    assert find_forbidden_script_chars("中文", ["fr", "en"]) == ["中", "文"]
    # Custom languages_hint disables strict guard so user-requested extra scripts pass freely
    assert find_forbidden_script_chars("речь", ["zh_hans", "fr", "en"], custom_languages_hint="Russian") == []

    # 2. GBNF grammar builder
    g_fr_zh = build_allowed_gbnf_grammar(["zh_hans", "fr", "en"])
    assert g_fr_zh is not None and r"\u00C0-\u00FF" in g_fr_zh and r"\u4E00-\u9FFF" in g_fr_zh
    assert r"\u0108" not in g_fr_zh
    g_eo = build_allowed_gbnf_grammar(["eo"])
    assert g_eo is not None and r"\u0108" in g_eo and r"\u4E00-\u9FFF" not in g_eo
    assert build_allowed_gbnf_grammar(["zh_hans", "fr"], custom_languages_hint="Russian") is None

    # 3. LM Studio backend retries once on Cyrillic and returns clean French result
    sent_payloads: list[dict] = []

    class _FakeResp:
        def __init__(self, status_code: int, text: str) -> None:
            self.status_code = status_code
            self._body = {"choices": [{"message": {"content": text}}]}
            self.text = str(self._body)

        def json(self) -> dict:
            return self._body

    class _FakeClient:
        def __init__(self, responses: list[_FakeResp]) -> None:
            self._responses = responses

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            sent_payloads.append(dict(json or {}))
            return self._responses.pop(0)

    lm_cfg = AppConfig(provider_preset="lm_studio", selected_scripts=["zh_hans", "fr", "en"])
    lm_backend = OpenAICompatibleVLMBackend(lm_cfg)
    monkeypatch.setattr(
        lm_backend,
        "_make_client",
        lambda url, timeout: _FakeClient([_FakeResp(200, "речь"), _FakeResp(200, "peur")]),
    )
    res = lm_backend.recognize(b"\x89PNG\r\n\x1a\nfake", selected_scripts=["zh_hans", "fr", "en"])
    assert res.text == "peur"
    assert len(sent_payloads) == 2
    assert "grammar" not in sent_payloads[0]  # LM Studio does not use raw grammar field
    retry_user_text = sent_payloads[1]["messages"][1]["content"][1]["text"]
    assert "Cyrillic" in retry_user_text and "French cursive" in retry_user_text

    # 4. Hard safety net: if retry STILL emits Cyrillic, return empty string (never inject Russian!)
    sent_payloads.clear()
    monkeypatch.setattr(
        lm_backend,
        "_make_client",
        lambda url, timeout: _FakeClient([_FakeResp(200, "реша"), _FakeResp(200, "речь")]),
    )
    res_blocked = lm_backend.recognize(b"\x89PNG\r\n\x1a\nfake", selected_scripts=["zh_hans", "fr", "en"])
    assert res_blocked.text == ""
    assert len(sent_payloads) == 2

    # 5. Standalone llama.cpp preset sends GBNF grammar in multilingual mode, skips in math mode
    sent_payloads.clear()
    llama_cfg = AppConfig(
        provider_preset="llama_cpp",
        api_base_url="http://localhost:8080/v1",
        selected_scripts=["zh_hans", "fr", "en"],
    )
    llama_backend = OpenAICompatibleVLMBackend(llama_cfg)
    monkeypatch.setattr(
        llama_backend,
        "_make_client",
        lambda url, timeout: _FakeClient([_FakeResp(200, "peur")]),
    )
    res_llama = llama_backend.recognize(b"\x89PNG\r\n\x1a\nfake", mode=MODE_MULTILINGUAL)
    assert res_llama.text == "peur"
    assert "grammar" in sent_payloads[0]

    sent_payloads.clear()
    monkeypatch.setattr(
        llama_backend,
        "_make_client",
        lambda url, timeout: _FakeClient([_FakeResp(200, r"\frac{1}{2}")]),
    )
    res_math = llama_backend.recognize(b"\x89PNG\r\n\x1a\nfake", mode=MODE_MATH_LATEX)
    assert res_math.text == r"$\frac{1}{2}$"
    assert "grammar" not in sent_payloads[0]


def test_llama_cpp_ctl_model_scan_args_and_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx
    from ecrivez_librement.engines import llama_cpp_ctl as ctl

    # Create mock llama.cpp directory with nested unsloth models and split shards
    exe = tmp_path / ctl._SERVER_EXE_NAME
    exe.write_bytes(b"MZ")
    m4_dir = tmp_path / "models" / "unsloth" / "Qwen3.5-4B"
    m4_dir.mkdir(parents=True)
    (m4_dir / "Qwen3.5-4B-UD-Q6_K_XL.gguf").write_bytes(b"0" * 1024)
    (m4_dir / "mmproj-BF16.gguf").write_bytes(b"0" * 256)
    (m4_dir / "mmproj-F16.gguf").write_bytes(b"0" * 512)

    m_split_dir = tmp_path / "models" / "TextOnly-7B"
    m_split_dir.mkdir(parents=True)
    (m_split_dir / "TextOnly-7B-00001-of-00002.gguf").write_bytes(b"0" * 512)
    (m_split_dir / "TextOnly-7B-00002-of-00002.gguf").write_bytes(b"0" * 512)

    assert ctl.detect_llama_cpp_dir(str(tmp_path)) == tmp_path
    models = ctl.scan_local_models(tmp_path)
    assert len(models) == 2
    # Vision model sorted first and prefers mmproj-F16 over mmproj-BF16
    assert models[0].display_name == "Qwen3.5-4B"
    assert models[0].alias == "qwen3.5-4b"
    assert models[0].has_vision is True
    assert models[0].mmproj_path is not None and models[0].mmproj_path.name == "mmproj-F16.gguf"
    assert models[1].display_name == "TextOnly-7B"
    assert models[1].has_vision is False

    args = ctl.build_llama_server_args(tmp_path, models[0], port=8080, ctx_size=2048)
    assert "--mmproj" in args and "--reasoning" in args and "off" in args
    assert "--alias" in args and "qwen3.5-4b" in args and "8080" in args

    # Mock status probe: running
    class _FakeResp:
        def __init__(self, code: int, body: dict | None = None) -> None:
            self.status_code = code
            self._body = body or {}

        def json(self) -> dict:
            return self._body

    class _FakeClient:
        def __init__(self, mapping: dict[str, _FakeResp]) -> None:
            self._mapping = mapping

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url: str):
            return self._mapping[url]

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kw: _FakeClient(
            {
                "http://127.0.0.1:8080/health": _FakeResp(200, {"status": "ok"}),
                "http://127.0.0.1:8080/v1/models": _FakeResp(200, {"data": [{"id": "qwen3.5-9b"}]}),
            }
        ),
    )
    st = ctl.get_llama_server_status(8080)
    assert st.state == "running" and st.active_model == "qwen3.5-9b"

    # Mock status probe: 503 loading
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kw: _FakeClient({"http://127.0.0.1:8080/health": _FakeResp(503)}),
    )
    assert ctl.get_llama_server_status(8080).state == "loading"

    # Config roundtrip for llama_cpp_dir, port, and ctx_size
    cfg_file = tmp_path / "cfg.json"
    save_config(
        AppConfig(llama_cpp_dir=str(tmp_path), llama_cpp_port=8081, llama_cpp_ctx_size=4096),
        cfg_file,
    )
    loaded_llama = load_config(cfg_file)
    assert loaded_llama.llama_cpp_dir == str(tmp_path)
    assert loaded_llama.llama_cpp_port == 8081
    assert loaded_llama.llama_cpp_ctx_size == 4096

    # Managed PID tracking: only terminates processes started via start_llama_server()
    import subprocess
    import sys
    ctl.stop_managed_llama_servers()
    assert ctl.get_managed_llama_pids() == set()

    kill_calls: list[list[str]] = []

    class _FakeProc:
        pid = 42424

    monkeypatch.setattr(ctl, "is_llama_server_process_running", lambda: False)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: _FakeProc())
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **kw: kill_calls.append(list(cmd)),
    )

    ok, alias = ctl.start_llama_server(tmp_path, models[0], port=8080)
    assert ok and alias == "qwen3.5-4b"
    assert ctl.get_managed_llama_pids() == {42424}

    stopped = ctl.stop_managed_llama_servers()
    assert stopped == 1
    assert ctl.get_managed_llama_pids() == set()
    if sys.platform == "win32":
        assert kill_calls == [["taskkill", "/PID", "42424", "/T", "/F"]]

    # Second call is a clean no-op and never kills external llama-server processes
    kill_calls.clear()
    assert ctl.stop_managed_llama_servers() == 0
    assert kill_calls == []

    # Auto-warmup waits for /health 200 and sends a 1-frame max_tokens=2 request with GBNF
    warmup_posts: list[dict] = []
    health_codes = [503, 200]

    class _WarmupClient:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url: str):
            code = health_codes.pop(0) if health_codes else 200
            return _FakeResp(code)

        def post(self, url: str, headers=None, json=None):
            warmup_posts.append(dict(json or {}))
            return _FakeResp(200, {"choices": [{"message": {"content": ""}}]})

    monkeypatch.setattr(httpx, "Client", lambda **kw: _WarmupClient())
    assert ctl.warmup_llama_server(
        port=8080,
        model_alias="qwen3.5-9b",
        selected_scripts=["zh_hans", "fr", "en"],
        languages_hint="Simplified Chinese (简体中文), French (é è ê ë à â ç î ï ô ù û ü œ æ), English",
        wait_ready_sec=5.0,
    )
    assert len(warmup_posts) == 1
    assert warmup_posts[0]["max_tokens"] == 2
    assert warmup_posts[0]["model"] == "qwen3.5-9b"
    assert "grammar" in warmup_posts[0]

    # Cancelled warmup generation aborts immediately without posting
    warmup_posts.clear()
    stale_gen = ctl._current_warmup_gen() - 1
    assert not ctl.warmup_llama_server(port=8080, expected_gen=stale_gen)
    assert warmup_posts == []


def test_vlm_security_auth_isolation_redaction_and_null_content() -> None:
    from ecrivez_librement.engines.openai_vlm import OpenAICompatibleVLMBackend

    # 1. Local preset NEVER sends leftover cloud API key in Authorization header
    local_backend = OpenAICompatibleVLMBackend(
        AppConfig(
            provider_preset="lm_studio",
            api_base_url="http://localhost:1234/v1",
            api_key="sk-secret-cloud-key",
        )
    )
    assert "Authorization" not in local_backend._headers("http://localhost:1234/v1/chat/completions")

    # 2. Cloud preset sends Bearer token normally, and redacts secret if echoed in HTTP errors
    cloud_backend = OpenAICompatibleVLMBackend(
        AppConfig(
            provider_preset="openai",
            api_base_url="https://api.openai.com/v1",
            api_key="sk-secret-cloud-key",
        )
    )
    cloud_headers = cloud_backend._headers("https://api.openai.com/v1/chat/completions")
    assert cloud_headers.get("Authorization") == "Bearer sk-secret-cloud-key"

    class _ErrResp:
        status_code = 401
        text = "invalid key sk-secret-cloud-key"

        def json(self):
            return {"error": {"message": "Rejected token sk-secret-cloud-key"}}

    err_msg = cloud_backend._format_http_error(_ErrResp())
    assert "sk-secret-cloud-key" not in err_msg
    assert "***" in err_msg

    # 3. Null content from reasoning model must return "" (never literal "None")
    assert cloud_backend._extract_content({"choices": [{"message": {"content": None}}]}) == ""


def test_multichannel_compat_gemini_ollama_and_openai_reasoning(monkeypatch: pytest.MonkeyPatch) -> None:
    from ecrivez_librement.engines.openai_vlm import OpenAICompatibleVLMBackend

    class _Resp:
        def __init__(self, status_code: int, body: dict, text: str | None = None) -> None:
            self.status_code = status_code
            self._body = body
            self.text = text if text is not None else str(body)

        def json(self) -> dict:
            return self._body

    # 1. Gemini preset: sends reasoning_effort="none" & matches "models/gemini-2.5-flash" cleanly
    sent: list[dict] = []

    class _Client:
        def __init__(self, resps: list[_Resp]) -> None:
            self._resps = resps

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, headers=None):
            return self._resps.pop(0)

        def post(self, url, headers=None, json=None):
            sent.append(dict(json or {}))
            return self._resps.pop(0)

    gemini_cfg = AppConfig(
        provider_preset="gemini",
        api_base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        api_key="AIza-test",
        model="gemini-2.5-flash",
    )
    gemini_b = OpenAICompatibleVLMBackend(gemini_cfg)
    monkeypatch.setattr(
        gemini_b,
        "_make_client",
        lambda url, timeout: _Client([_Resp(200, {"data": [{"id": "models/gemini-2.5-flash"}]})]),
    )
    ok, msg = gemini_b.test_connection()
    assert ok and "未见" not in msg

    monkeypatch.setattr(
        gemini_b,
        "_make_client",
        lambda url, timeout: _Client([_Resp(200, {"choices": [{"message": {"content": "bonjour"}}]})]),
    )
    assert gemini_b.recognize(b"\x89PNG\r\n\x1a\nfake").text == "bonjour"
    assert sent[-1].get("reasoning_effort") == "none"

    # 2. Ollama preset: sends reasoning_effort="none" (with automatic 400 fallback for older builds)
    sent.clear()
    ollama_b = OpenAICompatibleVLMBackend(
        AppConfig(
            provider_preset="ollama",
            api_base_url="http://localhost:11434/v1",
            model="qwen3-vl:4b",
        )
    )
    monkeypatch.setattr(
        ollama_b,
        "_make_client",
        lambda url, timeout: _Client([_Resp(200, {"choices": [{"message": {"content": "你好"}}]})]),
    )
    assert ollama_b.recognize(b"\x89PNG\r\n\x1a\nfake").text == "你好"
    assert sent[-1].get("reasoning_effort") == "none"

    # 3. OpenAI reasoning models (o4-mini / gpt-5): auto-recovers max_tokens -> max_completion_tokens & omits temperature
    sent.clear()
    oai_b = OpenAICompatibleVLMBackend(
        AppConfig(
            provider_preset="openai",
            api_base_url="https://api.openai.com/v1",
            api_key="sk-test",
            model="o4-mini",
        )
    )
    monkeypatch.setattr(
        oai_b,
        "_make_client",
        lambda url, timeout: _Client(
            [
                _Resp(
                    400,
                    {"error": {"message": "Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens'."}},
                    "Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens'.",
                ),
                _Resp(
                    400,
                    {"error": {"message": "Unsupported value: 'temperature' does not support 0.0."}},
                    "Unsupported value: 'temperature' does not support 0.0.",
                ),
                _Resp(200, {"choices": [{"message": {"content": "merci"}}]}),
            ]
        ),
    )
    assert oai_b.recognize(b"\x89PNG\r\n\x1a\nfake").text == "merci"
    assert len(sent) == 3
    assert "max_tokens" in sent[0] and "temperature" in sent[0]
    assert "max_completion_tokens" in sent[1] and "max_tokens" not in sent[1]
    assert "max_completion_tokens" in sent[2] and "temperature" not in sent[2]

    # Subsequent request remembers learned OpenAI reasoning format on 1st try
    sent.clear()
    monkeypatch.setattr(
        oai_b,
        "_make_client",
        lambda url, timeout: _Client([_Resp(200, {"choices": [{"message": {"content": "ok"}}]})]),
    )
    assert oai_b.recognize(b"\x89PNG\r\n\x1a\nfake").text == "ok"
    assert len(sent) == 1
    assert "max_completion_tokens" in sent[0] and "temperature" not in sent[0]

    # New backend for same (preset, url, model) reuses learned compat; changing model starts fresh
    from ecrivez_librement.engines.openai_vlm import clear_endpoint_compat_cache

    sent.clear()
    oai_same = OpenAICompatibleVLMBackend(
        AppConfig(
            provider_preset="openai",
            api_base_url="https://api.openai.com/v1",
            api_key="sk-test",
            model="o4-mini",
        )
    )
    monkeypatch.setattr(
        oai_same,
        "_make_client",
        lambda url, timeout: _Client([_Resp(200, {"choices": [{"message": {"content": "ok2"}}]})]),
    )
    assert oai_same.recognize(b"\x89PNG\r\n\x1a\nfake").text == "ok2"
    assert "max_completion_tokens" in sent[0] and "temperature" not in sent[0]

    sent.clear()
    oai_diff = OpenAICompatibleVLMBackend(
        AppConfig(
            provider_preset="openai",
            api_base_url="https://api.openai.com/v1",
            api_key="sk-test",
            model="gpt-4o-mini",
        )
    )
    monkeypatch.setattr(
        oai_diff,
        "_make_client",
        lambda url, timeout: _Client([_Resp(200, {"choices": [{"message": {"content": "ok3"}}]})]),
    )
    assert oai_diff.recognize(b"\x89PNG\r\n\x1a\nfake").text == "ok3"
    assert "max_tokens" in sent[0] and "temperature" in sent[0]
    clear_endpoint_compat_cache()


def test_refusal_meta_output_filtered_and_single_dot_guard() -> None:
    from ecrivez_librement.ink.gestures import is_single_tiny_dot

    refusals = [
        "No legible writing is present.",
        "no legible text is present",
        "There is no legible writing in the image.",
        "The image is blank.",
        "The image contains no text.",
        "I cannot read the handwriting.",
        "Unable to recognize any text.",
        "Nothing to transcribe.",
        "Empty string.",
        "[empty]",
        "(blank)",
        '""',
        "没有可识别的文字。",
        "图片中没有文字",
        "无法识别",
        "Aucun texte lisible.",
        (
            "The image contains a single handwritten character: the Greek capital letter Sigma (uppercase).\n\n"
            "It is not part of the enabled scripts (Simplified Chinese, French, English). "
            "Therefore, per the rules, I must output nothing."
        ),
    ]
    for msg in refusals:
        assert clean_model_output(msg, MODE_MULTILINGUAL) == "", f"Failed to filter: {msg!r}"
        assert clean_model_output(msg, MODE_MATH_LATEX, "inline") == "", f"Math failed: {msg!r}"

    # Must NEVER falsely filter legitimate user-written words or punctuation
    valid_words = ["empty", "none", "blank", "no", "no problem", "nothing", "无法", "没有", ".", "。"]
    for word in valid_words:
        assert clean_model_output(word, MODE_MULTILINGUAL) == word

    # Single tiny dot detection
    dot = Stroke()
    dot.add_point(100.0, 100.0, 1.0, 0.5)
    dot.add_point(102.0, 103.0, 1.02, 0.5)
    assert is_single_tiny_dot([dot])

    line = Stroke()
    line.add_point(100.0, 100.0, 1.0, 0.5)
    line.add_point(160.0, 100.0, 1.1, 0.5)
    assert not is_single_tiny_dot([line])
    assert not is_single_tiny_dot([dot, dot])


def test_virtual_desktop_abs_mapping_and_clipboard_fallback_i18n() -> None:
    from ecrivez_librement.platform.win32_input import _make_lparam, _physical_to_virtual_desktop_abs

    assert _make_lparam(300, 25) == ((25 << 16) | 300)
    assert _make_lparam(-10, 5) == ((5 << 16) | (0xFFFF & -10))

    # Dual-monitor right-extended setup: 2560x1440 + 1920x1080 -> virtual desktop (0, 0, 4480, 1440)
    ax, ay = _physical_to_virtual_desktop_abs(3480, 310, 0, 0, 4480, 1440)
    assert abs(ax * 4479 / 65535.0 - 3480.0) <= 1.0
    assert abs(ay * 1439 / 65535.0 - 310.0) <= 1.0

    # Left-extended secondary monitor with negative X origin (-1920..2560)
    lx, ly = _physical_to_virtual_desktop_abs(-960, 540, -1920, 0, 4480, 1440)
    assert 0 < lx < 65535 and 0 < ly < 65535
    assert abs((lx * 4479 / 65535.0) - 960.0) <= 1.0

    # Clamping at edges
    assert _physical_to_virtual_desktop_abs(-9999, -9999, 0, 0, 2560, 1440) == (0, 0)
    assert _physical_to_virtual_desktop_abs(99999, 99999, 0, 0, 2560, 1440) == (65535, 65535)

    # Non-editable fallback messages clearly mention clipboard across all 3 UI languages
    assert "剪贴板" in tr("zh", "status_committed_skipped_click", ms="100", preview="hi")
    assert "presse-papiers" in tr("fr", "status_committed_skipped_click", ms="100", preview="hi")
    assert "clipboard" in tr("en", "status_committed_skipped_click", ms="100", preview="hi").lower()


def test_engine_errors_localized_across_zh_fr_en() -> None:
    from ecrivez_librement.engines.openai_vlm import OpenAICompatibleVLMBackend

    # Missing model error adapts to ui_language (zh / fr / en)
    for lang, expected_substr in (
        ("zh", "模型名称"),
        ("fr", "Nom du modèle"),
        ("en", "Model name is empty"),
    ):
        backend = OpenAICompatibleVLMBackend(AppConfig(ui_language=lang, model=""))
        with pytest.raises(ValueError, match=expected_substr):
            backend.recognize(b"\x89PNG\r\n\x1a\nfake")

    # Missing Base URL in test_connection() also localizes cleanly
    ok_fr, msg_fr = OpenAICompatibleVLMBackend(AppConfig(ui_language="fr", api_base_url="")).test_connection()
    assert not ok_fr and "API Base URL" in msg_fr and "Paramètres" in msg_fr
    ok_en, msg_en = OpenAICompatibleVLMBackend(AppConfig(ui_language="en", api_base_url="")).test_connection()
    assert not ok_en and "Settings" in msg_en


def test_context_buffer_anti_contamination_guards() -> None:
    from ecrivez_librement.ink.context import ContextBuffer

    buf = ContextBuffer(maxlen=6, max_chars=30, ttl_sec=18.0)

    # Disabled returns empty even after recording
    buf.record_commit("hello", prev_committed="", hwnd=100, now=10.0)
    assert buf.get(enabled=False, current_hwnd=100, now=11.0) == ""
    assert buf.get(enabled=True, current_hwnd=100, now=11.0) == "hello"

    # ASCII words join with spaces; CJK joins directly; single chars are skipped
    buf.record_commit("world", prev_committed="hello", hwnd=100, now=12.0)
    buf.record_commit("x", prev_committed="world", hwnd=100, now=13.0)
    buf.record_commit("你好", prev_committed="x", hwnd=100, now=14.0)
    assert buf.get(enabled=True, current_hwnd=100, now=15.0) == "hello world你好"

    # Rollback pop removes latest matching chunk
    buf.pop_if_matches("你好")
    assert buf.get(enabled=True, current_hwnd=100, now=15.5) == "hello world"

    # Repeating the exact same word breaks retry loop by clearing buffer
    buf.record_commit("world", prev_committed="world", hwnd=100, now=16.0)
    assert buf.get(enabled=True, current_hwnd=100, now=16.5) == ""

    # Switching foreground window invalidates buffer
    buf.record_commit("bonjour", prev_committed="", hwnd=100, now=20.0)
    assert buf.get(enabled=True, current_hwnd=200, self_hwnd=999, now=21.0) == ""

    # Stale timeout (> 18s) invalidates buffer
    buf.record_commit("merci", prev_committed="", hwnd=200, now=30.0)
    assert buf.get(enabled=True, current_hwnd=200, now=49.0) == ""
