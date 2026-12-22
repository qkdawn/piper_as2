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
