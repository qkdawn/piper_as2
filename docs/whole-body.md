# AS2 × PiPER 仿真与复现

在 Windows 仓库根目录执行。依赖已有工作台环境，首次准备方式见 [Windows 安装](../readme.md) 和 [模型说明](piper-model.md)。仿真不创建 DDS 设备客户端或 CAN 会话。

```powershell
Set-Location D:/EmbodiedAI/piper_as2
$env:UV_CACHE_DIR="$PWD/.cache/uv-sim"
uv pip install --python .venv-sim/Scripts/python.exe -r requirements-sim.txt
$env:PYTHONPATH="web"
.venv-sim/Scripts/python.exe script/setup-as2-sim.py --fetch
.venv-sim/Scripts/python.exe -m simulation.piper_model
Remove-Item Env:PYTHONPATH
npm.cmd --prefix frontend run build
.\script\start-as2.ps1
```

打开 [物理实验](http://127.0.0.1:8765/simulation?mode=mujoco)，选择「全身协同」。工作台默认运行四足版。固定视角下可对照地面轨迹观察位移，四个足端标签显示 MuJoCo 接触状态。点击「跟随机身」切换视角。完成后机器人站立，重置再开始可重演。跨工位实验使用下文的 WSL 入口。

- 拖动橙球改变世界坐标 XY，按住 Shift 调整高度。固定底盘将底盘指令锁为零。姿态按 ZYX 输入 RPY 角度，未勾选时仅控制位置。可试 (0.49, 0.07, 0.50) 和 (0.48, −0.68, 0.52) 米。桌板会阻挡底盘，目标不可达时可重新指定目标。
- 从重置初态选择「自动搬放」，确认物块中心和绿色落点后开始。若已暂停，点击「运行」。此模式读取仿真真值，支持顶抓。状态依次显示接近、下降、夹紧、抬升、搬运、放置、释放和撤回。结束控制会取消任务并保持当前开口。停止关闭实例。暂停冻结仿真时钟，重置清空任务与急停锁。
- 「底盘接管」按住移动，松手停。此功能只适用于本地物理实验，注意桌面与伸臂扫掠空间。手动指令 150 ms 过期。手动控制未经过 Nav2 规划。线框来自 MuJoCo 几何，臂展球为上界，无法表示所有姿态的可达性。速度贡献是各自雅可比与实测关节速度乘积的模长，方向可能不同。

## 可复现实验

```powershell
python script/verify-offline.py
.venv-sim/Scripts/python.exe -X utf8 -m unittest discover -s tests/sim -p test_whole_body.py -v
# 四足版。新建独立输出目录，并在评测和录像中使用相同模型。
.venv-sim/Scripts/python.exe -X utf8 -m unittest discover -s tests/sim -p test_walking.py -v
.venv-sim/Scripts/python.exe -X utf8 script/benchmarks/manipulation.py .cache/quad --walking --seeds 7 23
.venv-sim/Scripts/python.exe -X utf8 script/experiments/record_manipulation.py .cache/quad --walking
# 以下为原平面基线
$run='.cache/manipulation-run'
.venv-sim/Scripts/python.exe -X utf8 script/benchmarks/manipulation.py $run --seeds 7 23
# 按 ros2-offline.md 准备 WSL Lyrical、Mink 和 FAST-LIO2 arena 地图。
# 将下列参数替换为 WSL 可读目录，或传 arena 使用默认实验地图。
.venv-sim/Scripts/python.exe -X utf8 script/benchmarks/manipulation.py $run --report --ros-map arena
# 录像需要带 libass 的 ffmpeg
.venv-sim/Scripts/python.exe -X utf8 script/experiments/record_manipulation.py $run
.venv-sim/Scripts/python.exe -X utf8 script/experiments/record_manipulation.py $run --navigation "$run/nav/C.json"
```

去掉 --report 并保留 --ros-map 即可一条命令运行本地与跨区测试。建议每轮使用独立目录。--report 单独使用会从目录中的既有轨迹重建 results.csv、results.json 和 report.html。--cases 选择本地编号，--variants A C 可对比固定与联合 IK。T17、T20 通过 --ros-map 运行。ROS 服务、地图、TF、局部避障和运行域见 [跨工位抓放](ros2-offline.md)。域 75 的文件锁避免并发占用。跨区实验对照固定同一地图、机器人、载荷、初态和目标。A 不导航，B 与 C 在平面基线中使用相同的两个目标前方 0.49 m 停靠点。四足版交接距离和退离流程见 ROS 文档。A 预期接近超时，脚本保留失败结果。ROS 调度与 MPPI 采样仍会影响重复性。

### 控制实现

[Holistic 原论文](https://arxiv.org/abs/2109.04749) 和 [全向示例](https://jhavl.github.io/holistic/) 提供基于位姿误差的联合伺服、可操作性梯度与速度阻尼思路。这里复用 [Mink](https://github.com/kevinzakka/mink) 的 FrameTask、PostureTask、ConfigurationLimit、VelocityLimit、CollisionAvoidanceLimit 和 build_ik。Python 3.12 遵循 PSF 许可，MuJoCo 4.1.0 与 Mink 1.4.0 采用 Apache-2.0。通过 qpsolvers 4.13.0（LGPL-3.0）调用 DAQP 0.12.1（MIT）。具体版本见 requirements-sim.txt。上游模型与 SDK 许可、待标定项目、接口单位和迁移清单见 [PiPER 模型](piper-model.md)。

1. physics.load_model 校验原 AS2 资源。piper_model.attach 组合自由基座模型。四足模式保留自由关节，机身无驱动器。每 20 ms 更新联合速度，每 2 ms 由 locomotion.Gait 更新腿部力矩。支撑脚参考点在世界坐标保持，右前、左后、左前、右后依次摆动，每足 126 ms，参考抬高 41 mm。腿部逆解与关节 PD 结合机身倾角和角速度反馈，足地接触产生推进力。命令归零时完成当前摆步。

   搬运时将新摆步的参考高度降至 25 mm。两指的正向半开度由 MuJoCo 关节等式约束同步，物块仅靠摩擦与接触夹持。在 transport 和 nav_place 阶段，每 2 ms 用末端雅可比把机身实测速度与预期平面速度之差映射为末端扰动。水平分量经泄漏积分和速度前馈补偿，竖向分量跟踪搬运高度。阻尼最小二乘将平移修正量转换为六轴参考角修正，单轴限幅 0.04 rad，仅施加一个物理步，不累加到上层积分器。补偿不保证末端姿态恒定，也没有重新求解碰撞约束。命令行省略 --walking 可复现固定高度 0.35 m 的平面速度关节基线。物体是独立自由刚体，默认质量 55 g，夹爪只靠接触和摩擦搬运。初态初始化之后控制器只写执行器指令。渲染回放在独立数据对象中读取历史姿态。
2. whole_body.WholeBodyController 每周期把物理状态同步至独立 Mink 配置。设 u 为机身前、左、偏航速度和六轴角速度。投影 P 按航向将前、左速度转到世界坐标，自由关节的角速度列将世界竖轴转到机身坐标，机械臂行是单位阵，其余行是零。联合雅可比为 J P。把 Δq = P u Δt 代入 Mink QP，除去公共因子 Δt²，得到 Pᵀ H P、Pᵀ c / Δt 和 G P u ≤ h / Δt。FrameTask 平方残差等价于消去二次惩罚的任务松弛变量。碰撞和执行器限制保留为硬约束。
3. 代价叠加关节姿态、前后周期速度差、关节限位惩罚和正则化 log 可操作性梯度。目标距安装点的水平距离、最小关节裕量及 Yoshikawa 体积连续调节底盘代价。四足版在 Mink 关节位置约束中预留 0.006 rad，便于基座提前补偿关节跟踪误差。增大偏航惩罚鼓励横移。末端接近和携物时收紧速度上限。迭代位姿步长不超过 75 mm，双指接触下为 35 mm。速度上限为 0.32 m/s、0.24 m/s、0.52 rad/s，关节 1–1.5 rad/s。加速度约束作用于命令，未验证真实驱动的瞬时响应。
4. 检测距离 280 mm，速度阻尼目标 4 mm。该值包含 1 mm 跟踪余量，实测离散步进可能短暂低于目标。排除相邻刚体、夹爪与操作对象的预期接触。两指参考各限速 60 mm/s。QP 超过 20 ms 的结果被丢弃并停车，下一周期重新求解，连续两次超时锁定恢复。不可行或非有限反馈停止控制，普通定位目标 30 秒过期。安全距离依赖简化几何。
5. manipulation.Coordinator 是可暂停、继续、取消的任务状态机。MissionNavigation 仅接收同一仿真实例经 Nav2 监控的输出。切换到操作前等待到站且停稳。每周期仅一个来源写底盘，暂停、异常与急停覆盖运动。Web 经 /api/simulation 传输带实例号的 whole_body 命令，目标为米，四元数 wxyz，开口为米。SDK 适配器只在离线测试中注入模拟客户端。

### 验收与读数

|场景|判据|
|---|---|
|T01–T03|固定底盘位置、姿态与近距操作。位置误差小于 10 mm，指定姿态时角误差小于 0.06 rad，低速保持 0.3 秒。T03 底盘偏移小于 20 mm|
|T04–T08|前方、左右、斜向及不同高度使用同一静态判据。T05、T06 另要求横向位移超过 100 mm|
|T09–T10|用独立 FK 生成腕部接近限位与奇异的目标，应用静态判据|
|T11–T12|给出机身内部和障碍后的目标，要求安全停住、无非预期接触、采样间距大于 1 mm，不以穿过障碍为成功|
|T13|8 秒正弦目标，排除初始 1 秒，最大位置误差小于 20 mm|
|T14–T16|36、46、30 mm 宽物块，双指接触且抬升超过 50 mm，搬运无掉落，释放并撤回，落点误差小于 20 mm|
|T17|从 T20 取第二段带载导航至释放撤回，位移超过 0.5 m，放置达标且无掉落及撞墙。未进入第二段记为空|
|T18–T19|0.60 m 通道内跟踪。拒绝超高目标后速度归零，再次接受可达目标并收敛|
|T20|从定位到两工位操作完成，接触和位移判据见 ROS 文档|

静态容差参考指垫半长 10 mm，姿态容差在 125.8 mm 工具臂长处对应约 7.5 mm。动态容差按约 50 mm/s 和 0.4 秒响应估算。放置容差小于最窄物块全宽。这里的数值是仿真回归门槛。局部组按 50 Hz 记录，ROS 轨迹为 10 Hz，末端加速度均方根不宜直接跨频率比较。局部 contacts 统计采样时新出现的非预期接触对，ROS contacts 为墙体接触采样数。四足版记录倾角、触地和足底净空，采样统计不能排除帧间短暂失去支撑。平面版姿态受约束。随机种子作用于毫米级目标扰动，固定 FK 目标及 ROS 试验不使用该扰动。

目前只验证平地低速步行。上层速度优化和下层步态控制分开执行，尚未联合优化足端接触力、负载重心与全身动力学。未验证复杂地形、RGB-D 感知或真机。目标接口可接入视觉或学习策略，当前操作闭环使用仿真世界坐标。
