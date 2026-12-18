# 本机导航组件对照

仅限 `AS2-ROS2` 的隔离仿真。所有开关默认为关闭。网页、部署和机载驱动不读取这些选项。不要把候选地图覆盖到已有地图目录。

## KISS-Matcher-SAM

沿用现有禾赛 FAST-LIO2 和 JT128 仿真。在 [MIT-SPARK 的 ROS 后端](https://github.com/MIT-SPARK/KISS-Matcher/tree/8b58b118e00c7a5a22448741f8d956d638a44ae2/ros) 上编译配对输入适配器，不启动另一套 LIO。在仓库根目录运行。依赖已有 Lyrical 前缀、FAST-LIO2、PCL 1.14、Eigen、GCC 13 和能提供 GTSAM 4.2、Boost 1.83、TBB 的本机 Noble/Jazzy 解包目录。构建脚本从本地 Git 对象读取指定提交，不下载、安装或修改系统包。

| 本地路径，相对 SAM_SRC | 仓库 |
|---|---|
| . | [KISS-Matcher](https://github.com/MIT-SPARK/KISS-Matcher) |
| sg | [small_gicp](https://github.com/koide3/small_gicp) |
| robin | [ROBIN](https://github.com/MIT-SPARK/ROBIN) |
| pmc | [pmc](https://github.com/MIT-SPARK/pmc) |
| xenium | [xenium](https://github.com/mpoeter/xenium) |

```bash
export SAM_SRC="$PWD/.cache/sam-upstream"
export RTAB_ROOT=/tmp/as2-rt
export PCL_ROOT=/tmp/as2-timing-check/lidar/dest/usr
sys=/tmp/as2-timing-check/sys
CXX="$sys/usr/bin/x86_64-linux-gnu-g++-13" LD_LIBRARY_PATH="$sys/usr/lib/x86_64-linux-gnu" \
  bash ros2_ws/build-sam.sh --sysroot="$sys"
unset AS2_MEMORY_DIR AS2_RTAB_SURVEY AS2_SAM_SURVEY AS2_EKF
AS2_SAM_SURVEY=1 bash ros2_ws/run-offline.sh --lyrical nav-bench --handoff T09 T10
AS2_RTAB_SURVEY=1 bash ros2_ws/run-offline.sh --lyrical nav-bench --handoff T09 T10
```

这两个命令会各自重新建图。比较完全相同的输入时，只采集一次通过关键帧筛选的流，分别送给两台后端。每帧为小端 5 个 float64（时间秒、x、y、yaw、点数），随后是紧凑 float32 XYZ。时间取 FAST-LIO 原始配对戳，调平点云在机体局部坐标中。适配器把 XYZ 变到 odom，用同戳平面姿态和 XYZI 调用上游 PoseGraphManager。没有反射率输入，I 为 0。保留原始里程计增量、近邻候选、配准和 iSAM2。按测量时间每隔至少 0.5 秒搜索一次，使用原库候选抽样。未接外部回环检测器，禁用后端 TF、订阅和自动保存。

上游配置里的 90 秒最小回环间隔长于这些短路线。对照模式使用现有 0.08 米或 0.12 弧度关键帧条件，SAM 不再二次按 1.5 米抽帧。配准体素 0.08 米，近邻半径 1 米，回环时间差 10 秒，局部配准 2 线程。保留原厂匹配内点门槛。直接运行 manager，不再对上游接受的回环做二次否决。RTAB-Map 的最大修正、对应比例与优化误差采用上游默认值。

仿真中 Nav2 直接验证和跟踪规划路径，使用原生到站结果。点云定位仍使用项目的 ICP 匹配器，返回得分最高的解，重复结构可能误定位。仿真碰撞保留实际接触，不回滚运动。用独立评分判断路径和到站误差。

临时扫描仅用于本次导出。仿真预览沿用已有投影，结束后用优化位姿重新生成 6.5 厘米点云和 5 厘米栅格，校验指纹。session.txt 中的 pending 表示最后一次更新后仍有回环待优化。点云地图加载与持续定位沿用原定位器。候选无长期数据库和跨次续图接口，不支持与 AS2_MEMORY_DIR 共用，禁止用于替换长期地图。

## robot_localization

需要当前 Lyrical 前缀已有 robot_localization 的 ekf_node。按相同地图和任务分别启动，每条命令结束后再执行下一条。

```bash
unset AS2_SAM_SURVEY AS2_EKF AS2_MEMORY_DIR
export AS2_RTAB_SURVEY=1
bash ros2_ws/run-offline.sh --lyrical nav-bench T02 T07 T08-narrow
AS2_EKF=lio bash ros2_ws/run-offline.sh --lyrical nav-bench T02 T07 T08-narrow
AS2_EKF=fusion bash ros2_ws/run-offline.sh --lyrical nav-bench T02 T07 T08-narrow
AS2_EKF=slip bash ros2_ws/run-offline.sh --lyrical nav-bench T02 T07 T08-narrow
```

EKF 只在固定地图定位阶段运行。lio 使用 FAST-LIO 平面 x、y、yaw。fusion 另用 MuJoCo 机身 velocimeter 的 vx、vy，不读取控制指令、仿真位姿、关节速度或重复输入 IMU。每次扫描开始和中间各采样一次，按原始采样时间戳在扫描结束时交付。噪声种子 20261217，标准差假设为位置 0.03 米、航向 0.02 弧度、速度 0.08 米每秒。slip 每 4 秒有 1 秒将速度观测放大 30%，仅模拟测速偏差。

滤波器使用独立时钟和话题，不广播 TF。只接受同戳 odom 到 base_footprint 输出，定位器和 Nav2 共用滤波后的姿态与速度。未通过同步检查即中止。ekf.json 记录最近 2048 个时间点的纳秒戳、原始与融合 x/y/yaw、融合 vx/vy/wz 和处理时间毫秒。机载 SportModeState 的参考系、时间、协方差与 LIO 独立性仍未核实。

## 机载 EKF

机载导航独立使用 [ekf.yaml](../onboard/ekf.yaml)，不读取仿真开关。加载地图且具备机身安装标定时，nav_sensors 将调平并换算至底盘的 FAST-LIO 位姿与协方差发到 /as2_nav/lio_odom。robot_localization 只取 x、y、yaw，独占 /odom 和 odom → base_footprint。未重复融合差分速度、IMU 或 SportModeState。Locator 继续使用原始同戳点云和位姿做地图配准。传感器超时后 EKF 可以继续预测，不能以 /odom 有输出判断雷达仍有新数据。

机载 Lyrical ARM64 运行库独立安装在 ~/as2_platform/nav-ekf-8244f93b/ros，仅滤波进程追加该前缀。重建时用 micromamba create -p 指向该目录，使用以下两个 linux-aarch64 包生成的 @EXPLICIT 锁文件，保持既有 Nav2 环境不变。发布校验检查 ekf_node 和动态链接依赖。

| 来源及包名 | SHA256 |
| --- | --- |
| robostack-lyrical/ros2-robot-localization-3.10.0-np2py314h642dfdb_30.conda | 8244f93b3fa233fbec403497d12fd17f4a8592833fd1b6c7a473bd4ff890b1e0 |
| conda-forge/geographiclib-cpp-2.7-hfefdfc9_0.conda | 6fe8f80c7fa545c24e3830982bc41a0b02bf101c7bc91955b6db6a22dcfcf30b |
