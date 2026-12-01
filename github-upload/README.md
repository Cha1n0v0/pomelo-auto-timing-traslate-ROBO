# POMELO v1.1.0-beta.1

POMELO 是一个 Windows x64 字幕与语音识别工具，支持 YouTube、Bilibili、本地音视频、DeepSeek 文本翻译和 DeepSeek ASR。

## 功能

- YouTube 字幕下载：人工字幕和自动字幕，支持 JSON3/VTT 转 SRT。
- YouTube / Bilibili Cookie 分开管理。
- Bilibili 音轨默认直连，可通过 `--proxy` 显式指定代理；YouTube 保留原有代理行为。
- 本地音频或视频识别为 SRT。
- DeepSeek 官方 ASR：智能语音切片、静音过滤、时间轴恢复、并发请求和断点缓存。
- ASR 结果可自动调用 DeepSeek 批量翻译，生成双语 SRT。
- 本地 SRT 批量翻译、JSON 完整性校验、缓存恢复和进度统计。
- GUI 与独立 Worker 分离，支持 30/60 秒预览。

## 安装与源码运行

需要 Windows、Python 3.10+、FFmpeg/FFprobe 和 requirements.txt 中的 Python 依赖：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python gui.py
```

FFmpeg 和 FFprobe 需要位于 PATH 中。字幕下载本身通常不需要 FFmpeg，但本地音视频 ASR 必须使用它们完成音频提取、标准化和切片。

## DeepSeek 配置

可以在 GUI 的 API 设置中保存 API Key、Base URL 和模型。源码模式兼容项目目录 `.env`；打包模式使用 `%LOCALAPPDATA%\POMELO\.env`。发布包不包含真实 API Key。

```dotenv
DEEPSEEK_API_KEY=
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-chat
```

同一份用户配置由 GUI、源码 CLI、源码 Worker、打包 GUI 和打包 Worker 读取。日志只显示配置是否存在，不显示密钥。

## CLI 示例

```powershell
# 下载 YouTube 字幕
python youtube-subtitle-tool.py "https://www.youtube.com/watch?v=VIDEO_ID" --lang "zh-Hans,zh-CN,zh"

# 翻译本地 SRT
python youtube-subtitle-tool.py --translate-only test_translate.srt --target-lang zh-CN --batch-size 3

# 本地音视频 ASR，并自动翻译
python youtube-subtitle-tool.py --asr --input-file input.mp4 --translate --target-lang zh-CN

# Bilibili 默认直连；需要时显式指定代理
python youtube-subtitle-tool.py --asr "https://www.bilibili.com/video/BV..." --proxy "http://proxy:port"
```

## 构建

```powershell
$env:POMELO_PYTHON = "C:\Path\To\python.exe"
.\build.ps1
```

构建脚本执行语法检查、离线单元测试、PyInstaller OneDir 构建、依赖记录、Deno 复制、敏感文件扫描和 ZIP 打包。构建产物不包含 `.env`、Cookie、字幕、媒体、缓存或日志。

## 测试

```powershell
python -m unittest test_gui.py test_translator.py test_asr.py
```

`test_api.py`、`test_json_api.py` 是需要用户自行配置密钥的手工 API 测试，不属于无网络自动化测试，也不会被构建脚本自动调用。

## 隐私与第三方组件

真实密钥、Cookie、个人媒体、字幕、翻译缓存和日志均不应提交。第三方组件与 FFmpeg/FFprobe 重新分发说明见 [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt) 和 [LICENSES/THIRD_PARTY_LICENSES.md](LICENSES/THIRD_PARTY_LICENSES.md)。
