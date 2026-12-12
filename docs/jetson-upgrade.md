# Jetson Orin Nano 升级与恢复

[返回遥操作主方案](teleoperation.md) · [机载环境记录](as2-sensors/architecture.md) · [传感器实测](as2-sensors/results.md)

**状态**　规划中。尚未确认载板适配、备份和恢复路径，未执行升级。本附录用于安排后续维护，不要求在架构讨论期间连接真机。

## 范围与现状

仅评估升级 AS2 EDU 的 Jetson Orin Nano 8GB 开发计算机。保留机器人原厂运动控制、雷达、视频和通信节点的现有固件与配置。升级也不涉及 Piper、Quest 3、远端服务器或团队操作终端。

| 历史观测 | 可以据此判断的内容 | 仍需核实 |
| --- | --- | --- |
| 通过 192.168.123.18 登录 | 开发计算机曾运行 Ubuntu 20.04.5、内核 5.10.104-tegra、ROS 2 Foxy | L4T 与 JetPack 精确版本、模组和载板料号、启动介质 |
| 运动、雷达和视频等 DDS 参与者声明 192.168.123.161 | 这些服务与开发板的已知地址不同 | 开发板是否承担转发、驱动、启动或时间同步等依赖，需检查本机服务 |
| 192.168.1.96 曾提供无线访问 | 此地址曾用于连接机身 | 不能据此推断开发板 SSH 可达或恢复模式可用 |

地址仅用于说明历史记录。操作前按设备身份核对目标，避免把地址写成团队部署的固定条件。

## 候选环境与选择依据

优先评估 JetPack 6.2.2、Jetson Linux R36.5、Ubuntu 22.04 与 ROS 2 Humble。该组合便于先验证宇树 DDS 和禾赛定位接口。Humble 的官方支持到 2027 年 5 月，长期维护另评估 Jazzy 的依赖与部署方式。若原生升级条件未满足，保留现状，在独立环境用录包验证定位与导航。

- [NVIDIA JetPack 6.2.2](https://developer.nvidia.com/embedded/jetpack-sdk-622)列出了系统和计算组件版本。模组支持不能单独证明 AS2 载板兼容。
- [宇树 ROS 2](https://github.com/unitreerobotics/unitree_ros2)和[禾赛 FAST_LIO_Hesai](https://github.com/HesaiTechnology-Spatial-Perception/FAST_LIO_Hesai)给出了参考环境。维护周期见 [ROS REP-2000](https://github.com/ros-infrastructure/rep/blob/master/rep-2000.rst)。

## 升级前检查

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

## 备份、恢复与升级条件

- [ ] 确认适用于该载板、存储介质及系统版本的原厂恢复镜像或可恢复备份，确认恢复模式入口和所需主机、接口、线材可用。
- [ ] 备份启动固件、分区表、系统与数据分区、板级配置、标定、网络和服务配置。单独克隆 APP 分区无法覆盖完整启动环境。若根分区在外置 NVMe 或 SD 上，另行核对备份工具是否覆盖该介质。[NVIDIA 备份与恢复说明](https://docs.nvidia.com/jetson/archives/r36.5/DeveloperGuide/SD/FlashingSupport.html)
- [ ] 将备份放在开发板之外有足够空间的受控存储中，记录版本、来源和校验值。核验可读性，具备同型备用介质时先演练恢复。备份和凭据不得提交到代码仓库。
- [ ] 确认目标镜像与载板匹配，并核实升级路径。若当前为 R35.x，NVIDIA 不支持通过普通 Debian 软件包更新直接跨至 R36.x。采用已验证的对应镜像方案，见 [NVIDIA 更新机制](https://docs.nvidia.com/jetson/archives/r36.5/DeveloperGuide/SD/SoftwarePackagesAndTheUpdateMechanism.html)。

缺少载板适配依据或无法恢复时保留原系统。确认维护窗口、供电和备份后，再单独安排实际写入。

## 升级后验收与回退

| 顺序 | 通过条件 | 失败时的处理 |
| --- | --- | --- |
| 1. 启动与管理 | 正常启动，识别预期存储和网卡，SSH 可重新登录 | 先通过本地控制台排查。无法启动或恢复网口时按已核实的原厂流程回退 |
| 2. 原有功能 | 原有服务、路由、DDS 发现、视频和传感器数据与同条件基线一致 | 暂停新部署，核对板级驱动与配置。原有功能无法恢复时回退 |
| 3. ROS 2 数据 | 原始点云和 IMU 连续可读，时间戳、坐标、逐点时间与单位符合预期 | 隔离诊断时钟、网络、驱动和消息类型，保留原始录包 |
| 4. 定位与导航 | 隔离回放可生成连续里程计，坐标变换、速度和地图定位通过检查，Nav2 可规划路径 | 保持运动输出关闭，排查算法和数据适配 |

回退后重复前两项并记录结果。系统升级验收不包含发送运动指令。真机行走、机械臂联动另行安排。
