"""A Windows hotkey registered for the whole system (works while the emulator has the focus): F9 = emergency stop
of autonomous play (6.9.87). Elsewhere, or when another program already owns the key, register() returns False and
the Stop buttons remain."""
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QTimer
from PySide6.QtWidgets import QApplication

WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000
VK_F9 = 0x78


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, hotkey_id, fn):
        super().__init__()
        self.hotkey_id, self.fn = hotkey_id, fn

    def nativeEventFilter(self, event_type, message):
        if event_type in (b"windows_generic_MSG", "windows_generic_MSG"):
            import ctypes.wintypes
            msg = ctypes.wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == self.hotkey_id:
                QTimer.singleShot(0, self.fn)
                return True, 0
        return False, 0


class GlobalHotkey:
    def __init__(self, hotkey_id, vk, fn):
        self.hotkey_id, self.vk, self.fn = hotkey_id, vk, fn
        self.filter = None

    @property
    def active(self):
        return self.filter is not None

    def register(self):
        if self.filter is not None:
            return True
        if sys.platform != "win32" or QApplication.instance() is None:
            return False
        import ctypes
        if not ctypes.windll.user32.RegisterHotKey(None, self.hotkey_id, MOD_NOREPEAT, self.vk):
            return False
        self.filter = _Filter(self.hotkey_id, self.fn)
        QApplication.instance().installNativeEventFilter(self.filter)
        return True

    def unregister(self):
        if self.filter is None:
            return
        import ctypes
        ctypes.windll.user32.UnregisterHotKey(None, self.hotkey_id)
        QApplication.instance().removeNativeEventFilter(self.filter)
        self.filter = None
