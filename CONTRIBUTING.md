# Contributing to Écrivez Librement

Thank you for your interest in contributing to **Écrivez Librement**!

## Development Setup (Windows)

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\pytest.exe -v
```

## Project Layout

* `src/ecrivez_librement/config.py` — App configuration & preset definitions (user config is always stored outside the repo in `%APPDATA%\EcrivezLibrement\config.json`).
* `src/ecrivez_librement/ink/` — Stroke data model, tight-crop Bezier renderer, scribble-to-erase & online diaeresis (`¨`) detectors.
* `src/ecrivez_librement/engines/` — Prompt builder, script-guard & GBNF grammar builder, OpenAI-compatible VLM client, plugin router (`register_backend`), and local `llama.cpp` process monitor.
* `src/ecrivez_librement/platform/` — Win32 focus-free window helpers, Unicode/clipboard text injector, global hotkeys, and DPAPI secret encryption.
* `src/ecrivez_librement/ui/` — Floating/fullscreen ink canvas, 3-tab settings dialog, tray icon, vector icons, and commit sound hooks.
* `tests/` — Pytest unit test suite (run headless; never mutate the user's live `config.json` in tests).

## Guidelines

1. **Never commit secrets or local configs**: Keep API keys, `.env`, and `config.json` strictly out of Git.
2. **Keep the frontend engine-agnostic**: New recognition engines should register via `engines.router.register_backend()` rather than bloating core dependencies.
3. **Add tests for behavior changes**: Run `pytest -v` before opening a pull request.
4. **Update trilingual UI strings**: When adding visible UI text, keep `zh`, `fr`, and `en` in sync inside `src/ecrivez_librement/i18n.py`.

## License

By contributing, you agree that your contributions will be licensed under the [MIT License](LICENSE).
