"""Launch the validated native Nav2 profile, without sensors or motion commands."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess


NODES = [('nav2_map_server','map_server'), ('nav2_planner','planner_server'),
         ('nav2_controller','controller_server'), ('nav2_behaviors','behavior_server'),
         ('nav2_bt_navigator','bt_navigator'), ('nav2_velocity_smoother','velocity_smoother'),
         ('nav2_collision_monitor','collision_monitor'), ('nav2_lifecycle_manager','lifecycle_manager')]
MANAGED = [name for _,name in NODES if name != 'lifecycle_manager']


def verified_parameters(path, manifest=None):
    import yaml
    path = Path(path)
    manifest = Path(manifest) if manifest else Path(str(path)+'.sha256')
    raw = path.read_bytes()
    text = manifest.read_text(encoding='utf8').strip()
    if text.startswith('{'):
        digest = json.loads(text).get('sha256')
    else:
        digest = text.split()[0] if text else None
    if not isinstance(digest,str) or not re.fullmatch('[a-f0-9]{64}', digest):
        raise ValueError('导航配置清单缺少有效 SHA256')
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError('导航配置摘要与冻结清单不符')
    config = yaml.safe_load(raw)
    if not isinstance(config,dict):
        raise ValueError('导航配置格式无效')
    for _,name in NODES:
        if not isinstance(config.get(name,{}).get('ros__parameters'),dict):
            raise ValueError('导航配置缺少 '+name)
    if not all(key in config for key in ('global_costmap','local_costmap')):
        raise ValueError('导航配置缺少全局或局部代价地图')
    return config


def executable(package, name, prefixes):
    for prefix in prefixes:
        path = Path(prefix)/'lib'/package/name
        if path.is_file() and os.access(path,os.X_OK): return path
    raise ValueError('未安装原生导航组件 '+package+'/'+name)


def normalize(config, directory, source, prefixes):
    """Only deployment paths, wall clock, and managed-node ownership change."""
    result = deepcopy(config)
    for name in list(result):
        if name not in MANAGED + ['lifecycle_manager','global_costmap','local_costmap']:
            del result[name]
    def walk(obj):
        if isinstance(obj,dict):
            for key,value in obj.items():
                if key == 'use_sim_time': obj[key] = False
                elif key == 'lattice_filepath' and value:
                    path = Path(value)
                    suffix = Path(*path.parts[-1 - path.parts[::-1].index('share'):]) if 'share' in path.parts else None
                    candidates = [Path(p)/suffix for p in prefixes] if suffix else []
                    if path.is_absolute(): candidates.append(path)
                    found = next((p for p in candidates if p.is_file()),None)
                    provenance = Path(source).parent/'configuration.json'
                    digest = json.loads(provenance.read_text()).get('lattice_sha256')
                    if found is None or not isinstance(digest,str) or hashlib.sha256(found.read_bytes()).hexdigest() != digest:
                        raise ValueError('已安装运动原语与冻结配置来源不一致')
                    obj[key] = str(found.resolve())
                elif key in ('default_nav_to_pose_bt_xml','default_nav_through_poses_bt_xml') and value:
                    path = Path(value)
                    candidates = [Path(source).parent/path.name]
                    if 'behavior_trees' in path.parts:
                        suffix = Path(*path.parts[-1 - path.parts[::-1].index('share'):]) if 'share' in path.parts else Path('share/nav2_bt_navigator/behavior_trees')/path.name
                        candidates.extend(Path(p)/suffix for p in prefixes)
                    if path.is_absolute(): candidates.append(path)
                    found = next((p for p in candidates if p.is_file()),None)
                    if found is None: raise ValueError('未安装行为树 '+path.name)
                    obj[key] = str(found.resolve())
                else: walk(value)
        elif isinstance(obj,list):
            for item in obj:walk(item)
    walk(result)
    result['map_server']['ros__parameters']['yaml_filename'] = str(Path(directory,'map.yaml').resolve())
    life = result['lifecycle_manager']['ros__parameters']
    life.update(node_names=MANAGED, autostart=True)
    for name in MANAGED + ['lifecycle_manager']:
        result[name]['ros__parameters']['use_sim_time'] = False
    return result


class NavLauncher:
    """Attach to the spinning bridge node. The parent owns localization startup."""
    def __init__(self,node,parameters=None,manifest=None,remappings=None):
        from nav2_msgs.action import NavigateToPose
        from rclpy.action import ActionClient
        from std_msgs.msg import String
        from tf2_ros import Buffer,TransformListener
        self.node = node
        self.parameters = Path(parameters or os.environ['AS2_NAV_PARAMETERS'])
        self.manifest = manifest or os.environ.get('AS2_NAV_PARAMETERS_MANIFEST')
        self.remappings = remappings or {}
        for name in ('controller_server','behavior_server','velocity_smoother'):
            if not self.remappings.get(name):
                raise ValueError('请明确配置原有速度通道的重映射 '+name)
        self.prefixes = [p for p in os.environ.get('AMENT_PREFIX_PATH','').split(os.pathsep) if p]
        self.client = ActionClient(node,NavigateToPose,'/navigate_to_pose')
        self.buffer = Buffer()
        self.listener = TransformListener(self.buffer,node)
        self.localization = {}
        node.create_subscription(String,'/as2_nav/localization',self.receive,10)

    def receive(self,msg):
        try: value = json.loads(msg.data)
        except (ValueError,TypeError):return
        if isinstance(value,dict):self.localization = value

    def __call__(self,directory,map_id):
        self.localization = {}
        if not Path(directory, 'map.yaml').is_file():
            raise ValueError('缺少已校验的导航地图')
        config = normalize(verified_parameters(self.parameters,self.manifest),directory,self.parameters,self.prefixes)
        binaries = [(name,executable(package,name,self.prefixes)) for package,name in NODES]
        return NativeRuntime(self,directory,map_id,config,binaries)

    def localized(self,map_id):
        from rclpy.time import Time
        from tf2_ros import TransformException
        if self.localization.get('mapId') != map_id or self.localization.get('localized') is not True:
            return False
        if not self.client.server_is_ready():return False
        try:self.buffer.lookup_transform('map','base_footprint',Time())
        except TransformException:return False
        return True


class NativeRuntime:
    def __init__(self,launcher,directory,map_id,config,binaries):
        import yaml
        from lifecycle_msgs.srv import GetState
        self.launcher,self.map_id = launcher,map_id
        self.children,self.clients,self.pending,self.states = [],{}, {},{}
        self.closed = False
        self.directory = Path(directory)
        self.path = self.directory/'nav2.yaml'
        self.path.write_text(yaml.safe_dump(config),encoding='utf8')
        try:
            for name,binary in binaries:
                args = [str(binary),'--ros-args','--params-file',str(self.path)]
                for src,dst in launcher.remappings.get(name,[]):args.extend(['-r',src+':='+dst])
                with (self.directory/(name+'.log')).open('ab') as log:
                    self.children.append((name,subprocess.Popen(args,stdout=log,stderr=subprocess.STDOUT)))
            for name in MANAGED:
                self.clients[name] = launcher.node.create_client(GetState,'/'+name+'/get_state')
        except Exception:
            self.close()
            raise

    def snapshot(self):
        from lifecycle_msgs.srv import GetState
        if self.closed:return dict(phase='error',error='导航运行已关闭')
        for name,child in self.children:
            code=child.poll()
            if code is not None:return dict(phase='error',error=f'{name} 已退出 ({code})')
        for name,client in self.clients.items():
            if not client.service_is_ready():
                self.states[name] = None
                continue
            future=self.pending.get(name)
            if future is not None and future.done():
                try:self.states[name]=future.result().current_state.id
                except Exception:self.states[name]=None
                del self.pending[name]
            if name not in self.pending and client.service_is_ready():
                self.pending[name]=client.call_async(GetState.Request())
        ready = all(self.states.get(name)==3 for name in MANAGED) and self.launcher.localized(self.map_id)
        return dict(phase='ready' if ready else 'localizing', error='',lifecycles=dict(self.states))

    def close(self):
        if self.closed:return
        self.closed = True
        for name,child in reversed(self.children):
            if child.poll() is None:child.send_signal(signal.SIGINT)
        for name,child in reversed(self.children):
            try:child.wait(timeout=5.)
            except subprocess.TimeoutExpired:
                child.kill();child.wait()
        for client in self.clients.values():self.launcher.node.destroy_client(client)
