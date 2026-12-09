"""Get MuMu Player for the buyer: download NetEase's official installer, check its signature, start it.

The installer is MuMu's small online installer (about 6 MB); it downloads the rest itself. The buyer
still clicks through it (Windows asks for permission), and RoyaleMind continues once MuMu is found.
"""
from __future__ import annotations

import os
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path

from .platform_os import IS_MACOS, IS_WINDOWS, open_path

OFFICIAL_URL = 'https://api.mumuplayer.com/api/dl/win?channel=mumu_win_download'
MAC_DOWNLOAD_URL = 'https://www.mumuplayer.com/k1/mac/'
ALLOWED_HOSTS = ('.netease.com', '.mumuplayer.com', '.easebar.com')
SIGNER = 'Netease'
MAX_BYTES = 200 * 1024 * 1024


def _allowed(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or '').lower()
    return parts.scheme == 'https' and any(host.endswith(s) or host == s[1:] for s in ALLOWED_HOSTS)


def signer_of(path: Path) -> str | None:
    """The Authenticode signer of a valid signature, or None."""
    script = ("$s=Get-AuthenticodeSignature -LiteralPath $env:RM_CHECK_FILE;"
              "if($s.Status -eq 'Valid'){$s.SignerCertificate.Subject}")
    result = subprocess.run(
        ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
        capture_output=True, text=True, timeout=60,
        env={**os.environ, 'RM_CHECK_FILE': str(path)},
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    subject = result.stdout.strip()
    return subject or None


def is_official(path: Path) -> bool:
    if not path.is_file():
        return False
    with path.open('rb') as f:
        if f.read(2) != b'MZ':
            return False
    subject = signer_of(path) or ''
    return f'CN={SIGNER}'.lower() in subject.lower()


def download(folder: Path, progress=None) -> Path:
    """Download the official installer into folder, or reuse a verified copy. Raises ValueError."""
    if not IS_WINDOWS:
        if IS_MACOS:
            open_path(MAC_DOWNLOAD_URL)
            raise ValueError('Opened MuMuPlayer Pro for Mac download page. Install MuMuPlayer Pro into Applications, then click Set up everything again.')
        raise ValueError('Automatic MuMu download is available on Windows. Install MuMuPlayer manually, then locate it.')
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / 'MuMuInstaller.exe'
    if is_official(target):
        return target
    request = urllib.request.Request(OFFICIAL_URL, headers={'User-Agent': 'Mozilla/5.0 RoyaleMind-Setup'})
    partial = folder / 'MuMuInstaller.exe.part'
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            if not _allowed(response.geturl()):
                raise ValueError('MuMu download came from an unexpected address. Use Download MuMu instead.')
            total = int(response.headers.get('Content-Length') or 0)
            done = 0
            with partial.open('wb') as out:
                while chunk := response.read(256 * 1024):
                    done += len(chunk)
                    if done > MAX_BYTES:
                        raise ValueError('MuMu download is unexpectedly large. Use Download MuMu instead.')
                    out.write(chunk)
                    if progress and total:
                        progress(done, total)
    except OSError as error:
        partial.unlink(missing_ok=True)
        raise ValueError(f'Could not download MuMu Player ({error}). Check your internet, or use Download MuMu.') from error
    except ValueError:
        partial.unlink(missing_ok=True)
        raise
    os.replace(partial, target)
    if not is_official(target):
        target.unlink(missing_ok=True)
        raise ValueError('The downloaded MuMu installer is not signed by NetEase, so it was deleted. Use Download MuMu instead.')
    return target


def start(installer: Path) -> None:
    """Open the installer the normal way (Windows shows its permission prompt)."""
    open_path(installer)
