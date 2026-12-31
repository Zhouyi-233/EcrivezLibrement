<div align="center">
  <img src="src/ecrivez_librement/assets/app_icon.png" alt="Écrivez Librement" width="96" />
  <h1>Écrivez Librement</h1>
  <p><strong>面向 Windows 的轻量级开源 AI 悬浮手写输入桥接工具</strong><br/>支持中法等多语草体混写、潦草连笔字与手写数学公式转 LaTeX</p>
  <p>
    <strong>简体中文</strong> · <a href="README_EN.md">English</a>
  </p>
  <p>
    <img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-blue.svg" />
    <img alt="Platform: Windows" src="https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg" />
    <img alt="Python: 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB.svg" />
    <img alt="GUI: PySide6" src="https://img.shields.io/badge/GUI-PySide6%20(LGPLv3)-41CD52.svg" />
  </p>
</div>

---

## 为什么叫「Écrivez Librement」？

**Écrivez Librement** 在法语中意为 **“自由书写”**。

之所以选用法语动词 *écrire* 的 **`-ez` 变位**（`vous` 命令式），既藏着一份双关，也寄托了作者对社区的敬意：
* **敬语（*vous*）**：对每一位打开并使用这个工具的用户表达礼貌与尊重——愿你下笔不被框架、字体和输入法状态束缚；
* **复数（*vous*）**：同时面向所有同行者与支持者发出呼唤——感谢大家的使用、反馈与支持，让自由书写成为可能。

---

## 实战演示

| 法语花体 · `Écrivez librement` | 中法混写 + 分音符 · `今天吃了maïs和Noël蛋糕` |
| :---: | :---: |
| ![法语花体演示](docs/assets/demo_french_cursive.gif) | ![中法混写与分音符演示](docs/assets/demo_multilingual_mixed.gif) |

| 手写公式转 LaTeX · Obsidian 实时渲染 | 涂抹擦除 · Scribble-to-Erase |
| :---: | :---: |
| ![LaTeX 数学公式演示](docs/assets/demo_latex_math.gif) | ![涂抹擦除演示](docs/assets/demo_scribble_erase.gif) |

<p align="center">
  <strong>全屏自由书写 · 隔屏落笔直接上屏（<code>Alt + Shift + F</code>）</strong><br/>
  <img src="docs/assets/demo_fullscreen.gif" alt="全屏自由书写演示" width="720" />
</p>

---

## 核心特性

### 书写与交互体验
* **不抢焦点的悬浮透明画布**：基于 Win32 `WS_EX_NOACTIVATE` + `WM_MOUSEACTIVATE`，在手写板上落笔写字、拖动窗口或切换公式模式时，Obsidian / Word / 浏览器 / VS Code 光标全程不丢失。
* **全屏任意写 + 安全落笔护栏**（`Alt + Shift + F`）：半透全屏覆盖当前文档直接书写；内置 UI Automation 多点采样护栏，智能识别下方编辑框并防止误触按钮与超链接，支持上屏后自动退回紧凑小窗。
* **原生数位板压感 & 鼠标兼容**：基于 PySide6 `QTabletEvent` 与压感防重状态机，兼容 Wacom / 高漫 / Surface Pen 及普通鼠标。
* **涂抹擦除（Scribble-to-Erase）**：在写错的字上来回涂抹自动擦除，并针对法语长连笔（如 `bonjour`）做了防误触过滤；支持一键原子「撤销」完整恢复。
* **无视系统输入法直接上屏**：短句通过 Win32 `SendInput (KEYEVENTF_UNICODE)` 直接注入，系统开着中文拼音也能原样输出法语重音（`é è ê ë ï ü ç œ`）和世界语戴帽字母（`ĉ ĝ ĥ ĵ ŝ ŭ`）；长段自动走剪贴板粘贴并无损还原原剪贴板。
* **清脆上屏提示音 & 一键撤回**：内置 3 套合成提示音 + 音量调节 + 自定义音频文件；认错时点「撤回上屏」自动删字并将原始笔迹还原回画布。
* **中 / 法 / 英三语极简设置页**：3 标签页卡片布局（引擎与模型 / 书写与识别 / 外观与高级），界面干净清爽。

### AI 识别精度与防误出机制
* **专注视觉大模型（VLM）主线**：兼容 **LM Studio**、独立 **`llama.cpp`**、**Ollama** 等本地免费离线引擎，以及 **Gemini / OpenAI / 硅基流动 / 任意 OpenAI 兼容接口（BYOK）**。
* **多语种严格解耦 + 未勾选语种拦截护栏**：仅把勾选语种写入 Prompt；内置零延迟非法语种检测，若草体连笔（如法语 `peur` / `neuf`）触发模型误输出俄语西里尔字母等未勾选字符，自动发起单轮纠偏重试且绝不把乱码注入文档；独立 `llama.cpp` 额外启用**原生 GBNF 字符白名单**在采样层物理封死。
* **联机坐标层分音符（`¨`）检测与防粘连渲染**：通过 5 项严格几何约束从笔迹坐标中识别分音符双点（精准区分 `maïs` 与 `mais` / `finir`），并在渲染期微调极近双点防止粘连，显著提升 `ï / ë / ü` 识别率。
* **LaTeX 数学公式模式**（顶栏 `Σ` 按钮或 `Alt + Shift + M`）：强制标准反斜杠 LaTeX 命令（`\frac`、`\sqrt`、`\int`、`\lim` 等），支持行内 `$...$` / 独立块 `$$...$$` / 纯代码，以及「公式单次模式」（上屏后自动切回文字）。
* **内置 `llama.cpp` 监控与自动预热**：设置页可直接扫描本地 GGUF 模型、实时监控状态、一键启停/切换、自定义端口与上下文、启动后后台 1 帧自动预热（消除首笔冷启卡顿），并在退出输入法时按精确 PID 自动关闭由本程序启动的模型释放显存。
* **安全密钥存储**：所有配置保存在代码仓库外（`%APPDATA%\EcrivezLibrement\config.json`）；Windows 下自动使用系统原生 **DPAPI (`CryptProtectData`)** 加密存储云端 API Key，本地服务预设不发鉴权头，报错文本自动脱敏。

---

## 本地模型实测参考

测试环境：Windows 11 x64 · AMD Radeon RX 6750 GRE 12GB（Vulkan）· 32GB RAM（`--ctx-size 2048`、关闭思考链）。

| 模型（Unsloth GGUF + `mmproj-F16`） | 显存占用 | 热态单句延迟 | 特点与建议 |
| :--- | :---: | :---: | :--- |
| **`Qwen3.5-4B-UD-Q6_K_XL`** | ~4.5–5.0 GB | **~0.5 – 0.9 s** | 速度极快，6GB+ 独显首选；配合本项目的分音符坐标提示与语种护栏，日常中法混写与公式表现稳健 |
| **`Qwen3.5-9B-UD-Q4_K_XL`** | **~6.66 GB** | **~0.76 – 1.15 s** | 10GB–12GB 独显推荐；视觉分辨力与指令遵循明显更强，无提示也能稳定分辨 `maïs` / `ï` / `ü` |

> 没有独显的用户也可以直接填写云端 OpenAI 兼容视觉 API（BYOK），本机仅占 ~60–100 MB 内存。

---

## 快速开始（Windows）

### 方式 A：下载便携版（免配置 Python）
前往 [Releases](../../releases) 下载最新的 `EcrivezLibrement-win64-portable.zip`，解压后双击 `EcrivezLibrement.exe` 即可运行。

### 方式 B：从源码运行（Python 3.11+）
```powershell
git clone https://github.com/Zhouyi-233/EcrivezLibrement.git
cd EcrivezLibrement
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"

# 启动（推荐：双击根目录 run.bat 或执行）
.\.venv\Scripts\python.exe -m ecrivez_librement.main
```
*(如需编译根目录原生无黑窗单实例启动器 `EcrivezLibrement.exe`，运行 `powershell -ExecutionPolicy Bypass -File scripts/build_launchers.ps1`。)*

---

## 配置视觉引擎（三选一）

点击手写板右上角 **`⚙`** 打开设置 → **「引擎与模型」** 标签页：

1. **推荐本地方式：LM Studio（免费离线，自动管显存）**
   * 安装并启动 LM Studio，开启本地 API 服务（默认 `http://localhost:1234/v1`），建议打开 **JIT 按需加载**、**Auto-Evict** 与 **Idle TTL**；
   * 下载并配置多模态视觉模型（如 `unsloth/Qwen3.5-4B-GGUF` 或 `Qwen3.5-9B-GGUF` 含 `mmproj-F16`）；
   * 输入法默认预设即为 **LM Studio**，请求时会自动附带 `"reasoning_effort": "none"` 关闭 Qwen3.5 思考链以维持极低延迟，超时默认 `30s` 兼容 JIT 冷加载。
2. **进阶本地方式：独立 `llama.cpp`（原生 GBNF 语种硬件白名单）**
   * 将预设切为 **`llama.cpp`**，下方绿色监控卡片会自动展开；
   * 选择你的 `llama.cpp` 目录（含 `llama-server.exe` 与 `models/`），选中模型后直接点 **「启动」** 即可完成拉起、后台预热与退出自动释放显存。
3. **云端 BYOK / Ollama**
   * 在「快速预设」中选择 **Gemini**、**OpenAI**、**硅基流动 SiliconFlow**、**Ollama** 或 **自定义**，填入对应地址、模型名与 API Key（落盘时由 Windows DPAPI 自动加密），点「测试连接」通过后保存即可。

---

## 常用快捷键与交互

| 操作 | 功能 |
| :--- | :--- |
| `Alt + Shift + Space` | 全局显示 / 隐藏手写板 |
| `Alt + Shift + F` | 开启 / 退出全屏自由书写 |
| `Alt + Shift + M` 或点击顶栏 **`Σ`** | 切换 多语自由书写 / LaTeX 数学公式模式 |
| 鼠标右键 / 数位笔侧键 | 立即提交当前笔迹（无需等停笔倒计时） |
| 在已有笔迹上来回涂抹 | 涂抹擦除（可点「撤销」一键恢复） |
| 点击「撤回上屏」 | 自动删除刚上屏的文字并将笔迹还原回画布 |
| 双击系统托盘图标 | 快速显隐手写板 |

---

## 插件扩展接口（面向开发者）

项目核心遵循「前端交互与识别后端解耦」原则，预留了两套零侵入 Python 扩展口：

* **自定义识别后端**（`ecrivez_librement.engines.router.register_backend`）：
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
* **自定义上屏提示音钩子**（`ecrivez_librement.ui.sound.register_commit_sound_hook`）：
  ```python
  from ecrivez_librement.ui.sound import register_commit_sound_hook

  register_commit_sound_hook(lambda cfg: play_my_sound(cfg))
  ```

---

## 开发测试与便携版打包

```powershell
# 运行单元测试
.\.venv\Scripts\pytest.exe -v

# 构建 Windows 免环境便携压缩包（输出至 dist/EcrivezLibrement-win64-portable.zip）
powershell -ExecutionPolicy Bypass -File scripts/build_portable.ps1
```

欢迎阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 参与贡献。

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
