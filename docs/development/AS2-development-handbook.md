# AS2 工程手册

从[工作台安装与启动](../../README.md)开始，日常操作见[工作台使用指南](../guides/workbench.md)，术语见[术语表](GLOSSARY.md)。默认主站端口为 8765，以启动日志为准。机载发布、连接控制和离线验证分别操作。

| 任务 | 入口 | 重点核对 |
|---|---|---|
| 接入 AS2 | [遥操作](../guides/teleoperation.md) · [控制边界](../architecture/0001-distributed-teleoperation.md) | 设备身份、会话所有者、停止与过期输入 |
| 检查网络与雷达 | [数据采集](../sensors/README.md) · [JT128](../sensors/jt128-udp.md) | 来源、时钟、数据连续性、外参 |
| 录包与备份 | [机载采集](../sensors/onboard.md) · [数据中心](../guides/data-center.md) | 原始记录、下载摘要和可恢复副本 |
| 建图与定位 | [地图分层](../architecture/0002-control-and-maps.md) · [重定位](../sensors/lio-registration.md) | 配准坐标、地图版本、未知区 |
| 机载巡检 | [部署与使用](../navigation/navigation-use.md) · [执行链](../navigation/navigation-architecture.md) | 当前地图、机身标定、定位和任务状态 |
| 排查 ROS 通信 | [域隔离与回退](../deployment/lyrical-isolation.md) · [Jetson 恢复](../deployment/jetson-upgrade.md) | 环境前缀、设备归属、回退版本 |
| 验证改动 | [离线测试](testing.md) · [仿真导航](../simulation/simulation-navigation.md) | 隔离工作区与硬件，记录跳过项 |

## 常见故障

- 页面离线时，先看主站和传感器服务的健康状态，再按使用的链路检查 WebRTC、DDS 或 SSH。只读采集可用不能证明控制通道可用。
- 地图加载后，核对栅格和定位点云的版本、雷达时间及机身外参。遇到起点占用，将实时位姿、机身轮廓和代价地图对齐，区分静态障碍和实时观测。
- 重启或断连后重新读取机载任务状态。不要从页面草稿推断任务已停止。
- 引用现场数据时保留录包来源、版本和坐标约定。原始数据、设备清单、历史测量与本机凭据不随代码分发。
