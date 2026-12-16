# Lyrical 全向导航实验

只在 AS2-ROS2 的本机 Cyclone DDS 回环运行。批量进程独占域 76 和独立工作目录，网页与原有检查继续使用域 75。以仓库根目录为起点，先准备[锁定的 Lyrical 依赖](ros2-offline.md)、室内场 SLAM 地图和需要的[矿井资源](simulation-navigation.md)。批量测试不接入设备或网页控制权。

以下为历史二维对照。Lyrical 新建图默认使用 [FAST-LIO2](fastlio-navigation.md)。复现本文所有历史批次时，显式选择 legacy。

## 复现

```powershell
$launch = @('-d','AS2-ROS2','--exec','bash','ros2_ws/run-offline.sh','--lyrical','nav-bench','--mapping','legacy')
foreach ($v in 'A','B') { wsl.exe @launch --profile $v --seed 42 --repeat 2 T02 T04 }
wsl.exe @launch --profile C --local-resolution .05 --reason 'Match the historical grid' --seed 42 --repeat 2 T02 T04
wsl.exe @launch T01 T02 T03 T04 T05 T06 T07 T08 T08-medium T08-narrow T09 T10 T11 T12 T13 T14
wsl.exe @launch --round-trip minexplore persephone niosh-sr
wsl.exe @launch --candidates T03
wsl.exe @launch --scaling 3 --reason "Test inflation gradient in constrained corridor" --repeat 2 T08-narrow
```

每次打印批次目录。结果位于 `.cache/ros-lab/lyrical/bench/runtime/<批次名>`。批次内保存启动选项、Git 版本、依赖锁和源文件摘要、每次启动的 YAML、地图原件与指纹、预览代价图、日志、轨迹和报告。单例异常不会跳过后续用例，存在未通过项时批次退出码为 1。使用 `wsl.exe @launch --restore <批次名>` 在源码及锁摘要一致时重跑选项，输出新批次。需同时核对地图 id，切换地图后不能直接比较。用 `--profile C` 取消候选参数，工作台不会读取实验覆盖。仅固定 AMCL 的 random_seed，MPPI 采样和 WSL 调度仍可能有波动。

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
| 预测 | 0.05 s × 56，1000 条 | 0.1 s 与 10 Hz 底盘步长同步。保留 24 步、500 条的原 WSL 预算。2.4 s 内最大平移约 1.34 m，位于 5 m 局部窗口内。未证明采样数最优 |
| 运动方向 | PathAngle 权重 2.2，角阈值 0.785398，PreferForward 权重 5 | 取消 6、0.20、12 的覆盖。三项方向相关评价器的距离阈值由 0.40 恢复 0.50 m，vy_std 从 0.14 恢复 0.20 |
| 优化器 | temperature 0.3，gamma 0.015，iteration_count 1 | 不覆盖，保留官方滤波、噪声与 cost_power |
| 障碍物 | 膨胀半径 0.55 m，缩放 10 | 保留 0.86 m 与 4，近壁留出连续梯度。碰撞监控以半径约 0.557 m 的 CheckBase 保护。详见[扫掠测量](as2-envelope.md) |
| 到站 | SimpleGoalChecker 0.25 m、0.25 rad | 沿用 0.13 m、0.12 rad，按原目标复核定位结果。自动目标不按人工方向评分 |
| 超时和进度 | 平滑器 20 Hz、1 s | 保留 10 Hz、0.5 s，进度检查 12 s 内移动 0.16 m，支持低速和原地调整。保留 BT 冷启动超时、激光超时、任务心跳与接管保护 |

A 从 f4852b3 加载历史任务、巡检和控制参数，沿用同一个当前仿真底盘与隔离启动器。B 开放全向能力并对齐限幅，保留旧方向权重和采样标准差。C 使用恢复后的参数。历史单点 API 没有空朝向，横向和后方对照都显式指定 0°。对照使用官方 navigate_w_replanning_time.xml，无额外恢复分支。定向补测后用下述行为树保留连续角度。恢复次数取 NavigateToPose 的累计反馈，分站去重。早期批次未启用计时，P50/P95/P99 记为不可用。新批次可用[本地计时插件](mppi-timing.md)测量原版 MPPI 的成功调用。missedRateWarnings 是控制器日志中的频率警告数，不等同于完整超时次数。

## 场景与指标

T01–T05 依次检查前进、横向、斜向、后方目标与原地旋转。T06、T07 是独立直角和连续反向转弯通道。T08 的通道宽 1.60、1.35、1.15 m。T09 放置中央障碍，T10 行进中临时加入再撤走。T11 指定 −90°，T11-angle 补测非基元角。T12 双站两圈。T13 暂停、短距离人工接管、停稳与恢复。T14 目标在障碍物内部，预览拒绝且未移动才符合预期。矿井默认双站约 6 m，往返模式为双站、返回原点、再次双站。

新增场地和矿井从独立 SLAM 扫描生成栅格，按场景版本缓存。已知场地按预置路线采集，测试时 AMCL 只使用里程计、激光和观测地图。室内场直接复制已有地图并校验。旧智利地图首站周围为 205 未知像素，不能按空闲区规划，重建后使用新指纹。旧绕障夹具曾将目标放在距障碍边缘 0.41 m、0.46 m 处，小于规划半径。独立通道将目标放在 4.5 m，障碍中心 2.25 m，保留安全限制。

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

Smac 的 16 个朝向会把 0.21 rad 目标量化到接近 0 rad。批次 C-e10foucp 在复核时测得 0.25 rad 定位角误差，已拦截错误完成。当前 [navigate.xml](../ros2_ws/src/as2_localization/as2_localization/navigate.xml) 保留 1 Hz 周期规划，使用官方节点和固定的 GridBased、FollowPath 插件。首次计算从目标自身到自身的同格路径。1.5.2 Smac 同格同朝向分支精确保留输入四元数。每次重规划用 [ConcatenatePaths](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_behavior_tree/plugins/action/concatenate_paths_action.cpp) 追加该终点，通过 ValidatePath 再交给控制器，未知格按障碍处理。局部 MPPI 和目标检查使用合并后的路径，预览与全局图层显示 Smac 轨迹，单点辅助路径不会覆盖主图。应用层在确认站点时再次用定位值复核，不向控制器直接补发速度。当前巡检到站动作只有官方等待插件，应用层复核发生在收到站点进度或动作结果时，尚未验证其他巡检动作。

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
foreach ($seed in 42,7,89) {
    foreach ($size in '0.05','0.02') {
        wsl.exe @launch --local-resolution $size --reason 'Measure near-wall tracking and stop frequency' --seed $seed T08-narrow
    }
}
wsl.exe @launch --seed 2026 T08-narrow T08-medium T08 T07 T09 T10 T11-angle T12 T13
wsl.exe @launch --seed 2026 T01 T02 T03 T04 T05 T06 T11 T14 T08-narrow minexplore persephone niosh-sr persephone-combined niosh-ex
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

### 落石弯道补扫

```powershell
wsl.exe @launch persephone-combined --seed 2026 --destination 14 .65 0
wsl.exe @launch persephone-combined --seed 2026 --destination 11.7 2.5 0
wsl.exe @launch persephone-combined --seed 2026 --survey-via 8.5 .4 --survey-via 10 2.25 --survey-via 11.7 2.5 --destination 14 .65 0
```

目的地为地图坐标 x、y（米）和偏航（弧度）。可重复指定的采集点仅用于里程计建图往返，独立缓存，遇阻即终止。后续导航只接收目的地。C-u1pkarva 在 361 帧扫描生成的地图上拒绝原目标，目标格为未知，日志报致命代价。C-22bed7rc 在可见区内到站，行驶 12.12 m。根据已有扫描可见范围补扫，采集里程 25.10 m，606 帧。C-hjt_epbm 在新图上自主绕行到原目标，行驶 14.73 m，末帧真值位置误差 11.4 cm，无接触。不向算法提供真值或放行未知格。两版地图不同，不能作为参数优劣对比。

恢复 C-hjt_epbm 得到 C-3z9_hpnx，在同一张补扫地图再次到站，行程 14.78 m，末帧真值误差 12.3 cm。C-dd1bzcbw 补测 T12、T13、T10、T11-angle，四次均通过，445 次 MPPI 调用的 P99 为 2.684 ms。两次长路线与四项补测均无接触或频率警告。

本轮离线回归通过，Python 主套件 206 项中跳过 7 项，前端 117 项，另有各独立环境的检查。完整回归报告涵盖 33 条测试，其中 31 条执行记录写入隔离测试资源库。两次预览拒绝分别为预期的 T14 和原图上不可达的落石后方目标。前述 A/B/C 与栅格实验另存。动力学边界见[步态与碎石记录](as2-gait-response.md)。
