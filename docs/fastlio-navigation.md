# AS2 采集、重定位与全向巡检

Lyrical 工作台新建图默认使用 FAST-LIO2。进入已有场景时按地图格式选择定位器。原版栅格继续由 AMCL 读取，无需重建。新图不启动 SLAM Toolbox 或 AMCL，点云丢失、指纹错误、配准不通过或里程计断流时均不可改用模拟位姿。无图时仍可手动控制并选择采集。首次使用按[构建说明](fastlio-build.md)安装隔离节点。单次进程设置 AS2_MAPPING=legacy 可重建旧格式，命令行重建前请先归档工作地图。

## 估计与数据边界

- 按本地[机载记录](as2-sensors/onboard.md)锁定 Hesai 27838824 和 ikd-Tree e2e3f4e9。没有读取当前设备。参考 [FAST-LIO2](https://github.com/hku-mars/FAST_LIO)、[Go2 仿真与实机](https://github.com/qw-ren/go2-navigation-experiments)、[FAST-LIO 和 ICP](https://github.com/max-niuniu/go2-mid360-navigation)、[Go2W 的 NDT/GICP](https://github.com/zhuaoyuRobo/Go2W-navigate-project)。本机使用已锁定的 JT128 PointCloud2 接口，不假定 Livox 字段或安装外参。
- [运动扫描](lidar3d.md)与 IMU 分别发布至 /lidar_points 和 /lidar_imu。仅隔离回放启用可靠订阅。0.08 m 盲距与原仿真扫描下限一致，角速度显式使用 rad/s，仿真传感器同轴同位，禁用在线外参估计。使用 0.14 m 面体素和 0.12 m 地图体素以保留近距离几何，未证明最优。保留机载配置中的每六点抽样、迭代数与 IMU 噪声参数。
- 用同一帧末时间戳配对 /Odometry 和 /cloud_registered_body。FAST-LIO2 负责 camera_init → body。提取水平运动并通过相邻估计差分得到机体系速度，发布 odom → base_footprint 和 /odom。导航时钟对齐实际帧末，避免 TF 等待未来数据。去畸变点云经过姿态补偿和高度过滤，投影成 180 束 /scan，交给 Nav2 障碍图层与碰撞监控。保留 Smac Omni、MPPI Omni、速度平滑、巡检与接管逻辑。
- 自动采集按 FAST-LIO2 的估计运动。建图时 map 与本次里程计系重合。相邻关键帧至少平移 8 cm 或转动 0.12 rad，点云水平变换后保存为 6.5 cm 体素去重的二进制 XYZ PCD。z 相对初始传感器高度。5 cm 栅格只更新可见射线及首个障碍端点，其他格保持未知。没有向建图器提供场景墙体、MuJoCo 根位姿、平面速度计积分或真实地图。
- room.yaml 中包含 fastlio.pcd 的 SHA-256，原地图版本公式继续覆盖 YAML 和 PGM。survey.json 最后发布。资源库按同一版本归档、激活、预览及导出点云和栅格。恢复时按[重力对齐配准](lio-registration.md)全局搜索，再用三维最近邻 ICP 得到 map → odom。平移与航向为自由变量。新链路不使用 AMCL 粒子、GICP 或 NDT。局部校正按 5 帧一次检查，超过 20 帧未通过检查时阻止继续导航。启动时先匹配，再启动 Nav2。
- 底盘仍沿平面运动，竖墙与水平地面模型无法检验真实洞顶、斜坡俯仰、多层结构、机械臂遮挡和运动标定。不同楼层、长期漂移与回环优化没有验证。实机需要实际标定与设备时间验证。本轮没有部署、连接或控制设备。

窄道路径居中、到站误差和控制器启动节拍见[窄道与终点复测](navigation-precision.md)。本机 10 Hz 节拍优化、对称环境复核、全套新旧数据与限制见[控制频率复测](nav-control-frequency.md)。

## 复现

以下工作在 AS2-ROS2 的隔离域 76 运行，使用独立目录。已有的室内旧版对照地图须保留。新图缓存按场景和采集路线区分，默认保留用于同图复测。对新地图采集算法进行比较时使用独立缓存，核对 survey.json 和每次保存的 mapping.yaml。

```powershell
$run = @('-d','AS2-ROS2','--exec','bash','ros2_ws/run-offline.sh','--lyrical','nav-bench')
wsl.exe @run --start -.35 .25 -1.13 T03 T11 T13
wsl.exe @run T06 T07 T05
wsl.exe @run minexplore T08-narrow niosh-sr persephone
wsl.exe @run T09
wsl.exe @run --handoff T09 T10
wsl.exe @run --hint .12 -.11 .04 T09 T10
wsl.exe @run --mapping legacy T01
```

--start 只改变仿真底盘初始状态，不用于初始化算法。--hint 为独立指定的粗略估计，用于重复结构下的局部配准，仍需通过几何检查，不从底盘位置读取。--handoff 会在独立目录重新往返建图，静止重载并用新扫描验证连续性，不接受同时传入 --start 或 --hint。T09 与 T10 的初始空矩形存在旋转对称解，应区分盲定位拒绝与初值辅助实验。--seed 只控制旧链路 AMCL。旧版 A、B 默认使用 legacy，比较旧版三个控制参数组时 C 必须显式指定 --mapping legacy。批次保存二进制与配置摘要、原始地图、命令链、轨迹、时间统计以及各进程日志。

## 2026-12-16 回环记录

| 批次 | 条件与结果 |
|---|---|
| C-_2stqo5s | 室内完整 128 线采集生成 29,927 点，重新启动定位，底盘初始偏移 (0.25, −0.30, 0.55)，T01、T02、T04、T11-angle、T13 全部到站 |
| C-rcm59386 | 初始偏移 (−0.35, 0.25, −1.13)，T03、T11、T13 均到站，初始水平误差小于 1 cm |
| C-84yi3j93 | T06、T07、T05 完成，包含新建图、关停重载、盲定位和连续转弯 |
| C-e1sgwe34 | T09 对称空间启动盲配准拒绝，未启动 Nav2 |
| C-76tjvjch | 同一地图系下显式粗初值 (0.12, −0.11, 0.04)，T09 和 T10 经配准后到站，零监控停车 |
| C-rx8sague | NIOSH SR、PERSEPHONE、T12 到站，T14 拒绝且未移动。智利矿井中途失定位，T08-narrow 路径校验拒绝 |
| C-r_qz6__0 | 智利矿井、1.15 m 通道、NIOSH SR、PERSEPHONE 均通过，真值位置误差依次为 10.8、2.7、2.8、3.2 cm。窄道一次监控停车后继续，未发生物理接触 |
| C-h75lmari | 旧版地图和 AMCL 对照 T01 仍可执行 |

早期 C-db9y0a5y 的两次启动定位失败中，T09 退出时规划服务中止。改为完成全局配准后才启动 Nav2。C-1mvu4hs4、C-3mgy1zsm 记录了将 TF 设为帧末、时钟仍领先 5 ms 引起的扫描超时。当时 monitorStops 仅计 CheckBase，检查原日志能看到无效源停车。后续同时调整了时钟与统计范围。智利矿井盲定位改用对齐的相关网格。近处重复墙面过度采样会掩盖纵向特征，采用距离平方近似每束覆盖面积，对原位和偏移探测同时加权，保留匹配质量、歧义与失定位门限。该改动需在更多未见矿道评估。

原始数据位于 .cache/ros-lab/lyrical/bench/runtime。各批次测试条件不同，不汇总为统一成功率。Windows 离线回归通过，主套件 207 项含 7 项跳过，前端 117 项。最新仿真套件 38 项含 1 项因 OpenCV 缺失跳过，WSL 中点云建图与配准 7 项全部通过。另用真实室内 PCD 和配套栅格验证了工作台归档、恢复与逐字节一致性。
最终四项复测中三套矿井分别有 20、22、18 条控制器频率警告，窄道为零。四项均无无效扫描源停车。离线同步处理与算力开销仍需评估，未证明机载 10 Hz 实时性。
