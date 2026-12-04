from io import BytesIO
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest
import zlib
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from royale.android_phone import (
    authorized_usb_rows, authorized_wifi_rows, display_geometry, launch_royale, pair_endpoint, pair_wifi, select_usb,
    select_wifi, viewport_bounds,
)
from royale.execution_preview import PhoneBattleInput, phone_display_point
from royale.game import perform_battle_play
from royale.phone_feed import COMPRESSED, HEADER, PAYLOAD_SIZE, pipe_frames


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

    @patch("royale.android_phone.adb_executable", return_value="adb")
    @patch("royale.android_phone.selected_phone", return_value=("NX7", {"NX7": "NX789J"}))
    @patch("royale.android_phone.phone_info", return_value={"model": "NX789J"})
    @patch("royale.android_phone.adb_output", return_value="Starting: Intent")
    def test_start_uses_only_the_official_activity_on_selected_usb(self, adb, info, selected, _exe):
        self.assertEqual(launch_royale("usb", "NX7"), {"model": "NX789J"})
        selected.assert_called_once_with("adb", "usb", "NX7")
        info.assert_called_once_with("adb", "NX7", "NX789J")
        adb.assert_called_once_with("adb", "-s", "NX7", "shell", "am", "start", "-n",
                                    "com.supercell.clashroyale/com.supercell.titan.GameApp")

    def test_viewport_respects_display_override_and_does_not_stretch(self):
        geometry = display_geometry("Physical size: 1216x2688\nOverride size: 1080x2400",
                                    "Physical density: 520\nOverride density: 496",
                                    "mCurrentRotation=ROTATION_0 mAppBounds=Rect(0, 60 - 1080, 2280)")
        self.assertEqual(geometry["size"], (1080, 2400))
        self.assertEqual(geometry["density"], 496)
        self.assertEqual(geometry["rotation"], 0)
        self.assertEqual(viewport_bounds(geometry, 540, 1200), (0, 30, 540, 1140))
        self.assertEqual(viewport_bounds(geometry, 1200, 540), (0, 0, 1200, 540))

    def test_shared_engine_dispatches_phone_coordinates_to_an_isolated_transport(self):
        deliveries = []
        backend = PhoneBattleInput(
            "test-phone",
            lambda *play: deliveries.append(play),
            lambda: ("test-phone", (724, 1600), (1216, 2688), time.monotonic()),
        )
        with patch("royale.game.tap") as emulator_tap:
            perform_battle_play((.5, .9), (.25, .6), input_backend=backend)
            emulator_tap.assert_not_called()
        self.assertEqual(deliveries, [("test-phone", (608, 2418), (304, 1612))])
        backend.latest_geometry = lambda: ("test-phone", (724, 1600), (1216, 2688), time.monotonic() - 2)
        with self.assertRaises(ConnectionError):
            perform_battle_play((.5, .9), (.25, .6), input_backend=backend)
        backend.latest_geometry = lambda: ("other-phone", (724, 1600), (1216, 2688), time.monotonic())
        with self.assertRaises(ConnectionError):
            perform_battle_play((.5, .9), (.25, .6), input_backend=backend)
        self.assertEqual(len(deliveries), 1)
        self.assertIsNone(phone_display_point((.5, .9), (720, 1280), (1216, 2688)))

    @patch("royale.game.time.sleep")
    @patch("royale.game.tap")
    def test_original_engine_uses_the_same_emulator_tap_order(self, tap, sleep):
        perform_battle_play((.5, .9), (.25, .6))
        self.assertEqual([entry.args for entry in tap.call_args_list], [(.5, .9), (.25, .6)])
        sleep.assert_called_once_with(.04)

    def test_same_frame_sequence_size_color_and_time_reach_the_worker(self):
        received = time.monotonic()
        rgb = np.arange(18, dtype=np.uint8).reshape((3, 2, 3))
        payload = HEADER.pack(17, received, 2, 3) + rgb.tobytes()
        frame, number, _, stamp = next(pipe_frames(BytesIO(payload), threading.Event()))
        np.testing.assert_array_equal(frame, rgb[..., ::-1])
        self.assertEqual(number, 17)
        self.assertEqual(stamp, received)

    def test_compressed_frame_preserves_pixels_and_next_packet_boundary(self):
        rgb = np.zeros((8, 4, 3), dtype=np.uint8)
        rgb[:, :, 0] = 26
        packed = zlib.compress(rgb.tobytes())
        first = HEADER.pack(17, 1., 4 | COMPRESSED, 8) + PAYLOAD_SIZE.pack(len(packed)) + packed
        second = HEADER.pack(18, 2., 4, 8) + rgb.tobytes()
        frames = list(pipe_frames(BytesIO(first + second), threading.Event()))
        self.assertEqual([frame[1] for frame in frames], [17, 18])
        for frame, *_ in frames:
            np.testing.assert_array_equal(frame, rgb[..., ::-1])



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
