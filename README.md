<p align="center">
  <img src="docs/assets/clearsky-logo.png" width="96" height="96" alt="ClearSky Logo" />
</p>

<h1 align="center">ClearSky（晴空）</h1>

<p align="center">
  <strong>开源、离线优先的中文/双语桌面语音 Agent</strong><br/>
  看懂你的屏幕，听懂你的声音，替你点击、输入、框选标注与语音播报。<br/>
  基于 <a href="https://github.com/Abhishek764/opensky">OpenSky</a> 深度演进，支持 Windows · macOS · Linux。
</p>

<p align="center">
  <strong>简体中文</strong> · <a href="README.en.md">English</a> · <a href="https://shengxia.me/ClearSky/">项目官网</a> · <a href="docs/ARCHITECTURE.md">架构设计</a>
</p>

---

## 核心特性

- **真正可控的离线语音识别（ASR）**：内置 SenseVoice Small (INT8)、Paraformer、Whisper、Parakeet 与自定义本地目录/云端 API，支持 ModelScope（国内推荐）/ HF-Mirror / HuggingFace 三源断点续传。默认**绝不**静默后台下载模型，完全由你在设置页掌控。
- **多引擎离线语音合成（TTS）**：支持 6 款可下载离线 CPU 模型（MeloTTS 中英双语、Huayan 中文女声、Matcha Icefall 中文、Lessac/Amy/Ryan 英语，复用 `sherpa-onnx` 零额外重依赖），同时兼容 Windows 系统语音、Pocket TTS 与可选 Edge 神经语音（需显式隐私授权）。
- **自定义唤醒称呼 + 本地声纹核验**：默认支持 `晴空` / `ClearSky` / `Sky` / `小天` 唤醒，可自由添加最多 10 个自定义称呼；内置纯 NumPy 48 维离线声纹识别（仅将精简向量保存在 `~/.opensky/voiceprint.json`，不存原始录音、不上传云端），有效防止他人或环境声误唤醒。
- **现代桌面体验与夜间模式**：重构四分区可折叠设置页（通用 / ASR / TTS / LLM 分组），支持浅色 / 夜间 / 跟随系统三种主题、骨架屏秒开加载、系统托盘常驻与全局快捷键呼出。
- **透明安全机制**：高风险操作（发送、删除、付款、关闭应用、高危命令）自动弹窗或语音二次确认；鼠标甩向屏幕任意角落立即急停；移动鼠标或敲击键盘自动暂停让权。

- **模型与光标**：支持 NVIDIA NIM 和自定义兼容端点；操作光标不阻塞点击，系统启用减少动画时跳过飞行动画。

## 快速开始

### 1. 安装后端（建议使用独立虚拟环境）

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev,voice]"
```

> 可选扩展：`pip install -e ".[speak]"` 启用 Pocket TTS；Windows 下无需额外安装即可使用系统语音与离线 `sherpa-onnx` TTS 模型。

### 2. 启动桌面客户端（Node.js 22.18 或更新）

```powershell
cd desktop
npm install
npm start
```

### 3. 命令行直接体验

```powershell
opensky run "帮我打开浏览器并搜索今日天气"
```

## 常用配置项

配置文件位于 `~/.opensky/config.json`（可通过 `OPENSKY_HOME` 环境变量重定向），API 密钥安全存储在系统凭据管理器（Keyring）中：

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `ui_language` | `"auto"` | 界面语言：`auto` / `zh-CN` / `en-US` |
| `ui_theme` | `"auto"` | 主题模式：`auto` / `light` / `dark` |
| `speech_model` | `"sensevoice-small-int8"` | 本地/云端语音识别模型 |
| `asr_source` | `"modelscope"` | 模型下载源：`modelscope` / `hf_mirror` / `huggingface` |
| `auto_download_asr` | `false` | 启动时是否自动下载缺失的语音模型 |
| `wake_word` | `false` | 开启后仅在说出唤醒称呼时触发任务 |
| `wake_names` | `""` | 自定义唤醒称呼（逗号分隔，除默认“晴空 / ClearSky / Sky / 小天”外生效） |
| `voiceprint_enabled` | `false` | 开启本地声纹核验，仅响应你的声音 |
| `voiceprint_threshold` | `0.72` | 声纹匹配严格度（`0.40` ~ `0.90`） |
| `hotkey` | `<ctrl>+<alt>+<space>` | 呼出 / 停止全局快捷键 |
| `confirm_all_actions` | `false` | 开启后每次点击和输入前都先征求确认 |

## 故障排查与日志

ClearSky 会将滚动日志写入 `~/.opensky/logs/opensky.log`（受 `OPENSKY_HOME` 控制）。Agent 每轮决策都会记录一行耗时拆分，方便判断慢在模型、操作还是等待画面稳定：

```text
step 1: model 4.80 s, actions 0.30 s, settle 0.35 s, screenshot 0.09 s
```

调试时可设置环境变量 `OPENSKY_LOG_WORDS=1` 以同时记录语音转写与回答文本。

## 测试与开发

```powershell
# 运行 Python 单元测试（推荐使用项目 .venv）
.\.venv\Scripts\python.exe -m pytest -q

# 前端类型检查与代码规范检查
cd desktop
npm run typecheck
npm run lint
```

## 安全说明

ClearSky 会真实操控你的鼠标和键盘，请务必了解：

- 对发送、发布、购买、删除、关闭应用、运行安装程序及高危命令默认会征求确认；也可在设置中开启「每次操作前均确认」。
- 将鼠标快速移至屏幕任意四角可立即触发紧急停止。
- 屏幕上的网页/文档文本均视为数据，但仍建议在不可信网站保持留意。
- 仅允许打开 `http`、`https` 和 `mailto` 链接。

安全漏洞请参见 [SECURITY.md](SECURITY.md) 私下报告。

## 致谢与开源协议

ClearSky 基于 [Abhishek764/opensky](https://github.com/Abhishek764/opensky) 构建，底层依托 [Electron](https://www.electronjs.org/)、[pyautogui](https://github.com/asweigart/pyautogui)、[mss](https://github.com/BoboTiG/python-mss)、[pynput](https://github.com/moses-palmer/pynput) 与 [keyring](https://github.com/jaraco/keyring)。

以 [MIT](LICENSE) 协议开源。
