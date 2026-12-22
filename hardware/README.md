# AS2 与 PiPER 硬件集成

本目录维护宇树 AS2 与松灵 PiPER 的机械接口、装配设计和加工资料。控制软件和运动仿真见[工作台主目录](../README.md)。当前已有整机布局模型，尚无可加工图纸。

## 查看整机装配

无顶轨 Orin 计算单元可单独生成。在 `hardware/` 执行 `uv run --locked python cad/orin.py`，打开 `build/orin.html` 旋转查看，或导入 `build/orin.step`、`build/orin.glb`。外形和前面板为[参考图估算](docs/expansion.md#无顶轨计算单元)，不含内部电路和固定件。

低位收纳和左右工具箱见[运输布局与重心估算](docs/expansion.md#低位收纳与物资携带)。在 `hardware/` 执行 `uv run --locked python cad/transport.py`，打开 `build/as2_transport.html`，可分别隐藏收纳罩和工具箱。此方案没有高侧舱和后雷达。

带机载 Orin、供电、通信及感知选件的[背负布局方案](docs/expansion.md)单独生成，执行 `uv run --locked python cad/expansion.py`，打开 `build/as2_piper_expansion.html`。下文保留低位空背对照。

在 `hardware/` 下按下文建立环境后执行 `uv run --locked python cad/assembly.py`。生成结果位于 `build/`，不纳入版本管理。

- 双击 `as2_piper.html` 离线旋转、平移和缩放。浅灰为 AS2，蓝色为标准版 PiPER，橙色为估算导轨和桥接板占位件。
- `as2_piper.glb` 可独立导入三维软件，采用米制、Y 向上。它和 HTML 使用同一展示姿态。
- `as2_piper.urdf` 保留原厂内部关节，以 AS2 的 `base_link` 为根，机械臂名称加 `piper_` 前缀。读取时保留同目录导轨 STL 和相邻的 `../references/`。URDF 不保存展示关节角。占位件只有显示几何，未定义惯量和碰撞体。

[装配源文件](cad/assembly.py) 中的 `RAIL_MID` 表示双轨顶面中心在 AS2 机身系中的位置，轴向与机身一致。初值 (−10, 0, 86) mm 由手册俯视图相对前后髋轴的位置和机背网格高度估算，待实测。导轨截面按手册简化。桥接板外包络暂取 110 × 172 × 8 mm，不含紧固结构。板顶面中心对准 PiPER 四孔中心，沿轨偏移由 `HOLE_CENTER_X` 控制，绕竖轴转角由 `YAW_DEG` 控制。零度时两机 +X 同向，PiPER 基座原点位于孔组中心前方 5 mm。

## AS2 × D2 底座估模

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

## 首件设计

[AS2 EDU 硬件与传感器参数表](references/参数表/)保留了三个历史版本。设计尺寸请核对原厂资料和实测记录。

参见[原厂图纸、三维模型与接口坐标](references/README.md)。AS2 双导轨中心距为 152 mm，标准版 PiPER 的安装孔距为 70 × 70 mm。先按桥接板布局，保留背部扩展口。固定方式、螺纹归属和承载条件需在加工前核实。
