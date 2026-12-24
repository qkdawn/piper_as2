"""Enclosed twin-beam pack. Appearance and packaging study in rail_mid, mm."""
import cadquery as cq
from trimesh.viewer.notebook import scene_to_html

import orin
from assembly import BUILD, build
from d2_piper import DOCK_ORIGIN, dock_equipment
from expansion import box, expansion
from twin_beam import AMBER, BARS, BIN_X, DARK, LIFT, SIDES, TOP, frame, screws

SILVER = (0.77, 0.81, 0.85)
GRAPHITE = (0.13, 0.17, 0.22)
DECK = TOP + 11
SEAT = DECK + 5


def outline(points, z, h, radius):
    half = points + [(x, -y) for x, y in reversed(points)]
    return (cq.Workplane("XY", origin=(0, 0, z)).polyline(half).close()
            .extrude(h).edges("|Z").fillet(radius))


def fairing():
    # Leave the front of the compute dock and the AS2 service panel open.
    profile = [(-222, 65), (-204, 98), (-85, 99), (69, 98), (87, 67)]
    inner = box((278, 176, 60), (-66, 0, 22), 4)
    mouth = box((36, 118, 44), (82, 0, 15), 5)
    skirt = outline(profile, 11, 10, 14).edges("<Z").chamfer(4)
    yield "skin_skirt", skirt.cut(inner).cut(mouth), GRAPHITE
    shell = outline(profile, 21, DECK - 21, 14).edges(">Z").chamfer(7)
    shell = shell.cut(inner).cut(mouth)
    # Separate top openings for the two load-bearing interfaces.
    shell = shell.cut(box((116, 116, 20), (0, 0, DECK), 17))
    shell = shell.cut(box((110, 132, 20), (BIN_X, 0, DECK), 13))
    # Side gills ahead of the trunk and cable passages along the rail exteriors.
    for s in (-1, 1):
        shell = shell.cut(box((136, 5, 9), (-32, s * 89.5, 30), 2))
    for x in range(-48, 49, 12):
        vent = (cq.Workplane().box(5, 210, 16).edges("|Y").fillet(2)
                .rotate((0, 0, 0), (0, 1, 0), 26).translate((x, 0, 34)))
        shell = shell.cut(vent)
    for s in (-1, 1):
        for y in (65, 72, 79):
            shell = shell.cut(box((50, 3.6, 10), (-9, y*s, DECK), 1.7))
    yield "skin_cover", shell, SILVER


def carrier():
    # Detachable plate and release tabs show the interface outline only.
    plate = box((112, 112, SEAT - TOP), (0, 0, (TOP + SEAT)/2), 15)
    holes = [(x, y) for x in BARS for y in (-35, 35)]
    plate = plate.edges(">Z").chamfer(3)
    yield "seat_plate", plate.cut(cq.Workplane().pushPoints(holes).circle(2.75).extrude(70)), DARK
    for s in (-1, 1):
        yield f"seat_tab_{s+1}", box((34, 7, 4), (0, s*59.5, DECK+2), 3), AMBER


def pod():
    points = [(BIN_X + dx, y) for dx in (-40, 40) for y in SIDES]
    foot = box((112, 172, 5), (BIN_X, 0, LIFT+2.5), 7)
    foot = foot.cut(cq.Workplane().pushPoints(points).circle(2.75).extrude(45))
    yield "base_tray", foot, DARK
    yield "base_caps", screws(points, LIFT+5), GRAPHITE
    neck = box((106, 128, DECK-LIFT-5), (BIN_X, 0, (DECK+LIFT+5)/2), 12)
    yield "base_receiver", neck.cut(box((94, 116, 30), (BIN_X, 0, 48), 10)), DARK
    profile = [(-200, 51), (-179, 77), (-94, 77), (-76, 60)]
    body = outline(profile, DECK, 44, 14).edges("<Z").chamfer(7)
    well = outline([(-196, 50), (-177, 73), (-96, 73), (-80, 58)], DECK+5, 50, 11)
    yield "pod_shell", body.cut(well), SILVER
    yield "lid_seal", outline(profile, DECK+44, 3, 14), GRAPHITE
    lid = outline(profile, DECK+47, 12, 14).edges(">Z").chamfer(7)
    recess = box((88, 108, 6), (BIN_X, 0, DECK+60), 16)
    yield "lid_cap", lid.cut(recess), DARK
    for i, y in enumerate((-32, 0, 32)):
        yield f"lid_runner_{i}", box((68, 9, 2), (BIN_X, y, DECK+58), 4), GRAPHITE
    for i, s in enumerate((-1, 1)):
        yield f"lid_clasp_{i}", box((36, 5, 23), (BIN_X, s*79.5, DECK+39), 2), GRAPHITE
        yield f"lid_lever_{i}", box((26, 4, 11), (BIN_X, s*84, DECK+39), 1.5), AMBER


def equipment():
    yield from dock_equipment()
    yield from frame()
    yield from fairing()
    yield from carrier()
    yield from pod()


def mount(robot):
    x, y, z = DOCK_ORIGIN
    access = box((40, orin.WIDTH, orin.HEIGHT), (x+orin.FRONT+20, y, z+orin.HEIGHT/2))
    return expansion(robot, True, equipment=equipment(), stem="pack",
                     mount=(0, 0, SEAT), access=access)


def preview(scene):
    html = scene_to_html(scene)
    hook = "scene.add(gltf.scene);"
    if hook not in html:
        raise ValueError("Unexpected trimesh viewer template")
    return html.replace(hook, hook + """
const panel=document.createElement('div');
panel.style.cssText='position:fixed;top:16px;left:16px;background:#f7fafcf5;border:1px solid #d9e3e9;border-radius:14px;padding:14px 16px;font:14px/1.9 system-ui;color:#203343';
panel.innerHTML=`<b>AS2 × PiPER　模块化背架</b><br>
<button>整机</button><button>背架</button><button>开舱</button><button>拆壳</button><br>
<label><input type="checkbox">机械臂</label>　<label><input type="checkbox">外壳</label><br>
<label><input type="checkbox">任务舱</label>　<label><input type="checkbox">舱盖</label><br>
<small>外观方案 · 锁扣与安装位示意</small>`;
document.body.append(panel);
const [arm,skin,pod,lid]=panel.querySelectorAll('input');
function refresh(){
  lid.disabled=!pod.checked;
  gltf.scene.traverse(n=>{
    if(n.name==='arm_mount') n.visible=arm.checked;
    if(n.name.startsWith('skin_')) n.visible=skin.checked;
    if(n.name.startsWith('pod_')) n.visible=pod.checked;
    if(n.name.startsWith('lid_')) n.visible=pod.checked && lid.checked;
  });
  render();
}
panel.querySelectorAll('input').forEach(el=>el.onchange=refresh);
requestAnimationFrame(()=>{
  const views=[
    [[.66,.51,1.14],[0,.068,0]],
    [[.135,.32,.395],[-.079,.145,0]],
    [[-.36,.43,.274],[-.10,.146,0]],
    [[.109,.453,.302],[-.072,.128,0]]
  ];
  const buttons=panel.querySelectorAll('button');
  buttons.forEach((b,i)=>{
    b.style.cssText='font:inherit;border:0;border-radius:6px;padding:1px 8px;cursor:pointer;margin:6px 2px';
    b.onclick=()=>{
      buttons.forEach(el=>{el.style.background=el===b?'#293c51':'#e7eef2';el.style.color=el===b?'white':'#294253'});
      arm.checked=i<2;
      skin.checked=pod.checked=i!==3;
      lid.checked=i!==2;
      camera.position.fromArray(views[i][0]);
      controls.target.fromArray(views[i][1]);
      camera.up.set(0,1,0);
      camera.lookAt(controls.target);
      controls.update();
      refresh();
    };
  });
  buttons[1].click();
});
""")


if __name__ == "__main__":
    build("as2_pack", mount, viewer=preview)
