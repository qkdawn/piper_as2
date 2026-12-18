# 简化巡检入口

打开 http://127.0.0.1:8795/simulation#nav，选择已有地图和巡检点，点击开始。默认使用 Nav2，实时地形感知默认选中。暂停、继续、停止和人工接管沿用现有操作。

默认逐站调用 NavigateToPose，Smac 规划当前目标，MPPI Omni 跟踪。已有地图旁即使存在路网文件也不会自动启用 Route Server。路网实验需显式设置 AS2_NAV_ROUTE=1；原有隔离实验开关仍可复现已有结果。SCAN 保留在导航设置及示教路线选择中。

网页默认入口仍使用本机 Unitree 隔离仿真。http://127.0.0.1:8795/real 的连接设备入口用于现有真机遥控和传感器接入。真机页已有“导航巡检”面板，使用 GET /api/navigation/state 和 POST /api/navigation/control。通过现有 WebRTC uSLAM 字符串通道转发到机载 navigation.py，再依次调用官方 NavigateToPose。支持点选、指定或自由朝向、暂停继续、停止和返航。返航取开始任务时机载 TF 中的真实定位位姿。网页发布成功只表示已发送，机载 ack 与 Nav2 动作结果分别确认接收和执行。

独立桥接进程不启动导航算法、不发布速度、不加载地图。当前机载已安装并启动 as2-navigation.service 用户服务，未启动实机导航任务。巡检就绪需要现有 Nav2 执行进程、有效 map→base_footprint、当前地图身份和底盘速度接口。选择本机地图不会自动上传或加载机载地图，任务 mapId 必须与机载当前地图一致。现有机载状态缺少地图身份与 TF，因此显示未就绪。

服务配置位于 /home/unitree/as2_platform/config/navigation.env。AS2_NAV_PREFIX 指向已有 Nav2 ROS 前缀，AS2_NAV_MAP_ID 由实际定位地图的启动器提供。AS2_NAV_FREE_BT 指向已配置官方 PositionGoalChecker 的行为树。地图身份不得随意填写以绕过地图一致性检查。当前服务通过用户级 systemd 管理，源码位于 navigation-current 链接指向的独立发布目录。不会修改原建图服务。

本次真机只验证服务与 String 状态通道，没有验证机器人自主巡检、动态避障或速度下发。

本次验证覆盖前端构建、网页读取、现有导航接口及站点测试、无路网时直接导航行为树生成。未连接或控制真机，未进行新一轮巡检横评。
