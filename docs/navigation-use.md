# 网页巡检部署与使用

本机入口为 http://127.0.0.1:8796/real。连接 AS2 后，在导航巡检面板选择已保存的真实地图。网页会通过现有 WebRTC uSLAM 通道上传同坐标系的二维栅格、原始 PCD 和配准元数据，然后请求机载加载。支持单点、多点、暂停继续、停止、人工接管及按启动位姿返航。

## 当前部署

机载独立 user 服务为 as2-navigation.service，源码由 navigation-current 指向不可变发布目录。沿用已有固定 SSH 别名与有线源地址。发布前校验全部文件 SHA256、冻结导航参数及官方运动原语，激活时保存实际已安装 unit、旧链接和服务状态，失败自动恢复。原建图服务保持独立。

部署入口为 script/deploy-navigation.py 的 --prepare、--deploy、--rollback。原始地图和发布目录不会被直接覆盖。现有 config/navigation.env 保留。AS2_NAV_PREFIX 使用既有 Lyrical 1.5.2 安装。AS2_NAV_PARAMETERS 默认取发布目录的 navigation.yaml，并校验 navigation.yaml.sha256。

导航配置由当前 tracking.configure 与普通导航行为树生成器冻结，未加入 Route Server、SCAN、AMCL 或新的定位算法。控制器权重、轮廓和安全源保持该配置，真实部署只迁移路径、时钟与接口。FAST-LIO 采用现有前端配置覆盖值，完整配置和来源摘要保存在 fastlio.yaml、configuration.json。CMU 使用原始源码在 ARM 编译，与 x64 使用同一批真实点云做过分类一致性检查。

## 接入流程

- 机载启动原传感器时基适配与 FAST-LIO，依次接入实测重力参考、现有 Locator 和 CMU。
- 原始点数据不改写，共用固定 header 时间偏移。逐点时间保持原始精度。
- 地图传输校验 SHA256、原点和分辨率，底向上像素转换为标准 PGM。三维地图保留原始字节，定位高度转换只作用于内存副本。
- Locator 使用当前测量的重力方向，沿用原有全局搜索、跟踪和失效处理。历史地图转换矩阵仅作为来源依据，不用作冷启动位姿初值。
- 得到当前地图的定位与实际 map→base_footprint 后自动启动原生 Nav2。原生生命周期和动作服务均就绪才显示可巡检。
- 底盘接口启动时只监听。用户开始的任务被 Nav2 接受后，才允许最终 Collision Monitor 速度转到原厂 API。没有用户任务时不发送零速、停车或其他动作请求。

历史“办公室实采地图（原始配对）”已导入目录，ID 为 c471878be932450596e91e3b591428ba。二维、三维原始文件 SHA 保留，registration.json 保存坐标及高度依据。该地图是历史数据，当前现场由操作者自行判断。

## 已验证与缺口

已验证真实原始传感器→FAST-LIO→Lyrical 数据通路、CMU ARM/x64 分类一致性、原生依赖、发布摘要、本机任务接口和模拟 SDK 请求，以及网页刷新任务恢复。未由助手发送真机运动或动作指令。实际行走、到站、动态避障和底盘动作响应由操作者通过网页测试。

真实 AS2 机身至 JT128 IMU 安装外参仍未获得可靠依据。现有 TF、模型及机载配置没有提供该变换。AS2_NAV_BASE_FROM_BODY 对应 base_footprint→FAST-LIO body 的 xyz+xyzw；不得以仿真值或其他机型参数代填。缺失时仍能加载地图、接收传感器和运行点云匹配，但不会声称已得到机身位姿或启动依赖该位姿的 Nav2。
