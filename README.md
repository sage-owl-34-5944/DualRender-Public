# 双机渲染台（DualRender）

## v1.4.0 Blender 常驻后台（2026-12-30）

- 主、副机均可勾选「常驻 Blender」（默认开启），同一任务、相同模型和渲染配置的兼容批次复用 Blender 进程及场景缓存，避免每批重复加载。
- 常驻模式适用于内置通用帧渲染驱动；自定义镜头脚本和命令模板使用独立批次进程。画质、采样与原始模型不变。
- 逐帧校验、回传与断点恢复仍沿用原逻辑；进程异常时保留确认帧并交回剩余帧。暂停、切换任务、停止参与、长时间空闲会释放资源。单卡 NVIDIA 显存可读且连续达到增长阈值时，下批重载。
- 可以关闭常驻，下一批生效。剩余时间估算按近期典型帧耗时，不能保证固定速度。
- 两台电脑都应正常退出旧版本，再完整解压新版，保留 `_gui` 和 `_cli`。主机沿用原总目录，先确认原任务与已完成帧数，再开始/继续；不要归档旧任务、重新载入预设或重新检查并准备。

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

## 单机和 AI 接口

在首页点「单机模拟双机 · 不渲染」即可测试 6 个环节。两端均在本机临时运行，用完自动清理。正式主机数据不会参与演练。

图形界面用 双机渲染台.exe，命令行和 MCP 用 dualrender.exe。两个文件均在压缩包中。AI 接口详见《MCP与CLI.md》。只检查本机时可直接用 dualrender.exe rehearse。要让 AI 查看正式队列，需先在新版桌面端启动主机，无需参与渲染。


**Windows 10/11 · 离线双机渲染队列 · 一根网线直连 · 免共享盘 · 免安装便携目录**

用一根网线把两台 Windows 电脑直接连起来，把一段 Blender 动画按帧拆给两台机器同时渲染：主机冻结项目快照并统一记账，副机只领取自己的那一批帧、自动下载同版本便携 Blender 内核、用完即回传 PNG。不需要路由器、不需要共享盘、不需要互联网、不需要装 Blender 插件；副机只以 `blender -b` 后台进程调用本机显卡 / CPU / 内存来算图。

> 当前版本 v1.4.0，主副机请同步更新；公开版不宣称真实双机加速比。

---

## 它解决什么问题

| 常见痛点 | 双机渲染台的做法 |
|---|---|
| 两台电脑没有路由器 / 交换机，或者不想折腾 IP、防火墙 | 自带 PowerShell 组网脚本：只改选中的物理网口，自动设静态 IP、在主机放行一条“仅对端 IP 可访问指定端口”的入站规则，一键恢复原状 |
| 渲染农场要共享盘、要 NAS、要装服务端 | 主机按任务冻结只读快照（`model.blend` + 驱动文件），按 SHA-256 直传副机；结果逐帧 PNG 回传 |
| 副机再装一份 Blender、插件、Python | 同一份便携软件包；副机首次领取任务时自动下载主机打包的便携 Blender 内核（约 418 MB，只下一次） |
| 断电、拔线、蓝屏后进度混乱、重复计帧 | 主机是唯一账本：每帧带 120 秒租约，心跳续期；失联自动回收重派，旧租约上传被拒（HTTP 409） |
| 换台电脑 / 换目录 / 重开软件配置全丢 | 设置持久化到 `<应用数据目录>\workspace-settings.json`；已有任务重启后从快照 + 追加日志恢复并保持暂停 |
| 任务跑到一半卡死、界面无响应 | 启动时用校验索引跳过未改动的已完成帧（不再重读 70 GB PNG）；首次升级只全量校验一次并有进度提示 |

---

## 三种渲染接入方式

| 类型 | 适用场景 | 驱动 |
|---|---|---|
| **通用帧渲染** | 任意 `.blend` 动画，按帧范围分发渲染 | 内置 `generic_render.py`：探测分辨率 / 帧率 / 帧范围，自动启用 GPU（OptiX → CUDA → HIP → oneAPI，失败退 CPU） |
| **命令模板** | 想自己写命令行（Blender CLI、其它工具、后处理脚本） | 用户填模板，占位符 `{blender} {blend} {frame} {fid} {out} {outdir} {stem}`，每帧一条命令 |
| **镜头驱动（film.py）** | 自定义运镜 / 分镜（`shots.json` + `film.py` + `config.json`），如“一镜到底”片头 | 原 `film.py` 协议：`todo = [镜号, 镜内帧号, 该镜总帧数]`；仓库 `examples/shot-driver/` 提供可跑通的示例 |

三种方式共用同一套快照同步、租约队列、PNG 校验、失败重试、速率 / ETA、归档与 FFmpeg 合成。

---

## 联调、队列与设备

- 两端应使用同一版本。配对后在副机点「双机联调」。程序主动截断一条专用测试连接，重新核对主机和授权，下载 4 MiB 随机数据，临时落盘后回传并核对 SHA-256。只测试应用层连接，不会拔线、改动网卡或领取任务。显示的 MiB/s 是短文件实测，包含请求开销。
- 主机填好一个项目后点「加入队列」，命名并确认冻结快照。不同项目可分别加载预设并重复添加。「任务列表与历史」支持上移、下移、移出队列、恢复历史及打开结果目录。移出只改变顺序表，磁盘上的快照保留在历史中。
- 「开始 / 继续」只启动当前任务。「启动队列」先继续当前任务，再按列表顺序切换。只有点过参与的电脑会领取帧。调整队列前先暂停。要切换未完成的工程，等在途批次交回后先归档当前任务。
- 关闭重开后任务暂停。用原来的主机数据目录启动即可恢复顺序和进度。恢复历史会重新检查素材、帧文件和空间。列表中的完成数来自记录，恢复时以实际校验结果为准。素材损坏或空间不足会阻止切换，反复失败的帧需要在「失败帧详情」检查后重试。
- 「设备与诊断」查看显卡、驱动、显存和每台电脑的平均帧耗时。参与期间约每 10 秒采样，节点表通过心跳更新。NVIDIA 能读取时显示已用和总显存，其他设备尝试读取容量，未知显示未读到。多显卡信息表示机器硬件，不证明 Blender 使用了某张显卡。
- 节点剩余时间按最近最多 8 帧估算当前批次，项目剩余时间看整体吞吐量。无样本时不预测。点「导出诊断报告」本地保存 JSON，包含本机、节点、任务统计及本次联调结果，不导出原始日志、项目路径、命令模板或配对码。主机和发起测试的副机均可导出联调结果。

## 多台副机、二次渲染与运镜路线

- **副机不止一个**：队列天然支持任意 N 个 Worker 同时领互不重叠的批次（单节点同一时间只持一个租约、全局唯一账本、旧租约上传 409）。一根网线直连只适合两台；**3 台及以上接交换机 / 集线器**时每台运行 `多机一键组网.cmd`（`-Multi`）：先运行的自动成为主机 `192.168.x.1` 并放行整个 `/24` 的 TCP 端口，其余电脑依次拿到 `.2–.20` 的空闲地址并自动连上主机，每台副机填同一个配对码即可。已有局域网则直接把主机绑定局域网 IP。界面节点表按台列出：在线 / 离线、当前领到的帧号区间、完成数、均耗时、实时状态（如 `渲染中 5/12 帧 · 本批约剩 3.2 分`）。
- **重渲已完成的帧**：任务完成后点「重渲帧…」→ 输入帧号（如 `1-5,9`）或勾选“全部已完成帧”→ 旧 PNG 与 `.sha256` 自动归档到 `jobs\<任务号>\history\`，这些帧回到待分配 → 点「开始 / 继续」只重算这些帧，其余帧不动。
- **二次渲染（换规格）**：点「二次渲染…」用当前或最近归档任务的**冻结快照**新建任务：镜头驱动可换 `preview / draft / final`，通用帧渲染可换设备 / 采样覆盖 / 分辨率比例，命令模板沿用原模板；镜头模式留空按原镜头和时间段转换，其他模式沿用原帧号，也可填新范围。draft 验收后直接基于同一模型快照出 final，画面口径一致。
- **运镜路线 & 任务详情**：点「任务详情 / 运镜路线」查看任务概览；镜头驱动任务列出逐镜进度表（镜号、名称、秒数、帧数、完成 / 在跑 / 失败、焦距、光照），选中任一镜头在下方画布显示俯视运镜路线：青色实线 = 相机位置轨迹（有 `path` 控制点时按 film.py 同款三次贝塞尔 + 缓动采样 61 点），橙色虚线 = 注视目标轨迹（`look`），灰虚线 = 起点 / 中点 / 终点处的视线方向，并标注相机与注视目标的起止点。非镜头驱动任务该对话框显示说明文字，不画路线。

---

## 快速开始（网线直连与已有局域网）

**连网线**：用网线直接连接两台电脑的网口。若主机原来靠网线连路由器上网，先切 Wi-Fi。

1. 每次启动先看本机自检。管理项目的电脑点「我是主机」，协助计算的电脑点「我是副机」。
2. 已在同一路由器或交换机且地址互通时跳过组网。网线直连时先在主机点「一键组网」，再到副机操作。程序按当前标签页配置角色，管理员窗口确认后才更改网络。
3. 主机核对物理网卡地址并点「启动主机」。副机自动查找，只有一个候选时弹出配对邀请，多台候选时先在列表选中再点「双机确认配对」。核对两端六位数字一致后，在主机点「是」。两端都要同意。
4. 重启后再次选择副机，程序会尝试重连已记住的主机。副机只查看进度，点「参与渲染」才领取任务。已启动的主机可点「主机也参与」。主机须另点「开始 / 继续」才派发新任务。
5. 局域网如限制组播，可手填主机地址并点「连接诊断」或「双机确认配对」。原先的八位配对码仍可手动使用。使用受信任的局域网，任务和素材仍通过 HTTP 传输。

> 没有网线也可以：两台在同一路由器局域网内，主机把绑定地址选为局域网 IP 即可；同一台电脑测试就保持 `127.0.0.1` + 点「主机也参与」。

详细操作见 [docs/使用说明.md](docs/使用说明.md)；命令模板写法见 [docs/通用渲染与命令模板.md](docs/通用渲染与命令模板.md)；组网脚本细节见 [docs/组网说明.md](docs/组网说明.md)；协议与内部结构见 [docs/架构与协议.md](docs/架构与协议.md)。

---

## 界面速览

- **顶部直连条**：`直连网络：未配置` / `直连网络：主机 192.168.x.1（网卡）→ 对端 192.168.x.2 · 端口 8765 · 退出时会提示恢复`；右侧「一键组网」「恢复网络」按钮（脚本内置在 EXE 里，弹管理员窗口交互完成后自动回填绑定 IP / 副机地址）。
- **主机管理**：数据目录、绑定地址/端口、启动主机、复制配对信息；任务类型、模型、内核、脚本目录、帧号范围/批大小、选项；创建快照 / 开始 / 暂停 / 主机也参与 / 重试失败帧 / 重渲帧… / 二次渲染… / 任务详情 / 运镜路线 / 失败帧详情 / 归档当前任务 / 打包便携内核 / 打开结果目录 / 合成视频。
- **状态栏**：模式、任务标题、完成/总数与百分比、待分配、在跑、失败、实时速率（帧/分）、预计剩余时间。
- **节点表**：每台电脑在线/离线、当前领到的帧号区间、已完成数、平均每帧耗时、工作状态（如 `渲染中 5/12 帧 · 本批约剩 3.2 分`）。
- **日志**：时间戳滚动日志；副机断线时状态栏提示“与主机断开，正在重连…（最后成功 HH:MM:SS）”，恢复后自动续上。

## 目录结构

```
dualrender/            核心与界面（core.py 调度核心，gui.py Tkinter 界面）
run_app.py             源码运行入口
双机渲染台.spec         PyInstaller 打包配置
scripts/               DirectLink.ps1 与 5 个 cmd 入口（一键组网 / 指定主机 / 指定副机 / 恢复）
examples/shot-driver/  film.py + shots.json + config.json 镜头驱动示例
examples/command-templates.md  命令模板实例
tests/                 test_core.py（unittest）与 gui_smoke.py
docs/                  使用说明、通用渲染与命令模板、组网说明、架构与协议
```

## 常见问题

- **一键组网说没有网卡**：确认网线两端插牢、对端网卡灯亮；脚本只列“已连接（Up）的物理以太网卡”，不选 Wi-Fi/USB 共享/虚拟网卡。
- **副机连接被拒 / 超时**：主机启动时绑定的必须是 `192.168.x.1` 而不是 `127.0.0.1`；副机地址是 `http://192.168.x.1:8765`；先点「检查连接」看配对码是否有效。
- **换角色**：任一台先运行 `恢复原网络设置.cmd`，再重新运行对应入口。
- **USB 网卡拔掉了恢复失败**：保留直连备份，重新插回原网卡后重试恢复。
- **任务失败帧**：主机点「失败帧详情」查看帧 id / 位置 / 尝试次数，可单帧重试或全部重试；常见原因是显存不足、外部贴图未打包、命令模板输出路径不对。
- **想换新任务但旧任务没跑完**：先「暂停派发」，再「归档当前任务」（旧帧仍保留在 `jobs\<任务号>\frames`），随后即可创建新任务。
- **3 台以上怎么连**：接交换机/集线器，每台运行 `多机一键组网.cmd`；或已有局域网时主机绑定局域网 IP、副机各自填 `http://<主机IP>:8765` 与同一配对码。
- **重渲某几帧 / draft 后出 final**：`重渲帧…` 重算当前任务里的指定帧；`二次渲染…` 基于同一冻结快照建新规格任务（draft → final），原任务结果保留。
- **想看运镜怎么走**：打开「任务详情 / 运镜路线」，在镜头表里点某个镜头。
- **关程序时网络会自动恢复吗**：会问你。关窗口时若本机仍是直连配置，弹「恢复并退出 / 不恢复直接退出 / 取消」；选恢复会先等本机工作机结束当前帧、再撤销 IP 与防火墙规则后退出；没恢复就退出的（或崩溃/被强杀），下次启动弹窗提醒并可直接恢复。

## 安全边界

- 仅面向可信局域网 / 直连网线：HTTP 明文 + 8 位配对码（`hmac.compare_digest` 常量时间比较），不是公网安全方案，不要做端口转发。
- 主机只绑定指定私有 IPv4 或 `127.0.0.1`；组网脚本的防火墙规则限定 `LocalAddress` / `RemoteAddress` / `LocalPort` / 网卡别名。
- 副机下载资产后逐一校验大小与 SHA-256；回传 PNG 逐张校验 SHA-256、PNG 完整性、分辨率（命令模板未定期望分辨率时接受任意尺寸合法 PNG）。
- 渲染进程以 `--factory-startup --disable-autoexec` 启动，不执行 `.blend` 里的自动脚本；仅运行任务快照中的驱动脚本。

## 开发与测试

```bat
python -m unittest discover -s tests -v

:: 真实 Blender 测试：设置 DR_BLENDER 或让 D:\blender\blender.exe 存在即自动执行
set DR_BLENDER=D:\blender\blender.exe
python -m unittest discover -s tests -v

:: 界面冒烟 + 端到端（需要带 tkinter 的 Python，如 py -3.12）
py -3.12 tests\gui_smoke.py
py -3.12 tests\gui_e2e.py        :: 启动主机→快照→渲染→重渲单帧→二次渲染→归档→详情
py -3.12 tests\gui_e2e_shot.py   :: 真实 Blender 镜头驱动→任务详情/运镜路线画布
py -3.12 tests\gui_link_flow.py  :: 一键组网/恢复结果回填、退出三选一、未恢复提醒（不真改网卡）

:: 打包 EXE（输出 dist\双机渲染台.exe）
scripts\build.bat
```

环境：Windows 10/11 x64，Python 3.12（带 tkinter），源码环境运行 py -3.12 -m pip install -r requirements-dev.txt。成品不需要安装 Python。

## 更新记录

见 [CHANGELOG.md](CHANGELOG.md)。v1.1.0 相对 v1.0 的主要变化：三种驱动、组网脚本重写、校验索引、追加日志持久化、失败帧详情 / 单帧重试、速率与 ETA、归档任务、短配对码与粘贴配对、设置持久化、断线提示与自动重连。

## English Summary

**DualRender (双机渲染台)** is a zero-install Windows 10/11 app that turns two PCs connected by a single Ethernet cable into a two-node Blender render queue — no router, no shared drive, no internet, no Blender add-on.

- **Host** owns the only authoritative ledger and freezes a read-only job snapshot (`model.blend` + driver files). **Workers** claim small frame batches with 120-second leases (heartbeats renew; expired leases are requeued and stale uploads get HTTP 409, so no frame is counted twice), sync assets by SHA-256, download the host's portable Blender runtime on first use (~418 MB once), render with a background `blender -b` process on their own GPU/CPU, and upload PNGs that are verified (SHA-256 + PNG + resolution) before being marked done.
- **Three drivers**: generic `.blend` frame rendering (probes resolution/fps/range, picks OptiX→CUDA→HIP→oneAPI→CPU), user-defined command templates (`{blender} {blend} {frame} {fid} {out} {outdir} {stem}`), and a `film.py` + `shots.json` shot driver (example included).
- **One-click cable networking**: a PowerShell script configures only the chosen physical NIC (static IP from 192.168.50–52/24, DAD-based host/worker auto-detection, a host firewall rule scoped to the peer IP and TCP port) and restores everything afterwards, including a fallback when the USB NIC is gone. The script is embedded in the EXE: the app shows a top bar with `一键组网` / `恢复网络` buttons, auto-fills the bind IP (host) or host URL (worker) from the script result, asks on exit whether to restore the network (restore-and-exit / exit without restoring / cancel), waits for the local worker to finish its current frame before restoring, and reminds you with a restore prompt on the next launch if a previous session was left un-restored.
- **Robustness**: append-only journal instead of rewriting full state on every heartbeat; verification index skips re-hashing unchanged frames on restart; failed-frame details with per-frame retry; job archive; live rate/ETA; persisted settings; worker disconnect indicator; pairing via 8-character code (`XXXX-XXXX`, case/dash-insensitive) with one-click paste from clipboard.
- **Many workers, re-renders and camera routes**: any number of workers can claim disjoint leased batches (multi-machine `-Multi` setup via a switch assigns `.2–.20` and scopes the host firewall rule to the `/24`); finished frames can be requeued individually for re-rendering (old PNGs archived under `jobs/<id>/history/`); a new job can be created from any frozen snapshot (e.g. draft → final) with the same or a new frame range; a job-detail dialog shows per-shot progress and draws the top-down camera / look-at route of each shot (61-sample cubic Bézier with the same easing as `film.py`).
- **License**: MIT. Copyright (c) 2026 瑦屿岄. Code: Python 3.12 + Tkinter + Pillow + zeroconf + pywin32; packaged as a portable directory with PyInstaller. Tests: `python -m unittest discover -s tests -v` (adds real Blender tests when `DR_BLENDER` or `D:\blender\blender.exe` is available).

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

## 源码构建与测试

请在可写的非 C 盘解压源码，在 Python 3.12 中安装 requirements-dev.txt 后运行 scripts/build.bat。脚本将测试临时目录设置为源码所在盘，使用独立测试任务；需要 Blender 的测试在未提供 Blender 时跳过。无需真实渲染项目数据。
