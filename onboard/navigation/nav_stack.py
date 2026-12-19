"""Start the existing FAST-LIO, Locator, CMU and native Nav2 deployment together."""
import ast
from importlib import import_module
import json
import os
from pathlib import Path
import signal
import subprocess

from nav_launch import NavLauncher, NODES, executable, verified_parameters


RELEASE=Path(__file__).resolve().parent
REMAPS={name:[('cmd_vel','cmd_vel_nav')] for name in
        ('controller_server','behavior_server','velocity_smoother')}


def ekf_command(env):
    # Keep the ARM overlay private to the filter. Nav2 keeps its original prefix.
    overlay = RELEASE.parent/'nav-ekf-8244f93b'/'ros'
    for key, path in [('LD_LIBRARY_PATH', overlay/'lib'), ('AMENT_PREFIX_PATH', overlay)]:
        env[key] = os.pathsep.join(filter(None, [str(path), env.get(key)]))
    return [str(overlay/'lib/robot_localization/ekf_node'), '--ros-args',
            '--params-file', str(RELEASE/'ekf.yaml'), '-r', '__node:=as2_ekf',
            '-r', 'odometry/filtered:=/odom']


def check_ekf():
    env = os.environ.copy()
    exe = ekf_command(env)[0]
    if not os.access(exe, os.X_OK) or not (RELEASE/'ekf.yaml').is_file():
        raise ValueError('Missing AS2 EKF executable or configuration')
    result = subprocess.run(['ldd', exe], env=env, capture_output=True, text=True, check=True)
    if 'not found' in result.stdout:
        raise RuntimeError(result.stdout)


def requirements():
    from nav_calibration import load
    values, _ = load()
    return [] if values is not None else ['AS2_NAV_BASE_FROM_BODY: measured body-to-standing-footprint mounting transform is not configured']


def check():
    """Dependency inspection only. No ROS node, sensor subscription or process."""
    prefix=Path(os.environ['AS2_NAV_PREFIX'])
    parameters=Path(os.environ.get('AS2_NAV_PARAMETERS',RELEASE/'navigation.yaml'))
    verified_parameters(parameters,os.environ.get('AS2_NAV_PARAMETERS_MANIFEST'))
    prefixes=[p for p in os.environ.get('AMENT_PREFIX_PATH',str(prefix)).split(os.pathsep) if p]
    check_ekf()
    for package,name in NODES:executable(package,name,prefixes)
    for path in RELEASE.glob('*.py'):ast.parse(path.read_text(encoding='utf-8-sig'))
    for name in ('nav_localization.py','nav_perception.py','nav_clock.py','nav_sensors.py','nav_diagnostics.py',
                 'lio_registration.py','recorded_obstacles.py','scan_projection.py','pcd.py','fastlio.yaml','navigation_frontend.sh'):
        if not (RELEASE/name).is_file():raise ValueError('Missing deployment artifact '+name)
    cmu=Path(os.environ.get('AS2_NAV_CMU',str(RELEASE/'cmu_live')))
    if not cmu.is_file() or not os.access(cmu,os.X_OK):raise ValueError('Missing native CMU stream '+str(cmu))
    for module in ('rclpy', 'nav2_msgs.action', 'lifecycle_msgs.srv', 'tf2_ros',
                   'message_filters', 'numpy', 'yaml'):
        import_module(module)
    print(json.dumps(dict(nativeDependencies='available',requirements=requirements())))


def frame_available(nav):
    from rclpy.time import Time
    from tf2_ros import TransformException
    try:
        nav.buffer.lookup_transform('map','base_footprint',Time())
    except TransformException:
        return False
    return True


class StackLauncher:
    def __init__(self,node):
        os.environ.setdefault('AS2_NAV_PARAMETERS',str(RELEASE/'navigation.yaml'))
        self.nav=NavLauncher(node,remappings=REMAPS)

    def __call__(self,directory,map_id):
        return Stack(self.nav,directory,map_id)


class Stack:
    def __init__(self,nav,directory,map_id):
        self.native=None
        self.nav=nav
        self.directory,self.map_id=Path(directory),map_id
        self.nav.localization={}
        self.localization={}
        self.failure=''
        self.children=[]
        self.closed=False
        self.missing=requirements()
        directory=Path(directory)
        self.logs=directory
        env=dict(os.environ,AS2_NAV_MAP_FOLDER=str(directory),
                 AS2_NAV_CMU=os.environ.get('AS2_NAV_CMU',str(RELEASE/'cmu_live')))
        from nav_calibration import load
        calibration, _ = load()
        if calibration is not None:
            env['AS2_NAV_BASE_FROM_BODY'] = json.dumps(calibration)
        prefix=Path(env['AS2_NAV_PREFIX'])
        python=prefix/'bin/python'
        frontend=RELEASE/'navigation_frontend.sh'
        commands=[('sensor_clock',['/bin/bash',str(frontend),'clock']),
                  ('fastlio_mapping',['/bin/bash',str(frontend),'lio']),
                  ('nav_reference',[str(python),'-Bu',str(RELEASE/'nav_reference.py')])]
        if not self.missing:
            ekf_env = dict(env)
            commands.append(('as2_ekf', ekf_command(ekf_env)))
            commands.append(('nav_sensors',[str(python),'-Bu',str(RELEASE/'nav_sensors.py')]))
        commands.extend([('nav_localization',[str(python),'-Bu',str(RELEASE/'nav_localization.py')]),
                         ('nav_perception',[str(python),'-Bu',str(RELEASE/'nav_perception.py')])])
        # Driver integration is explicit. A missing driver never produces a
        # substitute velocity source or pretends the robot is ready to move.
        driver=env.get('AS2_NAV_DRIVER',str(RELEASE/'nav_drive.py'))
        if Path(driver).is_file():
            env['AS2_NAV_DRIVER']=driver
            commands.append(('nav_driver',['/bin/bash',str(frontend),'drive']))
        else:self.missing.append('Actual robot velocity adapter is not installed: '+driver)
        try:
            for name,args in commands:
                child_env=ekf_env if name=='as2_ekf' else dict(env)
                if name=='nav_localization':
                    lib=prefix/'lib/libgomp.so.1'
                    if not lib.is_file():raise ValueError('Missing localization OpenMP runtime '+str(lib))
                    child_env['LD_PRELOAD']=str(lib)
                else:child_env.pop('LD_PRELOAD',None)
                with (directory/(name+'.log')).open('ab') as log:
                    child=subprocess.Popen(args,env=child_env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
                self.children.append((name,child))
            # Localization owns map->odom. Costmaps start only after its
            # matching-map solution and measured footprint frame exist.
        except Exception:
            self.close()
            raise

    def snapshot(self):
        current=self.nav.localization
        if current:
            self.localization=dict(current)
        result=dict(phase='localizing',error='',requirements=self.missing,
                    localization=self.localization)
        if self.failure:
            result.update(phase='error',error=self.failure)
            return result
        if self.closed:
            result.update(phase='error',error='Navigation stack closed')
            return result
        for name,child in self.children:
            code=child.poll()
            if code is not None:
                result.update(phase='error',error=f'{name} exited ({code})')
                return result
        if self.native is None and current.get('mapId') == self.map_id and current.get('localized') is True:
            if frame_available(self.nav):
                try:
                    self.native=self.nav(self.directory,self.map_id)
                except Exception as exc:
                    self.failure=str(exc)
                    self.close()
                    result.update(phase='error',error=self.failure)
                    return result
        if self.native is not None:
            result.update(self.native.snapshot())
        if self.missing:
            result['message'] = '等待真实机身至雷达 IMU 的安装外参，当前没有机身定位。'
        if self.missing and result['phase']=='ready':result['phase']='localizing'
        return result

    def close(self):
        if self.closed:return
        self.closed=True
        if self.native:self.native.close()
        for _,child in reversed(self.children):
            try:os.killpg(child.pid,signal.SIGINT)
            except ProcessLookupError:pass
        for _,child in reversed(self.children):
            try:child.wait(timeout=5.)
            except subprocess.TimeoutExpired:
                try:os.killpg(child.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                child.wait()


if __name__=='__main__':
    import sys
    if sys.argv[1:]!=['--check']:raise SystemExit('Use --check for dependency inspection')
    check()
