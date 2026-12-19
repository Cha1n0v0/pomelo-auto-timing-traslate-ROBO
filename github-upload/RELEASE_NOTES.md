# POMELO v1.2.0-beta.1 Rebuild

Windows x64 便携版。完整解压 ZIP 后运行 POMELO.exe，保留同目录的组件。音视频合并和格式转换需要 FFmpeg。

- 新增基于 yt-dlp 官方 Python API 的 YouTube/Bilibili 音视频下载核心。
- 支持完整视频、仅音频、仅视频画面，动态视频清晰度，MP4/MKV/WebM 和音频格式转换。
- 增加断点续传、重试、取消、结构化下载/FFmpeg 合并进度，以及安全文件命名。
- Bilibili 默认直连；YouTube 与 Bilibili Cookie 继续分开管理。
- GUI 增加“音视频下载”入口；纯下载不要求 DeepSeek API Key。
- 媒体下载与字幕下载、ASR、翻译保持独立；不触发 DeepSeek 请求。
