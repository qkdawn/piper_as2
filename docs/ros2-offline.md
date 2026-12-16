# ROS 2 离线定位与路径实验

从 Windows 仓库根目录执行。工作台与独立导航页共用专用 WSL2 发行版 `AS2-ROS2`，无需切换默认 Ubuntu。Ubuntu 24.04 x86-64、[RoboStack](https://robostack.github.io/GettingStarted.html) Lyrical 和 MuJoCo 保存在 `D:\EmbodiedAI\WSL\AS2-ROS2\ext4.vhdx`，与 Windows Python 和机载系统分开。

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

使用同一 Linux 用户 ubuntu。当前只维护 Lyrical 离线环境。`--lyrical` 可省略。首次安装需要预留 6 GiB，下载归档位于 `.cache/ros-lab/flat`。依赖由 [Lyrical 锁文件](../ros2_ws/lyrical-linux-64.lock) 校验，安装通过检查后再切换环境。工作台使用域 75，批量评测使用域 76，均绑定 IPv6 回环接口并禁用组播。

```powershell
wsl.exe -d AS2-ROS2 --exec python3 ros2_ws/prepare.py --fetch
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh check
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh build
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh cdr
```

### Lyrical 双站巡检

先按[构建说明](fastlio-build.md)准备 FAST-LIO2 节点。安装目录为 `~/.local/share/as2-ros/lyrical/current/ros`，实验目录为 `.cache/ros-lab/lyrical/runtime`。以下重建命令会更新当前场景的工作地图和实录，已有数据请先归档。

```powershell
# 首次生成仿真地图，或场景变化后重建。此命令会更新 Lyrical 的实录
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh --lyrical mission --demo --rebuild > $null
if ($LASTEXITCODE -ne 0) { throw 'Lyrical 仿真未通过' }

# 已有对应地图时可以直接运行
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh --lyrical check-patrol
```

[巡检检查](../ros2_ws/check_patrol.py)和[网页仿真](simulation-navigation.md)共用任务状态机与 Nav2 参数。检查从原点开始，先验证 Route Server 返回三节点路线且预览时底盘静止，再让 Waypoint Follower 按序执行两站。BT Navigator 调用 Smac State Lattice 和全向 MPPI，速度经过 Velocity Smoother 与 Collision Monitor 后驱动 MuJoCo。两处均显式设置横向速度和加减速范围。

成功后查看 `patrol/result.json`，其中包含路线、入站朝向、到站反馈、漏站数、接触次数、终点误差和三段速度峰值。自动朝向由 Smac 选择。前进占比仅供比较，验收检查每段速度链有平移响应、无漏站、无接触和终点误差。批量对照使用独立的[回环域 76](navigation-bench.md)。测试使用随包附带的全向运动基元和到站等待任务，仅验证仿真链路。真机运动基元、避障停止距离和拍照任务需另行验证。

## 建图和重载验证

在 WSL 内运行 `python3 ros2_ws/check_survey.py`，使用临时目录验证无图启动、建图、重载及拒绝纯栅格地图。使用 `bash ros2_ws/run-offline.sh nav-bench T01` 检查基于点云的定位和导航。更多用例见[导航评测](navigation-bench.md)。

## 原生消息适配与本地录包核验

`cdr` 执行两项原生消息测试，不创建 ROS 节点。附加已完成的单文件 SQLite 录包目录时，读取 PointCloud2 和 Imu，按设备时基计算覆盖并统计有限坐标。使用只读 SQLite 连接，仅读取静止文件，不支持正在写入的录包。下列命令仅在两份本地样本存在时使用。

```powershell
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh cdr sensor-recordings/as2-20261212T140115-180748Z sensor-recordings/as2-20261212T140421-856784Z
```

[原生转换](../ros2_ws/src/as2_localization/as2_localization/messages.py)接收 camera_init → body 里程计与同时间、已去畸变的传感器坐标点云。调用方必须提供 T_body_base、T_base_lidar、雷达坐标系名、投影参数与扫描周期。矩阵把子坐标映射到父坐标。时刻不匹配时拒绝转换，首帧或上一帧间隔超过 250 ms 时仅返回水平 TF 和扫描，速度未知时省略里程计。虚拟扫描与 base_footprint 重合。测试输入来自构造的 ROS 消息，不向历史录包填入模拟外参，也未估算硬件协方差。

## 尚未满足的真机条件

[禾赛 FAST-LIO 输入检查](../script/experiments/prepare-lio.py)只准备独立文件。上面两份短样本的点云不连续；本页的 ROS 建图和导航场景使用合成数据。另有[真实移动录包实验](development-progress.md)，独立起点重定位、安装外参与速度校验仍需现场验证。
