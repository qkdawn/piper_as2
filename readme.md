# AS2 平台入口

**本机离线演示**　环境已准备时运行 `.\.venv-webrtc\Scripts\python.exe -B -X utf8 script/offline-demo.py`，打开[工作台](http://127.0.0.1:8765/lab)。停止时在同一命令后加 `--stop`。已启动离线服务时无需再运行下方的常规服务。

[演示步骤、测试报告与提交清单](docs/offline-test-report.md) · [开发进度](docs/development-progress.md) · [ROS 2 离线复现](docs/ros2-offline.md) · [下一轮提示词](docs/codex-continue.md)

[工程实施计划](docs/implementation-plan.md) · [总体架构](docs/teleoperation.md) · [ROS 2 与 MuJoCo 设计](docs/ros2-integration.md)

打开 [平台总览](http://127.0.0.1:8765/) 查看数字孪生、机身快照和最近录制。导航中的「实时采集」「本地回放」由 8780 服务提供。总览显示本地历史快照，切换快照不会控制设备。

完成下文两个环境的安装后，在项目目录的两个 PowerShell 窗口分别运行以下命令，启动时均不连接真机。

```powershell
.\.venv-webrtc\Scripts\python.exe -X utf8 web\dashboard.py
```

```powershell
.\script\start-as2-sensors.ps1 -Mode idle
```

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

- <http://127.0.0.1:8765/> 默认进入平台总览。模拟控制位于 [模拟控制](http://127.0.0.1:8765/simulation)。模拟与 WebRTC 使用独立的接口和状态，原 DDS 启动方式仍可单独使用。同一端口只能运行一个服务，必要时用 `--port` 指定其他端口。
- <http://127.0.0.1:8765/real> 输入 IP 或序列号，填写 AES 密钥并连接。连接后默认锁定，只有收到有效的运动状态帧、确认现场条件并显式启用控制后，动作键才可用。需要查找密钥时在本机运行 `.\.venv-webrtc\Scripts\python.exe -X utf8 script\as2-bound-devices.py`，勿分享密钥。
- 运动状态取自 `rt/sportmodestate`。页面显示运动模式和有效的 IMU 姿态角。超过 0.5 秒收不到有效状态帧会锁定控制。单次 GetState 查询只用于诊断，不能解锁。窗口失焦、页面切换后需要重新启用，网页与服务通信中断时控制权限最多保留 1.5 秒。短按为定时点动，长按移动需持续续期，松开请求停止。
- 真机页持续订阅 `rt/lowstate`（SDK 映射到 `rt/lf/lowstate`），分开统计两路收帧数。LowState 收到数据后显示 IMU 姿态和前 12 个关节中带数值角度的数量，超过 3 秒未更新就隐藏旧值。该订阅仅供诊断，不会延长控制权限。
- Esc 调用 StopMove 并锁定控制。它只请求停止行走，不能保证中断姿态动作，也不等同于硬件急停。网络中断时指令可能无法送达。真机测试应有现场人员看护、留出空旷区域并准备独立的物理遥控手段。不要同时用其他客户端操作。
- T / F / G / H 分别请求机身前、左、后、右平移。真机页需在启用控制前勾选「机身平移（实验性）」，锁定后重新勾选。四键只调用 `BodyPosition`，不会自动重试或转为行走。返回 3203 后本次连接禁用平移，回执超时会锁定控制。
- 移动命令没有执行回执，速度档位也无法从此状态流回读。相机页使用当前真机连接按需取帧，点云页为静态示例，实时点云请用下文的 DDS 服务。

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
| sport | 1020 / 1021 | `FrontFlip()` / `BackFlip()` | 仅 SDK 提供，网页未开放 |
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
