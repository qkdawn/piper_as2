# AS2 EDU 机载采集和 FAST-LIO 回放

机载 Orin Nano 通过系统级 `as2-onboard.service` 以普通用户 `unitree` 开机待命，按任务启动采集和建图。工作目录为 `~/as2_platform`，权限 0700。Windows 使用已核对主机密钥的 `as2-edu` SSH 别名。机载 eth0 的 `as2-internal` 固定为 `192.168.123.18/24`，不接管默认路由。

## 使用

在 Windows 仓库根目录运行。机器已部署，日常不需要重新安装。

```powershell
$python = '.\.venv-webrtc\Scripts\python.exe'
$tool = 'script/deploy-as2.py'
& $python $tool status
& $python $tool pair --seconds 20
& $python $tool record --seconds 30
& $python $tool logs
```

录制结束后输出目录和消息数。回放时传目录的最后一段，下面使用这次留在机载盘上的样本。回放的秒数是超时上限。

```powershell
& $python $tool replay --bag record-b42f2e10113b --seconds 90
```

- `idle` 测系统基线，`imu` 仅收 IMU，`pair` 同收点云和 IMU，`record` 使用 Foxy rosbag2，`lio-idle` 仅初始化 FAST-LIO。计时范围 5 至 120 秒。机载端有互斥锁，避免本工具同时启用多份读端。
- 原有双流模式只读取域 0 下的 `/utlidar/cloud_livox_mid360` 和 `/utlidar/imu_livox_mid360`。IMU 订阅队列深度 256，点云 5。脚本会校验 CycloneDDS 0.10.2。录制按收到时间写入原始 CDR，定时发送 SIGINT 停止录制，检查 SQLite 和元数据计数是否一致。
- `replay` 只用独立域 74，CycloneDDS 绑定 `lo`，关闭组播，发现地址仅 127.0.0.1。Foxy 的 `ROS_LOCALHOST_ONLY=1` 会注入冲突的旧版接口选择器，故由 CycloneDDS 明确指定。程序只在本机回放两个传感器话题并检查里程计。没有运动命令接口。
- 读取原包前先检查消息类型和帧名，逐帧检查字段、线号、逐点时间及 IMU 有限值。点云设备间隔大于 150 ms 或 IMU 大于 20 ms 拒绝回放。边界上没有被 IMU 覆盖的扫描不参与，原包不变。按设备时间排序、定速重放。这项测试不验证在线时延。使用 128 线示例参数是为了压测，没有据此认定硬件型号、确认外参或标定精度。
- 机载 `logs/<标签>.json` 保留采样和汇总，`logs/<标签>.log` 保留程序输出及里程计数。原包保存在 `recordings/`，不会自动上传。录制前检查空间，运行时若系统可用内存低于 1.5 GiB 或可用磁盘低于 3 GiB，终止本次测试。没有自动清理原包的任务。

## 部署维护

### Orin 接收缓冲

本机已将 [99-as2-dds.conf](../../onboard/99-as2-dds.conf) 安装到 `/etc/sysctl.d/`，由 `systemd-sysctl` 在开机时加载。参数沿用 [AS2 现场修复记录](https://github.com/yaochenseu/unitree_dog/blob/29934eafa6d83ee510874ac9080263d627bf60e4/as2_nav/docs/b_mode_fixes_2026-12-04.md#L9-L15)。接收缓冲上限为 25 MiB，新建套接字默认值为 8 MiB，IPv4 分片重组高水位为 64 MiB。作用范围为整台 Orin，已有套接字的缓冲大小不会随默认值更新。

重装系统时单独部署这份主机配置。将文件传到 Orin 的 `~/as2_platform/`，在 Orin 上执行以下命令。日常升级建图服务不需要重复安装。

```bash
sudo install -o root -g root -m 0644 ~/as2_platform/99-as2-dds.conf /etc/sysctl.d/99-as2-dds.conf
sudo sysctl -p /etc/sysctl.d/99-as2-dds.conf
sysctl net.core.rmem_max net.core.rmem_default net.ipv4.ipfrag_high_thresh
```

新建采集进程后，比较采集前后 `/proc/net/snmp` 的 UDP `RcvbufErrors` 增量和点云时间戳间隔。2026-12-15 在 Orin Nano 8 GB 上静止验证，三次独立订阅合计 1,206 帧，约 10 Hz，接收缓冲错误增量为零。此前百兆链路导致的持续积压在重新插紧短网线后已经消失。两类问题应分开排查。

### 建图服务

```powershell
& $python $tool install
# 仅在新板没有 fast_lio 源码时
& $python $tool stage-lio
& $python $tool build-lio
```

`install` 仅更新独立命令行工具，核对允许列表中的脚本和配置的 SHA-256、语法，再切换 `current`。`rollback` 只将该指针切回上一版。依赖现有 Foxy、PCL、Eigen、rosbag2、NumPy、colcon、宇树工作区和 CycloneDDS。

工作台使用的常驻服务由 `& $python $tool install-slam` 单独更新，指向 `onboard-current`。仅在确认设备空闲后部署。运行 `& $python $tool verify-slam` 可检查固定地址、自启配置、主进程与持续心跳。现用 Orin 已移除 Docker 和旧 Zenoh 用户服务。录包与地图独立保存在 `recordings/` 和 `maps/`，更新服务不会替换这些目录。

两种安装命令均在 Orin 上用 C++17、pkg-config、PCL 1.10 和 Eigen 编译 `preview.cpp`，先试编码再切换版本。预览进程在隔离域接收 FAST-LIO 的 `/cloud_registered`，以固定原点累积体素中心。每次发送一幅无颜色的 [PCL 八叉树独立帧](https://pointclouds.org/documentation/tutorials/compression.html)，携带分辨率和坐标边界。传输清单的 `encoding` 为 `pcl-octree`，`size` 是压缩字节数，`points` 是解码后的体素数。两条链路均校验 SHA-256，浏览器直接解码。预览采用有损量化，录包和最终 PCD 不经过预览编码器。

`stage-lio` 从 Windows 上的 Git 对象导出锁定的 [Hesai FAST-LIO ROS2](https://github.com/HesaiTechnology-Spatial-Perception/FAST_LIO_Hesai/tree/2783882405484c0c852eaffc3b07b26d1fff2556) 和 [ikd-Tree](https://github.com/hku-mars/ikd-Tree/tree/e2e3f4e9d3b95a9e66b1ba83dc98d4a05ed8a3c4)，包含原始许可声明。不会覆盖现有源码。根据本机 Foxy 环境调整 tf2_ros、PCL filters、Trigger 回调和隔离回放的订阅可靠性。单线程低优先级构建，限制编译进程虚拟地址空间。首次部署先手工上传同版本源码，之后补充了自动打包命令，已在电脑上验证归档生成。

### 累计地图预览延迟

采集期间，Orin 沿用约 1.5 秒的快照生成间隔。建图服务利用已有的 45 ms 分块定时器检查快照文件是否更新，更新后立即报告清单。电脑收到新清单就唤醒后台线程，按摘要读取和校验快照，保留 2 秒一次的状态请求。采集页面仅在录制时每 150 ms 读取本机缓存，其他阶段每 1.2 秒读取一次。

测量时用快照 SHA-256 匹配生成、通知、请求与校验事件，再关联浏览器显示。2026-12-15 静止有线测试中，两轮各生成 19 张快照，页面显示数由 14 增至 19，生成至显示的中位耗时从 1.90 秒降至 0.25 秒，显示更新间隔中位数从 2.37 秒降至 1.52 秒。测试通过 SSH 转接机载 uSLAM 消息，未覆盖无线链路。该耗时从累计快照生成后开始计量，不含此前的扫描、建图和编码。

## 测量方法和限制

每隔约 0.5 s 读取 /proc/meminfo、/proc/stat、/proc/vmstat、/proc/net/snmp 和测试进程组各进程的 smaps_rollup。PSS 按比例计入共享内存，RSS 包含共享页。两个峰值独立取最大值。统计不含监测脚本自身，整机 MemAvailable 含可回收内存的估算值。CPU 百分比按六核合计，采样峰值可能漏掉短暂尖峰。编译单独每秒采一次 MemAvailable 和 SwapFree。不同项目分次运行，不能直接推断整套导航同时运行的余量。

| 项目 | 观察秒数 | 峰值 PSS / MiB | 峰值 RSS / MiB | 整机最低可用 / MiB | 整机平均 CPU |
|---|---:|---:|---:|---:|---:|
| 空闲 | 10.0 | — | — | 6259.5 | 0.3% |
| IMU | 10.0 | 40.0 | 48.2 | 6233.7 | 5.4% |
| IMU 加点云 | 20.1 | 46.3 | 54.4 | 6228.4 | 4.8% |
| 录包 | 70.5 | 45.0 | 52.5 | 6223.6 | 5.5% |
| FAST-LIO 空载 | 10.0 | 121.9 | 126.1 | 6164.3 | 3.0% |
| FAST-LIO 和回放程序，初测 | 35.0 | 201.4 | 217.6 | 6086.2 | 12.8% |
| FAST-LIO 和回放程序，可靠传输 | 35.0 | 196.4 | 212.8 | 6068.0 | 13.0% |

70 秒样本 `record-b42f2e10113b` 原始数据库 601,808,896 字节。录包期间文件缓存增加 576.4 MiB，交换空间使用为零。295 帧点云和 5894 帧 IMU 的设备时间覆盖约 29.4 s 和 29.5 s。按接收端时间计算分别约 4.23 Hz 和 84.74 Hz，设备时间约 10 Hz 和 199.79 Hz。仅收 IMU 时约 200 Hz。设备时间与接收时间不能互换。机载系统未同步时间，默认网关未连通，需单独定位双流时延来源。

有 293 帧点云被 IMU 完整覆盖。初测得到 276 条里程计，系统 UDP 接收缓冲错误计数增加 23。该计数覆盖全机，不等于点云丢帧数。后续需结合实测标定、动态轨迹、地图增长、SLAM 和 Nav2 并发压力测试评估机载长期运行。

同一录包切换为仅隔离回放使用的可靠订阅，获得 290 条有限值里程计，含初始化过程。UDP 接收缓冲错误计数仍增加 71，不能证明链路无丢包。FAST-LIO 进程单独的 PSS 峰值为 148.7 MiB，结束前五个有效样本为 144.2 至 144.6 MiB。单线程重新编译时最低可用 3463 MiB。各组均未使用交换空间。详见[脱敏采样汇总](orin-profile.json)。

目前建议保留 8 GB Orin Nano 做采集和定位开发，先解决双流时延和时间同步，再评估导航并发。模型训练和大型重建继续留给服务器。这些短时测试无法给出长时间移动建图的内存上限。

## 双流时差复测

本地代码新增 cloud 单流模式。经授权更新机载脚本后，在相同条件下依次用 imu、cloud、pair 各观察 20 秒，再与 record 录包对照。前三项仅接收，按本机单调时钟记录回调时间，报告最大到达间隔、设备时间差、累计字节数以及时间差首次达到 1 秒的时刻。发生设备时钟回退时不给出累计时间差。三个接收模式的结果在标准输出和对应日志内。此次仅本机测试，尚未部署这些改动。

旧记录中仅 IMU 为 200.01 Hz，双流只接收时 IMU 降到 85.29 Hz，点云 4.23 Hz，录包时也接近这两个值。因此写盘无法单独解释差异。单独点云也变慢时需对照上游发布节奏和链路吞吐。仅双流变慢时需比较共用订阅执行器和分离执行器。不要用固定毫秒数补偿到达时间。

## 2026-12-13 有线双地址与按节奏录制

本轮 Orin 的 eth0 经 DHCP 获得 192.168.3.4，原 192.168.123.18 不可达。电脑直连网卡临时使用 192.168.3.99 和 192.168.123.99。使用原主机密钥校验新地址，现场通过 sudo 在 Orin eth0 临时增加 192.168.123.18/24。两个现有地址均保留，重启后需重新核实。未持久化网络设置。只选 eth0 实测无 IMU，指定主控同网段地址后恢复。改动只影响本项目进程。

全帧 `record` 直接调用 `ros2 bag record`。仅在使用新版 `paced`、`body` 或对应触发模式时，需要在机载 Foxy 环境中一次性准备独立的 rosbags 依赖。部署脚本不会自动安装它。以下步骤尚未在 Orin 验证。

```bash
cd ~/as2_platform
source /opt/ros/foxy/setup.bash
source ~/cyclonedds_ws/install/local_setup.bash
source ~/unitree_ros2/cyclonedds_ws/install/local_setup.bash
python3 -m venv --system-site-packages bag-venv
bag-venv/bin/python -m pip install 'rosbags==0.9.23'
PYTHONPATH="current:$PYTHONPATH" bag-venv/bin/python -c 'import rclpy, paced; paced.type_store(True)'
```

采集由 script/deploy-as2.py 调用。原 record 保留原始全帧订阅。paced --seconds 45 持续读取 IMU，按负载接收部分完整扫描，保留 CDR 与基于单调时钟的到达时间。每次收到扫描退出点云订阅，下一次至少等 55 ms，并限制订阅建立间隔至少 200 ms。IMU 累计落后达到 80 ms 时暂缓下一帧。队列最多 256 条，独立线程用 rosbags 写入，正常关闭后检查必需话题计数。强制终止可能留下不完整录包。不能用于要求 10 Hz 全帧的场景。若另有客户端同时订阅原始点云，限流可能失效。

arm 只准备一次 120 秒录制。SSH 心跳已建立且提示 ARMED 后，连续超过 4 秒没有心跳就启动采集。断线、关闭终端等均可能触发。等待约 4 分钟未断则过期。脱离 SSH 运行，设备需持续供电。每次使用前检查直连、空间、日志和操作现场。无任何运动命令。重新连接后从返回的 logs/link-*.out 确认包名、计数和状态。

| 场景 | 点云 Hz | IMU Hz | 观测 |
|---|---:|---:|---|
| 只收 IMU | — | 200.02 | 2312 条 |
| 只收点云 | 6.43 | — | 约 12 秒累计落后 4.06 秒 |
| 原始双流 | 6.49 | 131.30 | 约 12 秒累计落后 4.01 和 3.92 秒 |
| 现场移动 120 秒 | 3.23 | 199.75 | 384 帧、23854 条，末端跨度差 −83 和 +66 ms |
| 移到独立写盘线程后静止 45 秒 | 3.45 | 199.86 | 151 帧、8882 条，两路跨度差绝对值均小于 1 ms |

移动录包有 26 个扫描间隔超过 450 ms，最大 600.115 ms。每五帧写盘后的间隔分布较长。独立写盘后的静止测试最大 300.18 ms。场景和载荷不同，尚需移动复测。没有证实主控的物理带宽上限。累计跨度差不能代替端到端延迟。

隔离回放对 paced 文件名使用单独的实验入口，检查扫描间隔上限 650 ms 并记录超过 450 ms 的次数，IMU 仍限 20 ms。原始全帧保持 150 ms。此放宽仅供分析降采样录包，不能用于判断全帧连续性。回放上限 180 秒，输出 maps 目录内的注册点云和 poses.json。所有现场数据留在设备和本地缓存中。

## 机体状态联合录制（本地开发版，尚未部署）

先用 `script/deploy-as2.py inspect-sensors` 只读检查固定 SSH 别名对应的 Orin。只列出指定 ROS 工作空间和配置目录内的候选路径及消息接口，未找到不能排除其他位置。核对配置时要确认父子帧和变换方向，FAST-LIO 的雷达与 IMU 参数不能直接当作 base_link 安装外参。

在新版本部署后，`body --seconds 20` 用于静止试录，`arm-body` 沿用原有拔线触发逻辑，固定 120 秒，SSH 中断也可能触发。两者均不控制运动。原 paced 和 arm 继续只录双流。body 在域 0 订阅以下内容。

| 话题 | 记录内容 |
| --- | --- |
| /utlidar/cloud_livox_mid360、/utlidar/imu_livox_mid360 | 必需，沿用 paced 的完整扫描选取、连续雷达 IMU 和时序统计 |
| /lf/lowstate | 必需，unitree_hg/msg/LowState，机体 IMU、四元数、电机槽位的角度和速度、tick |
| /lf/sportmodestate | 必需，unitree_go/msg/SportModeState，位置、速度、足端位置和力等原始字段 |
| /tf、/tf_static、/joint_states | 有发布且 QoS 匹配时保存，静态 TF 订阅使用 transient local |

采用本机历史实测约 20 Hz 的两路低频状态控制负载，能否支持运动标定还需实测。四个必需流任一路不足两条则报错，非空部分包留存诊断。录制时间是接收时刻，原始 CDR 不变。tick 没有假定单位，运动状态历史上存在零时间戳。足端力字段不等于已验证的接触状态，机体位置也不等于地图真值。机载 FAST-LIO 回放只发布雷达双流。

网页 DDS 和桥接录制可勾选已订阅且有样本的上述状态及对应高频话题，WebRTC 不生成原始 CDR。低层消息也带遥控器原始字段，录包留在本机。网页预览仍以雷达为主。新版服务需重新加载 Python 代码后生效。

在 Windows 端使用 `.\.venv-dds310\Scripts\python.exe -B script/body_inventory.py <录包.db3>` 检查接收频率、缺流、异常四元数、tick 变化、零时间戳、足端力非零样本以及 TF 帧对。报告不会假定两个时钟已对齐。再用 script/onboard_timing.py 对比双流基线。
