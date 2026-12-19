# Lyrical 导航验证入口

只在 AS2-ROS2 的本机 Cyclone DDS 回环运行。批量进程使用域 76 和独立工作目录，并同时锁定域 75，避免与网页仿真或原有检查并发。以仓库根目录为起点，先准备[锁定的 Lyrical 依赖](ros2-offline.md)和室内场 SLAM 地图。批量测试不接入设备或网页控制权。

## 复现

```powershell
$launch = @('-d','AS2-ROS2','--exec','bash','ros2_ws/run-offline.sh','--lyrical','nav-bench')
wsl.exe @launch --repeat 2 T02 T04
wsl.exe @launch --handoff T09 T10
wsl.exe @launch T01 T02 T03 T04 T05 T06 T07 T08 T08-medium T08-narrow T11 T12 T13 T14
wsl.exe @launch --candidates T03
wsl.exe @launch --scaling 3 --reason "Test inflation gradient in constrained corridor" --repeat 2 T08-narrow
```

每次打印批次目录。结果位于 `.cache/ros-lab/lyrical/bench/runtime/<批次名>`。批次内保存启动选项、Git 版本、依赖锁和源文件摘要、每次启动的 YAML、地图原件与指纹、预览代价图、日志、轨迹和报告。单例异常不会跳过后续用例，存在未通过项时批次退出码为 1。使用 `wsl.exe @launch --restore <批次名>` 在源码及锁摘要一致时重跑选项，输出新批次。需同时核对地图 id，切换地图后不能直接比较。用 `--profile C` 取消候选参数，工作台不会读取实验覆盖。MPPI 采样和 WSL 调度仍可能有波动。

## 判断结果

记录起点、终点、朝向、地图版本和传感器快照。分别统计定位、规划、控制和到站结果。对比规划参数时保持其余输入不变。仿真与真实硬件的轮廓与坐标约定见[轮廓核验](as2-envelope.md)和[机载导航](navigation-architecture.md)。
