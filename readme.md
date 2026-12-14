# AS2 平台入口

**统一启动**　在项目目录运行 `.\script\start-as2.ps1`，打开[工作台](http://127.0.0.1:8765/)。按 Ctrl+C 停止。启动时不连接设备，不开始采集。仿真和本地回放共用同一套导航，随时可以返回真机控制页。

### 感知采集与数据中心

在[感知采集](http://127.0.0.1:8780/)选择数据源并连接。主画面可切换实时点云、前置相机和机身姿态。前置相机通过 WebRTC 接收。选择可录制话题后点击「开始录制」，完成后点击「结束并保存」。

[数据中心](http://127.0.0.1:8780/?replay=latest#library)统一管理录制数据、地图和仿真记录。单击预览，双击在本模块查看，Esc 逐层返回。Ctrl 或 Shift 多选，F2 重命名，Delete 移入回收站。参考地图只读，预览不保存快照。地图查看支持测量，录包与仿真回放支持逐帧、倍速、循环和区间。回放不会控制设备。

- 在「数据与存储」选择新的空目录。默认写入项目下的 `as2-data`，已有 `sensor-recordings`、`sensor-maps` 和以前的存储目录继续原地读取。切换目录不会搬迁数据。回收站仍占用磁盘，永久删除需要单独确认。
- 支持导入 ROS 2 SQLite 录包（含多分片）、独立 PCD 或 PLY 点云、PGM 或 PNG 配 YAML 地图，以及本站导出的仿真记录。点云可以单独预览，原件导出保留强度、法向量等字段。每个导入包放一项资源。多选可合并导出 ZIP。任务面板显示进度，清理缓存后需要重新导出才能下载。
- 采集按空间分片，每片原始消息最多约 1 GiB，保留至少 1 GiB 空间。回放首次建立时间索引，长录包按时间窗口读取，点云按帧请求。详情见[交互与验收约定](docs/data-center.md)。

本地从录包建图前，按[环境准备](docs/testing.md)安装 PCL。浏览已有三维地图无需编译，旋转、缩放和平移由随网站提供的 Three.js OrbitControls 处理。

### 地图导航

- [实时建图](http://127.0.0.1:8780/?replay=latest#map/live)点击「开始建图」自动连接并在电脑录制点云和雷达 IMU。连接设置默认收起。任务结束或中断时释放本次新增的连接和订阅。已有手动录制同时包含这两路时复用，结束建图后继续录制。仅机身状态、WebRTC 和缺少所需话题的录制需先手动结束。无线链路的缺帧会进入录包。
- [机载录制](http://127.0.0.1:8780/?replay=latest#map/onboard)使用已配置的 as2-edu 有线 SSH 连接和现有机载 record 脚本，默认 30 秒，最长 120 秒。关闭电脑采集后点击「录制并建图」。保持有线连接，等待计时、同步、SHA-256 及 SQLite 校验完成，随后在电脑离线融合。传输失败可在当前任务重试同步。录包的 transfer.json 留存机载编号、哈希、时间间隔和新增滞后。机载原件不自动删除。此路径仍需真机联调。
- 任务状态显示在页面顶部，点击可返回任务。保存地图可选择新地图或基于已有地图另存新版，原图和历史录包保留。版本间不自动合并栅格。采集进程保留约 30 秒速率与时间指标，所有已选流停更至少 4 秒或采集异常退出时在存储目录 diagnostics 写入诊断 JSON，每次连接最多一次，不含原始图像和控制指令。
- [离线建图](http://127.0.0.1:8780/?replay=latest#map/offline)读取本机已完成的 ROS 2 SQLite 录包，不修改原始文件。根据雷达时间戳选择最长的连续片段，间隔超过 550 ms、时间回退或重复时分段。融合帧数的分母是录包内全部雷达帧数。
- [地图查看](http://127.0.0.1:8780/?replay=latest#map)可切换二维栅格和三维点云。两种模式均可选择 5 cm 或 10 cm 分辨率，结束后仅在内存中预览。点「保存地图」才写入当前存储目录的 maps 子目录。导出 ZIP 包含 PGM、YAML、PLY、栅格元数据、雷达位姿和任务信息。重启服务会清除未保存的预览。

当前用于室内局部建图。用雷达 IMU 估计初始竖直方向，缺失时按现有安装方向估计，再用地面点校正。逐帧 ICP 配准，至少三帧观测后标记障碍物或空闲区域。配准误差只反映末帧与局部点云的匹配程度。实时点云时间间隔超过 850 ms 或配准中断时会停止融合，已有足够观测的片段仍可保存。暂未实现运动畸变校正和闭环优化。十万格以内的地图可以在本地选点、设置朝向、预览和导出路径，不向机器狗下发导航指令。

### 仿真实验

进入 [仿真实验](http://127.0.0.1:8765/simulation)，点击「启动仿真」，待 AS2-ROS2 中的 MuJoCo 和 Nav2 完成定位。首次启动没有地图时会先扫描建图。手动和导航共用一个平面底盘，物理实验使用独立实例。

- W/S 前后，A/D 横移，Q/E 或 Z/C 转向。可以组合按键或长按屏幕按钮，松开停止。Esc 暂停。手动指令超过 420 ms 未续发时，底盘会减速停止。
- [自主导航](http://127.0.0.1:8765/simulation#nav)支持地图拖动选朝向、预览路线和放置临时障碍。行进时按 W/S、A/D 或 Q/E 接管，回到自主导航后可从当前位置继续。旧地址 /lab 仍可用。
- 3D 场景的 12 个关节角度由底盘速度、步态和逆运动学计算。碰撞来自平面底盘，足端接触力和腿部动力学不在这套导航模型内。
- 点击「开始录制」才会写入仿真记录，停止后可在数据中心回放。标准录制保存界面收到的状态，完整录制还保留引擎提供的局部和全局路径、点云等数据。异常离开页面时可回放已经写入的片段，未提交的尾帧可能丢失。页面内的「本次回放」只保留最近 1800 帧，刷新即清空，不影响已经写入的记录。


[环境准备与离线验证](docs/testing.md) · [开发进度](docs/development-progress.md) · [ROS 2 离线复现](docs/ros2-offline.md)

[工程实施计划](docs/implementation-plan.md) · [总体架构](docs/teleoperation.md) · [ROS 2 与 MuJoCo 设计](docs/ros2-integration.md)

打开 [工作台](http://127.0.0.1:8765/) 查看数字孪生和最近录制。工作台只读真机控制会话的当前数据，未连接时显示模型预览，不自动连接或保存机身数据。导航中的「感知采集」「地图导航」「数据中心」由 8780 服务提供。

启动前请准备 WebRTC 和 DDS 两个环境。启动器会一起运行本机控制台和数据服务。

# AS2 数据采集中心

已搭建无线 CycloneDDS、Zenoh Bridge 和 WebRTC 只读采集。当前实验室 Windows 环境可执行

```powershell
Set-Location D:\EmbodiedAI\piper_as2
.\script\start-as2-sensors.ps1 -Mode bridge -Source 192.168.1.89 -Robot 192.168.1.96
```

打开 [127.0.0.1:8780](http://127.0.0.1:8780/)。使用 `script/stop-as2-sensors.ps1` 停止。无线段为 AS2 到电脑的 DDS，官方 Zenoh 桥运行在本机。首次安装、IP 或端口变化时请看 [部署与排障](docs/as2-sensors/README.md)。另见 [技术选型](docs/as2-sensors/architecture.md)、[真机测试](docs/as2-sensors/results.md) 和 [话题清单](docs/as2-sensors/topics.csv)。

# 直连机械狗
直接用网线把机械狗接到电脑上
```
ssh unitree@192.168.123.18
```

# 路由器方式连接
```
ssh -b 192.168.123.99 unitree@192.168.123.18
```
“192.168.123.99”是我的有线网口
在 SSH 提示时输入设备密码。

## Windows 有线直连 AS2 EDU

将电脑的有线网卡直接接到 AS2 的 RJ45 开发口，Wi-Fi 可继续联网。在项目目录打开 PowerShell 后运行以下命令。

```powershell
.\script\as2-ssh.ps1
```

该脚本针对机载地址为 `192.168.123.18` 的设备。它使用当前已连接的物理以太网卡，有多张网卡时可通过 `Get-NetAdapter -Physical` 查看编号并指定 `-InterfaceIndex 97`（以实际编号为准）。缺少 `192.168.123.99/24` 时会请求 Windows 管理员权限，临时为直连网卡添加此地址，保留 DHCP，不配置网关。电脑重启或重新插拔网卡后可重新运行。仅检查已配置的连接可用 `.\script\as2-ssh.ps1 -Check`，不会改地址或登录。

首次登录核对主机指纹后，在 SSH 窗口输入机载账号的密码。此开发板已安装 ROS 2 Foxy，登录后可在 Bash 中运行 `source /opt/ros/foxy/setup.bash` 和 `ros2 --help`。用 `exit` 退出会话。

## Windows 键盘控制台

在仓库根目录用 PowerShell 首次安装独立环境。

```powershell
uv venv --python 3.12 .venv-webrtc
uv pip install --python .venv-webrtc/Scripts/python.exe -r requirements-webrtc.txt
```

从仓库根目录启动。可省略 `--ip` 和 `--source`，也可替换为当前设备地址和本机网卡地址。这两个参数只预填表单，不发起连接。

```powershell
.\.venv-webrtc\Scripts\python.exe -X utf8 web\dashboard.py --ip 192.168.1.96 --source 192.168.1.89
```

- <http://127.0.0.1:8765/> 默认进入平台总览。模拟控制位于 [仿真实验](http://127.0.0.1:8765/simulation)。模拟与 WebRTC 使用独立的接口和状态，原 DDS 启动方式仍可单独使用。同一端口只能运行一个服务，必要时用 `--port` 指定其他端口。
- <http://127.0.0.1:8765/real> 输入 IP 或序列号，填写 AES 密钥并连接。连接后默认锁定，只有收到有效的运动状态帧、确认现场条件并显式启用控制后，动作键才可用。需要查找密钥时在本机运行 `.\.venv-webrtc\Scripts\python.exe -X utf8 script\as2-bound-devices.py`，勿分享密钥。
- 真机控制授权属于当前页面和本次 WebRTC 连接。切换窗口或标签页、页面心跳中断达到 1.5 秒、运动反馈（`rt/sportmodestate`）超过 650 毫秒没有更新时，控制台保留授权和档位，取消旧输入并请求停止正在进行的移动。回到原页面且反馈恢复后，重新按键即可操作。其他页面不能续用或抢占授权。累计帧数和 LowState 延迟仅供诊断。单次 GetState 查询不能解锁。短按为定时点动，长按移动需持续续期，松开请求停止。
- 运动帧缺失字段或传感器全零时暂停输入，收到正常帧后保留原授权。切换到其他窗口后，仍可见的页面继续更新状态。手动锁定、关闭或刷新页面、设备明确报错、WebRTC 断开后需要重新启用。若浏览器异常退出，原页面未能释放授权，请先确认机器狗停稳，再断开并重新连接。
- 真机页根据最近 2 秒的运动帧和最近 5 秒的底层帧估算接收频率（Hz），并显示近 60 秒的运动反馈中断次数。运动反馈间隔超过 650 毫秒计一次，持续中断只计一次。暂停或样本不足时频率显示为「—」。
- 真机页默认订阅 `rt/lowstate`（SDK 映射到 `rt/lf/lowstate`）。LowState 收到数据后显示 IMU 姿态和前 12 个关节中带数值角度的数量，超过 3 秒未更新就隐藏旧值。该订阅仅供诊断，不会延长控制权限。
- 无线连接出现两次运动反馈中断，两次恢复间隔小于 60 秒时，控制台暂时退订 LowState，保留运动状态。自最近一次恢复起连续 90 秒未再中断，且控制已锁定、动作空闲，才重新订阅。降载期间视频预览上限为空闲时 10 帧/秒、移动时 5 帧/秒。
- `POST /live/status` 返回的 `timing` 包含近 60 秒中断次数、WebRTC 选定的发送路径和 SCTP 接收端等待补齐的数据块数。每 100 毫秒采样一次，最近中断峰值只统计该次帧间隔内的样本。该数值不能直接换算为丢包率。底层库不提供对应信息时返回空值。
- 在步态模式下停稳后，按 N 坐下。状态显示「坐姿」后，按 M 退出坐姿，恢复普通步态。数字 2 是趴下，和坐下是不同动作。
- 空格只请求停止行走，不起身。Esc 按页面显示的动作执行。停止和退出姿态后保留完整授权，旧按键失效。仅限退出坐姿的单次授权使用后失效。只有 Esc 显示「锁定控制」时才主动锁定。在步态模式下停止行走，坐姿下退出坐姿，机身调节时恢复平衡站立，侧倾、倒立和后腿站立时退出对应姿态。趴下或阻尼时保持原姿态，表演、跳跃、翻滚期间只取消后续输入并锁定。Esc 不能保证中断动作，也不能替代硬件急停。网络中断时指令可能无法送达。真机测试应有现场人员看护、留出空旷区域并准备独立的物理遥控手段。不要同时用其他客户端操作。
- 真机可用 V 或页面上的「行走 / 姿态」切换 WASD。切换前先松开所有方向键，切换后重新按键。姿态模式禁用 Z/C 转向。真机已进入机身姿态或高度控制时，切回行走先请求机身复位，确认后才恢复行走键。
- 行走模式支持键盘和多点触控组合移动。前后（W/S）、横移（A/D）和转向（Z/C）每组可选一个方向。按住 W 和 Z 可边前进边左转，松开 Z 继续前进，松开最后一个键请求停止。斜向平移时两个分量各乘以 1/√2。相反方向同时按下、触控取消或窗口失焦会取消整组输入，松手不会恢复旧动作。
- 真机连接协商时优先选择当前本机网卡地址和目标 IP。某一媒体通道未提供匹配地址时保留它的原始候选，实际路径见 `timing.ice_route`。
- 控制台将组合方向合成一条 Move 指令，发送前重新校验控制权和运动反馈。事件循环拥堵时只保留最新方向，松手后丢弃尚未发送的旧输入。页面中的指令间隔和排队时间在本机 SDK 调用端测量，不能推算真机执行延迟。以 20 Hz 为目标发送，按键每 90 毫秒续期，450 毫秒未续期会停止。机身调节模式下先按 R 恢复平衡站立，再移动。
- 真机动作区「遥控速度」控制下一次移动的前后、横移和转向指令值。精细（默认）为 0.12 m/s、0.08 m/s、0.25 rad/s，标准为 0.30 m/s、0.16 m/s、0.55 rad/s，快速为 0.48 m/s、0.24 m/s、0.85 rad/s。页面将转速换算为度/秒。选择档位不会发出动作，移动中不可改速，锁定控制、断开连接或刷新页面会恢复精细档。9 和 0 仍调用设备的 SpeedLevel，页面数字仅表示指令值。
- 姿态模式下 W/S 控制抬头或低头，A/D 控制机身左右摆。原有 J/L 和 U/O 快捷键也可用。键盘和触控按钮都支持按住渐调，俯仰和左右摆可同时输入。姿态栏可单独选择灵敏度，锁定控制后恢复标准档。精细、标准、灵敏三档每轴首步与后续增量分别为 0.01、0.03、0.04 弧度，目标间隔分别为 70、50、45 毫秒，达到 0.08、0.12、0.16 弧度后保持。面板显示的是每轴目标上限，实际角度和响应时间取决于设备及通信。上一条指令收到回执后才发送下一条，只处理当时仍按住的方向，不补发错过的中间值。松开一键仅将对应轴归零，松开最后一键或按下相反方向时请求 `Euler(0, 0, 0)`，按 R 通过 `BalanceStand` 退出姿态模式。高度和行走不能与姿态组合。控制被锁定或通信中断时会丢弃待发输入，回正结果以实际机身为准。
- 只有当前页面已授权、状态新鲜且姿态与按钮一致时，Esc 才能切换姿态。这台 AS2 在保持坐姿时，运动帧的 `progress` 和 GetState 的 `process_state` 都可能持续为 1。控制台保留原始标记，单独识别坐下过程、稳定坐姿和退出请求。恢复连接后会重新采样。
- 稳定坐姿仅用于确认坐下结果及判断是否可请求退出。模式 23 持续至少 2 秒，最近 1.5 秒内至少有 12 帧覆盖 1 秒、间隔不超过 250 毫秒。要求 IMU 和速度读数有效，陀螺仪有更新，俯仰在 −50° 到 −30° 之间，横滚绝对值不超过 10°，各轴相对首帧变化不超过 1°，各轴速度不超过 0.02 m/s、角速度不超过 0.05 rad/s。这些阈值根据本机静坐采样制定。
- 若坐姿持续上报忙碌，按 M 或页面显示「退出坐姿」时按 Esc 会先查询 GetState。仅当查询在 450 毫秒内返回坐姿空闲，或状态为 23 / SIT / 1 且上述稳定判定仍有效时，才请求一次 `Sit(False)`。姿态、输入授权、停止状态及数据新鲜度会在发送前再次检查。设备接受与实际起身分开判断。仅限退出坐姿的授权不开放行走，查询失败时保留，发出退出请求时失效。
- 移动命令没有执行回执，速度档位也无法从此状态流回读。相机页使用当前真机连接按需取帧，点云页为静态示例，实时点云请用下文的 DDS 服务。
- `timing` 还包含运动帧间隔、WebRTC 事件循环调度延迟及本机单帧转换与 JPEG 编码耗时。前两项的最大值自本次连接起累计。空闲预览上限为 15 帧/秒，动作期间为 10 帧/秒，运动帧间隔达到 300 毫秒或事件循环延迟达到 80 毫秒时降至 5 帧/秒。降帧仅减少本机处理和浏览器传输量。
- 前置相机由本页的「开启视频」或「关闭视频」控制，连接前可切换自动预览。选择仅保存在本标签页，刷新后仍生效。运动反馈延迟时降低预览帧率，视频通道保持可用。画面中断时保留最后一帧并标为「画面停滞」，收到新帧后立即更新。手动关闭或断开真机连接后隐藏画面。所有页面停止请求后，正常播放中的视频通道约 1.2 秒后关闭。

### 真机键盘速查

真机页的主键盘和组合键共覆盖 31 个运动控制接口、6 个基础音频接口及 9 个 WebRTC 语音扩展。悬停可查看方法名。以下按键按表中顺序对应各项功能。

| 按键 | 功能 |
| --- | --- |
| V | 切换行走和姿态模式 |
| W / S / A / D，Z / C | 行走时前进、后退、左移、右移，左转、右转 |
| W / S / A / D | 姿态时抬头、低头、机身左摆、机身右摆 |
| 空格 | 停止行走 |
| Esc | 按当前状态停止行走、退出姿态或仅锁定控制 |
| 1 / 2 / 3 / 4 / 5 | 站起、趴下、平衡站立、恢复站立、阻尼 |
| 6 / 7 / 8，9 / 0 | 普通、跑步、攀爬步态，低速、高速 |
| N / M | 坐下、退出坐姿 |
| Q / E / R | 目标机身高度 34 cm、30 cm，机身复位 |
| J / L，U / O | 抬头低头、机身左右摆 |
| Shift + 1 / 2 / 3 / 4 | 左倾步态、右倾步态、前腿倒立、后腿站立。进入后用相同组合键退出 |
| Shift + 5 / 6 / 7 / 8 | 向前跳、原地上跳、前空翻、后空翻 |
| Shift + 9 / 0 | 设置跌倒自动起身、遥控器摇杆输入 |
| Shift + Q / W / E / R | 拜年、比心、开心、握手 |
| Shift + T / Y / U / I / O | 伸懒腰、俯卧撑、舞蹈一、舞蹈二、查询运动状态 |
| Shift + A / S / D / F | 文字朗读、播放本机音频、播放机载 WAV、停止播放 |
| Shift + G / H / J | 查询音量、设置音量、设置头灯 RGB |
| Shift + K / L，Z / X | 查询和设置语音模式，查询和设置唤醒词 |
| Shift + C / V，B / N | 查询和开关语音识别，查询和开关离线语音指令 |

新增的运动组合键需逐次确认。键盘显示按键只代表控制台有对应接口，设备是否实现取决于当前固件和通信方式。不要在挂载机械臂或其他负载时尝试翻滚、腾空或倒立。特殊姿态期间控制台只允许退出该姿态，不开放行走。停止移动无法保证中断正在执行的动作。

本机播放请先在组合键区选文件（浏览器可解码、最长 30 秒、最大 16 MB），再启用控制。浏览器将其转为 16 kHz 单声道 PCM，首次播放可能需约 9 秒预热。机载播放使用机器狗上的 WAV 绝对路径。音频入队不代表已经外放。语音模式、唤醒词、音量和离线语音指令设置可能在重启后保留。

可在仓库根目录的 `.env` 文件中填写 `UNITREE_ROBOT_IP` 和 `UNITREE_AES_KEY`。密钥以明文保存在本机，Git 已忽略该文件。网页连接时密钥栏留空即可，服务器只对匹配的设备 IP 读取密钥，手填值优先。保存后下次连接生效。

原地抽测会连接真实设备。默认只读取运动状态、IMU 和音量，追加 `--sound` 可播放三声轻提示音。两种方式都不会发运动指令。未配置有效密钥时，本机会弹窗让你选择测试方式。

- `GetState` 超时（3104）时，查看 `ServiceList` 中的 `ai_sport` 状态。0 表示运行，1 表示停止。`CheckMode` 显示 ai 时服务仍可能已停止。工具只读查询，不自动启动或切换服务。
- `fsm_id=0` 表示 PASSIVE。运动模式、姿态角和传感器有效性分别判断。零角度可以有效。若设备时间戳、四元数及加速度同时全零，控制台保留运动模式显示，锁定控制。抽测会分别检查运动状态帧和低频 `lowstate` 的 IMU 数据。

```powershell
.\.venv-webrtc\Scripts\python.exe -X utf8 script\as2-smoke.py
```

离线测试不会连接机械狗。

```powershell
.\.venv-webrtc\Scripts\python.exe -X utf8 -m unittest discover -s tests
node --test tests/dashboard.test.js
```

### AS2 WebRTC 客户端扩展

[扩展包](web/as2_webrtc/) 继承 `unitree-webrtc-sdk==1.3.1`。从仓库根目录运行脚本可按下面的写法复用现有连接。在 `web/` 内运行脚本时改用 `from as2_webrtc import ...`。不会改写虚拟环境或替换第三方模块。

```python
from web.as2_webrtc import SportClient, AsyncSportClient, AudioClient, AsyncAudioClient

def read_state(connection):
    sport = SportClient(connection=connection)
    sport.SetTimeout(2)
    sport.Init()
    return sport.GetState()  # (code, state)

async def read_state_async(connection):
    sport = AsyncSportClient(connection=connection)
    sport.Init()
    return await sport.GetState()
```

对照范围为宇树 [Python SportClient](https://github.com/unitreerobotics/unitree_sdk2_python/blob/814556d15970dd2ecf1c9984e845ca02ab07e206/unitree_sdk2py/as2/sport/sport_client.py)、[C++ SportClient](https://github.com/unitreerobotics/unitree_sdk2/blob/b7fec6020eb93d4c059a6edf19905e12a75a8d3d/include/unitree/robot/as2/sport/sport_client.hpp) 和 [C++ AudioClient](https://github.com/unitreerobotics/unitree_sdk2/blob/b7fec6020eb93d4c059a6edf19905e12a75a8d3d/include/unitree/robot/as2/audio/audio_client.hpp) 的公开业务方法。32 个运动方法和 6 个音频方法的名称、服务和编号见[离线对照测试](tests/test_as2_sdk.py)。保留 WebRTC 调用约定，写操作返回整数码，查询返回二元组，异步客户端的 `Move` 仍为同步入队。

| 服务 | API ID | 扩展或兼容处理 | 真机限制 |
| --- | --- | --- | --- |
| sport | 1009 | `BodyPosition(x, y, z, yaw)` | 仅回执，无法确认位移 |
| sport | 1020 / 1021 | `FrontFlip()` / `BackFlip()` | 组合键逐次确认，WebRTC 支持待验证 |
| sport | 1027 | `Handshake()` 和 `HandShake()` 共用实现 | 沿用原接口 |
| sport | 1040 | `SetAutoRecovery(enabled)` 和 `SetAutoRecover(enabled)` 共用实现 | 避免同步别名重复进入事件循环 |
| voice | 1003 | `PlayStream(app_name, stream_id, pcm_data)` | 仅保留方法登记编号，音频统一走 WebRTC 发送音轨 |

[运动文档](https://legion1581.github.io/unitree_webrtc_sdk/as2/sport/) 把 POSE、FRONT_FLIP 和 BACK_FLIP 列为 API 无法进入的状态。客户端会按 SDK2 协议发出请求并返回实际状态码。注册、离线测试通过或返回 0 均不能证明固件执行了动作。[桥接限制](https://legion1581.github.io/unitree_webrtc_sdk/as2/#not-available-over-webrtc) 还包括低层电机指令、全速状态流和语音识别。voice 1002 在官方头文件中只有编号，没有公开调用方法。

#### 实时音频播放

沿用[宇树 AS2 示例](https://github.com/unitreerobotics/unitree_sdk2/blob/b7fec6020eb93d4c059a6edf19905e12a75a8d3d/example/as2/audio/as2_audio_client_example.cpp)的输入格式，传入 16 kHz 单声道有符号 16 位小端 PCM 字节，不含 WAV 文件头。同一次播放的所有分块使用相同的应用名和流 ID。

```python
audio = AudioClient(connection=connection)
audio.Init()
code = audio.PlayStream("assistant", "reply-1", pcm_chunk)
# 需要打断时再调用 audio.PlayStop("assistant")
```

`AsyncAudioClient` 的 `Init()` 仍同步执行，播放和停止分别用 `await audio.PlayStream(...)` 和 `await audio.PlayStop(...)`。无需选择传输方式。客户端直接复用 [AudioPlayer](https://legion1581.github.io/unitree_webrtc_sdk/go2/media/#audioplayer) 的底层音轨类，将音频转换为 48 kHz 双声道并按 20 ms 帧发送。方法不会发送 voice 1003 请求，也不会保存临时文件。

- 每条连接第一次播放默认先发送 9 秒静音，可在构造客户端时用 `warmup` 调整。首次创建音轨的客户端决定预热时长。缩短预热可能截掉开头，AS2 实际需要的时长待真机确认。
- 返回 `0` 代表已入队。未初始化返回 `3103`，连接或发送音轨不可用返回 `3102`。音频格式错误、另一条流占用或待播放输入超过 30 秒返回 `100`。客户端不会自动重发。
- `PlayStop(app_name)` 丢弃该应用尚未发送的音频，已发出的声音可能短暂延续。省略应用名会停止当前流。没有活动流时沿用 SDK 的原生停止接口。重连使用新音轨，旧队列不会补播。

## Windows 局域网 WebRTC 只读连接

启动或重启服务只需运行下面的命令。已有服务时无需重复启动。

```powershell
.\.venv-webrtc\Scripts\python.exe -X utf8 web\webrtc_server.py
```

打开 <http://127.0.0.1:8770/>。服务仅监听本机，使用第三方 [Unitree WebRTC SDK](https://legion1581.github.io/unitree_webrtc_sdk/as2/) 的 LocalSTA 模式。此入口不转发机械狗动作，也不启动 DDS。

1. 确认电脑和 AS2 在同一局域网，输入机器人在路由器上的 IPv4 地址或机身序列号，点击「检测地址」。此操作只检测信令响应，不验证身份。上面的 SSH 地址是否提供 WebRTC 需另行确认。
   用序列号查找时，可指定电脑连接该路由器的网卡 IPv4，避免组播请求发往虚拟网卡。留空时 SDK 使用默认路由。启动前也可通过进程环境变量 `UNITREE_SERIAL_NUMBER` 和 `UNITREE_DISCOVERY_IP` 预填这两项。
2. 按[密钥说明](https://legion1581.github.io/unitree_webrtc_sdk/getting-started/#the-aes-key)准备该设备的 32 位十六进制 AES 密钥。可在页面展开「如何找到设备地址和密钥」查看本机命令。获取密钥需要已绑定该设备的宇树账号，SSH 密码不能用于此步骤。请勿分享命令输出。
3. 填入密钥后点击「连接 AS2」，点击「刷新状态」读取当前姿态，或单独获取前置相机快照。使用完毕点击「断开连接」。关掉网页不会自动终止后台服务或断开设备。

## AS2 实时点云网页（macOS）

在项目根目录安装依赖。需要 Mac 上已有 `uv`、CMake、Git 和 C 编译工具链。脚本把 Cyclone DDS 及下载缓存放在项目的 `.cache/`，由 uv 把 Python 依赖安装到项目的 `.venv/`。

```bash
./script/setup-pointcloud.sh
```

用网线连接 AS2，通过 `route -n get 192.168.123.18` 查看实际有线网口。当前 Mac 使用 `en8`。

```bash
UV_CACHE_DIR="$PWD/.cache/uv" uv run --locked --no-sync python script/as2-pointcloud.py \
  --interface en8 --peer 192.168.123.161:60361
```

打开 <http://127.0.0.1:8765>，在「机械狗测试」右侧点击「机械狗点云测试」。拖动旋转，滚轮缩放。点云通过 DDS 读取，网页与数据接口只监听 Mac 的回环地址。按 `Ctrl+C` 结束。

首页的动作控制沿用机载控制服务，需要通过 SSH 将 Mac 的 `127.0.0.1:8766` 转发到机载电脑的 `127.0.0.1:8766`。点云可独立于控制隧道使用。

「机械狗相机测试」显示前置相机实时画面。使用机载 SDK 的 Python 在机载电脑启动只读相机服务，将 Mac 的 `127.0.0.1:8767` 通过 SSH 转发到机载电脑的 `127.0.0.1:8767`。

```bash
python3 web/server.py --camera-only --interface eth0
```

默认订阅 `rt/utlidar/cloud_livox_mid360`。这台 AS2 的 ROS 2 对应话题为 `/utlidar/cloud_livox_mid360`、类型为 `sensor_msgs/msg/PointCloud2`。真机收到的坐标系名称为 `hesai_lidar`。页面显示点数、坐标系和接收帧号。断流超过 2 秒时清除旧点云并提示。

如果地址或话题有变化，可以扫描当前 DDS 发布者，再用 `--topic` 指定完整 DDS 话题。`--domain` 指定 DDS 域，`--port` 指定本地网页端口。

```bash
UV_CACHE_DIR="$PWD/.cache/uv" uv run --locked --no-sync python script/as2-pointcloud.py --interface en8 --list-topics
```

### 重新查询雷达发现地址

`192.168.123.161:60361` 是本次联调查到的运行期 DDS 地址，雷达服务或整机重启后，UDP 端口可能变化。若网页一直显示「等待点云」，先用上面的命令尝试普通发现。若仍未显示点云话题，通过本项目现有方式登录 `192.168.123.18`，在 SSH 会话中执行：

```bash
source /opt/ros/foxy/setup.bash
source ~/unitree_ros2/cyclonedds_ws/install/setup.bash
RMW_IMPLEMENTATION=rmw_cyclonedds_cpp \
CYCLONEDDS_URI='<CycloneDDS><Domain><Tracing><Verbosity>finest</Verbosity><OutputFile>stderr</OutputFile></Tracing></Domain></CycloneDDS>' \
timeout 8 ros2 topic list --no-daemon -t 2>&1 | grep -m1 'SPDP ST0.*"lidar_driver"'
```

找到日志中 `meta` 后的单播地址，例如 `udp/192.168.123.161:60361@3`。取其中的 `192.168.123.161:60361` 替换 Mac 启动命令里的 `--peer` 值。该查询仅用于发现地址，网页点云由 Mac 直接通过 DDS 接收。
