# AS2 × Piper 工程开发手册

**2026-12-13 · 本地工作区汇编**　适用于 AS2 EDU、Piper 单臂与 Quest 3。预留第二臂。开发阶段在局域网联调，远端 RTX 6000D 通过互联网提供可选算力。

目标是让操作员在同一工作台建图、选点导航、接管底盘并操作机械臂。团队成员可以同时观察，同一时间只有一名操作员持有整机控制权。

## 当前进度

| 状态 | 范围 | 验收边界 |
| --- | --- | --- |
| 已验证 | AS2 传感器与视频接收、离线回放、网页关节显示 | 详情见真机测试记录。已有短录包不能验收连续移动建图 |
| 已完成单项实验 | MuJoCo 加载 AS2 并完成无控制落地和静置 | 尚未接入网页物理仿真，也未验证四足步态 |
| 源码已核对 | 独立 Piper 工程的 Quest 3 输入、单臂控制与示范采集 | AS2、Piper 与头显尚未整机联调 |
| 本轮计划 | 网页物理仿真与真实数据质量分析并行开展 | 现有离线基线共 58 项通过，不代表新功能已经完成 |
| 后续验证 | 激光定位、地图重定位、Nav2、全身协同、异地接入 | 每项单独验收，不将仿真结果直接当作真机结果 |

**阅读提示**　从第 1 至 5 章了解设计和交付顺序。第 6 至 9 章保留仓库的操作说明与历史数据，网卡、地址和频率只对应当时的测试环境。第 10 章记录维护计划，最后三章收录架构决策与术语。

**操作边界**　阅读本手册不需要连接机器人。初次试用先选择模拟或离线回放。涉及真机动作、系统升级或网络变更的步骤应与离线测试分开安排。

## 目录

- [01　平台架构与控制权](#ch01)
- [02　ROS 2 与 MuJoCo](#ch02)
- [03　建图与自主导航](#ch03)
- [04　Quest 3 与 Piper](#ch04)
- [05　工程实施与验收](#ch05)
- [06　平台启动与 SDK](#ch06)
- [07　传感器部署与排障](#ch07)
- [08　数据链路与隔离](#ch08)
- [09　真机测试记录](#ch09)
- [10　Jetson 升级与恢复](#ch10)
- [11　分布式部署决策](#ch11)
- [12　统一控制与多层地图](#ch12)
- [13　术语表](#ch13)


---

<a id="ch01"></a>

**01　/　方案**

## AS2 与 Piper 全身协同遥操作

[工程实施计划](#ch05)列出首轮任务、依赖、验收方法和已完成的基线检查。

团队通过通用操作终端查看状态、选择导航目标、接入 Quest 3 和采集示范。更换终端不应要求迁移机器人侧服务，也不应让另一名成员自动获得[控制权](#ch13)。本文记录设计目标和已核实的代码边界，真机联合控制尚未验收。

### 部署分工

| 角色 | 设计职责 |
| --- | --- |
| AS2 EDU 与机载计算单元 | 本地感知、定位、导航、运动执行和失联处理。与服务器通信中断时，仍具备本地处理能力。 |
| Piper 控制端 | 复用既有机械臂管理服务、运动学求解和夹爪控制。首期接入一只机械臂，预留第二只机械臂的独立接口。控制端的物理部署位置待定。 |
| Meta Quest 3 | 同时采集两手输入并显示机器人视角。操作者可以一边移动底盘一边操作机械臂，无需切换模式。 |
| RTX 6000D 远端服务器 | 通过互联网接入，承担训练、重建、高层推理和可选的批量仿真。日常仿真与实时运动控制均可独立于远端服务器运行，性能待测。 |
| 通用操作终端 | 团队成员可更换电脑。终端按可用功能接入工作台，不绑定型号、固定地址或某一位成员。 |

[架构决策](#ch11)记录了分布式部署与两个仓库的分工。

系统升级范围仅限 AS2 EDU 的 Jetson Orin Nano 开发计算机。优先评估在机载端原生部署 ROS 2 导航栈，具体版本和升级方式见[附录：Jetson 升级与恢复](#ch10)。

### 地图与遥操作通信

采用二维导航、三维环境、高程、语义四层地图。操作员可在同一空间中查看机器人和目标。Quest 3、浏览器、Nav2 和学习策略共享机载控制入口。

[建图与导航流程草案](#ch03)说明首次建图、再次定位、地图更新和多场景管理的预期行为。

[ROS 2 部署与联调草案](#ch02)列出节点分工、坐标与消息接口、控制权切换和分阶段验收清单。

物理仿真采用 [MuJoCo](#ch02)，与传感器接入并行验证。团队成员通过浏览器查看结果，仿真进程可运行在独立的开发主机上。

| 链路 | 选定方向 | 当前边界 |
| --- | --- | --- |
| Quest 3 → 机载网关 | 先经操作终端转发，最终也支持头显直连 | 先验证无线双向可达性，必要时增加机载无线模块 |
| 机载网关 → AS2 | 宇树 SDK2 与 DDS 作为正式运动通路，保留原有 WebRTC 功能 | 同时只允许一条运动输出路径，SDK2 真机闭环待验证 |
| 机载网关 → Piper | 复用现有管理服务和 CAN 驱动 | 首期单臂，双臂预留 |

建议用 WebRTC DataChannel 传实时手柄输入和可靠会话消息，用媒体轨道传视频，用 Zenoh 分发地图与状态。具体编码、通信频率与超时值均待实测。详见[控制与地图架构决策](#ch12)。

### 访问范围与验收阶段

- 开发阶段在现场或同一局域网内验证工作台和 Quest 3 遥操作。开发阶段无需验收跨互联网的登录、视频回传和真机遥控。
- 最终版本须支持团队成员从异地访问工作台、查看实时状态并在取得控制权后遥操作机器人。
- RTX 6000D 的互联网计算连接独立于操作终端的访问范围。开发阶段仍可使用远端计算资源，无需开放外网遥控入口。

### 团队工作台与整机控制权

- 浏览器是团队的统一入口。普通观察终端无需安装 ROS 2、宇树 SDK 或机械臂驱动。Quest 3 继续使用专用客户端。
- 多人可同时观察同一台机器人。整机同一时间只有一名操作员，底盘、机械臂和夹爪共用这份操作权限。换电脑、打开新页面或连接头显都不能自动取得控制权。
- 操作员须显式申请和交接。验收时用两台独立终端同时观察，检验第二名成员无法直接发动作。交接完成后，原操作员的旧指令必须失效。
- 以上是目标行为。现有 AS2 服务内的控制权检查和 Piper 的设备会话还需要跨终端、跨设备联调。

### 控制与扩展

- 第一阶段按单臂设计。区分手柄、机械臂和夹爪的身份，允许调整手柄与机械臂的对应关系。新增第二臂时，分别维护各臂的安装坐标、反馈、控制权和夹爪状态。
- 单臂候选方案由左摇杆控制平移，右摇杆控制转向，左手位姿调节机身，右手位姿控制机械臂。需要分开验证两手输入时效、切换控制权后的重新接合、机身姿态与行走并发能力。
- 同时操控底盘和机械臂、补偿机身运动以稳定夹爪、自动协调腿臂关节是三个独立的验证目标。不能用第一个目标的演示替代后两个目标的验收。
- 保留主从采集、遥控采集和算法验证用途。失联处置见[导航与遥操作协同](#ch03)。交接过程中如何划分录制片段仍待确认。

### 已核实的实现

[AS2 控制台](#ch06)已有键盘控制与相机预览。[传感器桥](#ch08)用于只读采集。现有本机网页不能直接作为团队共享遥控服务。

[Piper 工作台](https://github.com/selfevolv/piper-master-slave-data-collection/tree/ffd058655ac85d97caa94c23f10d1602d753ea76)已有 [Quest 输入](https://github.com/selfevolv/piper-master-slave-data-collection/blob/ffd058655ac85d97caa94c23f10d1602d753ea76/src/robot_workbench/collection/quest_input.py)、[单手接合与跟随](https://github.com/selfevolv/piper-master-slave-data-collection/blob/ffd058655ac85d97caa94c23f10d1602d753ea76/src/robot_workbench/collection/quest3.py)和[机械臂管理服务](https://github.com/selfevolv/piper-master-slave-data-collection/blob/ffd058655ac85d97caa94c23f10d1602d753ea76/docs/arm-management.md)。仿真已有头显视频回传实现，真机回传与跨网联调尚未验证。


---

<a id="ch02"></a>

**02　/　设计草案**

## AS2 与 Piper 的 ROS 2 部署与联调草案

[平台主方案](#ch01) · [导航场景](#ch03) · [架构决策](#ch12) · [升级与恢复](#ch10)

首个可演示结果是在浏览器中回放真实轨迹、查看地图、选择“实验台前”并预览路径。此阶段不启动设备写入端。本文列出的新包名和接口是设计建议，尚未部署。

### 部署位置

| 位置 | 计划部署 | 依赖边界 |
| --- | --- | --- |
| 机载 Jetson | 传感器接入、里程计、二维地图、定位、Nav2、整机控制权管理、AS2 适配 | 先验证原始数据和计算余量，机载控制不等待远端服务器回复 |
| Piper 控制端 | 既有机械臂管理服务、求解器和 CAN 驱动 | 物理部署待核实。通过既有会话接入，避免重复打开设备 |
| 局域网工作台 | Web 服务、状态分发、地图交互、Quest 3 输入接入 | 先在局域网联调，浏览器只向网关请求任务。现有本机服务仍保持原访问边界 |
| 仿真主机 | MuJoCo 单场景物理仿真、测试输入和状态输出 | 先在可用开发机上测算力，日常测试不要求联网或使用远端 GPU |
| RTX 6000D 服务器 | 离线重建、训练、可选批量仿真及语义推理 | 通过互联网访问，延迟到达的结果须核对任务与地图版本 |

先用隔离的 Ubuntu 22.04 与 ROS 2 Humble 环境验证上游样例和录包，长期发行版待兼容性测试后确定。首版以二维导航与三维轨迹显示为主，高程与语义图层分开验收。

### 建议的工作空间

将新增包放在 AS2 项目的 `ros2_ws/src/` 下。Piper 项目继续独立维护。表内名称用于划分职责，包可以包含多个节点。

| 包 | 主要节点或内容 | 职责 |
| --- | --- | --- |
| `as2_description` | 机器人模型、robot_state_publisher | 发布机身、传感器和机械臂的几何关系，记录实测安装外参 |
| `as2_sensors` | sensor_adapter | 复用原始消息，检查时间与字段，输出点云和雷达 IMU |
| `as2_localization` | odom_adapter、点云投影 | 对接禾赛 FAST-LIO，换算机身位姿与速度，生成平面扫描 |
| `as2_navigation` | 建图与定位启动文件、Nav2 参数、任务管理 | 按场景互斥启动建图或已知地图定位，管理目标和路径预览 |
| `as2_interfaces` | 输入、会话和反馈消息定义 | 统一机器人、操作员、任务、地图及手柄输入的标识 |
| `as2_coordination` | control_manager、意图检查、设备适配器 | 统一整机控制权，处理接管、超时、辅助遥操作与执行反馈 |
| `as2_gateway` | Web 与 Quest 接入、只读状态分发 | 对接现有工作台，区分观察者和当前操作员 |
| `as2_sim` | MuJoCo 场景、状态桥接和导航测试接口 | 区分运动学测试、物理仿真和录包回放，标明反馈来源 |
| `as2_bringup` | 分阶段启动与配置 | 回放、在线只读、仿真和现场控制分别启动。回放不加载真机写入端 |

### 低算力仿真方案

以 MuJoCo 为物理仿真引擎。优先用单个场景和单台机器人运行无画面的物理步进，浏览器按需显示抽样状态。先关闭相机、密集雷达模拟与多场景并行，再逐项测量额外开销。仿真主机与普通观察终端可分开部署。

**已有资源与缺口**

- [宇树 AS2 模型](https://github.com/unitreerobotics/unitree_ros/tree/42af0795621533717003885bdcbe1c88266a1ce4/robots/as2_description)提供 MJCF 和 URDF。[数字孪生构建脚本](../script/build-as2-twin.py)已使用 MJCF 核对关节顺序。该脚本的本地缓存将网格平铺保存，而 MJCF 引用 meshes 子目录，正式集成时应还原资源路径并核查碰撞几何、惯量与执行器。
- [网页模拟控制](../web/as2_demo.py)可测试按键和状态显示，尚无动力学步进。继续保留此入口，界面区分演示、录包、运动学测试、MuJoCo 和真机数据。
- [宇树官方模拟器](https://github.com/unitreerobotics/unitree_mujoco#as2-simulation)提供 AS2 场景和 unitree_hg 低层接口。模拟器中的位置与速度反馈并不代表提供原厂高层 SportClient 行走服务。四足行走需另行接入并验证兼容的步态控制器。

**分开验收**

| 测试 | 初始做法 | 能验证的范围 |
| --- | --- | --- |
| 导航与交接 | 轻量平面运动学模型接收仲裁后的速度，按仿真时钟更新平面位姿，使用简化场景或测试扫描 | 路径跟随逻辑、任务暂停、接管、交接和重连。不能据此判断四足稳定性或真实停止距离 |
| 物理与机械臂 | MuJoCo 先加载 AS2 单机场景，再按确认的安装位姿与质量参数接入单臂和夹爪 | 模型能否加载、关节对应、接触及自碰撞。步态控制器就绪后再测负载和边走边操作 |
| 激光定位 | 独立回放真实点云与雷达 IMU，仿真真值只用于误差对照 | 验证定位与建图链路，避免以理想位姿代替算法输出。录包无法响应新规划的运动 |

**算力验收**

先记录[无画面物理步进](https://mujoco.readthedocs.io/en/stable/APIreference/APIfunctions.html#mj-step)的仿真时长与墙钟时长之比、CPU、内存和控制周期延迟。然后依次加入浏览器显示、单臂和相机，分别复测。比值持续低于 1 时标记为离线测试，不作为实时 Quest 操作体验的验收结果。

仿真使用独立通信域和仿真时钟。仅启用仿真输出适配器，禁止启动真实 DDS 运动写入、WebRTC 真机控制或 Piper 硬件连接。

**本机离线基线，2026-12-13**

系统 Python 3.13.1 与 MuJoCo 4.1.0 已完成一次小规模测试，项目 Python 环境尚未集成该依赖。在内存中修正网格查找路径并加入平面，加载上述官方 AS2 模型，识别出 12 个执行器和 41 个传感器定义。初始机身高度设为 0.65 米，输入为零，模型落地后静置。每次重建仿真数据并批量推进 5,000 步，每步 2 毫秒。预热一次后，三次推进 10 秒仿真时间分别耗时 0.05927、0.05892、0.06041 秒，未报告求解警告。

计时只覆盖批量物理步进。未计入模型加载、步态控制、Piper、相机与雷达渲染、ROS 2 或 Quest 3 链路。不能据此推算行走性能、逐帧控制时延或头显帧率。

### 从真实传感器到地图

1. 在无线预览限流之前采集。核对 [DDS 话题清单](as2-sensors/topics.csv) 中的 `/utlidar/cloud_livox_mid360` 与 `/utlidar/imu_livox_mid360`。话题名不能证明雷达型号。保留原始 CDR、消息头时间和逐点时间，验证连续性、外参、轴向与单位。
2. 用 [禾赛 FAST-LIO](https://github.com/HesaiTechnology-Spatial-Perception/FAST_LIO_Hesai) 回放。其[里程计发布逻辑](https://github.com/HesaiTechnology-Spatial-Perception/FAST_LIO_Hesai/blob/ROS2/src/laserMapping.cpp#L695-L730)使用 `camera_init → body`，需核对参考点并补足经验证的机身速度。禁止把未填写的速度当作实测静止。
3. 在校正倾斜和过滤机器人自身点云后，按实测离地高度投影出平面扫描。保留原始三维点云供近场障碍检查。二维切片本身不足以判定台阶、悬空障碍或落差。
4. 首次建图用 [SLAM Toolbox](https://github.com/SteveMacenski/slam_toolbox/tree/humble)，保存栅格地图及可选位姿图。已有地图模式用 Map Server 和 AMCL，测试跨起点重定位。加载成功后仍需判断定位质量，失败时允许人工给出初始位姿。

| 坐标变换 | 唯一发布方 | 核对要点 |
| --- | --- | --- |
| `map → odom` | 建图时 SLAM Toolbox，定位时 AMCL | 同时只运行一个发布方 |
| `odom → base_footprint` | odom_adapter | 连续水平位姿，定位修正不应令局部运动突跳 |
| `base_footprint → base_link` | 机身状态适配节点 | 根据有效观测给出高度、横滚和俯仰，避免重复计入偏航 |
| `base_link → 传感器及机械臂基座` | 机器人模型 | 依实测外参配置。第二臂独立命名，未安装时不发布虚构姿态 |

### 最小接口清单

以下为约定的逻辑接口。上游节点使用启动文件重映射，浏览器不直接发布设备指令。

| 类型 | 逻辑名称 | 数据或行为 |
| --- | --- | --- |
| Topic | `/lidar_points`、`/lidar_imu` | `sensor_msgs/PointCloud2`、`sensor_msgs/Imu`，保留同一设备时基 |
| Topic | `/odom`、`/scan`、`/map` | `nav_msgs/Odometry`、`sensor_msgs/LaserScan`、`nav_msgs/OccupancyGrid` |
| Topic | `/teleop/input` | 双手独立的追踪标志、位姿、摇杆、按键、采样时间、序列号和会话代次 |
| Topic | `/nav/cmd_vel` | 将 Nav2 最终速度输出重映射至此，作为仲裁输入。禁止绕过协调节点写入 AS2 |
| Topic | `/control/status` | 控制者、当前来源、任务状态、限制原因、反馈是否新鲜、停止是否已确认 |
| Service | `/control/acquire`、`/control/release` | 整机控制权申请与释放，交接后旧会话失效 |
| Service | `/mission/pause`、`/mission/resume` | 自研任务层保存目标和地图版本，取消旧动作或重新发起规划。受理结果与实际停止分别报告 |
| Action | `/compute_path_to_pose` | [路径预览](https://github.com/ros-navigation/navigation2/blob/humble/nav2_msgs/action/ComputePathToPose.action)，只请求规划 |
| Action | `/navigate_to_pose` | [执行目标](https://github.com/ros-navigation/navigation2/blob/humble/nav2_msgs/action/NavigateToPose.action)，需显式授权、定位有效及目标版本匹配 |

回放使用独立通信域和统一回放时钟，隔离真机写通路。实时输入拒绝旧会话、重复序号和过期帧，授权失效时不补发积压输入。设备状态与任务受理分别记录，软件停止请求不能替代现场独立急停。

### 开发与验收顺序

| 阶段 | 验收场景 | 需要留存的证据 |
| --- | --- | --- |
| 1. 数据基线 | 从机载侧录制含静止、直行、转弯和回到起点的连续数据。首轮人工操作单独安排 | 原始录包、发布与接收间隔、最大缺口、点云与 IMU 时间覆盖、标定记录 |
| 2. 隔离回放 | 重复回放同一段轨迹，检查机身朝向、速度、时间和闭合偏差 | 轨迹对照、起终点偏差、TF 唯一发布者及缺失统计 |
| 3. 地图与定位 | 保存地图，从另一段不同起点的数据恢复定位，测试错误地图和定位不确定的情况 | 地图版本、定位结果、未通过时禁止执行的记录 |
| 4. 浏览器选点 | 选中“实验台前”预览路径，第二名成员同时查看 | 路径、目标朝向、无设备写入、旁观者操作被拒绝 |
| 5. 仿真接管 | 导航途中接管、交接、模拟掉线和旧包重放。与阶段 1 并行准备 MuJoCo 模型和算力基线 | 旧输入被丢弃、暂停目标被保留、恢复后从当前位置重新规划。另列物理仿真结果 |
| 6. 现场联调 | 单独验证底盘与机械臂的实际执行和停止反馈，再分阶段验证协同 | 实测轨迹、停止延迟、故障记录和操作员确认。导航中操臂单独验收 |

每一阶段独立记录结果。轨迹误差、重定位可信度、通信时限和运动限制的数值待基线实测后确定。现有[无线接收记录](#ch09)可用于排查传输间隔，尚不足以验收移动建图。


---

<a id="ch03"></a>

**03　/　设计草案**

## 建图与导航流程草案

[平台主方案](#ch01) · [地图与控制架构](#ch12) · [术语表](#ch13)

团队已初步认可以下使用流程。首版范围和验收场景是讨论稿，尚未部署或通过真机验证。

### 建议的首版验收

以同一间实验室的两次使用为例。第一次由操作员带机器狗建图，第二次从不同位置启动，目标是复用已有地图到达“实验台前”。

| 步骤 | 操作 | 期望结果 |
| --- | --- | --- |
| 首次建图 | 新建场景，人工遥控机器狗采集环境 | 工作台能同时查看轨迹、二维导航地图和三维点云，操作员可以检查并保存 |
| 设置目标 | 在实验台前标记停靠位置和朝向，命名为“实验台前” | 重新加载场景后能按名称选中该目标 |
| 再次启动 | 从不同位置加载已保存的地图 | 优先尝试自动重定位。结果不可靠时允许人工指定初始位姿并重新检查。定位未确认前禁止自主出发 |
| 发起导航 | 选择“实验台前”并查看规划路径 | 操作员明确开始任务后才允许移动。到达时可对照目标位置和朝向检查结果 |
| 临时障碍 | 路线上短暂出现障碍物 | 当前规划考虑障碍，静态地图保持原样。障碍解除后依据新观测更新可通行区域 |

### 地图更新

二维、三维、高程和语义描述的是地图内容。静态、半静态和动态描述的是环境变化的持续时间。两种分类可以同时使用。

| 变化类型 | 示例 | 建议的处理方式 |
| --- | --- | --- |
| 静态 | 墙体、固定隔断 | 经确认后保存新版本，保留旧版本以便回退 |
| 半静态 | 移动过的实验台、长期摆放的箱子 | 立即纳入避障，多次观测后再判断是否更新长期地图 |
| 动态 | 经过的人员、其他机器人 | 根据当前观测更新。传感器失联时不能仅凭超时推断道路已清空 |

### 后续扩展

- 在保留人工建图的基础上加入自主探索，允许人工接管。
- 分场景管理地图版本、命名目标点、禁行区和限速区。切换场景时避免误用上一场景的同名目标。
- 逐步接入高程和语义信息，验证同一个目标在各层地图中的位置一致。

### 导航与遥操作协同

以下为初步认可的设计方向，需在隔离环境验证后再安排真机联调。

| 场景 | 目标行为 | 恢复条件 |
| --- | --- | --- |
| 导航途中人工接管 | 暂停任务，保留场景、地图版本和目标点。撤销旧导航输出，确认停止后允许手动输入 | 操作员选择继续，重新确认定位和目标有效性，从当前位置重新规划 |
| 人工操控接近障碍 | 依据已验证的感知结果限制危险方向的速度，界面说明原因 | 重新观测到通行空间后解除对应限制，不补发旧指令 |
| 导航中操臂 | 长期允许同一操作员授权导航控制底盘并手动操臂。首版禁用并发真机输出，先验证负载、重心变化、碰撞范围和步态稳定性 | 验证通过后单独开放，禁止手动和自主同时驱动底盘 |
| 遥操作链路中断 | 机载端撤销运动授权，请求底盘停止和机械臂保持。停止或保持未获反馈时明确提示状态未知 | 重连、重新取得控制权并主动接合，不自动恢复 |
| 自主导航时负责监督的操作终端失联 | 首版暂停任务并保留目标。仅旁观者退出不影响任务 | 重新授权并确认继续，重新规划 |
| 仅远端服务器离线 | 机载定位和本地导航可继续，依赖远端计算的任务标明能力不可用 | 恢复连接后校验结果是否仍对应当前任务和场景 |

接管后若更换地图或移动了目标点，提示操作员重新确认目标。主动松开单侧握把、单手追踪中断和双手连接中断的处理粒度仍待确认。

具体节点、接口和测试顺序见 [ROS 2 部署与联调草案](#ch02)。


---

<a id="ch04"></a>

**04　/　交互草案**

## Quest 3 与 Piper 联动设计

### 一次任务如何完成

操作员在工作台选择“实验台前”，预览路径并授权导航。到达后通过 Quest 3 接管，确认底盘运动状态和机械臂反馈，再接合手柄。操作者可调整底盘和夹爪位置。任务结束后主动释放控制，示范数据进入待复核状态。当前场景用于定义联调目标，尚未完成整机演示。

### 双手柄候选映射

| 输入 | 预期动作 | 需要验证 |
| --- | --- | --- |
| 左摇杆 | 前后移动与左右横移 | 回中、死区、侧向运动反馈 |
| 右摇杆 | 水平控制转向，纵向调整速度上限 | 避免操作机械臂时误调速度 |
| 左侧握把、左扳机 | 分别接合底盘移动与机身姿态调节 | 独立松开、追踪失效、双手不同步 |
| 左手位姿 | 高度、俯仰与横滚 | 机身控制能否与行走同时生效 |
| 右侧握把、右手位姿 | 接合后按手柄相对位姿控制单臂 | 首帧对齐、越限、重新接合时无跳变 |
| 右扳机 | 控制夹爪开度 | 夹持过程中断线和恢复的处理 |
| 头显 | 视频、空间环境和任务反馈 | 区分单路视频、三维重建与真双目图像 |

这是整机候选布局。现有 Piper 应用还支持面键和自定义接合方案，联调前须检查绑定冲突。第二臂安装后需重新分配双手位姿输入。

### 接入与隔离

| 环节 | 选择与边界 |
| --- | --- |
| 头显输入 | 首期复用 PiperPilot 和操作终端，后续扩展头显直连。单手验证通过不能代替双手有效性检查 |
| 通信 | 拟将连续位姿和摇杆与可靠会话事件分开传输。检查时效与序号，重连后拒绝上次会话的指令 |
| 设备 | 机载协调模块管理控制权，AS2 优先走官方 SDK2，Piper 复用管理服务。保留原有 WebRTC 功能 |
| 仿真 | 运动学路径演练、MuJoCo 动力学、真实采集回放分别标记。仿真和回放不启用真机写入 |
| 数据 | 每次演示关联任务、地图版本、控制来源、双手输入、底盘和机械臂实测状态，区分意图、接口回执与实际运动 |

### 联调的三个层次

1. 同时遥操作。验证两手输入和底盘、机械臂的指令分配。先在隔离环境测试接管和断线。
2. 机身运动补偿。移动底盘，对照夹爪在机身与世界坐标系中的轨迹。记录偏差，核对外参和时钟。
3. 全身运动协调。评估步态、负载、重心变化、臂展和碰撞。导航中自动行走与同时操臂需独立验收。

尚待确定的参数包括手柄限速、追踪超时、可接受的端到端延迟、具体安装外参、夹持恢复策略和步态控制器。真机视频回传头显还需实测。

参考 [Piper 采集流程](https://github.com/selfevolv/piper-master-slave-data-collection/blob/ffd058655ac85d97caa94c23f10d1602d753ea76/docs/collection.md) 和 [机械臂管理服务](https://github.com/selfevolv/piper-master-slave-data-collection/blob/ffd058655ac85d97caa94c23f10d1602d753ea76/docs/arm-management.md)。需要该私有仓库的访问权限。


---

<a id="ch05"></a>

**05　/　任务清单**

## AS2 工程实施计划

首轮目标是让团队打开模拟页，看到由 MuJoCo 计算的 AS2 机身与关节状态，同时为真实轨迹和地图准备可复核的数据。第一轮无需刷写 Jetson、接入远端 GPU 或向机械狗发送运动指令。

本计划是建议的交付顺序。只有基线检查已完成，后续任务尚未实施。角色用于划分责任，同一人可以承担多个角色。

### 已完成的基线检查

2026-12-13 在现有工作区执行。结果反映本机环境，不能代替团队成员在全新环境中的复现。

| 检查 | 结果 | 影响 |
| --- | --- | --- |
| Python 控制台和 WebRTC | 43 项通过，传感器模块按环境要求跳过 | 保留模拟与真机接口隔离、失焦锁定等回归测试 |
| DDS 专用环境 | 单独执行上述传感器模块，9 项通过 | 后续仍按独立环境测试 |
| Node.js 前端 | 6 项通过 | 可复用 12 关节映射、取景与过期数据处理 |
| 两份本地录包 | 完整性检查通过，分别含 7、11 帧点云和 453、679 帧雷达 IMU | 可做解析和缺帧测试。两段点云设备时间均有约 1.4 秒间隔，不能验收连续轨迹 |
| MuJoCo 离线试验 | 模型可在系统 Python 下加载并推进物理时间 | [试验条件](#ch02)含临时资源路径修正。项目依赖、步态和网页数据连接尚未实现 |

当前工作区包含未提交的功能和文档。编码前按功能核对变更并保存可恢复的基线。保留现有工作，不把密钥、缓存和原始录包放入源码提交。

### 第一轮任务

#### A 组　先让网页显示物理仿真

| 编号与责任 | 依赖 | 交付物 | 完成标准 |
| --- | --- | --- | --- |
| A1 仿真 | 无 | 独立仿真环境、模型资源清单、无画面启动与自检命令 | 在无本机缓存的环境中能按固定版本还原资源，核对 12 个关节名称与方向。模型缺失时显示明确错误 |
| A2 接口 | A1 的字段约定 | 状态样例、只读状态接口及自动化测试 | 含数据来源、运行实例、帧号、仿真时间、基座位置与四元数、带名称的关节角。约定米、弧度和四元数顺序，重置后旧帧失效 |
| A3 前端 | A2 样例即可开始 | 在现有模拟页增加 MuJoCo 入口，保留原按键演示 | 可启动、暂停、单步、重置。通过样例验证机身平移、转动和单关节变化，断开时标记过期，不把缺失角度显示为零 |
| A4 联调 | A1–A3 | 一个离线演示入口、复现说明、隔离与性能测试记录 | 浏览器接收物理状态，暂停后不再前进，单步推进一个物理步，重置恢复同一起点。重复操作不产生真机连接或指令 |

现有 [模拟后端](../web/as2_demo.py)保留作界面演示。[工作台](../web/dashboard.py)和[三维模型](../web/sensors/ui/twin.js)复用已有路由和关节装配。先把无控制落地测试做成可复现实验，明确标注实验类型。未接入步态控制器时，不能把网页上的平移表现解释为物理行走。

**首轮演示脚本**　断开机器人网络，打开模拟页，选择 MuJoCo。确认显示运行实例、仿真时间和关节反馈。依次暂停、单步、重置，再停止仿真进程，检查网页提示和真机接口调用记录。将无画面与开启浏览器显示时的实时倍率、CPU、内存和延迟分别记录。性能目标在测得基线后确定。

#### B 组　准备真实定位数据

| 编号与责任 | 依赖 | 交付物 | 完成标准 |
| --- | --- | --- | --- |
| B1 数据 | 已有录包 | 在[离线检查工具](../script/check-as2-bag.py)中增加设备时间分析 | 对两份录包分别报告相邻帧最大间隔、时间倒退、重复帧、逐点时间范围与每帧 IMU 覆盖，区分文件可读和数据连续 |
| B2 机载 | 可访问开发板时 | 只读盘点、原生数据源与存储验证、分段录制方案 | 按[检查附录](#ch10)核对环境。在无线预览限流前验证来源，检查分段边界、容量和时间基准，不改原厂服务 |
| B3 现场采集 | B1、B2，另行安排现场人员 | 建图用轨迹和另一条不同起点的定位轨迹 | 由现场人员操作并记录静止、直行、转弯和回到起点的过程，保留参考点、安装外参和质量报告。缺口原因未查清前不用于正式验收 |
| B4 定位 | B3，或先用独立参考数据验证环境 | 隔离回放、里程计适配与轨迹对照 | 复核坐标轴、速度方向、时间戳和闭合偏差，禁止用仿真真值或占位零值代替估计结果 |

B1 与 A1 可立即并行。B2、B3 等待现场条件时，A 组仍可独立交付。无真实轨迹时可以用标记清楚的测试场景检查网页流程，真实地图验收仍需 B4。

### 后续里程碑

| 交付 | 前置条件 | 演示和验收 |
| --- | --- | --- |
| M2 真实轨迹与地图 | B4 | 回放轨迹，保存实验室地图。用另一段录包重定位，错误地图和定位不确定时拒绝开始任务 |
| M3 网页选点与路径预览 | M2 | 选择“实验台前”并预览路径。预览不会驱动设备，另一个浏览器可同时观察 |
| M4 控制权与接管演练 | A4 和可响应控制输入的测试环境 | 用两个操作终端和模拟输入检查控制权交接、旧包拒绝、断线暂停与显式恢复。单独验证 Quest 双手输入、Piper 单臂模型及步态控制器 |
| M5 有人监督的现场联调 | M3、M4 和现场验收条件具备 | 先分别验证 AS2 与 Piper 的输入、停止和反馈，再验证单臂联动。导航中操臂另验负载、碰撞范围和稳定性 |

四层地图、高程与语义推理、自动探索、双臂和异地访问保留在后续范围。先完成室内单层地图与单臂任务，再根据实测结果安排增强功能。

### 可复查的离线命令

在项目根目录使用已配置的环境执行。以下命令不启动真机控制。录包命令仅针对本地已有的两份样本。

```powershell
.\.venv-webrtc\Scripts\python.exe -B -X utf8 -m unittest discover -s tests
.\.venv-dds310\Scripts\python.exe -B -X utf8 -m unittest discover -s tests -p test_as2_sensors.py
node --test tests/dashboard.test.js tests/as2-twin.test.mjs
.\.venv-dds310\Scripts\python.exe -B -X utf8 script/check-as2-bag.py sensor-recordings/as2-20261212T140115-180748Z
.\.venv-dds310\Scripts\python.exe -B -X utf8 script/check-as2-bag.py sensor-recordings/as2-20261212T140421-856784Z
```

参阅[平台主方案](#ch01)、[ROS 2 接口](#ch02)和[导航场景](#ch03)。


---

<a id="ch06"></a>

**06　/　现有功能**

## AS2 平台入口

[工程实施计划](#ch05) · [总体架构](#ch01) · [ROS 2 与 MuJoCo 设计](#ch02)

打开 [工作台](http://127.0.0.1:8765/) 查看数字孪生和最近录制。工作台只读真机控制会话的当前数据，未连接时显示模型预览，不自动连接或保存机身数据。导航中的「感知采集」「地图导航」「数据中心」由 8780 服务提供。

完成下文两个环境的安装后，在项目目录的两个 PowerShell 窗口分别运行以下命令，启动时均不连接真机。

```powershell
.\.venv-webrtc\Scripts\python.exe -X utf8 web\dashboard.py
```

```powershell
.\script\start-as2-sensors.ps1 -Mode idle
```

## AS2 数据采集中心

已搭建无线 CycloneDDS、Zenoh Bridge 和 WebRTC 只读采集。当前实验室 Windows 环境可执行

```powershell
Set-Location D:\EmbodiedAI\piper_as2
.\script\start-as2-sensors.ps1 -Mode bridge -Source 192.168.1.89 -Robot 192.168.1.96
```

打开 [127.0.0.1:8780](http://127.0.0.1:8780/)。使用 `script/stop-as2-sensors.ps1` 停止。无线段为 AS2 到电脑的 DDS，官方 Zenoh 桥运行在本机。首次安装、IP 或端口变化时请看 [部署与排障](#ch07)。另见 [技术选型](#ch08)、[真机测试](#ch09) 和 [话题清单](as2-sensors/topics.csv)。

## 直连机械狗
直接用网线把机械狗接到电脑上
```
ssh unitree@192.168.123.18
```

## 路由器方式连接
```
ssh -b 192.168.123.99 unitree@192.168.123.18
```
“192.168.123.99”是我的有线网口
在 SSH 提示时输入设备密码。

### Windows 有线直连 AS2 EDU

将电脑的有线网卡直接接到 AS2 的 RJ45 开发口，Wi-Fi 可继续联网。在项目目录打开 PowerShell 后运行以下命令。

```powershell
.\script\as2-ssh.ps1
```

该脚本针对机载地址为 `192.168.123.18` 的设备。它使用当前已连接的物理以太网卡，有多张网卡时可通过 `Get-NetAdapter -Physical` 查看编号并指定 `-InterfaceIndex 97`（以实际编号为准）。缺少 `192.168.123.99/24` 时会请求 Windows 管理员权限，临时为直连网卡添加此地址，保留 DHCP，不配置网关。电脑重启或重新插拔网卡后可重新运行。仅检查已配置的连接可用 `.\script\as2-ssh.ps1 -Check`，不会改地址或登录。

首次登录核对主机指纹后，在 SSH 窗口输入机载账号的密码。此开发板已安装 ROS 2 Foxy，登录后可在 Bash 中运行 `source /opt/ros/foxy/setup.bash` 和 `ros2 --help`。用 `exit` 退出会话。

### Windows 键盘控制台

在仓库根目录用 PowerShell 首次安装独立环境。

```powershell
uv venv --python 3.12 .venv-webrtc
uv pip install --python .venv-webrtc/Scripts/python.exe -r requirements-webrtc.txt
```

从仓库根目录启动。可省略 `--ip` 和 `--source`，也可替换为当前设备地址和本机网卡地址。这两个参数只预填表单，不发起连接。

```powershell
.\.venv-webrtc\Scripts\python.exe -X utf8 web\dashboard.py --ip 192.168.1.96 --source 192.168.1.89
```

- <http://127.0.0.1:8765/> 默认进入平台总览。模拟控制位于 [仿真实验](http://127.0.0.1:8765/simulation)。模拟与 WebRTC 使用独立的接口和状态，原 DDS 启动方式仍可单独使用。同一端口只能运行一个服务，必要时用 `--port` 指定其他端口。
- <http://127.0.0.1:8765/real> 输入 IP 或序列号，填写 AES 密钥并连接。连接后默认锁定，只有收到有效的运动状态帧、确认现场条件并显式启用控制后，动作键才可用。需要查找密钥时在本机运行 `.\.venv-webrtc\Scripts\python.exe -X utf8 script\as2-bound-devices.py`，勿分享密钥。
- 真机控制授权属于当前页面和本次 WebRTC 连接。切换窗口或标签页、页面心跳中断达到 1.5 秒、运动反馈（`rt/sportmodestate`）超过 650 毫秒没有更新时，控制台保留授权和档位，取消旧输入并请求停止正在进行的移动。回到原页面且反馈恢复后，重新按键即可操作。其他页面不能续用或抢占授权。累计帧数和 LowState 延迟仅供诊断。单次 GetState 查询不能解锁。短按为定时点动，长按移动需持续续期，松开请求停止。
- 运动帧缺失字段或传感器全零时暂停输入，收到正常帧后保留原授权。切换到其他窗口后，仍可见的页面继续更新状态。手动锁定、关闭或刷新页面、设备明确报错、WebRTC 断开后需要重新启用。若浏览器异常退出，原页面未能释放授权，请先确认机器狗停稳，再断开并重新连接。
- 真机页根据最近 2 秒的运动帧和最近 5 秒的底层帧估算接收频率（Hz），并显示近 60 秒的运动反馈中断次数。运动反馈间隔超过 650 毫秒计一次，持续中断只计一次。暂停或样本不足时频率显示为「—」。
- 真机页默认订阅 `rt/lowstate`（SDK 映射到 `rt/lf/lowstate`）。LowState 收到数据后显示 IMU 姿态和前 12 个关节中带数值角度的数量，超过 3 秒未更新就隐藏旧值。该订阅仅供诊断，不会延长控制权限。
- 无线连接出现两次运动反馈中断，两次恢复间隔小于 60 秒时，控制台暂时退订 LowState，保留运动状态。自最近一次恢复起连续 90 秒未再中断，且控制已锁定、动作空闲，才重新订阅。降载期间视频预览上限为空闲时 10 帧/秒、移动时 5 帧/秒。
- `POST /live/status` 返回的 `timing` 包含近 60 秒中断次数、WebRTC 选定的发送路径和 SCTP 接收端等待补齐的数据块数。每 100 毫秒采样一次，最近中断峰值只统计该次帧间隔内的样本。该数值不能直接换算为丢包率。底层库不提供对应信息时返回空值。
- 空格只请求停止行走，不起身。Esc 按页面显示的动作执行。停止和退出姿态后保留完整授权，旧按键失效。仅限退出坐姿的单次授权使用后失效。只有 Esc 显示「锁定控制」时才主动锁定。在步态模式下停止行走，坐姿下退出坐姿，机身调节时恢复平衡站立，侧倾、倒立和后腿站立时退出对应姿态。趴下或阻尼时保持原姿态，表演、跳跃、翻滚期间只取消后续输入并锁定。Esc 不能保证中断动作，也不能替代硬件急停。网络中断时指令可能无法送达。真机测试应有现场人员看护、留出空旷区域并准备独立的物理遥控手段。不要同时用其他客户端操作。
- 真机可用 V 或页面上的「行走 / 姿态」切换 WASD。切换前先松开所有方向键，切换后重新按键。姿态模式禁用 Z/C 转向。真机已进入机身姿态或高度控制时，切回行走先请求机身复位，确认后才恢复行走键。
- 行走模式支持键盘和多点触控组合移动。前后（W/S）、横移（A/D）和转向（Z/C）每组可选一个方向。按住 W 和 Z 可边前进边左转，松开 Z 继续前进，松开最后一个键请求停止。斜向平移时两个分量各乘以 1/√2。相反方向同时按下、触控取消或窗口失焦会取消整组输入，松手不会恢复旧动作。
- 真机连接协商时优先选择当前本机网卡地址和目标 IP。某一媒体通道未提供匹配地址时保留它的原始候选，实际路径见 `timing.ice_route`。
- 控制台将组合方向合成一条 Move 指令，发送前重新校验控制权和运动反馈。事件循环拥堵时只保留最新方向，松手后丢弃尚未发送的旧输入。页面中的指令间隔和排队时间在本机 SDK 调用端测量，不能推算真机执行延迟。以 20 Hz 为目标发送，按键每 90 毫秒续期，450 毫秒未续期会停止。机身调节模式下先按 R 恢复平衡站立，再移动。
- 真机动作区「遥控速度」控制下一次移动的前后、横移和转向指令值。精细（默认）为 0.12 m/s、0.08 m/s、0.25 rad/s，标准为 0.30 m/s、0.16 m/s、0.55 rad/s，快速为 0.48 m/s、0.24 m/s、0.85 rad/s。页面将转速换算为度/秒。选择档位不会发出动作，移动中不可改速，锁定控制、断开连接或刷新页面会恢复精细档。9 和 0 仍调用设备的 SpeedLevel，页面数字仅表示指令值。
- 姿态模式下 W/S 控制抬头或低头，A/D 控制机身左右摆。原有 J/L 和 U/O 快捷键也可用。键盘和触控按钮都支持按住渐调，俯仰和左右摆可同时输入。姿态栏可单独选择灵敏度，锁定控制后恢复标准档。精细、标准、灵敏三档每轴首步与后续增量分别为 0.01、0.03、0.04 弧度，目标间隔分别为 70、50、45 毫秒，达到 0.08、0.12、0.16 弧度后保持。面板显示的是每轴目标上限，实际角度和响应时间取决于设备及通信。上一条指令收到回执后才发送下一条，只处理当时仍按住的方向，不补发错过的中间值。松开一键仅将对应轴归零，松开最后一键或按下相反方向时请求 `Euler(0, 0, 0)`，按 R 通过 `BalanceStand` 退出姿态模式。高度和行走不能与姿态组合。控制被锁定或通信中断时会丢弃待发输入，回正结果以实际机身为准。
- 只有当前页面已授权、状态新鲜且姿态与按钮一致时，Esc 才能切换姿态。这台 AS2 在保持坐姿时，运动帧的 `progress` 和 GetState 的 `process_state` 都可能持续为 1。控制台保留原始标记，单独识别坐下过程、稳定坐姿和退出请求。恢复连接后会重新采样。
- 稳定坐姿仅用于确认坐下结果及判断是否可请求退出。模式 23 持续至少 2 秒，最近 1.5 秒内至少有 12 帧覆盖 1 秒、间隔不超过 250 毫秒。要求 IMU 和速度读数有效，陀螺仪有更新，俯仰在 −50° 到 −30° 之间，横滚绝对值不超过 10°，各轴相对首帧变化不超过 1°，各轴速度不超过 0.02 m/s、角速度不超过 0.05 rad/s。这些阈值根据本机静坐采样制定。
- 若坐姿持续上报忙碌，按 M 或页面显示「退出坐姿」时按 Esc 会先查询 GetState。仅当查询在 450 毫秒内返回坐姿空闲，或状态为 23 / SIT / 1 且上述稳定判定仍有效时，才请求一次 `Sit(False)`。姿态、输入授权、停止状态及数据新鲜度会在发送前再次检查。设备接受与实际起身分开判断。仅限退出坐姿的授权不开放行走，查询失败时保留，发出退出请求时失效。
- 真机的 StopMove 由独立线程通过现有 WebRTC 连接发送。松键先注销本次移动，重复的停止请求共用正在等待的回执。控制台等待 50 毫秒后若仍无结果，会返回 HTTP 202 和 `stop_pending: true`。这仅表示控制台已受理，不能用来判断机器狗是否停稳。此时页面继续更新状态，禁止开始新运动。单次 SDK 回执超时为 1 秒，失败后自动重试最多两次。若仍未确认，检查设备并手动重试停止。回执成功后不会重放先前按键。
- 移动命令没有执行回执，速度档位也无法从此状态流回读。点云页为静态示例，实时点云请用下文的 DDS 服务。
- 前置相机由本页的「开启视频」或「关闭视频」控制，连接前可切换自动预览。选择仅保存在本标签页，刷新后仍生效。运动反馈延迟时降低预览帧率，视频通道保持可用。画面中断时保留最后一帧并标为「画面停滞」，收到新帧后立即更新。手动关闭或断开真机连接后隐藏画面。所有页面停止请求后，正常播放中的视频通道约 1.2 秒后关闭。

可在仓库根目录的 `.env` 文件中填写 `UNITREE_ROBOT_IP` 和 `UNITREE_AES_KEY`。密钥以明文保存在本机，Git 已忽略该文件。网页连接时密钥栏留空即可，服务器只对匹配的设备 IP 读取密钥，手填值优先。保存后下次连接生效。

原地抽测会连接真实设备。默认只读取运动状态、IMU 和音量，追加 `--sound` 可播放三声轻提示音。两种方式都不会发运动指令。未配置有效密钥时，本机会弹窗让你选择测试方式。

- `GetState` 超时（3104）时，查看 `ServiceList` 中的 `ai_sport` 状态。0 表示运行，1 表示停止。`CheckMode` 显示 ai 时服务仍可能已停止。工具只读查询，不自动启动或切换服务。
- `fsm_id=0` 表示 PASSIVE。运动模式、姿态角和传感器有效性分别判断。零角度可以有效。若设备时间戳、四元数及加速度同时全零，控制台保留运动模式显示，锁定控制。抽测会分别检查运动状态帧和低频 `lowstate` 的 IMU 数据。

```powershell
.\.venv-webrtc\Scripts\python.exe -X utf8 script\as2-smoke.py
```

离线测试不会连接机械狗。

```powershell
.\.venv-webrtc\Scripts\python.exe -X utf8 -m unittest discover -s tests
node --test tests/dashboard.test.js
```

#### AS2 WebRTC 客户端扩展

[扩展包](../web/as2_webrtc/) 继承 `unitree-webrtc-sdk==1.3.1`。从仓库根目录运行脚本可按下面的写法复用现有连接。在 `web/` 内运行脚本时改用 `from as2_webrtc import ...`。不会改写虚拟环境或替换第三方模块。

```python
from web.as2_webrtc import SportClient, AsyncSportClient, AudioClient, AsyncAudioClient

def read_state(connection):
    sport = SportClient(connection=connection)
    sport.SetTimeout(2)
    sport.Init()
    return sport.GetState()  # (code, state)

async def read_state_async(connection):
    sport = AsyncSportClient(connection=connection)
    sport.Init()
    return await sport.GetState()
```

对照范围为宇树 [Python SportClient](https://github.com/unitreerobotics/unitree_sdk2_python/blob/814556d15970dd2ecf1c9984e845ca02ab07e206/unitree_sdk2py/as2/sport/sport_client.py)、[C++ SportClient](https://github.com/unitreerobotics/unitree_sdk2/blob/b7fec6020eb93d4c059a6edf19905e12a75a8d3d/include/unitree/robot/as2/sport/sport_client.hpp) 和 [C++ AudioClient](https://github.com/unitreerobotics/unitree_sdk2/blob/b7fec6020eb93d4c059a6edf19905e12a75a8d3d/include/unitree/robot/as2/audio/audio_client.hpp) 的公开业务方法。32 个运动方法和 6 个音频方法的名称、服务和编号见[离线对照测试](../tests/test_as2_sdk.py)。保留 WebRTC 调用约定，写操作返回整数码，查询返回二元组，异步客户端的 `Move` 仍为同步入队。

| 服务 | API ID | 扩展或兼容处理 | 真机限制 |
| --- | --- | --- | --- |
| sport | 1009 | `BodyPosition(x, y, z, yaw)` | 仅回执，无法确认位移 |
| sport | 1020 / 1021 | `FrontFlip()` / `BackFlip()` | 仅 SDK 提供，网页未开放 |
| sport | 1027 | `Handshake()` 和 `HandShake()` 共用实现 | 沿用原接口 |
| sport | 1040 | `SetAutoRecovery(enabled)` 和 `SetAutoRecover(enabled)` 共用实现 | 避免同步别名重复进入事件循环 |
| voice | 1003 | `PlayStream(app_name, stream_id, pcm_data)` | 仅保留方法登记编号，音频统一走 WebRTC 发送音轨 |

[运动文档](https://legion1581.github.io/unitree_webrtc_sdk/as2/sport/) 把 POSE、FRONT_FLIP 和 BACK_FLIP 列为 API 无法进入的状态。客户端会按 SDK2 协议发出请求并返回实际状态码。注册、离线测试通过或返回 0 均不能证明固件执行了动作。[桥接限制](https://legion1581.github.io/unitree_webrtc_sdk/as2/#not-available-over-webrtc) 还包括低层电机指令、全速状态流和语音识别。voice 1002 在官方头文件中只有编号，没有公开调用方法。

##### 实时音频播放

沿用[宇树 AS2 示例](https://github.com/unitreerobotics/unitree_sdk2/blob/b7fec6020eb93d4c059a6edf19905e12a75a8d3d/example/as2/audio/as2_audio_client_example.cpp)的输入格式，传入 16 kHz 单声道有符号 16 位小端 PCM 字节，不含 WAV 文件头。同一次播放的所有分块使用相同的应用名和流 ID。

```python
audio = AudioClient(connection=connection)
audio.Init()
code = audio.PlayStream("assistant", "reply-1", pcm_chunk)
# 需要打断时再调用 audio.PlayStop("assistant")
```

`AsyncAudioClient` 的 `Init()` 仍同步执行，播放和停止分别用 `await audio.PlayStream(...)` 和 `await audio.PlayStop(...)`。无需选择传输方式。客户端直接复用 [AudioPlayer](https://legion1581.github.io/unitree_webrtc_sdk/go2/media/#audioplayer) 的底层音轨类，将音频转换为 48 kHz 双声道并按 20 ms 帧发送。方法不会发送 voice 1003 请求，也不会保存临时文件。

- 每条连接第一次播放默认先发送 9 秒静音，可在构造客户端时用 `warmup` 调整。首次创建音轨的客户端决定预热时长。缩短预热可能截掉开头，AS2 实际需要的时长待真机确认。
- 返回 `0` 代表已入队。未初始化返回 `3103`，连接或发送音轨不可用返回 `3102`。音频格式错误、另一条流占用或待播放输入超过 30 秒返回 `100`。客户端不会自动重发。
- `PlayStop(app_name)` 丢弃该应用尚未发送的音频，已发出的声音可能短暂延续。省略应用名会停止当前流。没有活动流时沿用 SDK 的原生停止接口。重连使用新音轨，旧队列不会补播。

### Windows 局域网 WebRTC 只读连接

启动或重启服务只需运行下面的命令。已有服务时无需重复启动。

```powershell
.\.venv-webrtc\Scripts\python.exe -X utf8 web\webrtc_server.py
```

打开 <http://127.0.0.1:8770/>。服务仅监听本机，使用第三方 [Unitree WebRTC SDK](https://legion1581.github.io/unitree_webrtc_sdk/as2/) 的 LocalSTA 模式。此入口不转发机械狗动作，也不启动 DDS。

1. 确认电脑和 AS2 在同一局域网，输入机器人在路由器上的 IPv4 地址或机身序列号，点击「检测地址」。此操作只检测信令响应，不验证身份。上面的 SSH 地址是否提供 WebRTC 需另行确认。
   用序列号查找时，可指定电脑连接该路由器的网卡 IPv4，避免组播请求发往虚拟网卡。留空时 SDK 使用默认路由。启动前也可通过进程环境变量 `UNITREE_SERIAL_NUMBER` 和 `UNITREE_DISCOVERY_IP` 预填这两项。
2. 按[密钥说明](https://legion1581.github.io/unitree_webrtc_sdk/getting-started/#the-aes-key)准备该设备的 32 位十六进制 AES 密钥。可在页面展开「如何找到设备地址和密钥」查看本机命令。获取密钥需要已绑定该设备的宇树账号，SSH 密码不能用于此步骤。请勿分享命令输出。
3. 填入密钥后点击「连接 AS2」，点击「刷新状态」读取当前姿态，或单独获取前置相机快照。使用完毕点击「断开连接」。关掉网页不会自动终止后台服务或断开设备。

### AS2 实时点云网页（macOS）

在项目根目录安装依赖。需要 Mac 上已有 `uv`、CMake、Git 和 C 编译工具链。脚本把 Cyclone DDS 及下载缓存放在项目的 `.cache/`，由 uv 把 Python 依赖安装到项目的 `.venv/`。

```bash
./script/setup-pointcloud.sh
```

用网线连接 AS2，通过 `route -n get 192.168.123.18` 查看实际有线网口。当前 Mac 使用 `en8`。

```bash
UV_CACHE_DIR="$PWD/.cache/uv" uv run --locked --no-sync python script/as2-pointcloud.py \
  --interface en8 --peer 192.168.123.161:60361
```

打开 <http://127.0.0.1:8765>，在「机械狗测试」右侧点击「机械狗点云测试」。拖动旋转，滚轮缩放。点云通过 DDS 读取，网页与数据接口只监听 Mac 的回环地址。按 `Ctrl+C` 结束。

首页的动作控制沿用机载控制服务，需要通过 SSH 将 Mac 的 `127.0.0.1:8766` 转发到机载电脑的 `127.0.0.1:8766`。点云可独立于控制隧道使用。

「机械狗相机测试」显示前置相机实时画面。使用机载 SDK 的 Python 在机载电脑启动只读相机服务，将 Mac 的 `127.0.0.1:8767` 通过 SSH 转发到机载电脑的 `127.0.0.1:8767`。

```bash
python3 web/server.py --camera-only --interface eth0
```

默认订阅 `rt/utlidar/cloud_livox_mid360`。这台 AS2 的 ROS 2 对应话题为 `/utlidar/cloud_livox_mid360`、类型为 `sensor_msgs/msg/PointCloud2`。真机收到的坐标系名称为 `hesai_lidar`。页面显示点数、坐标系和接收帧号。断流超过 2 秒时清除旧点云并提示。

如果地址或话题有变化，可以扫描当前 DDS 发布者，再用 `--topic` 指定完整 DDS 话题。`--domain` 指定 DDS 域，`--port` 指定本地网页端口。

```bash
UV_CACHE_DIR="$PWD/.cache/uv" uv run --locked --no-sync python script/as2-pointcloud.py --interface en8 --list-topics
```

#### 重新查询雷达发现地址

`192.168.123.161:60361` 是本次联调查到的运行期 DDS 地址，雷达服务或整机重启后，UDP 端口可能变化。若网页一直显示「等待点云」，先用上面的命令尝试普通发现。若仍未显示点云话题，通过本项目现有方式登录 `192.168.123.18`，在 SSH 会话中执行：

```bash
source /opt/ros/foxy/setup.bash
source ~/unitree_ros2/cyclonedds_ws/install/setup.bash
RMW_IMPLEMENTATION=rmw_cyclonedds_cpp \
CYCLONEDDS_URI='<CycloneDDS><Domain><Tracing><Verbosity>finest</Verbosity><OutputFile>stderr</OutputFile></Tracing></Domain></CycloneDDS>' \
timeout 8 ros2 topic list --no-daemon -t 2>&1 | grep -m1 'SPDP ST0.*"lidar_driver"'
```

找到日志中 `meta` 后的单播地址，例如 `udp/192.168.123.161:60361@3`。取其中的 `192.168.123.161:60361` 替换 Mac 启动命令里的 `--peer` 值。该查询仅用于发现地址，网页点云由 Mac 直接通过 DDS 接收。


---

<a id="ch07"></a>

**07　/　现有功能**

## AS2 EDU 数据采集中心

本次在 Windows 和真实 AS2 上验证。打开 [本机采集中心](http://127.0.0.1:8780/) 或从 8765 控制台侧栏进入。网页只监听本机。默认桥接运行在开发电脑，可独立停用。

- [选型、通信边界与后续坐标系](#ch08)
- [测试口径、性能对照和故障记录](#ch09)
- [125 个 ROS 图名称和 DDS 发布者清单](as2-sensors/topics.csv)
- [转发配置及版本清单](../deploy/zenoh/)
- [逐项测试与证据索引](as2-sensors/evidence.json)

### Windows

在项目根目录执行。已配置的电脑可直接运行启动命令。首次安装要有 Python、uv、Git、Node.js 与 npm。保留原来的 WebRTC 虚拟环境，DDS 固定使用 `.venv-dds310`。

```powershell
Set-Location D:\EmbodiedAI\piper_as2
python script/setup-dds.py
.\.venv-dds310\Scripts\python.exe script/setup-zenoh.py
.\script\start-as2-sensors.ps1 -Mode bridge -Source 192.168.1.89 -Robot 192.168.1.96 -CheckOnly
.\script\start-as2-sensors.ps1 -Mode bridge -Source 192.168.1.89 -Robot 192.168.1.96
```

在另一个 PowerShell 运行 `.\script\stop-as2-sensors.ps1` 或在启动窗口按 Ctrl+C。网页“断开”会结束本次订阅与托管桥，网页服务保留。外部独立启动的桥由其所有者关闭。单机无需 zenohd、Docker 或完整 ROS 2。

| 用法 | 范围 |
|---|---|
| `-Mode wifi` | 无线 DDS 直收，明确绑定物理 Wi-Fi |
| `-Mode wired -Wired 192.168.123.99` | 直连网线和组播发现，先核对无线 /32 是否仍生效 |
| `-Mode rtc` | 原有 .venv-webrtc 与本地 .env，勾选 webrtc/video 才启用前置相机 |
| `-Mode bridge` | 本机托管通用桥与只读采集器。默认 8 个上游订阅候选，其中 7 个实测出数据 |
| `-Mode bridge -Bridge 127.0.0.1 -BridgePort 7447 -Namespace as2` | 仅接现有桥。改端口或命名空间时，两端配置和 ACL 须同时匹配 |
| `-Domain 0 -Port 8780` | 机器人 DDS 域与 Web 端口。域 67 留作本地隔离 |
| `-RelayTopics 'rt/lowstate','rt/sportmodestate'` | 托管桥上游精确列表，替换默认组合。Web 话题勾选只调整本机客户端，不能扩大上游范围。高频话题需自行勾选 |

页面“连接配置与订阅”显示启动配置。参数只从主机命令行接受，浏览器不能任意拨号。切换来源先断开，等子进程收尾再连接。独立运行的桥和直收程序不要同时向同一台机器人订阅大点云。

#### 无线网络与冷启动

1. 实测 Wi-Fi 为 192.168.1.89/24，AS2 STA 为 192.168.1.96，域 0 的发布者在 192.168.123.161。只在确认仍属于这台设备后沿用。`Get-NetAdapter -Physical`、`Get-NetIPAddress -AddressFamily IPv4` 和 `Get-NetRoute -DestinationPrefix 192.168.123.161/32` 可复核。
2. 本机现有临时 ActiveStore 主机路由经 .1.96 到 .123.161，仅针对这一个地址。重启电脑或 Wi-Fi 重新拨号后可能需要重建。启动脚本只检查，**不会自动提权**。经操作者批准后，才可用 `.\script\as2-wifi-route.ps1 -Source 192.168.1.89 -Robot 192.168.1.96` 单独添加，追加 `-Remove` 撤销。两者会请求本机管理员权限，均不修改机器人、默认路由或防火墙。
3. 机器人重启、进程变化或首次搭建时，旧的单播端口可能失效。若缺少话题，先停采集，临时接回直连网线，确认 `ssh as2-edu` 可通过已核验的公钥访问 Jetson，必要时用现有 `script/as2-ssh.ps1` 准备直连地址。`.\script\start-as2-sensors.ps1 -Mode idle -RefreshPeers` 通过 SSH 执行只读 `inspect-as2-ros.sh`，验证关键发布者后更新本地 `.cache/sensors/jetson-current.txt`。断开 idle 服务、拔线，重启 bridge。这个封装尚未在拔线后重新接线复测，原始调查脚本已在机载机执行。不要把密码或私钥写入项目。
4. 当前无线 DDS 方案需要当次启动的发现信息。路由只验证了 .123.161 的 RTPS 数据，不能据此认定 .123.18 的 SSH 可以经 Wi-Fi 访问。仅用 WLAN 组播、只指定标准发现端口均不足以完整发现。机载网卡状况见选型报告。

#### Linux 服务器、Jetson 和多机器人

Linux x86_64 在同一受信网络、可达机器人且已有发现数据时，用相同两个 setup 脚本。启动命令举例，替换实际网卡地址与 trace 路径。

```bash
python3 script/setup-dds.py
.venv-dds310/bin/python script/setup-zenoh.py
.venv-dds310/bin/python script/as2-sensors.py --wifi 192.168.1.89 --trace .cache/sensors/jetson-current.txt --bridge 127.0.0.1 --manage-relay --start bridge
```

Jetson 仅为迁移方案，未安装任何程序。先在开发机准备 ARM64 离线依赖与校验清单。官方有 [ARM64 桥归档](https://github.com/eclipse-zenoh/zenoh-plugin-dds/releases/tag/1.10.2)，仍须在目标机验证 glibc 与二进制。核对 [CycloneDDS Python 0.10.2](https://pypi.org/project/cyclonedds/0.10.2/#files) 发现没有 cp310 Linux aarch64 wheel，须将对应版本 C 库和 Python 包编译到**独立用户前缀**，指定 CYCLONEDDS_HOME 与独立库搜索路径，避免加载 Foxy 的旧动态库。先验证其他固定依赖的 ARM64 可用性。不要替换系统 RMW。使用 `--wired 192.168.123.18` 走 eth0 采集，不带 --wifi。`--archive` 支持离线校验本机架构压缩包。手动验证通过后才考虑 [systemd 用户服务模板](../deploy/zenoh/as2-sensors.service)，需单独批准安装，未启用自启动。

跨主机需先具备真实 IP 连通性。建议专用无线接口或随狗供电的以太网无线网桥，保留 eth0 的内部网段，供电、驱动、隔离和路由均待实测。保持桥在回环监听，可在已授权且可达的 SSH 上使用本地端口转发，例如 `ssh -N -L 127.0.0.1:17447:127.0.0.1:7447 as2-edu`，在客户端指定 `--bridge 127.0.0.1 --bridge-port 17447 --namespace as2 --start bridge`。仅有线 SSH 已验证。多机为每台机器人配置独立 scope、客户端 namespace、端口和 ACL，隔离域也要独立。不要直接对公网监听或允许通配写入。

#### 录制、完整性、回放与回滚

在浏览器先订阅，再勾选正在接收的 ROS 标准话题，点开始和停止录制。后台保存收到的原始 CDR，浏览器改变颜色或点数不改录制。上游主动暂停、网络缺帧或本机队列丢弃仍会影响完整性。单段有效载荷至多 1 GiB，按可用空间动态缩小，磁盘另留 1 GiB 及索引余量。生产采集应先规划空间。独立数据集保存在 `sensor-recordings`，仅本机可见。

```powershell
$bag = (Get-ChildItem sensor-recordings -Directory | Sort-Object Name -Descending | Select-Object -First 1).FullName
.\.venv-dds310\Scripts\python.exe script/check-as2-bag.py $bag
```

校验 SQLite、条数、反序列化、点云行宽和 CDR 汇总哈希。消息 header 时间原样保留，bag 时间为本机接收 Unix 纳秒。验证不了未到达的帧。输出为 rosbag2 SQLite3 和 metadata 版本 8，已用 rosbags 回读，未在目标 Foxy CLI 验证元数据兼容性。后续可在**断开机器人网络的独立环境**使用支持该格式的 `ros2 bag info <目录>` 和 `ros2 bag play <目录>`，仅回放已检查的传感器 bag。不要在真机域回放。网页提供[本地回放](http://127.0.0.1:8780/?replay=latest)，从已完成的本机 SQLite3 录包中按接收时间展示雷达点云和雷达 IMU。支持暂停、拖动进度、切换录包和倍速播放。网页只读，不向 DDS 发布消息。为控制内存，单个数据库最多 64 MiB，最多 20,000 条雷达消息。上传仍为预留入口。

回滚时停止采集服务与独立桥，按需撤销临时主机路由。程序仅依赖项目内的 `.cache/zenoh`、`.cache/sdk2py`、`.cache/sensors/assets` 和 `.venv-dds310`。卸载可移走这些独立目录。保留采集数据、发现记录、个人 SSH 文件与原 WebRTC 环境。

#### 故障速查

| 现象 | 检查 |
|---|---|
| 7447 占用或网页连接中 | 核对 `Get-NetTCPConnection -LocalPort 7447` 和 `.cache/sensors/managed-bridge.log`。只停止自己启动的实例。外部桥用 -Bridge 指定 |
| 本机桥在线没有点云 | 先看 `.cache/sensors/relay.json` 的 time、copies、write_errors 和发布者。检查物理 WLAN、/32 路由以及 Peer 是否过期。不要关闭防火墙 |
| 话题可见无消息 | 区分图中订阅、发布者、实际帧数。外部桥仅可确认订阅键和收包，无法凭空知道 DDS 发布节点 |
| 画面停顿、间隔变大 | 先减少全速订阅。查看积压、主动暂停、队列溢出和中断。WebGL 不可用时检查浏览器图形支持 |
| 仅 WebRTC 无视频 | 确保未被其他会话占用，核对本地设备 IP 和 .env。视频需单独勾选。连接超时可断开重试 |
| 录制拒绝启动 | 核对剩余空间与已勾选标准话题。避免在接收速率很高时同时做大规模构建 |

#### AS2 姿态数字孪生

右侧三维视图使用 [Unitree 官方 AS2 描述文件](https://github.com/unitreerobotics/unitree_ros/tree/42af0795621533717003885bdcbe1c88266a1ce4/robots/as2_description)。项目内的 `web/sensors/ui/as2/` 包含索引化网格、关节树和原始 BSD 3-Clause 许可证。原模型以米为单位，网页为区分连杆使用分色材质。可用 `.venv-dds310/Scripts/python.exe script/build-as2-twin.py` 重建，用 Node 24 执行 `node --test tests/as2-twin.test.mjs` 检查装配与取景。

模型按同版本 MJCF 的 jointpos 顺序将 LowState 前 12 路 motor_state.q 映射到右前、左前、右后、左后，每腿依次为髋、大腿、小腿。角度以弧度表示。优先用 LowState 自带的 wxyz 四元数，缺失时使用有效的 SportModeState 姿态。实时页面沿用约 350 ms 的查询周期。缺少完整有效角度时隐藏腿部，缺少有效姿态时提示朝向未知，两者都不可用时隐藏模型。显示用地面以最低足端估算，模型以机身为中心，不表示全局位置、实际地形或接触力。

回放只读取所选录包。工作台的数字孪生和感知采集页的主画面放大后可以按 Esc 收起。启用关节点后悬停可查看关节名与角度。所有交互仅作用于本机画面。


---

<a id="ch08"></a>

**08　/　实测与选型**

## AS2 数据通路与选型

### 实测边界

2026-12-12 的设备为 AS2 EDU。Windows 只有物理 WLAN 在线，Intel AX211，192.168.1.89。虚拟网卡包括 VMware、Tailscale、Radmin，均未用作 DDS 接口。WSL2 已装但 Ubuntu 处于停止状态，Docker CLI 已装、引擎不可用，未找到 Windows ros2 命令。实测无需完整 ROS 运行时。

机载 Jetson Orin Nano 8GB，6 核 ARM64，Ubuntu 20.04.5 / 5.10.104-tegra。拔线前的 SSH 只读快照显示内存共 7,513,124 KiB，可用 6,496,156 KiB，根分区可用约 427 GiB。CPU/GPU 温度当时约 62/59 °C。这些不是实时读数。PCI、USB、SDIO 及 Linux 网络接口未枚举到 Wi-Fi 设备，只见物理 eth0 192.168.123.18。默认网关 .123.1 此前未通。无法证明没有焊接无线硬件，也未证明 Jetson 可达实验室服务器。拔线后没有再登录或安装服务。

Jetson 的 Foxy 包为 CycloneDDS 0.7.0、rmw_cyclonedds_cpp 0.7.11，环境指向 ~/cyclonedds_ws/cyclonedds.xml，eth0、AllowMulticast=spdp。调查脚本使用进程内临时配置。真机原生参与者发现信息为 Unitree/0.10.2/Linux，实际收包域为 0。Jetson ROS 图只返回调查节点本身和大量裸 DDS 端点。可见 ai_sport、basic_service、lidar_driver、videohub、uwb_runner 等进程，不能把话题名当成活动服务。实验中曾用 CycloneDDS 11.1.0 做发现，期间观察到若干机载端点变化和数据异常，未证实因果。此后真机侧只用固定的 0.10.2。依据 [Unitree ROS 2 说明](https://github.com/unitreerobotics/unitree_ros2) 及 [SDK2 消息定义](https://github.com/unitreerobotics/unitree_sdk2)，平台只导入 [SDK2 Python](https://github.com/unitreerobotics/unitree_sdk2_python/tree/814556d15970dd2ecf1c9984e845ca02ab07e206) 对应 IDL，再用实测类型核对。

```text
AS2 192.168.123.161  域 0
  → 机身 Wi-Fi 192.168.1.96 → Windows WLAN
  → CycloneDDS 0.10.2 白名单读端
      ├─ 直收模式 → 质量监测、录制、Web
      └─ 桥接模式 → 仅向 127.0.0.1 域 67 复制选定传感器 CDR
          → 官方 zenoh-bridge-dds 1.10.2 → tcp/127.0.0.1:7447
          → eclipse-zenoh 1.10.2 客户端 → 解码、质量监测、录制、Web
AS2 WebRTC → 独立虚拟环境进程 → JSON 状态、前置视频 → Web
```

真实无线段在桥之前，尚无 Jetson 到服务器的 Zenoh 无线段。原厂无线地址 .1.91、.1.96 曾返回发现包，声明的单播地址却是内网 .123.161。给 .123.161 单独指定经 .1.96 的 Windows 临时路由，并使用本次 SPDP 发现的端口才取得传感器。未单独验证 .1.91 能否传全量数据。没有证据表明设备是通用网关或厂商承诺支持这条无线链路。

### 选择

| 路线 | 依赖和适用范围 | AS2 验证 |
|---|---|---|
| [zenoh-bridge-ros2dds](https://github.com/eclipse-zenoh/zenoh-plugin-ros2dds) | 独立二进制，面向 ROS 图及其发现元数据，支持命名空间、按 ROS 接口方向过滤、发布频率上限和 QoS 映射 | 首测使用 ROS_DISTRO=foxy，向隔离域复制真机裸 DDS，39 秒上游有 103 帧点云、7,653 帧 IMU，12 秒 Zenoh 订阅窗口内 0 帧。没有合成 ros_discovery_info。只能判定本组合不通，不能据此否定完整 Foxy 节点 |
| [zenoh-bridge-dds](https://github.com/eclipse-zenoh/zenoh-plugin-dds) | 通用 DDS 端点发现，不要求 ROS 节点或完整 ROS 运行时。支持 scope、allow/deny、max_frequencies，按端点建路由。原生 CDR 的解释仍需正确 IDL | 本次采用。PointCloud2、Imu、HG LowState、BMS、主板和 UWB 均成功。SportModeState 的原类型建路由报 Bad Parameter，详见下文 |
| [rmw_zenoh](https://github.com/ros2/rmw_zenoh) | 是给 ROS 2 节点选用的 RMW，依赖对应 ROS 发行版与类型支持。QoS、命名和流量管理由节点、RMW 与路由配置共同决定 | 不会自动接管已有裸 DDS 发布者。没有在 Foxy 安装或切换。适合后续新算法节点另行评估 |
| [CycloneDDS](https://github.com/eclipse-cyclonedds/cyclonedds) 直连 | Python 原生订阅，显式网卡、域、Peer，按发现选择 QoS，无需 ROS 节点。跨网段依赖路由可达 | 已实测，单机链路更短。不能据不同时间的频率差宣称 Zenoh 提升了无线带宽 |

两款桥均锁定 [1.10.2](https://github.com/eclipse-zenoh/zenoh-plugin-ros2dds/releases/tag/1.10.2)，ARM64 可获得发行包，完整 Jetson 资源、ABI、Foxy CLI 兼容性待机载实测。Windows 的 CPU 和内存见测试报告。[Zenoh](https://github.com/eclipse-zenoh/zenoh) 能将跨网段传输收敛到已配置端点，底层路由和身份认证仍须单独解决。[WebRTC SDK](https://github.com/legion1581/unitree_webrtc_sdk) 保留作状态与相机源，[AS2 话题说明](https://legion1581.github.io/unitree_webrtc_sdk/as2/topics/) 和真机对照均不支持把它当成完整点云通道。[Foxglove SDK](https://github.com/foxglove/foxglove-sdk) 可作为后续独立多模态可视化消费者，本次复用已有 Three.js 界面。

### 数据契约与隔离

- `transport.py` 只在域 0 采集，`collector.py` 检查真实进程、地址与类型。`relay.py` 的 Writer 仅在硬绑定回环的域 67，机器人域不能选 67。没有从域 67 写回机器人域的代码。官方桥也仅接域 67，禁止 Zenoh scouting，默认 ACL 拒绝，入口只允许列出的 subscribe，出口只允许列出的 put。没有配置服务、动作、控制键或公共监听。环回本地调用者仍需可信。
- 通用键默认为 `as2/rt/...`。仅两路运动状态在隔离域用标准 std_msgs/String 装载原始 CDR 的 Base64，键为 `as2/rt/cdr/sportmodestate`、`as2/rt/cdr/lf/sportmodestate`。客户端还原原始字节后按原版 IDL 解码。真实高频试验曾在并发回调首次加载类型时出现异常，正式路径在单一消费线程完成类型解码。消息统计采用还原后的字节数。
- 页面订阅和上游转发分层。`quality.py` 分开设备时基和电脑单调时钟。`record.py` 在渲染降采样之前独立写 CDR。`standard.py` 可生成 JointState、Imu、BatteryState，已用真机样本序列化并回读。关节名按索引，未绑定 URDF。未知时间保留 0，未知坐标留空。`schema.py` 支持 PointCloud2、Imu、LaserScan、JointState、Odometry、PoseStamped 和 TFMessage。预留类型不代表已收到。

### 时序与下一步

一次真实点云 61,358 点，frame_id 为 hesai_lidar，步长 26 字节。x/y/z/intensity 为 float32，ring 为 uint16（该帧 0–127），timestamp 为 float64（477.900188–478.000068 秒）。不由话题名推断硬件或去畸变状态。雷达 IMU 同 frame，角速度和线加速度有值，朝向四元数全零。运动状态的 stamp 为零，姿态有变化、里程计位置和速度有值，站立或趴地时高度、足端与接触相关零值不能用于证明有效，未做运动轨迹真值校验。Jetson 快照为 2025-09-29 08:41:28 UTC，Windows 为 2026-12-12，NTP enabled、未同步，未修改，独立服务器时钟未知。

后续坐标树规划为 `map → odom → base_link → {lidar_link, imu_link, camera_link, piper_base_link}`。先确认 hesai_lidar 的真实轴向、标定与安装外参，核验设备时基、定频性、逐点时间和运动状态速度坐标系。再在隔离环境回放，用 pointcloud_to_laserscan 按实测地面与机身高度裁切，验证 /scan 覆盖与空洞。里程计与 IMU 通过时间和协方差验证后再考虑 robot_localization、slam_toolbox 及 Nav2。未发布 TF，未运行定位、建图或运动控制。


---

<a id="ch09"></a>

**09　/　实测**

## AS2 EDU 实测记录

测试日期为 2026-12-12（Windows 当地时间）。[脱敏计数与日志摘要](as2-sensors/evidence.json) 和 [话题清单](as2-sensors/topics.csv) 随项目提供。下述原始报告位于本机 `D:\EmbodiedAI\piper_as2\.cache\sensors`，不提交设备原始日志、密钥或现场图像。除特别注明外，频率为接收端相邻帧数除以首末到达间隔，不是厂商标称发布率。

### 结论

单机开发可用 CycloneDDS 直收。多消费者、后续实验室服务器接入建议保留单向 Zenoh 分发。两者共享机械狗至 Windows 的无线 DDS 段。桥能隔离订阅者，增加本机开销，不能解决上游带宽或设备时间问题。当前默认展示桥接模式，以便直接查看经官方桥转发的真机数据。没有实测 Jetson 发往服务器的无线 Zenoh，也没有完成连续无缺口建图数据验收。

### 同组合对照

默认组合包含以下七个有数据的话题和一个无首帧的 lidar_state。两组连续运行各超过 316 秒，分别有 314 和 312 次网卡复查，未观察到“以太网 2”在线。先测桥后测直收。使用同一台设备和 WLAN，时段不同，桥测试期间还打开过页面、短录制、执行回归测试。CPU 为一个逻辑核的百分比，桥方案统计采集进程、官方桥和独立客户端，不含独立 Web 服务或浏览器。RSS 为进程工作集之和，可能重复计算共享页。网卡接收包含其他应用流量。CDR 负载按完整消息大小计，不含协议头、重传、Base64 外层。

| 指标 | 有线基线 | 无线 DDS 直收 | 无线 DDS → 本机 Zenoh | WebRTC |
|---|---:|---:|---:|---:|
| 测量窗口 | 约 16 s | 316.297 s | 316.451 s | 约 22 s |
| 点云帧数与平均 Hz | 158 / 约 9.88 | 724 / 2.297 | 780 / 2.476 | 无该流 |
| 雷达 IMU 帧数与平均 Hz | 3182 / 约 198.88 | 62883 / 199.35 | 62922 / 198.97 | 无该流 |
| 点云平均间隔 ms | — | 435.40 | 403.90 | — |
| 点云 P95 / P99 ms | — | 1251.12 / 1464.94 | 1241.07 / 1484.92 | — |
| 雷达 IMU P95 / P99 ms | — | 16.06 / 154.05 | 15.35 / 150.02 | — |
| 最大间隔，点云 / IMU ms | — | 2030.94 / 821.99 | 2934.19 / 600.58 | — |
| CDR 负载 Mbps | 未同组合测量 | 29.76 | 31.21 | 不同编码 |
| WLAN 接收 Mbps | — | 43.77 | 43.38 | — |
| CPU，单核百分比 | — | 15.70% | 38.44% | — |
| 平均 RSS MiB | — | 62.03 | 145.53 | — |
| 大于 2.5 s 的间隔，点云 / IMU | — | 0 / 0 | 2 / 0 | — |
| 点云和雷达 IMU 时戳倒退 / 重复 | — | 0 / 0 | 0 / 0 | — |
| 解码错误 | — | 0 | 0 | 未同口径统计 |
| 客户端队列溢出 | 不适用 | 无 Zenoh 队列 | 161 条，扩容前 | — |
| 断开后恢复 | 未测 | 未强制断网 | 客户端自动重连 1 次，另组 | 未测 |

`direct-steady.json` 与 `bridge-steady.json` 对应上表。分位数使用最近 10,000 个间隔，最大值和中断次数覆盖整段。Zenoh 桥进程自身平均 CPU 8.34%，采集进程 16.05%，客户端 14.05%。另存 `relay-steady.json` 为同轮上游 337 秒快照。接收端窗口与上游状态快照存在采样偏差，不能把两列相减计算丢包率。桥接测试约 171 次主动暂停点云，属于限流，不等于丢包。发端缺少可信序号且时钟未同步，网络单向时延和真实丢包率均无结论。

| 只读状态 | 无线 DDS Hz | 本机桥 Hz | WebRTC 短测 Hz |
|---|---:|---:|---:|
| lf/sportmodestate | 19.920 | 19.883 | 20.002 |
| lf/lowstate | 19.930 | 19.927 | 1.005 |
| lf/bmsstate | 20.085 | 20.012 | 20.094 |
| lf/mainboardstate | 20.097 | 20.009 | 20.094 |
| uwbstate | 1.996 | 1.992 | 未测 |

### 真机观测和故障

- 有线 192.168.123.99 组播、单播均曾收到点云。`benchmark.json` 是加 /32 前的有线对照。当时机身数据异常，不能由此诊断硬件。`wired-normal.json` 为之后绑定有线网卡的约 18 秒复测，当时 /32 已存在，路径可能混合，CSV 的“有线绑定Hz”特指此次复测，不作为纯有线结论。用户已拔线，没有补跑有线 5 分钟。
- `wifi-5min.json` 为第一次全量候选订阅，326.062 秒，324 次检查均无有线链路。`nic-start.json`、`nic-end.json`、`route.json`、`wire-proof.txt` 提供接口、路由和 WLAN 上的 RTPS 抓包统计。89 个有发布者的 DDS 名称中只对白名单发起订阅。全频 sportmodestate 和 lowstate 收到 160896、236787 帧，约 494.48、727.74 Hz。高频消息全数计数，UI 字段抽样解码。此时点云只有 1.751 Hz，最长间隔 4.654 秒，设备时间仅前进 59.2 秒。不能把这些数据当作低延迟实时流。
- `wifi-normal.json` 精简到默认组后约 70 秒内点云 4.68 Hz，但时基仍积压。`wifi-fast.json` 仅改 BEST_EFFORT 后约 44 秒内雷达时基仍落后约 22 秒。`wifi-paced.json` 是中止的早期试验，点云停更。当前默认按发布端可靠性匹配，当同一流的接收时间与设备时间之差相对最小值增长超过 280 ms，暂退点云 reader 850 ms 后重入，其他话题不主动停订。`wifi-live.json` 记录 316 秒验证。此方法会丢掉部分原始扫描，录制也只能保存实际收到的帧。无线高带宽原始全帧建议后续在采集端本地存储。
- 官方 ROS 2 桥试验见 `ros2dds-relay.json`、`ros2dds-probe.json`、`ros2dds-startup.log`。通用桥首次配置误用无 scope 正则，日志显示精确键带 as2 前缀，已改成带锚点的完整白名单。`dds-initial.log`、`dds-probe.json` 记录六路成功和运动状态建路由失败。`expanded-relay.json`、`dds-expanded.json` 记录修复后的高频短测。约 23 秒内收到 11185 帧 sportmodestate、23975 帧 lowstate，后者在并发探针首次解码出现 18 次错误。最终串行路径的默认低频组结果见上表，高频组未完成同样长测。
- `bridge-316.json` 是单列的故障组。状态文件替换遇到 Windows 文件锁，转发进程退出。状态文件已改为写失败只跳过当次更新。人工重启桥后 Zenoh 客户端和网页均自动重连，点云最长间隔 43.485 秒。没有人为中断路由器，不能将这个数当作 Wi-Fi 重连时间，也不能声称桥进程自身能无人值守恢复。
- `rtc-meta.json` 的视频轨取到 124 帧 1280×720，本机 JPEG 预览约 7.16 Hz，保留 PTS 和 time_base，不等于原始相机帧率。首次并发连接曾超时，单独复测成功。老版本校验器把带 width 的视频误判为空点云，已改为检查 valid_points。没有保存相机图像。深度、标定和相机时钟未验证。
- `web-zen.png` 是浏览器实测截图。切换原始点和强度着色时显示 58,692 / 58,692 点。电池取消订阅后显示空值，重新订阅恢复。网页断开时清除图形和读数，关闭托管桥。固定轨迹、角度和模拟电量均未用于填补传感器。
- 首次短录制落盘 460 条、队列丢弃 114 条。将写入器提前导入，改为条数和容量双重限制，复测目录 `sensor-recordings/as2-20261212T140421-856784Z`，约 3.7 秒、16.30 MiB，点云 11 帧、雷达 IMU 679 帧，录制队列丢弃 0。SQLite 检查、元数据数量、原始 CDR 解码与哈希见 `bag-check.json`。两者 frame_id 同为 hesai_lidar，设备时间重叠 2705.285 到 2707.500 秒左右。重叠不能证明外参、硬同步或运动去畸变。
- `jetson-current.txt` 为本次 SSH 调查，125 个 ROS 图名称中有订阅者专用、服务、命令和诊断节点。未发现 /tf、/tf_static、/odom、/imu、/joint_states、/scan、/map、/pointcloud 独立流。部分 /uslam、/lio_sam_ros2 和 /utlidar/robot_pose 只有订阅端。lidar_state、secondary_imu、secondary_bmsstate、lowstate_raw、frontvideostream 等有 DDS 发布端但本轮没有帧。voxel_map_compressed 有发布端，未确认兼容 IDL，不读取。没有把曾发现的 API、日志或控制话题放进转发白名单。

### 可复现实验

在项目根目录运行。隔离基准前先关闭独立的 Web 和桥服务。长测保持同一设备、同一上游组合，记录其余负载。套件只接收白名单数据，不创建运动服务。使用新的报告名保存结果，避免覆盖既有记录。

```powershell
$py = '.\.venv-dds310\Scripts\python.exe'
& $py script/bench-as2-suite.py --source wifi --ip 192.168.1.89 --require-down "以太网 2"
& $py script/bench-as2-suite.py --source bridge --ip 192.168.1.89 --require-down "以太网 2"
& $py script/bench-as2-suite.py --source wired --ip 192.168.123.99
& $py script/bench-as2-suite.py --source rtc --ip 192.168.1.89 --profiles normal
& $py script/bench-as2-suite.py --source bridge --ip 192.168.1.89 --profiles normal --restart-local-bridge
& $py script/bench-as2-suite.py --source bridge --ip 192.168.1.89 --profiles normal --seconds 1800
```

套件默认每组 310 秒，按顺序运行 cloud、imu、pair、motion、high，结果在 `.cache/sensors/suite-*`。可用 --profiles normal 指定页面同款组合。--restart-local-bridge 只中断套件自行启动的子进程，不动实际网络。以下页面测试需单独启动采集中心并保持前台页面不切换来源。

```powershell
npm install --prefix .cache/ui-test --ignore-scripts --no-audit --no-fund playwright-core@1.66.0
node script/bench-as2-page.cjs 310
```

需要本机 Chrome，其他安装路径通过 CHROME_PATH 提供。只有显式附加 --short-record 才会尝试约 3.5 秒录制。长时录制未执行。完整各场景 5 分钟矩阵、30 分钟稳定性、实体 Wi-Fi 中断、有线重测和 Linux/Jetson 迁移尚未完成，以上命令供后续复现。自动化套件的每个分支未逐一跑完。
### 自动化回归与运行检查

- 独立 DDS 3.10 环境执行 `python -m unittest discover -s tests -p test_as2_sensors.py`，7 项通过，包括精确 ACL、域隔离、CDR 往返、陈旧数据清理、ROS 标准消息和真机归档样本。
- 原 WebRTC 环境执行 `python -m unittest discover -s tests`，43 项中 42 项通过，1 项因独立 DDS 环境要求跳过。回归中的控制请求仅在本地测试替身运行，没有发送给真机。
- `node --test tests/dashboard.test.js` 4 项通过。新增 Python 文件通过编译检查与 Ruff F 检查，页面模块通过 Node 语法检查。
- Windows 已实际运行独立环境安装检查、SHA-256 校验安装、启动预检、托管桥启动、浏览器订阅切换、断开再连接、脚本停止和重新启动。8765 侧栏可达 8780。状态文件被读锁占用时，新版转发程序会跳过该次状态写入，下一秒继续，故障日志在 `.cache/sensors/managed-bridge.log`。
- 执行 `script/as2-inventory.py --out docs/as2-sensors/topics.csv` 可从本地调查日志重新合并 ROS 图、发布者和无线统计。新测试先通过 --trace、--wired、--wifi、--bridge 指定新的输入，避免混用不同启动周期的记录。

### 扩容后浏览器复测

Windows 本机托管桥，Chrome 开启 Three.js，执行 `node script/bench-as2-page.cjs 310`，日志 `.cache/sensors/page-1797085189354.json`。首末采样相距 309.742 秒，306 次页面检查均处于接收中，无页面异常、接收队列溢出或七路数据解码错误。首末累计数之差为点云 794 帧、雷达 IMU 61,720 帧、低频关节 6,196 帧、运动状态 6,181 帧。点云最长间隔 3.368 秒，雷达 IMU 最长 0.610 秒。这是浏览器场景的独立实测，不能排除日后更高负载产生溢出。

采样时 278 次显示新鲜点云，28 次等待有效点云。其后增加短暂停顿标记，在同一话题仍订阅且其他数据仍活跃时，最多保留 3 秒灰显的已绘制帧并明确标注非实时。单独在浏览器中验证了“上一帧非实时”提示、取消订阅后立即清空和重新勾选后恢复 61,074 点。未将这次短复核计入前述 310 秒数据。


---

<a id="ch10"></a>

**10　/　待核实**

## Jetson Orin Nano 升级与恢复

[返回遥操作主方案](#ch01) · [机载环境记录](#ch08) · [传感器实测](#ch09)

**状态**　规划中。尚未确认载板适配、备份和恢复路径，未执行升级。本附录用于安排后续维护，不要求在架构讨论期间连接真机。

### 范围与现状

仅评估升级 AS2 EDU 的 Jetson Orin Nano 8GB 开发计算机。保留机器人原厂运动控制、雷达、视频和通信节点的现有固件与配置。升级也不涉及 Piper、Quest 3、远端服务器或团队操作终端。

| 历史观测 | 可以据此判断的内容 | 仍需核实 |
| --- | --- | --- |
| 通过 192.168.123.18 登录 | 开发计算机曾运行 Ubuntu 20.04.5、内核 5.10.104-tegra、ROS 2 Foxy | L4T 与 JetPack 精确版本、模组和载板料号、启动介质 |
| 运动、雷达和视频等 DDS 参与者声明 192.168.123.161 | 这些服务与开发板的已知地址不同 | 开发板是否承担转发、驱动、启动或时间同步等依赖，需检查本机服务 |
| 192.168.1.96 曾提供无线访问 | 此地址曾用于连接机身 | 不能据此推断开发板 SSH 可达或恢复模式可用 |

地址仅用于说明历史记录。操作前按设备身份核对目标，避免把地址写成团队部署的固定条件。

### 候选环境与选择依据

优先评估 JetPack 6.2.2、Jetson Linux R36.5、Ubuntu 22.04 与 ROS 2 Humble。该组合便于先验证宇树 DDS 和禾赛定位接口。Humble 的官方支持到 2027 年 5 月，长期维护另评估 Jazzy 的依赖与部署方式。若原生升级条件未满足，保留现状，在独立环境用录包验证定位与导航。

- [NVIDIA JetPack 6.2.2](https://developer.nvidia.com/embedded/jetpack-sdk-622)列出了系统和计算组件版本。模组支持不能单独证明 AS2 载板兼容。
- [宇树 ROS 2](https://github.com/unitreerobotics/unitree_ros2)和[禾赛 FAST_LIO_Hesai](https://github.com/HesaiTechnology-Spatial-Perception/FAST_LIO_Hesai)给出了参考环境。维护周期见 [ROS REP-2000](https://github.com/ros-infrastructure/rep/blob/master/rep-2000.rst)。

### 升级前检查

在开发计算机的 SSH 会话中按需执行以下只读查询。命令缺失或权限不足时记录未确认项。仅保存脱敏后的结果，避免上传完整设备标识、网络配置或密钥。

```bash
cat /etc/os-release
uname -r
cat /etc/nv_tegra_release
dpkg-query -W nvidia-l4t-core nvidia-jetpack
tr -d '\000' < /proc/device-tree/model
echo
tr '\000' '\n' < /proc/device-tree/compatible
findmnt -no SOURCE,FSTYPE /
lsblk -o NAME,TYPE,SIZE,FSTYPE,MOUNTPOINT
df -h /
ip -brief address
ip route
systemctl list-units --type=service --state=running --no-pager
systemctl list-unit-files --type=service --state=enabled --no-pager
ls /opt/ros
```

1. 对照 L4T 版本和已装组件。单独缺少 nvidia-jetpack 元包不能证明没有安装 JetPack 组件。
2. 对照宇树提供的料号、板级支持包（BSP）和恢复说明确认载板。设备树信息只能辅助识别。若载板并非 NVIDIA P3768，须核实对应设备树、启动和刷写配置，详见 [NVIDIA 载板适配指南](https://docs.nvidia.com/jetson/archives/r36.5/DeveloperGuide/HR/JetsonModuleAdaptationAndBringUp/JetsonOrinNxNanoSeries.html)。
3. 分别确认根文件系统、启动固件与其他数据分区的位置，检查机载自启服务、网络、时间同步、DDS 配置和外设依赖。
4. 留存升级前基线。在相同接入方式下记录原始点云、雷达 IMU、运动状态及视频是否可用，比较帧率、设备时间戳和最大间隔。无线预览频率不能代替机载原始频率。

### 备份、恢复与升级条件

- [ ] 确认适用于该载板、存储介质及系统版本的原厂恢复镜像或可恢复备份，确认恢复模式入口和所需主机、接口、线材可用。
- [ ] 备份启动固件、分区表、系统与数据分区、板级配置、标定、网络和服务配置。单独克隆 APP 分区无法覆盖完整启动环境。若根分区在外置 NVMe 或 SD 上，另行核对备份工具是否覆盖该介质。[NVIDIA 备份与恢复说明](https://docs.nvidia.com/jetson/archives/r36.5/DeveloperGuide/SD/FlashingSupport.html)
- [ ] 将备份放在开发板之外有足够空间的受控存储中，记录版本、来源和校验值。核验可读性，具备同型备用介质时先演练恢复。备份和凭据不得提交到代码仓库。
- [ ] 确认目标镜像与载板匹配，并核实升级路径。若当前为 R35.x，NVIDIA 不支持通过普通 Debian 软件包更新直接跨至 R36.x。采用已验证的对应镜像方案，见 [NVIDIA 更新机制](https://docs.nvidia.com/jetson/archives/r36.5/DeveloperGuide/SD/SoftwarePackagesAndTheUpdateMechanism.html)。

缺少载板适配依据或无法恢复时保留原系统。确认维护窗口、供电和备份后，再单独安排实际写入。

### 升级后验收与回退

| 顺序 | 通过条件 | 失败时的处理 |
| --- | --- | --- |
| 1. 启动与管理 | 正常启动，识别预期存储和网卡，SSH 可重新登录 | 先通过本地控制台排查。无法启动或恢复网口时按已核实的原厂流程回退 |
| 2. 原有功能 | 原有服务、路由、DDS 发现、视频和传感器数据与同条件基线一致 | 暂停新部署，核对板级驱动与配置。原有功能无法恢复时回退 |
| 3. ROS 2 数据 | 原始点云和 IMU 连续可读，时间戳、坐标、逐点时间与单位符合预期 | 隔离诊断时钟、网络、驱动和消息类型，保留原始录包 |
| 4. 定位与导航 | 隔离回放可生成连续里程计，坐标变换、速度和地图定位通过检查，Nav2 可规划路径 | 保持运动输出关闭，排查算法和数据适配 |

回退后重复前两项并记录结果。系统升级验收不包含发送运动指令。真机行走、机械臂联动另行安排。


---

<a id="ch11"></a>

**11　/　架构决策**

## 将实时控制留在机器人侧，团队终端可替换

RTX 6000D 服务器经互联网接入，团队成员使用不同的电脑。实时运动执行和失联处理放在机器人侧，远端服务器承担计算密集型任务，操作终端负责交互，避免把公网往返和特定电脑引入实时控制链路。

保留 AS2 和 Piper 的独立仓库，通过协调模块复用各自的设备控制服务。这要求明确接口与控制权边界，同时保留两套平台独立开发、采集和验证算法的能力。


---

<a id="ch12"></a>

**12　/　架构决策**

## 机载统一控制，导航与遥操作共享多层地图

团队需要用同一套 AS2 与 Piper 完成自主导航和双手遥操作。操作终端可以更换，远端算力经互联网接入。整机控制权和指令选择由机载端统一管理，避免两个客户端同时驱动设备，也避免将服务器响应时间引入实时控制。

### 控制与通信

- Quest 3、浏览器、Nav2 和未来的学习策略都向同一协调模块提交运动意图。底盘、机械臂和夹爪共用一份整机控制权。导航由操作员明确授权执行。仅查看地图、视频或接入头显不会触发接管。
- AS2 正式运动输出优先使用宇树 SDK2 的 SportClient，经 DDS 接入运动服务。保留原有 WebRTC 视频、状态和手动控制功能。集成后的 WebRTC 控制也必须经过同一授权检查。两条运动输出路径互斥，连接失败时不得通过另一条路径自动重发旧动作。
- Piper 复用现有机械臂管理服务和 CAN 驱动。首期单臂，预留第二臂的独立设备标识、反馈和夹爪接口。给设备分配标识不改变整机控制权归属。
- 开发阶段先用现有 PiperPilot 客户端经操作终端转发 Quest 3 输入。最终同时支持经终端和头显直连机载网关两条路径。直连需要扩展头显应用，两条路径遵循同一套接合、暂停与交接规则。
- 优先验证现有机身网络能否在拔掉外部网线后双向访问 Jetson。测量连接稳定性、时延、抖动和断线重连表现。若无法满足联调要求，再增配独立的机载无线网卡或无线网桥。

### 多层地图

四层地图通过统一空间坐标关联。目标点、机器人位姿与地图应能在工作台和头显中对齐。四层是功能范围，具体算法和部署位置可以分阶段验证。

| 图层 | 回答的问题 | 用途 |
| --- | --- | --- |
| 二维导航地图 | 平面上哪些区域已知可通行 | 定位、选点和全局路径规划 |
| 三维环境地图 | 障碍物的空间形状和位置如何 | 空间观察、避障和机械臂操作 |
| 高程地图 | 地面高度、坡度和台阶怎样变化 | 地形风险和可通行性分析 |
| 语义地图 | 房间、设备和物体分别在哪里 | 按名称查找地点、理解任务目标 |

### 尚未验收

[传感器记录](#ch08)中的 Zenoh 桥仅用于只读数据分发。发现 DDS 运动端点不等于已完成真机运动验收。当前仍需验证机载网络双向可达性、SDK2 运动执行与停止反馈、跨终端控制交接、双手输入并发和头显直连。多层地图尚未完成建图和定位联调。

[返回主方案](#ch01)


---

<a id="ch13"></a>

**13　/　参考**

## AS2 导航与遥操作

这里区分机器狗如何到达目标、谁在控制机器狗，以及操作员看到的是什么。

### Language

**目标点导航**

操作员在地图上指定目的地，由机器狗自主规划路线并行走到目标点。

**机载自主导航**

机器狗依靠随身携带的计算设备完成定位、路径规划和避障。是否允许在失联后继续执行任务，属于单独的任务规则。

**VR 遥操作**

操作员使用头显和手柄实时控制机器狗或机械臂。仅在头显中观看现场属于远程观察。

**全身协同遥操作**

同一名操作员在一次 **VR 遥操作** 中，用双手同时指挥机器狗移动和机械臂操作，无需在行走与操作之间切换模式。这个术语描述操作方式，不限定腿和臂的控制算法。

**控制权**

在某一时刻决定指定设备如何运动的权限。观看实时画面或查看地图本身不授予控制权。

**手柄接合**

操作员取得**控制权**后，让目标设备开始跟随手柄输入的操作。手柄已连接或追踪正常都不代表已接合。

**主从采集**

操作员移动实体主臂，带动从臂跟随并记录示范的采集方式。

**遥控采集**

操作员通过手柄、键盘等输入设备控制机械臂并记录示范的采集方式。使用头显和手柄的**VR 遥操作**是其中一种控制方式。

**数字孪生**

根据机器狗的实测状态更新的虚拟模型。实时显示对应当前采集的状态，历史回放对应录制时的状态。

**操作终端**

团队成员用于观察机器人、操作工作台或接入头显的可替换设备。更换操作终端不代表转移**控制权**。

### 地图与控制

**多层地图**

以同一空间为参照的二维导航地图、三维环境地图、高程地图和语义地图，分别描述平面通行区域、立体结构、地表起伏和场景含义。

**场景**

独立管理地图和导航目标的一处物理空间，例如实验室或某一楼层。

**地图版本**

同一**场景**在某次保存时的地图快照。搬动设备后重新建图可以产生新版本，场景仍然相同。

**重定位**

机器狗在已有地图中重新确定自身位置和朝向的过程。加载地图后仍可能处于定位未确认状态。

**命名目标点**

某个**场景**中可按名称选择的导航目的地，例如“实验台前”。它描述机器人应到达的位置和朝向。

**整机控制权**

覆盖底盘、所有机械臂及夹爪的统一**控制权**。同一时刻至多一名操作员拥有它，其他成员可以同时观察。

**运动意图**

操作员或自主任务希望机器人完成的运动，例如底盘向前移动、夹爪到达某个位置。提交运动意图不等于设备已执行动作。

**人工接管**

持有**整机控制权**的操作员暂停自主任务，转为直接操控机器人。原任务目标保留，恢复任务需要操作员确认。

**控制权交接**

一名操作员释放**整机控制权**，另一名操作员取得它。交接与同一人从导航切换到手动操控是两件不同的事。

**辅助遥操作**

操作员决定**运动意图**，机器人依据可用的环境观测和自身状态限制运动范围或速度，并向操作员说明限制原因。

## 数据附录

[ROS 2 与 DDS 话题清单](as2-sensors/topics.csv) · [实测证据索引](as2-sensors/evidence.json)
