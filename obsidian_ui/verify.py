"""Validate the existing offline Native 08 prototype without altering production."""
import argparse, hashlib, json, os, platform, subprocess, sys, tempfile
from png_validation import valid_screenshot
from pathlib import Path
ROOT = Path(__file__).resolve().parent
APP = ROOT / 'obsidian_native_08'
MANIFEST_HASH = 'b286bbef0a364df156079bcbb52917e3f29c7c9b03eab650c47ea995d9ef64d8'

def source_integrity(app=APP):
    try:
        manifest = app / 'SHA256SUMS.txt'
        raw = manifest.read_bytes()
        if hashlib.sha256(raw).hexdigest() != MANIFEST_HASH: return False
        for line in raw.decode('utf-8').splitlines():
            expected, name = line.split('  ', 1)
            file = app / name
            if file.is_symlink() or not file.resolve().is_relative_to(app.resolve()): return False
            if hashlib.sha256(file.read_bytes()).hexdigest() != expected: return False
        return True
    except (OSError, ValueError): return False

def run(cmd, log, timeout, env=None):
    with log.open('wb') as out:
        try:
            return subprocess.run(cmd, cwd=APP, stdout=out, stderr=subprocess.STDOUT,
                                  timeout=timeout, env=env, check=False).returncode
        except subprocess.TimeoutExpired:
            out.write(b'\nERROR: process timed out\n'); return 124
        except OSError as e:
            out.write(str(e).encode('utf-8', 'replace')); return 125

def native_status(code, report, screenshots):
    if code == 2: return 'BLOCKED'
    if code != 0: return 'FAIL'
    try:
        data = json.loads(report.read_text(encoding='utf-8'))
        checks = data['checks']
        names = {c['name'] for c in checks if c.get('pass') is True}
        if len(names) != len(checks): return 'FAIL'
        required = {'Root window visible','Workspace chosen','Collection loaded','Collection navigation','Search event','Detail selection','Saved preference','Settings navigation','Preferences reloaded','Command search navigation','Minimum viewport','No QML warnings','Screenshot collection','Screenshot settings','Screenshot overview-compact'}
        if data['status'] != 'PASS' or data.get('warnings') or not required <= names or not all(c.get('pass') is True for c in checks): return 'FAIL'
        for name in ('collection','settings','overview-compact'):
            if not valid_screenshot(screenshots / (name+'.png')): return 'FAIL'
    except (OSError, ValueError, KeyError, TypeError, AttributeError): return 'FAIL'
    return 'PASS'

def main():
    p=argparse.ArgumentParser(); p.add_argument('--install', action='store_true', help='Install pinned Qt wheels in a disposable virtual environment from official PyPI'); p.add_argument('--offscreen',action='store_true',help='Use software offscreen rendering; not a native display test'); args=p.parse_args()
    root=ROOT/'results'; root.mkdir(exist_ok=True)
    results=Path(tempfile.mkdtemp(prefix='validation-',dir=root)); print('Results:',results,flush=True)
    summary={'status':'BLOCKED','platform':platform.system(),'python':platform.python_version(),'render_mode':'offscreen-software' if args.offscreen else 'desktop-default','steps':{},'limits':['No production integration','No GPU performance or manual usability certification']}
    def finish(status, code):
        summary['status']=status; (results/'summary.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8'); print(status,flush=True); return code
    summary['steps']['source_integrity'] = source_integrity()
    if not summary['steps']['source_integrity']: return finish('FAIL',1)
    code=run([sys.executable,'-m','unittest','discover','-s','tests','-v'],results/'logic.log',60)
    summary['steps']['logic_exit']=code
    if code: return finish('FAIL',1)
    with tempfile.TemporaryDirectory(prefix='obsidian-qt-') as tmp:
        interpreter=sys.executable
        if args.install:
            code=run([sys.executable,'-m','venv',tmp],results/'venv.log',120); summary['steps']['venv_exit']=code
            if code: return finish('BLOCKED',2)
            interpreter=str(Path(tmp)/('Scripts/python.exe' if os.name=='nt' else 'bin/python'))
            env={k:v for k,v in os.environ.items() if not k.startswith('PIP_')}; env['PIP_CONFIG_FILE']=os.devnull
            code=run([interpreter,'-m','pip','--isolated','--disable-pip-version-check','install','--only-binary=:all:','--index-url','https://pypi.org/simple','-r',str(APP/'requirements.txt')],results/'install.log',600,env)
            summary['steps']['install_exit']=code
            if code: return finish('BLOCKED',2)
        code=run([interpreter,'-c','import PySide6; print(PySide6.__version__); v=tuple(int(x) for x in PySide6.__version__.split(".")[:3]); assert v >= (6,8,3)'],results/'runtime.log',30); summary['steps']['runtime_exit']=code
        if code: return finish('BLOCKED',2)
        summary['runtime_pyside6']=(results/'runtime.log').read_text(encoding='utf-8').strip()
        env=dict(os.environ)
        if args.offscreen: env.update(QT_QPA_PLATFORM='offscreen',QT_QUICK_BACKEND='software')
        report=results/'native.json'; shots=results/'screenshots'
        code=run([interpreter,str(APP/'main.py'),'--smoke','--report',str(report),'--screenshots',str(shots)],results/'native.log',40,env); summary['steps']['native_exit']=code
        status=native_status(code,report,shots)
        return finish(status,{'PASS':0,'FAIL':1,'BLOCKED':2}[status])
if __name__=='__main__': raise SystemExit(main())
