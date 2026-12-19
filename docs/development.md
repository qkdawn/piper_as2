# AS2 开发索引

接手时先运行 `git status --short --branch`。下表记录分支 `qkdawn/as2-local-development` 在 `da7382c` 之后的工作区快照。未提交文件只在本机可见，切换到该提交无法还原它们。当前只做离线整理和验证，不连接、部署或操作设备。

## 从任务找代码

| 要查的问题 | 从哪里读起 | 当前边界 |
| --- | --- | --- |
| 雷达为什么把机体当成障碍 | [固定掩码和扫描投影](../onboard/nav_perception.py) → [关节插值与碰撞体](../onboard/nav_self_filter.py) → [回放对照](as2-sensors/self-filter.md) | 固定掩码和站姿配置见 `b4f0f23`，动态过滤见 `da7382c`。动态过滤需显式打包。现有历史点云缺同步关节，无法据此确认行走误删率。 |
| 机器人为什么停车 | [自动导航与手动遥控](navigation-architecture.md#自动导航与手动遥控) → [源配置](../onboard/navigation.yaml) | `f3e4098` 区分自动 MPPI 与手动 CBF。先核对实际发布包的 YAML 和摘要，站姿覆盖、仓库默认值和仿真配置可能不同。 |
| 算法改动有没有收益 | [离线对照方案](navigation-bench.md#离线对照方案) → [用例与判定](../ros2_ws/nav_bench.py) | 先看批次是否完整，再分场景比较。当前没有针对本版本的新批量仿真结论。 |

## 待整理的四组改动

盘点时有 10 个已跟踪文件修改、9 个新增文件未跟踪。下面按可独立验证和回退的功能分组。路径从仓库根目录算起。先收尾前两组，再拆分连接文档，最后决定是否保留 C++ 实验。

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
