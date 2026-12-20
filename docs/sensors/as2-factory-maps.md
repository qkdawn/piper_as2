# AS2 原厂地图只读验证

当前解码器位于 `onboard/perception/lidar/nav_vendor_maps.py`，仅匹配本机观察到的 JT128 格式。未接入导航发布器。下述空间编码来自静止对照，未经原厂接口规范确认。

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

末帧碰撞栅格有 7,685 个非空 XY 格，只有 2,644 个也被这 31 帧去畸变点云直接覆盖。静止时未重新观测到的格子可能在盲区或被遮挡。不能因缺失回波清空，也不能把所有非空格当成障碍。接入前需另行验证地面分离、机身回波、遮挡、旧点清除、运动时间对齐和动态障碍。
