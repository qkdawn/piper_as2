# AS2 本地开发进度

**当前状态**　A1–A4、B1 的本机验收已通过。B2–B4 完成离线工具和合成验证。M3、M4 已有合成场景和双窗口演练。M2 真实轨迹、M5 现场联调未验收。浏览器断线复测提交 `8a22c37`。后文按时间保留各阶段记录，交付口径以[最新测试报告](offline-test-report.md)为准。

下一轮先核对是否有连续录包与标定、匹配的 AS2 仿真策略、Piper 版本与安装参数。没有现场授权时仅做本机离线验证。见[继续开发提示词](codex-continue.md)。

分支 `qkdawn/as2-local-development`，起点 `e327e77`。2026-12-13 开始本机离线开发，未连接真机。见[任务与验收](implementation-plan.md)。

## 已有成果与本次验证

- `bf3286f` 单独保存启动时已有的 101 个源码、运行资产、配置、测试与文档文件。原始录包、环境和生成的阅读版 HTML 留在本地。初始变更清单在本机 `.cache/local-baseline-files.txt`。
- 首轮回归按实施计划的三条测试命令运行。WebRTC 环境 43 项通过、传感器模块跳过 1 项，DDS 环境另测该模块 9 项通过，Node 6 项通过。
- A1 离线物理实验已实现。固定 MuJoCo 版本与模型 SHA-256，检查关节方向、角度范围、重置、接触和时间步。下列仿真测试 2 项通过，5,000 步模拟 10 秒。未加入主动步态或硬件控制。

## 运行与复查

在仓库根目录执行。首次缺少依赖时先准备独立环境，已有环境跳过创建步骤。下载器只在显式指定 `--fetch` 时补齐缺失文件，不覆盖校验失败的文件。模型来自[宇树 AS2](https://github.com/unitreerobotics/unitree_ros/tree/42af0795621533717003885bdcbe1c88266a1ce4/robots/as2_description)，保留原始 LICENSE。

```powershell
$env:UV_CACHE_DIR = "$PWD\.cache\uv-sim"
uv venv --no-project --python 3.12 .venv-sim
uv pip install --python .venv-sim\Scripts\python.exe -r requirements-sim.txt
.\.venv-sim\Scripts\python.exe -B -X utf8 script/setup-as2-sim.py --fetch
```

以下命令执行离线自检与单元测试。

```powershell
.\.venv-sim\Scripts\python.exe -B -X utf8 script/setup-as2-sim.py
.\.venv-sim\Scripts\python.exe -B -X utf8 -m unittest discover -s tests/sim
```

## A2 物理状态接口

- A1 提交 `b91e741`。另用空临时目录从固定版本下载 20 个文件，全部通过校验并成功加载 12 个执行器。
- 网页服务通过本地管道管理独立物理进程。GET `/api/simulation` 仅读，POST 接受 op 与 instance。start 加载并暂停，resume 原速，slow 五分之一速，pause 暂停，step 单步，reset 切换实例并暂停，stop 释放进程。非启动操作校验实例，拒绝旧页面写入。
- 坐标系 Z 向上，长度米，四元数 wxyz，关节角弧度，时间秒。掉线或停止时 valid 为 false。WebRTC 环境运行全部测试，45 项通过、1 项 DDS 跳过。覆盖进程异常退出、旧实例拒绝、跨站请求拒绝、单步、重复启动与释放。

## A3 网页物理联调

A2 提交 `32f63d8`。在 WebRTC 环境用 `python web/dashboard.py --offline --port 8875` 启动，打开 [物理仿真](http://127.0.0.1:8875/simulation?mode=mujoco)，原按键演示保留。离线模式拒绝连接与真机写请求。首次准备三维依赖见原传感器环境说明，浏览器测试使用 `npm install --prefix .cache/ui-test playwright-core@1.66.0` 和本地 Chrome。

执行 `node tests/browser/simulation.cjs 8875`，已在 1360 与 390 像素宽度验证页面、模型加载、控制与停止后读数清空，无外部或真机请求。WebRTC 环境 45 项通过、1 项跳过，Node 单测 6 项通过。下一项 A4 性能对照。

## A4 性能与隔离

A3 提交 `c6359e9`。运行 `.\.venv-sim\Scripts\python.exe -B -X utf8 script/benchmarks/bench-simulation.py`，临时回环端口，预热 1 秒，每组约 5 秒、100 次只读 HTTP 探测。CPU 按单核 100% 计，RSS 为测试进程树的工作集之和，可能重复计共享内存。往返延时不含绘制。下表是本机一次观测，浏览器强制使用 SwiftShader 软件渲染，不代表显卡渲染性能。

| 场景 | 实时倍率 | CPU | RSS MiB | 往返中位 / P95 毫秒 |
| --- | ---: | ---: | ---: | ---: |
| 无画面 | 1.001 | 4.0% | 614 | 14.13 / 22.43 |
| 另开 Chrome 三维页面 | 0.999 | 1502.6% | 1358 | 3.58 / 25.79 |

软件渲染开销较大。运行时仅跳过小于 1 毫米的基座变化、微小旋转及小于 0.004 弧度的关节变化所产生的冗余绘制，数字读数与暂停画面仍按原始值刷新。批量实验优先无画面。物理落地后有被动关节缓慢滑动，未验证主动站立与步态。下一项 B1 录包检查。

## B1 设备时基分析

A4 提交 `626de3c`。原 `script/check-as2-bag.py` 的 counts、stamps 与 CDR 摘要保留，新增 integrity、quality，回放 API 共用分析。按实施计划末尾两条离线录包命令复查。DDS 环境的 `-m unittest discover -s tests -p test_bag_quality.py` 3 项通过，原 DDS 测试 9 项通过。

| 录包起始时间 UTC | 文件检查 | 点云 / IMU | 点云最大间隔（设备 / 到达 ms） | IMU 最大设备间隔 ms | 扫描覆盖 |
| --- | --- | ---: | ---: | ---: | ---: |
| 14:01:15 | 通过 | 7 / 453 | 1400.019 / 1143.0804 | 450.175 | 6 / 7 |
| 14:04:21 | 通过 | 11 / 679 | 1400.008 / 1120.2638 | 10.011 | 10 / 11 |

设备时间均无相邻重复或倒退，首帧缺扫描起始 IMU。按点云 250 ms、IMU 20 ms 的本地筛查阈值检查设备间隔与扫描内 IMU 空档，逐点时间按 float64 秒解释。首尾均需 IMU 包围。到达时间按录包阅读顺序统计，同一到达戳可能来自批量接收，不计作设备重复，时间排序后的录包无法还原原始写入乱序。两份均不满足连续性，不能用来验收真实 SLAM。

## B1 回放定位

分析器提交 `0165ccf`。DDS 环境启动 `python script/as2-sensors.py --replay-only`，浏览器打开 [回放](http://127.0.0.1:8780/?replay=latest)。在线采集选项与只回放模式互斥，后者拒绝全部 POST。运行 `node tests/browser/replay.cjs 8780`，在两份本地录包上切换并跳转到第 6 帧与第 2 帧，已核对暂停时间、点云实际绘制帧、设备间隔与到达间隔，1360 / 390 像素均通过。无录包时需另备本地样本。下一项 B2–B3 离线盘点测试与分段。

## B2 机载只读检查的本机验证

网页回放提交 `256f0be`。新增 `script/jetson-preflight.py`，将来在目标机本地按需运行 `python3 jetson-preflight.py --storage <已有目录>`，查询系统、L4T / JetPack 包、设备树、时钟和可用容量。字段未知返回 null，不能据此判定载板兼容。Git Bash 执行 `bash -n script/inspect-as2-ros.sh` 通过。WebRTC 环境 `-m unittest discover -s tests -p test_inventory.py` 3 项通过，使用虚拟文件、模拟命令结果和内存 rclpy 测试现有脚本的图查询片段。未连接机载板，未运行真实 DDS 发现。机载原生速率、存储持续写入、安装外参与恢复条件仍待现场验证。

`4cac238` 使用了已有清单工具的文件名。后续修正将新盘点脚本独立为 `jetson-preflight.py`，原 `as2-inventory.py` 与基线逐字节一致，并以模拟的 ROS 图输出测试原有解析入口。

## B3 本地分段与跨段核验

B2 修正提交 `0f9e2df`。在 DDS 环境运行 `python script/experiments/segment-as2-bag.py sensor-recordings/as2-20261212T140115-180748Z --output .cache/bag-parts --seconds 0.5 --mib 4`，输出须为新目录。复验用 `python script/experiments/segment-as2-bag.py .cache/bag-parts`。时间按到达时间，大小按原始 CDR，预留 1 GiB 加两倍分段上限。逐段及合并核对话题、类型、到达戳与字节摘要，全部读回验证成功后才写 manifest。无清单的中断输出不可作为完整数据。

本机两份录包临时分为 6 和 8 段，重读后点云 / IMU 计数、设备时间缺口与覆盖保持一致。DDS 10 项通过，含同时间戳边界、拒绝覆盖、容量不足、摘要损坏。未录制新轨迹，正式 B2 与 B3 需另行实测。下一项 B4 隔离定位验证。

## B4 隔离定位基础

分段提交 `bf6115b`。新增 `ros2_ws/src/as2_localization` 内的独立 NumPy 模块。采用右手系、米、弧度、ROS xyzw 四元数，变换将子坐标映射到父坐标。外参由调用方提供，先校正传感器参考点再差分。首帧和超时间隔无速度，时间倒退拒绝。平面扫描通过外参和姿态转换到 footprint，过滤机身矩形与高度带外点，每个方向保留最近障碍。约定见 [ROS 里程计定义](https://docs.ros.org/en/humble/p/nav_msgs/msg/Odometry.html)。

WebRTC 环境执行 `python -m unittest discover -s tests -p test_localization.py`，4 项通过。设置 `$env:PYTHONPATH="ros2_ws/src/as2_localization"` 后执行 `python -m as2_localization.registration`，固定随机种子的 41 帧二维带噪地标逐帧打乱顺序，ICP 只读取点集。参考轨迹用于对照，位置 RMSE 0.000121 m，闭合偏差 0.000095 m，偏航误差 −0.000031 rad。此例仅验证几何与对照方法，不能代表真实雷达精度或 FAST-LIO 结果。

## FAST-LIO 输入检查

几何与 ICP 提交 `2ef57c1`。在 DDS 环境运行 `python script/experiments/prepare-lio.py <录包目录>`，核对[禾赛预处理源码所用字段](https://github.com/HesaiTechnology-Spatial-Perception/FAST_LIO_Hesai/blob/ROS2/src/preprocess.cpp)、时间与 IMU 数值。两份样本均观测到 ring 最大值 127，设备时间不连续，未据此推断雷达型号或写入标定。指定 `--output .cache/lio-input` 时仅为通过连续性检查的录包重映射 /lidar_points、/lidar_imu，按设备头时间写入独立副本，原始 CDR 保持不变。仅准备文件，不发布消息。DDS 11 项通过，含合成 CDR 往返、字段重叠、缺少首帧 IMU 拒绝导出。实际运行 FAST-LIO 前仍须独立确认雷达型号、时间单位、坐标系和外参。

## M3 测试地图与路径规划内核

LIO 输入提交 `91f25f6`。新建场景使用明确标识的合成实验室，0.2 m 网格。命名点含朝向，禁行区与限速区参与 A* 寻路，合成障碍外扩一格并禁止穿角，非真实机身半径。临时障碍仅修改当前规划，不写入静态图。独立版本保存到本机文件，使用旧版本写入时拒绝，切回历史版本后编辑会保留后续版本。WebRTC 环境 `-m unittest discover -s tests -p test_maps.py` 3 项通过。下一步接入工作台、控制权与运动学预演。

## M4 整机控制权与平面运动学

地图提交 `f3d7499`。测试工作台里所有运动意图都进入同一 Lab，使用服务器签发的观察者令牌和递增会话代次。交接、超时、释放都先停止模拟并撤销旧代次，任务保留目标，须显式恢复并从当前位置重算路径。控制租期 2 秒，手动输入过期 280 ms，模拟时钟停顿超过 550 ms 暂停。这些是离线测试参数。模拟器按请求间的单调时钟推进，最长子步 20 ms，不追补断线期间的输入。浏览器、策略、Nav2 速度测试与内置路径跟随互斥。WebRTC 环境 `-m unittest discover -s tests -p test_lab.py` 3 项通过，含双客户端冲突、手动接管、超时、旧包、地图变更、无效定位、目标朝向与到达。尚未接真机授权。

## M3–M4 工作台浏览器联调

控制权内核提交 `1e3add8`。[导航与遥操作](http://127.0.0.1:8765/lab) 默认观察，点「申请控制」后选「实验台前」再点「预览路径」。模拟执行、接管、交接、继续都需单独操作。地图右侧可选工具后在图上单击或选两个对角，保存版本。每次换图或保存都会重置模拟位置并清除临时障碍。场景文件在 `.cache/lab/scenes.json`。

用 `.\.venv-webrtc\Scripts\python.exe -B -X utf8 script/test-lab.py` 在临时场景里运行 1390 / 390 像素两个浏览器上下文，预览不动、执行、接管、跨页交接、继续重规划、保存和回退均通过。原导航断言按 7 项计数，新增页后首次回归失败。改为逐项校验 8 个导航入口并加入授权隔离测试，重跑 WebRTC 环境 62 项通过、1 项跳过。

## M4 Quest 输入与虚拟 Piper

工作台提交 `fda2edf`。只读核对现有手柄数据字段，代码与样例独立实现。输入包含 frame、mono 秒、state、space、head、left、right。位姿 pos / quat 依本地约定为米、xyzw，OpenXR 右上后映射到预览前左上。左握把接合移动，左扳机接合机身相对高度、横滚和俯仰，右握把接合末端相对位姿，右扳机调节虚拟夹爪，摇杆控制平移、转向和速度上限。可交换职责，空闲时改映射。每次重新接合先松开、回中。单手丢失撤销该手接合，失焦、双手丢失、帧或时钟异常撤销整机授权。虚拟范围仅用于故障测试。

WebRTC 环境分别运行 `-m unittest discover -s tests -p test_quest.py` 和 `-p test_lab.py`，各 4 项通过。仅启用 piper_1，按设备 ID 管理虚拟反馈。无私有源码、无 CAN、无真实 IK、无姿态或载荷标定，未验证头显传输。实际硬件映射、安装参数和模型许可证待核对。

## M4 演示数据

Quest 提交 `d2538c2`。录制仅由控制者开启。记录同一地图版本上的单调时间、来源、任务、姿态、模拟机身与末端、获准的双手字段和速度输入。交接、释放、超时或 3000 条样本自动收尾。完成的 JSON 位于 `.cache/lab/episodes`，页面可只读获取最近一段。输入按白名单提取，不含会话令牌。时间为受理时刻，模拟姿态为此前一步的反馈，不用于证明真机运动。WebRTC 环境运行 `python script/export-demo.py <记录.json> .cache/demo.npz`，输出必须是新文件。训练数组 piper 顺序为 xyz、xyzw、开度，velocity_mask 为假时速度列不参与训练。原始双手意图保留于 JSON。测试 `test_lab.py` 5 项通过，覆盖脱敏、超时收尾、时间异常和 NPZ 无 pickle 读回。

## M4 手柄与录制浏览器联调

录制内核提交 `457cfd5`。工作台控制者先点「开始录制」，再点「播放手柄样例」。可在样例过程中切换左手、右手、双手丢失、头显失焦和乱序。正常完成后点击「保存录制」，锁定则自动收尾。「查看最近一段」在独立画布上播放轨迹与开度，观察者可操作，不复发历史指令。重新运行 `script/test-lab.py`，两页同时显示接合、开度变化、双手故障锁定，另一个观察者可只读回放，接管权保持空闲。

## WSL2 Humble、SLAM Toolbox、AMCL 和 Nav2 实测

网页样例提交 `bcef020`。Ubuntu 24.04.2 原来无 ROS 2，Docker daemon 未运行。采用项目隔离的 [RoboStack](https://robostack.github.io/GettingStarted.html) 环境，锁定 466 个归档。最初在 Windows 盘直接链接耗时过长，已停止该安装，保留项目缓存，改用 WSL 临时内存目录。实测临时目录占约 4.4 GiB。按[复现说明](ros2-offline.md)从本地缓存重建，检查依赖、colcon 构建 1 个包、隔离建图和换起点定位全部通过。几何单测 5 项通过。构建仅报告主动禁用字节码生成。

采用固定合成环境，第一次启用 SLAM Toolbox，第二次只用 Map Server、AMCL 和 Nav2 规划。两次均观测 map → odom 与 odom → base_footprint。最初重复指定 lo 导致启动失败，改用 ROS_LOCALHOST_ONLY 选择回环。360 束的测试中出现 AMCL 更新稀疏或停滞，调整 DDS 分片未稳定解决，保留 360 射线生成、取每个 2° 区间最近回波，传输 180 束。两轮 180 束均成功。重建后生成 161 × 121 栅格，45 次 AMCL 更新，NavFn 119 点，终点 (−2.0, −1.4) m。初始位姿带提示，仅计算路径。无真实轨迹、无真实地图、无导航执行。

## M3 Nav2 网页规划

ROS 实验提交 `d813f0c`。工作台里的第二张地图读取 SLAM Toolbox 合成栅格，按 PGM 与 YAML 的联合 SHA-256 绑定规划结果。只有控制者空闲时可以在已知空闲格选点、输入朝向、请求单次 WSL Nav2 规划。仅运行定位和 ComputePathToPose。工作台第一张 A* 测试图的区域与目标不跨图复用。首次启动 WSL 可能从缓存恢复临时环境，需数分钟。上次成功结果与本次失败提示分开显示。

`test_nav2_preview.py` 通过版本不匹配、非空闲栅格和参数校验。按 ROS 离线说明重新构建并建图、定位后，用 WebRTC 环境运行 `python script/test-lab.py --nav2`。实测从浏览器点选约 (−1.20, −0.80) m、60°，NavFn 返回 77 点，AMCL 更新 45 次，模拟底盘位置未改变。随后双窗口、虚拟夹爪与回放验收通过。

## A4 一条命令启动离线平台

网页 Nav2 提交 `755e5d5`。在仓库根目录运行 `.\.venv-webrtc\Scripts\python.exe -B -X utf8 script/offline-demo.py`，停止时在同一目录运行同样命令加 `--stop`。启动器只绑定回环 8765 与 8780，第二项使用 DDS 环境只读回放，不加载真机控制会话。正常退出自动收尾工作台录制。原有独立启动命令保留。

WebRTC 环境中 `script/test-offline-demo.py` 连续两次启动、拒绝真机与采集写入、启动物理子进程、停止后重占端口均通过。主测试 71 项通过、1 项跳过，DDS 11 项、仿真 2 项、Node 6 项通过。浏览器重测两份本地回放、物理仿真、双窗口工作台和真实 Nav2 合成图预览通过。

## A2 与 M4 统一只读接口

启动器提交 `940eb97`。GET `/api/robot-state?source=mujoco` 是物理页的读入口。source 必填，可取 mujoco、lab、snapshot 或 episode，后两者还接受从 0 起算的 index，分别按总览顺序和最近一次示范帧序号读取。保持原有 /api/simulation 的控制和读取兼容。仅读取不会启动物理进程，也不在来源之间回退。

通用字段为 source、instance、frame、time、clock、coordinates、valid、position_m、quaternion_wxyz、joints_rad、arms。空值意味着该字段不可用，valid 不保证每个关节可用。历史快照只有报告结束时间，各话题未同步。lab 帧号是状态读写序号，Z 为平面投影的 0，不表示高度。虚拟臂单独标记相对目标与 xyzw。WebRTC 环境 74 项通过、1 项跳过，独立物理 2 项通过。重新运行浏览器仿真和工作台均通过。

## 离线工作台布局与入口

状态接口提交 `61e1803`。桌面将 Quest 3、示范录制与操作记录放在路径和地图编辑下方，减少底部空白。窄屏保留操作记录。离线服务将真机、相机和采集入口标为不可用，总览链接进入回放。常规服务仍提供原有入口。重跑浏览器双页、物理仿真、回放和两轮启停通过，WebRTC 环境 74 项通过、1 项跳过，DDS 11 项通过。

## WSL 冷启动修复

工作台布局提交 `f3ffefa`。复测时 micromamba 2.10.0 一次性解包 466 个归档崩溃，改成 24 个一批仍能复现。WSL 自动生成的大型崩溃转储曾使 C 盘可用空间很低，已移除这次 micromamba 失败产生的单份转储。准备工具改用 4 个并行进程，每个单独解压一个校验过的归档，最后离线创建环境，仅限制本项目安装子进程的 core 大小。缓存命中时实测从空临时目录到 ROS 依赖检查通过用时 26.5 秒。colcon 构建、建图和定位均通过。

## B4 原生 ROS 消息与跨环境回归

环境修复提交 `8cbf4c7`。见[隔离复现](ros2-offline.md)。转换器接收经过同步的 LIO 输出和已补偿点云，不提供默认真机标定。里程计和扫描消息构造与合成建图试验共用。在 Humble 运行 `cdr` 两项测试通过，含填充行、大端点、CDR 往返、时差与坐标系不匹配、速度缺失和过期。只读解码两份真实样本共 410615 和 644671 个点，坐标均有限。两份的设备时间缺口和 IMU 覆盖与 B1 完全一致。未向 ROS 图发布真实数据。

重新构建与建图得到 161 × 121 栅格，695 个占用格。定位 45 次，默认预览 119 个点。第二次从临时环境冷启动，运行 `script/test-lab.py --nav2`，网页规划得到 77 点并通过双窗口验收。

## 汇总测试

原生 ROS 适配提交 `7432422`。从仓库根目录运行 `.\.venv-webrtc\Scripts\python.exe -B -X utf8 script/verify-offline.py --browser --ros`，汇总回归退出码 0。共 95 项通过、0 项失败、1 项跳过。另有 ROS 构建与建图定位、三组浏览器场景通过。测试使用临时端口和场景，ROS 实验会刷新本机合成地图。独立启动器双轮启停检查需要默认端口空闲，单独执行。

## 浏览器断线复测

汇总测试入口提交 `81ef401`。另用 `script/test-lab.py` 仅中断操作页对 /api/lab 的请求，保持第二观察页在线。原页面提示状态过期，第二页显示控制权空闲。恢复请求后操作页回到观察模式，未自动拿回授权。未改动系统网络。

## 仿真导航 1 · MuJoCo 场景

从 `6f8312d` 继续。保留现有四足落地实验，另建有质量、惯性、速度伺服和碰撞的平面底盘代理。半径 0.49 m 为测试参数，地图初始未知。180 束由 mj_multiRay 实测，里程计由速度计和陀螺积分。Humble 锁增加 Nav2 Controller 与 Regulated Pure Pursuit，WSL 同一 Python 环境加载 MuJoCo Core 4.1.0。按 `python3 ros2_ws/prepare.py --fetch` 在项目内缓存。独立物理测试 4 项通过，建图巡回约 18.05 m，接触 0，另测动态箱体会碰撞。

## 仿真导航 2 · ROS 2 真实闭环

场景提交 `f167f49`。运行 `wsl.exe -d Ubuntu --exec bash ros2_ws/run-offline.sh mission --demo --rebuild`。SLAM Toolbox 订阅 MuJoCo 扫描，巡回结束退出后再启动 AMCL、地图、NavFn、Controller Server。Nav2 FollowPath 的 RPP 速度经 /cmd_vel 驱动仿真器。实测绕过障碍到达 (5, 0, 90°)，行驶 7.13 m，物理终点误差约 10 cm，接触 0，静止后判到达。派生地图与仿真记录位于 `.cache/ros-lab/runtime/arena`，无需真机。

## 仿真导航 3 · 操作和中断

闭环提交 `265621f`。独立回环控制台 8766，复用 Lab 的控制权和超时检查。WebRTC 环境 `-m unittest discover -s tests -p test_navigation_console.py` 3 项通过。进程管道联调先预览、执行、暂停、重规划恢复，向原路径 (2.3, −2) m 处放置箱体后观察到重新规划改道。一次实测行驶 8.75 m，终点 (5.12, 0.14) m，接触 0。仅模拟。

## 仿真导航 4 · 独立界面与回放

接续 `1314f24`。在 [仿真导航](http://127.0.0.1:8766/) 双视图查看 2D SLAM 地图和三维 AS2 外观模型。修复记录丢失代价地图及重建时短暂显示旧图的问题。完成 ROS 工作区构建、全量巡回建图与到达实录。物理 4 项、控制台 3 项测试通过。浏览器 1440 和 390 像素布局、跨阶段回放、目标拖动和三维切换通过。浏览器实跑预览、执行、暂停、继续、到达和关闭通过，行程 7.096 m，物理终点 (5.006, −0.095) m，接触 0。定位显示来自 AMCL 协方差，未观察到粒子云数据。详见[复现说明](simulation-navigation.md)。

## 仿真导航 5 · 统一入口和单人操作

平台 /lab 与独立导航控制台共享地图、三维视图和导航操作。旧合成场景只在指定临时场景库的测试服务中提供。默认显示已保存的地图，点击「实录回放」后才播放。取消常驻终端、申请与交接面板，控制权在用户操作时获取，暂停或结束后自动释放，保留失联暂停。平台测试 16 项、独立导航测试 4 项、旧双窗口测试通过。平台临时端口浏览器复测行驶 7.12 m，物理终点 (5.01, −0.10) m，接触 0。旧版已启动进程从 /lab 转到本机 8766，重新启动平台后直接在 /lab 渲染。

## 仿真导航 6 · 删除旧工作台

从源代码删除旧二维合成地图、运动学执行器、预览模块、控制权交接、示范录制及其测试服务。导航直接调用 MissionRunner，状态请求携带本次运动的标识时才维持仿真看门狗。保留 Quest 输入处理、历史 JSON 读取和训练数组导出，不修改已有录制。新版平台测试确认旧入口和接口返回 404。

`script/verify-offline.py --browser` 通过，Python 和 Node 共 89 项通过、1 项跳过，另测录包回放、物理仿真和导航页面。使用临时端口的新版平台单独跑 `tests/browser/navigation.cjs --run`，预览、执行、暂停、继续、到达和结束通过。行程 7.09 m，物理终点约 (5.014, −0.080) m，碰撞接触 0。

## 2026-12-13 · D 盘持久化仿真环境

导航与离线验证统一使用 [AS2-ROS2](ros2-offline.md)。首次从本地归档安装约 33 秒。停止专用 WSL 发行版再启动后，环境目录、安装记录 inode 和修改时间均未变。导航直接加载 Python 源码，启动时无需再加载 colcon 工作区。

从 Windows 端 MissionRunner 发出启动请求开始计时，复用已建地图，不含浏览器绘制。冷启动 6.09 秒进入待命，7.09 秒生成 229 点路径，目标 (4.85, 2.02, 90°)。接下来两次启动分别在 3.65 和 3.52 秒进入待命。最后一次执行到东侧工位的仿真导航，行程 7.10 m，终点 (5.016, −0.104) m，接触 0 次。平台和导航单测共 21 项、原生消息测试 2 项通过。

## 2026-12-13 · B2 / M2 机载录包时序复查

机载部署及隔离回放见 [Orin 实测](as2-sensors/onboard.md)。本次仅在电脑上读取两份历史探测包，未取得该文档中 70 秒录包的原始库。对已经关闭的单个 Foxy 数据库运行以下命令。

```powershell
.\.venv-webrtc\Scripts\python.exe -B script/onboard_timing.py .cache/onboard/probe02/probe02_0.db3
```

按写入 ID 分流，以每路第一帧为起点，用录包时间跨度减去设备时间跨度。时间差不能直接解释成单向网络延迟。设备间隔阈值沿用 replay.py 的点云 150 ms、IMU 20 ms。时钟回退时不报告累计差值。

| 样本 | 数据 | 帧数 | 录包跨度 s | 设备跨度 s | 差值首次达到 1 s 时的录包相对时间 s | 超阈值间隔数 |
|---|---|---:|---:|---:|---:|---:|
| probe01 | 点云 | 73 | 16.866 | 7.200 | 1.896 | 0 |
| probe01 | IMU | 751 | 17.104 | 7.305 | 1.663 | 73 |
| probe02 | 点云 | 82 | 19.065 | 8.100 | 1.960 | 0 |
| probe02 | IMU | 1651 | 19.359 | 8.250 | 1.716 | 0 |

probe02 两路设备时间均单调且无超阈值间隔，累计差仍约 11 s。下一步在同一时基下比较单流、双流只接收与双流写盘，记录源端、接收端和写盘时间。标定、连续移动建图和独立重定位仍待验收。

本机工作区回归通过 153 项，失败 0 项，跳过 1 项（WebRTC 环境 111 通过、1 跳过，DDS 独立 11 通过，Node 两个测试文件 31 通过）。C 盘空间不足时本次仅将测试进程 TEMP 和 TMP 指向 D 盘项目 .cache。控制台转发测试依赖工作区中尚未提交的新版控制接口。

## 2026-12-13 · B2–B4 / M2 离线对齐、局部建图与定位

在 .venv-dds310 中固定 scipy 1.13.1。工作目录为仓库根目录，输出目录必须尚不存在。

```powershell
$py = '.\.venv-dds310\Scripts\python.exe'
& $py -B script/experiments/prepare-lio.py .cache/onboard/probe02 --trim-edges --output .cache/probe02-aligned
& $py -B script/local-map.py .cache/onboard/probe02 .cache/as2-map --train 12
& $py -B script/local-map.py .cache/onboard/probe02 .cache/as2-relocalize --reference .cache/as2-map
```

第一条生成按设备时间合并的独立 rosbag2。未指定裁剪参数时仍要求整包连续。第二、三条从原始录包使用相同的时间窗口，输出 map.ply 和 trajectory.json。第三条是同包重载检查。另一个同坐标系、起点靠近地图原点的录包可替换第三条的输入。这里只做局部配准，无法从未知初始位置全局定位。

probe02 第一帧缺少起点前 IMU，保留第 2 至 82 帧和全部 1651 条 IMU。逐条比对 1732 条 CDR 的 SHA-256 均一致，输出时间非递减。每帧取逐点时间起点最近的 IMU，同一对消息的设备时间差中位数为 1.531 ms，录包到达时间差中位数为 445.678 ms。时间差包括扫描形成过程，不能当作固定传感器偏移。最大 IMU 间隔 5.133 ms。probe01 因内部断档拒绝导出。对齐解决离线配对，实时变慢仍需[机载对照](as2-sensors/onboard.md)。

三维参考地图由前 12 帧生成，4 cm 体素、0.35 至 15 m 距离筛选，第一帧雷达为原点。地图 20055 点。固定地图后其余 69 帧局部 ICP 内点残差 RMSE 中位数 9.12 mm，估计最大位移 2.66 mm。重新读取地图后同包 81 帧全部配准，地图摘要不变。仅验证近静止局部一致性，残差不代表绝对精度。IMU 用于检查覆盖，未做惯导融合、运动去畸变或外参标定。真实移动轨迹与独立重定位仍未验收。输出仅限离线分析，不作为导航输入。

工作区测试通过 159 项（WebRTC 112、DDS 13、Node 34），失败 0，跳过 1。包含时间回退、内部断档、首尾裁剪、冻结地图和不重叠点云拒绝。

## 2026-12-13 · M2 真实录包的网页地图回放

在 [点云查看器](http://127.0.0.1:8765/pointcloud/viewer) 选择「导入地图」，同时选择同一目录的 map.ply 和 trajectory.json。浏览器本地检查 PLY 格式、SHA-256、位姿与设备时间。回放期间暂停示例点云轮询，退出后恢复。文件上限分别为 64 MiB 和 16 MiB。可旋转、缩放、俯视、播放和按帧定位。XYZ 为雷达相对局部地图原点的毫米坐标，青色标记按原始尺度移动。残差仅代表配准拟合程度。

在仓库根目录运行下列命令可生成自带地图的离线网页。输出文件须不存在，网页包含原始场景数据，仅保留在本机。

```powershell
.\.venv-webrtc\Scripts\python.exe -B script/export-map-viewer.py .cache/as2-map .cache/as2-map/preview.html
```

Chrome 在 1360 和 390 像素宽度下通过回放、跳转、俯视、重置和错误摘要拒绝测试。另在运行中的回环服务验证示例切换与恢复。Node 36 项、Python 点云 4 项通过。本次沿用近静止 probe02 数据，未新增现场采集，未验证移动建图或独立定位。

## 2026-12-13 · B2–B4 / M2 真机移动采集与 FAST-LIO 建图

现场人员遥控，Orin 拔线触发 120 秒录制，电脑未发送运动指令。连接恢复和时序对照见[机载记录](as2-sensors/onboard.md)。机载发布版本 0e77a538d8fc。原始包 paced-e000a9c4eb29 在电脑和机载盘的 DB3 摘要一致。移动采集使用同步提交版本，后续异步写盘仅验证静止场景。原始全频双流瓶颈尚在，当前可用方案主动减少点云扫描数。

第一次隔离回放 384 帧有完整 IMU 覆盖，生成 381 个里程计及匹配的注册扫描。全机 UDP 缓冲错误计数增加 7。停稳后第 60 秒起原始里程计 X 极差 4.73 m。加密体素和固定外参的第二组实验 X 极差 31.11 m、全机 UDP 缓冲错误增加 115，已撤销参数。两者都未通过长期定位。未将漂移段用于绘制地图。未对实际运动段进行闭环矫正。

根据角速度波动选取约 50.9 秒以前的移动段。前 0.4 秒平均比力用于调平，5 cm 体素内至少两帧观测才保留，坐标基变换随轨迹保存。145 帧覆盖 49.30 秒，88832 个点，距首帧最远 3.24 m，末帧与首帧相距 1.19 m。无独立真值，不将首尾距离当作闭环误差。地图不接导航。

第 52 秒起用 232 帧原始扫描单独匹配冻结地图，每次以移动段最后机体位姿作近似初值。未标定雷达与机体外参，结果仅供一致性检查。45 次迭代上限通过 204 帧，28 帧未收敛。仅将迭代上限改为 90 后 232 帧均通过，内点 RMSE 中位数 30.80 mm，XYZ 极差 37.77、37.43、15.31 mm。静止段局部配准无法证明运动全程精度。另需独立起点轨迹及现场参考点。

以下使用本机缓存重建，输出需用新目录及新文件名。回放输出在 Orin 的 maps 下，电脑副本在 .cache 中，原始数据未进 Git。

```powershell
$py = '.\.venv-dds310\Scripts\python.exe'
& $py script/experiments/assemble-lio.py .cache/paced-e000a9c4eb29-36ea9cf4 .cache/as2-walk --up -0.712134 9.650927 -1.234397 --until-ns 13226450000000
& $py script/experiments/check-lio-holdout.py .cache/onboard/paced-e000a9c4eb29 .cache/as2-walk .cache/as2-walk/validation.csv --after-ns 13227536116000
& $py script/export-map-viewer.py .cache/as2-walk .cache/as2-walk/preview.html
```

本机工作区回归 WebRTC 117 通过、1 跳过，DDS 15 通过，Node 38 通过。Chrome 1240 和 390 像素宽度验证轨迹、播放、隐藏顶面和重置。采集结束后已检查机载任务锁空闲。

## 2026-12-13 · M2 停稳段修正与二维栅格

使用 paced-e000a9c4eb29 原始录包、第一次 FAST-LIO 的 381 个位姿与注册点云和此前选定的 145 帧移动段。全部在电脑离线处理。未部署实时定位算法。

- 每五帧留出第三帧，共 29 帧。跨帧重配准使留出误差上升，保留原移动段位姿。用训练帧拟合地面，3.5 cm 体素加 5 cm 稀疏补点，每个体素至少两帧独立观测。留出帧点到地图最近距离中位数从 23.82 降到 18.20 mm，P90 从 35.46 降到 32.23 mm，5 cm 内占比从 96.62% 到 96.84%。改善包含地图密度增加的贡献，无外部真值。
- 最终使用全部 145 帧建图。基于既有移动段终点划分停稳段，以 IMU 窗口检查静止，用每帧实际点云在冻结地图做近邻 ICP。236 帧均通过，7 帧使用粗地图或前帧初值重试。没有以常数覆盖位置。相同时间戳对齐的距首个静止位置最大偏离由 2.807 m 降至 0.0441 m。前 3 帧未进入 FAST-LIO 注册。结果受初始位姿与未标定的雷达外参限制。
- 地图坐标以拟合地面为 z=0。栅格 5 cm，地面容差 5.5 cm，障碍物范围 0.10 至 1.20 m，同一高度层至少三帧命中。近机体 70 cm 内低于 25 cm 的低矮回波按不确定证据处理，无法排除漏检。未做机体轮廓膨胀或动态避障。145 帧估计路径有 6 帧落入占据格、5 帧落在未知格，保留冲突，未按历史轨迹强行清空。现场需核对终点附近障碍、外参、闭环及独立起点重定位。
- Nav2 trinary 采用 0、127、254。灰度 205 在本配置下被误读为空闲。ROS 2 Humble 独立回环 map_server 加载后核对尺寸、原点、分辨率与全部 17200 格通过。文件用于离线验证，未启用控制或下发路径。

在仓库根目录复现，使用新的输出目录。preview_walk_grid.py 使用 Windows 微软雅黑。ROS 检查在专用 Humble 环境运行，ROS_LOCALHOST_ONLY=1 且 ROS_DOMAIN_ID=74。

```powershell
$py = '.\.venv-dds310\Scripts\python.exe'
$out = '.cache/as2-nav-walk'
& $py -B script/experiments/refine_walk.py .cache/onboard/paced-e000a9c4eb29 .cache/paced-e000a9c4eb29-36ea9cf4 .cache/as2-walk $out
& $py -B script/experiments/walk_grid.py $out
& $py -B script/export-map-viewer.py $out "$out/preview.html"
& $py -B -m unittest discover -s tests -p test_walk.py
node --test tests/map-viewer.test.mjs
```

本轮新增及相关测试 Python 4 项，Node 4 项通过。Chrome 1240 和 390 宽度复测。ROS 校验入口 ros2_ws/check_walk_grid.py 接收输出目录参数。

### 2026-12-13 真实栅格上的离线全局规划

- 沿用上轮地图。网页只读本地 map.yaml、map.pgm 和 grid.json，检查元数据、尺寸和三值计数，PGM 行序转成地图 +Y 向上。版本为 YAML 与 PGM 依次拼接的 SHA-256。仅 94b75129… 使用预选示例，其他版本等待手动选点。保留 6 个障碍格和 5 个未知格的历史位姿冲突，未把录包末帧当作机体当前位置。
- 用本地校验过的 AS2 模型 42af0795…，在 Drop.reset 参考关节角 [0, .75, -1.5] 下投影网格顶点。以浮动基座为原点，向外取整到毫米，前 335、后 380、左右各 190。此图使用模拟场的 0.49 m 圆盘没有可用中心。网页改用有朝向的非对称矩形，四边临时各加 3 cm，支持 0–15 cm。膨胀按各朝向计算，青色表示至少一个朝向成立，不保证连通。隐藏图层不影响碰撞检查。
- 浏览器本地 SE(2) A*，8 邻域平移含侧移，32 个朝向，原地旋转每弧度按 0.30 m 等效代价计算。每个非空闲格按完整方格处理，地图外禁行。平移按扫掠多边形的分离轴检查，单步转向分 12 段，用最远角的半段弧长扩大中点包络。仅做静态几何检查，未接入 Nav2 执行器。没有动态障碍、步态、载荷和机械臂包络验证，雷达到基座的外参与起点重定位仍待现场确认。
- 2419 个空闲格，3 cm 时可选 171 格，示例从 (-0.175, -0.075) 到 (-0.025, 1.325) m，90° 至 78.75°，30 个位姿，平移 1.462 m。独立插值采样未发现轮廓侵入禁区。5 cm 时可选 76 格，原示例失效，页面清空旧路径并禁止导出。测试结果只适用于此录包和这些参数。
- 新启动平台从 /lab 的“真实地图·离线规划”进入同源 /walk。旧进程继续使用独立回环入口 http://127.0.0.1:8771/walk 。独立页不加载机器人 SDK。以下命令在仓库根目录运行，启动前检查端口，前台服务用 Ctrl+C 停止。地图、单文件 HTML 和导出路径留在 .cache。

~~~powershell
.\.venv-sim\Scripts\python.exe -B script/experiments/walk-footprint.py
$py = '.\.venv-dds310\Scripts\python.exe'
& $py -B -m unittest discover -s tests -p 'test_walk*.py'
.\.venv-webrtc\Scripts\python.exe -B -m unittest discover -s tests -p test_as2_dashboard.py
node --test tests/walk-planner.test.cjs tests/map-viewer.test.mjs
& $py -B script/experiments/walk-planner.py --export .cache/as2-nav-walk/planner.html
& $py -B script/experiments/walk-planner.py --serve 8771
~~~

Python 8 + 51、Node 9 通过，失败 0，跳过 0。Chrome 1280、390 宽度及 1024 宽度单文件检查选点、朝向、余量变化、阻塞、路径检查和 JSON 下载。两种平台入口均能进入示例。未连接真机。

### 2026-12-13 停稳段冷启动和网页路径跟踪

按 M2 做同包离线预验证。冻结 145 帧地图，取后续 236 帧中均匀分布的 12 组，每组 6–11 帧。用窗口 IMU 校平、地面估高，按 15 层高度在 ±6 m 和 360° 范围做平移旋转相关搜索，细化竖直结构再做三维 ICP。搜索不使用历史轨迹位置和朝向。重定位后才比较连续定位。匹配阈值是本轮实验设置。当前脚本只验证本场景、此雷达安装方向和静止段，不支持任意尺寸地图。

12/12 组通过匹配筛选，雷达候选 (1.050, 0.718) m，雷达 X 轴方位 78.6°，距中心最大偏离 5.33 cm，匹配残差中位数 2.29 cm。与连续定位中位位置 (0.876, 0.739) m 相差 17.51 cm。候选在占据格。残差和组间重复性不能代表绝对误差，输出 confirmed=false。未用候选替换模拟起点。地图版本和点云哈希不符时网页不展示该报告。跨录包、跨起点、外参和 AMCL 验收仍待完成。

网页只模拟平面运动。对每条边重新做扫掠合法性检查，在每个子步按剩余位置和航向误差更新二维位姿，模拟上限 0.22 m/s、0.85 rad/s，最大子步 20 ms。四足交替动画仅示意，未推演接触动力学。页面隐藏暂停，改点或改余量清除原跟踪状态。选目标后点击“开始行走”。保留已运行的旧服务，当前平台刷新 /lab 后入口指向 http://127.0.0.1:8772/walk 。新启动的平台仍使用同源 /walk。独立回环服务前台用 Ctrl+C 停止。

~~~powershell
$py = '.\.venv-dds310\Scripts\python.exe'
& $py -B script/experiments/relocalize_walk.py .cache/onboard/paced-e000a9c4eb29 .cache/as2-nav-walk
& $py -B script/experiments/walk-planner.py --export .cache/as2-nav-walk/tracking.html
& $py -B -m unittest discover -s tests -p 'test_walk*.py'
node --test tests/walk-planner.test.cjs tests/map-viewer.test.mjs
& $py -B script/experiments/walk-planner.py --serve 8772
~~~

Python 11 项、Node 11 项通过，失败和跳过均为 0。合成已知位姿、歧义几何、错图、速度限制、跨零转角、非法跳步均已覆盖。Chrome 1280、390 宽度与 1024 单文件均实际选点、暂停、继续、到达 1.462 m 示例终点。运行中改大余量、改到障碍格均取消跟踪。路径页面未请求控制接口。

### 2026-12-13 路径跟踪界面精简

删除常驻说明、地图版本、栅格计数和算法参数，定位对比改为手动显示。Chrome 1280、390 和 1024 单文件复测选点、行走、重置、改点与对比开关通过。Node 路径测试 7 项通过。

### AS2 地图图标

重绘俯视机身、传感器、关节和足端，依据路径方向显示步态示意，保持碰撞几何不变。Chrome 桌面、窄屏和离线文件复测通过。

### 2026-12-13 停稳段配准偏差复核与雷达外参可观测性

固定同一张冻结地图、同一帧和同一套 ICP 参数，比较最后建图位姿初值与全局搜索细化初值。之前称为“连续定位”的停稳估计通常逐帧从最后建图位姿初始化，失败时才会尝试前一帧。12 个抽样时间戳按原单帧流程重算，与日志的平面差中位数约 1e-9 m。原 17.51 cm 是两组位置中位数间距，以下为配对距离中位数。

| 改变项 | 配对有效组数 | 距离 |
| --- | ---: | ---: |
| 相同单帧换初值 | 12/12 | 17.97 cm |
| 相同多帧换初值 | 10/12 | 16.33 cm |
| 固定末帧初值换采样 | 10/12 | 0.74 cm |
| 固定冷启动初值换采样 | 12/12 | 0.99 cm |

末帧初值多帧有两组未收敛，未填值。初值敏感足以解释主要差异。每个冷启动结果沿地图 ±X、±Y 各扰动 15 cm 后重新匹配，12/12 组都存在仍通过残差与重叠度筛选、距原解超过一格的解。每组最大偏移在 11.18–14.69 cm 之间。一格是离线复查阈值。原筛选排除了 0.50 m 内回波，占各组原始有效点数比例中位数 77.08%。使用未参与配准的 0.25–0.50 m 近场点检验相同单帧两解，冷启动在 12/12 组的中位最近邻距离较小，组间中位数 18.93 对 22.36 mm。近场点可能包含自反射与近距离噪声，且仍用同一地图，不能作真值。冷启动投影与占据格冲突。没有强行平移、改变地图或启用出发。

本地 5 个 db3 只有点云和雷达 IMU，两者在本包的 frame_id 均为 hesai_lidar。固定版本 AS2 URDF 未定义该传感器变换，MJCF 的 imu 站点与头部碰撞体不是雷达测量原点。停稳段按重力方向截取离地 0.34–0.45 m 候选带，拟合地面，雷达原点离面高度中位数 0.39596 m，地面法向与加速度方向夹角中位数 1.34°。不能将地面等同于 base_link。缺少独立机体参考时任意固定外参都能被一条相应的机体轨迹吸收，base_T_lidar 留空。即便知道机体水平，单一地面也不能约束水平平移和偏航。

~~~powershell
$py = '.\.venv-dds310\Scripts\python.exe'
$out = '.cache/as2-nav-walk'
$bag = '.cache/onboard/paced-e000a9c4eb29'
& $py -B script/experiments/relocalize_walk.py $bag $out
& $py -B script/experiments/audit_walk_pose.py $bag $out
& $py -B -m unittest discover -s tests -p 'test_walk*.py'
~~~

输出 relocalization.json、seed-audit.json 和 seed-audit.png，绘图使用微软雅黑。17 项 Python 测试通过，失败和跳过均为 0。外参工具只在合成对应点上验证方向、留出误差、错误单位、重复与退化情况。

后续若有独立测量，可调用 script/experiments/walk_extrinsics.py targets.json --tolerance-m 数值。JSON 顶层 parent 为 base_link，child 为 hesai_lidar，units 为 m。fit 和 holdout 数组中每项提供唯一 id 以及 lidar、base 两个三维坐标数组，表示同一物理靶心分别在两个坐标系中的测量。工具使用至少 4 个拟合点和 3 个独立检验点，各组应分布开且不共线。按实测精度指定容差。求解 p_base = R p_lidar + t，若要从地图雷达位姿求机体位姿，使用 map_T_lidar 右乘 base_T_lidar 的逆。仅打印离线候选，不发布 TF。

### 2026-12-14 机体状态与雷达联合录制

在 unitreerobotics/unitree_ros 的 42af0795 版本重新核对 AS2 URDF、MJCF，哈希与本地一致，无明确雷达测量坐标系。unitree_ros2 的 668d1ec5 版本未找到 AS2 专用安装外参。电脑没有直连网卡，按现场要求后续仅做公开资料和离线验证。未读取 Orin 配置、未部署、未启动真机录制。新增只读候选路径检查和 body、arm-body 模式，见 docs/as2-sensors/onboard.md。机身状态与点云同包、保留原始时钟，未做硬同步声明。网页 DDS 与桥接接入现有录制列表。离线模拟四路有样本，Chrome 1280 和 390 均出现四个可选项。SDK CDR 序列化与回读、模拟 ROS 订阅、双流回归、采集页和地图相关 Python 测试共 46 项通过，失败与跳过均为 0。

当前建议机载负责采集、运行时定位与避障，工作站优化地图，发布经核验的地图包和版本。二维导航层保留 PGM、YAML 和坐标约定，三维匹配另需同坐标系点云和外参。后续评估并发负载后再决定是否在 Orin 常驻建图。
