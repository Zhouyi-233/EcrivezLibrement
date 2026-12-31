"""Application entry point for Écrivez Librement."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from . import APP_NAME
from .config import load_config
from .engines.llama_cpp_ctl import stop_managed_llama_servers
from .platform.win32_input import set_app_user_model_id
from .ui.canvas import FloatingInkWindow
from .ui.tray import AppTrayIcon, create_app_icon


def main() -> int:
    # Must be called before QApplication so Windows taskbar uses our custom icon instead of pythonw.exe
    set_app_user_model_id()

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app_icon = create_app_icon()
    app.setWindowIcon(app_icon)
    app.setQuitOnLastWindowClosed(False)

    config = load_config()
    window = FloatingInkWindow(config)
    window.setWindowIcon(app_icon)

    def _quit() -> None:
        window.cleanup()
        stop_managed_llama_servers()
        tray.hide()
        app.quit()

    app.aboutToQuit.connect(stop_managed_llama_servers)

    tray = AppTrayIcon(
        on_toggle=window.toggle_visibility,
        on_fullscreen=window.toggle_fullscreen,
        on_toggle_mode=window.toggle_mode,
        on_settings=window.open_settings,
        on_quit=_quit,
        lang=config.ui_language,
        mode=config.mode,
    )
    window.language_changed.connect(tray.update_language)
    window.mode_changed.connect(tray.update_mode)
    window.quit_requested.connect(_quit)
    tray.show()
    window.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
