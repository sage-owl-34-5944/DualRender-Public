# 双机渲染台 v1.3.8 · 本机 AI 接口

## v1.3.8 统一目录

两台电脑各自完整解压到非 C 盘，保留 _gui 和 _cli 两个文件夹。运行「双机渲染台.exe」。首页点「选择总目录」，每台电脑选一次自己的本地文件夹即可。默认优先用 D:\双机渲染台。主副机可以用不同盘符，无需共享文件夹。

| 自动创建的文件夹 | 用途 |
| --- | --- |
| 临时缓存 | 副机工作文件。每张图传回且主机确认保存后删除临时图。模型和便携内核在任务期间复用，暂停、结束、退出参与或更换任务时清理。异常退出后下次参与时清理可识别的残留。 |
| 渲染成果 | 主机保留图片、校验文件和手动合成的视频。点「打开总目录」后进入 渲染成果\DualRender-任务号\frames。 |
| 任务记录 | 主机保存配对信息、任务素材副本、队列和进度。请保留此文件夹。 |

退出主机服务、停止参与再换总目录。切换后原任务和图片留在原目录，选回原目录即可查看。旧版平铺的 jobs 文件夹不会自动导入。已保存的盘不可用时请接回或重新选择，不会回退到 C 盘。

应用在非 C 盘的「双机渲染台数据\用户名」下记住总目录和连接设置，并存放启动临时文件。无需单独设置。清理缓存不会删除渲染成果、任务记录、已有模型或安装的 Blender。

## 任务保存位置

主机从总目录自动确定新任务位置。载入旧预设时忽略其中的 output_root。CLI 入队请省略 --output-root，MCP 入队请省略 output_root。指定与当前总目录冲突的位置会被拒绝。离线工具要求的主机数据目录指总目录下的「任务记录」。

桌面界面使用 `双机渲染台.exe`。命令行和 MCP 共用 `dualrender.exe`，两者均已打包，使用时无需安装 Python。AI 接口不包含启动渲染、参与渲染、运行模板、执行任意命令或更改网卡的操作。

## 一台电脑就能运行

在解压目录打开 PowerShell，或将下列变量改为自己的固定安装路径。

```powershell
$dr = (Resolve-Path '.\dualrender.exe').Path
& $dr --version
& $dr doctor
& $dr rehearse
& $dr inspect-preset 'D:\Projects\example-preset.json'
```

`rehearse` 仅使用本机回环、临时目录和测试文件。两节点的帧耗时是模拟值。它不能证明物理直连速度。预设检查不会运行指定的 Blender、film.py 或命令模板，只检查文件、可选哈希绑定和可静态计算的镜头数据。要检查 .blend 内部贴图，在桌面端点「开工检查」。

## 本机主机操作

启动新版桌面程序，进入「我是主机」，点「启动主机」。只做本机操作时可绑定 127.0.0.1。无需创建、领取或启动任务。旧版 v1.3.0 不提供本机接口。客户端通过本机回环端口连接新版主机，使用当前 Windows 用户保护的临时凭据。多台主机进程同时运行时，追加 `--host 会话编号`，每次重启后重查 hosts。

| PowerShell 命令 | MCP 工具 | 用途 |
|---|---|---|
| `& $dr doctor` | dualrender_doctor | 读取本机磁盘、显卡和驱动 |
| `& $dr rehearse` | dualrender_rehearse | 单机模拟双机的 6 项测试 |
| `& $dr inspect-preset '工程.json'` | dualrender_inspect_preset | 参数 path，建议填绝对路径 |
| `& $dr hosts` | dualrender_hosts | 列举当前 Windows 用户的本机主机 |
| `& $dr status` | dualrender_status | 进度、工作机、显存、排队顺序和预计耗时 |
| `& $dr history` | dualrender_history | 项目名称、完整任务号、顺序及完成数 |
| `& $dr report` | dualrender_report | 返回诊断 JSON。包含副机最新上报的联调记录 |
| `& $dr pause` | dualrender_pause | 暂停新任务派发和自动切换，当前帧可完成 |
| `& $dr move 任务号 up` | dualrender_move | 参数 job 与 direction，暂停队列后把等待任务上移或下移一位，方向为 up 或 down |
| `& $dr schedule smart` | dualrender_schedule | 参数 mode 为 smart 或 fixed，对后续分配生效 |

上表后六个工具均接受可选字符串 host，填写 hosts 返回的会话编号。后三个操作会改变真实主机状态。任务号和主机会话编号用途不同。命令正常返回 JSON 和退出码 0，运行失败返回 1，用法错误返回 2。PowerShell 导出示例如下。

```powershell
& $dr report | Set-Content -Encoding utf8 -LiteralPath '.\主机诊断.json'
```

## 连接 Codex

本机已注册时无需重复添加。其他机器可在固定目录运行以下命令，先检查同名配置。

```powershell
codex mcp get dualrender
# 仅在尚未注册时运行下一行
codex mcp add dualrender -- $dr mcp
```

其他支持 stdio 的客户端可使用下列示例。请按安装位置修改路径。

```json
{"mcpServers":{"dualrender":{"command":"D:/双机互通渲染/versions/1.3.4/dualrender.exe","args":["mcp"]}}}
```

可直接对 AI 说「用 dualrender 检查镜头预设，核对模型版本及总帧数，再做单机演练，不要开始渲染」。若会话中还没有新工具，可重新打开 Codex 并新建对话，或直接用 CLI。

## v1.3.2 新增的三个工具

| MCP 工具 | CLI 命令 | 行为 |
|---|---|---|
| dualrender_latest_preset | latest-preset | 按数字比较同名模型系列的 R 版本号（如 Scene-R1.2.blend），核对镜头绑定。给出 output 才生成新的 preview 预设 |
| dualrender_enqueue_preset | enqueue-preset | 核对预设，冻结快照，加入已暂停的本机队列。position 从 1 开始，0 追加到队尾 |
| dualrender_audit_frames | audit-frames | 只读核对素材、PNG 尺寸、可解码性、SHA-256 和完成记录。可指定任务号，默认检查当前任务 |

在程序目录打开 PowerShell。下面的检查命令不会创建任务或启动渲染。

~~~powershell
$dr = (Resolve-Path '.\dualrender.exe').Path
$p = 'D:\Projects\example-preset.json'
& $dr latest-preset $p
& $dr inspect-preset $p
& $dr hosts
~~~

默认只查模板指向的模型所在目录，镜头按模板配置和预设旁包含 config.json 的直接子文件夹匹配。可用 --directory 指定模型目录，用 --engine 指定镜头目录。添加 --output 新路径.json 生成新预设，原文件不会被覆盖。找不到匹配时返回 matched=false，不自动改写哈希或套用旧镜头。匹配只证明配置声明的模型版本相同。

### 主机暂停入队

在新版主机界面核对 Blender 路径并启动主机。以下命令会创建真实的等待快照并占用磁盘空间，保持暂停。仅使用可信的预设、镜头驱动和命令模板。命令模式下的外部资源仍由模板使用者维护。入队操作可能耗时，遇到超时先查 history，避免重复提交。

~~~powershell
& $dr enqueue-preset $p --project 'Example project' --position 1
& $dr history
& $dr audit-frames --job 任务号
~~~

在 MCP 中向 dualrender_enqueue_preset 提供 path、project、position，可选 host。参数 path 推荐用绝对路径。默认不改主机现有调度模式。只读预检会调用主机配置的 Blender 检查场景，禁用自动脚本，不运行镜头脚本和命令模板。核对脚本和模型版本后再提交快照。入队不会开启队列，仍需在桌面端手动启动。

### 查看可恢复进度

在「任务列表与历史」选中任务后点「检查帧文件」，可以导出 JSON。离线时用 audit-frames --directory 主机数据目录 --job 任务号。directory 应为包含 jobs 的主机数据目录。离线检查时请避开写入中的任务。全量校验会读完已存在的图片，耗时取决于文件大小。

verified 为记录、校验文件与 PNG 一致。recoverable 为图片可读但完成日志或校验文件不全。两项之和为可用数量。missing 表示有完成记录或校验文件但 PNG 缺失。pending 代表尚未完成。corrupt、conflict、unreadable 分别为图片损坏或尺寸异常、校验冲突、临时文件或无法读取。in_flight 是在线检查时已分派的帧。bad_assets 单独列出有问题的快照素材。报告不改账本、不修复、不补渲。

## v1.3.3 项目体检、修复与批量操作

### 一键体检

主机页载入 example-preset.json，点击「项目体检」。体检读取已保存的预设文件，临时修改请先保存并重新载入。体检会检查最新版本、模型绑定、镜头、Blender、未打包图像或链接库、磁盘和队列。检查时只读打开场景并禁用自动脚本，不创建任务或渲染。未启动主机时跳过队列。离线 CLI 使用预设所在盘估算空间，实际工作盘应在主机端复查。

### 修复清单

「任务列表与历史」中选中一个任务，点「检查帧文件」→「预览修复清单」。导出 JSON 可查看完整清单。只有已完成但缺失、PNG 损坏或尺寸错误、校验冲突三类进入清单。未开始、尚未完成、仍在处理、可恢复但记录不全的帧不纳入。快照素材有问题时请先检查素材。需要暂停派发、等候工作机交回在途任务，再次检查。

确认后会复查清单并创建独立的暂停任务，复制原快照并保留原始帧号。新任务占用单独的空间，结果只写入新任务目录。不会替换原帧或自动合并。取消、清单变化或原素材不一致时不入队。清单预览和 AI 工具都不会代替用户点确认。启动队列会先继续当前任务，需要单独处理修复任务时，先暂停并归档未完成的原任务，再恢复所选修复快照。

### 排序与撤销

暂停队列，直接拖动单项等待任务到目标行。按 Ctrl 或 Shift 多选后点「移出队列」，不删除快照和已完成的帧。点「撤销编辑」可逐次还原最近 20 次编辑。撤销历史保存在当前主机会话内，新快照入队、激活其他任务或重启会清空撤销记录，已经保存的顺序仍保留。

### CLI 与 MCP

| 工具 | 参数 | 功能 |
|---|---|---|
| dualrender_project_health | path，host 可选，offline 可选 | 读取已保存的预设和场景，返回体检结果 |
| dualrender_repair_plan | job，host 可选 | 只预览修复范围，最终确认在主机界面 |
| dualrender_batch_queue | edit，jobs，position，host 可选 | move、remove、undo。移动一组时保持原队列相对顺序。position 是移除所选项后第一个插入位置，从 1 开始 |

下列命令只做检查，使用时在软件目录打开 PowerShell。

~~~powershell
$dr = (Resolve-Path '.\dualrender.exe').Path
$p = 'D:\Projects\example-preset.json'
& $dr project-health $p --offline
& $dr history
& $dr repair-plan 任务号
~~~

以下命令会修改等待顺序。用 history 返回的完整编号替换任务号。

~~~powershell
& $dr batch-queue move 任务号甲 任务号乙 --position 1
& $dr batch-queue remove 任务号甲 任务号乙
& $dr batch-queue undo
~~~
