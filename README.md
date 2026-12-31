# Écrivez Librement

> **Write freely.** 面向 Windows 的轻量级开源 AI 悬浮手写输入桥接工具 —— 专治**中法草体混写、极度潦草字迹（狂草）与手写数学公式转 LaTeX**。

## 核心特性（Phase 1 MVP）
- **不抢焦点的悬浮透明画布**：通过 Win32 `WS_EX_NOACTIVATE` + `WM_MOUSEACTIVATE` 实现，在手写板上落笔写字、切模式、拖动窗口时，Word / 浏览器 / 微信 / VS Code 光标完全不丢失。
- **原生数位板压感 & 鼠标兼容**：基于 PySide6（LGPLv3）的 `QTabletEvent` + 防重状态机，支持 Wacom / 高漫 / Surface Pen 压感与鼠标流畅书写。
- **无视系统输入法直接上屏**：主通道使用 Win32 `SendInput (KEYEVENTF_UNICODE)`，即使系统处于中文拼音输入态也能精准输出汉字与法语重音符号（`é, è, ê, ç, à, œ`）；超长文本自动降级为「剪贴板粘贴并还原」。
- **可插拔 OpenAI 兼容视觉引擎**：一套代码同时支持：
  - **本地免费离线（推荐 LM Studio）**：**LM Studio**（`http://localhost:1234/v1`，推荐 `qwen3.5-4b` / `qwen3.5-9b`，支持 JIT 按需加载与闲置自动释放显存，客户端自动附带 `"reasoning_effort": "none"` 关闭 Qwen3.5 思考链以维持极低延迟）；同时保留独立 `llama.cpp` Vulkan（`http://localhost:8080/v1`，可共享同一份 `D:\llama.cpp\models` GGUF 目录）与 Ollama
  - **云端 BYOK**：Gemini OpenAI 兼容接口、硅基流动 SiliconFlow、OpenAI 等
- **双模式 + 异步续写 + 全屏任意写 + 涂抹擦除 + 一键撤回**：
  - `多语自由书写`（按勾选语种严格解耦 Prompt，支持简/繁中文、法语草体含分音符 `ï/ë/ü`、世界语、英文、日语）
  - `LaTeX 公式`（右上角 `Σ` 按钮或 `Alt+Shift+M` 一键切换，支持 `$...$` / `$$...$$` / 纯代码及单次公式自动返回）
  - 停笔防抖自动识别 + 右键/笔侧键立即提交 + 涂抹擦除 + 自定义上屏提示音 + 一键 `Backspace` 撤回误识别并还原笔迹。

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
1. **推荐本地方式（LM Studio）**：启动 LM Studio（开启本地 API 服务 `http://localhost:1234/v1` 及 JIT / Auto-Evict / Idle TTL），客户端默认已配好 `LM Studio` 预设与 `qwen3.5-4b`（也可填 `qwen3.5-9b`），请求时自动附带 `"reasoning_effort": "none"` 关闭思考链，超时默认放宽至 `30s` 以兼容 JIT 冷加载。
2. **备用本地方式（独立 `llama.cpp`）**：若改用独立 `llama-server.exe`，在预设中切换为 `llama.cpp`（`http://localhost:8080/v1`）即可；两者共享 `D:\llama.cpp\models`，注意不要同时在两边加载大模型以免显存溢出。
3. **云端 BYOK / 其他本地服务**：在预设中选择对应服务，填入 **API Base URL**、**API Key** 与 **视觉模型名**。
4. 点击 **测试连接** 确认连通后点击 **保存配置**。
   > 配置默认保存在 `%APPDATA%\EcrivezLibrement\config.json`（位于代码仓库外，不会泄露密钥）。

### 常用快捷交互
* `Alt + Shift + Space`：全局显示 / 隐藏手写板
* `Alt + Shift + F`：切换全屏自由书写模式
* `Alt + Shift + M`（或点右上角 **`Σ`**）：一键切换多语手写 / LaTeX 公式模式
* 鼠标右键 / 笔侧键：立即提交当前笔迹
* 在已有笔迹上来回涂抹：涂抹擦除（可点 `撤销` 原子恢复）
* 点击 `撤回上屏`：自动删除刚刚上屏的文字并将笔迹恢复回画布

## 运行测试
```powershell
.\.venv\Scripts\pytest.exe
```

## 开源协议
MIT License
