# AS2 开发索引

## 机器狗长期目标与交接

保持六个业务模块和公共通信。沿入口、调用方、数据归属和部署关系去重。每种能力尽量只保留一套正式算法、一份默认配置、一个操作界面和一个可信结果来源。只做机器狗离线验收，不连接或部署设备。交付时核对首页的三端目录和文档链接，验证后只将本轮成果快进推送到个人 fork 的 main，回读提交和 README。

- **执行基准**　[机载冻结清单](../onboard/navigation/configuration.json)决定默认配置。仿真保留时钟、路径、标定、模拟传感器、执行器及环境隔离，其他控制器和路网等走显式实验入口。T01、T12 离线实跑均无接触，最大到站误差分别为 1.87、3.19 cm。[评测位置线](navigation-bench.md)为 4 cm，Nav2 到站参数仍为 3.2 cm。规划轮廓与独立停障区保持各自配置。
- **界面与状态**　自主导航共用[二维地图](../frontend/src/renderers/map.js)、[站点与路线](../frontend/src/navigation/NavigationPanel.vue)和[任务按钮](../frontend/src/navigation/NavigationActions.vue)。只展示执行端回传。草稿和地图版本分环境管理，切页不代表机载任务停止。[切换回归](../tests/browser-navigation-environments.cjs)使用本地模拟响应。
- **建图证据**　[录包回放](fastlio-build.md)传回同次 FAST-LIO 点云及位姿。[投影](../web/mapping/lio_projection.py)以扫描结束时间匹配位姿，共用一次地图变换。原生点云无帧号，按 7.5 cm 内最近点恢复逐帧投票依据，未重新配准。缺失同源凭据的旧配对不用于机载定位。裸录包可单独跑 ICP，部分结果只作预览。
- **实录复核**　办公室 record-c1cb0fde19f1 有 1196 帧点云、23923 条 IMU，1195 帧完整覆盖，1192 个位姿匹配，333555 点。两次完整回放的点云摘要及位姿逐条一致。导入、打包和本地解包后，栅格与轨迹一致，点云变换最大数值差小于 0.000001 m。独立 ICP 在第 312 帧中断。该样本有 964 个雷达轨迹采样点位于占据格，不能据此认定可通行。后续优先检查地面分类、自体回波和标定，保留原始阈值。

## AS2 机器狗代码地图

先按运行位置选 [页面](../frontend/src/)、[电脑端](../web/) 或 [机载端](../onboard/)，再找同名业务目录。六块业务分别是 `control`、`perception`、`mapping`、`navigation`、`data`、`simulation`。仿真只在电脑端和 [ROS 工作区](../ros2_ws/) 运行。跨业务的设备连接和消息传输统一找 `communication`。

| 功能 | 页面与服务入口 | 关键实现 |
| --- | --- | --- |
| ① 遥操作与反馈 | [驾驶页](../frontend/src/control/Drive.vue) → [输入绑定](../frontend/src/control/useControls.js) → [控制接口](../web/control/control_api.py) → [实时会话](../web/control/as2_live.py) | [运动 SDK 扩展](../web/control/sport_client.py) · [姿态反馈](../web/control/as2_motion.py) · [手动避障](../web/control/manual_cbf.py) |
| ② 雷达与机体过滤 | [点云页](../frontend/src/perception/PointCloud.vue) · [离线光心校正](../web/perception/jt128.py) | [JT128 数据包](../onboard/perception/nav_jt128.py) · [感知与固定掩码](../onboard/perception/nav_perception.py) · [动态过滤实验](../onboard/perception/nav_self_filter.py) |
| ③ 建图与定位 | [建图页](../frontend/src/mapping/Mapping.vue) → [建图任务](../web/mapping/map_jobs.py) · [本地建图](../web/mapping/builder.py) | [录制与建图作业](../onboard/mapping/slam.py) → [FAST-LIO 回放](../onboard/mapping/replay.py) · [FAST-LIO 配置](../onboard/mapping/fastlio.yaml) · [点云地图定位](../onboard/mapping/nav_localization.py) |
| ④ 自主导航与巡检 | [机载巡检页](../frontend/src/navigation/LiveNavigation.vue) → [会话协议](../web/navigation/navigation_live.py) | [站点与任务进度](../onboard/navigation/navigation.py) · [启动导航栈](../onboard/navigation/nav_stack.py) · [规划、控制和防碰撞配置](../onboard/navigation/navigation.yaml) · [运动请求](../onboard/control/nav_drive.py) |
| ⑤ 录包、回放与资源 | [数据页](../frontend/src/data/Data.vue) · [传感器服务入口](../script/as2-sensors.py) · [录包](../web/data/record.py) · [回放](../web/data/replay.py) | [机载回传](../web/data/onboard_capture.py) · [资源目录](../web/data/assets.py) · [存储位置](../web/data/resource_store.py) |
| ⑥ 机器狗仿真 | [导航页](../frontend/src/simulation/Navigation.vue) → [仿真接口](../web/simulation/navigation.py) → [会话与进程](../web/simulation/lab/mission.py) | [ROS 任务执行](../ros2_ws/src/as2_localization/as2_localization/mission.py) · [四足步态](../web/simulation/locomotion.py) · [AS2 物理模型](../web/simulation/assets.py) |

### 公共通信与部署

- **设备连接与 WebRTC**　[设备状态](../frontend/src/communication/device.js)负责连接表单，[浏览器会话](../frontend/src/communication/rtc.js)持有 PeerConnection。[信令](../web/communication/browser_rtc.py)和 [DataChannel 消息适配](../web/communication/browser_driver.py)在电脑端，运动授权仍在 `control`。
- **DDS**　[地址发现和读取](../web/communication/transport.py)、[无线转发](../web/communication/wireless.py)和[消息类型](../web/communication/schema.py)供隔离的 DDS 服务使用。[采集会话](../web/data/console.py)选择数据源并管理录制，消息格式不依赖采集任务。
- **ROS 2 跨域**　[nav_boundary.uslam](../onboard/communication/nav_boundary.py) 在两个 ROS 上下文之间转发 `/uslam/client_command` 和 `/uslam/server_log`。电脑端用[对应的 WebRTC 主题](../web/communication/__init__.py)。这是共用字符串通道，建图由 FAST-LIO 处理。下表列出同一通道上的业务，是否跨域取决于服务所在的 ROS 域。

| 请求前缀 | 工作台请求方 | 机载处理方与状态 |
| --- | --- | --- |
| `as2map/` | [地图会话](../web/mapping/as2_slam.py) | [slam.py](../onboard/mapping/slam.py) 管录制、回放作业和地图分块 |
| `as2nav/` | [巡检会话](../web/navigation/navigation_live.py) | [机载导航](../onboard/navigation/navigation.py) 中 `Route` 管站点和圈数，`Patrol` 管任务与运动授权，`RosTransport` 管 Nav2 回调 |
| `as2inspect/` | 同一巡检会话的只读查询 | 本机草稿 `onboard/navigation/inspect_nav.py` 返回诊断信息 |
| `as2cbf/` | [手动避障](../web/control/manual_cbf.py) | [cbf_preview.py](../onboard/control/cbf_preview.py) 只读返回扫描或预览 |

切图从 [MapRuntime](../onboard/navigation/nav_runtime.py) 开始。分块上传和校验在临时目录完成，失败保留原运行栈。提交成功后，切图和外参重载共用先停后启的流程。[Stack](../onboard/navigation/nav_stack.py) 启动定位与感知，确认定位地图匹配且 `map → base_footprint` 可用后再启动 [Nav2](../onboard/navigation/nav_launch.py)。上传完成不代表可导航，仍需满足安装要求、节点生命周期和动作服务就绪条件。

[导航打包](../script/deploy-navigation.py)和[机载采集打包](../script/deploy-as2.py)从各业务目录取文件，发布目录仍平铺。机载文件内相邻模块的导入按发布目录解释。部署脚本与服务入口见 [deployment](../onboard/deployment/)，域桥服务跟随通信代码。修改源路径时同步核对打包清单，保留发布文件名。

### 跨模块代码去哪改

- **共享算法**　[as2_localization](../ros2_ws/src/as2_localization/as2_localization/) 保留一份源码。ROS 按包导入，[导航发布](../script/deploy-navigation.py)按 `SHARED_FILES` 平铺配准 `lio_registration.py`、障碍提取 `recorded_obstacles.py`、雷达投影 `scan_projection.py` 和机体参数 `as2.py`。手动避障单独复用 [cbf.py](../ros2_ws/src/as2_localization/as2_localization/cbf.py)，电脑直接导入，[机载预览](../script/deploy-as2.py)随预览服务打包。
- **地图目录**　[建图列表](../web/mapping/map_jobs.py)和[资源库](../web/data/assets.py)共用 [local_map](../web/mapping/local_map.py) 的地图文件、点云枚举和原件校验规则。损坏的栅格在建图页显示原因，资源库跳过无法核验的原件。两页保留各自的时间格式和回收站规则。
- **地图版本**　[栅格生成](../web/mapping/grid.py)后，[grid_io](../web/mapping/grid_io.py) 按 YAML 和图片原始字节顺序计算版本，和独立运行的 [ROS revision](../ros2_ws/src/as2_localization/as2_localization/lio_map.py) 保持一致。[仿真归档](../web/simulation/lab/map_archive.py)另绑定场景版本，历史栅格可查看，定位还要求匹配的场景和点云。
- **地图选择**　[地图详情](../frontend/src/mapping/Mapping.vue)通过 `mapId` 打开[机载巡检](../frontend/src/navigation/LiveNavigation.vue)。[仿真地图](../frontend/src/simulation/NavigationMap.vue)按场景和版本匹配，仿真数据不进入机载加载流程。
- **通信和采集**　[连接诊断](../frontend/src/communication/ConnectionDiagnostics.vue)检查 WebRTC 会话，[话题诊断](../frontend/src/perception/TopicDiagnostics.vue)显示采集频率和时间戳。机载雷达与 IMU [时间对齐](../onboard/perception/nav_clock.py)属于感知，[机身录包类型](../web/data/body_record.py)由录包端生成。[音频传输](../web/communication/audio/)按会话管理音轨，独立脚本仍可从 `as2_webrtc` 导入客户端。

### 机载巡检和仿真共用哪些代码

- **机载导航**从 [livePatrol.js](../frontend/src/navigation/livePatrol.js) 组装任务，朝向从度转弧度，留空表示自由朝向。机载 [Patrol.replace_route](../onboard/navigation/navigation.py) 校验整条路线后接管任务，圈数要求为正整数。暂停后要等旧目标被拒绝或返回终态才能继续。恢复到同一站也会发起新请求，旧回调不能推进进度。改路径规划看 `navigation.yaml` 的 `planner_server`（Smac Lattice），跟踪看 `controller_server`（MPPI），碰撞监控看 `collision_monitor`。机载独立发布依赖[打包清单](../script/deploy-navigation.py)。
- **操作和显示**　[机载巡检](../frontend/src/navigation/LiveNavigation.vue)只绘制当前地图的机载路径和位姿。机载 `RosTransport` 订阅 `/plan`，按消息时间接受当前目标的重规划结果，浏览器按快照替换路径。断连或地图失效时清空叠加信息。机载与仿真共用[站点顺序编辑](../frontend/src/navigation/PatrolStops.vue)、[航点换算与进度计算](../frontend/src/navigation/patrol.js)和[执行路线展示](../frontend/src/navigation/NavigationExecution.js)。编辑操作保留原始站点和自由朝向，执行进度只取执行器快照。仿真直接报告当前圈与站点，机载用累计完成数和末次返航标记表示进度。
- **巡检存档**　[路线编辑器](../frontend/src/navigation/NavigationPanel.vue)与[巡检资源库](../web/navigation/patrol_store.py)按地图类型、编号、版本和坐标系匹配，改名不影响引用。保存路线至少需要 2 站，圈数为 1 至 8 圈。
- **ROS 仿真导航**从 `Navigation.vue` 进入。编辑看 [useSimulationDraft](../frontend/src/simulation/useSimulationDraft.js)，历史回放看 [useSimulationPlayback](../frontend/src/simulation/useSimulationPlayback.js)。网页会话和 ROS 执行器各有一个 `mission.py`。工作台启动入口不变。独立仿真工具在 `web/` 下用主站解释器运行 `python -m simulation.navigation`。

### 机械臂代码边界

只开发机器狗时，可以跳过 [Piper 面板](../frontend/src/components/PiperPanel.vue)、[机械臂模型](../web/simulation/piper_model.py)、[协同搬运](../web/simulation/mobile.py)、[抓取编排](../web/simulation/manipulation.py) 和 [全身 QP](../web/simulation/whole_body.py)。

[物理页](../frontend/src/pages/Physics.vue)、[进程管理](../web/simulation/manager.py) 和 [仿真入口](../web/simulation/worker.py) 是共用代码。`start` 进入 AS2 落体实验，`start_piper` 才进入协同搬运。另一个容易误读的文件是 [onboard/data/arm.py](../onboard/data/arm.py)，它负责有线连接断开后的录包触发，属于数据采集。

## 从任务找代码

| 要查的问题 | 从哪里读起 | 当前边界 |
| --- | --- | --- |
| 雷达为什么把机体当成障碍 | [固定掩码和扫描投影](../onboard/perception/nav_perception.py) → [关节插值与碰撞体](../onboard/perception/nav_self_filter.py) → [回放对照](as2-sensors/self-filter.md) | 固定掩码和站姿配置见 `b4f0f23`，动态过滤见 `da7382c`。动态过滤需显式打包。现有历史点云缺同步关节，无法据此确认行走误删率。 |
| 机器人为什么停车 | [自动导航与手动遥控](navigation-architecture.md#自动导航与手动遥控) → [源配置](../onboard/navigation/navigation.yaml) | `f3e4098` 区分自动 MPPI 与手动 CBF。先核对实际发布包的 YAML 和摘要，站姿覆盖、仓库默认值和仿真配置可能不同。 |
| 算法改动有没有收益 | [离线对照方案](navigation-bench.md#离线对照方案) → [用例与判定](../ros2_ws/nav_bench.py) | 先看批次是否完整，再分场景比较。当前没有针对本版本的新批量仿真结论。 |

## 修改前先找状态的所有者

| 要改的行为 | 修改位置与验证边界 |
| --- | --- |
| 选点、朝向、循环和恢复 | [草稿](../frontend/src/simulation/useSimulationDraft.js)保存编辑值，按场景重置。点位 ID 留给编辑器，提交时传数值位姿。执行器可能已为自由朝向求解角度，恢复时按 `auto_yaw` 还原。见 [草稿测试](../tests/simulation-draft.test.mjs)。 |
| 仿真地图和路线 | [会话](../web/simulation/lab/mission.py)在锁内校验实例与版本，`manage` 编辑资源，切图仍由 `change_map` 协调进程。[SceneMap](../web/simulation/lab/map_archive.py)读取版本和预览、编辑路线。地图保存检查去空白后的名称，改名检查原输入的可打印性。见 [资源测试](../tests/test_sim_resources.py)。 |
| 定位到到站 | [地图标识与栅格编码](../ros2_ws/src/as2_localization/as2_localization/lio_map.py) → [配准](../ros2_ws/src/as2_localization/as2_localization/lio_bridge.py) → [任务执行](../ros2_ws/src/as2_localization/as2_localization/mission.py) → [站点判定测试](../tests/sim/test_navigation_stations.py)。评测从 [nav_bench.py](../ros2_ws/nav_bench.py) 启动，按地图、场景、配置摘要和提交版本对齐结果。 |
| 录包回放、建图与归档 | [分片与完整性](../web/data/bags.py)供本地导入和机载回传复用。[回放](../web/data/replay.py)和建图各自消费录包。只选录包时跳过地图，全库才关联地图来源。[Library](../web/data/assets.py)管占用、取消和清理，[归档格式](../web/data/resource_archive.py)管暂存校验与导出。见 [往返测试](../tests/test_resource_library.py)。 |
| 姿态显示 | [LowStateFeedback](../web/control/as2_motion.py)在实时会话锁内更新，按连接和数据年龄生成快照。授权、看门狗和停止顺序仍由控制链负责。 |

配置从 [runtime_config.py](../web/runtime_config.py) 查端口与路径默认值。[资源库](../web/data/resource_store.py)从 `AS2_RESOURCE_HOME` 读取目录数据库，优先使用已配置的活动目录，仍会枚举旧录包目录（可设 `AS2_RECORDINGS`）和 `sensor-maps`。建图入口另读 `AS2_MAPS`。离线测试用临时目录，注意旧数据仍可见。独立相机也安装 `requirements/http.txt`，向其中移动依赖前需核对机载环境。

## 后续优先级

1. 给切图、接管、重新进入页面补一条跨进程回归，核对旧实例响应和新草稿，再评估简化会话分支。页面轮询、画面刷新和控制租约的停止条件各异，分别保留。
2. 用同步关节、点云和实测外参评估动态过滤的机体残留与环境误删。当前录包可检查解码、时间覆盖和固定掩码。保留显式实验开关。
3. `nav_drive.py` 作为驱动入口才加载 `nav_boundary.run`，后者按需加载驱动适配。更改前需覆盖独立发布包和自定义驱动入口。

## 本机未发布草稿（历史清单）

以下路径只用于核对原工作区草稿，不属于仓库源码索引。分支 `qkdawn/as2-local-development` 在 `2de5136` 时的本机快照。未提交文件不随 Git 提交同步。盘点时有 10 个已跟踪文件修改、9 个新增文件未跟踪。下面按可独立验证和回退的功能分组。路径从仓库根目录算起。先收尾前两组，再拆分连接文档，最后决定是否保留 C++ 实验。

### 1. JT128 启动重力复核 · 4 个文件

- `onboard/mapping/nav_reference.py` 在启动阶段统计 IMU 质量。`script/check-jt128-frames.py` 复核历史录包。重力对齐、雷达到机体的刚性外参、站姿地面高度是三个不同量。
- `tests/test_nav_sensors.py` 覆盖参考冻结和异常样本。复现参数及历史结果见 `docs/as2-sensors/jt128-frames.md`。收尾时核对静止段与运动段的输出，保留没有轨迹真值的限制。

### 2. 机载只读诊断 · 9 个独占文件

- 页面 `frontend/src/navigation/LiveNavigation.vue` → `frontend/src/navigation/OnboardInspection.vue` → 接口 `web/control/control_api.py` → 会话 `web/navigation/navigation_live.py` → 查询端 `onboard/navigation/inspect_nav.py`。
- 服务文件为 `onboard/navigation/as2-inspect.service` 和 `onboard/navigation/install-inspect.sh`。离线检查只读代码，不执行安装器。
- `tests/test_live_navigation.py` 检查查询与任务命令隔离、日志边界。`tests/browser-live-navigation.cjs` 使用模拟响应检查页面。收尾时保留断连、无响应和查询不提交导航任务的证据。服务运行状态未经本轮验证。

### 3. 局域网 WebRTC 连接 · 3 个独占文件

- 浏览器走 `frontend/src/communication/rtc.js` 的 ICE 候选收集逻辑。命令行走 `script/as2-smoke.py` → `web/communication/local_peer.py`。两条路径单独核对。命令行脚本会连接设备，本轮不执行。
- 收尾前用模拟事件分别验证选中网卡候选出现、提前断开和超时清理。现有 Python 协议测试不能证明浏览器多网卡表现。

**第 2、3 组共用 1 个文件**。`docs/standalone-tools.md` 同时写了诊断通道和 Python 握手。整理提交时按段分开，避免回退一项时带走另一项的说明。

### 4. C++ 碰撞体实验 · 2 个文件

`onboard/perception/build-self-filter.sh` 构建 `onboard/perception/urdf_contains.cpp`。当前运行路径使用 NumPy，未调用该库。先保留本机草稿。若后续实测过滤耗时成为瓶颈，再用同一批点云和姿态比较逐点掩码、耗时与构建成本。

## 复核与更新

在仓库根目录运行以下离线测试，覆盖自体过滤、传感器、导航会话和 WebRTC 协议。浏览器模拟与 ROS 批量仿真另见[离线验证](testing.md)。

```powershell
.venv-webrtc/Scripts/python.exe -B -X utf8 -m unittest tests.test_nav_self_filter tests.test_nav_sensors tests.test_live_navigation tests.test_as2_webrtc
```

每项开发只在这里保留入口、验证边界和下一步。独立提交后移除对应的待整理文件清单，把长期需要的结论放进专题文档，提交历史由 Git 保存。
