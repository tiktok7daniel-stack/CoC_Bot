"""Bounded read-only live troop proof. No actions, injection or model connection.

Requires the explicitly selected official emulator and temporarily enabled root.
Screenshot review must establish that the match is still active. Vector membership
alone does not distinguish a running match from a retained post-match world.
"""
import argparse
import json
from pathlib import Path
import time
from . import fine_clock
from .device import Device, PACKAGE
from .game_build import build_offsets


def decode(obj, version=160635013, abi='x86_64'):
    offs=build_offsets(version, abi)
    owner_w,x_w,y_w,card_w=offs['entity_owner_word'],offs['entity_x_word'],offs['entity_y_word'],offs['entity_card_word']
    w=obj.get('words',[])
    if len(w)<=card_w or not 5000000<=w[0]<5100000:
        raise ValueError('Object ID invalid or allocation reused')
    if obj.get('membership_matches')!=1:
        raise ValueError('Not uniquely in the current object manager vector')
    name=obj.get('data_name_candidate')
    if not name or w[owner_w] not in (0,1) or not 0<=w[x_w]<=18000 or not 0<=w[y_w]<=32000:
        raise ValueError('Identity/side/coordinates invalid')
    return dict(object_id=w[0],name=name,owner=w[owner_w],x=w[x_w],y=w[y_w],card_id=w[card_w],
                address=obj['address'],vtable_offset=obj['vtable_offset'],
                vector_count=obj['manager_vector_count'])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--name',required=True);p.add_argument('--seconds',type=int,default=50)
    p.add_argument('--out',required=True,type=Path);a=p.parse_args()
    if not 1<=a.seconds<=90:raise ValueError('Maximum90seconds')
    a.out.mkdir(parents=True,exist_ok=False)
    from .memory_state import Reader
    reader=Reader();build=reader.verify_build();d=reader.device;pid=reader.pid
    version=build['version']
    deadline=time.monotonic()+a.seconds;selected=None;samples=[];attempt=0
    (a.out/'manifest.json').write_text(json.dumps(dict(package=PACKAGE,pid=int(pid),serial=d.serial,
        game_version=version,desired_name=a.name,read_only=True,screen_phase_requires_review=True),indent=2))
    while time.monotonic()<deadline and len(samples)<8 and not (a.out/'STOP').exists():
        if d.foreground_package()!=PACKAGE:raise ValueError('Game left foreground')
        if d.call('shell','pidof',PACKAGE)!=pid:raise ValueError('Game process changed')
        command='scan' if selected is None else 'read '+selected['address']
        started=fine_clock.now_ns()
        out=d.call('shell',f"su -c '/data/local/tmp/royalmind_memory_probe {pid} {command}'")
        ended=fine_clock.now_ns();attempt+=1
        rows=[json.loads(s) for s in out.splitlines() if s.startswith('{')]
        valid=[]
        for row in rows:
            try:r=decode(row,version=version)
            except ValueError:continue
            if r['name']==a.name:valid.append((r,row))
        if selected is None and valid:
            selected=sorted(valid,key=lambda v:v[0]['object_id'])[-1][0]
        match=[v for v in valid if selected and v[0]['object_id']==selected['object_id'] and v[0]['address']==selected['address']]
        if match:
            value,raw=match[0];n=len(samples)
            value.update(read_started_ns=started,read_ended_ns=ended,read_ms=(ended-started)/1e6)
            # Device.capture writes sample-NN.json; keep memory in a distinct file.
            (a.out/f'sample-{n:02}.memory.json').write_text(json.dumps(dict(decoded=value,raw=raw),indent=2))
            d.capture(a.out/f'sample-{n:02}.png')
            samples.append(value);print(json.dumps(value),flush=True)
        elif selected:
            print('Selected entity invalidated; stopping without reusing its address',flush=True);break
        time.sleep(.35)
    report=dict(attempts=attempt,samples=samples,position_changed=len({(r['x'],r['y']) for r in samples})>1,
                verified=False,reason='Requires visual active-match and identity comparison')
    (a.out/'report.json').write_text(json.dumps(report,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k!='samples'}),flush=True)


if __name__=='__main__':main()
