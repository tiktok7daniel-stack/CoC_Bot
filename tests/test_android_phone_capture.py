from io import BytesIO
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from royale.android_phone import (
    authorized_usb_rows, authorized_wifi_rows, display_geometry, pair_endpoint, pair_wifi, select_usb,
    select_wifi, viewport_bounds,
)
from royale.phone_feed import HEADER, pipe_frames


class AndroidPhoneTests(unittest.TestCase):
    def test_select_authorized_usb_only(self):
        rows = authorized_usb_rows(
            "List of devices attached\nNX7 device product:One model:NX789J\n"
            "emulator-5554 device model:Emulator\n127.0.0.1:16416 device model:MuMu\n"
            "192.168.1.55:33342 device model:Wireless\nphone2 unauthorized\n"
            "adb-NX7-rand._adb-tls-connect._tcp device model:Wireless\n"
        )
        self.assertEqual(rows, {"NX7": "NX789J"})
        self.assertEqual(select_usb(rows), "NX7")
        with self.assertRaises(ConnectionError):
            select_usb(rows, "phone2")
        with self.assertRaises(ConnectionError):
            select_usb({"NX7": "NX789J", "OTHER": "Phone"})

    def test_viewport_respects_display_override_and_does_not_stretch(self):
        geometry = display_geometry("Physical size: 1216x2688\nOverride size: 1080x2400",
                                    "Physical density: 520\nOverride density: 496",
                                    "mCurrentRotation=ROTATION_0 mAppBounds=Rect(0, 60 - 1080, 2280)")
        self.assertEqual(geometry["size"], (1080, 2400))
        self.assertEqual(geometry["density"], 496)
        self.assertEqual(geometry["rotation"], 0)
        self.assertEqual(viewport_bounds(geometry, 540, 1200), (0, 30, 540, 1140))
        self.assertEqual(viewport_bounds(geometry, 1200, 540), (0, 0, 1200, 540))

    def test_same_frame_sequence_size_color_and_time_reach_the_worker(self):
        received = time.monotonic()
        rgb = np.arange(18, dtype=np.uint8).reshape((3, 2, 3))
        payload = HEADER.pack(17, received, 2, 3) + rgb.tobytes()
        frame, number, _, stamp = next(pipe_frames(BytesIO(payload), threading.Event()))
        np.testing.assert_array_equal(frame, rgb[..., ::-1])
        self.assertEqual(number, 17)
        self.assertEqual(stamp, received)



class AndroidWifiTests(unittest.TestCase):
    def test_only_paired_tls_transport_is_eligible_for_wifi(self):
        old = "adb-NX789J-first._adb-tls-connect._tcp"
        new = "adb-NX789J-next._adb-tls-connect._tcp"
        devices = authorized_wifi_rows(
            f"{old} offline model:NX789J\n{new} device model:NX789J\n"
            "192.168.1.15:5555 device model:Legacy\n"
            "127.0.0.1:16416 device model:MuMu\n"
            "adb-Other-pair._adb-tls-pairing._tcp device model:Other\n"
        )
        self.assertEqual(devices, {new: "NX789J"})
        self.assertEqual(select_wifi(devices, old), new)

    def test_pairing_endpoint_has_explicit_non_loopback_local_address(self):
        self.assertEqual(pair_endpoint("192.168.1.25:31745"), "192.168.1.25:31745")
        self.assertEqual(pair_endpoint("[fd00::10]:31745"), "[fd00::10]:31745")
        for value in ("127.0.0.1:5037", "8.8.8.8:31745", "192.168.1.25:0", "phone.example:31745"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                pair_endpoint(value)


    @patch("royale.android_phone.adb_executable", return_value="adb")
    @patch("royale.android_phone.subprocess.run", side_effect=subprocess.TimeoutExpired("adb pair", 15))
    def test_pairing_timeout_explains_local_network_requirement(self, run, _adb):
        with self.assertRaisesRegex(RuntimeError, "lets the PC reach the phone"):
            pair_wifi("192.168.1.25:31745", "000000")
        self.assertEqual(run.call_args.kwargs["input"], "000000\n")
