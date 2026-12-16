# 离线验证与实验复现

在 Windows 的仓库根目录用 PowerShell 执行。主测试入口会调用不同的 Python 环境和 Node.js。设备录包、运行环境和下载的模型需要另备。

## 准备环境

1. 按 [WebRTC 安装步骤](../readme.md)创建 `.venv-webrtc`，按 [DDS 和前端资源说明](as2-sensors/README.md)准备 `.venv-dds310` 和网页依赖。本地建图与完整回归还需执行 `python script/setup-pcl.py`。Windows 需要 MSVC C++17 工具链和支持 AVX 的处理器，脚本在项目缓存中准备 PCL 1.15.1 并编译扩展。其他平台先安装 PCL 开发包和 pkg-config。
2. 使用下列命令准备独立 MuJoCo 环境。
3. 准备本地 Chrome，运行 `python script/setup-dds.py --ui-only` 安装锁定版本的 Playwright Core 并构建前端，或按 [ROS 2 离线复现](ros2-offline.md)配置 AS2-ROS2。

在仓库根目录执行。首次缺少依赖时先准备独立环境，已有环境跳过创建步骤。下载器只在显式指定 `--fetch` 时补齐缺失文件，不覆盖校验失败的文件。模型来自[宇树 AS2](https://github.com/unitreerobotics/unitree_ros/tree/42af0795621533717003885bdcbe1c88266a1ce4/robots/as2_description)，保留原始 LICENSE。

```powershell
$env:UV_CACHE_DIR = "$PWD\.cache\uv-sim"
uv venv --no-project --python 3.12 .venv-sim
uv pip install --python .venv-sim\Scripts\python.exe -r requirements-sim.txt
.\.venv-sim\Scripts\python.exe -B -X utf8 script/setup-as2-sim.py --fetch
```

以下命令执行离线自检与单元测试。

```powershell
.\.venv-sim\Scripts\python.exe -B -X utf8 script/setup-as2-sim.py
.\.venv-sim\Scripts\python.exe -B -X utf8 -m unittest discover -s tests/sim
```

要比较无画面和 Chrome 软件渲染的开销，可用 `.\.venv-sim\Scripts\python.exe script/benchmarks/bench-simulation.py`。测试口径见[仿真性能](development-progress.md#仿真性能)。

## 运行回归

```powershell
python script/verify-offline.py
python script/verify-offline.py --browser
python script/verify-offline.py --ros
python script/verify-offline.py --browser --ros
```

按需选择一条命令。每种模式均先执行 Vite 生产构建，再运行 Python 和 Node 测试。测试在项目的 `.cache` 下使用临时资源目录，正常结束后自动清理。请为录制和导入测试预留至少 1 GiB 余量。

- `--browser` 在临时回环端口启动服务。准备本地回放样本和仿真模型。导航页读取 `.cache/ros-lab/lyrical/runtime/arena/`，有[同一张地图的实录](simulation-navigation.md)时还会复查回放。非默认 Chrome 路径可用 `$env:CHROME_PATH` 指定。需要截图时设置 `$env:AS2_TEST_SCREENSHOTS = '1'`，输出目录见终端。
- `--ros` 在 WSL 内检查环境、编译、复核 CDR、建图并定位。使用独立的 Lyrical 评测域执行 T01，首次运行时生成点云地图。需先[构建 FAST-LIO2](fastlio-build.md)。
- 两者组合会额外运行 Lyrical 单点导航与双站巡检。缺少匹配实录时会先重新建图和录制。下列短录包用于数据质量和回放复查，ROS 复核也会读取它们。

```powershell
$py = '.\.venv-dds310\Scripts\python.exe'
& $py script/check-as2-bag.py sensor-recordings/as2-20261212T140115-180748Z
& $py script/check-as2-bag.py sensor-recordings/as2-20261212T140421-856784Z
```

分段检查可运行 `script/experiments/segment-as2-bag.py <录包目录> --output <新目录> --seconds 0.5 --mib 4`，再以输出目录作为唯一参数复验。按到达时间和原始 CDR 大小分段，清单记录经跨段复读确认的完整输出。

## 在工作台检查行为

按[启动说明](../readme.md)打开工作台，无需连接设备。桌面和窄屏分别验证以下操作。

| 场景 | 观察结果 |
| --- | --- |
| 总览与数据中心 | 未连接时显示模型预览。打开已有资源可预览、回放，页面切换后能返回列表。 |
| 物理仿真 | 加载模型、单步、暂停、重置、停止。暂停时仿真时间不变，重置后实例更换，停止后读数失效。 |
| 历史回放 | 切换录包、拖动时间轴并逐帧检查。点云与帧号一致，能区分设备时间、到达时间与 IMU 覆盖。 |
| [仿真导航](simulation-navigation.md) | 选点、预览、执行、暂停与恢复，检查预览时位置不变和绕障后的轨迹。 |

接口诊断时用 `GET /api/robot-state?source=mujoco` 读取状态。历史来源 `snapshot` 和 `episode` 接受从零开始的 `index`。位置为米、关节角为弧度、四元数顺序为 wxyz。字段缺失与数值为零含义不同。物理仿真通过 `/api/simulation` 操作，重置后用新实例标识。

## 复现实测数据分析

以下命令依赖本地保存的原始样本。先定义上文的 `$py`，将输出放在空的临时目录中。示例假定历史输入保留在 `.cache`，路径可按实际位置替换。实验结论和局限见[开发进度](development-progress.md)。

重构建图时，用相同录包、分辨率和连续帧区间对照栅格像素、轨迹及点云字节。PCL 地面法向量重复归一化可能改变体素边界附近的分组，仅比较配准残差会漏掉这类差异。核对录包时序时保留分片和写入顺序，按到达时间重排会掩盖时钟回退。

### 近静止样本

```powershell
$run = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $run
$probe = '.cache/onboard/probe02'
& $py script/onboard_timing.py "$probe/probe02_0.db3"
& $py script/experiments/prepare-lio.py $probe --trim-edges --output "$run/aligned"
& $py script/local-map.py $probe "$run/map" --train 12
& $py script/local-map.py $probe "$run/check" --reference "$run/map"
```

`--trim-edges` 仅裁剪首尾 IMU 覆盖不足的扫描。最后一步用同一录包重载冻结地图，检验近原点局部配准。

### 移动与停稳段

在同一个 PowerShell 窗口继续，以下重力向量和时间切点仅适用于指定的 paced 录包及其第一次 FAST-LIO 回放结果。

```powershell
$bag = '.cache/onboard/paced-e000a9c4eb29'
$lio = '.cache/paced-e000a9c4eb29-36ea9cf4'
$map = "$run/walk"
$out = "$run/nav"
& $py script/experiments/assemble-lio.py $lio $map --up -0.712134 9.650927 -1.234397 --until-ns 13226450000000
& $py script/experiments/check-lio-holdout.py $bag $map "$map/validation.csv" --after-ns 13227536116000
& $py script/experiments/refine_walk.py $bag $lio $map $out
& $py script/experiments/walk_grid.py $out
& $py script/experiments/relocalize_walk.py $bag $out
& $py script/experiments/audit_walk_pose.py $bag $out
& $py script/export-map-viewer.py $out "$out/preview.html"
```

在 Lyrical 环境中用 `ros2_ws/check_walk_grid.py` 核对栅格。导出的离线 HTML 包含原场景数据。

有独立测量时可运行 `script/experiments/walk_extrinsics.py targets.json --tolerance-m <容差>`。JSON 顶层 parent 为 base_link，child 为 hesai_lidar，units 为 m。fit 和 holdout 数组中每项提供唯一 id 以及 lidar、base 两个三维坐标数组，表示同一物理靶心分别在两个坐标系中的测量。工具使用至少 4 个拟合点和 3 个独立检验点，各组应分布开且不共线。按实测精度指定容差。求解 p_base = R p_lidar + t，若要从地图雷达位姿求机体位姿，使用 map_T_lidar 右乘 base_T_lidar 的逆。仅打印离线候选，不发布 TF。
