# AS2 数据通路与选型

## 实测边界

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

## 选择

| 路线 | 依赖和适用范围 | AS2 验证 |
|---|---|---|
| [zenoh-bridge-ros2dds](https://github.com/eclipse-zenoh/zenoh-plugin-ros2dds) | 独立二进制，面向 ROS 图及其发现元数据，支持命名空间、按 ROS 接口方向过滤、发布频率上限和 QoS 映射 | 首测使用 ROS_DISTRO=foxy，向隔离域复制真机裸 DDS，39 秒上游有 103 帧点云、7,653 帧 IMU，12 秒 Zenoh 订阅窗口内 0 帧。没有合成 ros_discovery_info。只能判定本组合不通，不能据此否定完整 Foxy 节点 |
| [zenoh-bridge-dds](https://github.com/eclipse-zenoh/zenoh-plugin-dds) | 通用 DDS 端点发现，不要求 ROS 节点或完整 ROS 运行时。支持 scope、allow/deny、max_frequencies，按端点建路由。原生 CDR 的解释仍需正确 IDL | 本次采用。PointCloud2、Imu、HG LowState、BMS、主板和 UWB 均成功。SportModeState 的原类型建路由报 Bad Parameter，详见下文 |
| [rmw_zenoh](https://github.com/ros2/rmw_zenoh) | 是给 ROS 2 节点选用的 RMW，依赖对应 ROS 发行版与类型支持。QoS、命名和流量管理由节点、RMW 与路由配置共同决定 | 不会自动接管已有裸 DDS 发布者。没有在 Foxy 安装或切换。适合后续新算法节点另行评估 |
| [CycloneDDS](https://github.com/eclipse-cyclonedds/cyclonedds) 直连 | Python 原生订阅，显式网卡、域、Peer，按发现选择 QoS，无需 ROS 节点。跨网段依赖路由可达 | 已实测，单机链路更短。不能据不同时间的频率差宣称 Zenoh 提升了无线带宽 |

两款桥均锁定 [1.10.2](https://github.com/eclipse-zenoh/zenoh-plugin-ros2dds/releases/tag/1.10.2)，ARM64 可获得发行包，完整 Jetson 资源、ABI、Foxy CLI 兼容性待机载实测。Windows 的 CPU 和内存见测试报告。[Zenoh](https://github.com/eclipse-zenoh/zenoh) 能将跨网段传输收敛到已配置端点，底层路由和身份认证仍须单独解决。[WebRTC SDK](https://github.com/legion1581/unitree_webrtc_sdk) 保留作状态与相机源，[AS2 话题说明](https://legion1581.github.io/unitree_webrtc_sdk/as2/topics/) 和真机对照均不支持把它当成完整点云通道。[Foxglove SDK](https://github.com/foxglove/foxglove-sdk) 可作为后续独立多模态可视化消费者，本次复用已有 Three.js 界面。

## 数据契约与隔离

- `transport.py` 只在域 0 采集，`collector.py` 检查真实进程、地址与类型。`relay.py` 的 Writer 仅在硬绑定回环的域 67，机器人域不能选 67。没有从域 67 写回机器人域的代码。官方桥也仅接域 67，禁止 Zenoh scouting，默认 ACL 拒绝，入口只允许列出的 subscribe，出口只允许列出的 put。没有配置服务、动作、控制键或公共监听。环回本地调用者仍需可信。
- 通用键默认为 `as2/rt/...`。仅两路运动状态在隔离域用标准 std_msgs/String 装载原始 CDR 的 Base64，键为 `as2/rt/cdr/sportmodestate`、`as2/rt/cdr/lf/sportmodestate`。客户端还原原始字节后按原版 IDL 解码。真实高频试验曾在并发回调首次加载类型时出现异常，正式路径在单一消费线程完成类型解码。消息统计采用还原后的字节数。
- 页面订阅和上游转发分层。`quality.py` 分开设备时基和电脑单调时钟。`record.py` 在渲染降采样之前独立写 CDR。`standard.py` 可生成 JointState、Imu、BatteryState，已用真机样本序列化并回读。关节名按索引，未绑定 URDF。未知时间保留 0，未知坐标留空。`schema.py` 支持 PointCloud2、Imu、LaserScan、JointState、Odometry、PoseStamped 和 TFMessage。预留类型不代表已收到。

## 时序与下一步

一次真实点云 61,358 点，frame_id 为 hesai_lidar，步长 26 字节。x/y/z/intensity 为 float32，ring 为 uint16（该帧 0–127），timestamp 为 float64（477.900188–478.000068 秒）。不由话题名推断硬件或去畸变状态。雷达 IMU 同 frame，角速度和线加速度有值，朝向四元数全零。运动状态的 stamp 为零，姿态有变化、里程计位置和速度有值，站立或趴地时高度、足端与接触相关零值不能用于证明有效，未做运动轨迹真值校验。Jetson 快照为 2025-09-29 08:41:28 UTC，Windows 为 2026-12-12，NTP enabled、未同步，未修改，独立服务器时钟未知。

后续坐标树规划为 `map → odom → base_link → {lidar_link, imu_link, camera_link, piper_base_link}`。先确认 hesai_lidar 的真实轴向、标定与安装外参，核验设备时基、定频性、逐点时间和运动状态速度坐标系。再在隔离环境回放，用 pointcloud_to_laserscan 按实测地面与机身高度裁切，验证 /scan 覆盖与空洞。里程计与 IMU 通过时间和协方差验证后再考虑 robot_localization、slam_toolbox 及 Nav2。未发布 TF，未运行定位、建图或运动控制。
