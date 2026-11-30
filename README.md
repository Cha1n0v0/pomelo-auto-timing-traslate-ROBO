# POMELO v1.0.0

![POMELO Logo](assets/pomelo_icon.png)

POMELO 是一个面向 Windows 的 YouTube 字幕下载与翻译工具，提供图形界面、独立 Worker、字幕格式转换、DeepSeek 批量翻译、Cookie 导入管理和可选的界面个性化设置。

品牌强调色：#33DD99。

## 功能

- Windows x64 便携版：解压后运行 POMELO.exe。
- GUI 与 Worker 分离，任务运行不会阻塞界面。
- 下载 YouTube 人工字幕或自动字幕，并转换为 SRT。
- 使用 DeepSeek API 对 SRT 进行批量翻译、预览和进度统计。
- 支持本地 SRT 翻译。
- 支持 Netscape 格式 YouTube Cookie 的导入、替换和清除。
- 支持自定义字幕输出目录与界面背景。
- 当前 v1.0.0 仅支持 DeepSeek API；OpenAI GPT、Kimi 及其他 API 服务商列入未来版本计划。


## Windows 便携版

1. 下载 release/POMELO-v1.0.0-win64-portable.zip。
2. 将 ZIP 解压到任意用户可写目录。
3. 确保 POMELO.exe 与 pomelo-worker.exe 位于同一目录。
4. 双击 POMELO.exe 启动。

配置、Cookie、翻译缓存、背景图片和字幕默认输出目录位于 %LOCALAPPDATA%\POMELO\，不会写入发布目录。发布包中的 runtime/deno.exe 用于需要 JavaScript challenge 的 YouTube 请求；若未随构建环境提供 Deno，则需要用户自行安装 Deno 并加入 PATH。

## DeepSeek API 配置

1. 在 DeepSeek 官方控制台创建 API Key。
2. 打开 POMELO 的 API 设置窗口，填写 API Key、Base URL 和模型。
3. 默认 Base URL 为 https://api.deepseek.com。
4. 默认模型示例为 deepseek-chat。请以账户当前可用模型为准。
5. API Key 只保存在本机用户数据目录，不要把它复制到源码目录、日志或提交记录。

## Cookie 导入

1. 使用浏览器扩展或 yt-dlp 文档推荐的方法导出 YouTube 的 Netscape 格式 Cookie。
2. 在 POMELO 左侧打开“Cookie 管理”，选择“导入 / 替换 Cookie”。
3. 仅在 YouTube 匿名请求被拦截且你确认授权时使用 Cookie 重试。
4. Cookie 保存在 %LOCALAPPDATA%\POMELO\cookies.txt。失效后请重新导出；不要把 Cookie 文件发送给他人或提交到 Git。

参考：[yt-dlp Cookie FAQ](https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp)。

## 源码运行

需要 Windows、Python 3.10+ 和 requirements.txt 中的依赖：

~~~powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python gui.py
~~~

不需要真实 API 的单元测试：

~~~powershell
python -m unittest test_gui.py test_translator.py
~~~

test_api.py 是显式的手工 API 连通性测试，不属于无网络单元测试；请勿在自动化验证中运行它，也不要为发布包设置真实密钥。

## PyInstaller 构建

在已经安装依赖且可调用 PyInstaller 的 Windows 环境中运行：

~~~powershell
.\build.ps1
~~~

构建脚本会执行语法检查、无网络单元测试、PyInstaller OneDir 构建、依赖版本记录、Deno 复制（若可用）、敏感文件扫描和 ZIP 打包。输出目录为 dist\POMELO\，ZIP 为 dist\POMELO-v1.0.0-win64-portable.zip。

## 已知限制

- v1.0.0 只支持 DeepSeek API。
- YouTube、DeepSeek API 和 Deno challenge 依赖网络与第三方服务状态。
- 需要登录验证时，用户必须自行提供合法且有效的 Cookie。
- FFmpeg 不是当前字幕下载、JSON3/VTT 转 SRT 流程的强制依赖；其他媒体后处理场景可能仍需自行安装。

## 后续开发计划

- 评估 OpenAI GPT、Kimi 和其他 API 服务商适配。
- 增加更多可公开验证的界面文档和回归测试。
- 继续完善发行包的依赖清单与自动化发布检查。
- 根据第三方服务变化维护 YouTube 下载兼容性。

## 第三方许可

第三方组件及其再分发说明见 THIRD_PARTY_NOTICES.txt 和 LICENSES/THIRD_PARTY_LICENSES.md。POMELO 自身许可证暂不在本次整理中指定或添加。
