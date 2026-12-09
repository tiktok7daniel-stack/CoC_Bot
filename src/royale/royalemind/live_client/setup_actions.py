"""Explicit setup actions, restricted to a separately named RoyalMind device."""
import argparse,json,subprocess,sys,time
from contextlib import contextmanager,nullcontext
from pathlib import Path
from .device import run,Device,MuMuManagerTimeout,adb_device_state,android_major,expected_android_label,info,is_supported_android,parse_mumu_devices,with_android_version,PACKAGE
from .install_config import DEDICATED_NAMES,ROOT,PROFILE,adb_executable,load_profile,mumu_directory,save_profile
from .platform_os import IS_MACOS,IS_WINDOWS,lock_file,open_path

PLAY_UPDATE_ACTIVITY='com.android.vending/com.google.android.finsky.installservice.BlockingUpdateFlowActivity'
GAME_UPDATE_MESSAGE='Google Play is blocking Clash Royale with a required update. Check the prompt in MuMu.'
SEPARATE_TAB_MESSAGE=('Clash Royale is open in its own MuMu tab, which RoyaleMind cannot see or control. In the MuMu device window, '
                    'open the menu (top right) > Settings > Other, turn off Keep alive and restart the device, then click Open Clash Royale.')


def _game_on_other_display(device):
    try:return device.game_on_other_display() is True
    except Exception:return False


def explain_game_state(device,state,message,foreground,check_ready=True):
    """Setup's Check game: refine (state, message) for a game that is blocked or out of reach.

    check_ready=False (a session is playing) skips the extra adb dump for a game that reads as ready."""
    if state=='not_running' and foreground==PLAY_UPDATE_ACTIVITY:
        return state,GAME_UPDATE_MESSAGE
    # 'ready' too: a focused game tab on another display reads as the foreground app, but RoyaleMind
    # sees and taps only the main display. Reported only when the game has no task on display 0.
    if (state=='not_running' or (state=='ready' and check_ready)) and _game_on_other_display(device):
        return 'not_running',SEPARATE_TAB_MESSAGE
    return state,message


def _is_mumutool(directory):
    d=Path(directory)
    return not IS_WINDOWS and (d/'mumutool').is_file() and not (d/'MuMuManager.exe').is_file()


def helper_source(name, abi='x86_64'):
    if abi=='arm64-v8a':
        arm=ROOT/'runtime/helpers/arm64-v8a'/name
        if arm.is_file():
            return arm
    return ROOT/'runtime/helpers'/name


def _manager_devices(directory):
    """MuMuManager.exe info -v all as {index: record}. With exactly one device MuMu prints that device's record
    itself instead of {index: record} (ticket 112: "'str' object has no attribute 'get'")."""
    data=json.loads(run([directory/'MuMuManager.exe','info','-v','all']))
    if not isinstance(data,dict):
        raise RuntimeError('MuMu returned an unexpected device list.')
    if isinstance(data.get('name'),str):
        return {str(data.get('index',0)):data}
    err=data.get('errcode') if data.get('errcode') not in (None,0,'0') else data.get('error_code')
    if err not in (None,0,'0'):
        raise RuntimeError(f"MuMu: {data.get('errmsg') or data.get('message') or 'device list error'} (errcode {err})")
    return {str(k):v for k,v in data.items() if isinstance(v,dict)}


def saved_device_state(directory,profile):
    """Classify a saved Windows device.json against live MuMu without mutating anything.

    Returns 'valid', 'empty' (MuMu listed zero devices — never clear device.json), or 'stale'
    (MuMu returned a non-empty list and confirmed the saved device changed or was deleted).
    Transient MuMu errors are raised so callers leave device.json untouched.
    """
    directory=Path(directory).resolve()
    full=_manager_devices(directory)
    if not full:
        return 'empty'
    if Path(profile['mumu_dir']).resolve()!=directory:
        return 'stale'
    try:
        info(int(profile['index']),profile['name'],directory)
        return 'valid'
    except RuntimeError as ex:
        msg=str(ex)
        if 'Selected device identity changed' in msg or 'player index not found' in msg.lower() or 'errcode -200' in msg.lower():
            return 'stale'
        raise


def inventory(directory=None):
    directory=Path(directory or mumu_directory())
    if _is_mumutool(directory):
        data=parse_mumu_devices(run([directory/'mumutool','info','all']))
        dedicated=[d for d in data.values() if d.get('name') in DEDICATED_NAMES]
        if dedicated:
            return dedicated
        # On macOS MuMuPlayer Pro, most users already have a single Android 12 device with
        # Clash Royale installed under its default name — expose existing devices instead of
        # hiding them and forcing users to recreate everything from scratch.
        return [d for d in data.values() if d.get('name')]
    if not (directory/'MuMuManager.exe').exists():
        if IS_MACOS:
            raise ValueError('Install MuMuPlayer Pro for Mac, then locate MuMuPlayer.app (or mumutool).')
        raise ValueError('Install MuMuPlayer, then choose its MuMuManager.exe file.')
    data=_manager_devices(directory)
    return [with_android_version(d,directory) for d in data.values() if d.get('name') in DEDICATED_NAMES]

def selected():
    p=load_profile();d=Path(p['mumu_dir'])
    status=info(p['index'],p['name'],d)
    if not is_supported_android(status.get('android_version','')):
        expected=expected_android_label()
        raise ValueError(f'This device must use Android {expected}. Create a dedicated Android {expected} device.')
    return p,d,status


def _preferred_create_versions(directory: Path) -> tuple[str, ...]:
    """Prefer Android 12 whenever its engine is installed (or on legacy installs);
    prefer Android 15 only when Android 15 alone is installed."""
    nx_device = directory.parent / 'nx_device'
    has_15 = (nx_device / '15.0').is_dir()
    has_12 = (nx_device / '12.0').is_dir()
    if has_15 and not has_12:
        return ('15', '12')
    return ('12', '15')

def _open_mumu_manager_ui(directory):
    """Best-effort launch of MuMu's main Multi-Device Manager window so the user can download Android 12."""
    import subprocess
    if IS_MACOS:
        from .install_config import _mac_app_roots
        for app in _mac_app_roots():
            if app.exists():
                try:
                    open_path(app)
                    return True
                except OSError:
                    pass
        return False
    for exe_name in ('MuMuNxMain.exe', 'MuMuMultiPlayer.exe'):
        exe = Path(directory) / exe_name
        if exe.is_file():
            try:
                subprocess.Popen([str(exe)], cwd=str(directory), close_fds=True)
                return True
            except OSError:
                pass
    return False


def create(directory=None):
    directory=Path(directory or mumu_directory())
    if inventory(directory):raise ValueError('A RoyaleMind device already exists. Select it instead of creating another.')
    if _is_mumutool(directory):
        before=parse_mumu_devices(run([directory/'mumutool','info','all']))
        run([directory/'mumutool','create'],timeout=180)
        after=parse_mumu_devices(run([directory/'mumutool','info','all']))
        new=[v for k,v in after.items() if k not in before]
        if len(new)!=1:raise ValueError('New device could not be uniquely identified. Rename your Android 12 device to RoyaleMind-Autoplay in MuMuPlayer Pro.')
        index=int(new[0]['index'])
        name='RoyaleMind-Autoplay'
        renamed=False
        for cmd in (
            [directory/'mumutool','rename',str(index),'-n',name],
            [directory/'mumutool','rename',str(index),name],
            [directory/'mumutool','setting',str(index),'-k','name','-v',name],
        ):
            try:
                run(cmd)
                renamed=True
                break
            except RuntimeError:
                pass
        if not renamed:
            raise ValueError(f'Created MuMuPlayer Pro device #{index}, but could not rename it automatically. Rename it to RoyaleMind-Autoplay in MuMuPlayer Pro, then click Refresh devices.')
        save_profile(index,name,directory)
        return f'Created {name}. Next: configure it while stopped.'
    before=_manager_devices(directory)
    errors=[]
    for ver in _preferred_create_versions(directory):
        try:
            run([directory/'MuMuManager.exe','create','--number','1','--version',ver],timeout=180)
            errors.clear()
            break
        except RuntimeError as ex:
            errors.append((ver,ex))
            # If MuMu actually finished creating a device despite a non-zero exit/timeout, do not create a second one.
            try:
                if any(k not in before for k in _manager_devices(directory)):
                    errors.clear()
                    break
            except Exception:
                pass
    if errors:
        def _is_missing_engine(ver, ex):
            msg=str(ex)
            return (
                '60014' in msg
                or '0X0000EA6E' in msg.upper()
                or (directory.name.lower()=='nx_main' and not (directory.parent/'nx_device'/f'{ver}.0').is_dir())
            )
        if _is_missing_engine(*errors[0]) or all(_is_missing_engine(ver, ex) for ver, ex in errors):
            opened=_open_mumu_manager_ui(directory)
            where='In MuMu Player (just opened for you)' if opened else 'Open MuMu Player'
            raise ValueError(
                "MuMu's Android 12 / 15 engine isn't downloaded yet. "
                f"How to fix: (1) {where}, click New (+) -> Android 12 or Android 15 so MuMu downloads the engine once. "
                "(2) Once it finishes, come back here and click Create Android device (or Set up everything) again. "
                "Or switch Game target to Official PC if you use Google Play Games for PC."
            ) from errors[0][1]
        raise errors[0][1]
    after=_manager_devices(directory)
    new=[v for k,v in after.items() if k not in before]
    if len(new)!=1:raise ValueError('New device could not be uniquely identified. Select it in MuMu manually.')
    index=int(new[0]['index'])
    name='RoyaleMind-Autoplay'
    run([directory/'MuMuManager.exe','rename','-v',str(index),'-n',name])
    save_profile(index,name,directory)
    return f'Created {name}. Next: configure it while stopped.'

MIN_MUMU_MEMORY_GB=2.0
RECOMMENDED_MUMU_MEMORY_GB=4.0


def read_settings(index,directory=None):
    """Read MuMu's configured resolution, DPI, RAM (GB), and root permission (works even while stopped)."""
    directory=Path(directory or mumu_directory())
    def _as_int(v):
        try:return int(round(float(v)))
        except (TypeError,ValueError):return 0
    def _as_float(v):
        try:
            n=float(v)
            return n if n>0 else None
        except (TypeError,ValueError):return None
    if _is_mumutool(directory):
        raw={}
        try:
            devices=parse_mumu_devices(run([directory/'mumutool','info',str(index)]))
            raw=devices.get(str(index)) or (next(iter(devices.values())) if len(devices)==1 else {})
        except Exception:
            pass
        width=_as_int(raw.get('width') or raw.get('resolution_width'))
        height=_as_int(raw.get('height') or raw.get('resolution_height'))
        dpi=_as_int(raw.get('dpi') or raw.get('resolution_dpi'))
        root=str(raw.get('root_permission',raw.get('root',''))).lower()=='true'
        memory_gb=_as_float(raw.get('vm_mem') or raw.get('memory'))
        if memory_gb is not None:
            if memory_gb>256:memory_gb=memory_gb/1024.0
            memory_gb=round(memory_gb,2)
        return dict(resolution_mode='custom' if (width and height) else '',width=width,height=height,dpi=dpi,root=root,memory_gb=memory_gb)
    keys=('resolution_mode','resolution_width.custom','resolution_height.custom','resolution_dpi.custom','root_permission',
          'vm_mem','performance_mode','performance_mem.custom','performance_mem.low','performance_mem.middle','performance_mem.high')
    raw=json.loads(run([directory/'MuMuManager.exe','setting','-v',str(index)]+sum((['-k',k] for k in keys),[])))
    mode=str(raw.get('resolution_mode',''))
    width=_as_int(raw.get('resolution_width.custom')) if mode=='custom' else 0
    height=_as_int(raw.get('resolution_height.custom')) if mode=='custom' else 0
    dpi=_as_int(raw.get('resolution_dpi.custom')) if mode=='custom' else 0
    root=str(raw.get('root_permission','')).lower()=='true'
    memory_gb=_as_float(raw.get('vm_mem'))
    if memory_gb is None:
        perf_mode=str(raw.get('performance_mode','')).strip().lower()
        if perf_mode in ('custom','low','middle','high'):
            memory_gb=_as_float(raw.get(f'performance_mem.{perf_mode}'))
    if memory_gb is not None:
        if memory_gb>256:memory_gb=memory_gb/1024.0
        memory_gb=round(memory_gb,2)
    return dict(resolution_mode=mode,width=width,height=height,dpi=dpi,root=root,memory_gb=memory_gb)

def configure(enable_root=True):
    p,d,status=selected()
    if status.get('is_android_started') or status.get('is_process_started'):
        raise ValueError('Close only the selected RoyaleMind emulator first, then configure it.')
    if _is_mumutool(d):
        applied=False
        for cmd in (
            [d/'mumutool','setting',str(p['index']),'--resolution','1080x1920','--dpi','270'],
            [d/'mumutool','setting',str(p['index']),'-k','resolution_mode','-v','custom',
             '-k','resolution_width.custom','-v','1080','-k','resolution_height.custom','-v','1920',
             '-k','resolution_dpi.custom','-v','270'],
        ):
            try:
                run(cmd)
                applied=True
                break
            except RuntimeError:
                pass
        if not applied:
            root_hint=' and enable Root Access (Settings -> Others -> Root Access)' if enable_root else ''
            raise ValueError(
                'Set this device in MuMuPlayer Pro Settings to Custom 1080 × 1920, DPI 270, at least 4 GB RAM'
                f'{root_hint}, then open the emulator.'
            )
        if enable_root:
            try:
                run([d/'mumutool','setting',str(p['index']),'-k','root_permission','-v','true'])
            except RuntimeError:
                pass
        return (
            'Configured Android display 1080 × 1920, DPI 270. Ensure Root Access is enabled in MuMuPlayer Pro Settings if using Root memory. Next: open the emulator.'
            if enable_root
            else 'Configured Android display 1080 × 1920, DPI 270 (root left off). Next: open the emulator.'
        )
    current_mem=None
    try:current_mem=read_settings(p['index'],d).get('memory_gb')
    except Exception:pass
    settings={'resolution_mode':'custom','resolution_width.custom':'1080',
        'resolution_height.custom':'1920','resolution_dpi.custom':'270'}
    bumped_ram=False
    if current_mem is not None and 0<current_mem<MIN_MUMU_MEMORY_GB:
        settings['performance_mode']='custom'
        settings['performance_mem.custom']=f'{RECOMMENDED_MUMU_MEMORY_GB:.6f}'
        bumped_ram=True
    if enable_root:
        settings['root_permission']='true'
    args=[d/'MuMuManager.exe','setting','-v',str(p['index'])]
    backup=run(args+sum((['-k',k] for k in settings),[]))
    folder=ROOT/'runtime/setup-backups';folder.mkdir(parents=True,exist_ok=True)
    (folder/f'{p["index"]}-{time.time_ns()}.json').write_text(backup)
    run(args+sum((['-k',k,'-val',v] for k,v in settings.items()),[]))
    ram_note=' and 4 GB RAM' if bumped_ram else ''
    return (f'Configured Android display 1080 × 1920, DPI 270{ram_note}, and root. Next: open the emulator.'
            if enable_root else f'Configured Android display 1080 × 1920, DPI 270{ram_note} (root left off). Next: open the emulator.')

def launch(show=False):
    p,d,status=selected()
    use_mac=_is_mumutool(d)
    android_ver=android_major(status.get('android_version')) or '12'
    if not status.get('is_android_started'):
        if use_mac:
            run([d/'mumutool','open',str(p['index'])])
        else:
            run([d/'MuMuManager.exe','control','-v',str(p['index']),'--version',android_ver,'launch'])
    adb=adb_executable(d)
    deadline=time.monotonic()+100
    reconnected_offline=set()
    unauthorized_hits=0
    last_state=None
    last_serial=None
    while time.monotonic()<deadline:
        try:
            status=info(p['index'],p['name'],d)
        except (subprocess.TimeoutExpired,MuMuManagerTimeout):
            # A busy MuMuManager (first boot, Android 15) can take longer than one call allows: keep polling.
            time.sleep(1)
            continue
        raw_port=status.get('adb_port')
        port=int(raw_port) if isinstance(raw_port,(int,str)) and not isinstance(raw_port,bool) and str(raw_port).isdecimal() else 0
        if status.get('is_android_started') and port>0:
            serial=f'127.0.0.1:{port}'
            last_serial=serial
            try:
                state=adb_device_state(adb,serial)
                if state=='offline':
                    if serial not in reconnected_offline:
                        reconnected_offline.add(serial)
                        try:run([adb,'disconnect',serial])
                        except Exception:pass
                        run([adb,'connect',serial])
                        state=adb_device_state(adb,serial)
                elif state is None:
                    run([adb,'connect',serial])
                    state=adb_device_state(adb,serial)
            except RuntimeError:
                state=None
            last_state=state
            if state=='unauthorized':
                unauthorized_hits+=1
                if unauthorized_hits>=2:
                    raise ValueError(f'Selected device is unauthorized in ADB ({serial}). Approve USB debugging inside MuMu or restart the emulator.')
            else:
                unauthorized_hits=0
            if state=='device':
                if show and not use_mac:
                    # Bringing the window forward is a courtesy: the device is already connected over ADB,
                    # so a MuMuManager show_window failure must not fail Open game / Open emulator.
                    try:run([d/'MuMuManager.exe','control','-v',str(p['index']),'--version',android_ver,'show_window'])
                    except (RuntimeError,OSError,subprocess.TimeoutExpired) as ex:
                        print(f'MuMu show_window failed (ignored): {ex}',file=sys.stderr)
                return 'Emulator connected. Install Clash Royale from Google Play and sign in.'
        time.sleep(1)
    if last_state=='offline' and last_serial:
        raise ValueError(f'Selected device stayed offline in ADB ({last_serial}). Wait for Android to finish booting or restart the emulator.')
    if last_state=='unauthorized' and last_serial:
        raise ValueError(f'Selected device is unauthorized in ADB ({last_serial}). Approve USB debugging inside MuMu or restart the emulator.')
    raise ValueError('Emulator is still starting. Wait for Android, then click Open emulator again.')

def _is_game_launch(args):
    return tuple(args[-2:])==('-p',PACKAGE) or (len(args)>=2 and args[-2]=='-n' and str(args[-1]).startswith(PACKAGE+'/'))


def start_activity(device, *args, failure):
    result=device.call('shell','am','start','-W',*args)
    if not any(line.strip()=='Status: ok' for line in result.splitlines()):
        game=_is_game_launch(args)
        if game and device.foreground_package()==PACKAGE:
            return
        if game and device.foreground_activity()==PLAY_UPDATE_ACTIVITY:
            raise ValueError(GAME_UPDATE_MESSAGE)
        if game and _game_on_other_display(device):
            raise ValueError(SEPARATE_TAB_MESSAGE)
        if game and 'unable to resolve intent' in result.lower():
            # am exited 0 but printed the error: let open_game fall back like it does for a non-zero exit.
            raise RuntimeError(result.strip()[:400])
        raise ValueError(failure)


def _resolve_launcher_component(device, package):
    """The game's launcher activity ('pkg/.Activity') as the package manager resolves it, or None."""
    try:
        text=device.call('shell','cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER',package)
    except Exception:
        return None
    lines=[line.strip() for line in str(text or '').splitlines() if line.strip()]
    if not lines:
        return None
    last=lines[-1]
    if last.startswith(f'{package}/') and not any(ch.isspace() for ch in last):
        return last
    return None


def _monkey_launch(device, failure, wait=15.0):
    """Last resort when am cannot resolve the launcher intent (seen on Android 15 MuMu)."""
    try:
        device.call('shell','monkey','-p',PACKAGE,'-c','android.intent.category.LAUNCHER','1')
    except RuntimeError:
        pass
    deadline=time.monotonic()+wait
    while True:
        if device.foreground_package()==PACKAGE:
            return
        if device.foreground_activity()==PLAY_UPDATE_ACTIVITY:
            raise ValueError(GAME_UPDATE_MESSAGE)
        if _game_on_other_display(device):
            raise ValueError(SEPARATE_TAB_MESSAGE)
        if time.monotonic()>=deadline:
            raise ValueError(failure)
        time.sleep(0.5)


def _launch_game(device, failure):
    try:
        component=_resolve_launcher_component(device,PACKAGE)
        if component:
            start_activity(device,'-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER','-n',component,failure=failure)
        else:
            start_activity(device,'-a','android.intent.action.MAIN','-c','android.intent.category.LAUNCHER','-p',PACKAGE,failure=failure)
    except RuntimeError as ex:
        if 'unable to resolve intent' not in str(ex).lower():
            raise
        _monkey_launch(device,failure)


def open_game():
    launch(show=True)
    device=Device()
    installed=f'package:{PACKAGE}' in device.call('shell','pm','list','packages',PACKAGE).splitlines()
    if installed:
        # Checked first: a focused game tab on another display also reads as the foreground app.
        if _game_on_other_display(device):
            raise ValueError(SEPARATE_TAB_MESSAGE)
        if device.foreground_package()==PACKAGE:
            return 'Clash Royale is open in MuMu. Sign in if needed, then click Check game from the lobby.'
        _launch_game(device,'Clash Royale did not open. Open it on the selected MuMu device and click Check game.')
        return 'Clash Royale is open in MuMu. Sign in if needed, then click Check game from the lobby.'
    start_activity(device,'-a','android.intent.action.VIEW','-d',f'market://details?id={PACKAGE}','-p','com.android.vending',
                   failure='Google Play did not open. Open it in MuMu and search for Clash Royale.')
    return 'Google Play is open in MuMu. Install Clash Royale and sign in, then click Check game.'


def observers():
    from .setup_check import _format_mumu_ram_fallback_error,_push_observer_helper,verify_bundle,verify_observer_files
    from .memory_state import Reader
    from .mumu_memory import MuMuPhysicalMemory,clear_mumu_host_ram_fallback,mumu_host_ram
    verify_bundle()
    ram_err=None
    host_dev=None
    if mumu_host_ram('memory'):
        host_dev=Device(require_adb=False)
        host_dev.verify_calibration(require_root=False)
        phys=None
        try:
            from .pc_memory import PCMemoryReader
            phys=MuMuPhysicalMemory(index=getattr(host_dev,'index',None))
            with PCMemoryReader(early_deployments=False,combat_fields=True,device=host_dev,phys=phys) as reader:
                build=reader.verify_build()
                reader.preflight()
            clear_mumu_host_ram_fallback()
            return f"MuMu host RAM ready (build {build['version']}) — rooted observer helpers are not required. Run Check readiness before playing."
        except Exception as ex:
            ram_err=ex
        finally:
            if phys is not None:
                try:phys.close()
                except Exception:pass
    try:
        device=Device(require_adb=True)
        device.verify_calibration();Reader().verify_build(verify_helpers=False)
        abi=device.abi()
        import hashlib
        from .inguest_reader import setup_helpers
        names=('royalmind_memory_probe','royalmind_state_queue_probe','royalmind_combat_probe')+setup_helpers(abi)
        for name in names:
            source=helper_source(name,abi)
            if not source.exists():raise ValueError('Bundled observer is missing. Extract the complete download again.')
            expected=hashlib.sha256(source.read_bytes()).hexdigest()
            _push_observer_helper(device,source,'/data/local/tmp/'+name,expected=expected)
        verify_observer_files(device,early=True,auto_update=False)
        return 'Observer helpers installed and their files verified. Run Check readiness before playing.'
    except Exception as adb_err:
        if ram_err is not None:
            mem_gb=None;hyperv_enabled=None
            mumu_dir=getattr(host_dev,'directory',None) or getattr(host_dev,'mumu_dir',None)
            idx=getattr(host_dev,'index',None)
            if mumu_dir is not None and isinstance(idx,int):
                try:
                    mem_gb=read_settings(idx,mumu_dir).get('memory_gb')
                except Exception:
                    pass
                try:
                    st=info(idx,getattr(host_dev,'name',None),mumu_dir)
                    if isinstance(st.get('hyperv_enabled'),bool):hyperv_enabled=st['hyperv_enabled']
                except Exception:
                    pass
            if mem_gb is not None and 0<mem_gb<MIN_MUMU_MEMORY_GB:
                raise RuntimeError(_format_mumu_ram_fallback_error(
                    ram_err,adb_err,hyperv_enabled=hyperv_enabled,mem_gb=mem_gb,
                )) from ram_err
            raise RuntimeError(f'{ram_err} (Rooted ADB fallback also unavailable: {adb_err})') from ram_err
        raise


def prepare(directory=None):
    """Resume setup without guessing between devices or stopping a running one."""
    directory=Path(directory or mumu_directory()).resolve()
    devices=inventory(directory)
    if PROFILE.exists():
        profile=load_profile()
        if Path(profile['mumu_dir']).resolve()!=directory:
            raise ValueError('Saved device belongs to another MuMu installation. Select it explicitly in Setup.')
        # Validate identity before changing anything, even when other named devices exist.
        selected()
    elif len(devices)==1:
        device=devices[0]
        save_profile(int(device['index']),device['name'],directory)
    elif devices:
        raise ValueError('Several RoyaleMind devices exist. Select one in Setup before connecting.')
    else:create(directory)
    _,_,status=selected()
    if not status.get('is_android_started') and not status.get('is_process_started'):configure()
    elif not status.get('is_android_started'):
        raise ValueError('The selected emulator is starting. Wait for Android and connect again.')
    launch()
    Device().verify_calibration()
    import shlex
    Device().call('shell','am','start','-a','android.intent.action.VIEW','-d',shlex.quote('market://details?id='+PACKAGE))
    return 'Connected. In MuMu, install Clash Royale and sign in. Then open the game, Install observers, and Check readiness.'

@contextmanager
def setup_lock():
    path=ROOT/'runtime/live-client-control.lock';path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+b') as lock:
        try:lock_file(lock)
        except OSError:raise ValueError('LarryZero is running in another window. Stop it before changing setup.')
        yield

def main():
    a=argparse.ArgumentParser();a.add_argument('action',choices=['inventory','prepare','create','configure','launch','observers','playstore','deck']);a.add_argument('--directory');p=a.parse_args()
    with (nullcontext() if p.action=='inventory' else setup_lock()):dispatch(p)

def dispatch(p):
    if p.action=='inventory':result=inventory(p.directory)
    elif p.action=='prepare':result=prepare(p.directory)
    elif p.action=='create':result=create(p.directory)
    elif p.action=='configure':result=configure()
    elif p.action=='launch':result=launch()
    elif p.action=='observers':result=observers()
    else:
        import shlex
        device=Device()
        uri='market://details?id='+PACKAGE if p.action=='playstore' else 'clashroyale://copyDeck?deck=27000000;26000023;26000049;26000107;26000000;28000000;26000010;28000015'
        device.call('shell','am','start','-a','android.intent.action.VIEW','-d',shlex.quote(uri))
        result='Complete the download and login in the emulator.' if p.action=='playstore' else 'Review the deck in the game and tap Copy. Hero Ice Wizard requires an eligible mode.'
    print(json.dumps(dict(ok=True,result=result)))

if __name__=='__main__':main()
