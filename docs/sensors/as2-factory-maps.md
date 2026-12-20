# AS2 原厂地图与 Nav2 地形层

当前解码器位于 `onboard/perception/lidar/nav_vendor_maps.py`，仅匹配本机观察到的 JT128 格式。原厂域只读，导航域通过 `/as2_nav/terrain` 和 `/as2_nav/blockers` 向局部和全局 Nav2 插件提供同一采样时刻的快照。下述空间编码来自静止对照，未经原厂接口规范确认。

| 话题 | ROS 类型 | 实测帧和格式 |
|---|---|---|
| /utlidar/height_map_array | unitree_go/msg/HeightMap | body，128 × 128，5 cm，原点 (-3.2, -3.2) |
| /utlidar/collision_grid | nav_msgs/msg/OccupancyGrid | body_voxel_rgb24_v1，128 × 128，5 cm，每格 3 字节 |
| /utlidar/voxel_map_compressed | unitree_go/msg/VoxelMapCompressed | odom，128 × 128 × 38，5 cm，原点随帧读取 |

三路约 10 Hz。高度图和碰撞栅格通过机载 Foxy 读取。Foxy 的 Python 消息包缺少 VoxelMapCompressed，验证时根据宇树 SDK2 的 `include/unitree/idl/go2/VoxelMapCompressed_.hpp` 用 Cyclone DDS 直接只读订阅 `rt/utlidar/voxel_map_compressed`。类型为 `unitree_go::msg::dds_::VoxelMapCompressed_`，按顺序为 double stamp、string frame_id、double resolution、double origin[3]、unsigned short width[3]、unsigned long long src_size、sequence<octet> data。字段名不带尾下划线。使用原始 LZ4 块，解压后严格检查 77,824 字节。

## 坐标与对照方法

- 三路地图与 cloud_deskewed 按源时间四舍五入到毫秒取交集，选择最近的 robot_pose。验证期间机身平移读数不变。运动时需使用源时间插值，不能外推本次静止结果。
- 三维地图按高位优先展开为 [z,y,x]，x 最快。对 odom 点执行 floor((点 − 当前帧原点) / 0.05)，只统计范围内去重后的体素。
- 碰撞栅格先按 [y,x,3] 读取原始字节。把三字节视为大端 24 位字，最低位对应最低层。验证假设为使用完整姿态的逆变换将 odom 点转入原厂 body，原点 (-3.2, -3.2, -0.60) m，三轴各 5 cm。Z 下界来自实测推断。原厂 body 不能直接等同于导航域的雷达 body 或 base_footprint。
- 高度图 1e9 为无效值。把体素中心投影到原厂 body 后，检查每个有效高度是否与同一 XY 格中的某个体素中心相差小于 0.1 mm。高度可落在物体表面，不能直接视作地面。

## 31 组静止数据

当帧有效去重激光体素中，三维地图和碰撞栅格能对应的比例中位数分别为 99.31% 和 94.31%。有效高度与体素中心对应的比例中位数为 99.97%。这些是输入间的一致性指标，不代表避障准确率。

末帧碰撞栅格有 7,685 个非空 XY 格，只有 2,644 个也被这 31 帧去畸变点云直接覆盖。静止时未重新观测到的格子可能在盲区或被遮挡。不能因缺失回波清空，也不能把所有非空格当成障碍。静止对照不能验证运动中的遮挡、原厂历史清除延迟和动态障碍物。

## 原生地形图层

在机载 Lyrical 环境中运行 `bash build-layer.sh /绝对路径/libas2_layer.so`。独立的三维体素读取程序用 `bash build-voxel.sh /绝对路径/voxel_reader` 构建，需要机载 Cyclone DDS 的 idlc、开发头和运行库。构建脚本与源文件都在 `onboard/perception/lidar`。二进制通过部署工具的 inputs 清单提供，沿用基线的标定文件、URDF 和 17 个网格。插件通过进程私有的 ament 索引加载，不修改系统 ROS 安装。

- `nav_factory.py` 发布与去畸变帧同源时间插值的原厂位姿。地图、关节和姿态先在原厂时间域对齐，最后用与里程计相同的偏移发布。坐标转换用采样时间的 TF。
- 每个近身占用体素在内部取 27 个样本，与当前关节角下的各连杆网格比对。这个近似不能分离同一体素内的机身与外物。预筛选使用关节变换后的网格包围盒。31 个 URDF 碰撞体与 17 个网格的包围盒共同给出当前姿态的上边界，不设固定净空下限。项目的 Nav2 投影根据原厂栅格分辨率和姿态计算体素沿重力方向的覆盖区间，结合高度图与邻近地面支撑判断，不再用旧 CMU 的 6.5 cm 格心判据。与地面层接触又无法确定高度的占用保持未知，明确分离或更高的障碍优先。未知不会清空静态地图，也可能使低矮障碍不再显示为致命格。未验证连续坡道、极端步态或额外负载。
- 局部 `as2::TerrainLayer` 订阅 `/as2_nav/terrain`。在有体素支撑的有效高度图表面，以四邻域最大上升坡角占直角的比例生成 0～99 代价，较高的一侧承担代价。分离的悬空物和明确的近身障碍仍为 100。缺测区不插值，不清空行走轮廓。坡度分级参考 [dog_slam 的 TraversabilityLayer](https://github.com/ypat999/dog_slam/blob/3efa82142b5baf41309650994b712986292305d1/LIO-SAM_MID360_ROS2_PKG/ros2/src/traversability_layer/src/traversability_layer.cpp#L1270-L1359)，未采用其步高、角度阈值或轮廓清空策略。
- 全局 `as2::BlockageLayer` 订阅 `/as2_nav/blockers`。仅当从地面连续占用的体素柱和高度图相符时，才对静态底图增加代价。达到当前模型躯干下沿的阻塞为 100，低于下沿的按相对高度分级。全局规划可能穿过低物、悬空物或观测不完整的区域，局部 MPPI 仍会检查这些障碍并可能停车。全局路径不代表已验证可行走。
- 两个图层都插在膨胀层之前，按 5 cm 栅格快照重投影，保留 100 作为致命障碍，把 0～99 映射到 Nav2 的 0～252。全局图层不打开静态未知格。每次更新覆盖新旧范围，障碍优先，不清除静态墙体。零位串不提供空闲证据。沿用代价地图的 TF 容差判断新鲜度，过期不会自动刷空障碍。未添加 STVL 或第二份持久体素地图。
- 通过两个 costmap 的实际订阅、`/as2_nav/perception`、`/scan` 和导航运行目录的 `nav2.yaml` 核对。独立手动避障扫描和定位仍使用原厂去畸变点云。

## 双路运行与三路对照

正式导航只读取 collision_grid 和 height_map_array。源时间允许 1 微秒的浮点换算误差，丢失任一输入时不复用旧帧拼接。全零格和高度哨兵不能独立证明无障碍。机身模型与地形计算共用插值关节，地形不会使用未过滤帧。

在发布目录的 Lyrical 环境中，可独立创建 `nav_terrain.Maps(Path.cwd(), verify_volume=True)`。从 latest 取出的五元组是源时间、高度、碰撞位、完整体素及原点。调用 `nav_terrain.verify_volume` 时配对同一源时间的 vendor_pose、安装矩阵、模型和插值关节。结束后调用 close()。此路径需要 voxel_reader，正式双路不启动它。三维体素按原厂姿态投影，保留原始中心高度，补充未匹配的碰撞格，仅供对照。

机载 36 组输入轮换执行顺序，去掉前两组预热，双路计算耗时中位数 12.64 ms，三路 31.70 ms，单路以最接近站立面的有效体素估计地面时为 14.37 ms。统计不含通信、解压与 Nav2 刷新。双路减少计算负担，同时丢失了部分完整体素图独有的占用。当前静止场景无法证明哪一路更接近实际通行边界，也未测得原厂对移走物体的清除时间。

## 巡检工作台

二维图叠加全局路径、局部代价图和 MPPI 最优轨迹。局部图按原网格分辨率传输五类显示值，接收端核对尺寸、解压格数和类别。压缩后的字节数不参与地形判定。

三维窗口显示机身过滤后的激光点云采样，每帧最多 1024 点。彩色线取自 Nav2 的 candidate_trajectories，保留原生颜色，白线为最优轨迹。候选轨迹按机身坐标系绘制在水平面上。控制器仍在二维代价图上校验足迹。空闲、数据过期或控制器未发布时不补画预测。
