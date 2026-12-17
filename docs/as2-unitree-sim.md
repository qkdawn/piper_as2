# 宇树 AS2 C++ 隔离仿真

仅用于本机 WSL 试验。网页仿真任务通过 `ros2_ws/run-unitree.sh mission` 使用 C++ 底座。平面底座仍可用于对照。运行入口 `ros2_ws/run-unitree.sh` 为 ROS 2 和 SDK2 创建只有 lo 的独立网络命名空间。网页 ROS 2 使用域 75，评测使用域 76，C++ SDK2 使用域 102。SDK2 的 libddsc 与 ROS 2 分属两个进程。不需要网卡、真实设备、机器人地址或机载服务。

## 构建

在 AS2-ROS2 发行版内，从项目根目录执行。使用已有 Lyrical 环境、MuJoCo 4.1.0、x86-64 Linux、支持 C++17 的编译器和本机缓存。构建脚本从以下两个仓库提取指定版本，无需修改上游工作树。

| 本地缓存 | 上游 | 提交 |
|---|---|---|
| .cache/unitree-mujoco-official | [unitree_mujoco](https://github.com/unitreerobotics/unitree_mujoco/tree/1eb6642e3f3fdfb7fb13a9794fd6a2dd93ea0e7d/simulate) | 1eb6642e3f3fdfb7fb13a9794fd6a2dd93ea0e7d |
| .cache/unitree-sdk2-cpp | [unitree_sdk2](https://github.com/unitreerobotics/unitree_sdk2/tree/b7fec6020eb93d4c059a6edf19905e12a75a8d3d) | b7fec6020eb93d4c059a6edf19905e12a75a8d3d |

本机需要已有 [Walk 策略适配器](../script/experiments/as2_walk.py)、[本地权重及来源说明](as2-gait-response.md)。权重不随仓库分发。将 ONNX Runtime 的 CPU 版本装在独立目录，避免替换 ROS 的 NumPy。临时目录清理后需重建。此机的编译器及 sysroot 在 /tmp/as2-timing-check/sys。

```bash
export AS2_UNITREE_PREFIX=/tmp/as2-unitree-cpp
p=$HOME/.local/share/as2-ros/lyrical/current/ros
"$p/bin/python" -m pip install --no-deps --target "$AS2_UNITREE_PREFIX/python" onnxruntime==1.32.0
sys=/tmp/as2-timing-check/sys
CXX="$sys/usr/bin/x86_64-linux-gnu-g++-13" LD_LIBRARY_PATH="$sys/usr/lib/x86_64-linux-gnu" \
  bash ros2_ws/build-unitree.sh --sysroot="$sys" -Wl,-rpath-link,/usr/lib/x86_64-linux-gnu
bash ros2_ws/run-unitree.sh response
unset AS2_MEMORY_DIR AS2_SAM_SURVEY AS2_EKF
export AS2_RTAB_SURVEY=1 AS2_MPPI_TIMING=1
bash ros2_ws/run-unitree.sh --handoff T09
bash ros2_ws/run-unitree.sh T01
AS2_EKF=lio bash ros2_ws/run-unitree.sh T01
AS2_EKF=fusion bash ros2_ws/run-unitree.sh T01
```

## 数据链路与验证边界

- 从官方 simulate/src/main.cc 提取 PhysicsLoop，去掉图形窗口、拖放、弹力带、墙钟休眠，使用单步分支。每个物理步之前同步调用官方 G1Bridge::run，AS2 由官方 ResolveIdlType 选择 unitree_hg。用已收到的低层指令驱动 12 个关节。1 kHz 动力学，50 Hz 策略，10 Hz 导航。初始站姿之后不写根关节位姿。
- 策略从 SDK2 LowState 取关节角、角速度、IMU 四元数及角速度。关节目标及 PD 增益经 LowCmd 返回官方桥。HighState 的 frame_pos 和 frame_vel 为仿真状态，未订阅。机身速度来自 MuJoCo 在 IMU 位置的 velocimeter，融合测试另加噪声与采样延迟。不能据此推断实机运动状态与 LIO 的独立性。
- JT128 每帧 360×128 束，按 5 ms 采样段记录逐点时间戳，同步采集 IMU。使用机身 IMU 处的虚拟共址雷达，用启动静止段加速度对齐重力。投影使用站立点云测得的名义高度 0.342 m，忽略步态升沉，未校准真机安装外参。大型静态场景将原盒壁面合并为 MuJoCo 三角网格加速求交，碰撞仍用原盒体。保留活动箱体。场景地面是平面，不验证真实坡道、碎石或负载。
- SDK2 的状态和命令都在同一隔离进程内收发，不模拟无线传输。已知的站立晃动会使要求累计行程严格为零的旧用例失败。传感器和评分使用不同数据，评测不会给定位器发送真实位姿。
- 选用其他实验模式见[后端与滤波对照](navigation-backends.md)。选择底座不会替换网页、部署入口或已有地图。新建图缓存按底座分开。

## 四足评分 as2-free-2

仅用于本机平地动力学试验。程序先记录 Nav2 决策和三层速度话题，再记录实际送给策略的速度输入。另由 C++ 每 5 ms 记录位姿、足端中心、接地标志及接触点切向速度，保存于 scoring.npz，仅在评分阶段读取。不能把 IMU、里程计或规划轨迹当作真实运动。固定地图重定位没有启动位姿提示，连续建图交接另标 continuity。

| 任务 | 核验内容 |
|---|---|
| T01–T04 | 前进、横移、斜行、倒退。比较机身系实际速度与策略输入，记录横向与反向运动 |
| T05、T11 | 原地旋转及带终点角度的移动。用连续展开的航向差检查净转向，累计角度仅供诊断。原地旋转另看中心最大漂移 |
| T06、T07、T08 与两条附加窄道 | 转角和不同宽度通道。区分路径无效、跟踪无进展和原生碰撞监控动作。扫描净空并非实际网格间最短距离 |
| T09、T10 | 初始有障碍、行走途中出现和撤走障碍。重建、保存并交接地图，记录停车和恢复 |
| T12、T13 | 循环多点巡检及暂停、人工接管和恢复，核对阶段、完成数与最终误差 |
| T14 | 拒绝不可达目标，同时核查意图和身体运动 |
| 普通地图巡检 | 各三次，独立位置评分。定位误差、到站误差和控制周期分开报告 |

运动任务沿用到达、无故障、无接触、真值终点误差小于 0.28 m、指定朝向误差小于 0.22 rad。Nav2 自身 0.032 m、0.12 rad 到达判断使用定位坐标，与外部评分相互独立。未另加运动门控。机身升沉取 z 极差，俯仰和横滚取绝对峰值。速度 RMSE 比较每 100 ms 机身系均速和当期策略输入。每次非零转零后，记录到下次非零前的最大水平偏离和首次整周期均速小于 0.02 m/s 且角速度绝对值小于 0.02 rad/s 的延迟。最后不满一周期或未停稳标为缺测。50 Hz 步态的瞬态不等于整周期均速。墙钟按同一控制段的消息到达时间计算，另计仿真时间漏拍、控制器超时和 110/120 ms 以上间隔。未完整闭合的控制段缺测，不能视为零。

旧 T14 要求指定拒绝结果、无碰撞、累计路程严格为零。新版本要求相同拒绝结果、三层话题无非零指令、实际策略输入一直为零，同时拒绝后继续观察 5 s。四足持续支撑，无环境碰撞。机身水平最大偏离和净位移各 4 mm，航向最大变化 15 mrad，足端中心偏离和支撑期累计移动各 46 mm，平移加转动外缘位移上界 11 mm。取默认接触模型六次独立零指令启动、每次 11 s 内所有 5 s 窗口按 100 ms 滑动所得最大值，向上取整至毫米或毫弧度。另按现有规划半径减去 [扫掠半径](as2-envelope.md) 作为独立的保守几何预算，分别检查外缘位移上界、足端中心偏离和单足累计接触滑移，取两种判据中更严者。接触滑移积分使用固定地面处的足端刚体速度，包含角速度引起的分量。

这些是仿真筛查参考，缺少 AS2 实机同步足端、接触力和外部位姿记录，不是硬件容许值。保留默认接触的测量作为对照。C++ 候选使用 [MuJoCo NoSlip](https://mujoco.readthedocs.io/en/stable/modeling.html) 两次摩擦后处理迭代抑制数值滑移，未修改摩擦系数，仍按已固定的参考值报告，未按复测数据重设。速度、制动与姿态数据未获实机标定，作为诊断项。
