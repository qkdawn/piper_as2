# AS2 办公室二维地图离线实验

适用于 record-c1cb0fde19f1 的已配准数据。固定范围 294 × 296，原点 (−3.5, −2.5)，分辨率 5 cm。只读历史输入，在空的实验目录中执行，输出不得覆盖原始地图。未接入真机采集、导航服务或默认参数。

## 复现

使用 Python 3.10、NumPy 1.26.4 和 [DUFOMap](https://github.com/KTH-RPL/dufomap) 1.1.1。ROOM 目录包含 evidence.npz（pos、G、offset）、frames.npy（时间和点数）和 frames.bin（逐帧 XYZ float32）。位置和重力变换必须来自同一次处理。PCD 缺少逐帧射线原点，不能代替这些输入。

```sh
python "$REPO/script/experiments/terrain_replay.py" "$ROOM" office.bin
```

第二步在 Linux 使用 C++17、Eigen 3、[OctoMap](https://octomap.github.io/) 1.9.7 和 [Patchwork++](https://github.com/url-kaist/patchwork-plusplus/tree/3e6903a1d5537a4cc2ace897b0bbb98a92d6014c) 的 C++ 核心。PP 指向包含 patchwork 子目录的实验依赖目录，子目录含 patchworkpp.cpp、plane_fit.cpp 及其头文件。使用小端平台，输出写入当前目录。

```sh
g++ -std=c++17 -O3 -I/usr/include/eigen3 -I"$PP" \
  "$REPO/script/experiments/terrain_octomap.cpp" \
  "$PP/patchwork/patchworkpp.cpp" "$PP/patchwork/plane_fit.cpp" \
  -loctomap -loctomath -o terrain_octomap
./terrain_octomap office.bin
```

DUFOMap 按 0.05、0.05、2 配置生成动态掩码。Patchwork++ 沿用房间测试的 0.41 m 传感器高度和 0.05 m 种子及平面距离参数。逐帧保留完整点序分割，融合前剔除动态点与量程外点。地面点仅更新射线穿过的体素，非地面终点标为占用，同帧每体素最多更新一次，命中优先。office.ot 保存完整概率树。

## 输出与边界

以历史地图的地面高度零点为基准，按体素中心高度取列。只要有占用就投影为占用，否则有空闲证据才投影为空闲，其余保持未知。每项输出 PGM 和 YAML。

- office-static 使用 0.10–1.20 m。
- office-low 使用 0.065–0.62 m，仅用于高度对照，不能代表完整机身净空或复现实时 CMU 的全部行为。
- office-support 在 office-static 基础上要求同格至少有一个通过筛选的地面点，否则空闲改为未知。此条件仅用于对照，不能验证支撑强度、连续地面或整列净空。

2026-12-18 离线复测使用固定机身位姿 (−0.488948, −0.474259, −1.35852 rad) 和同一份实时障碍层快照。独立 ROS 域仅启动 Nav2 planner_server，采用原 FreeHeading 和 1.245 × 0.912 m 保护轮廓。分别请求 A (1.02, −0.94)、B (−1.475, −0.675)、C (2.775, −0.825)、D (3.175, 0.375)、E (4.22, 0.11)。CMU 和 Patchwork++ 多帧投票均为 2/5，static、low、support 分别为 5/5、1/5、5/5。仅验证独立全局规划，未验证连续巡航、误清障碍或实际通行。
