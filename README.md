# DualRender · 双机渲染台

**在 Windows 局域网内协同渲染 Blender 动画。**

把闲置的电脑变成渲染节点。主机统一管理工程、任务和成品，各计算机分别渲染不同帧，自动回传并校验图片。使用可信局域网或直连网线，不依赖云服务或共享磁盘。

[English](https://github.com/sage-owl-34-5944/DualRender-Public/tree/main#readme) · [全部版本](https://github.com/sage-owl-34-5944/DualRender-Public/releases) · [更新日志](CHANGELOG.md) · [MIT 许可证](LICENSE)

## 下载

| 渠道 | 版本 | Windows x64 |
| --- | --- | --- |
| 正式版 | [v1.5.0](https://github.com/sage-owl-34-5944/DualRender-Public/releases/tag/v1.5.0) | [中文版](https://github.com/sage-owl-34-5944/DualRender-Public/releases/download/v1.5.0/DualRender-v1.5.0-Chinese-Public-Windows.zip) · [English](https://github.com/sage-owl-34-5944/DualRender-Public/releases/download/v1.5.0/DualRender-v1.5.0-English-Public-Windows.zip) |
| 测试版 | [v1.8.0](https://github.com/sage-owl-34-5944/DualRender-Public/releases/tag/v1.8.0) | [中文版](https://github.com/sage-owl-34-5944/DualRender-Public/releases/download/v1.8.0/DualRender-v1.8.0-Chinese-Public-Windows.zip) · [English](https://github.com/sage-owl-34-5944/DualRender-Public/releases/download/v1.8.0/DualRender-v1.8.0-English-Public-Windows.zip) |

测试版 v1.8.0 可找回原工作目录。点击 **启动主机 → 检查进度（F5）→ 继续** 即可续渲。双机请使用同版本副机，自定义脚本需完整客户端。请解压到独立目录。自动更新仅检查正式版。

## 核心功能

- **多机逐帧渲染**：主机管理队列，电脑分别领取不同帧，统一收集并校验成品。
- **副机部署**：副机通过局域网下载独立 Worker，按需从主机获取匹配的 Blender 组件。
- **中断恢复**：内置逐帧模式支持 Blender 常驻、缓存复用、当前帧后暂停、断网后的未确认成品恢复。
- **工程向导**：读取工程时间轴、镜头切换、渲染设置及资源检查，先试一帧再开始正式渲染。
- **专业控制**：任务历史、失败重试、网络诊断、完整客户端的自定义镜头脚本、CLI 和 MCP。

## 开始渲染

1. 主机完整解压 Windows ZIP，运行 **双机渲染台.exe**。
2. 连接可信局域网或直连网线，选择工作目录，导入 .blend 工程并启动主机。
3. 副机下载并运行 Worker，核对配对码、确认连接，从主机准备 Blender，再点击接单。
4. 试渲染一帧，确认主机收到正确画面，然后正式开始。

v1.5.0 正式版使用网卡选择和临时下载链接；v1.5.1 测试版增加自动有线网卡检测、短地址及六位下载码。 v1.6.0 测试版保留这些功能并增加审片工作台。

[完整使用指南](docs/Quickstart.md) · [组网说明](docs/组网说明.md) · [MCP 与 CLI](docs/MCP与CLI.md) · [架构与协议](docs/架构与协议.md)

## 近期更新

| 版本 | 更新内容 |
| --- | --- |
| [v1.8.0 测试版](https://github.com/sage-owl-34-5944/DualRender-Public/releases/tag/v1.8.0) | 工作目录恢复、F5 核验、异步回传、本机直接交图、逐帧校验 FFV1 母版。 |
| [v1.6.0 测试版](https://github.com/sage-owl-34-5944/DualRender-Public/releases/tag/v1.6.0) | 专业工作台、真实画面播放、A/B、双时间轴、实际采样和传输进度。 |
| [v1.5.1 测试版](https://github.com/sage-owl-34-5944/DualRender-Public/releases/tag/v1.5.1) | 自动检测有线网卡、简短浏览器地址、六位一次性下载码、已信任副机重连。 |
| [v1.5.0 正式版](https://github.com/sage-owl-34-5944/DualRender-Public/releases/tag/v1.5.0) | 工程向导、独立 Worker 下载、试帧、非强制更新、缓存/回传恢复、修复 Windows CI。 |
| [v1.4.0](https://github.com/sage-owl-34-5944/DualRender-Public/releases/tag/v1.4.0) | 中英文便携版、内置逐帧模式 Blender 常驻后台。 |

中英文版均有 Windows 自动测试。实体双机直连、真实拔线及不同 GPU 配合仍需实机确认，参见 [验收清单](docs/Acceptance.md)。不宣称未经实测的加速倍率。

## 运行条件

Windows x64 · 主机装有 Blender · 两台电脑有可写的非 C 盘工作目录 · 可信局域网。新副机无需预装 Blender。软件按帧分配任务，不是把一张图片拆成两块交给两张显卡。

[构建与详细说明](docs/Quickstart.md) · [反馈问题](https://github.com/sage-owl-34-5944/DualRender-Public/issues)
