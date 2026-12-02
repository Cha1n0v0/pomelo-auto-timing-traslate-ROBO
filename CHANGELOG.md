# 更新记录

## v1.1.0

- 增加模块化 DeepSeek 官方 ASR：FFmpeg/FFprobe、无模型能量 VAD、片段级时间轴、并发、重试和断点缓存。
- 支持 YouTube、Bilibili 和本地音视频；YouTube/Bilibili Cookie 分开管理。
- 增加 ASR CLI、GUI 导航入口、30/60 秒预览、原文 SRT 和翻译后双语 SRT。
- 增加离线模拟 API、切片、时间轴、缓存、排序和错误处理测试；不调用真实付费 API。

## v1.0.1

- 增加独立的 Cookie 管理入口，支持导入、替换和清除 Netscape 格式 Cookie。
- Cookie 仅保存到用户应用数据目录，不进入 EXE、日志、上传或发行包。
- YouTube 默认匿名访问；身份验证拦截时由用户授权后最多使用已导入 Cookie 重试一次。
- 增加 Cookie 失效提示、官方导出教程入口和发行包隐私扫描。
