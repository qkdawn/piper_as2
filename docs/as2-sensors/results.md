# AS2 EDU 实测记录

测试日期为 2026-12-12（Windows 当地时间）。[脱敏计数与日志摘要](evidence.json) 和 [话题清单](topics.csv) 随项目提供。下述原始报告位于本机 `D:\EmbodiedAI\piper_as2\.cache\sensors`，不提交设备原始日志、密钥或现场图像。除特别注明外，频率为接收端相邻帧数除以首末到达间隔，不是厂商标称发布率。

## 结论

单机开发可用 CycloneDDS 直收。多消费者、后续实验室服务器接入建议保留单向 Zenoh 分发。两者共享机械狗至 Windows 的无线 DDS 段。桥能隔离订阅者，增加本机开销，不能解决上游带宽或设备时间问题。当前默认展示桥接模式，以便直接查看经官方桥转发的真机数据。没有实测 Jetson 发往服务器的无线 Zenoh，也没有完成连续无缺口建图数据验收。

## 同组合对照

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

## 真机观测和故障

- 有线 192.168.123.99 组播、单播均曾收到点云。`benchmark.json` 是加 /32 前的有线对照。当时机身数据异常，不能由此诊断硬件。`wired-normal.json` 为之后绑定有线网卡的约 18 秒复测，当时 /32 已存在，路径可能混合，CSV 的“有线绑定Hz”特指此次复测，不作为纯有线结论。用户已拔线，没有补跑有线 5 分钟。
- `wifi-5min.json` 为第一次全量候选订阅，326.062 秒，324 次检查均无有线链路。`nic-start.json`、`nic-end.json`、`route.json`、`wire-proof.txt` 提供接口、路由和 WLAN 上的 RTPS 抓包统计。89 个有发布者的 DDS 名称中只对白名单发起订阅。全频 sportmodestate 和 lowstate 收到 160896、236787 帧，约 494.48、727.74 Hz。高频消息全数计数，UI 字段抽样解码。此时点云只有 1.751 Hz，最长间隔 4.654 秒，设备时间仅前进 59.2 秒。不能把这些数据当作低延迟实时流。
- `wifi-normal.json` 精简到默认组后约 70 秒内点云 4.68 Hz，但时基仍积压。`wifi-fast.json` 仅改 BEST_EFFORT 后约 44 秒内雷达时基仍落后约 22 秒。`wifi-paced.json` 是中止的早期试验，点云停更。当前默认按发布端可靠性匹配，当同一流的接收时间与设备时间之差相对最小值增长超过 280 ms，暂退点云 reader 850 ms 后重入，其他话题不主动停订。`wifi-live.json` 记录 316 秒验证。此方法会丢掉部分原始扫描，录制也只能保存实际收到的帧。无线高带宽原始全帧建议后续在采集端本地存储。
- 官方 ROS 2 桥试验见 `ros2dds-relay.json`、`ros2dds-probe.json`、`ros2dds-startup.log`。通用桥首次配置误用无 scope 正则，日志显示精确键带 as2 前缀，已改成带锚点的完整白名单。`dds-initial.log`、`dds-probe.json` 记录六路成功和运动状态建路由失败。`expanded-relay.json`、`dds-expanded.json` 记录修复后的高频短测。约 23 秒内收到 11185 帧 sportmodestate、23975 帧 lowstate，后者在并发探针首次解码出现 18 次错误。最终串行路径的默认低频组结果见上表，高频组未完成同样长测。
- `bridge-316.json` 是单列的故障组。状态文件替换遇到 Windows 文件锁，转发进程退出。状态文件已改为写失败只跳过当次更新。人工重启桥后 Zenoh 客户端和网页均自动重连，点云最长间隔 43.485 秒。没有人为中断路由器，不能将这个数当作 Wi-Fi 重连时间，也不能声称桥进程自身能无人值守恢复。
- `rtc-meta.json` 的视频轨取到 124 帧 1280×720，本机 JPEG 预览约 7.16 Hz，保留 PTS 和 time_base，不等于原始相机帧率。首次并发连接曾超时，单独复测成功。老版本校验器把带 width 的视频误判为空点云，已改为检查 valid_points。没有保存相机图像。深度、标定和相机时钟未验证。
- `web-zen.png` 是浏览器实测截图。切换原始点和强度着色时显示 58,692 / 58,692 点。电池取消订阅后显示空值，重新订阅恢复。网页断开时清除图形和读数，关闭托管桥。固定轨迹、角度和模拟电量均未用于填补传感器。
- 首次短录制落盘 460 条、队列丢弃 114 条。将写入器提前导入，改为条数和容量双重限制，复测目录 `sensor-recordings/as2-20261212T140421-856784Z`，约 3.7 秒、16.30 MiB，点云 11 帧、雷达 IMU 679 帧，录制队列丢弃 0。SQLite 检查、元数据数量、原始 CDR 解码与哈希见 `bag-check.json`。两者 frame_id 同为 hesai_lidar，设备时间重叠 2705.285 到 2707.500 秒左右。重叠不能证明外参、硬同步或运动去畸变。
- `jetson-current.txt` 为本次 SSH 调查，125 个 ROS 图名称中有订阅者专用、服务、命令和诊断节点。未发现 /tf、/tf_static、/odom、/imu、/joint_states、/scan、/map、/pointcloud 独立流。部分 /uslam、/lio_sam_ros2 和 /utlidar/robot_pose 只有订阅端。lidar_state、secondary_imu、secondary_bmsstate、lowstate_raw、frontvideostream 等有 DDS 发布端但本轮没有帧。voxel_map_compressed 有发布端，未确认兼容 IDL，不读取。没有把曾发现的 API、日志或控制话题放进转发白名单。

## 可复现实验

在项目根目录运行。隔离基准前先关闭独立的 Web 和桥服务。长测保持同一设备、同一上游组合，记录其余负载。套件只接收白名单数据，不创建运动服务。使用新的报告名保存结果，避免覆盖既有记录。

```powershell
$py = '.\.venv-dds310\Scripts\python.exe'
& $py script/benchmarks/bench-as2-suite.py --source wifi --ip 192.168.1.89 --require-down "以太网 2"
& $py script/benchmarks/bench-as2-suite.py --source bridge --ip 192.168.1.89 --require-down "以太网 2"
& $py script/benchmarks/bench-as2-suite.py --source wired --ip 192.168.123.99
& $py script/benchmarks/bench-as2-suite.py --source rtc --ip 192.168.1.89 --profiles normal
& $py script/benchmarks/bench-as2-suite.py --source bridge --ip 192.168.1.89 --profiles normal --restart-local-bridge
& $py script/benchmarks/bench-as2-suite.py --source bridge --ip 192.168.1.89 --profiles normal --seconds 1800
```

套件默认每组 310 秒，按顺序运行 cloud、imu、pair、motion、high，结果在 `.cache/sensors/suite-*`。可用 --profiles normal 指定页面同款组合。--restart-local-bridge 只中断套件自行启动的子进程，不动实际网络。以下页面测试需单独启动采集中心并保持前台页面不切换来源。

```powershell
npm install --prefix .cache/ui-test --ignore-scripts --no-audit --no-fund playwright-core@1.66.0
node script/benchmarks/bench-as2-page.cjs 310
```

需要本机 Chrome，其他安装路径通过 CHROME_PATH 提供。只有显式附加 --short-record 才会尝试约 3.5 秒录制。长时录制未执行。完整各场景 5 分钟矩阵、30 分钟稳定性、实体 Wi-Fi 中断、有线重测和 Linux/Jetson 迁移尚未完成，以上命令供后续复现。自动化套件的每个分支未逐一跑完。
## 自动化回归与运行检查

- 独立 DDS 3.10 环境执行 `python -m unittest discover -s tests -p test_as2_sensors.py`，7 项通过，包括精确 ACL、域隔离、CDR 往返、陈旧数据清理、ROS 标准消息和真机归档样本。
- 原 WebRTC 环境执行 `python -m unittest discover -s tests`，43 项中 42 项通过，1 项因独立 DDS 环境要求跳过。回归中的控制请求仅在本地测试替身运行，没有发送给真机。
- `node --test tests/dashboard.test.js` 4 项通过。新增 Python 文件通过编译检查与 Ruff F 检查，页面模块通过 Node 语法检查。
- Windows 已实际运行独立环境安装检查、SHA-256 校验安装、启动预检、托管桥启动、浏览器订阅切换、断开再连接、脚本停止和重新启动。8765 侧栏可达 8780。状态文件被读锁占用时，新版转发程序会跳过该次状态写入，下一秒继续，故障日志在 `.cache/sensors/managed-bridge.log`。
- 执行 `script/as2-inventory.py --out docs/as2-sensors/topics.csv` 可从本地调查日志重新合并 ROS 图、发布者和无线统计。新测试先通过 --trace、--wired、--wifi、--bridge 指定新的输入，避免混用不同启动周期的记录。

## 扩容后浏览器复测

Windows 本机托管桥，Chrome 开启 Three.js，执行 `node script/benchmarks/bench-as2-page.cjs 310`，日志 `.cache/sensors/page-1797085189354.json`。首末采样相距 309.742 秒，306 次页面检查均处于接收中，无页面异常、接收队列溢出或七路数据解码错误。首末累计数之差为点云 794 帧、雷达 IMU 61,720 帧、低频关节 6,196 帧、运动状态 6,181 帧。点云最长间隔 3.368 秒，雷达 IMU 最长 0.610 秒。这是浏览器场景的独立实测，不能排除日后更高负载产生溢出。

采样时 278 次显示新鲜点云，28 次等待有效点云。其后增加短暂停顿标记，在同一话题仍订阅且其他数据仍活跃时，最多保留 3 秒灰显的已绘制帧并明确标注非实时。单独在浏览器中验证了“上一帧非实时”提示、取消订阅后立即清空和重新勾选后恢复 61,074 点。未将这次短复核计入前述 310 秒数据。
