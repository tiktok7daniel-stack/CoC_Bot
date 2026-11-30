"""Read saved offline smoke evidence; distinguish completed tests from blocked checks.
No inference, installation, network access, or game-client operation.
Exit 0 = recorded scope passed; 1 = failure/invalid evidence; 2 = blocked scope.
This does not certify external model quality or device compatibility.
"""
import argparse, hashlib, json, re
from pathlib import Path

SUITES = ('sim_numerics_tests', 'sim_A2_tests', 'runner_tests', 'research_view_tests')

def check_native(d):
    if str(d.get('status','')).startswith('BLOCKED:'):
        return 'BLOCKED', 'Native build unavailable'
    flags = [d['selftest'], d['determinism_in_process']['same_seed_identical'],
             d['determinism_cross_process']['identical'], d['determinism_cross_process']['equals_in_process'],
             d['idle_matches']['all_terminate']]
    if not all(v is True for v in flags):
        return 'FAIL', 'Native functional check failed'
    child = d['repo_engine_tests']
    if child['fail_lines'] != 0:
        return 'FAIL', 'Repository suite reported failures'
    if child['exit'] == 0 and child['pass_lines'] > 0:
        return 'PASS', 'Native checks and repository suite completed'
    # Only recognize the exact known missing handover dependency; other errors fail closed.
    if child['exit'] == 1 and child['pass_lines'] > 0 and any(
            "ImportError: cannot import name 'learn' from 'royale'" in s for s in child['tail']):
        return 'BLOCKED', f"Native checks passed; repository suite stopped after {child['pass_lines']} PASS lines (missing royale.learn)"
    return 'FAIL', 'Repository suite did not complete successfully'

def check_verdicts(d, expected):
    values = [x['pass'] for x in d['checks'].values()]
    if any(v is not True and v is not False and v is not None for v in values):
        return 'FAIL', 'Invalid verdict type'
    yes, no, obs = (sum(v is k for v in values) for k in (True, False, None))
    if yes + no != expected or no:
        return 'FAIL', f'{yes}/{expected} verdict checks passed; {no} failures'
    return 'PASS', f'{yes}/{expected} verdict checks passed; {obs} observations'

def check_suite(s):
    m = re.search(r'^Ran (\d+) tests? in ', s, re.M)
    if not m or int(m[1]) < 1 or not re.search(r'^OK\s*$', s, re.M):
        return 'FAIL', 'No unambiguous successful unittest completion'
    if re.search(r'^(FAILED|ERROR:|FAIL:)', s, re.M):
        return 'FAIL', 'Conflicting failure marker'
    return 'PASS', f'{m[1]} unit tests passed'

def audit(root):
    rows = []; hashes = {}
    def add(name, file, f, is_json=False):
        try:
            raw=(root/file).read_bytes(); hashes[file]=hashlib.sha256(raw).hexdigest()
            status, detail = f(json.loads(raw) if is_json else raw.decode('utf-8'))
        except FileNotFoundError:
            status, detail = 'BLOCKED', 'Evidence file missing'
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
            status, detail = 'FAIL', f'Invalid evidence: {type(exc).__name__}'
        rows.append(dict(step=name,status=status,detail=detail))
    for s in SUITES: add(s,s+'.log',check_suite)
    add('state_encoding','m020_state.json',lambda d:check_verdicts(d,14),True)
    add('component_diagnostics','m021_diag.json',lambda d:check_verdicts(d,15),True)
    add('native_engine','m019_native.json',check_native,True)
    add('evidence_view','research_view.json',lambda d:('PASS','Evidence linkage passed; not model quality') if d['linkage_ok'] is True else ('FAIL','Evidence linkage failed'),True)
    counts={s:sum(r['status']==s for r in rows) for s in ('PASS','FAIL','BLOCKED')}
    status='FAIL' if counts['FAIL'] else 'BLOCKED' if counts['BLOCKED'] else 'PASS'
    return dict(status=status,counts=counts,steps=rows,source_sha256=hashes,scope='Saved Linux restore smoke evidence only; not a new execution or quality certification')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('smoke_out',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    r=audit(a.smoke_out);a.output.write_text(json.dumps(r,indent=2,sort_keys=True)+'\n');print(r['status'],r['counts']);raise SystemExit({'PASS':0,'FAIL':1,'BLOCKED':2}[r['status']])
