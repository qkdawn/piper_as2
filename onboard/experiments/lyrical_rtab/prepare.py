"""Create a separate Lyrical adapter from the installed AS2 0.23.14 survey release."""
from pathlib import Path
import hashlib
import shutil


SURVEY = Path.home()/'.local/as2-rtab/0.23.14-01a28892/survey'
PINNED = {
    'profile_as2.py':'be0f4bdf81c5dc90e8819e1aac0cec63f39ed2d1ca1f1537774c9910f4085dc8',
    'replay.py':'4f80c445b079116c00d40c14fb4ce9e7f26b0880401355e9bb3b7242becc3416',
    'slam.py':'09cda57bb21541380e44b8dbecfad56e431628ab353fa71dab0ee1cf479c105e',
    'rtab_capture.py':'8df1f3f12acce04ca288795bd22b32b16fb03a321822011d22b0966b4945ec5d',
    'preview.py':'cf9e7b394d39cd3c15562754225f737cded93bddc14d27d4cff00856c6eae0cc',
}
COPY = ('libpreview.so', 'floor-fit', 'worker', 'pcd.py', 'nav_sensors.py', 'nav_reference.py',
        'nav_calibration.py', 'nav_localization.py', 'lio_registration.py')


def anchor(text, marker):
    if text.count(marker) != 1:
        raise ValueError(f'Expected one survey patch target: {marker!r}')
    return text.index(marker)


def replace_once(text, marker, replacement):
    offset = anchor(text, marker)
    return text[:offset] + replacement + text[offset+len(marker):]


def adapt(sources):
    """Keep the version-specific changes independent of file installation."""
    outputs = {}
    text = sources['profile_as2.py']
    text = text[:anchor(text, 'def profile(')] + """def preview_meta(job, digest, data):
    return dict(sha=digest, encoding=PREVIEW_CODEC, points=preview_count(data))


def isolate_replay():
    os.environ.update(ROS_DOMAIN_ID='195')


def record_command(bag):
    return [sys.executable,'-Bu',HERE/'record.py',bag]


""" + text[anchor(text, 'def verify_bag('):anchor(text, 'def main(')]
    outputs['profile_as2.py'] = text.rstrip()+'\n'
    text = replace_once(sources['slam.py'],
        'child = subprocess.Popen(profile_as2.record_command(folder),',
        "child = subprocess.Popen(profile_as2.record_command(folder), env=dict(os.environ,ROS_DOMAIN_ID='193'),")
    text = replace_once(text, '        rclpy.spin(node)', """        from rclpy.executors import ExternalShutdownException
        try:
            rclpy.spin(node)
        except (ExternalShutdownException, KeyboardInterrupt):
            pass""")
    outputs['slam.py'] = text
    text = replace_once(sources['preview.py'], '    run(Path(sys.argv[1]))', """    from rclpy.executors import ExternalShutdownException
    try:
        run(Path(sys.argv[1]))
    except ExternalShutdownException:
        pass  # Normal SIGTERM when recording ends.""")
    outputs['preview.py'] = text
    text = sources['replay.py']
    text = text[:anchor(text, "if __name__==")]
    text = replace_once(text, "BIN = 'ros2_ws/install/fast_lio/lib/fast_lio/fastlio_mapping'",
                        "BIN = Path(os.environ['AS2_HOME'])/'lyrical-lio/fastlio_mapping'")
    text = replace_once(text, "PARAMS = 'ros2_ws/src/fast_lio/config/jt128.yaml'",
                        "PARAMS = Path(os.environ['AS2_HOME'])/'navigation-current/fastlio.yaml'")
    text = replace_once(text, "msg.header.frame_id!='hesai_lidar'", "msg.header.frame_id not in ('hesai_lidar','utlidar_lidar')")
    # JT128 bridge shifts header to ROS time, keeping device packet times unchanged.
    text = replace_once(text, "field('ring','<u2').max()!=127 or abs(stamps[0]*1e9-stamp)>1000000",
                        "field('ring','<u2').max()>127 or (msg.header.frame_id=='hesai_lidar' and abs(stamps[0]*1e9-stamp)>1000000)")
    text = replace_once(text, "end=round(stamps[-1]*1e9)", "end=stamp+round((stamps[-1]-stamps[0])*1e9)")
    outputs['replay.py'] = text.rstrip()+'\n'
    text = replace_once(sources['rtab_capture.py'], "ROOT = HERE / 'versions'",
        "ROOT = Path(os.environ.get('AS2_RTAB_VERSIONS', HERE / 'versions'))")
    outputs['rtab_capture.py'] = text
    for name, code in outputs.items():
        compile(code, name, 'exec')
    return outputs


def prepare(src, dst):
    if src.resolve() == dst.resolve():
        raise RuntimeError('Refusing to overwrite the original capture release')
    sources = {}
    for name, digest in PINNED.items():
        data = (src/name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('Unexpected AS2 survey source: '+name)
        sources[name] = data.decode('utf8').replace('\r\n', '\n')
    outputs = adapt(sources)

    # These host binaries/helpers vary by installation. Record their exact inputs
    # before writing, then verify the copies without assuming a known host build.
    hashes = {name: hashlib.sha256((src/name).read_bytes()).hexdigest() for name in COPY}
    for name, digest in hashes.items():
        shutil.copy2(src/name, dst/name)
        if hashlib.sha256((dst/name).read_bytes()).hexdigest() != digest:
            raise ValueError('Survey copy mismatch: '+name)
    for name, code in outputs.items():
        (dst/name).write_bytes(code.encode('utf8'))
    if (src/'versions').exists() and not (dst/'versions').exists():
        shutil.copytree(src/'versions', dst/'versions')


if __name__ == '__main__':
    prepare(SURVEY, Path(__file__).resolve().parent)
