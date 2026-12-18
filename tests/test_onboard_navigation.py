"""No ROS, network or motion. Native-action lifecycle contract for the bridge."""
import importlib.util
import json
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('onboard_navigation', Path(__file__).parents[1]/'onboard/navigation.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Transport:
    free_heading = True
    def __init__(self): self.started, self.cancelled = [], []
    def pose(self): return [0., 0., .4]
    def ready(self): return True
    def start(self, goal, accepted, finished, feedback):
        self.started.append((goal, finished))
        accepted(len(self.started))
    def cancel(self, handle, callback):
        self.cancelled.append(handle)
        callback(True)


class PatrolTests(unittest.TestCase):
    def setUp(self):
        self.transport, self.messages = Transport(), []
        self.map = 'map-a'
        self.p = module.Patrol(self.transport, self.messages.append, lambda:self.map)
    def command(self, op, **kw):
        key = str(len(self.messages))
        data = dict(id=key, epoch=self.p.epoch, op=op, **kw)
        self.p.command('as2nav/'+json.dumps(data))
        return data
    def start(self):
        return self.command('start', mapId=self.map, waypoints=[[1, 2, None], [3, 4, 0.]])
    def test_order_original_goals_and_duplicate(self):
        request = self.start()
        self.p.command('as2nav/'+json.dumps(request))
        self.assertEqual(len(self.transport.started), 1)
        self.transport.started[0][1](4, 0, '')
        self.assertEqual(self.transport.started[1][0], [3, 4, 0.])
        self.transport.started[1][1](4, 0, '')
        self.assertEqual((self.p.index, self.p.phase), (2, 'arrived'))
        self.command('return', mapId=self.map)
        self.assertEqual(self.transport.started[-1][0], [0., 0., .4])

    def test_finite_loops_append_home_only_after_last_loop(self):
        self.command('start', mapId=self.map, waypoints=[[1,2,None],[3,4,0.]], loops=2, returnPose=[0,0,0])
        expected = [[1,2,None],[3,4,0.],[1,2,None],[3,4,0.],[0.,0.,.4]]
        for index, point in enumerate(expected):
            self.assertEqual(self.transport.started[index][0], point)
            self.transport.started[index][1](4,0,'')
        self.assertEqual((self.p.index,self.p.phase),(5,'arrived'))

    def test_invalid_loop_count_does_not_start(self):
        for loops in (0,-1,True,1.5,'2'):
            self.command('start', mapId=self.map, waypoints=[[1,2,0.]], loops=loops)
            self.assertEqual(self.transport.started,[])
            self.assertIn('圈数',self.p.error)
    def test_pause_waits_for_terminal_cancel_before_resume(self):
        self.start()
        self.command('pause')
        self.command('resume')
        self.assertEqual(len(self.transport.started), 1)
        self.assertTrue(self.p.pending)
        self.transport.started[0][1](5, 0, '')
        self.command('resume')
        self.assertEqual(len(self.transport.started), 2)
        self.assertEqual(self.transport.started[-1][0], [1, 2, None])
    def test_failure_map_change_and_stop_do_not_advance(self):
        self.start()
        self.transport.started[0][1](6, 305, 'Start occupied')
        self.assertEqual((self.p.phase, self.p.index), ('failed', 0))
        self.map = 'map-b'
        self.command('resume')
        self.assertEqual(len(self.transport.started), 1)
        self.command('stop')
        self.assertEqual(self.p.waypoints, [])
    def test_wrong_map_epoch_unavailable_or_free_heading_rejected(self):
        self.command('start', mapId='different', waypoints=[[1, 2, 0]])
        self.assertEqual(len(self.transport.started), 0)
        self.p.command('as2nav/'+json.dumps(dict(op='start',epoch='stale',id='x',mapId=self.map,waypoints=[[1,2,0]])))
        self.assertEqual(len(self.transport.started), 0)
        self.transport.free_heading = False
        self.start()
        self.assertIn('自由朝向', self.p.error)
        self.assertEqual(len(self.transport.started), 0)
        self.transport.free_heading = True
        self.transport.pose = lambda:None
        self.start()
        self.assertFalse(self.p.snapshot()['available'])
        self.assertEqual(len(self.transport.started), 0)
    def test_malformed_command_keeps_bridge_alive_without_action(self):
        self.p.command('as2nav/{')
        self.assertTrue(self.p.error)
        self.assertFalse(self.transport.started)
        self.p.command('as2nav/'+json.dumps(dict(op='status')))
        self.assertEqual(self.p.phase, 'idle')

    def test_delayed_goal_acceptance_cannot_override_stop(self):
        callbacks=[]
        self.transport.start=lambda goal, accepted, finished, feedback:callbacks.append((accepted,finished))
        self.start()
        self.command('stop')
        callbacks[0][0](1)
        self.assertEqual(self.transport.cancelled, [1])
        callbacks[0][1](5,0,'')
        self.assertEqual(self.p.phase, 'stopped')
        self.assertFalse(self.p.pending)

    def test_stop_during_acceptance_waits_before_replacement(self):
        callbacks = []
        self.transport.start = lambda goal, accepted, finished, feedback: callbacks.append((accepted, finished))
        self.start()
        self.command('stop')
        self.start()
        self.assertEqual(len(callbacks), 1)
        self.assertEqual(self.p.phase, 'stopped')
        self.assertTrue(self.p.pending)
        callbacks[0][0](1)
        self.assertEqual(self.transport.cancelled, [1])
        self.start()
        self.assertEqual(len(callbacks), 1)
        callbacks[0][1](5, 0, '')
        self.start()
        self.assertEqual(len(callbacks), 2)
        callbacks[1][0](2)
        self.assertEqual((self.p.phase, self.p.handle), ('running', 2))

    def test_rejection_after_pause_releases_pending_for_resume(self):
        callbacks = []
        self.transport.start = lambda goal, accepted, finished, feedback: callbacks.append((accepted, finished))
        self.start()
        self.command('pause')
        self.command('resume')
        self.assertEqual(len(callbacks), 1)
        callbacks[0][0](None)
        self.assertEqual(self.p.phase, 'paused')
        self.assertFalse(self.p.pending)
        self.command('resume')
        self.assertEqual(len(callbacks), 2)


if __name__ == '__main__': unittest.main()
