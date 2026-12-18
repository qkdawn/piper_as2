"""Alternate existing task bridge and whole-route executor on one isolated course."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import statistics
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def sources():
    paths = sorted((ROOT/'ros2_ws/src/as2_localization/as2_localization').glob('*.py'))
    paths += [ROOT/p for p in ('onboard/navigation.py','onboard/waypoint_navigation.py',
        'ros2_ws/check_patrol.py','ros2_ws/check_waypoint_patrol.py','ros2_ws/task_resources.py')]
    return hashlib.sha256(b''.join(str(p.relative_to(ROOT)).encode()+p.read_bytes() for p in paths)).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--follower', required=True, help='absolute experimental binary path in WSL')
    options = parser.parse_args()
    directory = ROOT/'.cache'/('task-executor-comparison-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    directory.mkdir(parents=True)
    report = dict(route=[[0,.85,None],[0,1.65,1.5707963267948966]],
                  waypoint_pause_ms=0, trials=[], summary={})
    for index, kind in enumerate(('baseline','waypoint','waypoint','baseline','baseline','waypoint')):
        command = ['wsl','-d','AS2-ROS2','--exec','bash','ros2_ws/run-offline.sh','check-patrol']
        command += ['--task-baseline'] if kind == 'baseline' else [
            '--waypoint-follower',options.follower,'--waypoint-pause-ms','0']
        before = sources()
        output = subprocess.run(command,cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=120)
        (directory/f'{index+1}-{kind}.log').write_text(output.stdout+'\n'+output.stderr,encoding='utf-8')
        results = []
        for line in output.stdout.splitlines():
            try: value = json.loads(line)
            except ValueError: continue
            if isinstance(value,dict) and value.get('executor') == kind: results.append(value)
        trial = dict(executor=kind,returncode=output.returncode,source_sha256=before,source_changed=before!=sources())
        if results: trial.update(result=results[-1])
        report['trials'].append(trial)
        (directory/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(json.dumps(trial),flush=True)
    for kind in ('baseline','waypoint'):
        trials = [t for t in report['trials'] if t['executor']==kind]
        successful = [t['result'] for t in trials if t['returncode']==0 and
                      t.get('result',{}).get('phase')=='arrived' and not t['source_changed']]
        report['summary'][kind] = dict(successes=len(successful),attempts=len(trials),
            medians={key:statistics.median(r['resources'][key] for r in successful)
                     for key in ('wall_s','cpu_s','peak_pss_mib')} if successful else {})
    report['same_source'] = len({t['source_sha256'] for t in report['trials']})==1 and not any(t['source_changed'] for t in report['trials'])
    (directory/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(dict(summary=report['summary'],same_source=report['same_source'],report=str(directory/'report.json'))),flush=True)


if __name__ == '__main__': main()
