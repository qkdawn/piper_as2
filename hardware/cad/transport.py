"""Stationary, unloaded gripper. No motion commands or load ratings."""

import math

import cadquery as cq
from trimesh.viewer.notebook import scene_to_html

import orin
from assembly import build
from expansion import box, expansion

MOUNT_X, MOUNT_Z = -142, 16
YAW = math.radians(-32)
CASE_X, CASE_Y = 38, 132
RUNNER_Z = 8
# Provisional placement in rail_mid, independent of the dock's own geometry.
DOCK_ORIGIN = (23, 0, 10)
GRAPHITE = (0.19, 0.23, 0.27)
SLATE = (0.32, 0.39, 0.44)
PEARL = (0.79, 0.83, 0.84)
AMBER = (0.98, 0.57, 0.14)
FOLDED = {"piper_joint1": -math.pi - YAW,
          "piper_joint2": 0.005, "piper_joint3": -0.005, "piper_joint5": 0.32,
          "piper_joint7": 0.002, "piper_joint8": -0.002}


def canopy():
    # Open underneath so the cover can lift vertically over the folded arm.
    outline = [(-339, 91), (-339, 190), (-288, 237), (-86, 254),
               (46, 254), (207, 207), (207, 117), (100, 62),
               (64, 0), (-185, 0), (-247, 68)]
    outer = (cq.Workplane("XZ").polyline(outline).close().extrude(89, both=True)
             .edges("|Y").fillet(20).edges("not |Y").fillet(14))
    cavity = (cq.Workplane("XZ").polyline([(-336, -10), (-336, 189),
              (-287, 234), (-86, 251), (45, 251), (204, 205), (204, -10)])
              .close().extrude(86, both=True).edges("|Y").fillet(18)
              .edges("not |Y").fillet(11))
    shell = (outer.cut(cavity).rotate((0, 0, 0), (0, 0, 1), 180)
             .translate((MOUNT_X + 5 * math.cos(YAW), 0, MOUNT_Z)))
    belt = (cq.Workplane("XZ").polyline([(-360, 0), (-360, 145), (-245, 111),
            (86, 111), (212, 156), (212, 0)]).close().extrude(100, both=True))
    yield "hood", shell.cut(belt), PEARL
    yield "hood_skirt", shell.intersect(belt), GRAPHITE


def equipment():
    for name, part, color in orin.dock():
        yield f"orin_{name}", part.translate(DOCK_ORIGIN), color
    # Open centre over the computer, with outboard load paths on both rails.
    seat = box((140, 182, 8), (MOUNT_X, 0, MOUNT_Z - 4), 9)
    yield "rear_seat", seat, GRAPHITE
    roof, skirt = canopy()
    yield roof
    yield skirt
    for side, sign in (("left", 1), ("right", -1)):
        y = sign * CASE_Y
        deck = box((140, 90, RUNNER_Z), (0, sign * 111, RUNNER_Z / 2), 7)
        beam = box((268, 16, RUNNER_Z), (-64, sign * 76, RUNNER_Z / 2))
        yield side + "_deck", deck.union(beam), GRAPHITE
        # Seat the rolled lower edge on the rear plate.
        pad = box((83, 12, 14), (-129, sign * 84, MOUNT_Z + 7), 3)
        yield side + "_sill", pad.cut(skirt[1]), GRAPHITE

        def part(size, z, radius):
            return box(size, (CASE_X, y, RUNNER_Z + z), radius)

        # Removable cassette on a fixed runner. The lid and two latches lift off.
        runner = part((214, 46, 8), 4, 6)
        yield side + "_runner", runner, GRAPHITE
        tub = part((244, 74, 100), 58, 13).cut(part((238, 68, 100), 61, 10))
        yield side + "_case", tub, SLATE
        yield side + "_rim", part((246, 76, 4), 110, 14), GRAPHITE
        yield side + "_lid", part((246, 76, 14), 119, 14).edges(">Z").fillet(6), PEARL
        for index, x in enumerate((CASE_X - 76, CASE_X + 76)):
            keeper = box((24, 6, 32), (x, y + sign * 41, RUNNER_Z + 102), 2)
            yield f"{side}_latch{index}", keeper.edges("|Y").fillet(2), GRAPHITE
            tab = box((16, 3, 6), (x, y + sign * 45.5, RUNNER_Z + 96), 1)
            yield f"{side}_tab{index}", tab, AMBER
        strip = (cq.Workplane("XZ").center(-2, MOUNT_Z + 196).slot2D(188, 10, -5)
                 .extrude(1.2).translate((0, 90.2 if sign > 0 else -89, 0)))
        yield side + "_hood_trim", strip, GRAPHITE


def transport(robot):
    x, y, z = DOCK_ORIGIN
    access = box((40, orin.WIDTH, orin.HEIGHT), (x + orin.FRONT + 20, y, z + orin.HEIGHT / 2))
    return expansion(robot, True, equipment=equipment(), stem="transport",
                     mount=(MOUNT_X, 0, MOUNT_Z), yaw=YAW, access=access)


def preview(scene):
    scene.set_camera(angles=(-0.23, 0.52, 0), distance=1.37, center=scene.centroid)
    html = scene_to_html(scene)
    hook = "scene.add(gltf.scene);"
    if hook not in html:
        raise ValueError("Unexpected trimesh viewer template")
    return html.replace(hook, hook + """
const bar = document.createElement("div");
bar.style.cssText="position:fixed;left:18px;top:18px;display:flex;gap:8px";
document.body.appendChild(bar);
for(const [label,pattern] of [["收纳罩",/hood/],["工具箱",/_(case|lid|rim|latch|tab)/]]){
  const button=document.createElement("button");
  button.style.cssText="border:0;border-radius:9px;background:#26313b;color:white;padding:9px 14px;cursor:pointer";
  let visible=true;
  button.textContent="隐藏"+label;
  button.onclick=()=>{
    visible=!visible;
    gltf.scene.traverse(n=>{if(pattern.test(n.name)) n.visible=visible});
    button.textContent=(visible?"隐藏":"显示")+label;
    render();
  };
  bar.appendChild(button);
}
""")


if __name__ == "__main__":
    build("as2_transport", transport, arm_pose=FOLDED, viewer=preview)
