# AS2 本机示教与巡检

本机 Windows 工作台配合 AS2-ROS2 WSL。只在独立网络命名空间运行，SDK2 和 ROS 2 只使用 lo。不要同时启动网页仿真和回归任务。

## 操作

1. 双击 `script/start-scan.cmd`，打开 [导航巡检](http://127.0.0.1:8876/simulation#nav)。在室内实验场选择「示教一号」。确认地图与当前场景一致。
2. 使用 SCAN-Planner，点击「开始自主巡检」。默认一圈。巡检点停留结束后自动继续。选择返回起点会沿原路线逆序返回。多圈示教会沿原路回起点，再开始下一圈。
3. 要录新路线，打开 [采集建图](http://127.0.0.1:8876/simulation#capture)，选择「示教巡检路线」，填写名称并开始示教。启用仿真控制后使用虚拟摇杆或 W、A、S、D 和 Z、C。松开停止，按需添加带停留时间的巡检点。结束并保存后等地图出现在列表中。
4. 在巡检页选择地图，查看路线、改名或删除。每个地图版本关联一条示教路线。暂停后可人工接管。阻断时应检查现场，在清障后点击继续。停止按钮结束当前任务。
5. 双击 `script/stop-scan.cmd` 关闭本启动器创建的仿真和网页服务。

## 实现范围

- 仿真继续使用 Unitree MuJoCo C++ PhysicsLoop、SDK2、HG 力矩接口和现有 AS2 行走策略。前端使用 FAST-LIO2 同步的去畸变点云和位姿。建图、点云定位与运动控制不读取评分真值。网页模型姿态和离线评分单独读取仿真状态。
- 示教记录 map 坐标系下的时间、XYZ、横滚、俯仰和航向。路点以 0.25 m 或 0.35 rad 提取，手动巡检点和终点始终保留。route.json 中 map 字段绑定地图摘要。与三维 PCD、导航栅格共同保存。
- [SCAN-Planner](https://github.com/wuyi2121/SCAN-Planner) 使用 ros2-community 分支，提交 d0b921c9b05a6d291d144d60882b2e0e88d2c0e0。构建脚本 `ros2_ws/build-scan.sh` 从本地 .cache/scan-planner 仓库提取源码，需要 Lyrical 环境、C++20、CMake、Ninja 和 PCL 1.14。使用上游三维栅格、B 样条优化和闭环控制器，网页轨迹使用上游 optimal_list 采样。控制命令通过原速度平滑与碰撞监控。
- 示教路径分站送入 SCAN。普通点选目标仍用 Nav2 生成全局引导路径。选择 Nav2 备用模式时，示教路线转成二维巡检点并先预览，不能还原三维跟踪和自定义停留时长。Nav2 服务仍占用内存。
- 定位沿用已有点云定位和水平 map 校正。首次位姿关联、完整跨层重定位与楼梯步态能力需要分别验证。上游控制器在水平面发送全向速度和转向指令，不直接控制足端。记录高度不等于能上楼。

## 独立验证

从仓库根目录在 WSL 运行，使用互不覆盖的新目录。两条命令各自启动新的进程、动力学与定位实例。

```bash
bash ros2_ws/run-unitree.sh --teach-trial /tmp/demo/flat flat teach
bash ros2_ws/run-unitree.sh --teach-trial /tmp/demo/flat flat repeat
python3 ros2_ws/score_teaching.py /tmp/demo
```

评分需要 NumPy。平地可将 repeat 换成 interrupt、crossing、static、loops。gate 场景先 teach 再 closed，ramp 和 stairs 先 teach 再 repeat。横穿使用移动箱体。台阶为 6 级、每级 4 cm，坡道升高 24 cm，水平长度 2.4 m。仅足端与支承上表面接触算正常支撑，撞立面和其他部位碰撞保留计数。评分中的 reportHz 来自任务状态记录，控制话题墙钟间隔另见 nav_bench 记录。
## 地图显示

网页显示网格在 map 坐标系固定，步长 0.065 m。先加回地图记录的雷达高度，再将各坐标向下取整到所属格，按 (索引 + 0.5) × 步长放置立方体。实时观测和保存地图采用相同格心，同格重复采样只显示一次。未观测区域不插值。此转换仅作用于渲染副本，PCD、定位匹配、SCAN 局部占据体素和导航栅格各自保持原始精度。

该做法与 [SCAN GridMap::indexToPos](https://github.com/wuyi2121/SCAN-Planner/blob/d0b921c9b05a6d291d144d60882b2e0e88d2c0e0/src/planner/plan_env/include/plan_env/grid_map.h#L423-L429) 和 [Open3D VoxelGrid](https://www.open3d.org/docs/release/python_api/open3d.geometry.VoxelGrid.html) 一致。若需要核查原始表面形状，优先查看原始点云。[PCL 的体素降采样](https://pointclouds.org/documentation/tutorials/voxel_grid.html)使用格内质心，适合减少点数并保留表面形状。
