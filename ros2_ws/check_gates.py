"""Dynamic road integration tests. Only the simulator receives obstacle coordinates."""
import json

from as2_localization.experiment import publish_result
from as2_localization.tunnel import Network


def exercise(node, until, mode, revision, result):
    # A manually surveyed network. Station coordinates are task inputs.
    path = node.work/"tunnels.json"
    publish_result(node.work, path.name, dict(revision=revision,
        nodes=[[0.,0.],[0.,1.65],[1.,0.],[1.,1.65]],
        edges=[[0,1,"candidate"],[0,2,"open"],[2,3,"open"],[1,3,"open"]]))
    net = node.navigator.network = Network(path, revision)
    events = result["roadEvents"] = []

    def await_state(state):
        until(lambda: net.edges[0][2] == state, 60)
        events.append([node.iteration, state])

    await_state("open")
    node.plant.obstacle([0.,1.18])
    await_state("blocked")
    # An operator keeps this road closed during removal and inspection.
    net.change(0, "closed")
    node.plant.obstacle(None)
    tick = node.iteration
    until(lambda: node.iteration >= tick+16)
    await_state("closed")
    if mode == "reopen":
        node.process(dict(op="plan", goal=[0.,1.65,0.]))
        until(lambda: node.phase == "preview")
        check_selection(node.work, [0,2,3,1])
        node.process(dict(op="cancel"))
        net.change(0, "candidate")
        await_state("open")
        node.plant.obstacle([0.,1.18])
        await_state("blocked")
        node.plant.obstacle(None)
        await_state("reopened")


def check_selection(work, expected):
    actual = json.loads((work/"selection.json").read_text())
    if actual["nodes"] != expected:
        raise RuntimeError(f"Unexpected Nav2 route {actual}")
