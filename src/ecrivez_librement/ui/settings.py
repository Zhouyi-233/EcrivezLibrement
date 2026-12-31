"""Clean 3-tab settings dialog for VLM engine, writing preferences, and appearance."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME
from .. import config as config_mod
from ..config import (
    DEFAULT_PRESET_ID,
    PROVIDER_PRESETS,
    SCRIPT_PRESETS,
    AppConfig,
    build_languages_description,
    get_config_path,
)
from ..engines.base import MODE_MATH_LATEX, MODE_MULTILINGUAL
from ..engines.llama_cpp_ctl import (
    LlamaServerStatus,
    LocalLlamaModel,
    detect_llama_cpp_dir,
    get_llama_server_status,
    parse_port_from_url,
    scan_local_models,
    start_llama_server,
    stop_llama_server,
    warmup_llama_server_async,
)
from ..engines.router import ENGINE_VLM, create_backend
from ..i18n import UI_LANGUAGES, tr
from .sound import (
    SOUND_CRYSTAL,
    SOUND_CUSTOM,
    SOUND_DING,
    SOUND_NONE,
    SOUND_POP,
    play_commit_sound,
)

_CTX_SIZE_CHOICES = (1024, 2048, 4096, 8192)

_DIALOG_STYLESHEET = """
QDialog {
    background-color: #FFFFFF;
}
QTabWidget::pane {
    border: none;
    background: transparent;
    margin-top: 6px;
}
QTabBar::tab {
    background-color: #F8FAFC;
    color: #475569;
    border: 1px solid #E2E8F0;
    border-radius: 7px;
    padding: 6px 15px;
    margin-right: 6px;
    font-weight: 500;
}
QTabBar::tab:selected {
    background-color: #EFF6FF;
    color: #1D4ED8;
    border-color: #93C5FD;
    font-weight: 600;
}
QTabBar::tab:hover:!selected {
    background-color: #F1F5F9;
}
QFrame#SectionCard {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 8px;
}
QFrame#LlamaCard {
    background-color: #F0FDF4;
    border: 1px solid #BBF7D0;
    border-radius: 8px;
}
QLabel#CardTitle {
    color: #475569;
    font-weight: 600;
    font-size: 12px;
}
QLabel#LlamaCardTitle {
    color: #166534;
    font-weight: 600;
    font-size: 12px;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 4px 8px;
    min-height: 20px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #3B82F6;
}
QPushButton {
    background-color: #FFFFFF;
    color: #1E293B;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    padding: 5px 12px;
}
QPushButton:hover {
    background-color: #F8FAFC;
    border-color: #94A3B8;
}
QPushButton:disabled {
    color: #94A3B8;
    background-color: #F8FAFC;
    border-color: #E2E8F0;
}
QPushButton#PrimaryBtn {
    background-color: #2563EB;
    color: #FFFFFF;
    border: 1px solid #1D4ED8;
    font-weight: 600;
}
QPushButton#PrimaryBtn:hover {
    background-color: #1D4ED8;
}
QPushButton#DangerBtn {
    background-color: #FEF2F2;
    color: #DC2626;
    border: 1px solid #FCA5A5;
}
QPushButton#DangerBtn:hover {
    background-color: #FEE2E2;
}
QPushButton#DangerBtn:disabled {
    background-color: #F8FAFC;
    color: #94A3B8;
    border-color: #E2E8F0;
}
"""


class _ConnectionTestWorker(QThread):
    finished_result = Signal(bool, str)

    def __init__(self, cfg: AppConfig) -> None:
        super().__init__()
        self._cfg = cfg

    def run(self) -> None:
        backend = create_backend(self._cfg)
        ok, msg = backend.test_connection()
        self.finished_result.emit(ok, msg)


class _LlamaStatusWorker(QThread):
    status_ready = Signal(object)

    def __init__(self, port: int) -> None:
        super().__init__()
        self._port = port

    def run(self) -> None:
        st = get_llama_server_status(port=self._port, timeout=0.8)
        self.status_ready.emit(st)


class _LlamaActionWorker(QThread):
    action_done = Signal(str, bool, str)

    def __init__(
        self,
        action: str,
        llama_dir: Path | None = None,
        model: LocalLlamaModel | None = None,
        port: int = 8080,
        ctx_size: int = 2048,
        lang: str = "zh",
    ) -> None:
        super().__init__()
        self._action = action
        self._llama_dir = llama_dir
        self._model = model
        self._port = port
        self._ctx_size = ctx_size
        self._lang = lang

    def run(self) -> None:
        if self._action == "stop":
            ok, msg = stop_llama_server(wait_sec=3.5)
            self.action_done.emit("stop", ok, msg)
            return
        if self._llama_dir is None or self._model is None:
            self.action_done.emit("start", False, "missing_args")
            return
        ok, msg = start_llama_server(
            self._llama_dir,
            self._model,
            port=self._port,
            ctx_size=self._ctx_size,
            lang=self._lang,
        )
        self.action_done.emit("start", ok, msg)


def _make_card(object_name: str = "SectionCard") -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName(object_name)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(12, 10, 12, 10)
    layout.setSpacing(8)
    return card, layout


class SettingsDialog(QDialog):
    """Compact 3-tab settings dialog with hover tooltips and live llama.cpp control."""

    language_preview_changed = Signal(str)

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self._config = deepcopy(config)
        self._lang = self._config.ui_language or "zh"
        self._worker: _ConnectionTestWorker | None = None
        self._llama_status_worker: _LlamaStatusWorker | None = None
        self._llama_action_worker: _LlamaActionWorker | None = None
        self._llama_models: list[LocalLlamaModel] = []
        self._llama_status = LlamaServerStatus(
            state="stopped", port=int(self._config.llama_cpp_port or 8080)
        )
        self._llama_busy_action: str = ""

        self.setMinimumWidth(560)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setStyleSheet(_DIALOG_STYLESHEET)

        self._build_ui()
        self._populate()
        self._apply_translations()
        self._refresh_llama_models()
        self._update_llama_ctl_visibility()

        self._llama_poll_timer = QTimer(self)
        self._llama_poll_timer.setInterval(2000)
        self._llama_poll_timer.timeout.connect(self._poll_llama_status)
        self._llama_poll_timer.start()
        self._poll_llama_status()

    def _t(self, key: str, **kwargs) -> str:
        return tr(self._lang, key, **kwargs)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_engine_tab(), "")
        self.tabs.addTab(self._build_writing_tab(), "")
        self.tabs.addTab(self._build_appearance_tab(), "")
        root.addWidget(self.tabs, stretch=1)

        # --- Status & Config Path ---
        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: #374151; font-size: 12px;")
        self.status_label.setVisible(False)
        root.addWidget(self.status_label)

        self.path_note = QLabel()
        self.path_note.setWordWrap(True)
        self.path_note.setStyleSheet("color: #94A3B8; font-size: 11px;")
        root.addWidget(self.path_note)

        # --- Fixed Footer Buttons ---
        footer_line = QFrame()
        footer_line.setFrameShape(QFrame.Shape.HLine)
        footer_line.setStyleSheet("color: #E2E8F0;")
        root.addWidget(footer_line)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 2, 0, 0)
        self.test_btn = QPushButton()
        self.test_btn.clicked.connect(self._on_test_clicked)
        btn_row.addWidget(self.test_btn)
        btn_row.addStretch()

        self.cancel_btn = QPushButton()
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = QPushButton()
        self.save_btn.setObjectName("PrimaryBtn")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.save_btn)
        root.addLayout(btn_row)

    def _build_engine_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 4, 2, 4)
        layout.setSpacing(10)

        # Card 1: API config
        api_card, api_vbox = _make_card("SectionCard")
        self.card_api_title = QLabel()
        self.card_api_title.setObjectName("CardTitle")
        api_vbox.addWidget(self.card_api_title)

        ef = QFormLayout()
        ef.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        ef.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        ef.setHorizontalSpacing(10)
        ef.setVerticalSpacing(8)

        self.lbl_preset = QLabel()
        self.preset_combo = QComboBox()
        self.preset_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        for preset_id in PROVIDER_PRESETS:
            self.preset_combo.addItem("", preset_id)
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        ef.addRow(self.lbl_preset, self.preset_combo)

        self.lbl_base_url = QLabel()
        self.base_url_edit = QLineEdit()
        ef.addRow(self.lbl_base_url, self.base_url_edit)

        self.lbl_model = QLabel()
        self.model_edit = QLineEdit()
        ef.addRow(self.lbl_model, self.model_edit)

        self.lbl_api_key = QLabel()
        key_timeout_row = QHBoxLayout()
        key_timeout_row.setSpacing(6)
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.toggle_key_btn = QPushButton()
        self.toggle_key_btn.setMinimumWidth(56)
        self.toggle_key_btn.setCheckable(True)
        self.toggle_key_btn.toggled.connect(self._toggle_key_visibility)
        self.lbl_timeout = QLabel()
        self.timeout_spin = QDoubleSpinBox()
        self.timeout_spin.setRange(5.0, 120.0)
        self.timeout_spin.setSingleStep(5.0)
        self.timeout_spin.setDecimals(0)
        self.timeout_spin.setFixedWidth(84)
        key_timeout_row.addWidget(self.api_key_edit, stretch=1)
        key_timeout_row.addWidget(self.toggle_key_btn)
        key_timeout_row.addSpacing(6)
        key_timeout_row.addWidget(self.lbl_timeout)
        key_timeout_row.addWidget(self.timeout_spin)
        ef.addRow(self.lbl_api_key, key_timeout_row)

        api_vbox.addLayout(ef)
        layout.addWidget(api_card)

        # Card 2: Local llama.cpp control
        self.llama_card, llama_vbox = _make_card("LlamaCard")
        self.card_llama_title = QLabel()
        self.card_llama_title.setObjectName("LlamaCardTitle")
        llama_vbox.addWidget(self.card_llama_title)

        # Row 1: status + model selector + Start/Stop/Refresh
        self.llama_ctl_row_widget = QWidget()
        ctl_row = QHBoxLayout(self.llama_ctl_row_widget)
        ctl_row.setContentsMargins(0, 0, 0, 0)
        ctl_row.setSpacing(6)
        self.llama_status_label = QLabel()
        self.llama_status_label.setMinimumWidth(106)
        self.llama_model_combo = QComboBox()
        self.llama_model_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.llama_start_btn = QPushButton()
        self.llama_start_btn.setMinimumWidth(56)
        self.llama_start_btn.clicked.connect(self._on_llama_start_clicked)
        self.llama_stop_btn = QPushButton()
        self.llama_stop_btn.setObjectName("DangerBtn")
        self.llama_stop_btn.setMinimumWidth(56)
        self.llama_stop_btn.clicked.connect(self._on_llama_stop_clicked)
        self.llama_refresh_btn = QPushButton("↻")
        self.llama_refresh_btn.setFixedWidth(32)
        self.llama_refresh_btn.setStyleSheet("padding: 4px 0px;")
        self.llama_refresh_btn.clicked.connect(self._on_llama_refresh_clicked)
        ctl_row.addWidget(self.llama_status_label)
        ctl_row.addWidget(self.llama_model_combo, stretch=1)
        ctl_row.addWidget(self.llama_start_btn)
        ctl_row.addWidget(self.llama_stop_btn)
        ctl_row.addWidget(self.llama_refresh_btn)
        llama_vbox.addWidget(self.llama_ctl_row_widget)

        # Row 2: llama.cpp Dir
        self.llama_dir_row_widget = QWidget()
        dir_row = QHBoxLayout(self.llama_dir_row_widget)
        dir_row.setContentsMargins(0, 0, 0, 0)
        dir_row.setSpacing(6)
        self.lbl_llama_dir = QLabel()
        self.llama_dir_edit = QLineEdit()
        self.llama_dir_edit.editingFinished.connect(self._refresh_llama_models)
        self.browse_llama_dir_btn = QPushButton()
        self.browse_llama_dir_btn.setMinimumWidth(62)
        self.browse_llama_dir_btn.clicked.connect(self._on_browse_llama_dir)
        dir_row.addWidget(self.lbl_llama_dir)
        dir_row.addWidget(self.llama_dir_edit, stretch=1)
        dir_row.addWidget(self.browse_llama_dir_btn)
        llama_vbox.addWidget(self.llama_dir_row_widget)

        # Row 3: Port + Context + auto-save hint
        self.llama_params_row_widget = QWidget()
        params_row = QHBoxLayout(self.llama_params_row_widget)
        params_row.setContentsMargins(0, 0, 0, 0)
        params_row.setSpacing(6)
        self.lbl_llama_port = QLabel()
        self.llama_port_spin = QSpinBox()
        self.llama_port_spin.setRange(1024, 65535)
        self.llama_port_spin.setFixedWidth(82)
        self.llama_port_spin.valueChanged.connect(self._on_llama_port_changed)
        self.lbl_llama_ctx = QLabel()
        self.llama_ctx_combo = QComboBox()
        for ctx_val in _CTX_SIZE_CHOICES:
            self.llama_ctx_combo.addItem(str(ctx_val), ctx_val)
        self.llama_ctx_combo.setFixedWidth(86)
        self.llama_autosave_label = QLabel()
        self.llama_autosave_label.setStyleSheet("color: #15803D; font-size: 11px;")
        params_row.addWidget(self.lbl_llama_port)
        params_row.addWidget(self.llama_port_spin)
        params_row.addSpacing(8)
        params_row.addWidget(self.lbl_llama_ctx)
        params_row.addWidget(self.llama_ctx_combo)
        params_row.addStretch()
        params_row.addWidget(self.llama_autosave_label)
        llama_vbox.addWidget(self.llama_params_row_widget)

        layout.addWidget(self.llama_card)
        layout.addStretch()
        return page

    def _build_writing_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 4, 2, 4)
        layout.setSpacing(10)

        # Card 1: Scripts
        scripts_card, scripts_vbox = _make_card("SectionCard")
        self.card_scripts_title = QLabel()
        self.card_scripts_title.setObjectName("CardTitle")
        scripts_vbox.addWidget(self.card_scripts_title)

        scripts_grid = QGridLayout()
        scripts_grid.setContentsMargins(0, 0, 0, 0)
        scripts_grid.setHorizontalSpacing(16)
        scripts_grid.setVerticalSpacing(6)
        self.script_checkboxes: dict[str, QCheckBox] = {}
        for idx, (code, label, _desc) in enumerate(SCRIPT_PRESETS):
            cb = QCheckBox(label)
            self.script_checkboxes[code] = cb
            scripts_grid.addWidget(cb, idx // 2, idx % 2)
        scripts_vbox.addLayout(scripts_grid)

        hint_row = QHBoxLayout()
        hint_row.setSpacing(8)
        self.lbl_languages_hint = QLabel()
        self.languages_edit = QLineEdit()
        hint_row.addWidget(self.lbl_languages_hint)
        hint_row.addWidget(self.languages_edit, stretch=1)
        scripts_vbox.addLayout(hint_row)
        layout.addWidget(scripts_card)

        # Card 2: Mode & Math
        math_card, math_vbox = _make_card("SectionCard")
        self.card_mode_math_title = QLabel()
        self.card_mode_math_title.setObjectName("CardTitle")
        math_vbox.addWidget(self.card_mode_math_title)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(8)
        self.lbl_mode = QLabel()
        self.mode_combo = QComboBox()
        self.mode_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.mode_combo.addItem("", MODE_MULTILINGUAL)
        self.mode_combo.addItem("", MODE_MATH_LATEX)
        self.lbl_math_wrap = QLabel()
        self.math_wrap_combo = QComboBox()
        self.math_wrap_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.math_wrap_combo.addItem("", "inline")
        self.math_wrap_combo.addItem("", "block")
        self.math_wrap_combo.addItem("", "raw")
        mode_row.addWidget(self.lbl_mode)
        mode_row.addWidget(self.mode_combo, stretch=1)
        mode_row.addSpacing(8)
        mode_row.addWidget(self.lbl_math_wrap)
        mode_row.addWidget(self.math_wrap_combo, stretch=1)
        math_vbox.addLayout(mode_row)

        self.math_auto_return_chk = QCheckBox()
        math_vbox.addWidget(self.math_auto_return_chk)
        layout.addWidget(math_card)

        # Card 3: Writing Habits
        habits_card, habits_vbox = _make_card("SectionCard")
        self.card_habits_title = QLabel()
        self.card_habits_title.setObjectName("CardTitle")
        habits_vbox.addWidget(self.card_habits_title)

        auto_row = QHBoxLayout()
        auto_row.setSpacing(8)
        self.auto_commit_chk = QCheckBox()
        self.lbl_debounce = QLabel()
        self.debounce_spin = QSpinBox()
        self.debounce_spin.setRange(250, 5000)
        self.debounce_spin.setSingleStep(100)
        self.debounce_spin.setFixedWidth(96)
        auto_row.addWidget(self.auto_commit_chk)
        auto_row.addSpacing(12)
        auto_row.addWidget(self.lbl_debounce)
        auto_row.addWidget(self.debounce_spin)
        auto_row.addStretch()
        habits_vbox.addLayout(auto_row)

        toggles_row = QHBoxLayout()
        toggles_row.setSpacing(16)
        self.right_click_chk = QCheckBox()
        self.scribble_erase_chk = QCheckBox()
        self.context_chk = QCheckBox()
        toggles_row.addWidget(self.right_click_chk)
        toggles_row.addWidget(self.scribble_erase_chk)
        toggles_row.addWidget(self.context_chk)
        toggles_row.addStretch()
        habits_vbox.addLayout(toggles_row)

        layout.addWidget(habits_card)
        layout.addStretch()
        return page

    def _build_appearance_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 4, 2, 4)
        layout.setSpacing(10)

        # Card 1: UI Language & Sound
        lang_card, lang_vbox = _make_card("SectionCard")
        self.card_lang_sound_title = QLabel()
        self.card_lang_sound_title.setObjectName("CardTitle")
        lang_vbox.addWidget(self.card_lang_sound_title)

        lf = QFormLayout()
        lf.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lf.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        lf.setHorizontalSpacing(10)
        lf.setVerticalSpacing(8)

        self.lbl_ui_lang = QLabel()
        self.ui_lang_combo = QComboBox()
        for code, display in UI_LANGUAGES:
            self.ui_lang_combo.addItem(display, code)
        self.ui_lang_combo.currentIndexChanged.connect(self._on_ui_lang_changed)
        lf.addRow(self.lbl_ui_lang, self.ui_lang_combo)

        self.lbl_sound = QLabel()
        sound_row = QHBoxLayout()
        sound_row.setSpacing(6)
        self.sound_preset_combo = QComboBox()
        self.sound_preset_combo.addItem("", SOUND_DING)
        self.sound_preset_combo.addItem("", SOUND_CRYSTAL)
        self.sound_preset_combo.addItem("", SOUND_POP)
        self.sound_preset_combo.addItem("", SOUND_CUSTOM)
        self.sound_preset_combo.addItem("", SOUND_NONE)
        self.sound_preset_combo.currentIndexChanged.connect(self._on_sound_preset_changed)
        self.preview_sound_btn = QPushButton()
        self.preview_sound_btn.setMinimumWidth(54)
        self.preview_sound_btn.clicked.connect(self._on_preview_sound)
        self.sound_volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.sound_volume_slider.setRange(0, 100)
        self.sound_volume_slider.setFixedWidth(96)
        self.sound_volume_label = QLabel("72%")
        self.sound_volume_label.setFixedWidth(36)
        self.sound_volume_slider.valueChanged.connect(
            lambda v: self.sound_volume_label.setText(f"{v}%")
        )
        sound_row.addWidget(self.sound_preset_combo, stretch=1)
        sound_row.addWidget(self.preview_sound_btn)
        sound_row.addWidget(self.sound_volume_slider)
        sound_row.addWidget(self.sound_volume_label)
        lf.addRow(self.lbl_sound, sound_row)

        self.lbl_custom_sound = QLabel()
        self.custom_sound_row_widget = QWidget()
        custom_sound_row = QHBoxLayout(self.custom_sound_row_widget)
        custom_sound_row.setContentsMargins(0, 0, 0, 0)
        custom_sound_row.setSpacing(6)
        self.custom_sound_edit = QLineEdit()
        self.browse_sound_btn = QPushButton()
        self.browse_sound_btn.setMinimumWidth(62)
        self.browse_sound_btn.clicked.connect(self._on_browse_sound)
        custom_sound_row.addWidget(self.custom_sound_edit, stretch=1)
        custom_sound_row.addWidget(self.browse_sound_btn)
        lf.addRow(self.lbl_custom_sound, self.custom_sound_row_widget)

        lang_vbox.addLayout(lf)
        layout.addWidget(lang_card)

        # Card 2: Canvas & Fullscreen
        fs_card, fs_vbox = _make_card("SectionCard")
        self.card_canvas_fs_title = QLabel()
        self.card_canvas_fs_title.setObjectName("CardTitle")
        fs_vbox.addWidget(self.card_canvas_fs_title)

        ff = QFormLayout()
        ff.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        ff.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        ff.setHorizontalSpacing(10)
        ff.setVerticalSpacing(8)

        self.lbl_opacity = QLabel()
        opacity_row = QHBoxLayout()
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(60, 100)
        self.opacity_label = QLabel("94%")
        self.opacity_label.setFixedWidth(38)
        self.opacity_slider.valueChanged.connect(lambda v: self.opacity_label.setText(f"{v}%"))
        opacity_row.addWidget(self.opacity_slider)
        opacity_row.addWidget(self.opacity_label)
        ff.addRow(self.lbl_opacity, opacity_row)

        self.lbl_fs_opacity = QLabel()
        fs_opacity_row = QHBoxLayout()
        self.fs_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.fs_opacity_slider.setRange(6, 65)
        self.fs_opacity_label = QLabel("22%")
        self.fs_opacity_label.setFixedWidth(38)
        self.fs_opacity_slider.valueChanged.connect(lambda v: self.fs_opacity_label.setText(f"{v}%"))
        fs_opacity_row.addWidget(self.fs_opacity_slider)
        fs_opacity_row.addWidget(self.fs_opacity_label)
        ff.addRow(self.lbl_fs_opacity, fs_opacity_row)
        fs_vbox.addLayout(ff)

        fs_chk_row = QHBoxLayout()
        fs_chk_row.setSpacing(18)
        self.fs_auto_hide_chk = QCheckBox()
        self.fs_click_place_chk = QCheckBox()
        fs_chk_row.addWidget(self.fs_auto_hide_chk)
        fs_chk_row.addWidget(self.fs_click_place_chk)
        fs_chk_row.addStretch()
        fs_vbox.addLayout(fs_chk_row)
        layout.addWidget(fs_card)

        # Card 3: Text Injection
        inj_card, inj_vbox = _make_card("SectionCard")
        self.card_injection_title = QLabel()
        self.card_injection_title.setObjectName("CardTitle")
        inj_vbox.addWidget(self.card_injection_title)

        inj_row = QHBoxLayout()
        inj_row.setSpacing(8)
        self.lbl_inject = QLabel()
        self.inject_combo = QComboBox()
        self.inject_combo.addItem("", "auto")
        self.inject_combo.addItem("", "unicode")
        self.inject_combo.addItem("", "clipboard")
        inj_row.addWidget(self.lbl_inject)
        inj_row.addWidget(self.inject_combo, stretch=1)
        inj_vbox.addLayout(inj_row)

        self.debug_logging_chk = QCheckBox()
        inj_vbox.addWidget(self.debug_logging_chk)
        layout.addWidget(inj_card)

        layout.addStretch()
        return page

    def _apply_translations(self) -> None:
        self.setWindowTitle(self._t("settings_title", app=APP_NAME))
        self.tabs.setTabText(0, self._t("tab_engine"))
        self.tabs.setTabText(1, self._t("tab_writing"))
        self.tabs.setTabText(2, self._t("tab_appearance"))

        # Tab 1: Engine
        self.card_api_title.setText(self._t("card_api"))
        self.card_llama_title.setText(self._t("card_llama"))
        self.lbl_preset.setText(self._t("lbl_preset"))
        for i in range(self.preset_combo.count()):
            pid = str(self.preset_combo.itemData(i) or "custom")
            self.preset_combo.setItemText(i, self._t(f"preset_{pid}"))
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
        self.lbl_llama_dir.setText(self._t("lbl_llama_dir"))
        self.llama_dir_edit.setPlaceholderText(self._t("ph_llama_dir"))
        self.browse_llama_dir_btn.setText(self._t("btn_browse"))
        self.lbl_llama_port.setText(self._t("lbl_llama_port"))
        self.llama_port_spin.setToolTip(self._t("tip_llama_port"))
        self.lbl_llama_ctx.setText(self._t("lbl_llama_ctx"))
        self.llama_ctx_combo.setToolTip(self._t("tip_llama_ctx"))
        self.llama_autosave_label.setText(self._t("llama_autosave_note"))
        self.llama_stop_btn.setText(self._t("llama_btn_stop"))
        self.llama_refresh_btn.setToolTip(self._t("llama_tip_refresh"))
        self._render_llama_status()

        # Tab 2: Writing
        self.card_scripts_title.setText(self._t("card_scripts"))
        self.card_mode_math_title.setText(self._t("card_mode_math"))
        self.card_habits_title.setText(self._t("card_habits"))
        self.lbl_languages_hint.setText(self._t("lbl_languages_hint"))
        self.languages_edit.setPlaceholderText(self._t("ph_languages_hint"))
        self.lbl_mode.setText(self._t("lbl_mode"))
        self.mode_combo.setItemText(0, self._t("mode_opt_multilingual"))
        self.mode_combo.setItemText(1, self._t("mode_opt_math"))
        self.lbl_math_wrap.setText(self._t("lbl_math_wrap"))
        self.math_wrap_combo.setItemText(0, self._t("math_inline"))
        self.math_wrap_combo.setItemText(1, self._t("math_block"))
        self.math_wrap_combo.setItemText(2, self._t("math_raw"))
        self.math_auto_return_chk.setText(self._t("chk_math_auto_return"))
        self.auto_commit_chk.setText(self._t("chk_auto_commit"))
        self.auto_commit_chk.setToolTip(self._t("tip_chk_auto_commit"))
        self.lbl_debounce.setText(self._t("lbl_debounce"))
        self.debounce_spin.setSuffix(self._t("suffix_ms"))
        self.right_click_chk.setText(self._t("chk_right_click"))
        self.right_click_chk.setToolTip(self._t("tip_chk_right_click"))
        self.scribble_erase_chk.setText(self._t("chk_scribble_erase"))
        self.scribble_erase_chk.setToolTip(self._t("tip_chk_scribble_erase"))
        self.context_chk.setText(self._t("chk_context"))
        self.context_chk.setToolTip(self._t("tip_chk_context"))

        # Tab 3: Appearance
        self.card_lang_sound_title.setText(self._t("card_lang_sound"))
        self.card_canvas_fs_title.setText(self._t("card_canvas_fs"))
        self.card_injection_title.setText(self._t("card_injection"))
        self.lbl_ui_lang.setText(self._t("lbl_ui_lang"))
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
        self.lbl_opacity.setText(self._t("lbl_opacity"))
        self.lbl_fs_opacity.setText(self._t("lbl_fs_opacity"))
        self.fs_auto_hide_chk.setText(self._t("chk_fs_auto_hide"))
        self.fs_auto_hide_chk.setToolTip(self._t("tip_chk_fs_auto_hide"))
        self.fs_click_place_chk.setText(self._t("chk_fs_click_place"))
        self.fs_click_place_chk.setToolTip(self._t("tip_chk_fs_click_place"))
        self.lbl_inject.setText(self._t("lbl_inject"))
        self.inject_combo.setToolTip(self._t("tip_inject"))
        self.inject_combo.setItemText(0, self._t("inject_auto"))
        self.inject_combo.setItemText(1, self._t("inject_unicode"))
        self.inject_combo.setItemText(2, self._t("inject_clipboard"))
        self.debug_logging_chk.setText(self._t("chk_debug_logging"))
        self.debug_logging_chk.setToolTip(self._t("tip_chk_debug_logging"))

        # Footer
        self.path_note.setText(self._t("cfg_path_note", path=get_config_path()))
        self.test_btn.setText(self._t("btn_test"))
        self.cancel_btn.setText(self._t("btn_cancel"))
        self.save_btn.setText(self._t("btn_save"))
        self.adjustSize()

    def _populate(self) -> None:
        idx = self.preset_combo.findData(self._config.provider_preset)
        if idx < 0:
            idx = self.preset_combo.findData(DEFAULT_PRESET_ID)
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

        detected_llama = detect_llama_cpp_dir(self._config.llama_cpp_dir)
        self.llama_dir_edit.setText(
            self._config.llama_cpp_dir or (str(detected_llama) if detected_llama else "")
        )
        port_val = int(self._config.llama_cpp_port or 8080)
        if self._config.provider_preset == "llama_cpp":
            port_val = parse_port_from_url(self._config.api_base_url, default_port=port_val)
        self.llama_port_spin.blockSignals(True)
        self.llama_port_spin.setValue(port_val)
        self.llama_port_spin.blockSignals(False)

        ctx_val = int(self._config.llama_cpp_ctx_size or 2048)
        ctx_idx = self.llama_ctx_combo.findData(ctx_val)
        if ctx_idx < 0:
            self.llama_ctx_combo.addItem(str(ctx_val), ctx_val)
            ctx_idx = self.llama_ctx_combo.count() - 1
        self.llama_ctx_combo.setCurrentIndex(ctx_idx)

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
        self.math_auto_return_chk.setChecked(self._config.math_auto_return)

        i_idx = self.inject_combo.findData(self._config.inject_strategy)
        if i_idx >= 0:
            self.inject_combo.setCurrentIndex(i_idx)

        self.opacity_slider.setValue(int(round(self._config.canvas_opacity * 100)))
        self.fs_opacity_slider.setValue(int(round(self._config.fullscreen_opacity * 100)))
        self.fs_auto_hide_chk.setChecked(self._config.fullscreen_auto_hide)
        self.fs_click_place_chk.setChecked(self._config.fullscreen_click_to_place)
        self.debug_logging_chk.setChecked(self._config.debug_logging)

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

    def _on_preset_changed(self) -> None:
        preset_id = str(self.preset_combo.currentData() or "")
        preset = PROVIDER_PRESETS.get(preset_id)
        if preset:
            if preset_id == "llama_cpp":
                port = self.llama_port_spin.value()
                self.base_url_edit.setText(f"http://localhost:{port}/v1")
            elif preset["api_base_url"]:
                self.base_url_edit.setText(preset["api_base_url"])
            if preset["model"]:
                self.model_edit.setText(preset["model"])
        self._update_llama_ctl_visibility()
        self._poll_llama_status()

    def _on_llama_port_changed(self, port: int) -> None:
        if str(self.preset_combo.currentData() or "") == "llama_cpp":
            self.base_url_edit.setText(f"http://localhost:{port}/v1")
        self._poll_llama_status()

    def _llama_port(self) -> int:
        return int(self.llama_port_spin.value() or 8080)

    def _llama_ctx_size(self) -> int:
        val = self.llama_ctx_combo.currentData()
        return int(val) if val else 2048

    def _on_browse_llama_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self,
            self._t("dlg_pick_llama_dir"),
            self.llama_dir_edit.text().strip(),
        )
        if folder:
            self.llama_dir_edit.setText(folder)
            self._refresh_llama_models()

    def _refresh_llama_models(self) -> None:
        llama_dir = detect_llama_cpp_dir(self.llama_dir_edit.text().strip())
        self._llama_models = scan_local_models(llama_dir)
        prev_alias = ""
        cur_idx = self.llama_model_combo.currentIndex()
        if 0 <= cur_idx < self.llama_model_combo.count():
            prev_data = self.llama_model_combo.itemData(cur_idx)
            if isinstance(prev_data, LocalLlamaModel):
                prev_alias = prev_data.alias

        self.llama_model_combo.blockSignals(True)
        self.llama_model_combo.clear()
        if not self._llama_models:
            self.llama_model_combo.addItem(self._t("llama_no_models"), None)
        else:
            target_alias = (
                prev_alias
                or self._llama_status.active_model
                or self.model_edit.text().strip().lower()
            )
            sel_idx = 0
            for idx, m in enumerate(self._llama_models):
                self.llama_model_combo.addItem(m.label(), m)
                self.llama_model_combo.setItemData(idx, str(m.gguf_path), Qt.ItemDataRole.ToolTipRole)
                if target_alias and m.alias == target_alias.lower():
                    sel_idx = idx
            self.llama_model_combo.setCurrentIndex(sel_idx)
        self.llama_model_combo.blockSignals(False)
        self._render_llama_status()

    def _update_llama_ctl_visibility(self) -> None:
        is_llama_preset = str(self.preset_combo.currentData() or "") == "llama_cpp"
        is_running_elsewhere = (
            not is_llama_preset and self._llama_status.state in ("running", "loading")
        )
        show_card = is_llama_preset or is_running_elsewhere
        self.llama_card.setVisible(show_card)
        self.llama_dir_row_widget.setVisible(is_llama_preset)
        self.llama_params_row_widget.setVisible(is_llama_preset)
        self.llama_model_combo.setVisible(is_llama_preset)
        self.llama_start_btn.setVisible(is_llama_preset)
        self.llama_refresh_btn.setVisible(is_llama_preset)
        self.adjustSize()

    def _render_llama_status(self) -> None:
        st = self._llama_status
        busy = bool(self._llama_busy_action)
        if self._llama_busy_action == "start":
            text = self._t("llama_status_starting")
            color = "#D97706"
        elif self._llama_busy_action == "stop":
            text = self._t("llama_status_stopping")
            color = "#D97706"
        elif st.state == "running":
            if st.active_model:
                text = self._t("llama_status_running", model=st.active_model)
            else:
                text = self._t("llama_status_running_plain")
            color = "#059669"
        elif st.state == "loading":
            text = self._t("llama_status_loading")
            color = "#D97706"
        else:
            text = self._t("llama_status_stopped")
            color = "#6B7280"

        self.llama_status_label.setText(text)
        self.llama_status_label.setStyleSheet(f"color: {color}; font-weight: 600;")

        has_models = bool(self._llama_models)
        is_alive = st.state in ("running", "loading")
        self.llama_start_btn.setText(
            self._t("llama_btn_switch") if is_alive else self._t("llama_btn_start")
        )
        self.llama_start_btn.setEnabled((not busy) and has_models)
        self.llama_stop_btn.setEnabled((not busy) and is_alive)
        self.llama_refresh_btn.setEnabled(not busy)

    def _poll_llama_status(self) -> None:
        if self._llama_status_worker is not None and self._llama_status_worker.isRunning():
            return
        self._llama_status_worker = _LlamaStatusWorker(self._llama_port())
        self._llama_status_worker.status_ready.connect(self._on_llama_status_ready)
        self._llama_status_worker.start()

    def _on_llama_status_ready(self, st: LlamaServerStatus) -> None:
        prev_state = self._llama_status.state
        self._llama_status = st
        if self._llama_busy_action == "start" and st.state == "running":
            self._llama_busy_action = ""
        elif self._llama_busy_action == "stop" and st.state == "stopped":
            self._llama_busy_action = ""
        self._render_llama_status()
        if (prev_state == "stopped") != (st.state == "stopped"):
            self._update_llama_ctl_visibility()

    def _on_llama_refresh_clicked(self) -> None:
        self._refresh_llama_models()
        self._poll_llama_status()

    def _persist_llama_fields(self, llama_dir: Path, port: int, ctx_size: int) -> None:
        """Auto-persist llama.cpp dir/port/ctx_size without overwriting unrelated unsaved edits."""
        self._config.llama_cpp_dir = str(llama_dir)
        self._config.llama_cpp_port = port
        self._config.llama_cpp_ctx_size = ctx_size
        try:
            persisted = config_mod.load_config()
            persisted.llama_cpp_dir = str(llama_dir)
            persisted.llama_cpp_port = port
            persisted.llama_cpp_ctx_size = ctx_size
            config_mod.save_config(persisted)
        except Exception:
            pass

    def _on_llama_start_clicked(self) -> None:
        if self._llama_action_worker is not None and self._llama_action_worker.isRunning():
            return
        llama_dir = detect_llama_cpp_dir(self.llama_dir_edit.text().strip())
        if llama_dir is None:
            self._set_status(self._t("llama_err_no_dir"), "#DC2626")
            return
        model = self.llama_model_combo.currentData()
        if not isinstance(model, LocalLlamaModel):
            self._set_status(self._t("llama_err_no_model"), "#DC2626")
            return

        port = self._llama_port()
        ctx_size = self._llama_ctx_size()
        self.llama_dir_edit.setText(str(llama_dir))
        self.model_edit.setText(model.alias)
        if str(self.preset_combo.currentData() or "") == "llama_cpp":
            self.base_url_edit.setText(f"http://localhost:{port}/v1")
        self._persist_llama_fields(llama_dir, port, ctx_size)

        self._llama_busy_action = "start"
        self._render_llama_status()
        self._llama_action_worker = _LlamaActionWorker(
            action="start",
            llama_dir=llama_dir,
            model=model,
            port=port,
            ctx_size=ctx_size,
            lang=self._lang(),
        )
        self._llama_action_worker.action_done.connect(self._on_llama_action_done)
        self._llama_action_worker.start()

    def _on_llama_stop_clicked(self) -> None:
        if self._llama_action_worker is not None and self._llama_action_worker.isRunning():
            return
        self._llama_busy_action = "stop"
        self._render_llama_status()
        self._llama_action_worker = _LlamaActionWorker(action="stop", port=self._llama_port())
        self._llama_action_worker.action_done.connect(self._on_llama_action_done)
        self._llama_action_worker.start()

    def _on_llama_action_done(self, action: str, ok: bool, msg: str) -> None:
        if not ok:
            self._llama_busy_action = ""
            self._set_status(f"llama.cpp {action} failed: {msg}", "#DC2626")
        elif action == "stop":
            self._llama_busy_action = ""
        elif action == "start":
            # Background 1-frame warmup: pre-compile Vulkan vision/decode graphs & KV cache
            cfg_now = self._collect_config()
            warmup_llama_server_async(
                port=self._llama_port(),
                model_alias=msg,
                selected_scripts=cfg_now.selected_scripts,
                languages_hint=build_languages_description(cfg_now),
                custom_languages_hint=cfg_now.languages_hint,
            )
        self._render_llama_status()
        self._poll_llama_status()

    def _set_status(self, text: str, color: str = "#374151") -> None:
        self.status_label.setStyleSheet(f"color: {color}; font-size: 12px;")
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))

    def _stop_background_workers(self) -> None:
        if hasattr(self, "_llama_poll_timer"):
            self._llama_poll_timer.stop()
        for worker in (self._worker, self._llama_status_worker, self._llama_action_worker):
            if worker is not None and worker.isRunning():
                worker.wait(1500)

    def done(self, result: int) -> None:
        self._stop_background_workers()
        super().done(result)

    def _toggle_key_visibility(self, checked: bool) -> None:
        self.api_key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.toggle_key_btn.setText(self._t("btn_hide") if checked else self._t("btn_show"))

    def _collect_config(self) -> AppConfig:
        cfg = deepcopy(self._config)
        cfg.engine_type = ENGINE_VLM
        cfg.provider_preset = str(self.preset_combo.currentData() or DEFAULT_PRESET_ID)
        cfg.api_base_url = self.base_url_edit.text().strip()
        cfg.api_key = self.api_key_edit.text().strip()
        cfg.model = self.model_edit.text().strip()
        cfg.llama_cpp_dir = self.llama_dir_edit.text().strip()
        cfg.llama_cpp_port = self._llama_port()
        cfg.llama_cpp_ctx_size = self._llama_ctx_size()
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
        cfg.math_auto_return = self.math_auto_return_chk.isChecked()
        cfg.inject_strategy = str(self.inject_combo.currentData())
        cfg.canvas_opacity = self.opacity_slider.value() / 100.0
        cfg.fullscreen_opacity = self.fs_opacity_slider.value() / 100.0
        cfg.fullscreen_auto_hide = self.fs_auto_hide_chk.isChecked()
        cfg.fullscreen_click_to_place = self.fs_click_place_chk.isChecked()
        cfg.debug_logging = self.debug_logging_chk.isChecked()
        return cfg

    def _on_test_clicked(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.test_btn.setEnabled(False)
        self._set_status(self._t("testing_conn"), "#2563EB")
        self._worker = _ConnectionTestWorker(self._collect_config())
        self._worker.finished_result.connect(self._on_test_done)
        self._worker.start()

    def _on_test_done(self, ok: bool, msg: str) -> None:
        self.test_btn.setEnabled(True)
        self._set_status(msg, "#059669" if ok else "#DC2626")

    def _on_save(self) -> None:
        self._config = self._collect_config()
        self.accept()

    def result_config(self) -> AppConfig:
        return self._config
