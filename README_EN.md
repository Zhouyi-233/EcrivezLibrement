<div align="center">
  <img src="src/ecrivez_librement/assets/app_icon.png" alt="Écrivez Librement" width="96" />
  <h1>Écrivez Librement</h1>
  <p><strong>A lightweight, open-source Windows floating AI handwriting input bridge</strong><br/>Built for multilingual cursive (Chinese + French + Esperanto + English + Japanese), messy expressive handwriting, and handwritten LaTeX math.</p>
  <p>
    <a href="README.md">简体中文</a> · <strong>English</strong>
  </p>
  <p>
    <img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-blue.svg" />
    <img alt="Platform: Windows" src="https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg" />
    <img alt="Python: 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB.svg" />
    <img alt="GUI: PySide6" src="https://img.shields.io/badge/GUI-PySide6%20(LGPLv3)-41CD52.svg" />
  </p>
</div>

---

## Why "Écrivez Librement"?

**Écrivez Librement** means **"Write freely"** in French.

Choosing the French **`-ez` conjugation** (the *vous* imperative of *écrire*) carries a warm double meaning:
* **Polite singular (*vous*)**: addressing every individual user with respect — write naturally without being constrained by rigid print forms or IME toggles;
* **Plural (*vous*)**: addressing all users and supporters together — thank you for using, testing, and supporting this project.

---

## Live Demos

| French Cursive · `Écrivez librement` | Mixed Chinese + French & Diaereses (`maïs`, `Noël`) |
| :---: | :---: |
| ![French cursive demo](docs/assets/demo_french_cursive.gif) | ![Multilingual mixed demo](docs/assets/demo_multilingual_mixed.gif) |

| Handwritten LaTeX Math · Obsidian Live Preview | Scribble-to-Erase |
| :---: | :---: |
| ![LaTeX math demo](docs/assets/demo_latex_math.gif) | ![Scribble-to-erase demo](docs/assets/demo_scribble_erase.gif) |

<p align="center">
  <strong>Fullscreen Free-Writing Overlay (<code>Alt + Shift + F</code>)</strong><br/>
  <img src="docs/assets/demo_fullscreen.gif" alt="Fullscreen free-writing demo" width="720" />
</p>

---

## Key Features

### Handwriting & Desktop UX
* **Non-focus-stealing floating pad**: Uses Win32 `WS_EX_NOACTIVATE` + `WM_MOUSEACTIVATE` so your cursor in Obsidian, Word, browsers, or VS Code never loses focus while you write, drag the pad, or switch modes.
* **Fullscreen free-writing + UIA click-to-place guardrail** (`Alt + Shift + F`): Write directly over your document on a translucent overlay; multi-point UI Automation probing targets editable fields safely while preventing accidental clicks on buttons or links.
* **Native stylus pressure & mouse support**: Built on PySide6 `QTabletEvent` with anti-duplicate event handling for Wacom, Huion, Surface Pen, and standard mice.
* **Scribble-to-Erase**: Scribble back-and-forth over mistakes to erase them cleanly (tuned to avoid false triggers on connected French cursive like *bonjour*), with atomic single-click Undo.
* **IME-independent text injection**: Short text is injected directly via Win32 `SendInput (KEYEVENTF_UNICODE)` — accurately outputting French diacritics (`é è ê ë ï ü ç œ`), Esperanto circumflexes (`ĉ ĝ ĥ ĵ ŝ ŭ`), and CJK regardless of the active OS keyboard state; longer text falls back to auto-restored clipboard paste.
* **Crisp commit sounds & one-click rollback**: 3 built-in synthesized sounds + volume control + custom audio files; click **Undo Commit** to delete the last inserted text and restore the exact ink strokes.
* **Trilingual clean 3-tab settings** (`简体中文` / `Français` / `English`): Compact card layout with hover tooltips for detailed explanations.

### VLM Recognition & Accuracy Safeguards
* **Vision-LLM first architecture**: Works seamlessly with local offline servers (**LM Studio**, standalone **`llama.cpp`**, **Ollama**) and cloud **OpenAI-compatible BYOK** APIs (**Gemini**, **OpenAI**, **SiliconFlow**, or custom endpoints).
* **Strict per-script decoupling + forbidden-script guard**: Only checked scripts appear in the prompt. If cursive strokes (e.g., French *peur* / *neuf*) cause a VLM to hallucinate unchecked scripts such as Cyrillic, a fast single-turn corrective retry kicks in and never injects forbidden script garbage; standalone `llama.cpp` additionally enforces a **native GBNF character whitelist** at sampling time.
* **Online coordinate diaeresis (`¨`) detector + anti-merge rendering**: 5-constraint stroke geometry distinguishes true diaereses (*maïs*, *Naïf*, *ü*, *ï*) from separate `i` dots (*finir*, *midi*) and prevents tight dots from merging during rasterization.
* **Dedicated LaTeX Math mode** (`Σ` button or `Alt + Shift + M`): Enforces standard LaTeX backslash commands (`\frac`, `\sqrt`, `\int`, `\lim`, etc.) with inline `$...$`, block `$$...$$`, or raw wrappers, plus optional **One-Shot Math** (auto-return to text mode after committing a formula).
* **Built-in `llama.cpp` monitor, auto-warmup & managed exit**: Scan local GGUF + `mmproj` folders, monitor server health, start/switch/stop with custom port & context size, pre-warm Vulkan graphs + KV cache with a background 1-frame ping, and automatically stop app-launched `llama-server` PIDs on exit.
* **At-rest API key encryption**: User config lives outside the repo (`%APPDATA%\EcrivezLibrement\config.json`). On Windows, cloud API keys are encrypted with native **DPAPI (`CryptProtectData`)**; local presets never leak cloud `Authorization` headers, and HTTP error messages automatically redact keys.

---

## Local Model Benchmarks

Measured on Windows 11 x64 · AMD Radeon RX 6750 GRE 12GB (Vulkan) · 32GB RAM (`--ctx-size 2048`, reasoning disabled).

| Model (Unsloth GGUF + `mmproj-F16`) | Dedicated VRAM | Warm Latency | Notes |
| :--- | :---: | :---: | :--- |
| **`Qwen3.5-4B-UD-Q6_K_XL`** | ~4.5 – 5.0 GB | **~0.5 – 0.9 s** | Fast and lightweight; great for 6GB+ GPUs with diaeresis hints & script guard |
| **`Qwen3.5-9B-UD-Q4_K_XL`** | **~6.66 GB** | **~0.76 – 1.15 s** | Recommended for 10–12GB GPUs; stronger native vision accuracy on *maïs* / *ï* / *ü* & cursive |

> No dedicated GPU? Use any cloud OpenAI-compatible Vision API (BYOK) — the desktop client itself uses only ~60–100 MB RAM.

---

## Quick Start (Windows)

### Option A: Portable Release (No Python Required)
Download `EcrivezLibrement-win64-portable.zip` from [Releases](../../releases), unzip, and double-click `EcrivezLibrement.exe`.

### Option B: Run from Source (Python 3.11+)
```powershell
git clone https://github.com/Zhouyi-233/EcrivezLibrement.git
cd EcrivezLibrement
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"

# Launch
.\.venv\Scripts\python.exe -m ecrivez_librement.main
```
*(Optional: compile the lightweight native no-console single-instance launcher `EcrivezLibrement.exe` via `powershell -ExecutionPolicy Bypass -File scripts/build_launchers.ps1`.)*

---

## Engine Setup (Pick One)

Open **⚙ Settings → Engine & Model**:

1. **Recommended Local: LM Studio (Free, Offline, Auto-VRAM Management)**
   * Start LM Studio and enable its Local Server (`http://localhost:1234/v1`), ideally with **JIT Model Loading**, **Auto-Evict**, and **Idle TTL** enabled.
   * Load a vision GGUF such as `unsloth/Qwen3.5-4B-GGUF` or `Qwen3.5-9B-GGUF` (with `mmproj-F16`).
   * **LM Studio** is the default preset: requests automatically include `"reasoning_effort": "none"` to disable Qwen3.5 chain-of-thought overhead and use a `30s` default timeout for JIT cold loads.
2. **Advanced Local: Standalone `llama.cpp` (Native GBNF Script Whitelist)**
   * Select the **`llama.cpp`** preset to reveal the built-in green server monitor card.
   * Point to your `llama.cpp` folder (containing `llama-server.exe` and `models/`), pick a model, and click **Start** — auto-warmup and managed exit are built in.
3. **Cloud BYOK / Ollama**
   * Pick **Gemini**, **OpenAI**, **SiliconFlow**, **Ollama**, or **Custom**, fill in your URL, model name, and API key (DPAPI-encrypted on disk), and verify with **Test Connection**.

---

## Shortcuts

| Shortcut / Gesture | Action |
| :--- | :--- |
| `Alt + Shift + Space` | Toggle floating pad visibility |
| `Alt + Shift + F` | Toggle fullscreen free-writing overlay |
| `Alt + Shift + M` or top-bar **`Σ`** | Toggle Multilingual / LaTeX Math mode |
| Right-click / Stylus side button | Commit current ink immediately |
| Scribble over existing ink | Scribble-to-Erase (Undo restores all erased strokes) |
| **Undo Commit** button | Delete last injected text & restore strokes to canvas |
| Double-click tray icon | Show / hide handwriting pad |

---

## Plugin Extension Hooks

* **Custom Recognizer Backend** (`ecrivez_librement.engines.router.register_backend`):
  ```python
  from ecrivez_librement.engines.base import RecognitionResult, RecognizerBackend
  from ecrivez_librement.engines.router import register_backend

  class MyCustomBackend(RecognizerBackend):
      def recognize(self, image_png, mode="multilingual", **kwargs) -> RecognitionResult:
          ...
      def test_connection(self) -> tuple[bool, str]:
          return True, "OK"

  register_backend("my_engine", lambda cfg: MyCustomBackend())
  ```
* **Custom Commit Sound Hook** (`ecrivez_librement.ui.sound.register_commit_sound_hook`):
  ```python
  from ecrivez_librement.ui.sound import register_commit_sound_hook

  register_commit_sound_hook(lambda cfg: play_my_sound(cfg))
  ```

---

## Testing & Portable Packaging

```powershell
# Run unit tests
.\.venv\Scripts\pytest.exe -v

# Build standalone Windows portable zip (dist/EcrivezLibrement-win64-portable.zip)
powershell -ExecutionPolicy Bypass -File scripts/build_portable.ps1
```

See [CONTRIBUTING.md](CONTRIBUTING.md) if you'd like to contribute.

## License

Released under the [MIT License](LICENSE).
