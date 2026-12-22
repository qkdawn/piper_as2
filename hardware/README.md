# AS2 移动作业机器人

当前以 **AS2 EDU、无顶轨 Orin、标准版 PiPER 和机头双目** 的低位收纳方案为整理对象。它用于静态空间检查，尚无可加工图纸、额定载荷或整机防护验证。控制软件和运动仿真见[工作台主目录](../README.md)。

## 整机与子系统

在 `hardware/` 下执行 `uv run --locked python cad/transport.py`，打开 `build/as2_transport.html`。左侧展开各系统，勾选框控制整组或单个部件。灰色项没有独立几何。隐藏本体后，安装在本体上的其他系统仍然可见。

| 系统 | 现有模型与依据 | 待完成 |
| --- | --- | --- |
| AS2 原厂本体 | [机身与四足、原厂传感器和电池资料](references/README.md) · [现有计算平台 Orin](cad/orin.py) | 传感器和电池未单独拆模。计算单元外形、安装位置与前向插头净空待实测。 |
| 背部承载系统 | [导轨截面和安装基准](cad/assembly.py) · [主承载框架及机械臂安装底座](cad/transport.py) | 原厂导轨安装件、紧固方式和允许力矩待确认。导轨已有固定点不能直接当作外载安装孔。 |
| 机械臂作业系统 | [PiPER 与末端夹爪](references/piper/src/piper_description/urdf/piper_description.urdf) · [折叠姿态](cad/transport.py) | 腕部相机及支架待选型建模，需复核末端负载、线束和折叠空间。 |
| 前部感知系统 | [前视双目相机和机头支架](cad/expansion.py) | 当前为外形占位。卡扣、视野、标定和数据接口待核对。 |
| 能源与通信系统 | [供电与通信接口研究](docs/expansion.md#供电决策) | 低位方案尚未布置电源转换及配电、通信设备及天线、线束与连接器。 |
| 防护与收纳系统 | [可拆卸防护罩](cad/transport.py) · [防水、防尘和防腐蚀要求](docs/expansion.md#防水防尘防腐蚀) | 设备防护壳和机械臂收纳固定结构待设计。现有罩底部敞开，不承担密封或锁止功能。 |

**可选物资携带附件** 包含左右工具箱和滑座，单独控制显示。箱体、滑座防脱和偏载分析见[低位收纳与物资携带](docs/expansion.md#低位收纳与物资携带)。装载示例不代表额定载荷。

## 模型入口

在 `hardware/` 下使用 `uv run --locked python` 加表中的脚本和参数。生成文件位于 `build/`，不纳入版本管理。

| 用途 | 脚本 | 离线预览 | STEP 范围 |
| --- | --- | --- | --- |
| 低位整机 | [cad/transport.py](cad/transport.py) | `as2_transport.html` | `transport.step`，新增件及计算单元，不含原厂整机网格 |
| 无顶轨计算单元 | [cad/orin.py](cad/orin.py) | `orin.html` | `orin.step`，[外形与面板估模](docs/expansion.md#无顶轨计算单元) |
| 空背桥接板对照 | [cad/assembly.py](cad/assembly.py) | `as2_piper.html` | 仅桥接板占位 |
| 高位背架双目对照 | [cad/expansion.py](cad/expansion.py) | `as2_piper_expansion.html` | `expansion.step`，含高侧舱占位 |
| 高位机头双目对照 | `cad/expansion.py --head-stereo` | `as2_piper_expansion_head.html` | `expansion_head.step`，含高侧舱占位 |

整机同名 GLB 采用米制、Y 向上。URDF 保留原厂关节，以 AS2 的 `base_link` 为根，PiPER 名称加 `piper_` 前缀。读取时保留同目录 STL 和相邻的 `../references/`。URDF 不保存展示关节角。占位件只有显示几何，未定义惯量和碰撞体。

## 装配基准与对照方案

[原厂图纸和接口坐标](references/README.md)给出 AS2 双轨中心距 152 mm、PiPER 孔距 70 × 70 mm。[历史参数表](references/参数表/)保留三个版本。尺寸定型以原厂资料和实测为据。

低位方案的独立安装位姿见[布局与静态重心估算](docs/expansion.md#低位收纳与物资携带)。以下尺寸用于空背桥接板对照。

[装配源文件](cad/assembly.py) 中的 `RAIL_MID` 表示双轨顶面中心在 AS2 机身系中的位置，轴向与机身一致。初值 (−10, 0, 86) mm 由手册俯视图相对前后髋轴的位置和机背网格高度估算，待实测。导轨截面按手册简化。桥接板外包络暂取 110 × 172 × 8 mm，不含紧固结构。板顶面中心对准 PiPER 四孔中心，沿轨偏移由 `HOLE_CENTER_X` 控制，绕竖轴转角由 `YAW_DEG` 控制。零度时两机 +X 同向，PiPER 基座原点位于孔组中心前方 5 mm。

## AS2 × D2 底座估模

### PiPER 试装

运行 `uv run --locked python cad/d2_piper.py`，打开 `build/as2_d2_piper.html`。点击“网口”查看机身与 Orin 接线，取消短线勾选可查看两端接口。点击“安装面”并隐藏机械臂可查看底板孔位。取消“保留 Orin 与 35 mm 垫块”可看空背贴轨布局。同名 GLB 和 URDF 仅导出垫高方案。`build/d2_piper_plate.step` 是适配底板，`build/d2_piper.step` 是新增件，均不含原厂机身与臂网格。

沿用下述估模外形、导轨孔和镂空。为避开机背扩展口，将底板水平旋转 180°，V 形缺口朝前。PiPER 仍朝前，70 × 70 mm 孔组中心在轨心后 42 mm，无 D2 法兰。孔径沿用估值。此方案中 Orin 底面中心为 `rail_mid` 下 (−41, 0, 10) mm，较初版后移 64 mm。两侧垫高 35 mm 后板底与 Orin 间距约 5 mm。低位收纳方案另有后座板，不共用此位姿。

[AS2 手册印刷页 8](references/as2/manual-zh-v1.4.pdf#page=9)要求取下背部盖板。按俯视图中 140 mm 导轨比例估算，扩展口中心在轨心前约 100 mm，③ RJ45 在机身左侧，插头从上方插入。图中网线接用户电脑。模型中接至 Orin 的短跳线是布局假设，绿色线径暂取 6 mm，插头和接口高度为示意。未验证卡扣操作、实际弯曲半径、供电插头共存、紧固、承载或运动干涉。

### 原始 D2 参考件

在 `hardware/` 执行 `uv run --locked python cad/d2_adapter.py`。打开 `build/as2_d2_estimate.html` 旋转查看，浅灰为底板，蓝灰为 D2 侧法兰参考体。同名 STEP 保留两个实体，`build/as2_d2_plate_estimate.step` 仅含底板。该模型独立于 PiPER 装配，仅供布局研究。

依据 [Futurology 套件图](https://futurology.tech/cdn/shop/files/D2-plus-As2extensionpackage.jpg?v=1792163769) 和 [QUADRUPED 单臂小底板图](https://www.quadruped.de/media/image/product/2163/lg/unitree-adapter-base-kit.jpg)，两图视角相同。假设近侧三孔对应[导轨标注点](references/README.md)，按平行投影估算。在 1500 像素方图中，近侧孔心约为 (570,977)、(669,1040)、(768,1103)，对侧末孔约为 (996,929)。以像素向右、向下为正，沿轨 60 mm 对应 (99,63)，跨轨 152 mm 对应 (228,−174)。法兰相邻孔心差约 (148,94) 和 (132,−102)，折算约 90 × 90 mm。原点取双轨顶面中心，+X 朝图中夹爪，装车朝向未核实。

背面按对称补形，遮挡区保留实心。法兰中心偏移、板厚、孔径、沉孔、圆角及层间结构均为估计。图中无法确认固定方式、Orin 净空和载荷，不能用作加工图或直接安装依据。

## 技术路线

采用 **Python 3.12、CadQuery 2.8.0 和 uv**。自制零件和装配位置以 Python 源文件为准。使用 FreeCAD 审查 STEP 和制作工程图，使用现有 MuJoCo 环境检查运动干涉。详细比较见[工具选型与实测依据](docs/cad-selection.md)。

在本目录执行以下命令，按锁文件建立独立环境并检查 CAD 内核。

```powershell
$env:UV_CACHE_DIR = Join-Path $PWD "../../.cache/uv-cad"
uv sync --locked
uv run --locked python -c "import cadquery as cq; print(cq.__version__, cq.Workplane().box(1,1,1).val().isValid())"
```

## 从接口到交付

| 位置 | 内容与约定 |
| --- | --- |
| `references/` | 记录设备型号、图纸版次、实测基准和来源。保留第三方许可信息。 |
| `cad/` | 定义接口、零件和装配体。长度用毫米，角度用度。相同接口由零件与装配共享。 |
| `drawings/` | 保存工程图源文件。几何修改回到建模代码完成，重新导入后复核尺寸标注。 |
| `build/` | 存放可重建的 STEP、预览和仿真网格。正式加工交付使用同一修订版的 STEP、PDF 工程图与物料清单。 |

目录随内容创建。向仿真传递位姿时写明父子坐标系、原点与轴向，按目标格式转换单位。仿真网格用于空间检查，安装孔和螺纹尺寸需追溯到设备图纸或实测记录。
