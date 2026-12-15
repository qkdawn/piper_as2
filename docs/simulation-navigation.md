# AS2 本地仿真导航

在仓库根目录运行 `.\script\start-as2.ps1`，打开「导航巡检」并切换到「仿真」，选择[室内实验场](http://127.0.0.1:8765/simulation#nav)。这里使用本机 ROS 2 Lyrical 和 MuJoCo，打开页面不会连接设备。没有缓存地图时，首次启动会先自动建图。自动扫描期间点「停止」或按空格会结束本次仿真。现场栅格使用独立的本地平面预演，不能直接加载到室内实验场。

## 单点导航和多点巡检

1. **单点导航**可选择东侧工位 (5, 0) m，朝向 90°，也可以在二维地图空闲处点选目标，按住拖动设置朝向。点「预览路径」检查后再点「开始导航」。
2. **多点巡检**可点「双站示例」，或在地图上依次点选 2–16 站。单击时朝向显示「随路」，预览后显示按入站路径算出的角度。按住拖动可固定该站朝向，向右拖动表示明确指定 0°。列表支持上移、下移、删除和清空。修改后点「预览路径」，确认顺序、朝向和整条可行路径后点「开始巡检」。
3. 巡检期间高亮当前站，显示已完成站数和当前段的规划路径。到站后等待 250 毫秒再前往下一站。点「人工接管」会先请求暂停，收到新的静止状态后才可移动。点「返回任务」核对剩余站点，确认后从当前位置重新规划。点「取消」结束当前任务，编辑列表仍可复用。
4. 执行页面通过状态轮询维持控制心跳。超过 1.2 秒未收到心跳时仿真暂停，其他页面仅查看状态不会延续任务。刷新页面后可检查已完成站数再继续。点「结束仿真」退出本次 ROS 实例。

## 查看地图和实录

本地有同一张地图的实录时，点击「实录回放」播放定位和绕障。含建图段的实录可在进度条左边选「扫描建图」，随后自动切换到定位导航。底部行程和仿真时钟在定位阶段重新计数。回放无需启动 ROS。

- 点击「3D」查看实验场，拖动旋转，滚轮缩放，双击复位。切回「2D」可看定位、全局路径、MPPI 预测轨迹和已走轨迹。「图层」可单独切换激光、全局和局部代价地图。紫色定位圈半径取 AMCL 两个位置轴中较大的标准差的两倍。
- 导航中可以暂停，继续时会重新规划。用地图工具栏的方箱在前方空地放置临时障碍，观察激光和路径变化。每次可放一个，过近会被拒绝。无可用路线或控制器中断时会停止跟踪。
- 点击「结束仿真」退出 ROS 实例。待机时点「重新建图」可让仿真底盘巡回建图，随后切换到 AMCL 并等待新目标。重新建图会更新本地地图，旧地图的实录不会叠加到新地图上。重新生成完整实录请使用下方 `--demo --rebuild`，完成后重启控制台。

## 实际数据链路

1. `arena.py` 创建 10 × 6 m 的室内 MuJoCo 场景。物理步长为 5 ms，每 100 ms 仿真时间用 [mj_multiRay](https://mujoco.readthedocs.io/en/stable/APIreference/APIfunctions.html#mj-multiray) 采集 180 束距离。速度计和陀螺积分得到里程计，ROS 2 发布扫描、里程计、IMU、TF 和仿真时钟。
2. 底盘按五个预设点巡回。SLAM Toolbox 用扫描匹配生成 5 cm 栅格，保存 PGM 和 YAML。当前实验关闭回环检测，未实现自主探索。墙体坐标只用于仿真器和三维显示。
3. 停止建图节点，重新创建原点处的仿真底盘。Map Server 读取地图，AMCL 从原点附近开始定位。二维显示使用 map → odom → base_footprint，三维机身使用 MuJoCo 真值，二者会有小幅差异。
4. 单点预览调用 `ComputePathToPose`。巡检由 [patrol.py](../ros2_ws/src/as2_localization/as2_localization/patrol.py) 将起点和顺序站点写成有向 GeoJSON 路线图，调用 [Route Server](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_route/src/route_server.cpp) 的 `SetRouteGraph` 和 `ComputeRoute`。起点编号为 0。使用 Smac State Lattice 的 `ComputePathThroughPoses` 检查剩余路径的可达性。当前站序由操作者指定，没有导入固定矿区路网或自动优化站序。
5. 单点执行使用 BT Navigator 的 `NavigateToPose`。多点执行由 [Waypoint Follower](https://github.com/ros-navigation/navigation2/blob/1.5.2/nav2_waypoint_follower/src/waypoint_follower.cpp) 按路线逐站调用同一导航行为树，停站任务为 `WaitAtWaypoint`。暂停时先取消当前站导航，等待巡检动作收尾后才允许再次执行。此时日志可能显示停站失败码 603，网页保留已经完成的站点。恢复时通过 `goal_index` 跳过它们。
6. 行为树按 1 Hz 重规划，Smac 使用随包提供的全向运动基元。MPPI 全向控制器输出 `/cmd_vel_nav`，Velocity Smoother 输出 `/cmd_vel_smoothed`，Collision Monitor 监听激光并输出 `/cmd_vel`。自动导航只使用最后一级速度。任务成功且底盘停稳后显示到达。手动遥操作保留独立的平面仿真控制。

## 机身参数与前向巡航

[宇树 As2 EDU 规格表](https://www.unitree.com/cn/As2/)给出的站立长宽高为 720 × 378 × 457 mm，含电池约 20 kg，运动速度范围为 0–3.7 m/s。平面仿真按站立外形建立矩形碰撞体。地图上白框表示机身，外圈表示半对角线再加 8 cm 规划余量。碰撞监控半径再增加 7 cm。两项余量均为仿真配置。

巡检速度与[设备的 Move 和 SpeedLevel 接口](https://github.com/unitreerobotics/unitree_sdk2_python/blob/814556d15970dd2ecf1c9984e845ca02ab07e206/unitree_sdk2py/as2/sport/sport_client.py)分别管理。厂家规格、室内仿真设定见 [as2.py](../ros2_ws/src/as2_localization/as2_localization/as2.py)。当前 Nav2 前进上限为 0.50 m/s、转向上限为 1.40 rad/s。MPPI 使用前向偏好，正常巡航时关闭横移采样。激光检测到近距离前方障碍，或进入距目标约 41 cm 的停靠区时，允许最多 0.25 m/s 的横移。退出区间额外保留 12 cm，减少反复切换。速度平滑和碰撞监控始终位于控制器下游。可在反馈面板查看机身坐标系的前向、横向速度和当前模式。

自动朝向使用每段 Smac 路径最后约一个机身外接半径的行进方向，忽略原地旋转。修改站序、恢复或放置临时障碍触发重新预览时，重新计算剩余自动站点的朝向，保留手动指定的角度。

厂家发布的[关节模型](https://github.com/unitreerobotics/unitree_ros/blob/42af0795621533717003885bdcbe1c88266a1ce4/robots/as2_description/as2.xml)用于独立物理实验，其连杆质量之和为 17.64 kg。导航使用含电池整机规格，三维 AS2 根据底盘速度和逆运动学计算 12 个关节角。这里不能验证四足步态、平衡、台阶通过性或真机导航精度。

## 复现和验收

依赖 Windows、[D 盘 WSL2 发行版 AS2-ROS2](ros2-offline.md)、已有 Windows Python 环境和 Node.js。工作台和[双站巡检检查](ros2-offline.md#lyrical-双站巡检)共用 Cyclone DDS 回环通信域 75，禁用组播。无需机器人账号、AES、SSH 或外部 ROS 主机。网页只监听本机，仿真一次限一个实例。先关闭运行中的仿真再构建或生成实录。

```powershell
# 新工作区首次准备，已有缓存可跳过下载
wsl.exe -d AS2-ROS2 --exec python3 ros2_ws/prepare.py --lyrical --fetch
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh --lyrical check

# 重新建图并从原点绕障到东侧工位
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh --lyrical mission --demo --rebuild > $null
if ($LASTEXITCODE -ne 0) { throw '仿真未通过' }
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh --lyrical check-patrol
```

只传 `--demo` 可复用相同场景的已存地图，生成仅含导航段的实录。运行日志和派生文件在 `.cache/ros-lab/lyrical/runtime/arena/`。`survey.json` 记录建图里程和地图版本，`demo.json` 含分阶段帧、代价图及真值。实录不随 Git 提交。WSL 停止后依赖和地图均保留。

浏览器验收在另一个 PowerShell 窗口进行。要求本机 Chrome 和处于待机的工作台。可用 `CHROME_PATH` 指定浏览器路径。去掉 `--run` 只测回放和界面。

```powershell
.\.venv-sim\Scripts\python.exe -B -X utf8 -m unittest discover -s tests/sim
.\.venv-webrtc\Scripts\python.exe -B -X utf8 -m unittest discover -s tests -p test_navigation_console.py
node tests/browser-navigation.cjs --run
```

浏览器验收检查预览时静止、两张代价地图已收到、单点绕障行程超过 5.2 m、刷新网页后暂停、续巡保留站点进度、两次任务的终点误差小于 30 cm 且无碰撞接触。重跑时 AMCL 采样和进程调度会使结果略有变化。
