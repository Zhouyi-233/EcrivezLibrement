"""Application entry point for Écrivez Librement."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from . import APP_NAME
from .config import load_config
from .ui.canvas import FloatingInkWindow
from .ui.tray import AppTrayIcon, create_app_icon


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(create_app_icon())
    app.setQuitOnLastWindowClosed(False)

    config = load_config()
    window = FloatingInkWindow(config)

    def _quit() -> None:
        window.cleanup()
        tray.hide()
        app.quit()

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
