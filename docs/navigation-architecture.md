# 导航巡检执行链与官方接口核对

2026-12-18 源码核对。本文记录当前实现、替换依据和未验证项，不代表部署或真机验收。现有导航方案对照见 [navigation-bench.md](navigation-bench.md)。

## 当前执行链

| 入口 | 执行与状态所有者 | 当前导航动作 |
| --- | --- | --- |
| 真机网页 `LiveNavigation.vue` | `web/navigation_live.py` 经既有 uSLAM String 通道提交；`onboard/navigation.py:Patrol` 保存任务、索引、返航点和动作句柄，周期上报 | `RosTransport.start` 每站调用 `NavigateToPose`；成功后 `Patrol.finished` 自行递增并提交下一站 |
| 隔离仿真导航 | `mission.py` 保存站点、圈数、暂停和评测状态；`patrol.py:Navigator` 适配 Nav2 | `Navigator.execute` 每站调用 `NavigateToPose`；`Mission.finish_station` 推进站点与圈数 |

这两条链目前都不是整条路线的 `FollowWaypoints`。`onboard/navigation.yaml` 的 lifecycle 列表也没有 waypoint_follower。`patrol.py` 中 Route Server 用于可选路网预览与引导，不负责巡检进度。

真机网页卸载仅清理轮询；`NavigationSession.close` 取消订阅，不取消机器人任务。机载任务不依赖网页计时器推进。重新打开页面的草稿 `points` 从空列表初始化；新增 `NavigationExecution.js` 直接读取执行端快照的 waypoints、completed、phase 和地图身份，独立展示执行路线、当前站与完成数，不把编辑草稿当作执行状态，也不在网页累加进度。独立后端存活与前端恢复展示应分别验证。仿真切页的既有暂停约定另见 [simulation-navigation.md](simulation-navigation.md)，不能与关闭真机网页混为一谈。

## BotBrain 源码核对

参考版本固定为 [644302bf670f19b95271d334f028242e1e964511](https://github.com/botbotrobotics/BotBrain/tree/644302bf670f19b95271d334f028242e1e964511)，参考 checkout 位于仓库外，不引入其前端、数据库或部署依赖。

- [useFollowWaypoints.tsx](https://github.com/botbotrobotics/BotBrain/blob/644302bf670f19b95271d334f028242e1e964511/frontend/src/hooks/ros/useFollowWaypoints.tsx) 通过 ROSLIB 的 ROS 2 Action 一次提交 poses，消费 current_waypoint 和 missed_waypoints。组件卸载保留机器人动作，但本地 Promise 以失败收尾。因此“机器人继续执行”不能证明重新打开后能恢复完整任务。该 hook 创建客户端后就将服务可用置为 true，也不能把它当作服务就绪实测。
- 同版本 `useNav2Waypoints.tsx` 已标记 deprecated，不能把旧 hook 与新 hook 混为同一实现。
- [nav2_utils.py](https://github.com/botbotrobotics/BotBrain/blob/644302bf670f19b95271d334f028242e1e964511/botbrain_ws/src/bot_navigation/scripts/nav2_utils.py) 订阅动作状态并等待取消终态，包含针对 Humble Waypoint Follower 的取消顺序处理。这个问题是 BotBrain 源码中的说明，尚未在本项目版本复现，不能直接复制补丁。
- 同版本 `go2_pkg/config/nav2_params.yaml` 启用官方 WaitAtWaypoint，停留 200 ms、stop_on_failure=true。本项目文档中的 250 ms 不能从该配置推导，也不能直接替换现有停站行为。
- 根 [LICENSE](https://github.com/botbotrobotics/BotBrain/blob/644302bf670f19b95271d334f028242e1e964511/LICENSE) 为 AGPL-3.0。本轮仅参考组件职责，没有复制 BotBrain 代码。若后续需要复制，须核对具体文件的许可与本项目使用方式；本轮没有作出兼容性已获确认的结论。

## Nav2 1.5.2 的覆盖与缺口

依据固定版本的 [FollowWaypoints.action](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_msgs/action/FollowWaypoints.action) 和 [waypoint_follower.cpp](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_waypoint_follower/src/waypoint_follower.cpp)，不是依据 README 判断。已在 AS2-ROS2 的 `$HOME/.local/share/as2-ros/lyrical/current/ros` 读取安装后的 action 文件和 `nav2_waypoint_follower/package.xml`：版本为 1.5.2，包含 number_of_loops、goal_index、poses，反馈仅 current_waypoint。此为本机安装证据。机载安装的实际接口仍需通过所用 ROS prefix 核对；环境变量 AS2_NAV_PREFIX 本身不能证明版本。

| 需求 | 官方能力与迁移注意 |
| --- | --- |
| 按用户顺序逐站执行 | poses 列表，内部逐站调用 NavigateToPose，可替代应用层逐站提交 |
| 循环 | number_of_loops 表示额外重复次数：0 执行一遍；网页总圈数需要减一映射 |
| 恢复站点 | goal_index 指定起始站；没有持久任务或暂停动作。取消终态后保留原请求和进度再提交属于必要适配 |
| 进度 | feedback 只有 current_waypoint，没有圈数。不能只累加回绕反馈推断绝对完成数，漏帧或重连会使结果不可靠。可评估将有限圈数展开为一次 poses 列表，沿用官方站点索引；实际性能与兼容性待测 |
| 到点任务 | WaypointTaskExecutor 插件，官方 WaitAtWaypoint 可执行停留。自定义设备动作需先确认实际需求 |
| 结果 | 同时处理 action status、error_code、error_msg、missed_waypoints。动作终态成功不等于所有站点成功 |
| 每站自由/指定朝向 | FollowWaypoints 请求没有 behavior_tree，内部子目标只设置 pose。当前实现逐站切换自由朝向行为树，直接改为 FollowWaypoints 会丢失该语义；需先验证兼容的官方配置或最小适配，不能偷偷将空朝向固定为当前航向 |
| 连续经过点与路径跟踪 | 分别使用 NavigateThroughPoses、FollowPath；不能用它们替代要求到站停留的巡检 |

保留 AS2 速度输出适配、定位、碰撞监控与既有控制权交接。迁移不增加目标筛选、验收阈值、自动降级或新决策状态机。

## 本轮证据与后续顺序

已运行 ` .venv-webrtc/Scripts/python.exe -B -X utf8 -m unittest tests.test_onboard_navigation tests.test_live_navigation`，8 项通过。覆盖注入动作传输下的顺序、重复请求、暂停等待终态、地图变更、迟到接受，以及本地 HTTP/String 通道。这些是无 ROS、无运动的离线契约测试，不证明 Nav2 执行或真机能力。

后续修复了机载桥接的接受回调竞态：发送目标后、收到句柄前暂停或停止，保持既有 pending 所有权；等目标拒绝或取消结果终态再允许继续或替换。迟到拒绝保留操作者的暂停/停止状态。新增两个延迟回调用例，在修改前源码均失败，修改后上述测试共 10 项通过。未新增导航阈值、动作超时或运动决策。

执行路线展示通过 `node --test tests/navigation-execution.test.mjs` 的两个 Vue 渲染测试：全新组件仅凭同一执行端快照即可还原路线与进度；暂停保留当前站，结束不再标记当前站。前端生产构建通过。这是组件渲染验证，尚未通过真实浏览器关闭、重开和机器人持续执行的联合验证。

### 官方执行器接口实验

`script/experiments/waypoint_contract.py` 在本机 AS2-ROS2 中运行已安装的官方 Waypoint Follower 1.5.2 和 WaitAtWaypoint（实验停留 50 ms），NavigateToPose 由模拟 ActionServer 返回结果。不启动定位、底盘或速度发布。这是**真实官方执行器配合模拟导航动作**，不是完整导航仿真，也不是混合朝向或网页重连验收。

2026-12-18 实测：

- 两站、number_of_loops=1 的调用顺序为 `[1, 2, 1, 2]`，反馈索引只有 0 和 1。
- 第二站执行中取消，等待 FollowWaypoints 的 CANCELED（5）终态后，再提交 goal_index=1，调用顺序为 `[2]` 并成功。此版本在该场景不需要 BotBrain 的 Humble 取消补丁。
- 模拟第二站失败，官方返回 ABORTED（6）、父错误 603、missed_waypoints 的索引 1 与子错误 305，没有进入下一圈。

独占实验域 77，在 AS2-ROS2 的仓库目录复现（不要在交互域 75 或评测域 76 运行）：

```bash
export CONDA_PREFIX="$(readlink -e "$HOME/.local/share/as2-ros/lyrical/current")/ros"
export PATH="$CONDA_PREFIX/bin:$PATH"
export LD_LIBRARY_PATH="$CONDA_PREFIX/lib"
export AMENT_PREFIX_PATH="$CONDA_PREFIX"
export ROS_DOMAIN_ID=77 ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
python -Bu script/experiments/waypoint_contract.py
```

实验超时只用于退出测试，不写入导航运行时。失败时输出官方进程日志；退出时回收该实验创建的进程和 ROS 节点。

### 每站行为树元数据适配实验

官方请求不能携带逐站 behavior_tree。隔离补丁 `ros2_ws/waypoint-behavior-trees.patch` 为 Nav2 1.5.2 增加可选的 `as2_behavior_trees` 字符串数组，仅将对应索引的名称传入原 NavigateToPose 子目标，不改变 pose、规划、控制、站序或到点任务。空数组保持上游默认行为。非空数组必须与 poses 一一对应；执行期间使用接收时的快照，处理官方抢占分支时重新读取元数据。该数组由单一执行后端在提交路线前设置，取消终态前不更新；不是面向多个并发提交者的新任务 API。

使用 `script/experiments/build_waypoint_adapter.py` 在既有 ROS prefix 环境中构建，需系统 g++、make、patch、readelf。构建下载固定 1.5.2 源文件并校验 SHA-256，保留上游 Apache-2.0 源码及许可证，产物在 `.cache/ros-lab/lyrical/waypoint-adapter-*/`，不改安装目录或激活默认。`build.json` 记录 prefix、补丁及二进制摘要。此为维护一个上游小补丁的实验方案，尚未决定作为正式实现。

2026-12-18 构建并实测：`waypoint_contract.py --follower <产物路径> --station-trees`，第二站配置 free.xml、第一站 fixed.xml。两圈均逐站收到正确的树名称，取消后从索引 1 恢复仍收到 free.xml；原失败站反馈保持一致；元数据数量不匹配时返回 UNKNOWN 且未调用导航子动作。不加 `--station-trees` 的空配置回归也通过。实验中的树名称只由模拟导航服务检查，**没有加载这些树或验证实际自由朝向控制**；官方抢占分支更新有代码适配，尚未实测抢占场景。

该实验只证明可在保留官方站序执行的同时传递现有每站语义。下一步仍需将现有树路径和执行端路线接入、以整条路线的索引替代自研逐站推进，再在完整隔离仿真中验证实际到站、暂停恢复和界面重连。

### 实验任务桥接入

新增 `onboard/waypoint_navigation.py`，显式导入 `WaypointNavigation` 才启用，当前部署入口仍为原 `Navigation`。它复用原任务快照、命令确认、地图绑定、返航点和取消生命周期；多点路线由 `WaypointTransport` 一次提交 FollowWaypoints，单点仍调用 NavigateToPose。没有在网页或桥接层继续逐站下发目标。

有限圈数在任务提交边界展开为一次 poses 列表，返航点只在最后追加一次。执行端保存官方 current_waypoint 的绝对索引，避免根据反馈回绕推测圈数。暂停沿用取消并等待终态，恢复提交同一完整列表及 goal_index。行为树数组在提交前设置；失败结果中的 missed_waypoints 和子错误传回原快照。正式替换前仍需评估展开列表的资源开销。

2026-12-18 验证：

- `python -m unittest tests.test_waypoint_navigation tests.test_onboard_navigation tests.test_live_navigation`，15 项通过。新用例覆盖整批提交、两圈加最终返航、绝对索引暂停恢复、失败不逐站调度、单点接口，以及控制会话取消订阅后重新订阅恢复路线快照。这是注入传输的离线测试，不是浏览器关闭实测。
- `waypoint_contract.py --follower <实验产物> --station-trees --bridge` 接入同一 WaypointPatrol 和真实 ROS Action 传输。两站两圈在绝对索引 2 暂停，恢复后执行 `[1, 2]`，最终 completed=4；失败站重新继续只执行 `[2]`。这些请求经过实际参数服务与实验 Waypoint Follower，导航子动作仍为模拟服务。

该实验类未接入正式启动器、仿真 Mission 的默认调度或部署清单。下述独立仿真入口进一步验证实际导航；实际浏览器重开与人工运动接管仍未验收。

### 完整隔离仿真：混合朝向双站

`ros2_ws/check_waypoint_patrol.py` 复用现有 Mission 的地图、FAST-LIO2、传感器与 MuJoCo 平面底盘，任务进度独立由 WaypointPatrol 负责。速度仍来自既有 Nav2 控制器、平滑器与碰撞监控链。现有 Mission 不参与逐站下发。通过原有锁定回环环境运行：

```bash
bash ros2_ws/run-offline.sh check-patrol --waypoint-follower <实验执行器绝对路径>
```

未加参数时原 check-patrol 行为保持不变。实验用已有地图，加载实际生成的 navigate-free.xml 和默认 navigate.xml，依次到 `(0, 0.85, 自由朝向)` 与 `(0, 1.65, π/2)`。没有模拟导航 ActionServer。

2026-12-18 单次运行完成两站，phase=arrived、completed=2，底盘碰撞数 0；终点真值位置误差 0.02466 m，估计位置距目标 0.02138 m，估计航向误差 0.06101 rad，累计行程 1.65107 m。结果由实验保存在 `.cache/ros-lab/lyrical/runtime/patrol/waypoint-result.json`，进程正常退出。误差为观测结果，不增加运行时验收阈值。

此结果证明该混合朝向路线在 Nav2、FAST-LIO2、MuJoCo 平面底盘的完整闭环中可执行；没有覆盖 Unitree 动力学底盘、浏览器交互、人工接管、所有导航方案对照或真机。尚未上传网页产物或部署实验执行器。

### 实际浏览器：设备反馈模拟

`tests/browser-live-navigation.cjs` 使用实际 Chrome、生产构建、路由和 LiveNavigation 组件，在独立本机工作台端口验证。设备导航、地图与连接状态由 Playwright 在浏览器侧返回模拟响应，其余页面资源来自本机服务；拒绝外部请求及未列入测试的 POST，不连接设备。

2026-12-18 前端生产构建通过，浏览器用例通过：编辑并提交两站（自由朝向及 90°），关闭整个页面，在没有页面时更新模拟执行端进度，再新建页面恢复当前站与完成数；没有再次 start 或隐式 load_map；点击暂停和继续，保留完成数；执行结束后显示全部完成且无当前站标记。无页面脚本错误。入口加入 `script/verify-offline.py --browser`。

这补充了实际浏览器的交互证据，不能与上述 ROS 仿真实验合并声称已验证浏览器到真实导航的完整链路。浏览器与完整仿真的联合流程、人工接管、资源对照和真机仍待完成。

### 浏览器与完整仿真的联合验证

新增 Windows 入口 `script/experiments/check_waypoint_browser.py`，在独立工作台端口使用生产 HTTP 路由及 NavigationSession，通过本机进程管道传递现有 uSLAM String 载荷到 WSL 隔离任务桥。执行端运行真实 Waypoint Follower 适配、Nav2 行为树、FAST-LIO2 与 MuJoCo 平面底盘；浏览器不模拟导航反馈或动作结果。管道替代了设备通信链路，不涉及 WebRTC、真实网络质量或机器人。

```powershell
.\.venv-webrtc\Scripts\python.exe -B -X utf8 script/experiments/check_waypoint_browser.py --follower <实验执行器绝对WSL路径>
```

2026-12-18 联合测试通过：在 Chrome 编辑并提交自由朝向与指定 90° 的双站路线，关闭整个页面后等待独立执行端实际完成第一站，再新建页面恢复第二站；网页暂停，等待取消收尾后继续，最终 phase=arrived、completed=2，导航控制请求只有 start、pause、resume。工作进程正常退出，底盘碰撞数 0。加强关闭期间进度检查后的运行，终点真值位置误差 0.00795 m，估计航向误差 0.06578 rad，累计行程 1.69720 m。结果保存为 `patrol/waypoint-browser-result.json`，诊断日志在 `.cache/waypoint-browser-worker.log`。

地图选择列表及用于编辑的简化栅格仍是浏览器测试夹具；地图上传、真实地图渲染坐标对齐、人工运动接管、资源对照及真机未包含在本轮联合验证中。既有默认入口与部署清单保持原状。

### 现有任务桥与整批执行的同条件对照

`script/experiments/compare_waypoint_execution.py --follower <实验执行器绝对WSL路径>` 交替运行 baseline、waypoint、waypoint、baseline、baseline、waypoint。两者共用同一地图、混合朝向双站、FAST-LIO2、Nav2 配置和 MuJoCo 平面底盘；baseline 为现有机载 Patrol/RosTransport，非仿真 Mission 的逐站管理。比较的是任务执行适配，不是 MPPI、SCAN 或 CMU 的算法横评。

此项对照将实验 WaitAtWaypoint 停留单独设为 0 ms，与现有机载桥无停留相对应；既有 250 ms 实验默认保持不变。任务提交前开始计时，末尾五个静止观测帧后结束，不含服务启动。CPU 时间为仿真主进程和受监管导航子进程的 user+system 增量总和；每 0.5 秒采集这些进程的 PSS，报告同时刻 PSS 总和的峰值，避免直接把共享库 RSS 重复相加。不是整机功耗或控制器实时性测量。

2026-12-18 结果（每项 3 次，中位数）：

| 指标 | 现有机载任务桥 | 实验整批执行 |
| --- | --- | --- |
| 完成数 | 3/3 | 3/3 |
| 碰撞数 | 全部 0 | 全部 0 |
| 任务与末帧观测耗时 | 7.726 s | 9.232 s |
| 总 CPU 时间 | 7.270 s | 9.310 s |
| 峰值 PSS 总和 | 478.672 MiB | 492.018 MiB |
| 观测进程数 | 10 | 11 |

六次相关源码摘要均为 `f7d49101d275a5aa439c70f81b3f9db1149bb0603e82afd95275913b6866cdcd`，各运行期间未变。原始结果及每次日志位于 `.cache/task-executor-comparison-20261218T085209Z/`。样本仅覆盖这条短路线，不能推广为全部场景的性能排序，也尚未定位额外耗时的具体来源。

**当前建议：保留现有默认执行链，整批方案继续作为可复现对照。** 官方组件可承担站序、循环与到点任务，但混合朝向仍需版本固定的上游补丁、参数元数据与额外进程，当前未证明整体维护成本下降或执行收益。保留已经交付的执行端路线展示、状态恢复和生命周期修复，不删除有效基线，不把本轮任务桥对照当作已完成其他导航算法横评。

### 人工控制权接口核对

`tests.test_live_navigation.ManualOwnership` 通过实际 HTTP 路由和当前 LiveSession/LiveControl 的控制权检查验证：导航运行时第一次申请遥控会请求暂停并返回等待确认；暂停后可获得遥控租约；租约占用期间 resume 返回冲突，未追加导航目标。设备和动作传输均为模拟。此项证明控制权接口行为，不证明人工实际运动、停稳或运动后恢复；后者仍待单独验证。

### 暂停后人工运动与恢复：完整仿真

`check-patrol` 的显式 `--manual-interruption` 实验参数在第一站完成后请求暂停，等待取消终态，继续采集五帧零输入观测，然后在既有仿真底盘接口施加十帧机体系 `(0.08, 0, 0)` 手动输入，再采集五帧零输入观测，最后明确 resume。过程中实际定位和 Nav2 保持运行；暂停期间完成数须保持为 1。输入仅属于隔离实验，不进入正式任务调度或真机配置。没有增加运行时速度限制、导航门控或到站验收条件。

2026-12-18 两条执行链各运行一次均成功：

| 观测 | 现有机载任务桥 | 实验整批执行 |
| --- | --- | --- |
| 暂停期间定位位移 | 0.08206 m | 0.08066 m |
| 手动输入前平面速度分量绝对值最大值 | 0.0000141 m/s | 0.00000000049 m/s |
| 停止手动输入后平面速度分量绝对值最大值 | 0.000108 m/s | 0.000106 m/s |
| 恢复后完成数 / 阶段 | 2 / arrived | 2 / arrived |
| 终点真值位置误差 | 0.02637 m | 0.02485 m |
| 碰撞数 | 0 | 0 |

以上速度和误差是观测数值，不作为新的运行时阈值。结果分别保存在 `patrol/task-baseline-manual-result.json` 和 `patrol/waypoint-manual-result.json`。16 项导航 Python 测试及两个执行路线 Vue 渲染测试通过。

这补齐了平面仿真的“暂停、人工运动、从新位置恢复”证据，仍没有把它与独立的 HTTP 控制权测试合并声称真实网页遥控运动链或真机接管已验收。

后续仍需将真实地图目录与网页联合流程贯通、验证网页遥控运动到仿真底盘的完整交接，并继续既有 Unitree/CMU/SCAN 导航方案对照。此次机载任务桥的对照不能替代这些项目。默认继续保留现有实现，不因实验架构更接近 BotBrain 而迁移或删除基线。

### 网页请求确认提示

工作台的“操作”页只保留手动操作。“导航巡检”下的“路线规划”保留离线预演，“真机巡检”（/real#patrol）单独提交真实地图上的站点。预演草稿可包含本地动作和模拟起点，不自动转成设备任务。

NavigationSession 在连接期间跟踪最近一条用户指令的编号，收到对应 ack 或新的服务 epoch 后清除。状态接口在等待期间返回 pending，网页直接显示，即使刷新也无需重发指令。地图分块仍使用原有 exchange 确认机制。浏览器用例覆盖发送、确认前刷新、收到确认后提示消失及请求次数。

改动在独立分支 `codex/botbrain-validation` 验证，16 项 Python 测试、两个 Vue 渲染测试及模拟设备反馈的实际 Chrome 流程通过。前端生产构建使用了基础工作区尚未提交的 `voxelLayer.js` 和 `preview.worker.js` 副本，未将它们纳入本分支提交；当前基线的干净检出仍缺少前者，不能将本轮结果描述为不依赖未提交资产的构建验证。基础工作区的暂存选择保持原状。

### 统一有限循环接口

此前实验 WaypointPatrol 支持 loops，但正式 NavigationCommand 的严格 HTTP 模型拒绝该字段，真机网页也没有圈数入口。现在真机网页提交原始站点及可选 loops，HTTP 接受正整数，默认 1；圈数展开统一移到原 Patrol 的任务提交边界，WaypointPatrol 删除重复实现。两条执行链共享相同的原请求验证、绝对完成索引和最终返航语义，网页不自行循环提交。返航点在所有圈完成后只追加一次，默认一圈的现有请求内容保持不变。

独立工作树中的 19 项 Python 测试通过，覆盖 HTTP 两圈到达执行端、非法圈数、两条执行链循环及最终返航。实际 Chrome 的模拟设备用例增加圈数输入，确认非整数不发送请求，两站两圈仍只发送两个原始站点，由执行端快照展示四站。前端构建通过，仍受上述未提交渲染资产依赖限制。WSL 中对本分支源码运行 `waypoint_contract.py --follower <实验产物> --station-trees --bridge` 通过，绝对索引 2 暂停、恢复到 completed=4，失败站重试仍只执行该站；此项使用真实执行器和模拟导航子动作。

这些更改尚未合入正在部署的个人分支，没有修改机器人上的网页、服务或任务。循环接口接通不代表已切换默认执行器。

### 实际地图目录与网页读取

新增 `tests/test_navigation_catalog.py`，在独立资源目录写入明确标记 `offline-fixture` 的 YAML/PGM 测试地图，启动实际本机数据工作进程，通过工作台的 `/sensors/maps/list` 与 `/sensors/maps/grid` 转发接口读取。验证目录 ID、名称、分辨率、原点、旋转角、底部起算的像素顺序和由原始 YAML/PGM 计算的 SHA-256 版本；未知 ID 返回 404，原始文件字节未改变。测试不创建 DDS 设备会话。

设置 `AS2_TEST_BROWSER=1` 运行该测试，会进一步执行真实 Chrome 的 `--catalog` 用例：地图列表和栅格请求直接访问实际 HTTP 数据接口，页面选中目录内的 ID，并按真实返回的 3×2 栅格设置画布尺寸，然后验证提交、重开、暂停继续和循环输入。导航动作反馈仍为模拟，该模式不加载地图到机器人或仿真定位器。

2026-12-18 在独立工作树实际运行并通过，未跳过。原先浏览器测试的默认纯模拟模式和 `--ros` 模式保留，三种验证层次分别报告。尚未将实际目录地图与真实 ROS 导航合成同一次验证，也未验证原始三维地图上传与重新定位；这些边界不能由目录测试代替。

## 当前交付与授权边界

用户后续明确不需要扩展导航方案对照。本轮停止追加 Unitree/CMU/SCAN 横评，保留已有任务执行器对照及其“不切换默认”的结论。未要求将相邻的地图上传、三维重定位或真机联调纳入本次架构整理的验收条件。

网站改动已与另一会话提交的安装参数接口合并到独立分支，保留其设备适配与部署配置。合并后 31 项相关 Python 测试、两个 Vue 渲染测试、Chrome 模拟设备流程和前端生产构建通过。此前缺失的 `voxelLayer.js` 使用原工作区已有文件的相同字节补齐，SHA-256 为 `17b9d8fd1655b408f012efc8f86d0b8b8f4697a0bf85f6a5c70a9d26c62f80a9`；没有修改渲染行为。不再依赖未提交的 preview.worker.js。上文关于未提交渲染资产的限制描述的是当时验证条件，补齐依赖后本分支的构建源码均纳入版本管理。

| 本轮要求 | 交付证据与结论 |
| --- | --- |
| 核对实际执行链与 BotBrain | 固定版本源码、组件调用与许可见本文；未复制 BotBrain AGPL 实现 |
| 优先官方执行能力，说明必要适配 | Nav2 1.5.2 官方执行器实测；混合朝向元数据补丁及循环索引缺口有独立说明；实验不替换默认 |
| 完整流程与执行端反馈 | Chrome → 生产 HTTP/String 适配 → Nav2/FAST-LIO2/MuJoCo 平面闭环；关闭页面后执行端推进，重开恢复、暂停继续通过 |
| 人工接管 | 真实 HTTP 控制权接口的模拟设备测试、两种执行链的完整仿真运动后恢复分别通过；未声称已验收真机或完整网页遥控运动链 |
| 减少重复维护 | 网页直接投影执行端路线；确认状态按 ack 清理；有限循环在共同任务边界展开，删除实验类重复代码；不为架构形式强行迁移 |
| 标准接口与设备适配 | 单点保留 NavigateToPose，多点实验为 FollowWaypoints；现有 FollowPath 留在 Nav2 树内；没有新增无实际需求的连续经过点任务或改变设备保护 |
| 对照与技术栈收敛 | 同条件三次各组均成功，实验没有资源优势且增加上游补丁维护；继续保留当前默认，不删除有效基线；按用户补充停止扩展横评 |
| 验证层次与权限 | 各项区分组件、模拟消息、完整平面仿真与实际浏览器；本会话没有部署、网络配置变更或真机运动 |

交付位于 `codex/botbrain-validation`，未自动合入另一会话正在部署的分支，也不表示网页产物或实验执行器已经上机。后续如需联合实际地图上传、真实通信或真机接管，应作为有明确操作范围的后续任务处理。
