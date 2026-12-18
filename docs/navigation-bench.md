# Lyrical 全向导航实验

只在 AS2-ROS2 的本机 Cyclone DDS 回环运行。批量进程使用域 76 和独立工作目录，并同时锁定域 75，避免与网页仿真或原有检查并发。以仓库根目录为起点，先准备[锁定的 Lyrical 依赖](ros2-offline.md)和室内场 SLAM 地图。批量测试不接入设备或网页控制权。

当前只运行 [FAST-LIO2](fastlio-navigation.md)。旧二维对照批次只供历史查阅，窄道与评分方法见[历史精度回归](navigation-precision.md)，上一轮见[配对与终点复测](navigation-latency.md)，当前结果见[UDP 与控制节拍复测](navigation-udp.md)。

## 复现

```powershell
$launch = @('-d','AS2-ROS2','--exec','bash','ros2_ws/run-offline.sh','--lyrical','nav-bench')
wsl.exe @launch --repeat 2 T02 T04
wsl.exe @launch --handoff T09 T10
wsl.exe @launch T01 T02 T03 T04 T05 T06 T07 T08 T08-medium T08-narrow T11 T12 T13 T14
wsl.exe @launch --candidates T03
wsl.exe @launch --scaling 3 --reason "Test inflation gradient in constrained corridor" --repeat 2 T08-narrow
```

每次打印批次目录。结果位于 `.cache/ros-lab/lyrical/bench/runtime/<批次名>`。批次内保存启动选项、Git 版本、依赖锁和源文件摘要、每次启动的 YAML、地图原件与指纹、预览代价图、日志、轨迹和报告。单例异常不会跳过后续用例，存在未通过项时批次退出码为 1。使用 `wsl.exe @launch --restore <批次名>` 在源码及锁摘要一致时重跑选项，输出新批次。需同时核对地图 id，切换地图后不能直接比较。用 `--profile C` 取消候选参数，工作台不会读取实验覆盖。MPPI 采样和 WSL 调度仍可能有波动。

```powershell
.\.venv-dds310\Scripts\python.exe script/benchmarks/nav-report.py <批次名1> <批次名2> --html .cache/nav-comparison.html
```

附加 `--catalog` 会向当前本地资源库追加已执行的结果，重复导入会产生多条记录。用 AS2_RESOURCE_HOME 可指定独立目录。仅导入含定位轨迹的批次，跳过预览即拒绝的任务。轨迹回放使用定位坐标，真值只在离线报告中用于测量。工作台直接执行的巡检仍经原有记录流程自动保存。速度记录按仿真接收时刻排列，资源库最多 4096 条，超限标记 truncated，完整批量数据保留在 trace.json。每帧依次为 tick、状态、真值 x/y/yaw、机身 vx/vy/wz、定位 x/y/yaw。每 tick 为 0.1 s。

## 配置依据

依据本机 Nav2 1.5.2 安装头文件及相同版本的 [MPPI 优化器](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_mppi_controller/src/optimizer.cpp)、[PathAngleCritic](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_mppi_controller/src/critics/path_angle_critic.cpp)、[PreferForwardCritic](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_mppi_controller/src/critics/prefer_forward_critic.cpp) 和 [Smac Lattice](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_smac_planner/include/nav2_smac_planner/smac_planner_lattice_impl.hpp)。官方示例的参数集未作为源码默认值。

| 项目 | 1.5.2 源码默认 | 当前选择与原因 |
|---|---|---|
| Smac | DEFAULT 目标朝向 | 随包 5 cm、0.5 m 转弯半径、16 朝向 Omni 示例基元。全局代价图 5 cm，局部图 2 cm，依据见下方窄道对照。自动预览使用第二个 ALL_DIRECTION 插件，定向点保持原角度 |
| MPPI | diff_drive，vx ∈ [−0.35, 0.5]，vy 上限 0.5，角速率 1.9 | OmniMotionModel，vx 按默认，vy 上限 0.25，角速率 1.4。保留室内仿真上限 |
| 加速度 | x/y ±3，角加速度 3.5 | x/y ±1.5 m/s²，角加速度 2.5 rad/s²。与平滑器共用数组。旧 ay_min 隐式为 −3。物理响应受惯性和限力影响 |
| 预测 | 0.05 s × 56，1000 条 | 0.1 s 与 10 Hz 底盘步长同步。预测 24 步，每周期 2000 条候选。2.4 s 内最大平移约 1.34 m，位于 5 m 局部窗口内。未证明采样数最优 |
| 运动方向 | PathAngle 权重 2.2，角阈值 0.785398，PreferForward 权重 5 | 取消 6、0.20、12 的覆盖。三项方向相关评价器的距离阈值由 0.40 恢复 0.50 m，vy_std 从 0.14 恢复 0.20 |
| 优化器 | temperature 0.3，gamma 0.015，iteration_count 1 | 不覆盖，保留官方滤波、噪声与 cost_power |
| 障碍物 | 膨胀半径 0.55 m，缩放 10 | 保留 0.86 m 与 4，近壁留出连续梯度。碰撞监控以半径约 0.557 m 的 CheckBase 保护。详见[扫掠测量](as2-envelope.md) |
| 到站 | SimpleGoalChecker 0.25 m、0.25 rad | 使用 0.032 m、0.12 rad，持续检查位置，按原目标复核定位结果。自动目标不按人工方向评分 |
| 超时和进度 | 平滑器 20 Hz、1 s | 保留 10 Hz、0.5 s，进度检查 12 s 内移动 0.16 m，支持低速和原地调整。保留 BT 冷启动超时、激光超时、任务心跳与接管保护 |

以下为历史对照，当前版本不再加载旧源码。A 从 f4852b3 加载历史任务、巡检和控制参数，沿用同一个当前仿真底盘与隔离启动器。B 开放全向能力并对齐限幅，保留旧方向权重和采样标准差。C 使用恢复后的参数。历史单点 API 没有空朝向，横向和后方对照都显式指定 0°。对照使用官方 navigate_w_replanning_time.xml，无额外恢复分支。定向补测后用下述行为树保留连续角度。恢复次数取 NavigateToPose 的累计反馈，分站去重。早期批次未启用计时，P50/P95/P99 记为不可用。新批次可用[本地计时插件](mppi-timing.md)测量原版 MPPI 的成功调用。missedRateWarnings 是控制器日志中的频率警告数，不等同于完整超时次数。

## 场景与指标

T01–T05 依次检查前进、横向、斜向、后方目标与原地旋转。T06、T07 是独立直角和连续反向转弯通道。T08 的通道宽 1.60、1.35、1.15 m。T09 放置中央障碍，T10 行进中临时加入再撤走。T11 指定 −90°，T11-angle 补测非基元角。T12 双站两圈。T13 暂停、短距离人工接管、停稳与恢复。T14 目标在障碍物内部，预览拒绝且未移动才符合预期。矿井场景从工作台加载，使用通用单点和巡检流程。下文涉及矿井的记录来自历史版本。

新增场地通过独立 FAST-LIO2 采集生成点云和关联栅格。重载时检查地图指纹和场景。T09、T10 的对称场地使用建图结束后的静止交接。

报告将到站、真值误差、物理接触和进程异常分开记录。外部真值验收沿用 demo 的 0.28 m、0.22 rad 上界，任务目标检查仍使用较严的定位阈值。跟踪 RMSE 取定位点到当时全局折线的最近距离。最小间距是最短有效水平激光回波减规划圆半径。底盘首次物理接触即终止，contacts 计接触物理子步，collisions 计任务是否发生接触。控制频率来自接收时间，包含等待间隔。批次通过率含 T14 的预期拒绝，不能用作未知场景导航成功率。

## 2026-12-16 本机记录

横向与后方目标各重复两次，三组十二次全部到站，接触为零。下表取每组两次均值。横移和倒退按机身坐标累计，运动时间统计启动、运行和制动帧，误差使用最终真值位置。

| 目标 | 组 | 运动 s | 行程 m | 横移 m | 倒退 m | 累计转角 rad | 终点误差 cm |
|---|---|---:|---:|---:|---:|---:|---:|
| 横向 | A | 8.65 | 1.936 | 0.262 | 0.072 | 4.033 | 2.67 |
| 横向 | B | 8.15 | 1.907 | 0.905 | 0.037 | 3.282 | 6.80 |
| 横向 | C | 6.65 | 1.821 | 0.975 | 0.016 | 2.741 | 3.21 |
| 后方 | A | 9.40 | 1.654 | 0.222 | 0.020 | 6.400 | 1.42 |
| 后方 | B | 9.25 | 1.673 | 0.587 | 0.107 | 6.433 | 6.09 |
| 后方 | C | 8.30 | 1.513 | 0.878 | 0.319 | 5.202 | 3.82 |

批次 A-crghfv9s、B-n6bny05c、C-pv6qgke9。使用 C 的运动能力和评价器设置。相对 A，两种目标分别少用 2.00 s 和 1.10 s，平均位置误差增加约 0.54 cm 和 2.40 cm。后方目标仍可能大幅转身。未对算法规定前进占比，也未要求倒退或横移里程。样本少，不能推断总体成功率或单项评价器的因果效应。

C-5p7u07vi 在增加连续角度复核前运行 T01–T14、两档额外宽度和三套矿井。18 次到站，T14 按预期在预览拒绝且移动 0 m，未记录接触、循环频率警告或退出崩溃。三套矿井双站的真值终点误差依次为 7.30、0.60、3.30 cm。早期并发退出曾使 Collision Monitor 在清理发布者后仍处理速度回调。已先结束速度平滑器，推进独立仿真时钟以结束未决 TF 查询，等待监控节点完成停用再清理进程。

1.15 m 通道两侧相对停止圆各剩约 18 mm，小于半个栅格。上述批次有一次触发停车后通过，独立复跑 C-eoaa8pv0 和开启候选轨迹的 C-nu404ley 均触发 CheckBase 停车，随后末级速度超时。取 x=2.25 m 处全局代价图横截面，缩放系数 4 时中央四格为 92、75、75、92，改为 3 时为 94、80、80、94（OccupancyGrid 发布值）。候选批次 C-4r8bo_yy 两次均停车。未调整停止区或将候选值写入工作台。定位、横向偏差和离散化对这一宽度仍敏感，暂无引入自动寻优的证据。

### 到站复核和长路线

网页 Nav2 可以直接提交单点和多点。预览可选，巡检按顺序向 NavigateToPose 提交当前用户站点。普通点通过 PlannerSelector 的 FreeHeading 使用 ALL_DIRECTION。指定观察和返航朝向仍使用 GridBased。Smac 的 16 个朝向会量化非基元角度，历史批次 C-e10foucp 曾测到 0.25 rad 误差。每站按定位结果核对用户原目标与 goal_checker 的容差，自由朝向只核对位置。误差超限如实报出，不再拼接额外末点。

[runtime.py](../ros2_ws/src/as2_localization/as2_localization/runtime.py) 从已安装的 nav2_bt_navigator 加载普通导航树 navigate_to_pose_w_replanning_and_recovery.xml。载入路网时使用 navigate_w_routing_global_planning_and_control_w_recovery.xml，去掉大场地示例中的 3 m 覆盖，使用本机 RemovePassedGoals 插件默认半径（1.5.2 为 0.5 m）。路网引导节点和任务站点分开。两种树均保留官方恢复行为，恢复指令经速度平滑与独立碰撞监控。运行目录的 localization.yaml 记录实际树路径，带 -free 的文件用于自由朝向。历史测试中的自定义拼接、固定前视和站点预审不再用于 Nav2 正常执行。

网页 Unitree 仿真默认保留圆形保护配置。启动前选择 Nav2，勾选「试用裸机多边形轮廓与 CMU 地形感知」进入隔离实验。此开关仅用于无载荷 AS2，不覆盖 PiPER、其他附件或真机。189357 帧已有运动数据中对 31 个碰撞体及 17 个网格做正向运动学投影，向外取整到毫米得到前 469、后 476、左右各 306 mm。全局和局部代价图、MPPI 代价和轨迹验证共用原 CheckBase 外扩 80 + 70 mm 的矩形，前 619、后 626、左右各 456 mm。样本覆盖不能证明所有动作都在包络内。

在 WSL 中用 bash ros2_ws/install-cmu-stream.sh <live可执行文件> <PCL动态库目录> 安装现有 Terrain/Sim 的 CMU 核心流式适配程序和 PCL 1.14。实验依赖该外部构建产物。FAST-LIO 同帧点云与位姿交给独立工作线程，CMU 的相对地面高度生成命中和仅清除两类观测。ObstacleLayer 使用覆盖模式，只用实际观测更新代价，缺失回波不构造穿透射线。底图文件不变。独立停车仍读取 scan。离线 VoxelLayer 对照与此网页配置分开统计。

网页 Unitree CMU 实验使用 Nav2 的 CostmapScorer 和 ComputeAndTrackRoute 跟踪路网。道路碰撞监控请求重选，未找到替代边时仍由 ComputeRoute 和 Smac 核验同一通道内能否绕行。只对临时路网点调用 RemoveInCollisionGoals，先查中心的 INSCRIBED_INFLATED_OBSTACLE（253），再查轮廓。每次重规划都重新读取代价。用户站点在过滤后追加，路网跟踪完成后用 ComputePathToPose 走末段。恢复期间不调用整图清空。路网完成、规划出路径和控制器成功都不能代替原站点位置及指定朝向复核。

普通点使用 PositionGoalChecker，指定朝向使用 SimpleGoalChecker。PoseProgressChecker 能识别原地转向，跨越其角度基准的大幅往复摆动仍可能持续重置计时。FootprintApproach 按 Lyrical 示例向前预测 1.2 s，每步 0.1 s，复用 CheckBase 的扫描、轮廓和触发点数，独立 stop 保持不变。

普通点允许 Smac 在已有 12 cm 容差内规划。仅当导航动作成功且定位符合所选路径末点容差时记录就近停靠，界面单列原点、停靠点及偏差。指定朝向和返航按原目标验收。碰撞监控停车只提示当前状态，不能作为到站证据。

C-nn2o4oaj 首次重测该角度后，定位角误差为 0.101 rad，真值角误差为 0.092 rad。T11 的 −90° 目标真值角误差为 0.051 rad。角度未指定时 yawErrorRad 保持空值。

C-tfnf9yis 在修改终点拼接前已启用定位复核。三套场景按同一条观测走廊往返，共五站，未发生物理接触，未记录恢复或控制频率警告。

| 矿井 | 实际行程 m | 末帧真值误差 cm | 定位轨迹相对规划 RMSE cm |
|---|---:|---:|---:|
| MineXplore | 18.42 | 7.14 | 3.86 |
| PERSEPHONE | 18.29 | 4.66 | 3.20 |
| NIOSH SR | 18.48 | 1.13 | 3.73 |

行程包括重复路段，不能推断矿井全域通过性。独立的四足定姿验证见[扫掠与接触记录](as2-envelope.md)。[Unitree RL Mjlab](https://github.com/unitreerobotics/unitree_rl_mjlab/tree/9a8e1313c762e7f21ca9543950c8323a7d24e230/src/tasks/velocity/config/as2) 有 AS2 训练配置，本次未找到与本机模型匹配且经过验证的步行策略权重，未将动画关节角当成运动控制器。

### 终点更新后回归

C-nn2o4oaj 与 C-r2c8a4iy 覆盖 21 次，包括 T11-angle 的两次复测。19 次到站，T14 正确拒绝，T08-narrow 在 CheckBase 停车后超时。零物理接触，日志有 3 条控制频率警告，未出现进程段错误。T01 末帧真值误差约 15 cm，定位误差指标约 11 cm，需区分定位坐标的到站判定与独立测量的真值误差。两批加上此前五站矿井测试，23 条执行记录在独立资源库写入和读回，未写入日常使用的库。

本机运行 `python script/verify-offline.py` 通过，最后一次整套回归含 116 项前端测试，Python 主套件有 7 项跳过。增加终点行为树后另外复跑 19 项仿真单测和上述 ROS 批次。未连接真机。

## 局部栅格对照与独立验证

```powershell
foreach ($size in '0.05','0.02') {
    wsl.exe @launch --local-resolution $size --reason 'Measure near-wall tracking and stop frequency' --repeat 3 T08-narrow
}
```

单变量对照在里程计末步修正前运行。固定同一 SLAM 地图、规划圆、监控停止区、膨胀参数与全局网格。表中偏移为机身中心通过 x ∈ (1.5, 3) m 区段时，真值横向绝对偏移最大值，失败行只统计已行驶部分。

| AMCL 种子 | 5 cm 批次 | 偏移 mm | 2 cm 批次 | 偏移 mm |
|---:|---|---:|---|---:|
| 42 | C-m26f8469 | 24.99 | C-3g0_szra | 16.27 |
| 7 | C-og67d375 | 24.65 | C-0bwfw3iz | 19.01 |
| 89 | C-8xdbsdv6 | 20.33 | C-ea3kdq_a | 11.44 |

5 cm 三次均监控停车后超时，2 cm 三次到站，其中种子 7 有一次短暂停车。先导批次 C-20ytkhhu 另有三次通过。由此只在 Lyrical 局部图使用 2 cm 网格，Smac 仍使用原 5 cm 全局图和匹配基元。局部图格数为原先的 6.25 倍。B 保留原网格，对照 C 时显式指定 5 cm。估计和真值不能互换，监控区边界也不能简单等同于中心横移上限。

修正里程计后，种子 2026 的 C-3mwyn88o、C-62gz8oo7 合计 23 项，含两次最窄通道、五组矿井双站。22 次到站，T14 未移动且按预期拒绝，物理接触为零。前一批窄道有两条频率警告，未采集计算时间。后一批逐项对照日志，13 项有控制调用，T14 没有样本。合并 1399 个调用的 P50、P95、P99 为 0.349、1.758、2.418 ms，最大值 8.791 ms，未见计算超周期或服务器频率警告。未证明窄道必然通过或此分辨率全局最优。

C-c01v5geu 与其恢复批次 C-cmzcfy75 的地图和规范化配置摘要一致。T02 分别行驶 1.82、1.88 m，说明固定配置不保证轨迹逐帧相同。


### 指定朝向的 Rotation Shim 对照

仅适用于网页 Unitree C++ 隔离进程的 CMU 实验。实验默认关闭。通过 WSL 的 `env AS2_SIM_ROTATION_SHIM=<独立安装前缀> bash ros2_ws/run-unitree.sh mission --cmu` 传入插件前缀。测试夹具在原网页启动命令的 bash 前插入 env 和变量，保留原来的工作目录及所有参数。插件搜索路径仅追加到 controller_server 子进程。普通站点使用 FollowPath 和 PositionGoalChecker，指定朝向站点使用 HeadingShim 和 SimpleGoalChecker。HeadingShim 内的 primary_controller 完整复制 FollowPath，转速和加速度分别沿用 1.4 rad/s、2.5 rad/s²。可单独加 `AS2_SIM_SHIM_PATH_YAW=1` 对照使用基元朝向。两种设置均保留上游的路径初始朝向修正，所以它也可能在途中接管。

复现实验使用与现有 Lyrical 前缀配套的 RoboStack Linux x86_64 包 `ros2-nav2-rotation-shim-controller-1.5.2-np2py314h53a0733_30.conda`，SHA-256 为 `89d163d5e9ffa7dca77f7e500df23c4fbdf88a480f24c9d785946ab5e9effd1c`。独立前缀包括 lib 与 share/ament_index，未覆盖基础环境。上游代码见 [Rotation Shim](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_rotation_shim_controller/src/nav2_rotation_shim_controller.cpp)。

Route Server 的引导线通过 ROS 重映射发布到 /route_plan，/plan 只用于规划器的可行路径。路网线不参与就近停靠末点校验。返航验收仍检查原目标位置及航向。

### 路径换向诊断

网页 Unitree CMU 仿真可单独传入 WSL 环境变量 `AS2_SIM_PATH_INVERSION=1`，让默认的 Nav2 FeasiblePathHandler 启用 enforce_path_inversion。其余参数沿用上游值，不改变 MPPI 与终点验收。此实验默认关闭。对比 /plan 和 /transformed_global_plan 时，应分别在各自坐标系内计算弧长，确认连续控制周期之间未发布新规划。局部路径点数的下降也可能来自正常推进。结合机身位移、剩余弧长变化和原路径最近点索引判读。Nav2 1.5.2 以连续平移向量点积为负识别换向，不能覆盖所有弯道。见 [Nav2 路径约束](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_util/src/path_utils.cpp)。

### 仿真激光时序

Trial.publish 发布本次 FAST-LIO 去畸变帧时，按 TF、可用的里程计、同戳 /scan 的顺序调用发布接口。首帧也发布扫描。此顺序仅描述发送端，不保证 DDS 跨话题回调顺序。独立碰撞监控使用 /scan，CMU 后台处理的三维障碍层另行计时。tests/sim/test_navigation_stations.py 使用时间戳和内容不同的两帧验证，防止缓存旧数据后仅改时间戳。

固定箱网页对照各一次。在运行阶段按仿真步配对 FAST-LIO 最新时间与本地 /scan 订阅时间戳，改前 673 个样本相差 100 ms，改后 877 个样本相差 0 ms。该值不含传感器采集与计算延迟。两次均到达两个普通站，指定朝向返航均未通过。未据此改变控制器或到站判据。

### 网页 Unitree CMU 路径与停车对照

以下开关只在仿真适配器启用时读取，默认均不设置。可在本机 WSL 隔离启动前分别传入，核对运行目录 localization.yaml 及 controller_server.log 的实际加载结果。显式站点的控制器可配合上文 Rotation Shim 使用。保持 MPPI 原有参数，正式默认不变。

- `AS2_SIM_PATH_ROTATION=1` 启用 FeasiblePathHandler 的 enforce_path_rotation。Nav2 1.5.2 依据原地连续旋转的累计角度截取路径，移动中的转弯未必触发。可与 AS2_SIM_PATH_INVERSION 分别验证。
- `AS2_SIM_PATH_SEARCH_M` 指定 max_robot_pose_search_dist，单位米，限制从保留路径开头沿弧长搜索最近点的范围。prune_distance 仍沿用上游值，负责从最近点向前提取局部路径。过短的搜索范围可能导致索引滞后，或无法跨过相邻的稀疏路径点。记录同一规划发布周期内的弧长变化、机身位移和实际跟踪误差。
- `AS2_SIM_STOPPED_GOAL=1` 仅把指定朝向任务的 SimpleGoalChecker 换成 [StoppedGoalChecker](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_controller/plugins/stopped_goal_checker.cpp)。位置、航向容差和 stateful 保持原配置，普通站仍用 PositionGoalChecker。Rotation Shim 调用的 isGoalXYReached 不检查速度。最终 isGoalReached 另行检查平移合速度与角速度，上游默认各为 0.25 m/s、0.25 rad/s。通过速度检查仍需在停车后核对原始站点。

### 稠密路网优先的隔离对照

网页 Unitree CMU 仿真有已选路网且设置 `AS2_SIM_ROUTE_FIRST=1` 时，在已有混合树外试用 Lyrical 的 [navigate_on_route_graph_w_recovery.xml](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_bt_navigator/behavior_trees/navigate_on_route_graph_w_recovery.xml) 节点。默认关闭。通过 ComputeRoute 取得稠密路径，沿用官方首段距离条件，离网时使用 ComputePathToPose 和 ConcatenatePaths 接入。末段请求用户原目标，含显式朝向。普通站使用 FreeHeading 和 PositionGoalChecker。分支图上曾观测到路网末点偏差 3.0 cm，加上控制停靠误差后原目标复核差 5.9 cm，因此不再以进入到站容差为由跳过末段连接。末段调用计入 Smac 总次数。

本实验保留静态与实时图层，使用 ValidatePath 检查含连接段的整条路径，未知区按障碍处理。验证通过才直接 FollowPath。检测到路径无效、连接规划起终点被占或无可行路径，或 FollowPath 返回 INVALID_PATH、PATIENCE_EXCEEDED、FAILED_TO_MAKE_PROGRESS、NO_VALID_CONTROL，才进入原有混合树。沿用其路网跟踪、重规划及恢复逻辑。直接跟踪期间不会同时开启第二个 FollowPath。TF 错误、通信超时不属于上述重试条件。保留原底盘碰撞监控，不添加清图。直接分支不常驻 ComputeAndTrackRoute，遇到新障碍优先由 MPPI 和独立停车处理，无法保证在控制失败前就换路。网页展示控制器的局部参考路径，Smac 规划末点另用于站点复核。

复核 routing.xml、routing-free.xml 中的 TrackDenseRoute、PlanDetour 和 goal_checker_id。按各进程时间对齐 route_server 的查路与跟踪启动、planner_server 的单点和多点规划请求、bt_navigator 的路径无效索引以及 controller_server 的 FollowPath 启停。一次多点请求可能包含多次分段搜索。控制器报告到站后仍以网页任务原目标复核为准。

### 受阻边记忆对照

仅在网页 Unitree CMU 隔离仿真选定路网时可用 `AS2_SIM_AGGREGATE_BLOCKED_IDS=1` 将 Route Server 的 aggregate_blocked_ids 设为 true。默认 false。Nav2 1.5.2 在同一次 ComputeAndTrackRoute 请求内保留历次上报的受阻边，普通 ComputeRoute 查路不继承，也不写地图。每次重试或下一站都可能发起新请求。对照时保留相同的图、障碍物、评分器和行为树，按每次跟踪请求单列重选次数、405 与到站情况。首站失败导致的次数降低不能算作改进。参考 [RouteTracker](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_route/src/route_tracker.cpp) 和 [RouteServer](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_route/src/route_server.cpp)。
