"""Focusable settings dialog for API / local VLM configuration and UX preferences."""

from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
)

from .. import APP_NAME
from ..config import PROVIDER_PRESETS, AppConfig, get_config_path
from ..engines.openai_vlm import OpenAICompatibleVLMBackend


class _ConnectionTestWorker(QThread):
    finished_result = Signal(bool, str)

    def __init__(self, cfg: AppConfig) -> None:
        super().__init__()
        self._cfg = cfg

    def run(self) -> None:
        backend = OpenAICompatibleVLMBackend(self._cfg)
        ok, msg = backend.test_connection()
        self.finished_result.emit(ok, msg)


class SettingsDialog(QDialog):
    """Standard focusable dialog so the user can freely type/paste API keys and URLs."""

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self._config = deepcopy(config)
        self._worker: _ConnectionTestWorker | None = None

        self.setWindowTitle(f"{APP_NAME} — 设置")
        self.setMinimumWidth(520)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

        self._build_ui()
        self._populate()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)

        # --- Engine Group ---
        engine_box = QGroupBox("识别引擎配置（OpenAI 兼容接口：支持本地 Ollama / LM Studio 与云端 BYOK）")
        ef = QFormLayout(engine_box)
        ef.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.preset_combo = QComboBox()
        for name in PROVIDER_PRESETS:
            self.preset_combo.addItem(name)
        self.preset_combo.currentTextChanged.connect(self._on_preset_changed)
        ef.addRow("快速预设：", self.preset_combo)

        self.base_url_edit = QLineEdit()
        self.base_url_edit.setPlaceholderText("例如 http://localhost:11434/v1 或 https://api.siliconflow.cn/v1")
        ef.addRow("API Base URL：", self.base_url_edit)

        key_row = QHBoxLayout()
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("本地 Ollama 可留空；云端 API 填自己的 Key")
        self.toggle_key_btn = QPushButton("显示")
        self.toggle_key_btn.setFixedWidth(56)
        self.toggle_key_btn.setCheckable(True)
        self.toggle_key_btn.toggled.connect(self._toggle_key_visibility)
        key_row.addWidget(self.api_key_edit)
        key_row.addWidget(self.toggle_key_btn)
        ef.addRow("API Key：", key_row)

        self.model_edit = QLineEdit()
        self.model_edit.setPlaceholderText("例如 qwen2.5vl:3b / gemini-2.5-flash / gpt-4o-mini")
        ef.addRow("视觉模型名：", self.model_edit)

        self.timeout_spin = QDoubleSpinBox()
        self.timeout_spin.setRange(5.0, 120.0)
        self.timeout_spin.setSingleStep(5.0)
        self.timeout_spin.setSuffix(" 秒")
        ef.addRow("请求超时：", self.timeout_spin)

        root.addWidget(engine_box)

        # --- Recognition & UX Group ---
        ux_box = QGroupBox("书写体验与识别偏好")
        uf = QFormLayout(ux_box)
        uf.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.languages_edit = QLineEdit()
        self.languages_edit.setPlaceholderText("简体中文、法语草体（含重音符号）、英文")
        uf.addRow("常写语言提示：", self.languages_edit)

        self.auto_commit_chk = QCheckBox("停笔后自动识别并上屏")
        uf.addRow("自动提交：", self.auto_commit_chk)

        self.debounce_spin = QSpinBox()
        self.debounce_spin.setRange(250, 5000)
        self.debounce_spin.setSingleStep(100)
        self.debounce_spin.setSuffix(" 毫秒")
        uf.addRow("停笔等待时长：", self.debounce_spin)

        self.right_click_chk = QCheckBox("右键 / 笔侧键快速立即提交当前笔迹")
        uf.addRow("笔侧键快捷：", self.right_click_chk)

        self.context_chk = QCheckBox("向模型附带最近 30 字上下文（显著提升狂草猜词准度）")
        uf.addRow("上下文纠错：", self.context_chk)

        self.math_wrap_combo = QComboBox()
        self.math_wrap_combo.addItem("行内公式 ($...$)", "inline")
        self.math_wrap_combo.addItem("独立公式块 ($$...$$)", "block")
        self.math_wrap_combo.addItem("纯 LaTeX 代码（不加 $）", "raw")
        uf.addRow("公式输出包裹：", self.math_wrap_combo)

        self.inject_combo = QComboBox()
        self.inject_combo.addItem("自动（短句 Unicode 注入 / 长段剪贴板粘贴）", "auto")
        self.inject_combo.addItem("强制 Unicode 注入（无视输入法状态，不碰剪贴板）", "unicode")
        self.inject_combo.addItem("强制剪贴板粘贴（粘贴后自动还原原剪贴板）", "clipboard")
        uf.addRow("Windows 上屏方式：", self.inject_combo)

        opacity_row = QHBoxLayout()
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(60, 100)
        self.opacity_label = QLabel("94%")
        self.opacity_label.setFixedWidth(40)
        self.opacity_slider.valueChanged.connect(lambda v: self.opacity_label.setText(f"{v}%"))
        opacity_row.addWidget(self.opacity_slider)
        opacity_row.addWidget(self.opacity_label)
        uf.addRow("画布不透明度：", opacity_row)

        root.addWidget(ux_box)

        # --- Test status & Config Path ---
        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: #374151; font-size: 12px;")
        root.addWidget(self.status_label)

        path_note = QLabel(f"配置安全保存在仓库外：{get_config_path()}")
        path_note.setStyleSheet("color: #6B7280; font-size: 11px;")
        root.addWidget(path_note)

        # --- Buttons ---
        btn_row = QHBoxLayout()
        self.test_btn = QPushButton("测试连接")
        self.test_btn.clicked.connect(self._on_test_clicked)
        btn_row.addWidget(self.test_btn)
        btn_row.addStretch()

        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("保存配置")
        save_btn.setDefault(True)
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        root.addLayout(btn_row)

    def _populate(self) -> None:
        idx = self.preset_combo.findText(self._config.provider_preset)
        if idx >= 0:
            self.preset_combo.blockSignals(True)
            self.preset_combo.setCurrentIndex(idx)
            self.preset_combo.blockSignals(False)

        self.base_url_edit.setText(self._config.api_base_url)
        self.api_key_edit.setText(self._config.api_key)
        self.model_edit.setText(self._config.model)
        self.timeout_spin.setValue(float(self._config.timeout_sec))
        self.languages_edit.setText(self._config.languages_hint)
        self.auto_commit_chk.setChecked(self._config.auto_commit)
        self.debounce_spin.setValue(int(self._config.debounce_ms))
        self.right_click_chk.setChecked(self._config.right_click_submit)
        self.context_chk.setChecked(self._config.context_enabled)

        m_idx = self.math_wrap_combo.findData(self._config.math_wrap)
        if m_idx >= 0:
            self.math_wrap_combo.setCurrentIndex(m_idx)

        i_idx = self.inject_combo.findData(self._config.inject_strategy)
        if i_idx >= 0:
            self.inject_combo.setCurrentIndex(i_idx)

        self.opacity_slider.setValue(int(round(self._config.canvas_opacity * 100)))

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
        self.toggle_key_btn.setText("隐藏" if checked else "显示")

    def _collect_config(self) -> AppConfig:
        cfg = deepcopy(self._config)
        cfg.provider_preset = self.preset_combo.currentText()
        cfg.api_base_url = self.base_url_edit.text().strip()
        cfg.api_key = self.api_key_edit.text().strip()
        cfg.model = self.model_edit.text().strip()
        cfg.timeout_sec = float(self.timeout_spin.value())
        cfg.languages_hint = self.languages_edit.text().strip()
        cfg.auto_commit = self.auto_commit_chk.isChecked()
        cfg.debounce_ms = int(self.debounce_spin.value())
        cfg.right_click_submit = self.right_click_chk.isChecked()
        cfg.context_enabled = self.context_chk.isChecked()
        cfg.math_wrap = str(self.math_wrap_combo.currentData())
        cfg.inject_strategy = str(self.inject_combo.currentData())
        cfg.canvas_opacity = self.opacity_slider.value() / 100.0
        return cfg

    def _on_test_clicked(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.test_btn.setEnabled(False)
        self.status_label.setStyleSheet("color: #2563EB; font-size: 12px;")
        self.status_label.setText("正在测试连接...")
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
