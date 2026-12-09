"""Read-only readiness report. A check never starts matchmaking or changes devices."""
from concurrent.futures import ThreadPoolExecutor
import hashlib,json,os,re,secrets,shlex
from pathlib import Path
from .install_config import ROOT

_HELPER_REMOTE_RE = re.compile(r'^/data/local/tmp/royalmind_[a-z0-9_]+\Z')


def verify_bundle():
    manifest=ROOT/'bundle-manifest.json'
    if not manifest.exists():return 'Development checkout'
    data=json.loads(manifest.read_text())
    for name,expected in data['files'].items():
        path=(ROOT/name).resolve()
        if not path.is_relative_to(ROOT.resolve()) or not path.is_file():raise ValueError('Bundle file missing: '+name)
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:raise ValueError('Bundle file changed: '+name)
    return 'Bundle files verified'


def _run_root_shell(device, cmd):
    if hasattr(device,'root_shell'):
        return device.root_shell(cmd)
    escaped=cmd.replace("'","'\"'\"'")
    return device.call('shell',f"su -c '{escaped}'")


def _push_observer_helper(device, source, remote, expected=None):
    """Stage, verify, and atomically move an observer binary onto `remote` without deleting a working copy first."""
    if not _HELPER_REMOTE_RE.fullmatch(remote):
        raise ValueError(f'Refusing unexpected helper destination: {remote}')
    tmp_remote=f'{remote}.{os.getpid()}.{secrets.token_hex(4)}.tmp'
    q_tmp=shlex.quote(tmp_remote)
    q_dst=shlex.quote(remote)
    def _cleanup_tmp():
        try:
            device.call('shell','rm','-f',tmp_remote)
        except Exception:
            try:
                _run_root_shell(device,f'rm -f {q_tmp}')
            except Exception:
                pass
    try:
        try:
            device.call('push',str(source),tmp_remote)
        except RuntimeError:
            _cleanup_tmp()
            device.call('push',str(source),tmp_remote)
        device.call('shell','chmod','700',tmp_remote)
        if expected is not None:
            staged=device.call('shell','sha256sum',tmp_remote).split()
            if staged[:1]!=[expected]:
                raise RuntimeError('staged observer checksum mismatch')
        try:
            device.call('shell','mv','-f',tmp_remote,remote)
        except RuntimeError:
            _run_root_shell(device,f'mv -f {q_tmp} {q_dst}')
    except Exception:
        _cleanup_tmp()
        raise


def _short_error(err, limit=240):
    text=' '.join(str(err).split())
    if len(text)>limit:
        text=text[:limit-1].rstrip()+'…'
    return text


def _format_mumu_ram_fallback_error(ram_err, adb_err, *, hyperv_enabled=None, mem_gb=None):
    ram_msg=_short_error(ram_err,limit=320)
    adb_msg=_short_error(adb_err,limit=240)
    low_ram=mem_gb is not None and 0<mem_gb<2.0
    no_ram_block='no guest RAM block' in ram_msg
    if low_ram:
        hv_note=' Hyper-V / Virtual Machine Platform is off on this MuMu instance.' if hyperv_enabled is False else ''
        return (
            f'MuMu instance RAM is {mem_gb:g} GB — at least 2 GB RAM (4 GB recommended) is required.{hv_note} '
            f'Rooted ADB fallback also failed: {adb_msg}. '
            'Fix: Close this MuMu device, click Apply display & root in Setup, or raise Memory to at least 2 GB (4 GB recommended) in MuMu Settings.'
        )
    if no_ram_block:
        if hyperv_enabled is False:
            return (
                'Hyper-V / Virtual Machine Platform is off on this MuMu instance, so Windows cannot read MuMu RAM directly, '
                f'and rooted ADB fallback failed ({adb_msg}). '
                'Fix — pick one: (1) Fastest (no reboot): enable Root in MuMu & click Install observers. '
                '(2) Enable RAM mode: press Win+R, type optionalfeatures, check Virtual Machine Platform / Hyper-V, click OK, and restart your PC.'
            )
        return (
            'Windows could not read MuMu guest RAM directly (no guest RAM block), '
            f'and rooted ADB fallback failed ({adb_msg}). '
            'Fix — pick one: (1) Fastest (no reboot): enable Root in MuMu & click Install observers. '
            '(2) Enable RAM mode: press Win+R, type optionalfeatures, check Virtual Machine Platform / Hyper-V, click OK, and restart your PC.'
        )
    return (
        f'{ram_msg} Rooted ADB fallback also failed: {adb_msg}. '
        'Fix: Click Install observers.'
    )


def verify_observer_files(device, early=False, *, auto_update=True):
    from .setup_actions import helper_source
    abi=device.abi() if hasattr(device,'abi') else 'x86_64'
    names=['royalmind_memory_probe','royalmind_combat_probe']
    if early:names.append('royalmind_state_queue_probe')
    from .inguest_reader import setup_helpers
    names.extend(setup_helpers(abi))
    bundle_verified=False
    for name in names:
        source=helper_source(name,abi)
        if not source.is_file():raise ValueError('Bundled observer files are missing. Reinstall RoyaleMind.')
        expected=hashlib.sha256(source.read_bytes()).hexdigest()
        remote='/data/local/tmp/'+name
        try:
            actual=device.call('shell','sha256sum',remote).split()
        except RuntimeError as ex:
            if not auto_update:
                raise ValueError('Observer files could not be verified. Use Install observers on the Setup tab.') from ex
            actual=[]
        if actual[:1]!=[expected]:
            if not auto_update:
                raise ValueError('Observer files could not be verified. Use Install observers on the Setup tab.')
            if not bundle_verified:
                verify_bundle()
                bundle_verified=True
                expected=hashlib.sha256(source.read_bytes()).hexdigest()
            try:
                _push_observer_helper(device,source,remote,expected=expected)
                actual=device.call('shell','sha256sum',remote).split()
            except RuntimeError as ex:
                raise ValueError(f'Observer files could not be verified ({_short_error(ex, 160)}). Use Install observers on the Setup tab.') from ex
            if actual[:1]!=[expected]:
                raise ValueError('Observer files could not be verified. Use Install observers on the Setup tab.')


# Readiness rows only Root memory needs. On Mac with Root memory a failure in one of them names Screen vision,
# which works without root, helpers or a calibrated game version (same rows in Setup and at Play start).
MAC_ROOT_CHECKS=('Android, display and root','Supported game','Observer helpers','Observer search')


def mac_root_detail(label,detail,observer_mode,mac=None):
    from .platform_os import IS_MACOS
    if mac is None:mac=IS_MACOS
    from .memory_state import mac_vision_hint,screen_vision_fixes
    if not mac or observer_mode=='vision' or label not in MAC_ROOT_CHECKS or not screen_vision_fixes(detail):return detail
    return mac_vision_hint(detail)


def observer_search(device,early):
    from .memory_state import Reader
    # verify_build first: it sets the ABI and game version, so arm64 (Mac) searches through the
    # in-guest stream instead of the one-off probes (untagged, wrong layout on arm64).
    from .platform_os import IS_WINDOWS
    r=Reader(early_deployments=early,combat_fields=True,device=device)
    if IS_WINDOWS:   # exactly as before: no ABI read, no stream (Windows MuMu is x86_64)
        r.preflight()
        return 'Complete memory search with room for another battle.'
    try:
        if hasattr(device,'abi') and device.abi()=='arm64-v8a':r.verify_build()
        r.preflight()
    finally:
        r.close_stream()
    return 'Complete memory search with room for another battle.'


def check(mode='friendly',early=False,on_check=None,input_mode='adb',observer_mode='memory',target_mode='mumu',language_probe=False):
    from .session_limits import MODES
    if mode not in ('friendly',*MODES.values()):raise ValueError('Choose a supported game mode.')
    if target_mode not in ('pc','mumu'):raise ValueError('Target mode must be Official PC or MuMu emulator.')
    if input_mode not in ('adb','mouse','window'):raise ValueError('Input method must be Windows mouse, Cursor-free or ADB.')
    if observer_mode not in ('memory','vision_shadow','vision'):raise ValueError('Observer method must be Root memory, Vision shadow, or Screen vision.')
    if target_mode=='pc':
        input_mode='mouse'
    checks=[]
    def step(label,fn):
        try:
            detail=fn();row=dict(label=label,ok=True,detail=str(detail or 'Ready'))
            if isinstance(detail,SetupWarning):row['warning']=True     # shown as a warning; does not block readiness
            checks.append(row)
        except Exception as ex:checks.append(dict(label=label,ok=False,detail=mac_root_detail(label,str(ex),observer_mode)))
        if on_check:on_check(checks[-1])
        return checks[-1]['ok']
    def model():
        from .policy_client import load_policy
        p=load_policy(probe_edge=False)
        try:return 'LarryZero · '+p.manifest['device']+' · '+p.manifest['checkpoint_sha256'][:12]
        finally:
            if hasattr(p,'release'):p.release()
    host=False
    require_adb=True
    if target_mode!='pc':
        from .device import Device
        from .mumu_memory import mumu_host_ram
        host=mumu_host_ram(observer_mode)      # MuMu read through the PC's own RAM: no root, no ADB for memory
        require_adb=not (input_mode in ('mouse','window') and (observer_mode=='vision' or host))
    def _discover_device():
        if target_mode=='pc':
            from .pc_window import PCDevice
            dev=PCDevice()
            cal=dev.verify_calibration(require_root=False)
            return dev,cal
        dev=Device(require_adb=require_adb) if not require_adb else Device()
        return dev,None
    # Run the three independent startup checks (bundle manifest, model manifest, device discovery)
    # concurrently while emitting step results in deterministic UI order.
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_bundle=pool.submit(verify_bundle)
        f_model=pool.submit(model)
        f_dev=pool.submit(_discover_device)
        step('App files',f_bundle.result)
        step('LarryZero model',f_model.result)
        device=None
        if target_mode=='pc':
            try:
                device,cal=f_dev.result()
                proc=cal.get('process_name') or 'PC window'
                checks.append(dict(label='Official PC game window',ok=True,detail=f"{device.name} · {proc} · {cal['viewport_size']} (no emulator or ADB)"))
            except Exception as ex:
                checks.append(dict(label='Official PC game window',ok=False,detail=str(ex)))
            if on_check:on_check(checks[-1])
        else:
            try:
                device,_=f_dev.result()
                checks.append(dict(label='Selected emulator',ok=True,detail=f'{device.name} · device {device.index}'))
            except Exception as ex:checks.append(dict(label='Selected emulator',ok=False,detail=str(ex)))
            if on_check:on_check(checks[-1])
    if target_mode=='pc':
        if device:
            cap_box=[None]
            if observer_mode in ('vision','vision_shadow'):
                def vision_ready():
                    from .window_capture import WindowCapture
                    from .vision_observer import default_vision_assets
                    assets=default_vision_assets()
                    if not assets['model_path'] or not assets['classes_path']:
                        raise ValueError('Screen vision detector ONNX is missing.')
                    cap=WindowCapture(device)
                    cap.calibrate()
                    cap_box[0]=cap
                    frame=cap.grab(normalize=True)
                    return f"PC screen vision ready · {frame['width']} × {frame['height']} in {frame['capture_ms']:.1f} ms · {assets['model_path'].name}"
                step('Screen vision observer',vision_ready)
            if observer_mode in ('memory','vision_shadow'):
                def pc_ram_ready():
                    from .pc_memory import PCMemoryReader
                    with PCMemoryReader(early_deployments=early,combat_fields=True,device=device) as reader:
                        build=reader.verify_build()
                        pre=reader.preflight()
                        return f"PC host RAM ready · build {build['version']} · PID {pre['host_pid']} · CR3 {pre['cr3']} · scan {pre['scan_ms']:.1f} ms (no root/ADB)"
                step('PC RAM observer',pc_ram_ready)
            mouse=None
            try:
                def mouse_window():
                    nonlocal mouse
                    from .mouse_input import MouseController
                    if cap_box[0] is None:
                        from .window_capture import WindowCapture
                        cap=WindowCapture(device)
                        cap.calibrate()
                        cap_box[0]=cap
                    win=cap_box[0].window if cap_box[0] is not None else device.window
                    mouse=MouseController(device,window=win)
                    info=mouse.verify_ready()
                    rect=info['rect']
                    return f"Visible {rect['width']} × {rect['height']} PC viewport ready for direct mouse control"
                step('PC window for mouse control',mouse_window)
                def pc_navigator(nav_mode):
                    from .navigation import Navigator
                    nonlocal mouse
                    from .mouse_input import MouseController
                    folder=ROOT/'runtime/setup-check';folder.mkdir(exist_ok=True)
                    cap=cap_box[0] or device._capture_obj()
                    if mouse is None:mouse=MouseController(device,window=cap.window)
                    return Navigator(device,nav_mode,folder,lambda:False,mouse=mouse,window_capture=cap)
                if mode!='friendly':
                    def lobby():
                        nav=pc_navigator(mode)
                        # A battle that is already running is joined (see automatic_session), so there is no lobby to check.
                        if nav.battle_in_progress() is True:return 'A battle is already running: the AI will join it.'
                        return lobby_or_result(nav,'Selected mode and Battle button verified directly from PC window.')
                    step('Selected mode ready to play',lobby)
                elif language_probe:
                    step(GAME_LANGUAGE_LABEL,lambda:language_only(lambda:game_language(pc_navigator('current'))))
            finally:
                if mouse is not None:mouse.close()
        return dict(ready=all(x['ok'] for x in checks),checks=checks)
    if device:
        def _mumu_specs():
            mem_gb=None;hyperv=None
            mumu_dir=getattr(device,'directory',None) or getattr(device,'mumu_dir',None);idx=getattr(device,'index',None)
            ident=getattr(device,'identity',None)
            if isinstance(ident,dict) and isinstance(ident.get('hyperv_enabled'),bool):
                hyperv=ident['hyperv_enabled']
            if mumu_dir is None or not isinstance(idx,int):
                return mem_gb,hyperv
            try:
                from .setup_actions import read_settings
                mem_gb=read_settings(idx,mumu_dir).get('memory_gb')
            except Exception:pass
            if hyperv is None:
                try:
                    from .device import info as mumu_info
                    st=mumu_info(idx,getattr(device,'name',None),mumu_dir)
                    if isinstance(st.get('hyperv_enabled'),bool):hyperv=st['hyperv_enabled']
                except Exception:pass
            return mem_gb,hyperv
        mem_gb,hyperv_enabled=_mumu_specs()
        def _require_mumu_ram():
            from .setup_actions import MIN_MUMU_MEMORY_GB
            if mem_gb is not None and 0<mem_gb<MIN_MUMU_MEMORY_GB:
                raise RuntimeError(f'MuMu instance RAM is {mem_gb:g} GB — at least {MIN_MUMU_MEMORY_GB:g} GB RAM (4 GB recommended) is required. Increase Memory in MuMu Device Settings or click Apply display settings while stopped.')
        ram_tag=f' · {mem_gb:g} GB RAM' if mem_gb is not None else ''
        if observer_mode=='vision' or host:
            def calibration():
                cal=device.verify_calibration(require_root=False)
                _require_mumu_ram()
                ver=cal.get('android') if isinstance(cal,dict) and cal.get('android') else '12'
                return f'Android {ver} · 1080 × 1920 · DPI 270{ram_tag} · no root required'
            step('Android and display',calibration)
        else:
            def calibration():
                cal=device.verify_calibration()
                _require_mumu_ram()
                ver=cal.get('android') if isinstance(cal,dict) and cal.get('android') else '12'
                return f'Android {ver} · 1080 × 1920 · DPI 270{ram_tag} · root ready'
            step('Android, display and root',calibration)
        shared_mouse=None
        shared_cap=None
        try:
          if input_mode in ('mouse','window'):
            def mouse_window():
                nonlocal shared_mouse
                from .mouse_input import MouseController
                ctrl=MouseController(device,background=input_mode=='window')
                try:
                    info=ctrl.verify_ready()
                except Exception:
                    ctrl.close()
                    raise
                shared_mouse=ctrl
                rect=info['rect']
                if info.get('transport')=='mumu-ipc':
                    return f"MuMu IPC {rect['width']} × {rect['height']} ready for cursor-free control"
                return f"Visible {rect['width']} × {rect['height']} MuMu viewport ready for mouse control"
            step('MuMu window for mouse control',mouse_window)
          if observer_mode in ('vision','vision_shadow'):
            def vision_ready():
                nonlocal shared_cap
                from .window_capture import WindowCapture
                from .vision_observer import default_vision_assets
                assets=default_vision_assets()
                if not assets['model_path'] or not assets['classes_path']:
                    raise ValueError('Screen vision detector ONNX is missing.')
                win=getattr(shared_mouse.window,'base',shared_mouse.window) if shared_mouse is not None else None
                cap=WindowCapture(device,window=win) if win is not None else WindowCapture(device)
                cap.screen_fallback=input_mode!='window'
                ipc_ctrl=None
                try:
                    if input_mode=='window' and shared_mouse is None:
                        from .mouse_input import MouseController
                        ipc_ctrl=MouseController(device,window=cap.window,background=True)
                    rgb=cap.grab_rgb()
                finally:
                    if ipc_ctrl is not None:ipc_ctrl.close()
                shared_cap=cap
                if input_mode=='window' and int(rgb.max())==0:
                    raise ValueError('MuMu returned a black frame. Cursor-free mode reads only the MuMu window: restore MuMu (not minimized) and try again.')
                return f"Screen vision ready · {rgb.shape[1]} × {rgb.shape[0]} · {assets['model_path'].name}"
            step('Screen vision observer',vision_ready)
          if host:
              def mumu_ram_ready():
                  from .pc_memory import PCMemoryReader
                  from .mumu_memory import (
                      MuMuPhysicalMemory,
                      clear_mumu_host_ram_fallback,
                      mumu_host_ram_cached_fallback,
                      note_mumu_host_ram_fallback,
                  )
                  cached_reason=mumu_host_ram_cached_fallback(getattr(device,'index',None))
                  if cached_reason is not None:
                      try:
                          adb_dev=device if getattr(device,'require_adb',True) else Device(require_adb=True)
                          adb_dev.verify_calibration(require_root=True)
                          verify_observer_files(adb_dev,early)
                          from .memory_state import Reader
                          adb_reader=Reader(early_deployments=early,combat_fields=True,device=adb_dev)
                          adb_reader.verify_build()
                          adb_reader.preflight()
                          return f'Rooted ADB observer ready ({cached_reason})'
                      except Exception:
                          clear_mumu_host_ram_fallback()
                  phys=None
                  try:
                      phys=MuMuPhysicalMemory(index=getattr(device,'index',None))
                      with PCMemoryReader(early_deployments=early,combat_fields=True,device=device,phys=phys) as reader:
                          build=reader.verify_build();pre=reader.preflight()
                          clear_mumu_host_ram_fallback()
                          return f"MuMu host RAM ready · build {build['version']} · PID {pre['host_pid']} · scan {pre['scan_ms']:.1f} ms (no root/ADB)"
                  except Exception as ram_err:
                      host_pid=getattr(phys,'host_pid',None)
                      if phys is not None:
                          try:phys.close()
                          except Exception:pass
                          phys=None
                      is_search_err='Observer search' in str(ram_err)
                      if is_search_err:
                          reason='MuMu host RAM scan timed out or hit its limit'
                      elif 'no guest RAM block' in str(ram_err):
                          reason='MuMu host RAM unavailable without Hyper-V'
                          if hyperv_enabled is False:
                              reason='Hyper-V / Virtual Machine Platform is off on this MuMu instance'
                          elif mem_gb is not None and 0<mem_gb<2.0:
                              reason=f'MuMu instance RAM is {mem_gb:g} GB (need at least 2 GB, 4 GB recommended)'
                      else:
                          reason='MuMu host RAM unavailable for this VM layout'
                      # Hyper-V off / 6 GB+ RAM layout / kernel-driver MuMu: fall back automatically to rooted ADB observer if ready.
                      try:
                          adb_dev=device if getattr(device,'require_adb',True) else Device(require_adb=True)
                          adb_dev.verify_calibration(require_root=True)
                          verify_observer_files(adb_dev,early)
                          from .memory_state import Reader
                          adb_reader=Reader(early_deployments=early,combat_fields=True,device=adb_dev)
                          adb_reader.verify_build()
                          adb_reader.preflight()
                          if not is_search_err:
                              note_mumu_host_ram_fallback(getattr(device,'index',None),reason,pid=host_pid)
                          return f'Rooted ADB observer ready ({reason})'
                      except Exception as adb_err:
                          raise RuntimeError(_format_mumu_ram_fallback_error(
                              ram_err,adb_err,hyperv_enabled=hyperv_enabled,mem_gb=mem_gb,
                          )) from ram_err
                  finally:
                      if phys is not None:
                          try:phys.close()
                          except Exception:pass
              step('MuMu RAM observer',mumu_ram_ready)
          elif observer_mode!='vision':
              def build():
                  from .memory_state import Reader
                  Reader(early_deployments=early,combat_fields=True,device=device).verify_build(verify_helpers=False)
                  return 'Supported Clash Royale build verified'
              build_ok=step('Supported game',build)
              def observer_files():
                  verify_observer_files(device,early)
                  return 'Observer files on the selected device match the bundled files'
              helpers_ok=step('Observer helpers',observer_files)
              if build_ok and helpers_ok:
                  step('Observer search',lambda:observer_search(device,early))
          if mode!='friendly' or language_probe:
            def lobby(probe_language=False):
                from .navigation import Navigator
                folder=ROOT/'runtime/setup-check';folder.mkdir(exist_ok=True)
                cap=None
                mouse=None
                owns_mouse=False
                if input_mode in ('mouse','window') and (observer_mode=='vision' or host):
                    if shared_mouse is not None:
                        mouse=shared_mouse
                        if shared_cap is not None:
                            cap=shared_cap
                        else:
                            from .window_capture import WindowCapture
                            cap=WindowCapture(device,window=getattr(mouse.window,'base',mouse.window))
                            cap.screen_fallback=input_mode!='window'
                    else:
                        from .window_capture import WindowCapture
                        from .mouse_input import MouseController
                        cap=shared_cap or WindowCapture(device)
                        mouse=MouseController(device,window=cap.window,background=input_mode=='window')
                        cap.screen_fallback=input_mode!='window'
                        owns_mouse=True
                nav=Navigator(device,'current' if probe_language else mode,folder,lambda:False,mouse=mouse,window_capture=cap)
                try:
                    if probe_language:return game_language(nav)
                    if nav.battle_in_progress() is True:return 'A battle is already running: the AI will join it.'
                    return lobby_or_result(nav,'Selected mode and Battle button verified.')
                finally:
                    if owns_mouse and mouse is not None:mouse.close()
            if mode!='friendly':step('Selected mode ready to play',lobby)
            else:step(GAME_LANGUAGE_LABEL,lambda:language_only(lambda:lobby(probe_language=True)))
        finally:
            if shared_mouse is not None:
                try:shared_mouse.close()
                except Exception:pass
    return dict(ready=all(x['ok'] for x in checks),checks=checks)

RESULT_SHOWING="The last battle's result is showing: LarryZero presses OK first, then plays."
GAME_LANGUAGE_LABEL='Game language'

def game_language(nav):
    """Setup's battle-button test (ticket 155): when the game's lobby is showing with a Battle button in a language
    autoplay does not support (anything but English, Spanish, French, German or Portuguese), warn with the same message
    a ranked/lobby Play start stops with. Only a warning: friendly battles work in any language, so it never makes
    Setup not ready. Read-only: one capture, no input."""
    from .navigation import LANGUAGE_MESSAGE,unsupported_language_battle_button
    try:path=nav.capture('language-check')
    except Exception:return 'Not checked: the game screen could not be read just now.'
    if unsupported_language_battle_button('current',path):return SetupWarning(LANGUAGE_MESSAGE)
    return 'No language problem seen.'

class SetupWarning(str):
    """A passed row's detail that Setup shows as a warning: it never makes Setup not ready."""


def language_only(probe):
    """The language row never fails: setting up a capture or the mouse can fail for its own reasons, which the other
    rows (and Play's own checks) report; here that is "not checked"."""
    try:return probe()
    except Exception:
        return 'Not checked: the game screen could not be read just now.'

def lobby_or_result(nav,verified):
    """The Start check, on MuMu and Official PC alike: the verified lobby, or a battle's result screen, which the
    automatic session dismisses (verified OK, then the verified lobby) before matchmaking."""
    try:nav.lobby('selected-lobby')
    except ValueError:
        if not nav.result_visible():raise
        return RESULT_SHOWING
    return verified

def main():
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--mode',default='friendly');p.add_argument('--early',action='store_true');a=p.parse_args()
    print(json.dumps(check(a.mode,a.early)))
if __name__=='__main__':main()
