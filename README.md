# Écrivez Librement

> **Write freely.** 面向 Windows 的轻量级开源 AI 悬浮手写输入桥接工具 —— 专治**中法草体混写、极度潦草字迹（狂草）与手写数学公式转 LaTeX**。

## 核心特性（Phase 1 MVP）
- **不抢焦点的悬浮透明画布**：通过 Win32 `WS_EX_NOACTIVATE` + `WM_MOUSEACTIVATE` 实现，在手写板上落笔写字、切模式、拖动窗口时，Word / 浏览器 / 微信 / VS Code 光标完全不丢失。
- **原生数位板压感 & 鼠标兼容**：基于 PySide6（LGPLv3）的 `QTabletEvent` + 防重状态机，支持 Wacom / 高漫 / Surface Pen 压感与鼠标流畅书写。
- **无视系统输入法直接上屏**：主通道使用 Win32 `SendInput (KEYEVENTF_UNICODE)`，即使系统处于中文拼音输入态也能精准输出汉字与法语重音符号（`é, è, ê, ç, à, œ`）；超长文本自动降级为「剪贴板粘贴并还原」。
- **可插拔 OpenAI 兼容视觉引擎**：一套代码同时支持：
  - **本地免费离线**：`llama.cpp` Vulkan（`http://localhost:8080/v1`，推荐 `Qwen3.5-4B` + `mmproj-F16`）、LM Studio、Ollama
  - **云端 BYOK**：Gemini OpenAI 兼容接口、硅基流动 SiliconFlow、OpenAI 等
- **双模式 + 异步续写 + 一键撤回上屏**：
  - `多语狂草`（默认中/法/英混排，附带最近 30 字上下文纠错）
  - `LaTeX 公式`（支持 `$...$` / `$$...$$` / 纯代码）
  - 停笔防抖自动识别 + 右键/笔侧键立即提交 + 识别期间可直接写下一句 + 一键 `Backspace` 撤回误识别并还原笔迹。

## 快速开始（Windows）

### 1. 环境准备
```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

### 2. 启动程序
* 双击根目录 `run.bat`（后台无黑窗启动），或终端运行：
```powershell
.\.venv\Scripts\python.exe -m ecrivez_librement.main
```

### 3. 配置引擎（本地或云端 BYOK）
点击悬浮窗右上角 **`⚙`** 打开设置：
1. 若使用本机 `llama.cpp`：先启动 `D:\llama.cpp\start-qwen3.5-4b.bat`，客户端默认已配好 `http://localhost:8080/v1` 与模型 `qwen3.5-4b`，直接可用。
2. 若使用云端 BYOK 或其他本地服务：在预设中选择对应服务，填入 **API Base URL**、**API Key** 与 **视觉模型名**。
3. 点击 **测试连接** 确认连通后点击 **保存配置**。
   > 配置默认保存在 `%APPDATA%\EcrivezLibrement\config.json`（位于代码仓库外，不会泄露密钥）。

### 常用快捷交互
* `Alt + Shift + Space`：全局显示 / 隐藏手写板
* 鼠标右键 / 笔侧键：立即提交当前笔迹
* 点击 `撤回上屏`：自动删除刚刚上屏的文字并将笔迹恢复回画布

## 运行测试
```powershell
.\.venv\Scripts\pytest.exe
```

## 开源协议
MIT License
