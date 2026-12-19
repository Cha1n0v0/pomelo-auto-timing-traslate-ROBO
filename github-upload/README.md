# POMELO

## v1.2.0-beta.1 音视频下载（测试功能）

CLI 可使用 yt-dlp 下载 YouTube 或 Bilibili 的视频、音频或无声视频流：

    python youtube-subtitle-tool.py "https://www.youtube.com/watch?v=VIDEO_ID" --media-download --video-quality 1080p --video-container mp4
    python youtube-subtitle-tool.py "https://www.bilibili.com/video/BV..." --media-download --download-type audio --audio-format m4a
    python youtube-subtitle-tool.py "https://www.youtube.com/watch?v=VIDEO_ID" --media-download --info-only

下载默认保存到独立 downloads/ 目录并禁止播放列表，支持断点续传和真实 yt-dlp 进度事件。媒体下载、字幕下载、ASR 和本地翻译是四个独立任务；媒体下载不会触发字幕或 DeepSeek 请求。Bilibili 默认直连；需要账号权限时通过 --bilibili-cookies 提供独立 Cookie。音视频合并或格式转换需要 FFmpeg。本功能不绕过 DRM、付费限制或平台权限。

Windows 便携版请从 GitHub Releases 下载 ZIP，完整解压后运行 POMELO.exe。字幕会转换为 SRT，并保存到当前项目目录的 `subtitles` 文件夹；可选用 DeepSeek 批量生成双语字幕。

## 安装

建议使用虚拟环境：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## v1.0.0 Cookie 管理与安全说明

Cookie 管理入口位于左侧导航栏，支持导入、替换和清除 Netscape 格式 Cookie。Cookie 只保存到 `%LOCALAPPDATA%\\POMELO\\cookies.txt`，不会复制到 EXE 所在目录、日志、上传内容或发行包。

YouTube 默认匿名访问；身份验证拦截时，只有在用户确认后才会使用已导入 Cookie 重试一次。Cookie 失效时请重新导出，不会无限重试。官方教程：[yt-dlp FAQ](https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp)。构建脚本会备份旧版 `dist\\POMELO` 并扫描私人数据。

也可以直接安装：

```powershell
python -m pip install yt-dlp
```

复制 `.env.example` 为 `.env`，填写已经测试过的 DeepSeek 配置：`DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL`。

本工具将 `ffmpeg` 作为环境检查项显示。如果只下载并转换字幕，通常不需要 FFmpeg；如后续字幕格式需要后处理，请从 FFmpeg 官网安装并将其加入 PATH。

## 使用

```powershell
python youtube-subtitle-tool.py "https://www.youtube.com/watch?v=视频ID" --lang "zh-Hans,zh-CN,zh"
```

## POMELO v1.0.0 Windows 发布版

开发环境启动 GUI：

```powershell
python gui.py
```

构建 Windows x64 OneDir 发布版（需要已安装 PyInstaller、依赖和可选 Deno）：

```powershell
$env:POMELO_PYTHON = "C:\Path\To\python.exe"
.\build.ps1
```

构建结果位于 `dist\POMELO\`，包括 `POMELO.exe` 和 `pomelo-worker.exe`；便携 ZIP 为 `dist\POMELO-v1.0.0-win64-portable.zip`。GUI 会在发布版中调用 Worker，不依赖用户安装 Python。发布版的配置、背景图片、Cookie、缓存和默认字幕目录位于 Windows 应用数据目录 `POMELO` 下；用户通过 API 设置窗口保存配置，通过设置窗口导入、替换或清除 YouTube Cookie。

DeepSeek API 设置仍使用 API 设置窗口。开发模式兼容项目目录 `.env`；发布版使用用户应用数据目录中的 `.env`。`.env`、真实 API Key、Cookie、字幕和翻译缓存不会被复制进发布目录。

YouTube 字幕下载依赖 `yt-dlp`、`yt-dlp-ejs` 及其 JavaScript 资源。构建脚本检测到系统 `deno.exe` 时会复制到发布目录的 `runtime\deno.exe` 并优先使用；若未找到 Deno，发布版仍可进行不需要 JS challenge 的任务，但遇到需要 Deno 的 YouTube 请求时需安装 Deno 并加入 PATH。FFmpeg 仍为可选依赖，当前字幕下载与 JSON3/VTT 转换不强制要求它。

常见排查：

- Worker 缺失：确认 `POMELO.exe` 与 `pomelo-worker.exe` 位于同一发布目录。
- Deno 相关错误：确认发布目录存在 `runtime\deno.exe`，或将 Deno 加入系统 PATH。
- API 错误：在 API 设置窗口检查 Base URL、模型和账户余额；程序不会关闭 SSL 验证。
- Cookie 错误：在 API 设置窗口重新导入 Netscape 格式 Cookie 文件。
- 配置或背景图片失效：检查 `%LOCALAPPDATA%\POMELO\`，损坏背景会自动回退默认背景。

第三方许可证见发布目录中的 `THIRD_PARTY_NOTICES.txt`。

`--lang` 可以指定一个或多个语言，使用英文逗号分隔：

```powershell
python youtube-subtitle-tool.py "YouTube URL" --lang ja
a
python youtube-subtitle-tool.py "YouTube URL" --lang en
python youtube-subtitle-tool.py "YouTube URL" --lang "ja,en,zh-Hans"
```

省略 `--lang` 时默认使用 `zh-Hans,zh-CN,zh`。输出文件名格式为：

```text
subtitles/视频标题_视频ID.srt
```

如果请求的语言不存在，程序会用中文提示，并列出该视频可用的字幕语言。

## 参数

- `url`：必填，YouTube 视频 URL。
- `--lang`：可选，逗号分隔的语言代码；默认 `zh-Hans,zh-CN,zh`。
- `--cookies`：可选，Netscape Cookie 文件路径。
- `--translate`：下载后启用翻译，默认关闭。
- `--target-lang`：目标语言，默认 `zh-CN`。
- `--batch-size`：每批字幕条数，默认 `30`。
- `--preview N`：只翻译前 N 条，生成带 `_previewN` 的独立文件。
- `--translate-only SRT_FILE`：直接翻译已有 SRT，不重新下载。

## 测试

先检查命令行参数和 Python 语法：

```powershell
python -m py_compile youtube-subtitle-tool.py
python youtube-subtitle-tool.py --help
```

低成本测试前 10 条字幕：

```powershell
python youtube-subtitle-tool.py "https://www.youtube.com/watch?v=视频ID" --lang ja --translate --preview 10
```

翻译已下载的 SRT：

```powershell
python youtube-subtitle-tool.py --translate-only "subtitles\视频标题_视频ID_ja.srt" --target-lang zh-CN --preview 10
```

完整下载并翻译：

```powershell
python youtube-subtitle-tool.py "https://www.youtube.com/watch?v=视频ID" --lang ja --translate
```

## 图形界面

安装依赖后启动 POMELO：

```powershell
python gui.py
```

GUI 使用当前 Python 环境通过 `QProcess` 调用现有命令行程序，不会在界面线程中阻塞。可选择 YouTube 下载或本地 SRT 翻译模式；运行时会实时显示日志、翻译进度和 Token 统计。API 设置窗口兼容项目 `.env`，API Key 默认隐藏，测试和日志不会显示密钥。

第三阶段界面支持左侧导航、可读语言名称、URL 粘贴、日志复制/清空、自定义字幕输出目录，以及背景位置、缩放、暗化、模糊、导航栏/功能面板/日志透明度和纯背景预览。输出目录通过 CLI 的可选 `--output-dir` 参数传递；省略该参数时仍使用默认 `subtitles/` 目录。

GUI 的“个性化设置”支持导入 JPG、JPEG、PNG 和 WEBP 背景图片、填充/适应/拉伸/居中显示、暗化、背景模糊、面板透明度和强调色。外观配置保存在系统 AppData 的 `POMELO/appearance.ini`，导入的背景副本保存在 `POMELO/backgrounds/`，不依赖当前工作目录；API 密钥仍只保存在项目 `.env` 中。

实际下载测试需要可访问 YouTube 的网络环境：

```powershell
python youtube-subtitle-tool.py "https://www.youtube.com/watch?v=视频ID" --lang "zh-Hans,zh-CN,zh"
```

## POMELO v1.0.0 正式发布

POMELO v1.0.0 是 Windows x64 便携版，使用正式透明品牌图标，支持字幕下载、DeepSeek 自动翻译、GUI、自定义背景和 Cookie 管理。左侧导航保留 POMELO 品牌文字，并显示正式图标。

当前版本仅支持 DeepSeek API。API Key 只从用户应用数据目录的配置读取，不会写入发行包；OpenAI、Kimi 及其他翻译服务商支持列入后续版本计划。

### 便携版构建与使用

```powershell
$env:POMELO_PYTHON = "C:\Path\To\python.exe"
.\build.ps1
```

发行包为 `dist\POMELO-v1.0.0-win64-portable.zip`。解压后直接运行 `POMELO.exe`；`POMELO.exe` 与 `pomelo-worker.exe` 必须位于同一目录。发行包内的 `assets\pomelo_icon.png` 和 `assets\pomelo.ico` 是正式图标资源，PNG 保留透明背景，ICO 包含多种 Windows 分辨率。

可将整个解压目录移动到其他位置后运行。配置、Cookie、背景图片、字幕和翻译缓存保存在 `%LOCALAPPDATA%\POMELO\`，不会写入程序目录。需要 YouTube JavaScript challenge 时使用发行包中的 `runtime\deno.exe`；若构建机没有 Deno，该功能依赖系统 PATH 中的 Deno。

### 已知限制与常见问题

- 当前只支持 DeepSeek API；请在“API 设置”中配置 Base URL、模型和 API Key。
- Worker 缺失时，请确认 `POMELO.exe` 和 `pomelo-worker.exe` 没有被分开移动或被杀毒软件隔离。
- YouTube 要求身份验证时，在“Cookie 管理”中导入 Netscape 格式 Cookie；Cookie 仅保存到本机用户目录。
- API、YouTube 下载和 Deno challenge 都依赖网络与外部服务状态；回归测试不调用真实付费 API。
- FFmpeg 不是当前字幕下载与 JSON3/VTT 转换的强制依赖；其他媒体后处理场景仍需自行安装。
- 若背景图片损坏或配置无法读取，程序会回退到默认背景；可删除 `%LOCALAPPDATA%\POMELO\appearance.ini` 后重新设置。

### 后续开发计划

后续版本将评估多 API 服务商支持（包括 OpenAI、Kimi 等）、更完整的发布自动化和更多本地化能力；这些功能不属于 v1.0.0。

## POMELO v1.1.0 DeepSeek ASR

v1.1.0 增加独立的 DeepSeek 官方 ASR 流程：FFmpeg/FFprobe 标准化为 16 kHz、单声道、16-bit PCM WAV，随后使用无大型模型依赖的能量 VAD 按静音切片。片段默认并发为 3，单片段最长 15 秒；缓存键包含音频哈希、整数毫秒起止位置和 ASR 配置版本，因此中断后可继续，缺失片段不会生成完整字幕。

ASR 不会自动触发付费请求。执行前请确认音频将上传到 DeepSeek，并先使用 30 秒或 60 秒预览：

```powershell
python youtube-subtitle-tool.py --asr --input-file "D:\\media\\sample.mp4" --asr-preview 30
python youtube-subtitle-tool.py --asr "https://www.youtube.com/watch?v=VIDEO_ID" --translate --target-lang zh-CN --cookies "D:\\youtube-cookies.txt"
python youtube-subtitle-tool.py --asr "https://www.bilibili.com/video/BV..." --bilibili-cookies "D:\\bilibili-cookies.txt"
```

GUI 启动方式仍为 `python gui.py`，左侧选择“语音识别（ASR）”；YouTube 和 Bilibili Cookie 分开管理。ASR 原文输出为 `视频标题_视频ID_asr.srt`，翻译输出为 `视频标题_视频ID_asr_zh-CN.srt`。ASR 音频时长与文本翻译 Token 分开统计。

ASR 需要系统 `ffmpeg.exe` 和 `ffprobe.exe`，但原有字幕下载和本地 SRT 翻译不依赖它们。当前源码测试使用模拟 ASR 响应，不调用真实付费 API；真实测试方法是先配置 `.env`，再运行 30 秒本地预览命令。发布构建使用 `build.ps1`，版本号为 v1.1.0，并在覆盖 `dist\POMELO` 前备份 v1.0.0 目录。

