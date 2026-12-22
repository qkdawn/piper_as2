"""Packaging study in rail_mid (mm). All solids represent reserved space."""

import xml.etree.ElementTree as ET

import cadquery as cq

from assembly import BUILD, HOLE_CENTER_X, attach, build

ORIN = (140, 122, 62)
HEADROOM = 22
UNDER = ORIN[2] + HEADROOM
TOP = UNDER + 8
FRAME = (0.39, 0.46, 0.53)
OPTICS = (0.10, 0.16, 0.21)
POWER = (0.95, 0.52, 0.12)
RADIO = (0.40, 0.36, 0.70)
COMPUTE = (0.10, 0.63, 0.53)


def box(size, center, radius=0):
    body = cq.Workplane().box(*size)
    if radius:
        body = body.edges("|Z").fillet(radius)
    return body.translate(center)


def layout():
    # Open at both ends. No load path through the computer housing.
    yield "orin_envelope", box(ORIN, (0, 0, ORIN[2] / 2), 6), COMPUTE
    for sign, side in ((1, "left"), (-1, "right")):
        wall = box((132, 14, UNDER), (0, sign * 76, UNDER / 2), 3)
        window = box((96, 20, UNDER - 26), (0, sign * 76, UNDER / 2))
        yield side + "_support", wall.cut(window.edges("|Y").fillet(10)), FRAME

    deck = box((144, 272, 8), (0, 0, TOP - 4), 10)
    front = box((36, 108, 8), (90, 0, TOP - 4))
    rear = box((108, 84, 8), (-126, 0, TOP - 4))
    yield "deck", deck.union(front).union(rear), FRAME
    for sign, name, color in ((1, "power", POWER), (-1, "comms", RADIO)):
        y = sign * 110
        yield name, box((120, 48, 66), (0, y, UNDER - 33), 7), color
        yield name + "_cover", box((124, 52, 5), (0, y, UNDER - 2.5 - 66), 7), FRAME

    # Optional sensor carriers stay above the front service space.
    yield "stereo", box((30, 126, 32), (90, 0, TOP + 16), 5), OPTICS
    for sign, side in ((1, "left"), (-1, "right")):
        lens = cq.Workplane("YZ", origin=(105, sign * 46, TOP + 16)).circle(10).extrude(4)
        yield side + "_lens", lens, COMPUTE
    yield "lidar_base", cq.Workplane(origin=(-138, 0, TOP)).circle(36).extrude(14), FRAME
    yield "lidar", cq.Workplane(origin=(-138, 0, TOP + 14)).circle(35).extrude(48), OPTICS
    yield "antenna", box((58, 40, 28), (-36, -110, TOP + 14), 9), RADIO


def expansion(robot):
    parts = cq.Assembly(name="expansion_layout")
    # Front service envelope above the rising AS2 head, Z = 36..82.
    access = box((82, 124, 46), (ORIN[0] / 2 + 41, 0, 59))
    for name, solid, color in layout():
        if not solid.val().isValid() or solid.val().intersect(access.val()).Volume() > 1e-6:
            raise ValueError(f"Invalid solid or obstruction in front of Orin: {name}")
        parts.add(solid, name=name, color=cq.Color(*color))
        filename = f"expansion_{name}.stl"
        cq.exporters.export(solid, str(BUILD / filename))
        link = ET.SubElement(robot, "link", name=name)
        attach(robot, "rail_mid", name, (0, 0, 0))
        visual = ET.SubElement(link, "visual")
        ET.SubElement(ET.SubElement(visual, "geometry"), "mesh",
                      filename=filename, scale="0.001 0.001 0.001")
        material = ET.SubElement(visual, "material", name=name + "_finish")
        ET.SubElement(material, "color", rgba=" ".join(map(str, (*color, 1))))
    parts.export(str(BUILD / "expansion.step"))
    ET.SubElement(robot, "link", name="arm_mount")
    attach(robot, "rail_mid", "arm_mount", (HOLE_CENTER_X, 0, TOP))
    return "arm_mount"


if __name__ == "__main__":
    build("as2_piper_expansion", expansion)
