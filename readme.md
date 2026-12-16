# AS2 平台入口

**统一启动**　在项目目录运行 `.\script\start-as2.ps1`，打开[工作台](http://127.0.0.1:8765/)。按 Ctrl+C 停止。默认打开「操作」，启动时不连接设备，也不开始采集。左侧依次为「操作」「采集建图」「导航巡检」「数据」，顶部选择真机或仿真。点左上角 Unitree AS2 打开[设备概览](http://127.0.0.1:8765/?overview)。

工作台在回环端口 8765 运行 FastAPI，独立工具使用 Starlette，各服务均由 Uvicorn 托管。浏览器持有 WebRTC 连接。工作台通过 HTTPX 向 Python 3.10 的 DDS 进程转发限定的数据请求，直接编排机载任务。MuJoCo 使用独立 Python 环境，ROS 2 和 Nav2 在 WSL 中运行。关闭主站会回收本次启动的本地进程，Orin 上独立执行的采集继续运行。

### 服务状态与恢复

- `GET /health/live` 检查主站响应，`GET /health/ready` 检查服务是否接受请求。未连接 AS2 时仍可使用离线功能。
- `GET /health/services` 返回设备连接、服务降级、DDS 就绪探测、仿真和导航进程状态与错误。导航空闲时只检查 WSL 启动器，完整依赖由离线验收验证。
- 主站托管的 DDS 异常退出后，可以从同源页面向 `POST /health/services/dds/start` 提交空对象。只恢复空闲服务，采集、连接和控制均需重新确认。独立启动的 DDS 仍由独立脚本管理。
- 共享默认配置在 `web/runtime_config.py`。可通过 `AS2_DASHBOARD_PORT`、`AS2_SENSOR_PORT`、`AS2_ROS_DISTRO`、`AS2_RECORDINGS`、`AS2_MAPS` 指定端口、发行版与数据目录。部署在不同环境的服务应使用相同数据目录。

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

真机和仿真共用 W/S 前后、A/D 横移、Z/C 转向和空格停止。设备已连接不代表已获得控制权。先停止并锁定真机控制再切换环境。同一标签页切换模块保留 WebRTC 连接，离开遥控界面会释放运动权限。返回后需重新启用。Esc 按面板显示的当前动作处理。

- [真机控制](http://127.0.0.1:8765/real)提供局域网 WebRTC、前置相机和控制权管理。连接前核对设备地址。可在本机 `.env` 配置 `UNITREE_ROBOT_IP` 和 `UNITREE_AES_KEY`，不要提交该文件。
- 「指令速度」设置下一次方向键移动的 Move 指令。前后、横移、转向默认分别为 0.12 m/s、0.08 m/s 和 0.25 rad/s（约 14.3°/s），上限为 0.48 m/s、0.24 m/s 和 0.85 rad/s。设置值不代表实测速度。调整数值不会发起移动，移动中不可更改。
- 真机操作页按 6 / 7 / 8 切换普通行走、跑步、攀爬，按 9 / 0 请求低速、高速。步态与档位以设备回读为准。WebRTC 当前没有设备速度回读，收到接受回执后不高亮档位。切换步态或档位不会改写指令速度。仿真中的「动画步态」只影响显示。
- 真机控制下，按住方向键逐步加速，松开最后一个方向键立即请求停止。按 V 切换移动与姿态。姿态模式下 W/S 调俯仰，A/D 调偏航。按住时按固定角度步进，松开单轴时该轴回中，另一轴保持。角度更新等待上一次回执，网络延迟会影响速度。
- 虚拟摇杆与标准手柄使用原生四轴遥控，直接向 `rt/wirelesscontroller` 发送 LX、LY、RX、RY。方向键指令速度和 V 键不改变真机摇杆映射，实际动作由机身模式与固件决定。手柄启用前须回中。松杆或输入超时会请求停止，并在通道可用时发送四帧回中值。
- [WebRTC 只读诊断](http://127.0.0.1:8765/diagnostics)提供地址检测、姿态查询和前置相机快照。诊断与真机控制不能同时连接，切换前先断开。原 8770 诊断服务已移除。
- [仿真操作](http://127.0.0.1:8765/simulation)选择室内实验场或矿井，启动后可启用手动控制。三维视角可选择跟随、俯视或第一人称。[仿真采集](http://127.0.0.1:8765/simulation#capture)可记录激光与位姿，完整录制还包括栅格更新。物理实验和[点云示例](http://127.0.0.1:8765/pointcloud)保留为工具。
- [导航巡检](http://127.0.0.1:8765/sensors/?replay=latest#map/plan)在顶部选地图。点选目标并拖动指定朝向，现场栅格还需点选起点。切换环境保留同图站点，重新规划后等待确认。真机尚未接入实时定位与自主导航，只能离线预览和导出路径。人工接管需要单独确认设备静止并获取控制权，预览位置与真机位置无关。
- 巡检点和路线可在导航中命名、保存、复用和排序，或在[数据 → 巡检资源](http://127.0.0.1:8765/sensors/?replay=latest#patrol/routes)中按地图管理、回看结果和轨迹。每条路线 2–16 站、1–8 圈。保存路线会为未命名的站点建档。修改已引用点会影响引用它的路线。存档跟随本地数据目录中的 catalog.db，浏览器草稿只用于恢复编辑现场。
- 现场栅格支持仅到达、停留 5 秒或地图快照。栅格预演按平面轮廓检查可通行空间，3D 障碍高度仅作示意。地图快照只记录预演画面。模拟接管后按当前位置重新规划剩余站点。场景仿真的 Nav2 巡检采用固定 0.25 秒停站。
- [室内实验场](http://127.0.0.1:8765/simulation#nav)使用 ROS 2、MuJoCo 和 Nav2，场景与现场栅格独立。详见[仿真导航](docs/simulation-navigation.md)。已有 `.cache/as2-nav-walk` 地图时，构建前端后可运行 `python script/walk-planner.py --export preview.html` 导出离线规划页面。

### 采集建图与数据

真机与仿真的「采集建图」都有[实时采集](http://127.0.0.1:8765/sensors/)和[离线建图](http://127.0.0.1:8765/sensors/?replay=latest#map/offline)两个页签。画布左上可切换二维、三维、跟随与图层，真机前置相机小窗可切到主视图。底部显示采集时长和数据质量。历史地图在「数据」查看和管理。

操作、实时采集和导航人工接管共用方向键、停止键和指令速度设置。真机实时采集与人工接管仅授权移动，步态与设备速度请在操作页设置。松开、失焦会释放运动输入，切换页面或环境后需重新启用控制。真机导航仅作本地路径预览。人工接管先暂停预览，再单独申请移动控制权，预览位置不代表真机位置。

真机无线采集结束后同步 PCD。只有本机已保存同次任务的原始录包，且分片、时间和建图质量检查通过时，才会自动生成导航栅格。仅有点云时可以查看和导出。

[数据](http://127.0.0.1:8765/sensors/?replay=latest#library)默认显示全部场景。顶部选场景和来源，下方按「原始数据」「地图与点云」「巡检资源」「运行记录」筛选，也可限制时间和搜索地图版本。浏览和回放不会切换设备环境。缺少依据的记录显示「未归属」或「未标明」，选中后可新建场地并归类。标注独立保存，不改原件。

一次采集对应一条录包，传感器话题在详情展开。同一次建图的栅格与点云可在同一查看器切换。沿「关联资源」可从录包查到地图版本、建图参数、巡检点、路线及执行结果，也可反向查找。仿真录制有可用激光数据时也出现在原始数据中，两处引用同一份文件。

遥控、建图和导航会按实际反馈保存轻量摘要。完整录制仍需主动开启。任务结果可查看初始计划、实际轨迹、峰值速度、定位标准差和碰撞接触步数，缺失的测量不补零。真机遥控摘要只表示收到指令回执。对比按各自首个样本对时，仅当地图指纹和坐标系一致、位姿样本充分时才叠加轨迹。长记录会抽样显示。

单击预览，双击查看，Esc 逐层返回。Ctrl 或 Shift 多选，F2 重命名，Delete 移入回收站。参考地图只读。地图查看支持测量，回放不会控制设备。

- 在「数据与存储」选择新的空目录。默认写入项目下的 `as2-data`，已有 `sensor-recordings`、`sensor-maps` 和以前的存储目录继续原地读取。切换目录不会搬迁数据。回收站仍占用磁盘，永久删除需要单独确认。
- 支持导入 ROS 2 SQLite 录包（含多分片）、独立 PCD 或 PLY 点云、PGM 或 PNG 配 YAML 地图，以及本站导出的仿真记录。点云可以单独预览，原件导出保留强度、法向量等字段。每个导入包放一项资源。多选文件可合并导出 ZIP，巡检资源和摘要按类型导出 JSON。任务面板显示进度，清理缓存后需要重新导出才能下载。
- 采集按空间分片，每片原始消息最多约 1 GiB，保留至少 1 GiB 空间。回放首次建立时间索引，长录包按时间窗口读取，点云按帧请求。详情见[交互与验收约定](docs/data-center.md)。

本地从录包建图前，按[环境准备](docs/testing.md)安装 PCL。浏览已有三维地图无需编译，旋转、缩放和平移由随网站提供的 Three.js OrbitControls 处理。

### 建图与导航规划

- 在实时采集的「采集方式」选择[机载录制 · 有线同步](http://127.0.0.1:8765/sensors/?replay=latest#map/onboard)，使用已配置的 SSH 别名 as2-edu。先断开电脑采集，再选时长并开始录制。机器人保留原件，电脑校验后入库。可只保存原始录包，或同步后生成导航栅格与点云。
- 机载录制期间，低优先级进程在隔离域回放已写入的点云与 IMU，生成 FAST-LIO 累计点云。有线随录制报告返回，无线约每两秒取最新快照。配有同一坐标系、时间匹配的里程计时才显示轨迹、机器人位置并启用跟随。旧版机载预览仍可查看点云。预览不入库，预览缺失时仍可录完后建图。
- 机载脚本支持分片且 `ros2 bag record` 提供 `--max-bag-size` 时，定时录制按 32 MiB 轮换 SQLite 分片。出现下一分片后才传回上一片。短录包、旧脚本和不支持分片的版本等录完再同步。最终按完整清单校验 SHA-256、SQLite 和消息时间，缺失或不匹配的分片重新下载。同步失败可在当前任务重试，无需重录。transfer.json 保留机载编号、哈希和时间统计。此功能需机载端配合，尚待真机联调。
- 任务状态显示在页面顶部，点击可返回任务。保存地图可选择新地图或基于已有地图另存新版，原图和历史录包保留。版本间不自动合并栅格。采集进程保留约 30 秒速率与时间指标，所有已选流停更至少 4 秒或采集异常退出时在存储目录 diagnostics 写入诊断 JSON，每次连接最多一次，不含原始图像和控制指令。
- 离线建图读取本机已完成的 ROS 2 SQLite 录包，不修改原件。根据雷达时间戳选择最长的连续片段，间隔超过 550 ms、时间回退或重复时分段。融合帧数的分母是录包内全部雷达帧数。
- [仿真离线建图](http://127.0.0.1:8765/sensors/?replay=latest&env=sim#map/offline)还可选择已结束的仿真激光记录。至少需要三帧同场景、同次运行的平面位姿和 180 束激光。按记录位姿投影回波，默认 10 cm 栅格，可选 5 cm。三维查看显示单层回波。这里不读取仿真真值，不执行三维配准。实时仿真 SLAM 仍由 ROS 2 处理。
- 在建图结果中填写名称并点「保存地图」。看到「已保存」后仍停留在当前页。稍后从「导航巡检」选图，或从「数据」查看和复用。旧地图链接继续可用。
- [地图查看](http://127.0.0.1:8765/sensors/?replay=latest#map)可切换二维栅格和三维点云。机载定时录制默认使用 10 cm 栅格，可关闭「同步后建图」仅录制。导出 ZIP 包含 PGM、YAML、PLY、栅格元数据、雷达位姿和任务信息。重启服务会清除未保存的本地离线预览。

当前用于室内局部建图。用雷达 IMU 估计初始竖直方向，缺失时按现有安装方向估计，再用地面点校正。逐帧 ICP 配准，至少三帧观测后标记障碍物或空闲区域。配准误差只反映末帧与局部点云的匹配程度。实时点云时间间隔超过 850 ms 或配准中断时会停止融合，已有足够观测的片段仍可保存。暂未实现运动畸变校正和闭环优化。十万格以内的地图可以在本地选点、设置朝向、预览和导出路径，不向机器狗下发导航指令。

### AS2 机载建图

工作台统一入口为 [感知采集](http://127.0.0.1:8765/sensors/)。统一启动时，原有 8780 页面书签自动转到工作台，并保留录包和地图链接。单独运行 `script/start-as2-sensors.ps1` 时仍可在 8780 独立访问本地数据中心和地图导航。地图和点云浏览使用 Three.js。仅电脑端离线点云配准和体素降采样需要 PCL。完成 DDS 环境安装后运行 `python script/setup-pcl.py`。Windows x64 需要 Visual Studio 2022 C++ 工具和支持 AVX 的处理器，Linux 需要 libpcl-dev、C++17 编译器和 pkg-config。

Orin 需已配置 FAST-LIO、JT128、ROS 2 Foxy、rosbag2 SQLite 插件和 CycloneDDS。机载服务由系统级 systemd 以普通用户 unitree 运行。以下命令仅在已授权的设备部署窗口使用，先核实设备空闲和 SSH 主机密钥。

1. 首次运行 `python script/deploy-as2.py prepare-slam`，给 Orin 的 eth0 创建独立静态配置 `as2-internal`，地址为 `192.168.123.18/24`，不设置默认网关和 DNS。旧 DHCP 配置会保留并关闭自动连接。仅在机内专用链路使用此配置，切换时 SSH 可能短暂断开。若仅原 DHCP 地址可达且电脑直连口有 `192.168.3.99/24`，改用 `prepare-slam --via-dhcp`，仍校验原主机密钥。未持有目标地址时用 Orin 的 arping 或 BusyBox arping 做冲突检测。只在 SSH 终端输入 sudo 密码。
2. 现用 Orin 已移除 Docker 部署。若其他设备上仍有旧容器部署标记，或用户服务 `as2-slam`、`as2-bridge`、`as2-task-link` 仍在运行或启用，安装器会拒绝切换。先核实归属、任务状态和原始数据位置，再退役旧部署。
3. 确认直连口能访问机载电脑后执行 `python script/deploy-as2.py install-slam`。安装器核验文件、依赖和独占锁，更新 `onboard-current`，启用 `as2-onboard.service`。更新失败时仅尝试恢复上一版原生服务。独立采集工具由 `python script/deploy-as2.py install` 更新，使用另一条 `current` 链接。
4. 使用 `python script/deploy-as2.py verify-slam` 检查固定地址、服务开机启用、实际进程和看门狗。安装时先检查三次运行状态，随后 40 秒内五次核验进程及心跳。另行验证开机恢复、传感器输入、录包和地图同步。仅服务存活无法证明数据有效。

在工作台、真机控制或[感知采集](http://127.0.0.1:8765/sensors/)顶部点击「连接 AS2」。同一标签页内通过侧栏切换时共用设备连接，运动授权随页面释放。机载采集复用局域网或设备热点的 WebRTC 连接。工作台根据 Orin 返回的任务状态判断是否就绪，无需浏览器提供本机网卡地址。等 Orin 就绪后点击「开始采集」。确认周围安全并启用移动控制后，用 WASD 平移、Z/C 转向，松键或按空格停止移动。离开采集页会释放控制权。点击「结束采集」结束录制，移动控制单独锁定。

采集过程中，Orin 用 FAST-LIO 将已写入录包的点云和 IMU 配准到同一地图坐标系。累计预览从 6 cm 体素开始，用 PCL 八叉树压缩为独立快照。超过单次 36 KiB 的数据预算时，体素边长加倍，保留已扫范围。电脑约每两秒请求一次最新快照，校验后在浏览器解码。预览可能落后于采集进度。移动时仍接收预览，缺块时保留上次画面。完整地图在停止移动后同步。

累计预览和「地图查看」里的机载 PCD 共用视角控制。两者按 AS2 雷达的安装方向将 +Y 作为近似竖直方向。默认视角和「重置视角」会在检测到大面积顶面时自动去顶。用底部滑块调整相对建图原点的剖切高度，点「显示全部」可恢复顶面。「内部视角」会选择空旷位置，可拖动环视。该位置仅供看图，不代表机械狗的实时位置。旋转和剖切只影响显示，下载的 PCD 保留全部点和原始坐标。自行导入的点云沿用原坐标系。

最长采集 120 秒。Orin 使用 ROS 2 的 `ros2 bag record` 持续订阅雷达点云和 IMU，按 `onboard/sensors.yaml` 配置 QoS。页面显示已写入 SQLite 的消息数。停止后先检查录包元数据、消息数和时间戳，再由 FAST-LIO 建图。连续录制模式下相邻点云时间差上限为 150 毫秒，IMU 为 20 毫秒，重复或倒退的时间戳也会中止建图。原始录包保留在 `~/as2_platform/recordings/record-*`。

局域网模式下留空时使用本机 `.env` 的地址和密钥。主站在控制会话有效时向 8780 打开本机 WebSocket，接收独立页面的建图请求。断线或会话变更后不重放请求。

FAST-LIO 在隔离回放中使用 PCL 的 5 cm 体素滤波，通过 `/map_save` 把带附加字段的二进制 `fastlio.pcd` 保存到每次任务独立的地图目录。网站按原文件分块同步并校验 SHA-256。地图和缩略图使用 Three.js PCDLoader 读取坐标，下载保留全部点和字段。离线工具 `script/assemble-lio.py` 使用完整的 `fastlio.pcd` 和 `poses.json` 导出 PLY 和轨迹，不再读取旧的分帧 NPY 或支持事后按时间截断地图。

浏览器持有 WebRTC 会话，控制、相机和机载采集共享连接。本机服务负责信令、控制权管理和地图保存。关闭或刷新承载连接的页面会断开会话，Orin 可继续独立采集。电脑通过 uSLAM 话题同步最新 PCD。SHA-256 校验通过后存入 `sensor-maps`，可从[数据中心](http://127.0.0.1:8765/sensors/?replay=latest#library)查看和下载。断线后重新连接并打开机载采集页即可查询最新结果，未完成的文件从已保存的完整分块继续。PCD 仅用于三维查看，原始录包留在 Orin。

本地回放可直接读取录制目录中的 as2-、record- 和 rosbag2_ 录包。保留 metadata.yaml 和清单列出的全部 SQLite 分片，分片无需改成与目录同名。

- 电脑本地录包入库目录是 `sensor-recordings/`。启动工作台前可设置 `$env:AS2_RECORDINGS='D:\AS2\recordings'`，录制、同步、回放和离线地图将读取同一目录。切换目录不会迁移旧文件。超过 64 MiB 的包按需读取点云，IMU 曲线使用抽样数据。

### 有线连接与地图查看

- 有线连接会复用以太网上已有的 `192.168.123.0/24` 地址。运行 `.\script\as2-ssh.ps1 -ResolveOnly` 可查看识别结果，默认不改网卡。仅在确认网线直连且需要临时配置时，使用 `.\script\as2-ssh.ps1 -ConfigureOnly` 添加 `192.168.123.99/24`。
- [地图导航](http://127.0.0.1:8765/sensors/?replay=latest#map)支持二维栅格、三维点云和离线路径预览。保存后可在[数据中心](http://127.0.0.1:8765/sensors/?replay=latest#library)按分类筛选、搜索、排序和切换缩略图或列表。回放支持逐帧检查、异常定位和从录包直接进入离线建图。路径预览不向设备发送运动指令。
- [独立物理实验](http://127.0.0.1:8765/simulation?mode=mujoco)支持单步、暂停和重置。模型来源为 [Unitree ROS](https://github.com/unitreerobotics/unitree_ros/tree/42af0795621533717003885bdcbe1c88266a1ce4/robots/as2_description)，保留[模型许可证](web/sensors/ui/as2/LICENSE)。

### 仿真实验

进入 [仿真实验](http://127.0.0.1:8765/simulation)，选择场景并点「启动仿真」。没有兼容地图时，机器人原地待命，可启用遥控。有图时初始化定位。手动和导航共用一个平面底盘，物理实验使用独立实例。

在[实时采集](http://127.0.0.1:8765/simulation#capture)勾选「SLAM 建图」，选择「手动遥控」或「自动扫描」，点「开始采集」。自动扫描会沿预设路线运动。只勾选「保存原始数据」可以单独录制激光和位姿，稍后离线建图。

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
# 仅独立音频工具使用此扩展。工作台由浏览器发送音频。
from web.as2_webrtc.audio.audio_client import AudioClient, AsyncAudioClient
audio = AudioClient(connection=connection)
audio.Init()
code = audio.PlayStream("assistant", "reply-1", pcm_chunk)
# 需要打断时再调用 audio.PlayStop("assistant")
```

`AsyncAudioClient` 的 `Init()` 仍同步执行，播放和停止分别用 `await audio.PlayStream(...)` 和 `await audio.PlayStop(...)`。无需选择传输方式。客户端直接复用 [AudioPlayer](https://legion1581.github.io/unitree_webrtc_sdk/go2/media/#audioplayer) 的底层音轨类，将音频转换为 48 kHz 双声道并按 20 ms 帧发送。方法不会发送 voice 1003 请求，也不会保存临时文件。

- 每条连接第一次播放默认先发送 9 秒静音，可在构造客户端时用 `warmup` 调整。首次创建音轨的客户端决定预热时长。缩短预热可能截掉开头，AS2 实际需要的时长待真机确认。
- 返回 `0` 代表已入队。未初始化返回 `3103`，连接或发送音轨不可用返回 `3102`。音频格式错误、另一条流占用或待播放输入超过 30 秒返回 `100`。客户端不会自动重发。
- `PlayStop(app_name)` 丢弃该应用尚未发送的音频，已发出的声音可能短暂延续。省略应用名会停止当前流。没有活动流时沿用 SDK 的原生停止接口。重连使用新音轨，旧队列不会补播。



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
