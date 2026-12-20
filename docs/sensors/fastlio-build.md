# Lyrical 仿真用 FAST-LIO2

在 AS2-ROS2 的 Ubuntu 24.04 x86_64 中，从与[机载流程](onboard.md)相同的 Git 对象构建 ROS 2 节点。脚本使用 `git archive`，本地源码修改不会进入构建。只在仿真回环环境运行，不部署至机载设备。

## 构建

从仓库根目录执行。先按[离线验证](../development/testing.md)准备 Lyrical 前缀。已有 `.cache/fast-lio-as2` 和对应子模块时跳过源码下载。首次拉取使用以下命令。

```bash
git clone --no-checkout https://github.com/HesaiTechnology-Spatial-Perception/FAST_LIO_Hesai.git .cache/fast-lio-as2
git -C .cache/fast-lio-as2 checkout --detach 2783882405484c0c852eaffc3b07b26d1fff2556
git -C .cache/fast-lio-as2 submodule update --init include/ikd-Tree
```

已有 GCC 13、binutils、PCL 1.14、Eigen、Boost 和 FLANN 开发包时运行 `bash ros2_ws/build/build-fastlio.sh`。仅有 binutils 的精简环境可在临时目录解包编译依赖。下面的命令需要访问 Ubuntu 软件源，不安装系统包。

```bash
set -e
ws="$PWD/ros2_ws/build"
cache="$(mktemp -d)"
(
  cd "$cache"
  mkdir -p lists/partial pcl
  echo 'deb http://archive.ubuntu.com/ubuntu noble main universe' > local.list
  opts=(-o Dir::Etc::sourcelist="$PWD/local.list" -o Dir::Etc::sourceparts=-
        -o Dir::State::lists="$PWD/lists" -o Dir::Cache="$PWD" -o Acquire::Languages=none)
  apt-get "${opts[@]}" update
  apt-get "${opts[@]}" download {g++,gcc}-13-x86-64-linux-gnu libc6-dev linux-libc-dev \
    libgcc-13-dev libstdc++-13-dev libisl23 libmpc3 libmpfr6
  for deb in *.deb; do dpkg-deb -x "$deb" sys; done
  cd pcl
  apt-get "${opts[@]}" download libpcl-dev libeigen3-dev libflann-dev libboost1.83-dev \
    libpcl-{common,filters,kdtree,sample-consensus,search,octree}1.14
  for deb in *.deb; do dpkg-deb -x "$deb" dest; done
  export CXX="$cache/sys/usr/bin/x86_64-linux-gnu-g++-13"
  export LD_LIBRARY_PATH="$cache/sys/usr/lib/x86_64-linux-gnu"
  export PCL_ROOT="$PWD/dest/usr"
  bash "$ws/build-fastlio.sh" --sysroot="$cache/sys" -Wl,-rpath-link,/usr/lib/x86_64-linux-gnu
)
```

输出位于 `.cache/ros-lab/lyrical/fastlio/`，保留 `fastlio_mapping` 与同级 `lib/`。运行时使用离线入口提供的 ROS 库及回环 DDS，编译临时目录不再需要。

## 接口与限制

- 直接编译上游 laserMapping、preprocess 和 ikd-Tree。仿真仍用 `/cloud_registered_body` 导出点云，默认关闭 PCD 保存。回放录包时复用机载的体素滤波和保存服务，离线版只替换最终的二进制 PointXYZINormal 写盘，免装 VTK 和 OpenNI。
- 在仓库根目录运行 `bash ros2_ws/bench/run-offline.sh replay-map as2-data/recordings/<录包目录名>`。仅接受含 transfer.json 的单库录包，在 /dev/shm 创建临时快照并核验原件摘要，以只读方式回放。共享内存需能容纳单份录包。输出位于 `.cache/ros-lab/lyrical/runtime/maps/<任务名>-<随机后缀>/`，保留 fastlio.pcd 与 poses.json。回放与机载预览使用仓库 onboard/mapping/fastlio/fastlio.yaml。旧离线二进制需重新构建。
- 与 `onboard/mapping/fastlio/build-lio.sh` 一致，节点进程设置 `AS2_REPLAY_ONLY=1` 后，`/lidar_points` 和 `/lidar_imu` 订阅使用可靠传输，深度分别为 5 和 256。未设置时保留上游 SensorDataQoS。发布端也需采用可靠传输。
- JT128 输入的 x、y、z、intensity 为 float32，ring 为 uint16，timestamp 为 float64 秒，仿真紧排每点 26 字节。角速度单位 rad/s，帧头采用首点时间，IMU 须覆盖帧末。输出 `/Odometry` 为 camera_init 到 body，不能将未填写的 twist 当作实测速度。

## 仿真队列

更换轮询周期后需重新构建仿真节点。仅在设置 `AS2_REPLAY_ONLY` 时，输入队列每 1 ms 检查一次。其余情况保留 10 ms。

## 回环检查

在独立域 77 验证过大帧可靠传输和运动方向。使用 `config/jt128.yaml`、`common.imu_gyr_unit:=rad`、`mapping.extrinsic_est_en:=false`。构造三个相互垂直的平面，每面 128 × 128 点，间距 5 cm，各固定轴坐标为 3.5 m。每帧 49,152 点，共 1,277,952 字节。点时间均匀覆盖 0.1 秒，IMU 每 5 ms 提供重力 9.81 m/s² 和零角速度。前 10 帧静止，随后 14 帧点云沿 x 负方向逐帧平移 2 cm。

前三帧完成首扫、IMU 初始化和建树。实测其余 21 帧均收到时间戳相同的 `/Odometry` 与 `/cloud_registered_body`，末帧 x 为 0.27486 m，设定值为 0.28 m。该检查只验证接口、初始化和方向，瞬时起步和帧内静态点云不用于评价真实运动精度。
