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
    )
    assert "Esperanto" in sys_p and "ï" in sys_p
    assert "今天去买了" in user_p

    raw = "<think>Looks like French and Chinese cursive.</think>\n```text\n识别结果：un café 很好喝\n```"
    assert clean_model_output(raw, MODE_MULTILINGUAL) == "un café 很好喝"


def test_output_cleaning_math_latex_wrappers() -> None:
    raw = "```latex\n$$\\int_0^1 x^2 dx = \\frac{1}{3}$$\n```"
    assert clean_model_output(raw, MODE_MATH_LATEX, "inline") == "$\\int_0^1 x^2 dx = \\frac{1}{3}$"
    assert clean_model_output(raw, MODE_MATH_LATEX, "block") == "$$\\int_0^1 x^2 dx = \\frac{1}{3}$$"
    assert clean_model_output(raw, MODE_MATH_LATEX, "raw") == "\\int_0^1 x^2 dx = \\frac{1}{3}"


def test_config_roundtrip(tmp_path: Path) -> None:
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
    loaded = load_config(cfg_file)
    assert loaded.api_base_url == "https://example.com/v1"
    assert loaded.api_key == "sk-test-123"
    assert loaded.ui_language == "fr"
    assert loaded.fullscreen_opacity == pytest.approx(0.18)
    assert loaded.debounce_ms == 650


def test_trilingual_placeholders_and_i18n() -> None:
    assert tr("zh", "placeholder_multilingual") == "自由书写"
    assert tr("fr", "placeholder_multilingual") == "Écrivez librement"
    assert tr("en", "placeholder_multilingual") == "Write freely"
    assert tr("unknown", "placeholder_multilingual") == "自由书写"


def test_find_editable_control_point_empty() -> None:
    from ecrivez_librement.platform.win32_input import find_editable_control_point

    pt, ct = find_editable_control_point([])
    assert pt is None and ct == 0
