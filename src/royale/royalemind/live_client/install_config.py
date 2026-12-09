"""Machine-local selection. No credentials or account data are stored."""
import json,os,shutil
from pathlib import Path
from .platform_os import IS_MACOS, IS_WINDOWS

ROOT=Path(os.environ.get('ROYALMIND_APP_ROOT',Path(__file__).resolve().parents[1])).resolve()
PROFILE=ROOT/'runtime/device.json'
TARGET_CONFIG=ROOT/'runtime/target.json'
TARGET_MODES=('pc','mumu')
PLAY_GAMES_CLASH_URI='googleplaygames://launch/?id=com.supercell.clashroyale&lid=1&pid=1'
MUMU_MANAGER_NAME='MuMuManager.exe' if IS_WINDOWS else 'mumutool'
ADB_NAME='adb.exe' if IS_WINDOWS else 'adb'
DEFAULT_MUMU=(
    Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'Netease/MuMuPlayer/nx_main'
    if IS_WINDOWS
    else Path('/Applications/MuMuPlayer.app/Contents/MacOS/MuMuPlayerPro.app/Contents/MacOS/tools')
)
DEDICATED_NAMES=('RoyaleMind-Official','RoyaleMind-Autoplay','RoyalMind-Official','RoyalMind-Autoplay')


def _find_file_under(root: Path, filename: str, max_depth: int = 6) -> Path | None:
    """Bounded recursive search inside a macOS .app bundle or MuMu folder."""
    try:
        if not root.exists():
            return None
        if root.is_file():
            return root if root.name == filename else None
        if not root.is_dir():
            return None
        base_depth = len(root.parts)
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            cur = Path(dirpath)
            if filename in filenames:
                hit = cur / filename
                if hit.is_file():
                    return hit
            if len(cur.parts) - base_depth >= max_depth:
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames if not d.startswith('.') and d not in ('Frameworks', 'PlugIns', '_CodeSignature')]
    except OSError:
        return None
    return None


def _mac_app_roots() -> list[Path]:
    """Return installed macOS .app bundles whose name mentions MuMu (preferred names first)."""
    preferred = ('MuMuPlayer.app', 'MuMuPlayerPro.app', 'MuMuPlayer Pro.app')
    seen: set[Path] = set()
    out: list[Path] = []
    for app_root in (Path('/Applications'), Path.home() / 'Applications'):
        for name in preferred:
            p = app_root / name
            if p.exists() and p not in seen:
                seen.add(p)
                out.append(p)
        try:
            if app_root.is_dir():
                for entry in sorted(app_root.iterdir(), key=lambda x: x.name.lower()):
                    if entry.name.lower().endswith('.app') and 'mumu' in entry.name.lower() and entry not in seen:
                        seen.add(entry)
                        out.append(entry)
        except OSError:
            pass
    return out


def find_mac_mumu_tool_dir(target) -> Path | None:
    """Locate the directory containing macOS `mumutool` from a .app bundle, folder, or binary path."""
    if not target:
        return None
    root = Path(target)
    if root.is_file() and root.name == 'mumutool':
        return root.parent
    if not root.is_dir():
        return None
    for candidate in (
        root,
        root / 'Contents/MacOS/MuMuPlayerPro.app/Contents/MacOS/tools',
        root / 'Contents/MacOS/MuMuEmulator.app/Contents/MacOS/tools',
        root / 'Contents/MacOS/tools',
        root / 'Contents/MacOS',
        root / 'tools',
    ):
        if (candidate / 'mumutool').is_file():
            return candidate
    found = _find_file_under(root, 'mumutool', max_depth=6)
    return found.parent if found is not None else None


def _enclosing_app_bundle(path: Path) -> Path | None:
    for cur in (path, *path.parents):
        if cur.name.lower().endswith('.app'):
            return cur
    return None


def _is_usable_adb(path: Path) -> bool:
    if not path.is_file():
        return False
    if IS_WINDOWS:
        return True
    return os.access(path, os.X_OK)


def adb_executable(directory=None) -> Path:
    """Return the ADB binary for a MuMu directory (falling back to bundled/Homebrew adb on macOS)."""
    base=Path(directory or mumu_directory())
    direct=base/ADB_NAME
    if _is_usable_adb(direct):
        return direct
    if not IS_WINDOWS:
        fallback_file=direct if direct.is_file() else None
        def _iter_candidates():
            for p in (base/'adb', base.parent/'tools'/'adb', base.parent/'adb'):
                yield p
            app = _enclosing_app_bundle(base)
            if app is not None:
                hit = _find_file_under(app, 'adb', max_depth=6)
                if hit is not None:
                    yield hit
            for p in (
                ROOT/'runtime/tools/adb',
                Path('/Applications/MuMuPlayer.app/Contents/MacOS/MuMuPlayerPro.app/Contents/MacOS/tools/adb'),
                Path('/Applications/MuMuPlayer.app/Contents/MacOS/MuMuEmulator.app/Contents/MacOS/tools/adb'),
                Path('/Applications/MuMuPlayerPro.app/Contents/MacOS/tools/adb'),
                Path('/opt/homebrew/bin/adb'),
                Path('/usr/local/bin/adb'),
                Path.home()/'Library/Android/sdk/platform-tools/adb',
            ):
                yield p
            for app_root in _mac_app_roots():
                hit = _find_file_under(app_root, 'adb', max_depth=6)
                if hit is not None:
                    yield hit
            which=shutil.which('adb')
            if which:
                yield Path(which)
        for candidate in _iter_candidates():
            if _is_usable_adb(candidate):
                return candidate
            if fallback_file is None and candidate.is_file():
                fallback_file = candidate
        if fallback_file is not None:
            return fallback_file
    return direct


def mumu_manager_executable(directory=None) -> Path:
    base=Path(directory or mumu_directory())
    if (base/'MuMuManager.exe').is_file():
        return base/'MuMuManager.exe'
    if (base/'mumutool').is_file():
        return base/'mumutool'
    if not IS_WINDOWS:
        found = find_mac_mumu_tool_dir(base)
        if found is not None:
            return found/'mumutool'
    return base/MUMU_MANAGER_NAME


def has_mumu_tools(directory) -> bool:
    p=Path(directory)
    if IS_WINDOWS:
        return all((p/f).is_file() for f in ('MuMuManager.exe','adb.exe'))
    return find_mac_mumu_tool_dir(p) is not None


def load_target_mode(default='mumu'):
    if default not in TARGET_MODES:
        raise ValueError('Target mode must be Official PC or MuMu emulator.')
    if not IS_WINDOWS:
        return 'mumu'
    if TARGET_CONFIG.exists():
        try:
            data=json.loads(TARGET_CONFIG.read_text(encoding='utf-8'))
            mode=data.get('mode')
            if mode in TARGET_MODES:
                return mode
        except (OSError,ValueError,TypeError,AttributeError):
            pass
    return default


def save_target_mode(mode):
    if mode not in TARGET_MODES:
        raise ValueError('Target mode must be Official PC or MuMu emulator.')
    if not IS_WINDOWS and mode=='pc':
        raise ValueError('Official PC (Google Play Games) is available on Windows only. Use MuMuPlayer Pro on Mac.')
    TARGET_CONFIG.parent.mkdir(parents=True,exist_ok=True)
    tmp=TARGET_CONFIG.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(mode=mode),indent=2),encoding='utf-8')
    os.replace(tmp,TARGET_CONFIG)
    return mode


def play_games_installed():
    """Return the Google Play Games on PC executable or Clash Royale shortcut if installed."""
    if not IS_WINDOWS:
        return None
    candidates=[
        Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'Google/Play Games/current/client/client.exe',
        Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'Google/Play Games/Bootstrapper.exe',
    ]
    appdata=os.environ.get('APPDATA','')
    if appdata:
        candidates.append(Path(appdata)/'Microsoft/Windows/Start Menu/Programs/Google Play Games/Clash Royale.lnk')
    localappdata=os.environ.get('LOCALAPPDATA','')
    if localappdata:
        candidates.append(Path(localappdata)/'Google/Play Games/image_cache/com.supercell.clashroyale.appicon.ico')
    for path in candidates:
        if path.is_file():
            return path
    return None

def load_profile():
    if PROFILE.exists():
        d=json.loads(PROFILE.read_text(encoding='utf-8'))
        if not isinstance(d.get('index'),int) or d['index']<0 or not isinstance(d.get('name'),str) or not d['name'].strip():
            raise ValueError('Emulator selection is invalid. Select your device again in Setup.')
        if IS_WINDOWS and d['name'] not in DEDICATED_NAMES:raise ValueError('Select a dedicated RoyaleMind device in Setup.')
        return d
    # Preserve the development machine's existing dedicated device only.
    if (ROOT/'bundle-manifest.json').exists():raise ValueError('Select your emulator in Setup first.')
    return dict(index=7,name='RoyalMind-Official',mumu_dir=str(DEFAULT_MUMU))

def mumu_directory():
    candidates=[]
    if PROFILE.exists():candidates.append(Path(load_profile()['mumu_dir']))
    location=ROOT/'runtime/mumu-location.json'
    if location.exists():
        try:candidates.append(Path(json.loads(location.read_text(encoding='utf-8'))['directory']))
        except (ValueError,KeyError,TypeError):pass
    if IS_WINDOWS:
        for variable,default in (('ProgramFiles',r'C:\Program Files'),('ProgramFiles(x86)',r'C:\Program Files (x86)'),('LOCALAPPDATA','')):
            base=os.environ.get(variable,default)
            if base:
                for product in ('MuMuPlayer','MuMu','MuMuPlayer-12.0','MuMuPlayerGlobal-12.0','MuMu Player 12'):
                    candidates.append(Path(base)/'Netease'/product)
        try:
            import winreg
            for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
                for branch in (r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall'):
                    try:
                        with winreg.OpenKey(hive,branch) as parent:
                            for i in range(winreg.QueryInfoKey(parent)[0]):
                                try:
                                    with winreg.OpenKey(parent,winreg.EnumKey(parent,i)) as key:
                                        name=winreg.QueryValueEx(key,'DisplayName')[0]
                                        if 'mumu' in name.lower():candidates.append(Path(winreg.QueryValueEx(key,'InstallLocation')[0]))
                                except OSError:pass
                    except OSError:pass
        except ImportError:pass
        for root in candidates:
            for p in (root,root/'nx_main',root/'shell'):
                if all((p/f).is_file() for f in ('MuMuManager.exe','adb.exe')):return p
    else:
        candidates.extend(_mac_app_roots())
        for root in candidates:
            found = find_mac_mumu_tool_dir(root)
            if found is not None:
                return found
    return DEFAULT_MUMU

def save_profile(index,name,directory):
    if isinstance(index,bool) or not isinstance(index,int) or index<0:
        raise ValueError('Choose a valid emulator index.')
    if not isinstance(name,str) or not name.strip():
        raise ValueError('Choose a valid emulator device.')
    if IS_WINDOWS and name not in DEDICATED_NAMES:
        raise ValueError('Select a dedicated RoyaleMind device in Setup.')
    directory=Path(directory).resolve()
    if not IS_WINDOWS:
        resolved = find_mac_mumu_tool_dir(directory)
        if resolved is not None:
            directory = resolved
    if not has_mumu_tools(directory):
        if IS_WINDOWS:
            raise ValueError('Choose the folder containing MuMuManager.exe and adb.exe.')
        raise ValueError('Choose MuMuPlayer.app (or the folder containing mumutool).')
    PROFILE.parent.mkdir(parents=True,exist_ok=True)
    PROFILE.write_text(json.dumps(dict(index=int(index),name=name,mumu_dir=str(directory)),indent=2),encoding='utf-8')
