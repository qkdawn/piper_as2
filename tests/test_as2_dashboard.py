
from dashboard_case import DashboardCase


class DashboardTest(DashboardCase):
    def test_pages_and_strict_simulation_separation(self):
        for path in ["/", "/real", "/live.js", "/dashboard.css", "/camera", "/pointcloud",
                     "/pointcloud/viewer", "/assets/as2.js", "/viewer.js", "/cloud"]:
            self.assertEqual(self.http(path)[0], 200, path)
        self.assertNotIn(b'id="live"', self.http("/")[1])
        self.assertIn(b'id="live"', self.http("/real")[1])
        self.enable()
        self.assertEqual(self.http("/api/command/stand-up", {})[0], 200)
        self.assertEqual(self.http("/api/status")[1]["state"]["fsm_id"], 2)
        self.assertEqual(self.http("/live/status", {})[1]["state"]["fsm_id"], 3)
        self.assertFalse(self.sport.mock_calls)

    def test_overview_and_navigation_are_read_only(self):
        from as2_platform import sensor_page
        home = self.http("/")[1].decode()
        self.assertIn('id="twin"', home)
        self.assertIn('id="recentList"', home)
        self.assertNotIn('/assets/as2.js', home)
        self.assertNotIn('/live.js', home)
        self.assertIn('id="device-controls"', self.http("/simulation")[1].decode())
        for key in ('snapshots', 'recordings', 'sensors'):
            self.assertIn(key, self.http('/api/overview')[1])
        pages = [home, sensor_page(False).decode(), sensor_page(True).decode()]
        pages.extend(self.http(url)[1].decode() for url in ('/simulation', '/real', '/pointcloud', '/camera', '/lab'))
        for html in pages:
            nav = html.split('<nav aria-label="平台导航">')[1].split('</nav>')[0]
            self.assertEqual(nav.count('aria-current="page"'), 1)
            self.assertIn('?replay=latest', nav)
            self.assertNotIn('<!--TWIN-->', html)
        self.assertFalse(self.sport.mock_calls)

    def test_navigation_routes_are_isolated(self):
        for route in ("/kinematic-test", "/kinematic.js", "/api/lab", "/api/lab/nav2", "/api/lab/episode"):
            self.assertEqual(self.http(route)[0], 404)
        self.assertEqual(self.http("/api/lab", {"op":"join"})[0], 404)
        self.assertEqual(self.http("/api/control", {"op":"launch"}, Origin="http://other")[0], 403)
        self.assertEqual(self.http("/api/state")[1]["active"], False)
        self.assertFalse(self.sport.mock_calls)
