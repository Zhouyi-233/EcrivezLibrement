"""Focusable settings dialog for API / local VLM configuration and UX preferences."""

from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME
from ..config import PROVIDER_PRESETS, SCRIPT_PRESETS, AppConfig, get_config_path
from ..engines.base import MODE_MATH_LATEX, MODE_MULTILINGUAL
from ..engines.router import ENGINE_RAPIDOCR, ENGINE_VLM, create_backend
from ..i18n import UI_LANGUAGES, tr
from .sound import (
    SOUND_CRYSTAL,
    SOUND_CUSTOM,
    SOUND_DING,
    SOUND_NONE,
    SOUND_POP,
    play_commit_sound,
)


class _ConnectionTestWorker(QThread):
    finished_result = Signal(bool, str)

    def __init__(self, cfg: AppConfig) -> None:
        super().__init__()
        self._cfg = cfg

    def run(self) -> None:
        backend = create_backend(self._cfg)
        ok, msg = backend.test_connection()
        self.finished_result.emit(ok, msg)


class SettingsDialog(QDialog):
    """Standard focusable dialog so the user can freely type/paste API keys and URLs."""

    language_preview_changed = Signal(str)

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self._config = deepcopy(config)
        self._lang = self._config.ui_language or "zh"
        self._worker: _ConnectionTestWorker | None = None

        self.setMinimumWidth(660)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

        self._build_ui()
        self._populate()
        self._apply_translations()

    def _t(self, key: str, **kwargs) -> str:
        return tr(self._lang, key, **kwargs)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)

        # --- Engine Group ---
        self.engine_box = QGroupBox()
        ef = QFormLayout(self.engine_box)
        ef.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        ef.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.lbl_engine_type = QLabel()
        self.engine_type_combo = QComboBox()
        self.engine_type_combo.addItem("", ENGINE_VLM)
        self.engine_type_combo.addItem("", ENGINE_RAPIDOCR)
        self.engine_type_combo.currentIndexChanged.connect(self._on_engine_type_changed)
        ef.addRow(self.lbl_engine_type, self.engine_type_combo)

        self.lbl_preset = QLabel()
        self.preset_combo = QComboBox()
        for name in PROVIDER_PRESETS:
            self.preset_combo.addItem(name)
        self.preset_combo.currentTextChanged.connect(self._on_preset_changed)
        ef.addRow(self.lbl_preset, self.preset_combo)

        self.lbl_base_url = QLabel()
        self.base_url_edit = QLineEdit()
        ef.addRow(self.lbl_base_url, self.base_url_edit)

        self.lbl_api_key = QLabel()
        key_row = QHBoxLayout()
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.toggle_key_btn = QPushButton()
        self.toggle_key_btn.setMinimumWidth(72)
        self.toggle_key_btn.setCheckable(True)
        self.toggle_key_btn.toggled.connect(self._toggle_key_visibility)
        key_row.addWidget(self.api_key_edit)
        key_row.addWidget(self.toggle_key_btn)
        ef.addRow(self.lbl_api_key, key_row)

        self.lbl_model = QLabel()
        self.model_edit = QLineEdit()
        ef.addRow(self.lbl_model, self.model_edit)

        self.lbl_timeout = QLabel()
        self.timeout_spin = QDoubleSpinBox()
        self.timeout_spin.setRange(5.0, 120.0)
        self.timeout_spin.setSingleStep(5.0)
        ef.addRow(self.lbl_timeout, self.timeout_spin)

        root.addWidget(self.engine_box)

        # --- UI Language & Writing UX Group ---
        self.ux_box = QGroupBox()
        uf = QFormLayout(self.ux_box)
        uf.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        uf.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.lbl_ui_lang = QLabel()
        self.ui_lang_combo = QComboBox()
        for code, display in UI_LANGUAGES:
            self.ui_lang_combo.addItem(display, code)
        self.ui_lang_combo.currentIndexChanged.connect(self._on_ui_lang_changed)
        uf.addRow(self.lbl_ui_lang, self.ui_lang_combo)

        self.lbl_mode = QLabel()
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("", MODE_MULTILINGUAL)
        self.mode_combo.addItem("", MODE_MATH_LATEX)
        uf.addRow(self.lbl_mode, self.mode_combo)

        self.lbl_scripts = QLabel()
        scripts_widget = QWidget()
        scripts_grid = QGridLayout(scripts_widget)
        scripts_grid.setContentsMargins(0, 2, 0, 2)
        scripts_grid.setHorizontalSpacing(14)
        scripts_grid.setVerticalSpacing(4)
        self.script_checkboxes: dict[str, QCheckBox] = {}
        for idx, (code, label, _desc) in enumerate(SCRIPT_PRESETS):
            cb = QCheckBox(label)
            self.script_checkboxes[code] = cb
            scripts_grid.addWidget(cb, idx // 2, idx % 2)
        uf.addRow(self.lbl_scripts, scripts_widget)

        self.lbl_languages_hint = QLabel()
        self.languages_edit = QLineEdit()
        uf.addRow(self.lbl_languages_hint, self.languages_edit)

        self.lbl_auto_commit = QLabel()
        self.auto_commit_chk = QCheckBox()
        uf.addRow(self.lbl_auto_commit, self.auto_commit_chk)

        self.lbl_debounce = QLabel()
        self.debounce_spin = QSpinBox()
        self.debounce_spin.setRange(250, 5000)
        self.debounce_spin.setSingleStep(100)
        uf.addRow(self.lbl_debounce, self.debounce_spin)

        self.lbl_right_click = QLabel()
        self.right_click_chk = QCheckBox()
        uf.addRow(self.lbl_right_click, self.right_click_chk)

        self.lbl_scribble_erase = QLabel()
        self.scribble_erase_chk = QCheckBox()
        uf.addRow(self.lbl_scribble_erase, self.scribble_erase_chk)

        self.lbl_sound = QLabel()
        sound_row = QHBoxLayout()
        self.sound_preset_combo = QComboBox()
        self.sound_preset_combo.addItem("", SOUND_DING)
        self.sound_preset_combo.addItem("", SOUND_CRYSTAL)
        self.sound_preset_combo.addItem("", SOUND_POP)
        self.sound_preset_combo.addItem("", SOUND_CUSTOM)
        self.sound_preset_combo.addItem("", SOUND_NONE)
        self.sound_preset_combo.currentIndexChanged.connect(self._on_sound_preset_changed)
        self.preview_sound_btn = QPushButton()
        self.preview_sound_btn.setMinimumWidth(58)
        self.preview_sound_btn.clicked.connect(self._on_preview_sound)
        self.sound_volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.sound_volume_slider.setRange(0, 100)
        self.sound_volume_slider.setFixedWidth(92)
        self.sound_volume_label = QLabel("72%")
        self.sound_volume_label.setFixedWidth(36)
        self.sound_volume_slider.valueChanged.connect(
            lambda v: self.sound_volume_label.setText(f"{v}%")
        )
        sound_row.addWidget(self.sound_preset_combo, stretch=1)
        sound_row.addWidget(self.preview_sound_btn)
        sound_row.addWidget(self.sound_volume_slider)
        sound_row.addWidget(self.sound_volume_label)
        uf.addRow(self.lbl_sound, sound_row)

        self.lbl_custom_sound = QLabel()
        self.custom_sound_row_widget = QWidget()
        custom_sound_row = QHBoxLayout(self.custom_sound_row_widget)
        custom_sound_row.setContentsMargins(0, 0, 0, 0)
        self.custom_sound_edit = QLineEdit()
        self.browse_sound_btn = QPushButton()
        self.browse_sound_btn.setMinimumWidth(68)
        self.browse_sound_btn.clicked.connect(self._on_browse_sound)
        custom_sound_row.addWidget(self.custom_sound_edit, stretch=1)
        custom_sound_row.addWidget(self.browse_sound_btn)
        uf.addRow(self.lbl_custom_sound, self.custom_sound_row_widget)

        self.lbl_context = QLabel()
        self.context_chk = QCheckBox()
        uf.addRow(self.lbl_context, self.context_chk)

        self.lbl_math_wrap = QLabel()
        self.math_wrap_combo = QComboBox()
        self.math_wrap_combo.addItem("", "inline")
        self.math_wrap_combo.addItem("", "block")
        self.math_wrap_combo.addItem("", "raw")
        uf.addRow(self.lbl_math_wrap, self.math_wrap_combo)

        self.lbl_inject = QLabel()
        self.inject_combo = QComboBox()
        self.inject_combo.addItem("", "auto")
        self.inject_combo.addItem("", "unicode")
        self.inject_combo.addItem("", "clipboard")
        uf.addRow(self.lbl_inject, self.inject_combo)

        self.lbl_opacity = QLabel()
        opacity_row = QHBoxLayout()
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(60, 100)
        self.opacity_label = QLabel("94%")
        self.opacity_label.setFixedWidth(40)
        self.opacity_slider.valueChanged.connect(lambda v: self.opacity_label.setText(f"{v}%"))
        opacity_row.addWidget(self.opacity_slider)
        opacity_row.addWidget(self.opacity_label)
        uf.addRow(self.lbl_opacity, opacity_row)

        self.lbl_fs_opacity = QLabel()
        fs_opacity_row = QHBoxLayout()
        self.fs_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.fs_opacity_slider.setRange(6, 65)
        self.fs_opacity_label = QLabel("22%")
        self.fs_opacity_label.setFixedWidth(40)
        self.fs_opacity_slider.valueChanged.connect(lambda v: self.fs_opacity_label.setText(f"{v}%"))
        fs_opacity_row.addWidget(self.fs_opacity_slider)
        fs_opacity_row.addWidget(self.fs_opacity_label)
        uf.addRow(self.lbl_fs_opacity, fs_opacity_row)

        self.lbl_fs_auto_hide = QLabel()
        self.fs_auto_hide_chk = QCheckBox()
        uf.addRow(self.lbl_fs_auto_hide, self.fs_auto_hide_chk)

        self.lbl_fs_click_place = QLabel()
        self.fs_click_place_chk = QCheckBox()
        uf.addRow(self.lbl_fs_click_place, self.fs_click_place_chk)

        root.addWidget(self.ux_box)

        # --- Test status & Config Path ---
        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: #374151; font-size: 12px;")
        root.addWidget(self.status_label)

        self.path_note = QLabel()
        self.path_note.setWordWrap(True)
        self.path_note.setStyleSheet("color: #6B7280; font-size: 11px;")
        root.addWidget(self.path_note)

        # --- Buttons ---
        btn_row = QHBoxLayout()
        self.test_btn = QPushButton()
        self.test_btn.clicked.connect(self._on_test_clicked)
        btn_row.addWidget(self.test_btn)
        btn_row.addStretch()

        self.cancel_btn = QPushButton()
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = QPushButton()
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.save_btn)
        root.addLayout(btn_row)

    def _apply_translations(self) -> None:
        self.setWindowTitle(self._t("settings_title", app=APP_NAME))
        self.engine_box.setTitle(self._t("group_engine"))
        self.lbl_engine_type.setText(self._t("lbl_engine_type"))
        self.engine_type_combo.setItemText(0, self._t("engine_vlm"))
        self.engine_type_combo.setItemText(1, self._t("engine_rapidocr"))
        self.lbl_preset.setText(self._t("lbl_preset"))
        self.lbl_base_url.setText(self._t("lbl_base_url"))
        self.base_url_edit.setPlaceholderText(self._t("ph_base_url"))
        self.lbl_api_key.setText(self._t("lbl_api_key"))
        self.api_key_edit.setPlaceholderText(self._t("ph_api_key"))
        self.toggle_key_btn.setText(
            self._t("btn_hide") if self.toggle_key_btn.isChecked() else self._t("btn_show")
        )
        self.lbl_model.setText(self._t("lbl_model"))
        self.model_edit.setPlaceholderText(self._t("ph_model"))
        self.lbl_timeout.setText(self._t("lbl_timeout"))
        self.timeout_spin.setSuffix(self._t("suffix_sec"))

        self.ux_box.setTitle(self._t("group_ux"))
        self.lbl_ui_lang.setText(self._t("lbl_ui_lang"))
        self.lbl_mode.setText(self._t("lbl_mode"))
        self.mode_combo.setItemText(0, self._t("mode_opt_multilingual"))
        self.mode_combo.setItemText(1, self._t("mode_opt_math"))
        self.lbl_scripts.setText(self._t("lbl_scripts"))
        self.lbl_languages_hint.setText(self._t("lbl_languages_hint"))
        self.languages_edit.setPlaceholderText(self._t("ph_languages_hint"))
        self.lbl_auto_commit.setText(self._t("lbl_auto_commit"))
        self.auto_commit_chk.setText(self._t("chk_auto_commit"))
        self.lbl_debounce.setText(self._t("lbl_debounce"))
        self.debounce_spin.setSuffix(self._t("suffix_ms"))
        self.lbl_right_click.setText(self._t("lbl_right_click"))
        self.right_click_chk.setText(self._t("chk_right_click"))
        self.lbl_scribble_erase.setText(self._t("lbl_scribble_erase"))
        self.scribble_erase_chk.setText(self._t("chk_scribble_erase"))

        self.lbl_sound.setText(self._t("lbl_sound"))
        self.sound_preset_combo.setItemText(0, self._t("sound_ding"))
        self.sound_preset_combo.setItemText(1, self._t("sound_crystal"))
        self.sound_preset_combo.setItemText(2, self._t("sound_pop"))
        self.sound_preset_combo.setItemText(3, self._t("sound_custom"))
        self.sound_preset_combo.setItemText(4, self._t("sound_none"))
        self.preview_sound_btn.setText(self._t("btn_preview_sound"))
        self.lbl_custom_sound.setText(self._t("lbl_custom_sound"))
        self.custom_sound_edit.setPlaceholderText(self._t("ph_custom_sound"))
        self.browse_sound_btn.setText(self._t("btn_browse"))
        self.lbl_context.setText(self._t("lbl_context"))
        self.context_chk.setText(self._t("chk_context"))

        self.lbl_math_wrap.setText(self._t("lbl_math_wrap"))
        self.math_wrap_combo.setItemText(0, self._t("math_inline"))
        self.math_wrap_combo.setItemText(1, self._t("math_block"))
        self.math_wrap_combo.setItemText(2, self._t("math_raw"))

        self.lbl_inject.setText(self._t("lbl_inject"))
        self.inject_combo.setItemText(0, self._t("inject_auto"))
        self.inject_combo.setItemText(1, self._t("inject_unicode"))
        self.inject_combo.setItemText(2, self._t("inject_clipboard"))

        self.lbl_opacity.setText(self._t("lbl_opacity"))
        self.lbl_fs_opacity.setText(self._t("lbl_fs_opacity"))
        self.lbl_fs_auto_hide.setText(self._t("lbl_fs_auto_hide"))
        self.fs_auto_hide_chk.setText(self._t("chk_fs_auto_hide"))
        self.lbl_fs_click_place.setText(self._t("lbl_fs_click_place"))
        self.fs_click_place_chk.setText(self._t("chk_fs_click_place"))
        self.path_note.setText(self._t("cfg_path_note", path=get_config_path()))
        self.test_btn.setText(self._t("btn_test"))
        self.cancel_btn.setText(self._t("btn_cancel"))
        self.save_btn.setText(self._t("btn_save"))
        self.adjustSize()

    def _populate(self) -> None:
        eng_idx = self.engine_type_combo.findData(self._config.engine_type)
        if eng_idx >= 0:
            self.engine_type_combo.blockSignals(True)
            self.engine_type_combo.setCurrentIndex(eng_idx)
            self.engine_type_combo.blockSignals(False)

        idx = self.preset_combo.findText(self._config.provider_preset)
        if idx >= 0:
            self.preset_combo.blockSignals(True)
            self.preset_combo.setCurrentIndex(idx)
            self.preset_combo.blockSignals(False)

        lang_idx = self.ui_lang_combo.findData(self._config.ui_language)
        if lang_idx >= 0:
            self.ui_lang_combo.blockSignals(True)
            self.ui_lang_combo.setCurrentIndex(lang_idx)
            self.ui_lang_combo.blockSignals(False)

        mode_idx = self.mode_combo.findData(self._config.mode)
        if mode_idx >= 0:
            self.mode_combo.setCurrentIndex(mode_idx)

        self.base_url_edit.setText(self._config.api_base_url)
        self.api_key_edit.setText(self._config.api_key)
        self.model_edit.setText(self._config.model)
        self.timeout_spin.setValue(float(self._config.timeout_sec))
        enabled = set(self._config.selected_scripts)
        for code, cb in self.script_checkboxes.items():
            cb.setChecked(code in enabled)
        self.languages_edit.setText(self._config.languages_hint)
        self.auto_commit_chk.setChecked(self._config.auto_commit)
        self.debounce_spin.setValue(int(self._config.debounce_ms))
        self.right_click_chk.setChecked(self._config.right_click_submit)
        self.scribble_erase_chk.setChecked(self._config.scribble_erase)

        s_idx = self.sound_preset_combo.findData(self._config.sound_preset)
        if s_idx >= 0:
            self.sound_preset_combo.blockSignals(True)
            self.sound_preset_combo.setCurrentIndex(s_idx)
            self.sound_preset_combo.blockSignals(False)
        self.sound_volume_slider.setValue(int(round(self._config.sound_volume * 100)))
        self.custom_sound_edit.setText(self._config.custom_sound_path)
        self._on_sound_preset_changed()

        self.context_chk.setChecked(self._config.context_enabled)

        m_idx = self.math_wrap_combo.findData(self._config.math_wrap)
        if m_idx >= 0:
            self.math_wrap_combo.setCurrentIndex(m_idx)

        i_idx = self.inject_combo.findData(self._config.inject_strategy)
        if i_idx >= 0:
            self.inject_combo.setCurrentIndex(i_idx)

        self.opacity_slider.setValue(int(round(self._config.canvas_opacity * 100)))
        self.fs_opacity_slider.setValue(int(round(self._config.fullscreen_opacity * 100)))
        self.fs_auto_hide_chk.setChecked(self._config.fullscreen_auto_hide)
        self.fs_click_place_chk.setChecked(self._config.fullscreen_click_to_place)
        self._on_engine_type_changed()

    def _on_engine_type_changed(self) -> None:
        is_vlm = str(self.engine_type_combo.currentData() or ENGINE_VLM) == ENGINE_VLM
        for w in (
            self.preset_combo,
            self.base_url_edit,
            self.api_key_edit,
            self.toggle_key_btn,
            self.model_edit,
            self.timeout_spin,
        ):
            w.setEnabled(is_vlm)

    def _on_sound_preset_changed(self) -> None:
        preset = str(self.sound_preset_combo.currentData() or SOUND_DING)
        is_custom = preset == SOUND_CUSTOM
        is_enabled = preset != SOUND_NONE
        self.lbl_custom_sound.setVisible(is_custom)
        self.custom_sound_row_widget.setVisible(is_custom)
        self.preview_sound_btn.setEnabled(is_enabled)
        self.sound_volume_slider.setEnabled(is_enabled)
        self.adjustSize()

    def _on_preview_sound(self) -> None:
        preset = str(self.sound_preset_combo.currentData() or SOUND_DING)
        vol = self.sound_volume_slider.value() / 100.0
        play_commit_sound(
            self._config,
            preset_override=preset,
            custom_path_override=self.custom_sound_edit.text().strip(),
            volume_override=vol,
        )

    def _on_browse_sound(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            self._t("dlg_pick_sound"),
            self.custom_sound_edit.text().strip(),
            "Audio Files (*.wav *.mp3 *.ogg *.flac *.m4a);;All Files (*.*)",
        )
        if path:
            self.custom_sound_edit.setText(path)
            self._on_preview_sound()

    def _on_ui_lang_changed(self) -> None:
        code = str(self.ui_lang_combo.currentData() or "zh")
        self._lang = code
        self._apply_translations()
        self.language_preview_changed.emit(code)

    def _on_preset_changed(self, name: str) -> None:
        preset = PROVIDER_PRESETS.get(name)
        if not preset:
            return
        if preset["api_base_url"]:
            self.base_url_edit.setText(preset["api_base_url"])
        if preset["model"]:
            self.model_edit.setText(preset["model"])

    def _toggle_key_visibility(self, checked: bool) -> None:
        self.api_key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.toggle_key_btn.setText(self._t("btn_hide") if checked else self._t("btn_show"))

    def _collect_config(self) -> AppConfig:
        cfg = deepcopy(self._config)
        cfg.engine_type = str(self.engine_type_combo.currentData() or ENGINE_VLM)
        cfg.provider_preset = self.preset_combo.currentText()
        cfg.api_base_url = self.base_url_edit.text().strip()
        cfg.api_key = self.api_key_edit.text().strip()
        cfg.model = self.model_edit.text().strip()
        cfg.timeout_sec = float(self.timeout_spin.value())
        cfg.ui_language = str(self.ui_lang_combo.currentData() or "zh")
        cfg.mode = str(self.mode_combo.currentData() or MODE_MULTILINGUAL)
        cfg.selected_scripts = [
            code for code, cb in self.script_checkboxes.items() if cb.isChecked()
        ]
        cfg.languages_hint = self.languages_edit.text().strip()
        cfg.auto_commit = self.auto_commit_chk.isChecked()
        cfg.debounce_ms = int(self.debounce_spin.value())
        cfg.right_click_submit = self.right_click_chk.isChecked()
        cfg.scribble_erase = self.scribble_erase_chk.isChecked()
        cfg.sound_preset = str(self.sound_preset_combo.currentData() or SOUND_DING)
        cfg.custom_sound_path = self.custom_sound_edit.text().strip()
        cfg.sound_volume = self.sound_volume_slider.value() / 100.0
        cfg.context_enabled = self.context_chk.isChecked()
        cfg.math_wrap = str(self.math_wrap_combo.currentData())
        cfg.inject_strategy = str(self.inject_combo.currentData())
        cfg.canvas_opacity = self.opacity_slider.value() / 100.0
        cfg.fullscreen_opacity = self.fs_opacity_slider.value() / 100.0
        cfg.fullscreen_auto_hide = self.fs_auto_hide_chk.isChecked()
        cfg.fullscreen_click_to_place = self.fs_click_place_chk.isChecked()
        return cfg

    def _on_test_clicked(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.test_btn.setEnabled(False)
        self.status_label.setStyleSheet("color: #2563EB; font-size: 12px;")
        self.status_label.setText(self._t("testing_conn"))
        self._worker = _ConnectionTestWorker(self._collect_config())
        self._worker.finished_result.connect(self._on_test_done)
        self._worker.start()

    def _on_test_done(self, ok: bool, msg: str) -> None:
        self.test_btn.setEnabled(True)
        color = "#059669" if ok else "#DC2626"
        self.status_label.setStyleSheet(f"color: {color}; font-size: 12px;")
        self.status_label.setText(msg)

    def _on_save(self) -> None:
        self._config = self._collect_config()
        self.accept()

    def result_config(self) -> AppConfig:
        return self._config
