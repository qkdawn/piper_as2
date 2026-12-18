"""No ROS, SDK initialization, network or motor request is used."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
spec=importlib.util.spec_from_file_location('nav_drive',Path(__file__).parents[1]/'onboard/nav_drive.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


class Gate(unittest.TestCase):
    def test_startup_and_ungated_velocities_never_send_requests(self):
        sent=[];g=m.DriveGate(lambda *v:sent.append(v))
        g.velocity(1,2,3)
        g.control({'op':'pause','taskid':'x'})
        self.assertEqual(sent,[])
    def test_native_body_velocity_then_user_stop_once(self):
        sent=[];g=m.DriveGate(lambda *v:sent.append(v))
        g.control({'op':'enable','taskid':'task'})
        self.assertEqual(sent,[])
        g.velocity(.1,-.2,.3)
        self.assertEqual(sent,[(1008,{'x':.1,'y':-.2,'z':.3},0,True)])
        g.control({'op':'pause','taskid':'different'})
        self.assertEqual(len(sent),1)
        g.control({'op':'pause','taskid':'task'})
        self.assertEqual(sent[-1],(1003,{},1,False))
        g.control({'op':'stop','taskid':'task'});g.velocity(1,1,1)
        self.assertEqual(len(sent),2)
    def test_original_protection_and_task_identity_are_preserved(self):
        g=m.DriveGate(lambda *v:None);g.control({'op':'enable','taskid':'a'})
        with self.assertRaises(ValueError):g.control({'op':'enable','taskid':'b'})
        with self.assertRaises(ValueError):g.velocity(float('nan'),0,0)
        with self.assertRaises(ValueError):g.control({'op':'enable','taskid':''})
    def test_exact_existing_request_schema(self):
        def kind():return NS(header=NS(identity=NS(id=0,api_id=0),policy=NS(priority=0,noreply=False)),parameter='')
        msg=m.request(kind,1008,{'x':.1,'y':.2,'z':.3},0,True)
        self.assertEqual(msg.header.identity.api_id,1008)
        self.assertTrue(msg.header.policy.noreply)
        self.assertEqual(json.loads(msg.parameter),{'x':.1,'y':.2,'z':.3})
