# AS2 开发索引

接手时先运行 `git status --short --branch`。先按任务找入口，再检查下方的本机草稿。离线验证从 [verify-offline.py](../script/verify-offline.py) 开始，设备连接和部署另行操作。

## 从任务找代码

| 要查的问题 | 从哪里读起 | 当前边界 |
| --- | --- | --- |
| 雷达为什么把机体当成障碍 | [固定掩码和扫描投影](../onboard/nav_perception.py) → [关节插值与碰撞体](../onboard/nav_self_filter.py) → [回放对照](as2-sensors/self-filter.md) | 固定掩码和站姿配置见 `b4f0f23`，动态过滤见 `da7382c`。动态过滤需显式打包。现有历史点云缺同步关节，无法据此确认行走误删率。 |
| 机器人为什么停车 | [自动导航与手动遥控](navigation-architecture.md#自动导航与手动遥控) → [源配置](../onboard/navigation.yaml) | `f3e4098` 区分自动 MPPI 与手动 CBF。先核对实际发布包的 YAML 和摘要，站姿覆盖、仓库默认值和仿真配置可能不同。 |
| 算法改动有没有收益 | [离线对照方案](navigation-bench.md#离线对照方案) → [用例与判定](../ros2_ws/nav_bench.py) | 先看批次是否完整，再分场景比较。当前没有针对本版本的新批量仿真结论。 |

## 跨目录阅读顺序

从产生数据或命令的位置往下追。表中箭头表示排查顺序，跨进程处需分别看发送和接收两端。

| 任务 | 入口与职责 | 容易混淆的地方 |
| --- | --- | --- |
| 工作台与遥操作 | [页面路由](../frontend/src/App.vue) → [输入绑定](../frontend/src/composables/useControls.js) → [主站接口](../web/control_api.py) → [实时控制](../web/as2_live.py) | 页面显示的授权状态、服务端租约、设备反馈分别核对。停止、失联和并发控制保留在原有锁与时序内。 |
| 数据与地图 | [传感器入口](../script/as2-sensors.py) → [录包](../web/sensors/record.py)、[建图任务](../web/sensors/map_jobs.py)、[资源库](../web/sensors/assets.py) → [存储](../web/resource_store.py) | `script/` 也有正式服务入口。原始录包、地图版本、可重建缓存的存储语义不同，不能统一删除。 |
| 仿真导航 | [导航页](../frontend/src/pages/Navigation.vue) → [仿真接口](../web/navigation.py) → [进程与会话](../web/lab/mission.py) → [ROS 任务执行](../ros2_ws/src/as2_localization/as2_localization/mission.py) | 两个 mission 文件分属不同进程。只读实录回放走 [useSimulationPlayback](../frontend/src/composables/useSimulationPlayback.js)，排查拖动、计时、地图失效时从这里开始。 |
| 机载巡检 | [巡检页](../frontend/src/components/LiveNavigation.vue) → [会话协议](../web/navigation_live.py) → [机载任务](../onboard/navigation.py) → [导航栈](../onboard/nav_stack.py) | 与仿真入口同名相近。改共享几何时核对 [打包清单](../script/deploy-navigation.py)，机载独立目录不能依赖仓库导入路径。 |
| 开发与验证 | [安装入口](../script/setup_as2.py) → [依赖分组](../requirements/) → [测试分组](testing.md) → [离线评测](navigation-bench.md) | `tests/` 同时包含 Python、Node 和浏览器用例。主站、DDS、仿真环境分别运行，单套解释器的结果不覆盖全部。长期设计依据见 [ADR](adr/)。 |

## 下一轮先减什么

按能否减少一次修改所需的上下文排序。每次只动一个可验证的行为，避免为统一文件长度拆散同一状态的读写。

1. **先把仿真资源编辑从任务指令中分开。** [MissionRunner.action](../web/lab/mission.py) 同时处理路线改名、地图保存、仿真生命周期与运动命令。优先将路线编辑移到现有路线读写逻辑旁，保留入口的实例校验和锁。先覆盖改名、删除、旧版本拒绝和启动时暂停。地图保存与改名对首尾不可打印字符的检查顺序不同，合并前要明确兼容行为。
2. **把资源格式与任务生命周期分开。** [资源库](../web/sensors/assets.py) 的 `export_files` 负责格式，`Library` 同时管理上传、后台任务和清理。先用原件往返、取消及失败清理确定边界，再把导出格式放到同一处。保留目录占用和并发检查的单一入口。
3. **减少同一页面维护的状态副本。** 仿真回放已由当前录制对象推导是否在回放，缓存与地图 ID 同存。下一处是导航页的站点草稿、场景切换和任务恢复。先核对切图、重新进入、接管后三条路径的选中点与朝向，避免把编辑中的站点误当成执行器已接收的任务。
4. **暂缓重排高耦合控制代码。** [实时控制](../web/as2_live.py) 同时读取状态、仲裁输入并派发停止。若需要继续拆分，先分离只读诊断计算，保留控制权与停止顺序。相似的 WebRTC 握手、DDS 读端、ROS 消息处理和仿真控制具有不同运行环境，不能仅凭名称相似合并。

## 待整理的四组改动

分支 `qkdawn/as2-local-development` 在 `2de5136` 时的本机快照。未提交文件不随 Git 提交同步。盘点时有 10 个已跟踪文件修改、9 个新增文件未跟踪。下面按可独立验证和回退的功能分组。路径从仓库根目录算起。先收尾前两组，再拆分连接文档，最后决定是否保留 C++ 实验。

### 1. JT128 启动重力复核 · 4 个文件

- `onboard/nav_reference.py` 在启动阶段统计 IMU 质量。`script/check-jt128-frames.py` 复核历史录包。重力对齐、雷达到机体的刚性外参、站姿地面高度是三个不同量。
- `tests/test_nav_sensors.py` 覆盖参考冻结和异常样本。复现参数及历史结果见 `docs/as2-sensors/jt128-frames.md`。收尾时核对静止段与运动段的输出，保留没有轨迹真值的限制。

### 2. 机载只读诊断 · 9 个独占文件

- 页面 `frontend/src/components/LiveNavigation.vue` → `frontend/src/components/OnboardInspection.vue` → 接口 `web/control_api.py` → 会话 `web/navigation_live.py` → 查询端 `onboard/inspect_nav.py`。
- 服务文件为 `onboard/as2-inspect.service` 和 `onboard/install-inspect.sh`。离线检查只读代码，不执行安装器。
- `tests/test_live_navigation.py` 检查查询与任务命令隔离、日志边界。`tests/browser-live-navigation.cjs` 使用模拟响应检查页面。收尾时保留断连、无响应和查询不提交导航任务的证据。服务运行状态未经本轮验证。

### 3. 局域网 WebRTC 连接 · 3 个独占文件

- 浏览器走 `frontend/src/stores/rtc.js` 的 ICE 候选收集逻辑。命令行走 `script/as2-smoke.py` → `web/as2_webrtc/local_peer.py`。两条路径单独核对。命令行脚本会连接设备，本轮不执行。
- 收尾前用模拟事件分别验证选中网卡候选出现、提前断开和超时清理。现有 Python 协议测试不能证明浏览器多网卡表现。

**第 2、3 组共用 1 个文件**。`docs/standalone-tools.md` 同时写了诊断通道和 Python 握手。整理提交时按段分开，避免回退一项时带走另一项的说明。

### 4. C++ 碰撞体实验 · 2 个文件

`onboard/build-self-filter.sh` 构建 `onboard/urdf_contains.cpp`。当前运行路径使用 NumPy，未调用该库。先保留本机草稿。若后续实测过滤耗时成为瓶颈，再用同一批点云和姿态比较逐点掩码、耗时与构建成本。

## 复核与更新

在仓库根目录运行以下离线测试。本次盘点通过 42 项，覆盖自体过滤、传感器、导航会话和 WebRTC 协议。浏览器模拟与 ROS 批量仿真另见[离线验证](testing.md)。

```powershell
.venv-webrtc/Scripts/python.exe -B -X utf8 -m unittest tests.test_nav_self_filter tests.test_nav_sensors tests.test_live_navigation tests.test_as2_webrtc
```

每项开发只在这里保留入口、验证边界和下一步。独立提交后移除对应的待整理文件清单，把长期需要的结论放进专题文档，提交历史由 Git 保存。
