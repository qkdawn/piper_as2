"""Generate a local paired-pose plot without embedding raw scans."""
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont


def plot(folder):
    data = json.loads((folder/"seed-audit.json").read_bytes())
    pairs = [(v["single_last"]["xy"], v["single_cold"]["xy"]) for v in data["rows"]
             if "xy" in v["single_last"] and "xy" in v["single_cold"]]
    if not pairs:
        raise ValueError("no matched pairs")
    im = Image.new("RGB", (1000, 472), "white")
    draw = ImageDraw.Draw(im)
    font = ImageFont.truetype("msyh.ttc", 20)
    title = ImageFont.truetype("msyhbd.ttc", 28)
    draw.text((46, 26), "同一帧点云，更换配准初值", font=title, fill="#173248")
    draw.text((46, 76), f'{len(pairs)} 组配对   /   位置间距中位数 {data["seed_single"]["median_distance"]*100:.2f} cm',
              font=font, fill="#45607a")
    for x, label, color in [(620, "末帧初值", "#0b837d"), (794, "冷启动初值", "#9349c2")]:
        draw.ellipse((x, 50, x+16, 66), fill=color)
        draw.text((x+25, 43), label, font=font, fill=color)
    coordinates = [p for pair in pairs for p in pair]
    cx, cy = [(max(v)+min(v))/2 for v in zip(*coordinates)]
    scale = min(830/(max(p[0] for p in coordinates)-min(p[0] for p in coordinates)+.04),
                228/(max(p[1] for p in coordinates)-min(p[1] for p in coordinates)+.04))
    def screen(x, y):
        return 536+(x-cx)*scale, 264-(y-cy)*scale
    for i in range(-10, 11):
        u = (round(cx*20)+i)/20
        v = (round(cy*20)+i)/20
        x, y = screen(u, v)
        if 100 <= x <= 964:
            draw.line((x, 136, x, 396), fill="#dce5ee", width=2)
            draw.text((x, 414), f"{u:.2f}", anchor="mt", font=font, fill="#49627b")
        if 136 <= y <= 396:
            draw.line((100, y, 964, y), fill="#dce5ee", width=2)
            draw.text((83, y), f"{v:.2f}", anchor="rm", font=font, fill="#49627b")
    for a, b in pairs:
        draw.line([screen(*a),screen(*b)], fill="#a4bacc", width=2)
    for a, b in pairs:
        for pos, color in [(a, "#0b837d"), (b, "#9349c2")]:
            x, y = screen(*pos)
            draw.ellipse((x-8,y-8,x+8,y+8),fill=color,outline="white",width=2)
    draw.text((950, 445), "地图 X / Y（米）", font=font, fill="#49627b", anchor="rm")
    im.save(folder/"seed-audit.png")


if __name__ == "__main__":
    plot(Path(sys.argv[1]))
