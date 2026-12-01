"""Opt-in standalone release staging. Does not replace running code."""
import hashlib
import json
import re
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

API = "https://api.github.com/repos/tiktok7daniel-stack/CoC_Bot/releases/latest"
ASSET = "Clash_Farmer_Obsidian_Standalone_RC.zip"
MAX_BYTES = 256 * 1024 * 1024

def version(tag):
    m = re.fullmatch(r"obsidian-v(\d+)\.(\d+)\.(\d+)", tag)
    if not m:
        raise ValueError("Not an Obsidian stable release")
    return tuple(map(int, m.groups()))

def inspect_archive(path):
    with zipfile.ZipFile(path) as z:
        names = set()
        total = 0
        for item in z.infolist():
            p = PurePosixPath(item.filename)
            key = item.filename.casefold()
            if (p.is_absolute() or ".." in p.parts or "\\" in item.filename
                    or ":" in item.filename or key in names
                    or any(part.rstrip(" .") != part for part in p.parts)
                    or (item.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError("Unsafe archive entry")
            names.add(key)
            total += item.file_size
            if total > MAX_BYTES:
                raise ValueError("Archive too large")
        required = {"standalone_launcher.py", "obsidian_native_08/qml/main.qml",
                    "dist_sha256sums.txt"}
        if not required <= names:
            raise ValueError("Incomplete standalone package")
        if z.testzip() is not None:
            raise ValueError("Corrupt archive")

def stage_update(installed_tag, destination):
    """Fetch stable release metadata and stage a verified ZIP; no execution."""
    current = version(installed_tag)
    req = urllib.request.Request(API, headers={"User-Agent": "ClashFarmer-Obsidian",
                                              "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=10) as response:
        release = json.loads(response.read(2 * 1024 * 1024))
    tag = release["tag_name"]
    if release.get("draft") or release.get("prerelease") or version(tag) <= current:
        return None
    asset = next(a for a in release["assets"] if a["name"] == ASSET)
    digest = asset.get("digest", "")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("Release asset has no verified digest")
    expected_url = ("https://github.com/tiktok7daniel-stack/CoC_Bot/releases/download/"
                    + tag + "/" + ASSET)
    if asset["browser_download_url"] != expected_url:
        raise ValueError("Unexpected download location")
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / (tag + ".zip")
    with tempfile.TemporaryDirectory(dir=destination) as tmp:
        path = Path(tmp) / "download.zip"
        h = hashlib.sha256()
        size = 0
        with urllib.request.urlopen(expected_url, timeout=20) as response, path.open("wb") as out:
            while True:
                block = response.read(1024 * 1024)
                if not block:
                    break
                size += len(block)
                if size > MAX_BYTES:
                    raise ValueError("Download too large")
                h.update(block)
                out.write(block)
        if "sha256:" + h.hexdigest() != digest:
            raise ValueError("Download checksum mismatch")
        inspect_archive(path)
        path.replace(target)
    return target
