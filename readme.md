# AS2 平台入口

**统一启动**　在项目目录运行 `.\script\start-as2.ps1`，打开[工作台](http://127.0.0.1:8765/)。按 Ctrl+C 停止。启动时不连接设备，不开始采集。仿真和本地回放共用同一套导航，随时可以返回真机控制页。

本地服务共用 Starlette 和 Uvicorn。工作台 8765 提供页面、控制接口和浏览器 WebSocket，只把指定的感知请求转给独立的 DDS 进程 8780。MuJoCo 与 ROS 仍然各自在独立环境中运行。

## Windows 安装

在仓库根目录打开 PowerShell，准备 Git、uv、Python 和 Node.js 24。WebRTC、DDS 和 MuJoCo 分别使用独立环境。

```powershell
uv venv --no-project --python 3.12 .venv-webrtc
uv pip install --python .venv-webrtc/Scripts/python.exe -r requirements-webrtc.txt
python script/setup-dds.py
# 仅电脑端离线配准与完整测试需要 PCL
# python script/setup-pcl.py
uv venv --no-project --python 3.12 .venv-sim
uv pip install --python .venv-sim/Scripts/python.exe -r requirements-sim.txt
.\.venv-sim\Scripts\python.exe script/setup-as2-sim.py --fetch
```

已有环境升级时无需重建，分别在两个环境更新服务依赖。

```powershell
uv pip install --python .venv-webrtc/Scripts/python.exe -r requirements-webrtc.txt
uv pip install --python .venv-dds310/Scripts/python.exe -r requirements-http.txt
```

仿真导航使用名为 `AS2-ROS2` 的独立 WSL2 Ubuntu 24.04 x86-64 实例。首次安装需要联网，在该实例配置好普通用户后从 Windows 仓库根目录运行以下命令。每个用户同一时间只运行一个本地 ROS 仿真。

```powershell
wsl.exe -d AS2-ROS2 --exec python3 ros2_ws/prepare.py --fetch
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh check
```

## 前端开发

前端源码在 `frontend/src`。首次安装运行 `python script/setup-dds.py`，已有环境只更新前端时运行 `python script/setup-dds.py --ui-only`。依赖由 npm 锁文件固定，包含浏览器测试使用的 Playwright Core。

- `script/start-as2.ps1` 先执行 `npm --prefix frontend run build`，随后由 Starlette 从 `frontend/dist` 提供入口和静态资源。安装依赖后，构建和运行无需访问 CDN 或 npm。替换构建产物后重启本机服务以刷新静态资源列表。
- 热更新开发时先启动本地工作台，再运行 `npm --prefix frontend run dev`，打开 [Vite 开发入口](http://127.0.0.1:5173/)。开发代理转发到本机 8765，包括控制请求。调试时保持设备断开。
- Vue Router 管理主工作台和旧书签。Pinia 的 `useRtc` 管理浏览器连接、媒体与订阅。控制租约仅属于驾驶页，切出即锁定，返回需要重新授权。设备观测通过只读接口刷新。页面的局部参数、采集状态和仿真反馈由对应组件管理。
- 独立导航、路径规划和点云查看器与工作台共用渲染模块。导出工具使用 `dist/export` 中的自包含 HTML，插入数据后可在断网环境直接打开。

## 使用平台

- [真机控制](http://127.0.0.1:8765/real)提供局域网 WebRTC、前置相机和控制权管理。连接前核对设备地址。可在本机 `.env` 配置 `UNITREE_ROBOT_IP` 和 `UNITREE_AES_KEY`，不要提交该文件。
- [WebRTC 只读诊断](http://127.0.0.1:8765/diagnostics)提供地址检测、姿态查询和前置相机快照。诊断与真机控制不能同时连接，切换前先断开。原 8770 诊断服务已移除。
- [仿真导航](http://127.0.0.1:8765/lab)使用工作台的仿真进程，原 8766 导航服务已移除。[点云示例](http://127.0.0.1:8765/pointcloud)显示静态楼梯数据。实时雷达数据请在感知采集页查看。
- [路径规划](http://127.0.0.1:8765/walk)进入地图导航。选中栅格地图后打开路径预览。原 `walk-planner.py --serve` 已移除。若有 `.cache/as2-nav-walk` 地图，在构建前端后运行 `python script/walk-planner.py --export preview.html` 即可导出包含该地图的离线页面。

### AS2 机载建图

工作台统一入口为 [感知采集](http://127.0.0.1:8765/sensors/)。统一启动时，原有 8780 页面书签自动转到工作台，并保留录包和地图链接。单独运行 `script/start-as2-sensors.ps1` 时仍可在 8780 独立使用 DDS 页面。地图和点云浏览使用 Three.js。仅电脑端离线点云配准和体素降采样需要 PCL。完成 DDS 环境安装后运行 `python script/setup-pcl.py`。Windows x64 需要 Visual Studio 2022 C++ 工具和支持 AVX 的处理器，Linux 需要 libpcl-dev、C++17 编译器和 pkg-config。

Orin 需已配置 FAST-LIO、JT128、ROS 2 Foxy、rosbag2 SQLite 插件和 CycloneDDS。机载服务由系统级 systemd 以普通用户 unitree 运行。以下命令仅在已授权的设备部署窗口使用，先核实设备空闲和 SSH 主机密钥。

1. 首次运行 `python script/deploy-as2.py prepare-slam`，给 Orin 的 eth0 创建独立静态配置 `as2-internal`，地址为 `192.168.123.18/24`，不设置默认网关和 DNS。旧 DHCP 配置会保留并关闭自动连接。仅在机内专用链路使用此配置，切换时 SSH 可能短暂断开。若仅原 DHCP 地址可达且电脑直连口有 `192.168.3.99/24`，改用 `prepare-slam --via-dhcp`，仍校验原主机密钥。未持有目标地址时用 Orin 的 arping 或 BusyBox arping 做冲突检测。只在 SSH 终端输入 sudo 密码。
2. 首次从容器迁移时，核对旧实例 as2-slam 的归属、版本和重启策略，确认无采集任务后停用该实例并归档其部署标记。旧实例或旧用户服务仍登记时，安装器会拒绝切换。保留原件与旧版本，失败时先停用新服务再恢复旧实例。不改变其他服务。
3. 确认直连口能访问机载电脑后执行 `python script/deploy-as2.py install-slam`。安装器核验文件、依赖和独占锁，更新 `onboard-current`，启用 `as2-onboard.service`。独立采集工具使用另一条 `current` 链接。原生更新失败会尝试恢复上一版，首次迁移的旧容器由现场人员单独恢复。
4. 使用 `python script/deploy-as2.py verify-slam` 检查固定地址、服务开机启用、实际进程和看门狗。安装时先检查三次运行状态，随后 40 秒内五次核验进程及心跳。另行验证开机恢复、传感器输入、录包和地图同步。仅服务存活无法证明数据有效。

在[真机控制](http://127.0.0.1:8765/real)通过 Wi-Fi 连接 AS2，再进入[感知采集](http://127.0.0.1:8765/sensors/) → 机载采集 → 无线建图。请先断开实时预览，等 Orin 就绪后点击「开始采集」，再点击「停止并建图」。最长采集 120 秒。Orin 使用 ROS 2 的 `ros2 bag record` 持续订阅雷达点云和 IMU，按 `onboard/sensors.yaml` 配置 QoS。页面显示已写入 SQLite 的消息数。停止后先检查录包元数据、消息数和时间戳，再由 FAST-LIO 建图。连续录制模式下相邻点云时间差上限为 150 毫秒，IMU 为 20 毫秒，重复或倒退的时间戳也会中止建图。原始录包保留在 `~/as2_platform/recordings/record-*`。

也可在工作台的机载采集页点击「浏览器直连」，使用本机 `.env` 的地址和密钥。若还要切换到真机控制，请从真机控制页发起连接，随后使用侧栏进入采集页。独立的 8780 页面通过工作台查询机载任务，WebRTC 预览请在工作台打开。

FAST-LIO 在隔离回放中使用 PCL 的 5 cm 体素滤波，通过 `/map_save` 把带附加字段的二进制 `fastlio.pcd` 保存到每次任务独立的地图目录。网站按原文件分块同步并校验 SHA-256。地图和缩略图使用 Three.js PCDLoader 读取坐标，下载保留全部点和字段。离线工具 `script/assemble-lio.py` 使用完整的 `fastlio.pcd` 和 `poses.json` 导出 PLY 和轨迹，不再读取旧的分帧 NPY 或支持事后按时间截断地图。

浏览器持有 WebRTC 会话，控制、相机和机载采集共享连接。本机服务负责信令、控制权管理和地图保存。关闭或刷新承载连接的页面会断开会话，Orin 可继续独立采集。电脑通过 uSLAM 话题同步最新 PCD。SHA-256 校验通过后存入 `sensor-maps`，可从[数据中心](http://127.0.0.1:8765/sensors/?replay=latest#library)查看和下载。断线后重新连接并打开机载采集页即可查询最新结果，未完成的文件从已保存的完整分块继续。PCD 仅用于三维查看，原始录包留在 Orin。

本地回放可直接读取录制目录中的 as2-、record- 和 rosbag2_ 录包。保留 metadata.yaml 和清单列出的全部 SQLite 分片，分片无需改成与目录同名。

- 电脑本地录包入库目录是 `sensor-recordings/`。启动工作台前可设置 `$env:AS2_RECORDINGS='D:\AS2\recordings'`，录制、同步、回放和离线地图将读取同一目录。切换目录不会迁移旧文件。超过 64 MiB 的包按需读取点云，IMU 曲线使用抽样数据。

### 实时预览

- 实时点云预览可选 CycloneDDS 无线或有线直连。无线预览通过机器狗 Wi-Fi 地址和本地 DDS 发现记录连接，无需手动添加路由。WebRTC 预览提供相机和机身状态。
- 首次使用或设备重启后发现端口变化时，接线并确认 `as2-edu` 已配置，关闭工作台后运行 `.\script\start-as2-sensors.ps1 -Mode idle -RefreshPeers`。看到服务地址后可拔线，直接在感知采集页连接。发现记录保存在本机 `.cache/sensors/jetson-current.txt`。
- 有线连接会复用以太网上已有的 `192.168.123.0/24` 地址。运行 `.\script\as2-ssh.ps1 -ResolveOnly` 可查看识别结果，默认不改网卡。仅在确认网线直连且需要临时配置时，使用 `.\script\as2-ssh.ps1 -ConfigureOnly` 添加 `192.168.123.99/24`。
- [地图导航](http://127.0.0.1:8765/sensors/?replay=latest#map)支持实时建图、录包离线建图、二维栅格和三维点云。保存后可在[数据中心](http://127.0.0.1:8765/sensors/?replay=latest#library)按分类筛选、搜索、排序和切换缩略图或列表。回放支持逐帧检查、异常定位和从录包直接进入离线建图。路径预览不向设备发送运动指令。
- [独立物理实验](http://127.0.0.1:8765/simulation?mode=mujoco)支持单步、暂停和重置。模型来源为 [Unitree ROS](https://github.com/unitreerobotics/unitree_ros/tree/42af0795621533717003885bdcbe1c88266a1ce4/robots/as2_description)，保留[模型许可证](web/sensors/ui/as2/LICENSE)。

### 仿真实验

进入 [仿真实验](http://127.0.0.1:8765/simulation)，点击「启动仿真」，待 AS2-ROS2 中的 MuJoCo 和 Nav2 完成定位。首次启动没有地图时会先扫描建图。手动和导航共用一个平面底盘，物理实验使用独立实例。

- W/S 前后，A/D 横移，Q/E 或 Z/C 转向。可以组合按键或长按屏幕按钮，松开停止。Esc 暂停。手动指令超过 420 ms 未续发时，底盘会减速停止。
- [自主导航](http://127.0.0.1:8765/simulation#nav)支持地图拖动选朝向、预览路线和放置临时障碍。行进时按 W/S、A/D 或 Q/E 接管，回到自主导航后可从当前位置继续。旧地址 /lab 仍可用。
- 3D 场景的 12 个关节角度由底盘速度、步态和逆运动学计算。碰撞来自平面底盘，足端接触力和腿部动力学不在这套导航模型内。
- 「开始录制」保存本页最近一次轨迹，最多 1800 帧。停止运动后点击「本次回放」。刷新或离开页面会清空，内置「实录回放」独立保留。重置场景会重新启动仿真并定位，保留地图。

仿真导航使用 Nav2 的 ComputePathToPose 和 FollowPath。数据中心的路径预览使用 ngraph.path 在浏览器本地搜索路径，保留 AS2 机身轮廓和转向扫掠检查。离线查看地图无需启动 ROS 或取得真机控制权。两者不能互相替代现场安全验收。

## 离线验证

```powershell
.\.venv-webrtc\Scripts\python.exe script/verify-offline.py
```

添加 `--ros` 可构建 ROS 工作区并检查 CDR、建图与定位，支持用 `--bags` 指定额外录包目录。添加 `--browser` 需要本机 Chrome、两份带约 1.4 秒点云间隔的测试录包以及仿真演示地图。可用以下命令重新生成仿真演示，操作会更新本地仿真地图。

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

这个工具支持自定义 DDS 话题、单播地址和 SSH 相机转发。默认端口与工作台相同，同时运行时请在下面的启动命令末尾加 `--port 8781`，并访问 `http://127.0.0.1:8781/pointcloud`。

准备 uv、CMake、Git 和 C 编译工具链。连接有线网络后，在仓库根目录运行以下命令，先确认到设备的路由确实经过有线网口。若设备地址不同，请替换示例地址。

```bash
./script/setup-pointcloud.sh
iface=$(route -n get 192.168.123.18 | awk '/interface:/{print $2}')
UV_CACHE_DIR="$PWD/.cache/uv" uv run --locked --no-sync python script/as2-pointcloud.py --interface "$iface" --list-topics
UV_CACHE_DIR="$PWD/.cache/uv" uv run --locked --no-sync python script/as2-pointcloud.py --interface "$iface"
```

打开[本地点云页](http://127.0.0.1:8765/pointcloud)。默认话题为 `rt/utlidar/cloud_livox_mid360`，可用 `--topic` 和 `--domain` 调整。若发现不到雷达，在机载端运行 `script/inspect-as2-ros.sh`，从 `lidar_driver` 的发现记录中读取当前单播地址，通过 `--peer IP:端口` 指定。设备重启后端口可能变化。

点云可独立使用。动作控制和前置相机另需通过 SSH 将本机回环端口 8766、8767 分别转发到机载同名端口。在机载 SDK 的 Python 3.10 或更高版本环境中先运行 `python3 -m pip install -r requirements-http.txt`。机载相机服务用 `python3 web/server.py --camera-only --interface eth0` 启动，网口按设备实际配置选择。
