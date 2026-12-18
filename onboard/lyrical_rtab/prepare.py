"""Create a separate Lyrical adapter from the installed AS2 0.23.14 survey release."""
from pathlib import Path
import hashlib
import shutil

src = Path.home()/'.local/as2-rtab/0.23.14-01a28892/survey'
dst = Path(__file__).resolve().parent
if src == dst:
    raise RuntimeError('Refusing to overwrite the original capture release')
base = {
    'profile_as2.py':'be0f4bdf81c5dc90e8819e1aac0cec63f39ed2d1ca1f1537774c9910f4085dc8',
    'replay.py':'4f80c445b079116c00d40c14fb4ce9e7f26b0880401355e9bb3b7242becc3416',
    'slam.py':'09cda57bb21541380e44b8dbecfad56e431628ab353fa71dab0ee1cf479c105e',
    'rtab_capture.py':'8df1f3f12acce04ca288795bd22b32b16fb03a321822011d22b0966b4945ec5d',
    'preview.py':'cf9e7b394d39cd3c15562754225f737cded93bddc14d27d4cff00856c6eae0cc',
}
for name, digest in base.items():
    if hashlib.sha256((src/name).read_bytes()).hexdigest()!=digest:
        raise ValueError('Unexpected AS2 survey source: '+name)
for name in ('libpreview.so','floor-fit','worker','pcd.py','nav_sensors.py','nav_reference.py',
             'nav_calibration.py','nav_localization.py','lio_registration.py'):
    shutil.copy2(src/name,dst/name)

text = (src/'profile_as2.py').read_text()
text = text[:text.index('def profile(')] + """def preview_meta(job, digest, data):
    return dict(sha=digest, encoding=PREVIEW_CODEC, points=preview_count(data))


def isolate_replay():
    os.environ.update(ROS_DOMAIN_ID='195')


def record_command(bag):
    return [sys.executable,'-Bu',HERE/'record.py',bag]


""" + text[text.index('def verify_bag('):text.index('def main(')]
(dst/'profile_as2.py').write_text(text.rstrip()+'\n')
text = (src/'slam.py').read_text().replace(
    'child = subprocess.Popen(profile_as2.record_command(folder),',
    "child = subprocess.Popen(profile_as2.record_command(folder), env=dict(os.environ,ROS_DOMAIN_ID='193'),")
text = text.replace('        rclpy.spin(node)', """        from rclpy.executors import ExternalShutdownException
        try:
            rclpy.spin(node)
        except (ExternalShutdownException, KeyboardInterrupt):
            pass""")
(dst/'slam.py').write_text(text)
text = (src/'preview.py').read_text().replace('    run(Path(sys.argv[1]))', """    from rclpy.executors import ExternalShutdownException
    try:
        run(Path(sys.argv[1]))
    except ExternalShutdownException:
        pass  # Normal SIGTERM when recording ends.""")
(dst/'preview.py').write_text(text)
text = (src/'replay.py').read_text().split("if __name__==")[0]
text = text.replace("BIN = 'ros2_ws/install/fast_lio/lib/fast_lio/fastlio_mapping'",
                    "BIN = Path(os.environ['AS2_HOME'])/'lyrical-lio/fastlio_mapping'")
text = text.replace("PARAMS = 'ros2_ws/src/fast_lio/config/jt128.yaml'",
                    "PARAMS = Path(os.environ['AS2_HOME'])/'navigation-current/fastlio.yaml'")
text = text.replace("msg.header.frame_id!='hesai_lidar'", "msg.header.frame_id not in ('hesai_lidar','utlidar_lidar')")
# JT128 bridge shifts header to ROS time, keeping device packet times unchanged.
text = text.replace("field('ring','<u2').max()!=127 or abs(stamps[0]*1e9-stamp)>1000000",
                    "field('ring','<u2').max()>127 or (msg.header.frame_id=='hesai_lidar' and abs(stamps[0]*1e9-stamp)>1000000)")
text = text.replace("end=round(stamps[-1]*1e9)", "end=stamp+round((stamps[-1]-stamps[0])*1e9)")
(dst/'replay.py').write_text(text.rstrip()+'\n')
text = (src/'rtab_capture.py').read_text().replace("ROOT = HERE / 'versions'",
    "ROOT = Path(os.environ.get('AS2_RTAB_VERSIONS', HERE / 'versions'))")
(dst/'rtab_capture.py').write_text(text)
if (src/'versions').exists() and not (dst/'versions').exists():
    shutil.copytree(src/'versions',dst/'versions')
