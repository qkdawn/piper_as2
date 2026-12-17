"""Paired 1 ms LowCmd replay on the isolated AS2 C++ torque model."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import mujoco as mj
import numpy as np

from as2_localization.unitree_arena import scene, DEPS, CANDIDATE


def rotate(q, v):
    t = 2*np.cross(q[...,1:], v)
    return v + q[...,0:1]*t + np.cross(q[...,1:], t)


def rmse(a):
    return float(np.mean(a*a)**.5)


def main(root, out):
    out.mkdir(exist_ok=True, parents=True)
    params = json.loads((root/"parameters.json").read_text())
    assert all(params[k] == v for k,v in CANDIDATE.items())
    data = dict(np.load(root/"signals.npz"))
    test = np.load(root/"validation.npz")
    starts = test["test_t"]
    initial = test["test_initial"][:,1:]
    assert initial.shape == (len(starts),37)
    ts, tc, tv = [(data[k+"_source_ns"]-data["state_source_ns"][0])*1e-9
                  for k in ("state","cmd","sport")]
    assert all(np.min(np.diff(t))>=0 for t in (ts,tc,tv))
    steps = 200
    t = starts[:,None]+np.arange(steps)*.001
    ix = np.searchsorted(tc,t,side="right")-1
    cmd = np.concatenate([data[k][ix] for k in ("target","kp","kd","target_dq","ff")],axis=-1)
    np.testing.assert_allclose(cmd[:,:100,:12],test["test_input"])
    inputs = np.column_stack([initial,cmd.reshape(len(t),-1)]).astype("<f8")
    def ref(key, dates=ts):
        return np.stack([np.interp(t+.001,dates,col) for col in data[key].T],axis=-1)
    q = ref("q")
    np.testing.assert_allclose(q[:,:100],test["test_ref"],atol=1e-6)
    quat = ref("quat")
    quat /= np.linalg.norm(quat,axis=-1,keepdims=True)
    results = dict(joint_order=params["joint_order"],starts=starts.tolist(),profiles={})
    for tag in ("factory","candidate"):
        os.environ["AS2_DYNAMICS"] = tag
        with tempfile.NamedTemporaryFile(suffix=".xml") as xml:
            xml.write(scene(None).encode())
            xml.flush()
            m = mj.MjModel.from_xml_path(xml.name)
            assert [m.actuator(j).name for j in range(12)] == params["joint_order"]
            joints = m.actuator_trnid[:,0]
            dofs = m.jnt_dofadr[joints]
            compiled = {k:getattr(m,"dof_"+k)[dofs].tolist() for k in CANDIDATE}
            if tag == "candidate":
                for k in compiled:
                    np.testing.assert_array_equal(compiled[k],CANDIDATE[k]*4)
            proc = subprocess.run([DEPS/"unitree-as2",xml.name],check=True,
                env=dict(os.environ,AS2_NAV_BENCH="1",AS2_REPLAY_LOWCMD="1",LD_LIBRARY_PATH=""),
                input=np.array([len(starts),steps],"<f8").tobytes()+inputs.tobytes(),stdout=subprocess.PIPE)
        state = np.frombuffer(proc.stdout,"<f8").reshape(len(t),steps,37)
        assert np.isfinite(state).all()
        np.save(out/(tag+".npy"),state)
        joint = state[:,:,m.jnt_qposadr[joints]]-q
        att = 2*np.arccos(np.clip(abs(np.sum(state[:,:,3:7]*quat,axis=-1)),0,1))
        gyro = state[:,:,22:25]-ref("gyro")
        body = rotate(state[:,:,3:7]*[1,-1,-1,-1],state[:,:,19:22])
        speed = body[:,:,:2]-ref("velocity",tv)[:,:,:2]
        horizons = {}
        for n in (20,50,100,200):
            err = joint[:,:n]
            horizons[str(n)] = dict(rmseRad=rmse(err),perJointRad=np.mean(err**2,axis=(0,1))**.5,
                endRad=rmse(err[:,-1]),attitudeDeg=rmse(np.degrees(att[:,:n])),
                gyroRadS=rmse(gyro[:,:n]),bodyXYms=rmse(speed[:,:n]),
                minHeightM=float(state[:,:n,2].min()),windowRad=np.mean(err**2,axis=(1,2))**.5)
        results["profiles"][tag]=dict(compiled=compiled,horizons=horizons)
    for n,a in results["profiles"]["factory"]["horizons"].items():
        b=results["profiles"]["candidate"]["horizons"][n]
        print(n,a["rmseRad"],b["rmseRad"],int((a["windowRad"]>b["windowRad"]).sum()))
    (out/"lowcmd.json").write_text(json.dumps(results,default=lambda a:a.tolist(),indent=2))


if __name__ == "__main__":
    main(*map(Path,sys.argv[1:]))
