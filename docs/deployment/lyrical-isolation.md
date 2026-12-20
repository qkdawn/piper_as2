# AS2 机载 ROS 域隔离

本次上线 nav-b5a5db30c1d2ecf2，前一版 nav-f5d7203029fc03a6。设备时间与工作站不同，以下时间均取机载日志。

## 故障与对照

机载 logs/dds-check/fa 中，Foxy 接收端跟踪到 ros_discovery_info 的 rmw_dds_common/msg/ParticipantEntitiesInfo。Foxy 的 Gid 是 24 字节，Lyrical 为 16 字节。两个 Foxy 空节点没有告警，同域加入 Lyrical 空节点即可复现 invalid data size 和 string data is not null-terminated。对照实验只分离发现信息话题后，告警消失。同版本相互可见。测试库仅用于诊断，生产未替换 RMW。

按上述两种错误的日志行计数，不能换算成传感器丢帧数。此前约 45 秒 logs/ekf-audit 的 enabled40-source、enabled40-lio、streams40、verified40 分别有 30、38、32、0 行。切换时 17:50:58 两个旧建图进程 1705、2045 各 6 行。新服务于 17:50:59 至 17:51:14 启动，至 17:54:31 四项服务均 0 行。

## 运行边界

- 原厂 Foxy 保持域 0。导航、建图适配器和桥的 Lyrical 端使用回环域 94。建图采集域 193，预览和回放域 195。通过 /proc 的 environ 和 maps 核实运行域及 RMW 路径。勿在原厂域直接启动 Lyrical 命令行工具。
- nav_boundary.py 通过本地 socketpair 连接两个独立进程。工作台转发 /uslam/client_command 和 /uslam/server_log 字符串。导航加载时原任务门控在 Lyrical 内处理速度，Foxy 端封装原厂请求并返回停止结果。不转发发现信息、传感器、TF 或原始速度话题。
- 机载沿用原有 Lyrical 前缀和 EKF 覆盖。先安装同级 lyrical-env.sh，按 onboard/mapping/fastlio/build-lyrical-lio.sh 构建，再按 [建图部署说明](../../onboard/experiments/lyrical_rtab/README.md)准备适配器。RTAB-Map 原生 worker 不使用 DDS。导航使用原有发布脚本和 jt128_udp 配置。激活后将 as2-domain-bridge.service 安装到用户单元目录并 enable --now。两个建图服务分别使用 90-as2-lyrical.conf 覆盖并重启。仅在无任务时切换。

## 静态验收

机载 ~/as2_platform/logs/dds-check 下保留测试脚本和日志。仅在无任务时进行，测试地图及建图输出均与生产目录分离。

- accepted.log 和 accepted/ 记录 60 秒真机测试。sensor_clock、fastlio_mapping、as2_ekf、nav_sensors、nav_reference、nav_localization、nav_perception、map_server、planner_server、controller_server、behavior_server、bt_navigator、velocity_smoother、collision_monitor、lifecycle_manager 各 0 行反序列化告警。592 帧雷达，589 对同时间戳里程计和机身点云。唯一 /odom 发布者。map 和 odom 均能变换至 base_footprint，定位成功，七个生命周期节点 active。测试显式禁用底盘驱动，外层状态保留 localizing。未发目标或运动指令。
- 含启动阶段，观察端 IMU 198.83 Hz、EKF 9.93 Hz、扫描 9.98 Hz，最大时间戳间隔分别为 200、300、200 ms。第二轮 steady_stack 运行 48 秒，独立观察端 steady.log 预热 15 秒后记录 30 秒，IMU 5995 条约 199.83 Hz，点云、里程计、扫描均约 10 Hz，最大间隔约 100.06 ms。未证明启动时所有订阅均无漏收。Nav2 另有重复行为树 ID 提示及测试 SIGINT 退出日志，未验收任务执行。
- factory.log 和 private.log 同时观察 70 秒，两端分别收到 141 条 AS2NAV、一条 AS2MAP、一条 AS2SUR。三种状态查询各跨域一次。两端均 0 行反序列化告警。
- maptest.log 及 lyrical-rtab/lab/logs 下 000000000004 预览均 0 行。18 秒采集窗口内 168 帧、3379 条 IMU、165 对里程计和点云，单节点 2685 点，生成 memory.db、fastlio.pcd 和 grid.bin。未验证动态闭环、补采或底盘动作。

## 后续行为树修复

后续发布 nav-eb40648054ca2cb8 仅更新两个 XML。原来的 navigate.xml 和 navigate-free.xml 沿用了上游 NavigateToPoseWReplanningAndRecovery，导致 Nav2 跳过同 ID 的自带文件。生成器现在同时设置主入口和树 ID。机载 15 个上游文件和两个项目文件共 17 个唯一 ID。logs/dds-check/btstandard 与 btfree 的 bt_navigator.log 分别确认创建 AS2NavigateGridBased 和 AS2NavigateFreeHeading。自由朝向测试仅在隔离域临时选择该树为默认入口，未发送目标。

在无任务且当前版本和最新快照仍对应本次行为树发布时，可在 ~/as2_platform 执行 `bash nav-eb40648054ca2cb8/activate-navigation.sh --rollback` 仅撤回行为树更新，保留域隔离。该操作不会自动恢复更早的回退指针。下方整套回退步骤仅适用于域隔离首次发布时的快照，后续发布后不可直接套用。

## 本次回退

先确认无导航和建图任务，备份新增地图及版本。仅适用于上述当前版本且上一次激活快照未被替换的设备。保留 jt128_udp 配置。旧服务读取原有版本目录。

```bash
set -e
cd ~/as2_platform
test "$(readlink navigation-current)" = nav-b5a5db30c1d2ecf2
test "$(readlink navigation-previous)" = nav-f5d7203029fc03a6
systemctl --user disable --now as2-domain-bridge
f=90-as2-lyrical.conf
sudo mv /etc/systemd/system/as2-onboard.service.d/$f logs/dds-check/system-rollback.conf
mv ~/.config/systemd/user/as2-rtab-capture.service.d/$f logs/dds-check/user-rollback.conf
sudo systemctl daemon-reload
systemctl --user daemon-reload
bash nav-b5a5db30c1d2ecf2/activate-navigation.sh --rollback
sudo systemctl restart as2-onboard
systemctl --user restart as2-rtab-capture
systemctl --user is-active as2-navigation as2-rtab-capture
systemctl is-active as2-onboard
```
