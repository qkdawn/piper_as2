"""Render an annotated occupancy preview. The PGM remains untouched."""

import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def render(folder):
    meta = json.loads((folder / "trajectory.json").read_text())
    grid = json.loads((folder / "grid.json").read_text())
    pixels = np.asarray(Image.open(folder / "map.pgm"))[::-1]
    image = Image.new("RGB", (1100, 1040), "#f6f8fa")
    draw = ImageDraw.Draw(image)

    def text(x, y, value, size=22, color="#142e40", bold=False):
        font = ImageFont.truetype("msyhbd.ttc" if bold else "msyh.ttc", size)
        draw.text((x, y), value, font=font, fill=color)

    draw.rectangle((0, 0, 559, 1040), fill="#b6c6cf")
    image.paste(Image.open(folder / "grid.png"), (30, 80))
    res = grid["resolution"]

    def screen(x, y):
        px, py = (np.array([x, y]) - grid["origin"]) / res
        return (30 + 5 * px, 80 + 5 * (grid["height"] - py))

    xy = np.array([r["map_T_sensor"] for r in meta["poses"][: meta["map_scans"]]])[:, :2, 3]
    path = [screen(*p) for p in xy]
    draw.line(path, fill="#007a78", width=4, joint="curve")
    for i, p in enumerate(xy):
        x, y = np.floor((p - grid["origin"]) / res).astype(int)
        if pixels[y, x] != 254:
            a, b = path[i]
            draw.ellipse(
                (a - 6, b - 6, a + 6, b + 6),
                fill=("#d94b29" if pixels[y, x] == 0 else "#f4b52c"),
                outline="white",
                width=1,
            )
    for (x, y), label, offset in [(path[0], "A", (-26, 20)), (path[-1], "B", (-22, -26))]:
        draw.line((x, y, x + offset[0], y + offset[1]), fill="#19615e", width=2)
        x += offset[0]
        y += offset[1]
        draw.ellipse((x - 14, y - 14, x + 14, y + 14), fill="#007a78")
        text(x - 7, y - 13, label, 18, "white", True)
    draw.line((44, 975, 144, 975), fill="#142e40", width=4)
    text(157, 957, "1 m", 20)
    text(35, 25, "↑ +Y     → +X", 20)
    text(608, 60, "AS2    /    真实录包    /    01", 20, "#007a78", True)
    text(605, 112, "二维占据栅格地图", 43, bold=True)
    text(609, 193, "5.00 × 8.60 m   ·   每格 5 cm", 24)
    text(609, 241, "100 × 172 格   ·   Nav2 离线加载通过", 20, "#465e70")
    draw.line((609, 308, 1045, 308), fill="#b6c6cf", width=2)
    for j, (label, col, k) in enumerate(
        [
            ("重复观测到障碍", "#1c2f3d", "occupied"),
            ("地面空闲", "#f8f9f5", "free"),
            ("未知或证据不足", "#b6c6cf", "unknown"),
        ]
    ):
        y = 353 + j * 64
        draw.rectangle((610, y, 639, y + 29), fill=col, outline="#8a9dab")
        text(658, y - 3, label)
        text(927, y - 3, f"{grid['cells'][k]:,} 格", 21)
    draw.line((609, 557, 1045, 557), fill="#b6c6cf", width=2)
    text(609, 596, "轨迹核对", 28, bold=True)
    text(609, 659, "A  起点     B  停稳位置     绿色为估计轨迹", 20, "#007a78")
    text(609, 716, "●  红色标记   %d 帧落在占据格" % grid["path_cells"]["occupied"], 21, "#be4125")
    text(609, 765, "●  黄色标记   %d 帧落在未知格" % grid["path_cells"]["unknown"], 21, "#94600a")
    draw.rectangle((608, 846, 1050, 976), fill="#f8e9de")
    text(627, 863, "仅供离线规划验证", 23, "#913c1d", True)
    text(627, 913, "现场核对障碍物和机体外参后再联调。", 20, "#70422f")
    image.save(folder / "navigation.png")


if __name__ == "__main__":
    render(Path(sys.argv[1]))
