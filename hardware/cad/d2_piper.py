"""Fit study only. Substitute PiPER's mounting pattern, not the D2 flange."""

import cadquery as cq
from trimesh.viewer.notebook import scene_to_html

import orin
from assembly import BUILD, build
from d2_adapter import FLANGE_X, PLATE_T, RAIL_HOLES, plate
from expansion import box, expansion
from transport import DOCK_ORIGIN

LIFT = DOCK_ORIGIN[2] + orin.HEIGHT + 5  # provisional gap above the dock
HOLES = [(FLANGE_X + x, y) for x in (-35, 35) for y in (-35, 35)]


def equipment():
    for name, shape, color in orin.dock():
        yield f"orin_{name}", shape.translate(DOCK_ORIGIN), color
    for side, y in (("left", 76), ("right", -76)):
        spacer = box((136, 16, LIFT), (0, y, LIFT / 2), 3)
        holes = [(x, 0) for x, row in RAIL_HOLES if row == y]
        spacer = (spacer.faces(">Z").workplane(centerOption="CenterOfMass")
                  .pushPoints(holes).hole(5))
        yield f"spacer_{side}", spacer, (0.30, 0.36, 0.42)
    base = plate(HOLES)
    base.val().exportStep(str(BUILD / "d2_piper_plate.step"))
    yield "adapter", base.translate((0, 0, LIFT)), (0.88, 0.64, 0.29)


def mount(robot):
    x, y, z = DOCK_ORIGIN
    access = box((40, orin.WIDTH, orin.HEIGHT), (x + orin.FRONT + 20, y, z + orin.HEIGHT / 2))
    return expansion(robot, True, equipment=equipment(), stem="d2_piper",
                     mount=(FLANGE_X, 0, LIFT + PLATE_T), access=access)


def preview(scene):
    html = scene_to_html(scene)
    hook = "scene.add(gltf.scene);"
    if hook not in html:
        raise ValueError("Unexpected trimesh viewer template")
    return html.replace(hook, hook + """
const panel = document.createElement('div');
panel.style.cssText='position:fixed;top:16px;left:16px;background:#f5f7faee;border:1px solid #dde3e9;border-radius:12px;padding:12px 16px;color:#213040;font:14px/2 system-ui';
panel.innerHTML=`<strong>AS2 × PiPER · 底座试装</strong><br>
  <label><input type="checkbox" checked> 保留 Orin 与 LIFT_MM mm 垫块</label><br>
  <label><input type="checkbox" checked> 显示机械臂</label><br>
  <button style="color:#165bb4;font:inherit;border:0;padding:0;background:none;cursor:pointer">查看安装面</button>`;
document.body.append(panel);
const [dock,arm]=panel.querySelectorAll("input");
const plate=gltf.scene.getObjectByName('adapter');
const mount=gltf.scene.getObjectByName('arm_mount');
const reference=[plate.position.z,mount.position.z];
function updateFit(){
  gltf.scene.traverse(n=>{
    if(/^(orin_|spacer_)/.test(n.name)) n.visible=dock.checked;
  });
  [plate,mount].forEach((n,i)=>n.position.z=reference[i]-(dock.checked?0:LIFT_MM/1000));
  mount.visible=arm.checked;
  render();
}
dock.onchange=arm.onchange=updateFit;
const button=panel.querySelector("button");
let closeup=false;
button.onclick=()=>{
  closeup=!closeup;
  if(closeup){
    camera.position.set(.24,.39,.34);
    controls.target.set(.01,.11,0);
  }else{
    const initial=gltf.scene.userData.initial;
    camera.position.copy(initial.position);
    controls.target.copy(initial.target);
    camera.up.copy(initial.up);
  }
  camera.lookAt(controls.target);
  controls.update();
  button.textContent=closeup?"查看整机":"查看安装面";
  render();
};
requestAnimationFrame(()=>{
  gltf.scene.userData.initial={position:camera.position.clone(),target:controls.target.clone(),up:camera.up.clone()};
});
""".replace("LIFT_MM", str(LIFT)))


if __name__ == "__main__":
    build("as2_d2_piper", mount, viewer=preview)
