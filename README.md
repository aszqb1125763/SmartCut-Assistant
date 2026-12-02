# SmartCut 智能剪辑助手

SmartCut 把 Windows 上的长视频、录播和游戏实况整理成三种结果：**可筛选的素材卡片、可播放的 MP4、可在 Adobe Premiere Pro 中继续编辑的工程**。只需要字幕时，也可以单独导出 SRT / ASS。

本分支基于 **1.1.6**，产品版本见 [product_info.py](product_info.py)。桌面主入口是 `app_main.py`；从旧版升级请先看[入口与数据迁移说明](docs/单一入口迁移.md)。

## 第一次使用

1. 在 Windows 10/11 x64 上完整解压源码 ZIP，双击 **安装并启动.bat**；要自选安装位置，用 **安装到指定目录.bat**。推荐 Python 3.12，首次取得 Python 依赖和所选模型需要联网。以后用 **启动SmartCut.bat** 打开。
2. 首次安装会优先检测环境变量、已保存设置、升级保留的 `bin` 和 PATH；都不可用时，自动下载经过固定字节数与 SHA256 校验的 FFmpeg/ffprobe 构建。需要使用自备版本时，可在 **工具 → 设置… → 输出目录** 选择同时含两者的文件夹并重新检测。
3. 打开 **文件 → 打开素材…**，选择视频，程序会分析或复用已有索引。第一次可先选一段短素材：在中栏点选两张卡片，右栏点「按顺序合并成一条」，即可得到按所选顺序拼接的 MP4。想让模型决定取舍，则设定保留比例后点「模型剪辑（推荐）」。

公开发行物是 source-bootstrap ZIP，**不内置 FFmpeg、ffprobe、媒体 DLL、wheel、模型或虚拟环境**。首次安装需要时会从固定 URL 下载并校验媒体工具，再放入安装目录的 `bin`；不会修改系统 PATH。官网按钮和自定义目录用于手动覆盖或故障恢复。

## 选择你的工作方式

| 我想做什么 | 从哪里开始 | 完成后得到什么 |
| --- | --- | --- |
| 只分析，之后慢慢挑 | 素材拖入队列，保持「全自动出片」关闭，点「开始」 | 含转写、卡片的索引，双击完成的队列条目可查看 |
| 自己决定剪哪些段 | 打开已分析素材或已有索引，点卡片，在右栏调整顺序 | 每段一个文件，或一个合并视频 |
| 自动剪一批录播 | 选模式、保留比例、音轨，勾选「全自动出片」再开始 | 每条素材的成片和任务报告；有可用字幕时附旁挂字幕 |
| 导出字幕 | 打开索引，选「工具 → 导出 SRT 字幕… / 导出 ASS 字幕…」 | 对应**原素材时间**的字幕，可自行选择保存位置 |
| 在 Premiere 接着剪 | 安装 SmartCut 面板，在 Premiere 中读取序列，点「生成可编辑 PR 工程」 | 另存的 `.prproj`，以及成功生成的简繁字幕；完整自动剪辑目前要求序列只引用一个原素材，且没有重叠、多机位、变速或反向片段。继续编辑需要保留原素材 |

[使用指南](docs/使用指南.md)给出完整操作、输出位置和失败后的处理；[功能清单](docs/功能清单.md)按入口列出前提与限制。运行中也可以从主窗口「教程」打开这两份文档。

## 模型与数据

语音转写、媒体解码和导出在本机完成。语言模型可使用所选的本地 4B / 8B / 14B 档，或在「工具 → 设置… → 识别与模型」配置 API。API 模式会把台词、时间轴和结构化证据发送给所选服务；即使使用 API，转写也仍需要本地语音模型。提供方和接口格式见 [API 模型配置](docs/API模型.md)。

使用设置界面保存的 API Key 在本机 `conf/settings.json` 中。请勿提交该文件、素材或包含个人信息的日志。仓库只带 [settings.example.json](conf/settings.example.json) 和基础词库；使用者自行从模组生成的大型词库不随包分发。

## 项目结构

| 职责 | 从这里看 |
| --- | --- |
| 应用启动、窗口和设置 | [app_main.py](app_main.py) → [desktop_app.py](desktop_app.py) → [ui/main.py](ui/main.py)；[ui/settings.py](ui/settings.py) 管设置，[ui/queuepanel.py](ui/queuepanel.py) 管队列面板；根级旧模块名保留兼容导入 |
| 素材分析与复用 | [index.py](index.py)、`asr.py`、[brains/](brains/)、`audio_evidence_cache.py`、`video_frame_cache.py` |
| 自动剪辑和交付 | [autopilot.py](autopilot.py) 接收任务，[workflow_engine.py](workflow_engine.py) 定义阶段依赖，`workflow_editorial.py` 处理分析与剪辑，`workflow_delivery.py` 发布成片与报告 |
| 状态与媒体工具 | [state_store.py](state_store.py) 写配置和索引，[task_memory.py](task_memory.py) 存任务检查点，[media_tools.py](media_tools.py) 解析并验证自定义、升级保留、自动准备或 PATH 中的媒体工具 |
| Premiere、安装和发行 | [pr_bridge/](pr_bridge/)、`sync_server.py`、`setup_windows.ps1`、[make_release.py](make_release.py)、[发行文件清单](build_tools/release-files.json) |
| 用户文档与维护 | [docs/](docs/)、[开发与构建](docs/开发与构建.md)、[贡献指南](CONTRIBUTING.md)、[发布检查清单](RELEASE_CHECKLIST.md) |
| 自动化测试 | [tests/README.md](tests/README.md) 集中维护回归测试，生产模块由应用入口和领域模块调用 |

安装与排查：[安装指南](docs/安装指南.md) · [故障排查](docs/故障排查.md) · [Premiere 插件](docs/Premiere插件.md) · [字幕与工程](docs/字幕与工程.md)。项目记录：[更新记录](CHANGELOG.md) · [v1.1.6 发行说明](RELEASE_NOTES.md) · [开源发布范围](OPEN_SOURCE_DECISIONS.md) · [安全政策](SECURITY.md)。

## 许可证与署名

本项目自有源码使用 [MIT License](LICENSE)。分发时须保留版权与许可证声明；第三方组件遵循各自许可证，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 和 [LICENSES/](LICENSES/)。

Copyright © 2026 瓜子神教大主教、不无聊的子枫哥。软件初版、创意提供：[瓜子神教大主教](https://space.bilibili.com/4445859/dynamic)；后续全功能完善、所有剪辑模型结构提供者：[不无聊的子枫哥](https://space.bilibili.com/263271191)。AI 辅助开发：DeepSeek、OpenAI Codex。完整署名见 [NOTICE.md](NOTICE.md)。
