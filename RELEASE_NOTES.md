# POMELO v1.0.0 Release Notes

## 首次公开发布

POMELO v1.0.0 是 Windows x64 首次整理的便携版，提供：

- POMELO GUI 与独立 Worker。
- YouTube 字幕下载和 SRT 转换。
- DeepSeek API 批量翻译。
- Netscape 格式 YouTube Cookie 导入、替换和清除。
- 可选 Deno runtime，用于需要 JavaScript challenge 的请求。
- POMELO Logo、图标和第三方组件许可说明。

## 使用前须知

- 当前版本仅支持 DeepSeek API。
- 请在应用内配置自己的 DeepSeek API Key；发布包不包含任何真实密钥。
- YouTube Cookie 只应在你有权使用时导入，并保存在本机 %LOCALAPPDATA%\POMELO\。
- OpenAI GPT、Kimi 和其他 API 服务商支持不属于 v1.0.0，列入后续计划。
- 本发布不指定 POMELO 自身开源许可证，项目所有者可在后续版本单独决定。

## 已知限制

- 第三方网络服务的可用性、地区限制、登录验证和请求策略可能影响下载或翻译。
- 未确认存在可公开发布的界面截图，因此本次源码包不附截图。
- FFmpeg 不属于当前字幕流程的强制依赖，媒体后处理需另行准备。

## 发布包校验

发行包应包含 POMELO.exe、pomelo-worker.exe、_internal/、runtime/（若构建时提供 Deno）、图标资源、依赖记录和第三方许可说明。
