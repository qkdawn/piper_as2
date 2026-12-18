"""Task lifecycle with an injected whole-route executor; no ROS or motion."""
import json
import unittest

from onboard.waypoint_navigation import WaypointPatrol


class Transport:
    free_heading = 'navigate-free.xml'
    def __init__(self): self.routes, self.singles = [], []
    def ready(self): return True
    def pose(self): return [0., 0., .4]
    def start_route(self, points, index, accepted, finished, feedback):
        self.routes.append((points, index, finished, feedback))
        accepted(object())
    def start(self, point, accepted, finished, feedback):
        self.singles.append(point)
        accepted(object())
    def cancel(self, handle, callback): callback(True)


class WaypointTests(unittest.TestCase):
    def setUp(self):
        self.transport = Transport()
        self.messages = []
        self.patrol = WaypointPatrol(self.transport, self.messages.append, lambda:'map-a')
    def command(self, op, **kw):
        self.patrol.command('as2nav/'+json.dumps(dict(op=op, epoch=self.patrol.epoch,
            id=str(len(self.messages)), **kw)))
    def start(self, **kw):
        self.command('start', mapId='map-a', waypoints=[[1,2,None],[3,4,0.]], **kw)

    def test_whole_route_loops_and_home_submit_once(self):
        self.start(loops=2, returnPose=True)
        route = self.transport.routes[0]
        self.assertEqual(route[0], [[1,2,None],[3,4,0.],[1,2,None],[3,4,0.],[0.,0.,.4]])
        route[3]({'currentWaypoint':3})
        self.assertEqual(self.patrol.snapshot()['completed'], 3)
        route[2](4,0,'')
        self.assertEqual((self.patrol.index,self.patrol.phase), (5,'arrived'))
        self.assertEqual(len(self.transport.routes),1)
        self.assertEqual(self.transport.singles,[])

    def test_pause_resume_uses_absolute_feedback_index(self):
        self.start(loops=2)
        route = self.transport.routes[0]
        route[3]({'currentWaypoint':2})
        self.command('pause')
        self.command('resume')
        self.assertEqual(len(self.transport.routes),1)
        route[2](5,0,'')
        self.command('resume')
        self.assertEqual(self.transport.routes[1][1],2)
        self.assertEqual(self.transport.routes[1][0],route[0])

    def test_route_failure_does_not_schedule_next_station(self):
        self.start()
        route = self.transport.routes[0]
        route[3]({'currentWaypoint':1,'missedWaypoints':[{'index':1,'code':305}]})
        route[2](6,603,'station failed')
        self.assertEqual((self.patrol.index,self.patrol.phase),(1,'failed'))
        self.assertEqual(len(self.transport.routes),1)
        self.command('resume')
        self.assertEqual(self.transport.routes[1][1],1)

    def test_single_goal_uses_existing_navigate_to_pose(self):
        self.command('start',mapId='map-a',waypoints=[[1,2,0.]])
        self.assertEqual(self.transport.singles,[[1,2,0.]])
        self.assertEqual(self.transport.routes,[])

    def test_detached_control_session_recovers_executor_snapshot(self):
        from web.navigation_live import NavigationSession

        class Connection:
            is_connected = True
            def __init__(self): self.listeners = set()
            def subscribe(self, topic, callback):
                self.listeners.add(callback)
                return lambda: self.listeners.discard(callback)
            def publish(self, topic, text): self.adapter.command(text)
            def report(self, text):
                for callback in list(self.listeners): callback({'data':text})

        connection = Connection()
        connection.adapter = WaypointPatrol(self.transport, connection.report, lambda:'map-a')
        client = NavigationSession(connection)
        client.action({'op':'status'})
        client.action({'op':'start','mapId':'map-a','loops':2,'waypoints':[[1,2,None],[3,4,0.]]})
        route = self.transport.routes[0]
        client.close()
        self.assertEqual(len(connection.listeners),0)
        route[3]({'currentWaypoint':2})
        connection.adapter.report()
        reopened = NavigationSession(connection)
        try:
            snapshot = reopened.action({'op':'status'})
            self.assertEqual((snapshot['phase'],snapshot['completed']),('running',2))
            self.assertEqual(len(snapshot['waypoints']),4)
            self.assertEqual(len(self.transport.routes),1)
            route[2](4,0,'')
            self.assertEqual(reopened.snapshot()['completed'],4)
            self.assertEqual(reopened.snapshot()['phase'],'arrived')
        finally:
            reopened.close()


if __name__ == '__main__': unittest.main()
