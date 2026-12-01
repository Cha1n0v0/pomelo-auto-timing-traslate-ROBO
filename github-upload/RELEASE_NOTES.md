# POMELO v1.1.0-beta.1 Release Notes

## 本版内容

本版本重点发布 DeepSeek ASR 能力：支持 YouTube、Bilibili、本地音频和本地视频，自动完成音频提取、智能语音切片、并发识别、时间轴恢复、缓存续传和可选的 DeepSeek 自动翻译。

## 使用前须知

- 需要用户自行配置 DeepSeek API Key；发布源码和 ZIP 不包含真实密钥。
- 本地音视频 ASR 需要 FFmpeg 与 FFprobe，并确保它们位于 PATH。
- Bilibili 默认直连；YouTube 仍可使用原有代理和 Cookie 设置。
- 真实 API、Cookie、媒体和字幕不属于发布内容。
- 本版本为 beta，第三方服务的接口、网络策略和地区限制可能影响结果。

## 已验证内容

- DeepSeek 文本 API 与 JSON 返回。
- CLI、GUI 本地 SRT 翻译。
- GUI 本地音频 ASR、60 秒预览和完整识别。
- ASR 切片、缓存、排序、重试和错误处理单元测试。
- PyInstaller OneDir 打包、干净环境启动和敏感文件扫描。

## 未包含

- 不自动上传 GitHub。
- 不包含真实 API Key、Cookie、私人音视频、个人字幕、日志和翻译缓存。
