# AS2 EDU 机载采集和 FAST-LIO 回放

2026-12-13 在机载 Orin Nano 上部署。Windows 使用已核对主机密钥的 `as2-edu` SSH 别名。机载端使用普通用户目录 `~/as2_platform`，权限 0700。没有开机启动项。原厂服务、默认路由、系统时钟和 ROS 登录环境保持原状。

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
- 真机接收只读取域 0 下的 `/utlidar/cloud_livox_mid360` 和 `/utlidar/imu_livox_mid360`。IMU 订阅队列深度 256，点云 5。脚本会校验 CycloneDDS 0.10.2。录制按收到时间写入原始 CDR，定时发送 SIGINT 停止录制，检查 SQLite 和元数据计数是否一致。
- `replay` 只用独立域 74，CycloneDDS 绑定 `lo`，关闭组播，发现地址仅 127.0.0.1。Foxy 的 `ROS_LOCALHOST_ONLY=1` 会注入冲突的旧版接口选择器，故由 CycloneDDS 明确指定。程序只在本机回放两个传感器话题并检查里程计。没有运动命令接口。
- 读取原包前先检查消息类型和帧名，逐帧检查字段、线号、逐点时间及 IMU 有限值。点云设备间隔大于 150 ms 或 IMU 大于 20 ms 拒绝回放。边界上没有被 IMU 覆盖的扫描不参与，原包不变。按设备时间排序、定速重放。这项测试不验证在线时延。使用 128 线示例参数是为了压测，没有据此认定硬件型号、确认外参或标定精度。
- 机载 `logs/<标签>.json` 保留采样和汇总，`logs/<标签>.log` 保留程序输出及里程计数。原包保存在 `recordings/`，不会自动上传。录制前检查空间，运行时若系统可用内存低于 1.5 GiB 或可用磁盘低于 3 GiB，终止本次测试。没有自动清理原包的任务。

## 部署维护

```powershell
& $python $tool install
# 仅在新板没有 fast_lio 源码时
& $python $tool stage-lio
& $python $tool build-lio
```

`install` 仅上传允许列表中的脚本和配置，核对 SHA-256、语法，再切换 `current`。脚本更新重复执行 `install`，`rollback` 将脚本指针切回上一版。回滚不改变第三方构建产物、录包或系统。依赖现有 Foxy、PCL、Eigen、rosbag2、NumPy、colcon、宇树工作区和 CycloneDDS。Docker 服务在运行，普通用户无套接字权限，本次没有启用容器或授予额外权限。

`stage-lio` 从 Windows 上的 Git 对象导出锁定的 [Hesai FAST-LIO ROS2](https://github.com/HesaiTechnology-Spatial-Perception/FAST_LIO_Hesai/tree/2783882405484c0c852eaffc3b07b26d1fff2556) 和 [ikd-Tree](https://github.com/hku-mars/ikd-Tree/tree/e2e3f4e9d3b95a9e66b1ba83dc98d4a05ed8a3c4)，包含原始许可声明。不会覆盖现有源码。根据本机 Foxy 环境调整 tf2_ros、PCL filters、Trigger 回调和隔离回放的订阅可靠性。单线程低优先级构建，限制编译进程虚拟地址空间。首次部署先手工上传同版本源码，之后补充了自动打包命令，已在电脑上验证归档生成。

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
