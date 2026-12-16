# 本机长期地图与隧道实验

本实验仅在 Ubuntu 24.04 x86-64 的 AS2-ROS2 隔离环境运行。默认网页、机器人部署和原地图不启用实验模式。没有设置环境变量时，原有单点和多站任务保持原有流程。Nav2 Route Server 同时加载 DistanceScorer 和 DynamicEdgesScorer。

## 数据流和坐标

- FAST-LIO2 提供同一消息时间的里程计与去畸变三维点云。保留原扫描和控制频率。只在定位匹配通过的时刻将调平点云及平面里程计交给后台。每次采集用第一个可信匹配确定会话到当前地图的变换，后续保留会话内里程计增量。
- 原点云定位器继续处理初值和歧义，独占 map 到 odom 的发布权。长期库不订阅 ROS，不发布 TF，不向定位或控制回灌真值。首轮建图使用本地里程计。日常续建只有地图定位有效且当前帧通过配准才接收观测。地图修订号包含栅格与原始点云校验信息。
- 每个版本一个 SQLite 库。RTAB-Map 使用三维激光 ICP、平面位姿图、空间近邻回环和 g2o。重载后新建会话，先用独立定位筛选重叠节点，再用存档点云做 ICP。通过复核才添加跨会话约束。没有匹配时保留独立子图，不能据此推断已经连通。纯激光近邻回环不能承诺在相似隧道盲定位。
- 优化结果仅用于长期图。已发布的导航底图和道路共用冻结版本。切换底图时，旧道路文件会被拒绝。未实现将图优化的非刚性形变自动应用于导航栅格和站点，不能直接拿优化后的坐标替换现网坐标。
- 导航记忆队列上限 8，满时丢弃长期库采样并计数，不延迟控制。独立建图队列上限 128，若有丢弃则拒绝发布本轮地图。工作记忆目标 64，短时记忆 5。这是节点预算，不是进程内存硬上限。重访覆盖区时暂存最后一个重叠观测，遇到新位姿才打开数据库写入。此后为保持轨迹连续，写入该会话后续关键帧。库中保留压缩激光关键帧，不开启原始录包。磁盘可用空间不足 512 MiB 时中止长期写入，不清理任务、地图或返航数据。长期库没有自动归档或磁盘总量硬上限。

## 构建与运行

将 Ubuntu Noble 依赖包和 ROS Jazzy 的 ros-jazzy-rtabmap 0.23.14、ros-jazzy-libg2o、ros-jazzy-gtsam 用 dpkg-deb -x 解到一个专用目录。需要 C++17、PCL 1.14、Eigen3、OpenCV 4 的头文件和对应运行库。只链接 RTAB-Map Core，Jazzy 的 ROS 节点和中间件不进入 Lyrical 进程。构建器会将专用目录内的运行库复制到被忽略的本地缓存。未提供跨平台预编译文件。

```bash
export RTAB_ROOT=/tmp/as2-rt
bash ros2_ws/build-memory.sh -I/usr/include/pcl-1.14 -I/usr/include/eigen3
export AS2_RTAB_SURVEY=1
export AS2_MEMORY_DIR="$HOME/.local/share/as2-ros/memory-lab"
bash ros2_ws/run-offline.sh --lyrical nav-bench T01 T02 T01
python3 ros2_ws/check_memory.py "$AS2_MEMORY_DIR" --interrupt-copy
bash ros2_ws/run-offline.sh --lyrical nav-bench --gates detour T02
bash ros2_ws/run-offline.sh --lyrical nav-bench --gates reopen T02
```

检查每个用例工作目录的 memory.json。导航成功与记忆写入状态独立，必须单独检查 error、dropped、nodesAfter、joins、proximity。每个版本只保留最近写入会话的 session.txt、worker.log，最近运行的 status.json 和用于去重的 coverage.json。数据库检查工具以只读方式打开原库，异常退出测试只改临时副本。该测试不能代替硬件掉电实验。

## 道路执行

AS2_TUNNEL_NETWORK 可指定一个独占的、可写的绝对 JSON 文件路径。只在本地实验中使用。未启用该变量时，--gates 在 T02 独立工作目录生成专用网络。示例格式如下。

```json
{"revision":"替换为该地图版本哈希","nodes":[[0,0],[0,1.65],[1,0],[1,1.65]],"edges":[[0,1,"candidate"],[0,2,"open"],[2,3,"open"],[1,3,"open"]]}
```

每条双向短路段有一个中点检测区。两个端点按编号升序排列。每条边生成两个固定方向编号。候选支路由 Network.discover 登记，须有连续有效净空观测才可通行。四帧命中可临时封路，连续十二帧净空可恢复。无回波或前方遮挡不视为净空。closed 和 retired 不自动恢复，人工复核后转为 candidate。状态持久化采用临时文件和原子替换，运行中不要外部覆写。

拓扑模式接受节点附近的单目标任务。通过 SetRouteGraph、/route_server/DynamicEdgesScorer/adjust_edges 和 ComputeRoute 选路，再以实际中间站下发 FollowWaypoints。检查预览、每次平滑后的路径和下一周期指令。通行状态变化时阻止旧计划继续执行，需重新请求。保留 Smac、路径净空校验和 Collision Monitor。监测范围限于已标记的横截面，长隧道应分段。没有自动生成全矿井路网、自动删除隧道或网页审核流程。普通多站巡检不自动使用拓扑文件。

## 从优化图建图

AS2_RTAB_SURVEY=1 为隔离仿真选择 RTAB-Map 全局后端。该模式只启动一个建图器，不并行运行旧 Survey。为避免覆盖正式工作地图，评测用独立的 -rtab-lattice 缓存。重建使用未降精度的三维去畸变点云。栅格适配器保留原有高度区间和最近观测，调用 RTAB-Map occupancy2DFromLaserScan、LocalGridCache 和 OccupancyGrid。最终按全图优化位姿重新组装栅格，RTAB-Map transformLaserScan 把三维扫描转换到同一参考系，按原 6.5 cm 体素规格导出 PCD。原点用奇数个栅格宽度抵消库中半格边距，不平移观测。保存兼容性字段 algorithm=FAST-LIO2，并用 backend=RTAB-Map 区分图来源。

同时设置 AS2_MEMORY_DIR 时，按新版本号首次安装数据库，不覆盖已有数据库。未设置长期目录时，建图库只留在实验工作目录。初次建图请使用新的隔离目录并保留同一长期目录。旧缓存的 PCD 不提供历史位姿图。导航新增关键帧不会直接改变发布中的地图。下面命令以数据库快照导出未批准的独立候选版本。它拒绝未连通的图、旧版本、已有输出目录和导出不完整的地图。仍要单独检验重定位、路线一致性和通行性。

```bash
bash ros2_ws/run-offline.sh --lyrical nav-bench --export-candidate \
  /absolute/base-map "$AS2_MEMORY_DIR" /absolute/new-candidate
```

## Explore Lite 和变化验证

取 [m-explore-ros2](https://github.com/robo-friends/m-explore-ros2/tree/326cf8a0b487c34246bb8f3326afbcd69576dc60/explore) 指定版本的 explore 目录。构建脚本校验三个源文件摘要，离线编译原始 FrontierSearch，源码和二进制均不提交。

```bash
export EXPLORE_SRC=/absolute/m-explore-ros2/explore
bash ros2_ws/build-frontiers.sh
bash ros2_ws/run-offline.sh --lyrical nav-bench --frontier T01
bash ros2_ws/run-offline.sh --lyrical nav-bench --opening T02
bash ros2_ws/run-offline.sh --lyrical nav-bench --opening-live T02
bash ros2_ws/run-offline.sh --lyrical nav-bench --resume-exploration T12
bash ros2_ws/run-offline.sh --lyrical nav-bench --loss T01
bash ros2_ws/run-offline.sh --lyrical nav-bench --candidate-map /absolute/new-candidate T01
```

探索只产生候选目标，Mission 拥有导航句柄。一次 explore 请求只选择一个可预览的边界目标，仍需通过既有规划、净空和执行检查。不启动独立探索节点，不取消其他任务。已暂停的巡检可以暂存，探索到达后恢复到待确认状态。没有自动无限循环探索或网页控制入口。AS2_EXPLORE=1 时，旧墙后连续多束有效回波且有三个分离观测位置，才生成 openings.json 候选并请求下一次长期采样。定位丢失即丢弃未确认观测。候选不等于可通行，不能直接打开通道或批准地图。

## 独立冷启动检查

```bash
bash ros2_ws/run-offline.sh --lyrical nav-bench --check-registration \
  "$AS2_MEMORY_DIR" /absolute/new-output C-indoor C-handoff C-mines
python ros2_ws/check_open3d.py /absolute/new-output
```

批次名相对于隔离评测运行目录。启动样本在可通行区域随机选择，距离地图原点至少 1.5 m。原点重启单列。物理场景只负责产生测量，首帧在 Locator 之前截获。官方只读定位使用移除 opt_last_localization 的临时快照且清空初始位姿，单独记录全局回环和空间近邻。用独立进程运行 Open3D 0.20 的 FPFH、RANSAC、ICP 对照，只读扫描和地图。重复匹配不一致时拒绝。两种候选均不自动控制机器人。原地重启、持续跟踪、搬运和无先验首帧的结果不能相互替代。
