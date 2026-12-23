# AS2 Lyrical 机载建图

适配机载已安装的 `~/.local/as2-rtab/0.23.14-01a28892/survey`。保留该目录及同级 `install/lib`，原生 `worker` 通过 RUNPATH 加载其中的 RTAB-Map 0.23 库。该进程使用标准输入和文件，不参与 DDS。采集、预览、回放、FAST-LIO2 和网页适配器的 ROS 接口使用 Lyrical。

- 94 域的两个适配器复用 `/uslam/client_command` 和 `/uslam/server_log`。与原厂 0 域之间的字符串转发由外部桥负责。
- 启动建图时，193 域独立读取 JT128 广播。Lyrical 前缀缺少 rosbag2，`record.py` 将两路原始 CDR 写入 SQLite 和 v3 metadata。包内沿用旧版话题别名，实际订阅为 `/as2_nav/lidar_points`、`/as2_nav/lidar_imu`。
- 预览和离线回放依次使用 195 域。两个服务共用原有 `logs/acquire.lock` 和 `maps`、`recordings`、`logs`。新 RTAB 版本保存在 `lyrical-rtab/versions`。首次生成时若原有版本目录存在，则复制到此处。

## 准备与部署

将本目录的脚本上传至 `~/as2_platform/lyrical-rtab/`，仅在该目录未被服务使用时执行。生成器先校验五份上游源码的固定摘要、每处补丁目标的唯一性和生成脚本的语法，再写入目标目录。其余九个机载程序和辅助文件逐一校验复制前后的摘要，未固定它们的发行版摘要。原始发行版保持原状。

```bash
cd ~/as2_platform/lyrical-rtab
python3 prepare.py
bash run.sh --check
```

依赖同级 `lyrical-env.sh`、`lyrical-lio/fastlio_mapping` 及 `navigation-current` 内的 JT128 驱动、标定表和 FAST-LIO 配置。为系统服务 `as2-onboard.service` 和用户服务 `as2-rtab-capture.service` 分别添加以下覆盖，保留后者已有的 `AS2_RTAB_CAPTURE=1`。

```ini
[Service]
ExecStartPre=
ExecStartPre=/bin/bash /home/unitree/as2_platform/lyrical-rtab/run.sh --check
ExecStart=
ExecStart=/bin/bash /home/unitree/as2_platform/lyrical-rtab/run.sh
```

验证时检查两项服务的 READY 和看门狗，分别查询 `as2map/status` 和 `as2rtab/status`，验证预览、采集、回放、PCD 与栅格的读取。静止测试只能验证单节点建图，闭环和补采融合需独立验证。

回退时先结束建图，备份当前地图指针与新增版本，仅撤销本次覆盖，分别重新加载 systemd 系统和用户配置，恢复原先启用和运行状态。旧服务仍按原路径枚举版本，新增版本需另行迁入才能用于旧服务补采。

## Lyrical 雷达建图的 DUFOMap 版本

只更新系统服务 `as2-onboard.service` 的 AS2MAP 入口。保留用户服务 `as2-rtab-capture.service`、原目录和 90-as2-lyrical.conf。新目录与原目录同级，使用已有的 94、193 和 195 域，继续共享采集锁。不要在启用了 visual-survey.json 的设备上安装此雷达专用包。

在仓库根目录执行 `python onboard/experiments/lyrical_rtab/prepare_dufo.py <新目录>` 生成服务文件。在 Linux 上用 GCC 13、ARM64 静态运行库及 liblzf、LZ4 头文件运行 `bash onboard/experiments/lyrical_rtab/build-dufo.sh <DUFOMap源码目录> <新目录>`。脚本核对 [DUFOMap 源码版本](https://github.com/Kin-Zhang/dufomap/tree/11325364c886e68d5e63de5c6ebfe40eec26e74d)，发布时保留上游许可证。使用 shared/memory_worker.cpp 针对设备已有的 RTAB-Map 0.23.14 构建 worker，沿用同机的 libpreview.so。独立 C++ 进程只接收已配准 XYZ 和射线原点。Ubuntu 20.04 系统 Python 负责 SciPy、栅格及地图导出，Lyrical Python 负责 ROS。OpenCV 缺失 LSD 时保留栅格原方向。

在新目录执行 `bash run-dufo.sh --check` 并核对文件摘要。在确认无采集、补采或导航任务后，持有 logs/acquire.lock，按上节覆盖格式将系统服务的 ExecStartPre 和 ExecStart 指向新目录的 run-dufo.sh，写入单独的 95-as2-dufo.conf。重新加载 systemd 并重启该服务。核对 MainPID 命令行、看门狗心跳以及 as2map/status 的 liveMapping 和 cleanupOptions。该覆盖独立于 onboard-current，机载管理页可能仍显示原发布包版本。

回退时同样先确认空闲并持有采集锁。只撤销本次添加的 /etc/systemd/system/as2-onboard.service.d/95-as2-dufo.conf，执行 `sudo systemctl daemon-reload` 和 `sudo systemctl restart as2-onboard.service`，核对进程恢复到原 lyrical-rtab 目录。已有地图、录包和补采服务保持原位。

### 独立地图对齐环境

Jetson Ubuntu 20.04 的系统 Python 为 3.8。可使用 `prepare_dufo.py <新目录> --isolated-alignment` 生成带独立墙线检测进程的版本。在机载 `~/as2_platform` 下为对齐进程准备独立环境。以下命令在新目录执行，预先放入核验过的 Linux aarch64 安装包。

```bash
cd ~/as2_platform/packages/as2-align-4.10.0.84
/usr/bin/python3 -I -m venv --without-pip env
/usr/bin/python3 -B -m pip --isolated install --no-index --no-deps --no-compile \
  --target "$PWD/env/lib/python3.8/site-packages" \
  numpy-1.24.4-cp38-cp38-manylinux_2_17_aarch64.manylinux2014_aarch64.whl \
  opencv_python_headless-4.10.0.84-cp37-abi3-manylinux_2_17_aarch64.manylinux2014_aarch64.whl
env/bin/python -I -B -c 'import cv2, numpy; cv2.createLineSegmentDetector(cv2.LSD_REFINE_ADV); print(cv2.__version__, numpy.__version__)'
```

仅在导出新地图时通过标准输入传递栅格。独立进程沿用 direction.py 的角度估计，不向 ROS、RTAB-Map 或系统 Python 注入库路径。墙线证据不足或检测进程失败时保持原方向。既有地图不重新写入。

如需从已部署的 95-as2-dufo.conf 切换，在采集空闲时按相同方式添加 96-as2-alignment.conf 指向新目录，保留 95 文件。回退对齐功能时只撤销 96 文件，重新加载 systemd 后重启 as2-onboard.service。
