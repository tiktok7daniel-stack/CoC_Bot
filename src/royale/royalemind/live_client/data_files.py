"""Where the observer's data files are: beside this module in the source tree, or in the
installed payload (``<app root>/live_client/data``) when the backend runs frozen."""
from pathlib import Path

from .install_config import ROOT


def data_path(name):
    for folder in (Path(__file__).resolve().parent / 'data', ROOT / 'live_client' / 'data'):
        if (folder / name).is_file():
            return folder / name
    raise FileNotFoundError(f'observer data file missing: {name}; reinstall RoyaleMind')
