# AS2 EDU 数据采集中心

本次在 Windows 和真实 AS2 上验证。打开 [本机采集中心](http://127.0.0.1:8780/) 或从 8765 控制台侧栏进入。网页只监听本机。默认桥接运行在开发电脑，可独立停用。

- [选型、通信边界与后续坐标系](architecture.md)
- [Orin 机载部署、录包、FAST-LIO 回放和内存实测](onboard.md)
- [测试口径、性能对照和故障记录](results.md)
- [运动反馈中断实测与 DDS 控制链路设计](control-links.md)
- [125 个 ROS 图名称和 DDS 发布者清单](topics.csv)
- [转发配置及版本清单](../../deploy/zenoh/)
- [逐项测试与证据索引](evidence.json)

## 无线遥控时查看机身数据

在采集中心选择「Zenoh Bridge」，勾选「仅机身状态」后连接。此选项只用于电脑托管的无线桥，限制上游订阅为 `rt/lf/lowstate` 和 `rt/lf/sportmodestate`。需要同时采集点云时取消勾选再连接。采集中心和真机控制页各自连接、断开，控制台启动时不自动连接设备。

真机页在连接后通过本机采集中心的 `GET /lowstate` 读取同一台设备的 IMU 和前 12 个关节角度，来源显示「Zenoh 底层帧」。帧数是该次采集的计数。12/12 表示 12 个有效角度字段，不能据此推断电机健康状况。此接口仅提供当前托管无线桥的数据，来源不符、已取消订阅、离线或回放时返回空对象。

收到有效桥接数据时，控制台会暂停重复的 WebRTC 底层订阅。连续 3 秒没有新数据时，控制台隐藏陈旧读数，待控制锁定、动作空闲、运动反馈稳定后恢复 WebRTC 底层订阅。运动控制、动作保护和视频仍使用 WebRTC，桥接数据没有控制权限。

无线桥仍依赖机器狗到电脑的 DDS 路由和有效的发布端口。连接时 Windows 只检查现有路由，不自动修改网络设置。若缺少路由或设备重启后端口改变，请查阅下方无线部署步骤。

## Windows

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

### 无线网络与冷启动

1. 实测 Wi-Fi 为 192.168.1.89/24，AS2 STA 为 192.168.1.96，域 0 的发布者在 192.168.123.161。只在确认仍属于这台设备后沿用。`Get-NetAdapter -Physical`、`Get-NetIPAddress -AddressFamily IPv4` 和 `Get-NetRoute -DestinationPrefix 192.168.123.161/32` 可复核。
2. 本机现有临时 ActiveStore 主机路由经 .1.96 到 .123.161，仅针对这一个地址。重启电脑或 Wi-Fi 重新拨号后可能需要重建。启动脚本只检查，**不会自动提权**。经操作者批准后，才可用 `.\script\as2-wifi-route.ps1 -Source 192.168.1.89 -Robot 192.168.1.96` 单独添加，追加 `-Remove` 撤销。两者会请求本机管理员权限，均不修改机器人、默认路由或防火墙。
3. 机器人重启、进程变化或首次搭建时，旧的单播端口可能失效。若缺少话题，先停采集，临时接回直连网线，确认 `ssh as2-edu` 可通过已核验的公钥访问 Jetson，必要时用现有 `script/as2-ssh.ps1` 准备直连地址。`.\script\start-as2-sensors.ps1 -Mode idle -RefreshPeers` 通过 SSH 执行只读 `inspect-as2-ros.sh`，验证关键发布者后更新本地 `.cache/sensors/jetson-current.txt`。断开 idle 服务、拔线，重启 bridge。这个封装尚未在拔线后重新接线复测，原始调查脚本已在机载机执行。不要把密码或私钥写入项目。
4. 当前无线 DDS 方案需要当次启动的发现信息。路由只验证了 .123.161 的 RTPS 数据，不能据此认定 .123.18 的 SSH 可以经 Wi-Fi 访问。仅用 WLAN 组播、只指定标准发现端口均不足以完整发现。机载网卡状况见选型报告。

### Linux 服务器、Jetson 和多机器人

Linux x86_64 在同一受信网络、可达机器人且已有发现数据时，用相同两个 setup 脚本。启动命令举例，替换实际网卡地址与 trace 路径。

```bash
python3 script/setup-dds.py
.venv-dds310/bin/python script/setup-zenoh.py
.venv-dds310/bin/python script/as2-sensors.py --wifi 192.168.1.89 --trace .cache/sensors/jetson-current.txt --bridge 127.0.0.1 --manage-relay --start bridge
```

Jetson 仅为迁移方案，未安装任何程序。先在开发机准备 ARM64 离线依赖与校验清单。官方有 [ARM64 桥归档](https://github.com/eclipse-zenoh/zenoh-plugin-dds/releases/tag/1.10.2)，仍须在目标机验证 glibc 与二进制。核对 [CycloneDDS Python 0.10.2](https://pypi.org/project/cyclonedds/0.10.2/#files) 发现没有 cp310 Linux aarch64 wheel，须将对应版本 C 库和 Python 包编译到**独立用户前缀**，指定 CYCLONEDDS_HOME 与独立库搜索路径，避免加载 Foxy 的旧动态库。先验证其他固定依赖的 ARM64 可用性。不要替换系统 RMW。使用 `--wired 192.168.123.18` 走 eth0 采集，不带 --wifi。`--archive` 支持离线校验本机架构压缩包。手动验证通过后才考虑 [systemd 用户服务模板](../../deploy/zenoh/as2-sensors.service)，需单独批准安装，未启用自启动。

跨主机需先具备真实 IP 连通性。建议专用无线接口或随狗供电的以太网无线网桥，保留 eth0 的内部网段，供电、驱动、隔离和路由均待实测。保持桥在回环监听，可在已授权且可达的 SSH 上使用本地端口转发，例如 `ssh -N -L 127.0.0.1:17447:127.0.0.1:7447 as2-edu`，在客户端指定 `--bridge 127.0.0.1 --bridge-port 17447 --namespace as2 --start bridge`。仅有线 SSH 已验证。多机为每台机器人配置独立 scope、客户端 namespace、端口和 ACL，隔离域也要独立。不要直接对公网监听或允许通配写入。

### 录制、完整性、回放与回滚

在浏览器先订阅，再勾选正在接收的 ROS 标准话题，点开始和停止录制。后台保存收到的原始 CDR，浏览器改变颜色或点数不改录制。上游主动暂停、网络缺帧或本机队列丢弃仍会影响完整性。单段有效载荷至多 1 GiB，按可用空间动态缩小，磁盘另留 1 GiB 及索引余量。生产采集应先规划空间。独立数据集保存在 `sensor-recordings`，仅本机可见。

```powershell
$bag = (Get-ChildItem sensor-recordings -Directory | Sort-Object Name -Descending | Select-Object -First 1).FullName
.\.venv-dds310\Scripts\python.exe script/check-as2-bag.py $bag
```

校验 SQLite、条数、反序列化、点云行宽和 CDR 汇总哈希。消息 header 时间原样保留，bag 时间为本机接收 Unix 纳秒。验证不了未到达的帧。输出为 rosbag2 SQLite3 和 metadata 版本 8，已用 rosbags 回读，未在目标 Foxy CLI 验证元数据兼容性。后续可在**断开机器人网络的独立环境**使用支持该格式的 `ros2 bag info <目录>` 和 `ros2 bag play <目录>`，仅回放已检查的传感器 bag。不要在真机域回放。网页提供[本地回放](http://127.0.0.1:8780/?replay=latest)，从已完成的本机 SQLite3 录包中按接收时间展示雷达点云和雷达 IMU。支持暂停、拖动进度、切换录包和倍速播放。网页只读，不向 DDS 发布消息。为控制内存，单个数据库最多 64 MiB，最多 20,000 条雷达消息。上传仍为预留入口。

回滚时停止采集服务与独立桥，按需撤销临时主机路由。程序仅依赖项目内的 `.cache/zenoh`、`.cache/sdk2py`、`.cache/sensors/assets` 和 `.venv-dds310`。卸载可移走这些独立目录。保留采集数据、发现记录、个人 SSH 文件与原 WebRTC 环境。

### 故障速查

| 现象 | 检查 |
|---|---|
| 7447 占用或网页连接中 | 核对 `Get-NetTCPConnection -LocalPort 7447` 和 `.cache/sensors/managed-bridge.log`。只停止自己启动的实例。外部桥用 -Bridge 指定 |
| 本机桥在线没有点云 | 先看 `.cache/sensors/relay.json` 的 time、copies、write_errors 和发布者。检查物理 WLAN、/32 路由以及 Peer 是否过期。不要关闭防火墙 |
| 话题可见无消息 | 区分图中订阅、发布者、实际帧数。外部桥仅可确认订阅键和收包，无法凭空知道 DDS 发布节点 |
| 画面停顿、间隔变大 | 先减少全速订阅。查看积压、主动暂停、队列溢出和中断。WebGL 不可用时检查浏览器图形支持 |
| 仅 WebRTC 无视频 | 确保未被其他会话占用，核对本地设备 IP 和 .env。视频需单独勾选。连接超时可断开重试 |
| 录制拒绝启动 | 核对剩余空间与已勾选标准话题。避免在接收速率很高时同时做大规模构建 |

### AS2 姿态数字孪生

右侧三维视图使用 [Unitree 官方 AS2 描述文件](https://github.com/unitreerobotics/unitree_ros/tree/42af0795621533717003885bdcbe1c88266a1ce4/robots/as2_description)。项目内的 `web/sensors/ui/as2/` 包含索引化网格、关节树和原始 BSD 3-Clause 许可证。原模型以米为单位，网页为区分连杆使用分色材质。可用 `.venv-dds310/Scripts/python.exe script/build-as2-twin.py` 重建，用 Node 24 执行 `node --test tests/as2-twin.test.mjs` 检查装配与取景。

模型按同版本 MJCF 的 jointpos 顺序将 LowState 前 12 路 motor_state.q 映射到右前、左前、右后、左后，每腿依次为髋、大腿、小腿。角度以弧度表示。优先用 LowState 自带的 wxyz 四元数，缺失时使用有效的 SportModeState 姿态。实时页面沿用约 350 ms 的查询周期。缺少完整有效角度时隐藏腿部，缺少有效姿态时提示朝向未知，两者都不可用时隐藏模型。显示用地面以最低足端估算，模型以机身为中心，不表示全局位置、实际地形或接触力。

回放只读取所选录包。工作台的数字孪生和感知采集页的主画面放大后可以按 Esc 收起。启用关节点后悬停可查看关节名与角度。所有交互仅作用于本机画面。
