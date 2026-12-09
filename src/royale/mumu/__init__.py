"""MuMu Player 12 IPC integration for Crownlab.

Provides direct frame capture and touch injection via NetEase's
external_renderer_ipc.dll — no ADB, no Win32 mouse, works minimized.

Usage:
    from royale.mumu import MuMuIpcClient, play_tap, play_drag, HandStyle

    client = MuMuIpcClient.try_connect(mumu_manager_dir, instance_index)
    if client:
        frame = client.capture_rgb()   # numpy (H, W, 3) uint8, top-down RGB
        play_tap(client, x, y)
        play_drag(client, x0, y0, x1, y1)
"""
from royale.mumu_ipc_client import MuMuIpcClient, find_mumu_ipc_dll
from royale.mumu_touch_motion import HandStyle, play_tap, play_drag, drag_points

__all__ = [
    "MuMuIpcClient",
    "find_mumu_ipc_dll",
    "HandStyle",
    "play_tap",
    "play_drag",
    "drag_points",
]
