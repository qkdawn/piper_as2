"""Start measured odometry, Locator, CMU and native Nav2 deployment together."""

import ast
from importlib import import_module
import json
import os
from pathlib import Path
import subprocess

from nav_launch import NavLauncher, Processes, NODES, executable, verified_parameters


RELEASE = Path(__file__).resolve().parent
REMAPS = {
    'controller_server': [('cmd_vel', 'cmd_vel_nav')],
    'behavior_server': [('cmd_vel', 'cmd_vel_nav')],
    'velocity_smoother': [('cmd_vel', 'cmd_vel_nav'), ('cmd_vel_smoothed', 'cmd_vel')],
}


def ekf_command(env):
    # Keep the ARM overlay private to the filter. Nav2 keeps its original prefix.
    overlay = RELEASE.parent / 'nav-ekf-8244f93b' / 'ros'
    for key, path in [('LD_LIBRARY_PATH', overlay / 'lib'), ('AMENT_PREFIX_PATH', overlay)]:
        env[key] = os.pathsep.join(filter(None, [str(path), env.get(key)]))
    return [
        str(overlay / 'lib/robot_localization/ekf_node'),
        '--ros-args',
        '--params-file',
        str(RELEASE / 'ekf.yaml'),
        '-r',
        '__node:=as2_ekf',
        '-r',
        'odometry/filtered:=/odom',
    ]


def check_ekf():
    env = os.environ.copy()
    exe = ekf_command(env)[0]
    if not os.access(exe, os.X_OK) or not (RELEASE / 'ekf.yaml').is_file():
        raise ValueError('Missing AS2 EKF executable or configuration')
    result = subprocess.run(['ldd', exe], env=env, capture_output=True, text=True, check=True)
    if 'not found' in result.stdout:
        raise RuntimeError(result.stdout)


def requirements(calibration):
    if calibration is None:
        return ['AS2_NAV_BASE_FROM_BODY: measured body-to-standing-footprint mounting transform is not configured']
    return []


def check():
    """Dependency inspection only. No ROS node, sensor subscription or process."""
    prefix = Path(os.environ['AS2_NAV_PREFIX'])
    parameters = Path(os.environ.get('AS2_NAV_PARAMETERS', RELEASE / 'navigation.yaml'))
    verified_parameters(parameters, os.environ.get('AS2_NAV_PARAMETERS_MANIFEST'))
    prefixes = [p for p in os.environ.get('AMENT_PREFIX_PATH', str(prefix)).split(os.pathsep) if p]
    check_ekf()
    for package, name in NODES:
        executable(package, name, prefixes)
    for path in RELEASE.glob('*.py'):
        ast.parse(path.read_text(encoding='utf-8-sig'))
    for name in (
        'nav_deskew.py',
        'nav_factory.py',
        'nav_localization.py',
        'nav_perception.py',
        'nav_clock.py',
        'nav_sensors.py',
        'nav_diagnostics.py',
        'lio_registration.py',
        'recorded_obstacles.py',
        'scan_projection.py',
        'pcd.py',
        'fastlio.yaml',
        'navigation_frontend.sh',
    ):
        if not (RELEASE / name).is_file():
            raise ValueError('Missing deployment artifact ' + name)
    cmu = Path(os.environ.get('AS2_NAV_CMU', str(RELEASE / 'cmu_live')))
    if not cmu.is_file() or not os.access(cmu, os.X_OK):
        raise ValueError('Missing native CMU stream ' + str(cmu))
    for module in (
        'rclpy',
        'nav2_msgs.action',
        'lifecycle_msgs.srv',
        'tf2_ros',
        'message_filters',
        'numpy',
        'yaml',
    ):
        import_module(module)
    from nav_calibration import load

    calibration, _ = load()
    print(json.dumps(dict(nativeDependencies='available', requirements=requirements(calibration))))


def frame_available(nav):
    from rclpy.time import Time
    from tf2_ros import TransformException

    try:
        nav.buffer.lookup_transform('map', 'base_footprint', Time())
    except TransformException:
        return False
    return True


class StackLauncher:
    def __init__(self, node):
        os.environ.setdefault('AS2_NAV_PARAMETERS', str(RELEASE / 'navigation.yaml'))
        self.nav = NavLauncher(node, remappings=REMAPS)

    def __call__(self, directory, map_id):
        return Stack(self.nav, directory, map_id)


class Stack:
    def __init__(self, nav, directory, map_id):
        from nav_calibration import load

        self.nav = nav
        self.directory, self.map_id = Path(directory), map_id
        self.nav.localization = {}
        self.odometry_filter = None
        self.native = None
        self.failure = ''
        self.closed = False
        self.processes = Processes(directory, groups=True)
        self.accumulation = None
        calibration, _ = load()
        self.missing = requirements(calibration)
        try:
            self.start_frontend(calibration)
        except Exception:
            self.close()
            raise

    def start_frontend(self, calibration):
        env = dict(os.environ, AS2_NAV_MAP_FOLDER=str(self.directory))
        env.pop('LD_PRELOAD', None)
        env.setdefault('AS2_NAV_CMU', str(RELEASE / 'cmu_live'))
        driver = env.setdefault('AS2_NAV_DRIVER', str(RELEASE / 'nav_drive.py'))
        if calibration is not None:
            env['AS2_NAV_BASE_FROM_BODY'] = json.dumps(calibration)
        prefix = Path(env['AS2_NAV_PREFIX'])
        python = [str(prefix / 'bin/python'), '-Bu']
        frontend = ['/bin/bash', str(RELEASE / 'navigation_frontend.sh')]
        lib = prefix / 'lib/libgomp.so.1'
        if not lib.is_file():
            raise ValueError('Missing localization OpenMP runtime ' + str(lib))
        # On ARM64 the wheel's private OpenMP runtime needs static TLS before
        # ROS loads its plugins. Keep both preloads local to this child.
        gomp = RELEASE.parent / 'packages/small-gicp-1.0.1/lib/small_gicp.libs'
        preload = os.pathsep.join(map(str, [lib, *gomp.glob('libgomp*.so*')]))

        start = self.processes.start
        from nav_deskew import factory_mode
        factory = factory_mode()
        if not factory:
            start('sensor_clock', frontend + ['clock'], env)
            start('fastlio_mapping', frontend + ['lio'], env)
            start('nav_reference', python + [str(RELEASE / 'nav_reference.py')], env)
        if calibration is not None:
            ekf_env = env.copy()
            command = ekf_command(ekf_env)
            if factory:
                # Match the factory pose cadence without changing FAST-LIO.
                command += ['-r', '/as2_nav/lio_odom:=/as2_nav/factory_odom',
                            '-p', 'frequency:=50.0']
            start('as2_ekf', command, ekf_env)
            self.odometry_filter = 'EKF'
            adapter = 'nav_factory' if factory else 'nav_sensors'
            start(adapter, python + [str(RELEASE / (adapter + '.py'))], env)
        start(
            'nav_localization',
            python + [str(RELEASE / 'nav_localization.py')],
            dict(env, LD_PRELOAD=preload),
        )
        start('nav_perception', python + [str(RELEASE / 'nav_perception.py')], env)
        if factory and (RELEASE/'libas2_scan.so').is_file():
            from nav_accumulated import Accumulation
            try:
                self.accumulation = Accumulation(self.directory, RELEASE, python, env)
            except OSError as exc:
                self.nav.node.get_logger().warning(f'Patrol history unavailable: {exc}')
        if Path(driver).is_file():
            start('nav_driver', frontend + ['drive'], env)
        else:
            self.missing.append('Actual robot velocity adapter is not installed: ' + driver)

    def snapshot(self):
        current = self.nav.localization
        result = dict(phase='localizing', error='', requirements=self.missing, localization=current)
        failure = self.failure or ('Navigation stack closed' if self.closed else self.processes.failure())
        if failure:
            return dict(result, phase='error', error=failure)

        if self.odometry_filter:
            result['odometryFilter'] = self.odometry_filter

        # The same map solution and transform gate startup and continued readiness.
        localized = (
            current.get('mapId') == self.map_id
            and current.get('localized') is True
            and frame_available(self.nav)
        )
        if localized and self.native is None:
            try:
                self.native = self.nav(self.directory)
            except Exception as exc:
                self.failure = str(exc)
                self.close()
                return dict(result, phase='error', error=self.failure)
        if self.native is not None:
            result.update(self.native.snapshot())
        if self.missing:
            result['message'] = '等待真实机身至雷达 IMU 的安装外参，当前没有机身定位。'
        if result['phase'] == 'ready' and (self.missing or not localized):
            result['phase'] = 'localizing'
        return result

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            if self.native is not None:
                self.native.close()
        finally:
            self.processes.close()
            if self.accumulation:
                self.accumulation.close()


if __name__ == '__main__':
    import sys

    if sys.argv[1:] != ['--check']:
        raise SystemExit('Use --check for dependency inspection')
    check()
