# AS2 平台入口

**统一启动**　在项目目录运行 `.\script\start-as2.ps1`，打开[工作台](http://127.0.0.1:8765/)。按 Ctrl+C 停止。启动时不连接设备，不开始采集。仿真和本地回放共用同一套导航，随时可以返回真机控制页。

## Windows 安装

在仓库根目录打开 PowerShell，准备 Git、uv、Python 和 Node.js 24。WebRTC、DDS 和 MuJoCo 分别使用独立环境。

```powershell
uv venv --no-project --python 3.12 .venv-webrtc
uv pip install --python .venv-webrtc/Scripts/python.exe -r requirements-webrtc.txt
python script/setup-dds.py
# 仅电脑端离线配准与完整测试需要 PCL
python script/setup-pcl.py
uv venv --no-project --python 3.12 .venv-sim
uv pip install --python .venv-sim/Scripts/python.exe -r requirements-sim.txt
.\.venv-sim\Scripts\python.exe script/setup-as2-sim.py --fetch
```

仿真导航使用名为 `AS2-ROS2` 的独立 WSL2 Ubuntu 24.04 x86-64 实例。首次安装需要联网，在该实例配置好普通用户后从 Windows 仓库根目录运行以下命令。每个用户同一时间只运行一个本地 ROS 仿真。

```powershell
wsl.exe -d AS2-ROS2 --exec python3 ros2_ws/prepare.py --fetch
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh check
```

## 使用平台

- [真机控制](http://127.0.0.1:8765/real)提供局域网 WebRTC、前置相机和控制权管理。连接前核对设备地址。可在本机 `.env` 配置 `UNITREE_ROBOT_IP` 和 `UNITREE_AES_KEY`，不要提交该文件。
### 机载采集与同步

- [感知采集](http://127.0.0.1:8780/)在空闲时默认打开机载任务。机载端通过 `python script/deploy-as2.py install` 部署，要求 ROS 2 Foxy 和可在退出登录后继续运行的 systemd 用户服务。任务包含点云和 IMU，可选关节及运动状态。原始点云按负载间歇订阅，不能保证雷达原始帧率。
- 机载程序安装后，运行 `.\.venv-webrtc\Scripts\python.exe script/setup-task-link.py` 部署配对的 Zenoh 服务。SSH 仅用于部署，命令和录包通过独立的 Zenoh 双向 TLS 会话传输，每块 1 MiB。配对文件位于本机 `.cache/task-link/`，妥善保存，禁止提交或共享私钥。任务连接使用物理 Wi-Fi 的 IPv4 地址。机载 `192.168.123.18:7448` 必须从无线网络可达，原生雷达可用不代表支持该转发。
- 每次只运行一项任务，5–3600 秒，手动模式也有最长时限。断网时机载继续写盘，剩余空间低于 2 GiB 提前结束。恢复连接后自动续传并校验 SHA-256 和 SQLite，完成前不可开始下一次任务。源文件保留在机载 `~/as2_platform/recordings/`，没有远程删除接口。
- 默认入库目录是 `sensor-recordings/`。启动工作台前可设置 `$env:AS2_RECORDINGS='D:\AS2\recordings'`，录制、同步、回放和离线地图将读取同一目录。切换目录不会迁移旧文件。超过 64 MiB 的包按需读取点云，IMU 曲线使用抽样数据。

### 实时预览

- 「实时预览」默认选择「Zenoh Bridge（无线）」。电脑与 AS2 连接同一 Wi-Fi，在 `.env` 中核对 `UNITREE_ROBOT_IP`，启动工作台后点「连接」。本机桥只转换 DDS 发现地址，点云直接发往电脑，桥接服务只监听本机。无需添加 Windows 路由。原有 CycloneDDS 无线直连仍需要路由。
- 首次使用或设备重启后发现端口变化时，接线并确认 `as2-edu` 已配置，关闭工作台后运行 `.\script\start-as2-sensors.ps1 -Mode idle -RefreshPeers`。看到服务地址后可拔线，直接在感知采集页连接。发现记录保存在本机 `.cache/sensors/jetson-current.txt`。旧环境缺少桥接程序时运行 `.\.venv-dds310\Scripts\python.exe script/setup-zenoh.py`。
- 有线连接会复用以太网上已有的 `192.168.123.0/24` 地址。运行 `.\script\as2-ssh.ps1 -ResolveOnly` 可查看识别结果，默认不改网卡。仅在确认网线直连且需要临时配置时，使用 `.\script\as2-ssh.ps1 -ConfigureOnly` 添加 `192.168.123.99/24`。
- 机载桥接首次安装运行 `python script/deploy-as2.py install-bridge`，更新后可用 `rollback-bridge` 切回上一版。服务只监听机载 `127.0.0.1:7447`，通过 SSH 转发。每台电脑需先验证机载主机密钥并配置 `as2-edu` 免密登录。
- 确认网线直连后运行 `.\script\start-as2.ps1 -Onboard`，缺少地址时会请求 Windows 管理员确认以临时配置有线口。打开感知采集，选择「机载桥接（有线 SSH）」并连接。录制文件保存在电脑上。
- [地图导航](http://127.0.0.1:8780/?replay=latest#map)支持实时建图、录包离线建图、二维栅格和三维点云。保存后可在[数据中心](http://127.0.0.1:8780/?replay=latest#library)按分类筛选、搜索、排序和切换缩略图或列表。回放支持逐帧检查、异常定位和从录包直接进入离线建图。路径预览不向设备发送运动指令。
- [独立物理实验](http://127.0.0.1:8765/simulation?mode=mujoco)支持单步、暂停和重置。模型来源为 [Unitree ROS](https://github.com/unitreerobotics/unitree_ros/tree/42af0795621533717003885bdcbe1c88266a1ce4/robots/as2_description)，保留[模型许可证](web/sensors/ui/as2/LICENSE)。

### 仿真实验

进入 [仿真实验](http://127.0.0.1:8765/simulation)，点击「启动仿真」，待 AS2-ROS2 中的 MuJoCo 和 Nav2 完成定位。首次启动没有地图时会先扫描建图。手动和导航共用一个平面底盘，物理实验使用独立实例。

- W/S 前后，A/D 横移，Q/E 或 Z/C 转向。可以组合按键或长按屏幕按钮，松开停止。Esc 暂停。手动指令超过 420 ms 未续发时，底盘会减速停止。
- [自主导航](http://127.0.0.1:8765/simulation#nav)支持地图拖动选朝向、预览路线和放置临时障碍。行进时按 W/S、A/D 或 Q/E 接管，回到自主导航后可从当前位置继续。旧地址 /lab 仍可用。
- 3D 场景的 12 个关节角度由底盘速度、步态和逆运动学计算。碰撞来自平面底盘，足端接触力和腿部动力学不在这套导航模型内。
- 「开始录制」保存本页最近一次轨迹，最多 1800 帧。停止运动后点击「本次回放」。刷新或离开页面会清空，内置「实录回放」独立保留。重置场景会重新启动仿真并定位，保留地图。

## 离线验证

```powershell
.\.venv-webrtc\Scripts\python.exe script/verify-offline.py
```

添加 `--ros` 可构建 ROS 工作区并检查 CDR、建图与定位，支持用 `--bags` 指定额外录包目录。添加 `--browser` 需要本机 Chrome、两份带约 1.4 秒点云间隔的测试录包以及仿真演示地图。使用 `npm install --prefix .cache/ui-test playwright-core@1.66.0` 安装浏览器测试依赖。可用以下命令重新生成仿真演示，操作会更新本地仿真地图。

```powershell
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh mission --demo --rebuild
```

录包、地图和缓存分别位于 `sensor-recordings/`、`sensor-maps/` 和 `.cache/`，不随仓库分发。机载采集与 FAST-LIO 使用独立的 `onboard/` 环境，部署选项见 `python script/deploy-as2.py --help`。本地仿真不需要 SSH 或机载部署。

## 独立工具

统一平台启动时不需要手动运行以下工具。

- `script/segment-as2-bag.py` 拆分和校验录包，`script/check-as2-bag.py` 检查完整性和传感器时序。
- `script/export-demo.py` 将已有仿真轨迹导出为训练数据，`script/export-map-viewer.py` 将地图和轨迹打包为本地查看器。
- `script/build-as2-twin.py` 从模型源文件重新生成三维资源。仓库已包含显示所需的资源。

### macOS 独立点云页

准备 uv、CMake、Git 和 C 编译工具链。连接有线网络后，在仓库根目录运行以下命令，先确认到设备的路由确实经过有线网口。若设备地址不同，请替换示例地址。

```bash
./script/setup-pointcloud.sh
iface=$(route -n get 192.168.123.18 | awk '/interface:/{print $2}')
UV_CACHE_DIR="$PWD/.cache/uv" uv run --locked --no-sync python script/as2-pointcloud.py --interface "$iface" --list-topics
UV_CACHE_DIR="$PWD/.cache/uv" uv run --locked --no-sync python script/as2-pointcloud.py --interface "$iface"
```

打开[本地点云页](http://127.0.0.1:8765/pointcloud)。默认话题为 `rt/utlidar/cloud_livox_mid360`，可用 `--topic` 和 `--domain` 调整。若发现不到雷达，在机载端运行 `script/inspect-as2-ros.sh`，从 `lidar_driver` 的发现记录中读取当前单播地址，通过 `--peer IP:端口` 指定。设备重启后端口可能变化。

点云可独立使用。动作控制和前置相机另需通过 SSH 将本机回环端口 8766、8767 分别转发到机载同名端口。机载相机服务用 `python3 web/server.py --camera-only --interface eth0` 启动，网口按设备实际配置选择。
