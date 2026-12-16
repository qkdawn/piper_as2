# Lyrical 本机 MPPI 耗时测量

锁定的 Nav2 1.5.2 未启用 [BENCHMARK_TESTING](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_mppi_controller/src/controller.cpp)。独立的 [TimedMPPI](../ros2_ws/timed_mppi.cpp) 实现同一 nav2_core::Controller 接口，由 pluginlib 加载原版 MPPIController 并原样转交生命周期、路径、限速、取消和计算请求。控制器之外的进程不加载扩展。仅用于本地隔离仿真。

## 构建与启用

先完成 Lyrical 离线依赖准备。使用具备 C++20 编译器、标准库和 libc 开发头的 AS2-ROS2 发行版，在仓库根目录运行。脚本只在 .cache/ros-lab/lyrical 写入独立覆盖目录与 timing-active 指针，不改 ROS 安装或系统配置。可用 CXX 指定编译器路径，附加选项原样传给编译器。

```powershell
wsl -d AS2-ROS2 -- bash ros2_ws/build-timing.sh
wsl -d AS2-ROS2 -- bash ros2_ws/run-offline.sh --lyrical nav-bench T01 T02
wsl -d AS2-ROS2 -- env AS2_MPPI_TIMING=0 bash ros2_ws/run-offline.sh --lyrical nav-bench T01 T02
```

本机无系统 g++，验证时从 Ubuntu Noble 的 apt 索引下载 g++-13-x86-64-linux-gnu、gcc-13-x86-64-linux-gnu、libstdc++-13-dev、libgcc-13-dev、libc6-dev、linux-libc-dev、libmpc3、libisl23、libmpfr6，用 dpkg-deb -x 解包到 WSL 临时 sysroot。以该目录内 x86_64-linux-gnu-g++-13 为 CXX，传 --sysroot，使用原系统 glibc 运行库和 Lyrical ROS 依赖链接。临时工具链不是运行依赖。

默认仅 nav-bench 自动选用已有构建。对单次 WSL 启动使用 AS2_MPPI_TIMING=1 强制启用，0 禁用。交互工作台默认仍用原控制器。加载时比对实际 ROS 前缀、Lyrical 锁、插件源码和 .so 的 SHA-256。摘要变动后自动模式回退，强制模式报错。文件损坏或插件无法加载时重新构建或显式禁用后再试。每个批次的 localization.yaml 保留实际 plugin 标识。

## 指标解释

- 在底层 computeVelocityCommands 成功调用前后读取 steady_clock，按纳秒写入 controller_server.log 的 AS2_MPPI_NS 行。计时边界包含 MPPI 内部发布，不包含代理日志、控制器服务器的 TF 查询、平滑器、监控、通信及仿真步进。日志输出会有少量额外开销，比较各组时使用相同开关。
- 每次任务从启动时的日志偏移开始累计。controlSamples 为成功调用样本数，controlP50Ms、controlP95Ms、controlP99Ms 使用 NumPy 线性插值，单位毫秒。controlTimeouts 只统计一次计算耗时严格超过一个控制周期的次数，10 Hz 时为 100 ms。无测量时分位数与超周期数为 null，抛出异常的调用不计入。
- 完整服务器循环另看报告中的 missedRateWarnings，统计官方控制器日志的未达频率警告。警告受日志行为影响，不应当作完整计算耗时分布。controlHz 是速度输出接收频率。

2026-12-16 独立回环验证 T01、T02 均到站，分别取得 31、67 个成功样本。T02 的 P50、P95、P99 为 0.309、1.003、3.102 ms，计算超周期和服务器未达频率警告均为零。样本来自平面仿真，不能推断机载延迟。
