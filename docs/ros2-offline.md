# ROS 2 离线定位与路径实验

从 Windows 仓库根目录执行。仅用本机 WSL2 Ubuntu x86-64 和 [RoboStack](https://robostack.github.io/GettingStarted.html) Humble。实测 Ubuntu 24.04.2 的 WSL2 用户环境，未修改系统软件源、ROS 安装、硬件配置或网络。独立 Python 和主项目的 3.12 环境互不影响。机载发行版兼容性仍需单独验证。

## 安装和复现

本机已缓存归档。新电脑先确保 WSL 中有 Python 3.11+、Bash、flock、prlimit 和足够空间，首次按需取包。工具使用项目缓存与 WSL 私有临时目录。已准备时跳过第一条。

```powershell
wsl.exe -d Ubuntu --exec python3 ros2_ws/prepare.py --fetch
wsl.exe -d Ubuntu --exec bash ros2_ws/run-offline.sh check
wsl.exe -d Ubuntu --exec bash ros2_ws/run-offline.sh build
wsl.exe -d Ubuntu --exec bash ros2_ws/run-offline.sh cdr
wsl.exe -d Ubuntu --exec bash ros2_ws/run-offline.sh mapping
wsl.exe -d Ubuntu --exec bash ros2_ws/run-offline.sh localization
```

连续执行可用一条命令。任一步失败即停。

```powershell
wsl.exe -d Ubuntu --exec bash -lc 'set -e; for mode in check build cdr mapping localization; do bash ros2_ws/run-offline.sh "$mode"; done'
```

- `humble-linux-64.lock` 锁定归档 URL 与 SHA-256。首次下载前至少预留 3 GiB，缓存位于 `.cache/ros-lab/flat`。离线重建要求 WSL 的 `/dev/shm` 至少有 6 GiB 可用。磁盘缓存与临时解包目录共用归档，无需 Docker。
- WSL 重启会清除内存目录。启动脚本校验锁文件并在需要时从缓存恢复。没有 `--fetch` 时缺包即报错。已缓存包损坏时拒绝覆盖。colcon 重建成功后方能使用新源码。若首次构建报告跳过字节码，这是主动关闭 pyc 的结果。
- 实验只使用本机回环，ROS_DOMAIN_ID=74，ROS_LOCALHOST_ONLY=1，CycloneDDS 禁用组播且只添加本机发现地址。请勿把真实数据桥接进此域。运行锁防止本项目同时启动两套 map → odom 发布者。节点结束时自动回收，前台可用 Ctrl+C 中止。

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
wsl.exe -d Ubuntu --exec bash ros2_ws/run-offline.sh cdr sensor-recordings/as2-20261212T140115-180748Z sensor-recordings/as2-20261212T140421-856784Z
```

[原生转换](../ros2_ws/src/as2_localization/as2_localization/messages.py)接收 camera_init → body 里程计与同时间、已去畸变的传感器坐标点云。调用方必须提供 T_body_base、T_base_lidar、雷达坐标系名、投影参数与扫描周期。矩阵把子坐标映射到父坐标。时刻不匹配时拒绝转换，首帧或上一帧间隔超过 250 ms 时仅返回水平 TF 和扫描，速度未知时省略里程计。虚拟扫描与 base_footprint 重合。测试输入来自构造的 ROS 消息，不向历史录包填入模拟外参，也未估算硬件协方差。

## 尚未满足的真机条件

[禾赛 FAST-LIO 输入检查](../script/prepare-lio.py)只准备独立文件。真实运动轨迹、雷达型号与外参、连续时基、速度校验和实验室重定位仍需真实数据。两份现有样本均不连续。现有地图和路径只能解释为合成环境的 ROS 运行结果。
