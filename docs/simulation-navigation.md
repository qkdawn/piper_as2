# AS2 本地仿真导航

从平台「仿真实验」进入[自主导航](http://127.0.0.1:8765/simulation#nav)。若只需要独立页面，可在仓库根目录用 PowerShell 运行下方命令并打开 [127.0.0.1:8766](http://127.0.0.1:8766/)。只需使用其中一个服务。打开页面不会登记终端。执行任务的页面通过状态轮询维持仿真运行，断线后暂停。其他页面仅查看状态不会延续任务。

```powershell
.\.venv-webrtc\Scripts\python.exe -B -X utf8 web/navigation.py
```

## 看一次完整流程

打开页面默认显示已保存的地图。点击「实录回放」播放定位和绕障，进度条左边选「扫描建图」可从最初的扫描开始，随后自动切换到定位导航。时间轴是两段实录的拼接，底部行程和仿真时钟在定位阶段重新计数。画面标有「回放」时，浏览器不启动 ROS。

- 点击「3D 场景」查看实验场全貌，拖动旋转，滚轮缩放，双击复位。切回「2D 地图」可看定位、全局路径、控制器前向碰撞检查弧和已走轨迹。「图层」可单独切换激光、全局和局部代价地图。紫色定位圈半径取 AMCL 两个位置轴中较大的标准差的两倍。
- 点击「预览路径」启动环境并预览路径，确认后点「开始导航」。也可以点「运行导航」直接执行。启动时复用 D 盘环境和已有地图，等待 AMCL 定位和代价地图就绪。默认目标为东侧工位 (5, 0) m，朝向 90°。在已知空闲区域点选新目标，按住拖动指定朝向。
- 导航中可以暂停，继续时会重新规划。用地图工具栏的方箱在前方空地放置临时障碍，观察激光和路径变化。每次可放一个，过近会被拒绝。无可用路线或控制器中断时会停止跟踪。
- 点击「结束仿真」退出 ROS 实例。待机时点「重新建图」可让仿真底盘巡回建图，随后切换到 AMCL 并等待新目标。重新建图会更新本地地图，旧地图的实录不会叠加到新地图上。重新生成完整实录请使用下方 `--demo --rebuild`，完成后重启控制台。

## 实际数据链路

1. `arena.py` 创建 10 × 6 m 的室内 MuJoCo 场景。物理步长为 5 ms，每 100 ms 仿真时间用 [mj_multiRay](https://mujoco.readthedocs.io/en/stable/APIreference/APIfunctions.html#mj-multiray) 采集 180 束距离。速度计和陀螺积分得到里程计，ROS 2 发布扫描、里程计、IMU、TF 和仿真时钟。
2. 底盘按五个预设点巡回。SLAM Toolbox 用扫描匹配生成 5 cm 栅格，保存 PGM 和 YAML。当前实验关闭回环检测，未实现自主探索。墙体坐标只用于仿真器和三维显示。
3. 停止建图节点，重新创建原点处的仿真底盘。Map Server 读取刚保存的地图，[AMCL](https://github.com/ros-navigation/navigation2/blob/humble/nav2_amcl/src/amcl_node.cpp) 从原点附近开始定位。二维显示使用 map → odom → base_footprint，三维机身使用 MuJoCo 真值，二者会有小幅差异。
4. 调用 Nav2 NavFn 的 `ComputePathToPose`，通过 [FollowPath](https://raw.githubusercontent.com/ros-navigation/navigation2/humble/nav2_msgs/action/FollowPath.action) 交给 [Regulated Pure Pursuit](https://github.com/ros-navigation/navigation2/tree/humble/nav2_regulated_pure_pursuit_controller)。控制器发布的 `/cmd_vel` 驱动速度伺服。到达判据同时要求控制器成功且底盘停稳。任务状态机在 `mission.py` 中，未运行 Nav2 的 BT Navigator。
5. 当前测试对象是 20 kg、半径 0.49 m、有惯性和接触检测的平面底盘。三维 AS2 根据底盘速度、步态和逆运动学计算 12 个关节角，仅用于可视化。这里不能验证四足步态、平衡、台阶通过性或真机导航精度。

## 复现和验收

依赖 Windows、[D 盘 WSL2 发行版 AS2-ROS2](ros2-offline.md)、已有 Windows Python 环境和 Node.js。网页使用 ROS 2 Humble，另有独立的 [Lyrical 双站巡检检查](ros2-offline.md#lyrical-双站巡检)。两者共用 Cyclone DDS 回环通信域 75，禁用组播。无需机器人账号、AES、SSH 或外部 ROS 主机。网页只监听本机，仿真一次限一个实例。先关闭运行中的环境再构建或生成实录。

```powershell
# 停止控制台
.\.venv-webrtc\Scripts\python.exe -B -X utf8 web/navigation.py --stop

# 新工作区首次准备，已有缓存可跳过下载
npm install --prefix .cache/sensors/assets three@0.180.0
wsl.exe -d AS2-ROS2 --exec python3 ros2_ws/prepare.py --fetch
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh build

# 重新建图并从原点绕障到东侧工位
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/run-offline.sh mission --demo --rebuild > .cache/mission.log
if ($LASTEXITCODE -ne 0) { throw '仿真未通过' }
.\.venv-webrtc\Scripts\python.exe -B -X utf8 web/navigation.py
```

只传 `--demo` 可复用相同场景的已存地图，生成仅含导航段的实录。运行日志和派生文件在 `.cache/ros-lab/runtime/arena/`。`survey.json` 记录建图里程和地图版本，`demo.json` 含分阶段帧、代价图及真值。实录不随 Git 提交。WSL 停止后依赖和地图均保留。

独立验收在另一个 PowerShell 窗口进行。浏览器测试要求本机 Chrome、已生成实录、控制台处于待机。可用 `CHROME_PATH` 指定浏览器路径。去掉 `--run` 只测回放和界面。

```powershell
.\.venv-sim\Scripts\python.exe -B -X utf8 -m unittest discover -s tests/sim
.\.venv-webrtc\Scripts\python.exe -B -X utf8 -m unittest discover -s tests -p test_navigation_console.py
npm install --prefix .cache/ui-test playwright-core@1.66.0
node tests/browser/navigation.cjs --run
```

本机一次完整实录在建图阶段生成 250 帧扫描，建图巡回 18.05 m。导航行程 7.13 m，物理终点 (5.033, −0.099) m，距目标约 10.4 cm，碰撞接触为零。重跑时 AMCL 采样和进程调度会使结果略有变化。浏览器验收检查预览阶段未移动、两张代价地图已收到、暂停和继续有效、到达误差小于 30 cm、行程超过 5.2 m 且无接触。
