# AS2 × PiPER 工作台

在同一个网页中操作 AS2、采集点云、建图、规划巡检路线和管理数据。真机与仿真使用独立运行环境。[操作指南](docs/guides/workbench.md) · [工程手册](docs/development/AS2-development-handbook.md) · [开发索引](docs/development/development.md) · [术语表](docs/development/GLOSSARY.md)

## 按模块直接查看源码

| 模块 | 前端 | 电脑端 | 机载端 |
|---|---|---|---|
| 公共通信 | [frontend/communication](frontend/communication/) | [backend/communication](backend/communication/) | [onboard/communication](onboard/communication/) |
| ①运动控制 | [frontend/control](frontend/control/) | [backend/control](backend/control/) | [onboard/control](onboard/control/) |
| ②环境感知 | [frontend/perception](frontend/perception/) | [backend/perception](backend/perception/) | [onboard/perception](onboard/perception/) |
| ③建图定位 | [frontend/mapping](frontend/mapping/) | [backend/mapping](backend/mapping/) | [onboard/mapping](onboard/mapping/) |
| ④自主导航 | [frontend/navigation](frontend/navigation/) | [backend/navigation](backend/navigation/) | [onboard/navigation](onboard/navigation/) |
| ⑤数据管理 | [frontend/data](frontend/data/) | [backend/data](backend/data/) | [onboard/data](onboard/data/) |
| ⑥仿真系统 | [frontend/simulation](frontend/simulation/) | [backend/simulation](backend/simulation/) | — |

自主导航共用地图、选点、巡检编辑和进度显示。真机与仿真分别管理授权和执行状态。跨端共用的[定位、感知与控制算法](ros2_ws/src/as2_localization/as2_localization/)由 ROS 工作区维护，调用关系见[开发索引](docs/development/development.md)。

<details>
<summary>展开查看各模块的二级目录</summary>

| 模块 | [前端](frontend/) | [电脑端](backend/) | [机载端](onboard/) |
|---|---|---|---|
| 公共通信 | [直接查看源码](frontend/communication/) | [audio](backend/communication/audio/) · [dds](backend/communication/dds/) · [http](backend/communication/http/) · [ros](backend/communication/ros/) · [webrtc](backend/communication/webrtc/) | [直接查看源码](onboard/communication/) |
| 运动控制 | [drive](frontend/control/drive/) · [input](frontend/control/input/) | [safety](backend/control/safety/) · [sport](backend/control/sport/) · [teleop](backend/control/teleop/) | [直接查看源码](onboard/control/) |
| 环境感知 | [cloud](frontend/perception/cloud/) · [diagnostics](frontend/perception/diagnostics/) | [camera](backend/perception/camera/) · [lidar](backend/perception/lidar/) · [state](backend/perception/state/) | [body](onboard/perception/body/) · [lidar](onboard/perception/lidar/) |
| 建图定位 | [viewer](frontend/mapping/viewer/) · [workspace](frontend/mapping/workspace/) | [capture](backend/mapping/capture/) · [grid](backend/mapping/grid/) · [jobs](backend/mapping/jobs/) · [registration](backend/mapping/registration/) | [fastlio](onboard/mapping/fastlio/) · [localization](onboard/mapping/localization/) · [preview](onboard/mapping/preview/) |
| 自主导航 | [map](frontend/navigation/map/) · [mission](frontend/navigation/mission/) · [patrol](frontend/navigation/patrol/) | [mission](backend/navigation/mission/) · [patrol](backend/navigation/patrol/) | [config](onboard/navigation/config/) · [mission](onboard/navigation/mission/) · [stack](onboard/navigation/stack/) |
| 数据管理 | [capture](frontend/data/capture/) · [library](frontend/data/library/) · [replay](frontend/data/replay/) | [capture](backend/data/capture/) · [library](backend/data/library/) · [quality](backend/data/quality/) · [replay](backend/data/replay/) | [直接查看源码](onboard/data/) |
| 仿真系统 | [evaluation](frontend/simulation/evaluation/) · [scenes](frontend/simulation/scenes/) · [session](frontend/simulation/session/) | [evaluation](backend/simulation/evaluation/) · [navigation](backend/simulation/navigation/) · [runtime](backend/simulation/runtime/) · [scenes](backend/simulation/scenes/) | — |

电脑端源码已从 `web/` 迁至 [backend/](backend/)。WebRTC 信令与 SDK 在 [communication/webrtc](backend/communication/webrtc/)，运动指令在 [control/sport](backend/control/sport/)。

| 其他目录 | 用途与入口 |
|---|---|
| 前端应用 | [应用入口](frontend/app/) · [页面](frontend/entries/) · [构建](frontend/build/) · [测试](tests/frontend/) · [共用组件、渲染与样式](frontend/shared/) |
| 电脑端服务 | [服务入口](backend/app/) · [运行配置与子进程](backend/runtime/) · [静态资源](backend/assets/) |
| 机载支持 | [部署](onboard/deployment/) · [实验](onboard/experiments/) |
| [ros2_ws/](ros2_ws/) | [bench](ros2_ws/bench/) · [build](ros2_ws/build/) · [experiments](ros2_ws/experiments/) · [include](ros2_ws/include/) · [src](ros2_ws/src/) |
| [script/](script/) | [communication](script/communication/) · [data](script/data/) · [deployment](script/deployment/) · [launch](script/launch/) · [mapping](script/mapping/) · [setup](script/setup/) · [simulation](script/simulation/) · [verification](script/verification/) |
| [tests/](tests/) | [backend](tests/backend/) · [browser](tests/browser/) · [fixtures](tests/fixtures/) · [frontend](tests/frontend/) · [onboard](tests/onboard/) · [simulation](tests/simulation/) |
| [docs/](docs/) | [architecture](docs/architecture/) · [deployment](docs/deployment/) · [development](docs/development/) · [guides](docs/guides/) · [navigation](docs/navigation/) · [sensors](docs/sensors/) · [simulation](docs/simulation/) |
| [requirements/](requirements/) | [Python](requirements/python/) · [Node.js](requirements/node/) · [环境模板](requirements/environment/) |

</details>

## Windows 安装

在仓库根目录打开 PowerShell，准备 Git、Python、uv 和 Node.js 24。首次安装需要联网。已有工作台可直接跳到[启动](#启动)。

```powershell
python script/setup/setup_as2.py
```

默认安装 WebRTC 主站、前端和 DDS 数据服务。安装脚本复用已有虚拟环境，缺少时才创建。更新 Python 包时可单独运行对应命令。前端使用 `npm --prefix requirements/node ci`，按锁文件安装依赖，并在仓库根目录创建指向 `requirements/node/node_modules` 的本地链接。若旧版根目录已有独立的 `node_modules`，请先将其移到仓库外备份。

| 组件 | 安装命令 | 环境和依赖 |
|---|---|---|
| 主站与遥控 | `python script/setup/setup_as2.py webrtc` | Python 3.12 · `.venv-webrtc` · [webrtc.txt](requirements/python/webrtc.txt) |
| 采集与回放 | `python script/setup/setup_as2.py dds` | Python 3.10 · `.venv-dds310` · [dds.txt](requirements/python/dds.txt) |
| 前端与浏览器测试 | `python script/setup/setup_as2.py ui` | [npm 锁文件](requirements/node/package-lock.json) |
| MuJoCo 仿真 | `python script/setup/setup_as2.py sim` | Python 3.12 · `.venv-sim` · [sim.txt](requirements/python/sim.txt) |
| 矿井场景导入 | `python script/setup/setup_as2.py scenes` | 先安装仿真环境，导入依赖放在 `.cache/sim-scenes/packages` · [scenes.txt](requirements/python/scenes.txt) |

主站与 DDS 共用 [HTTP 依赖](requirements/python/http.txt)。两者的 Python 和 NumPy 版本不同，请分别安装。macOS 独立点云工具由 [pyproject.toml](requirements/python/pyproject.toml) 和 [uv.lock](requirements/python/uv.lock) 管理，见[独立工具](docs/guides/standalone-tools.md)。

## 启动

```powershell
.\script\launch\start-as2.ps1
```

打开[本地工作台](http://127.0.0.1:8765/)，按 Ctrl+C 停止服务。启动时不会连接设备或采集数据。可参照 [.env.example](requirements/environment/.env.example) 在仓库根目录的本地 `.env` 配置设备地址，不要提交凭据。关闭网页不会取消机载巡检。

## 按需安装

- 电脑端点云配准与完整回归需要 `python script/setup/setup-pcl.py`。编译条件及测试命令见[离线验证](docs/development/testing.md)。
- [MuJoCo 与 PiPER](docs/simulation/whole-body.md) 还需准备模型。安装仿真依赖后运行 `.\.venv-sim\Scripts\python.exe script/setup/setup-as2-sim.py --fetch`。
- [仿真导航与场景](docs/simulation/simulation-navigation.md) 使用独立的 WSL2 环境，安装步骤见 [ROS 2 离线复现](docs/simulation/ros2-offline.md)。
- [机载建图](docs/sensors/onboard.md)与[机载导航](docs/navigation/navigation-use.md)单独部署。桌面安装脚本不会操作机器狗。

## 运行与维护

工作台在回环端口 8765 运行 FastAPI，独立工具使用 Starlette，各服务均由 Uvicorn 托管。浏览器持有 WebRTC 连接。工作台通过 HTTPX 向 Python 3.10 的 DDS 进程转发限定的数据请求，直接编排机载任务。MuJoCo 使用独立 Python 环境，ROS 2 和 Nav2 在 WSL 中运行。关闭主站会回收本次启动的本地进程，Orin 上独立执行的采集继续运行。

### 服务状态与恢复

- `GET /health/live` 检查主站响应，`GET /health/ready` 检查服务是否接受请求。未连接 AS2 时仍可使用离线功能。
- `GET /health/services` 返回设备连接、服务降级、DDS 就绪探测、仿真和导航进程状态与错误。导航空闲时只检查 WSL 启动器，完整依赖由离线验收验证。
- 主站托管的 DDS 异常退出后，可以从同源页面向 `POST /health/services/dds/start` 提交空对象。只恢复空闲服务，采集、连接和控制均需重新确认。独立启动的 DDS 仍由独立脚本管理。
- 共享默认配置在 `backend/runtime/config/runtime_config.py`。可通过 `AS2_DASHBOARD_PORT`、`AS2_SENSOR_PORT`、`AS2_ROS_DISTRO`、`AS2_RECORDINGS`、`AS2_MAPS` 指定端口、发行版与数据目录。部署在不同环境的服务应使用相同数据目录。

### 前端开发

在仓库根目录运行 `npm --prefix requirements/node test`，执行 [前端测试](tests/frontend/)。[浏览器端到端测试](tests/browser/)使用独立的本地工作台。

前端源码在 [frontend/](frontend/)。单独更新时运行 `python script/setup/setup_as2.py ui`。依赖由 npm 锁文件固定，包含浏览器测试使用的 Playwright Core。

- `script/launch/start-as2.ps1` 先执行 `npm --prefix requirements/node run build`，随后由主站从 `frontend/dist` 提供入口和静态资源。安装依赖后，构建和运行无需访问 CDN 或 npm。替换构建产物后重启本机服务以刷新静态资源列表。
- 热更新开发时先启动本地工作台，再运行 `npm --prefix requirements/node run dev`，打开 [Vite 开发入口](http://127.0.0.1:5173/)。开发代理转发到本机 8765，包括控制请求。调试时保持设备断开。
- Vue Router 管理主工作台和旧书签。Pinia 的 `useRtc` 管理浏览器连接、媒体与订阅。控制租约仅属于驾驶页，切出即锁定，返回需要重新授权。设备观测通过只读接口刷新。页面的局部参数、采集状态和仿真反馈由对应组件管理。
- 独立导航、路径规划和点云查看器与工作台共用渲染模块。导出工具使用 `dist/export` 中的自包含 HTML，插入数据后可在断网环境直接打开。

## 离线验证

```powershell
python script/verification/verify-offline.py
```

添加 `--ros` 检查隔离 ROS 工作区、CDR 和导航，`--bags` 可指定录包目录。`--browser` 需要本机 Chrome 和回放样本。详见[验证环境与分组](docs/development/testing.md)。可用以下命令重新生成仿真演示，操作会更新本地仿真地图。

```powershell
wsl.exe -d AS2-ROS2 --exec bash ros2_ws/bench/run-offline.sh mission --demo --rebuild
```

录包、地图和缓存分别位于 `sensor-recordings/`、`sensor-maps/` 和 `.cache/`，不随仓库分发。机载采集与 FAST-LIO 使用独立的 `onboard/` 环境，部署选项见 `python script/deployment/deploy-as2.py --help`。本地仿真不需要 SSH 或机载部署。
