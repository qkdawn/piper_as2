# ROS 2 离线定位与路径实验

从 Windows 仓库根目录执行。工作台与独立导航页共用专用 WSL2 发行版 `AS2-ROS2`，无需切换默认 Ubuntu。Ubuntu 24.04 x86-64、[RoboStack](https://robostack.github.io/GettingStarted.html) Lyrical、Humble 和 MuJoCo 保存在 `D:\EmbodiedAI\WSL\AS2-ROS2\ext4.vhdx`，与 Windows Python 和机载系统分开。

## 安装和复现

本机已完成部署。日常直接在[自主导航](http://127.0.0.1:8765/simulation#nav)选择单点导航或多点巡检。网页使用 [Lyrical](#lyrical-双站巡检)，可用 `--lyrical check` 检查环境。请勿注销此发行版，注销会移除虚拟磁盘中的环境。

### 新电脑首次部署

先启用 WSL2，建议 D 盘至少留出 12 GiB。下面使用 [Ubuntu 24.04 WSL 镜像校验值](https://cloud-images.ubuntu.com/wsl/releases/24.04/20240423/SHA256SUMS) 和 [WSL 导入命令](https://learn.microsoft.com/en-us/windows/wsl/use-custom-distro)。仅适用于没有同名实例的新机器。

```powershell
$target = 'D:\EmbodiedAI\WSL\AS2-ROS2'
$image = "$PWD\.cache\ros-lab\noble-amd64.tar.gz"
$distros = wsl.exe -l -q | ForEach-Object { ($_ -replace '\x00','').Trim() }
if ($distros -contains 'AS2-ROS2' -or (Test-Path -LiteralPath $target)) { throw '实例或目录已存在，请先检查' }
New-Item -ItemType Directory -Force -Path .cache\ros-lab | Out-Null
if (!(Test-Path -LiteralPath $image)) {
    curl.exe -fL 'https://cloud-images.ubuntu.com/wsl/releases/24.04/20240423/ubuntu-noble-wsl-amd64-24.04lts.rootfs.tar.gz' -o $image
    if ($LASTEXITCODE) { throw '下载失败' }
}
if ((Get-FileHash -LiteralPath $image -Algorithm SHA256).Hash -ne '2a790896740b14d637dbdc583cce1ba081ac53b9e9cdb46dc09a2f73abbd9934') { throw '镜像校验失败' }
New-Item -ItemType Directory -Path $target -ErrorAction Stop | Out-Null
wsl.exe --import AS2-ROS2 $target $image --version 2
if ($LASTEXITCODE) { throw '导入失败' }
wsl.exe -d AS2-ROS2 -u root --exec python3 -c "from pathlib import Path; p=Path('/etc/wsl.conf'); assert p.read_text().strip()=='[boot]\nsystemd=true'; p.write_text('[boot]\nsystemd=false\n[user]\ndefault=ubuntu\n')"
if ($LASTEXITCODE) { throw '请检查新实例的 wsl.conf' }
wsl.exe --terminate AS2-ROS2
```

### 准备依赖与离线核验

使用同一 Linux 用户 `ubuntu`。只运行网页仿真时，直接按下方 [Lyrical 安装步骤](#lyrical-双站巡检)准备即可。以下命令用于保留的 Humble 离线实验。命令行的 CDR、建图和定位实验需要先执行 `build`，网页导航直接加载工作区 Python 源码。

```powershell
wsl.exe -d AS2-ROS2 --exec python3 ros2_ws/prepare.py --fetch
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh check
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh build
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh cdr
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh mapping
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh localization
```

连续执行可用一条命令。任一步失败即停。

```powershell
wsl.exe -d AS2-ROS2 --exec bash -lc 'set -e; for mode in check build cdr mapping localization; do bash ros2_ws/run-offline.sh "$mode"; done'
```

- `humble-linux-64.lock` 锁定归档 URL 与 SHA-256，下载缓存放在 `.cache/ros-lab/flat`。首次安装或重建需要额外 6 GiB 可用空间。无 `--fetch` 时缺包即报错，损坏的包不会被覆盖。
- 在 WSL 内，`~/.local/share/as2-ros/current` 指向已验证的安装目录。启动只核对锁文件、MuJoCo 版本指纹和关键文件。WSL 停止后可直接复用。依赖变更或关键文件缺失时才重新安装，新环境通过检查后才切换，旧目录保留。colcon 如提示跳过字节码，这是主动关闭 pyc 的结果。
- 两个环境共用 ROS 域 75 和运行锁，同一时间只运行一个实验。Humble 使用 `ROS_LOCALHOST_ONLY=1`，Lyrical 在这台 WSL 上显式绑定 IPv6 回环 `lo` 和 `::1`。两者都禁用组播。请勿把真实数据桥接进此域。

### Lyrical 双站巡检

工作台和独立导航页都启动 `--lyrical mission`，使用 [Nav2 1.5.2](../ros2_ws/lyrical-linux-64.lock)。安装目录为 `~/.local/share/as2-ros/lyrical/current/ros`，实验目录为 `.cache/ros-lab/lyrical/runtime`。不带 `--lyrical` 的命令保留 Humble 行为。两个版本共享已校验的下载包，分别保存地图、实录和构建结果。

```powershell
# 首次安装或缺少归档时执行
wsl.exe -d AS2-ROS2 --exec python3 ros2_ws/prepare.py --lyrical --fetch
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh --lyrical check

# 首次生成仿真地图，或场景变化后重建。此命令会更新 Lyrical 的实录
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh --lyrical mission --demo --rebuild > $null
if ($LASTEXITCODE -ne 0) { throw 'Lyrical 仿真未通过' }

# 已有对应地图时可以直接运行
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh --lyrical check-patrol
```

[巡检检查](../ros2_ws/check_patrol.py)和[网页仿真](simulation-navigation.md)共用任务状态机与 Nav2 参数。检查从原点开始，先验证 Route Server 返回三节点路线且预览时底盘静止，再让 Waypoint Follower 按序执行两站。BT Navigator 调用 Smac State Lattice 和全向 MPPI，速度经过 Velocity Smoother 与 Collision Monitor 后驱动 MuJoCo。两处均显式设置横向速度和加减速范围。

成功后查看 `patrol/result.json`，其中包含路线、入站朝向、到站反馈、漏站数、接触次数、终点误差和三段速度峰值。自动朝向由 Smac 选择。前进占比仅供比较，验收检查每段速度链有平移响应、无漏站、无接触和终点误差。批量对照使用独立的[回环域 76](navigation-bench.md)。测试使用随包附带的全向运动基元和到站等待任务，仅验证仿真链路。真机运动基元、避障停止距离和拍照任务需另行验证。

## 可验证的结果

工作目录为 `.cache/ros-lab/runtime`。程序每次按实验模式覆盖同名派生结果，保留原始录包。先完成建图再运行定位。

| 模式 | 实际处理 | 结果 |
| --- | --- | --- |
| mapping | 以加噪地标做二维 ICP 估计，独立合成房间射线，发布 /clock、/odom、/scan 和 TF，启动 SLAM Toolbox | room.pgm、room.yaml、mapping-report.json |
| localization | 重载上一步的地图，使用偏移起点的扫描和有误差的初始位姿，启动 Map Server、AMCL、Nav2 全局代价地图及 NavFn | localization-report.json、preview.json |
| 错误排查 | 节点日志位于工作目录，按进程名分别保存 | 检查 amcl.log、planner_server.log、async_slam_toolbox_node.log 等 |

变换分工见[接口说明](ros2-integration.md)。地标扫描有已知参考，估计器用无序点集做逐帧配准。房间真值用于生成传感器观测。不从真值发布里程计。这里用于验证软件连接、地图读写和路径规划，不模拟真实 IMU、畸变、足端滑移或外参误差。启动时保持第一帧，再循环闭合测试轨迹。虚拟扫描在 base_footprint 投影，virtual_scan 为同原点的别名，180 个方向覆盖一周。

定位试验使用初值提示，不验证全局自动重定位。程序检查连续的 AMCL 更新、最近一次消息的仿真时间与协方差。阈值只用于固定测试场景。通过后仅请求 [ComputePathToPose](https://github.com/ros-navigation/navigation2/blob/humble/nav2_msgs/action/ComputePathToPose.action)，检查动作状态、坐标系、路径长度及终点误差。没有启动控制器、行为树执行器或设备写入端。检查失败请查看本次退出状态，避免使用以往的成功报告。

## 原生消息适配与本地录包核验

`cdr` 执行两项原生消息测试，不创建 ROS 节点。附加已完成的单文件 SQLite 录包目录时，读取 PointCloud2 和 Imu，按设备时基计算覆盖并统计有限坐标。使用只读 SQLite 连接，仅读取静止文件，不支持正在写入的录包。下列命令仅在两份本地样本存在时使用。

```powershell
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh cdr sensor-recordings/as2-20261212T140115-180748Z sensor-recordings/as2-20261212T140421-856784Z
```

[原生转换](../ros2_ws/src/as2_localization/as2_localization/messages.py)接收 camera_init → body 里程计与同时间、已去畸变的传感器坐标点云。调用方必须提供 T_body_base、T_base_lidar、雷达坐标系名、投影参数与扫描周期。矩阵把子坐标映射到父坐标。时刻不匹配时拒绝转换，首帧或上一帧间隔超过 250 ms 时仅返回水平 TF 和扫描，速度未知时省略里程计。虚拟扫描与 base_footprint 重合。测试输入来自构造的 ROS 消息，不向历史录包填入模拟外参，也未估算硬件协方差。

## 尚未满足的真机条件

[禾赛 FAST-LIO 输入检查](../script/experiments/prepare-lio.py)只准备独立文件。上面两份短样本的点云不连续；本页的 ROS 建图和导航场景使用合成数据。另有[真实移动录包实验](development-progress.md)，独立起点重定位、安装外参与速度校验仍需现场验证。
