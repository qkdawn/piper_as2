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
- [SCAN-Planner](https://github.com/wuyi2121/SCAN-Planner) 使用 ros2-community 分支，提交 d0b921c9b05a6d291d144d60882b2e0e88d2c0e0。构建脚本 `ros2_ws/build-scan.sh` 从本地 .cache/scan-planner 仓库提取源码，需要 Lyrical 环境、C++20、CMake、Ninja、patch 和 PCL 1.14。使用上游三维栅格、B 样条优化和闭环控制器，网页轨迹使用上游 optimal_list 采样。控制命令通过原速度平滑与碰撞监控。
- `ros2_ws/scan-reference.patch` 保留参考路径模式的全局曲线，末段继续更新进度。局部规划沿参考曲线前看 1.5 m，行进 0.5 m 后重规划。若前方参考段进入 SCAN 已膨胀的障碍区域，前视距离增加一个安全包络直径，让优化器有空间寻找绕行轨迹。目标占据检查、轨迹碰撞检查与独立碰撞监控仍启用。距终点 0.2 m 内沿已有轨迹收尾，对应上游优化器的最短新规划距离，到站精度单独判定。
- 示教路径分站送入 SCAN。普通点选目标仍用 Nav2 生成全局引导路径。选择 Nav2 备用模式时，示教路线转成二维巡检点并先预览，不能还原三维跟踪和自定义停留时长。Nav2 服务仍占用内存。
- 定位沿用已有点云定位和水平 map 校正。首次位姿关联、完整跨层重定位与楼梯步态能力需要分别验证。上游控制器在水平面发送全向速度和转向指令，不直接控制足端。记录高度不等于能上楼。

## 独立验证

从仓库根目录在 WSL 运行，使用互不覆盖的新目录。两条命令各自启动新的进程、动力学与定位实例。

```bash
bash ros2_ws/run-unitree.sh --teach-trial /tmp/demo/flat flat teach
bash ros2_ws/run-unitree.sh --teach-trial /tmp/demo/flat flat repeat
python3 ros2_ws/score_teaching.py /tmp/demo
```

评分需要 NumPy。平地可将 repeat 换成 interrupt、crossing、static、loops、loss（注入 ICP 拒绝并验证停车和重定位）。gate 场景先 teach 再 closed，ramp 和 stairs 先 teach 再 repeat。横穿使用移动箱体。台阶为 6 级、每级 4 cm，坡道升高 24 cm，水平长度 2.4 m。仅足端与支承上表面接触算正常支撑。凸脊共边需同时接触两个朝上的相邻面，接触法线须在两面法线构成的正锥内，撞立面和其他部位碰撞保留计数。评分中的 reportHz 来自任务状态记录，控制话题墙钟间隔另见 nav_bench 记录。

## 地图显示

网页在 map 坐标系按 0.065 m 分格，将地图点加回雷达高度后，与收到的实时三维预览点一起计算每格的 XYZ 算术平均值。体素按 [PCL VoxelGrid 的质心法](https://pointclouds.org/documentation/tutorials/voxel_grid.html)摆放，每个点权重相同，未观测区域不插值。显示转换保留原始 PCD、定位和规划数据。

巡检页显示当前 ICP 匹配分。悬停可查看上次全局搜索中最佳位置与其他位置的最高得分。分数衡量几何匹配程度，不代表位置正确的概率。对称环境中不同位置可能同分。
