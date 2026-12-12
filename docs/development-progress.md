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

下一项为 A2 物理进程状态接口与生命周期。真实连续轨迹、机载盘点和现场动作留给外部联调。
