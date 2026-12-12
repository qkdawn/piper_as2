# AS2 本地开发进度

分支 `qkdawn/as2-local-development`，起点 `e327e77`。2026-12-13 开始本机离线开发，未连接真机。见[任务与验收](implementation-plan.md)。

## 已有成果与本次验证

- `bf3286f` 单独保存启动时已有的 101 个源码、运行资产、配置、测试与文档文件。原始录包、环境和生成的阅读版 HTML 留在本地。初始变更清单在本机 `.cache/local-baseline-files.txt`。
- 首轮回归按实施计划的三条测试命令运行。WebRTC 环境 43 项通过、传感器模块跳过 1 项，DDS 环境另测该模块 9 项通过，Node 6 项通过。
- A1 离线物理实验已实现。固定 MuJoCo 版本与模型 SHA-256，检查关节方向、角度范围、重置、接触和时间步。下列仿真测试 2 项通过，5,000 步模拟 10 秒。未加入主动步态或硬件控制。

## 运行与复查

在仓库根目录执行。首次缺少依赖时先准备独立环境，已有环境跳过创建步骤。下载器只在显式指定 `--fetch` 时补齐缺失文件，不覆盖校验失败的文件。模型来自[宇树 AS2](https://github.com/unitreerobotics/unitree_ros/tree/42af0795621533717003885bdcbe1c88266a1ce4/robots/as2_description)，保留原始 LICENSE。

```powershell
$env:UV_CACHE_DIR = "$PWD\.cache\uv-sim"
uv venv --no-project --python 3.12 .venv-sim
uv pip install --python .venv-sim\Scripts\python.exe -r requirements-sim.txt
.\.venv-sim\Scripts\python.exe -B -X utf8 script/setup-as2-sim.py --fetch
```

离线自检与单元测试：

```powershell
.\.venv-sim\Scripts\python.exe -B -X utf8 script/setup-as2-sim.py
.\.venv-sim\Scripts\python.exe -B -X utf8 -m unittest discover -s tests/sim
```

## A2 物理状态接口

- A1 提交 `b91e741`。另用空临时目录从固定版本下载 20 个文件，全部通过校验并成功加载 12 个执行器。
- 网页服务通过本地管道管理独立物理进程。GET `/api/simulation` 仅读，POST 接受 op 与 instance。start 加载并暂停，resume 原速，slow 五分之一速，pause 暂停，step 单步，reset 切换实例并暂停，stop 释放进程。非启动操作校验实例，拒绝旧页面写入。
- 坐标系 Z 向上，长度米，四元数 wxyz，关节角弧度，时间秒。掉线或停止时 valid 为 false。WebRTC 环境运行全部测试，45 项通过、1 项 DDS 跳过。覆盖进程异常退出、旧实例拒绝、跨站请求拒绝、单步、重复启动与释放。

## A3 网页物理联调

A2 提交 `32f63d8`。在 WebRTC 环境用 `python web/dashboard.py --offline --port 8875` 启动，打开 [物理仿真](http://127.0.0.1:8875/simulation?mode=mujoco)，原按键演示保留。离线模式拒绝连接与真机写请求。首次准备三维依赖见原传感器环境说明，浏览器测试使用 `npm install --prefix .cache/ui-test playwright-core@1.66.0` 和本地 Chrome。

执行 `node tests/browser-simulation.cjs 8875`，已在 1360 与 390 像素宽度验证页面、模型加载、控制与停止后读数清空，无外部或真机请求。WebRTC 环境 45 项通过、1 项跳过，Node 单测 6 项通过。下一项 A4 性能对照。
