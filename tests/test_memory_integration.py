"""Real session/dispatch contracts, with only hardware boundaries replaced."""
import sys
import threading
import unittest
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'src'), str(Path(__file__).parent)]
import numpy as np
from royale.live_session import LiveSession
from royale.memory_runtime import MemoryRuntime, capabilities, module, placement_mask, access_client
from royale.crbot_play import CrBotPlayer
from test_crbot_play import Clock, COSTS, HAND, proposal


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.session = LiveSession(self.clock)
        self.device = ('account', 'mumu', 'manager', '2')
        self.session.begin(self.device, 'CR-Bot', 'training', ['hog-rider'], False)
        self.rgb = np.full((1280, 720, 3), 100, dtype=np.uint8)

    def capture(self, **kw):
        return self.session.capture(1, kw.get('received', 99.9), kw.get('rgb', self.rgb),
                                    kw.get('device', self.device), 'test recording')

    def test_frame_identity_freshness_black_and_bounds(self):
        self.assertTrue(self.capture())
        self.assertEqual(self.session.input_reason(), '')
        self.assertFalse(self.capture(device=('account', 'mumu', 'manager', '0')))
        self.assertIn('different device', self.session.reason)
        self.assertFalse(self.capture(received=90))
        self.assertFalse(self.capture(rgb=np.zeros_like(self.rgb)))
        self.assertIn('black', self.session.reason)
        self.assertFalse(self.session.capture(2, 99.9, self.rgb, self.device, 'test', [-1, 0, 720, 1280]))

    def test_frame_loss_and_selection_change_invalidate_dispatch(self):
        old = self.session.generation
        self.capture()
        self.clock.t += 1
        self.assertIn('stale', self.session.input_reason())
        self.session.begin(('other',), 'CR-Bot', 'training', [], False)
        self.assertIn('changed', self.session.input_reason(old))
        self.session.stop()
        self.assertFalse(self.session.active)

    def test_record_only_has_no_control_requirement(self):
        self.session.begin(self.device, None, 'record', [], True)
        self.assertTrue(self.capture())
        self.assertIn('Just record', self.session.input_reason())

    def test_reader_failure_reports_fallback(self):
        def disconnected(context, stop):
            raise OSError('Selected instance disconnected')
        runtime = MemoryRuntime(self.session, disconnected)
        runtime.start(self.device)
        runtime.thread.join(3)
        self.assertEqual(self.session.memory['status'], 'fallback')
        self.assertIn('disconnected', self.session.memory['reason'])
        self.assertIsNone(runtime.sample())

    def test_late_old_reader_cannot_change_new_session(self):
        entered, release = threading.Event(), threading.Event()
        def failed(context, stop):
            entered.set(); release.wait(2)
            raise OSError('old failure')
        runtime = MemoryRuntime(self.session, failed)
        runtime.start(self.device); self.assertTrue(entered.wait(2))
        self.session.begin(('new',), 'CR-Bot', 'record', [])
        release.set(); runtime.thread.join(3)
        self.assertEqual(self.session.memory['status'], 'idle')


class ActionTests(unittest.TestCase):
    def setUp(self):
        self.clock, self.taps, self.events = Clock(), [], []
        self.player = CrBotPlayer(lambda a, b: self.taps.append((a, b)), clock=self.clock, costs=COSTS)
        self.player.enabled = True
        self.player.action_sink = self.events.append

    def test_action_id_survives_dispatch_and_confirmation(self):
        event = proposal();event.update(action_id='a1', model='CR-Bot', device='mumu2', generation=1)
        self.player.offer(event, (99.9, 900, 1600))
        self.assertEqual(self.events[-1]['lifecycle'], 'sent')
        hand = [['skeletons', True], *HAND[1:]]
        later = proposal(frame=6, hand=hand);later.update(device='mumu2', generation=1)
        self.player.observe(later, (99.9, 900, 1600))
        self.assertEqual(self.events[-1]['action_id'], 'a1')
        self.assertEqual(self.events[-1]['lifecycle'], 'confirmed')
        self.assertEqual(self.events[-1]['evidence']['frame'], 6)

    def test_other_device_and_stale_frame_cannot_confirm(self):
        event = proposal();event.update(device='mumu2', generation=1)
        self.player.offer(event, (99.9, 900, 1600))
        later = proposal(frame=6, hand=[['skeletons', True], *HAND[1:]])
        later.update(device='mumu0', generation=1)
        self.player.observe(later)
        self.assertIsNone(self.player.move['confirmed'])
        later['device'] = 'mumu2'
        self.player.observe(later, (90, 900, 1600))
        self.assertIsNone(self.player.move['confirmed'])

    def test_queue_rechecks_epoch_and_age_at_dispatch(self):
        class Device:
            def tap(inner, point): self.taps.append(point)
        self.player.dispatch = Device()
        epoch = self.player._input_epoch
        self.player.cancel_pending('Stop')
        self.assertFalse(self.player._one((.5, .5), 'deploy', epoch, 99.9))
        self.assertFalse(self.player._one((.5, .5), 'deploy', self.player._input_epoch, 90))
        self.assertEqual(self.taps, [])


class ImportedRuntimeTests(unittest.TestCase):
    def test_requested_modules_import_without_starting_hardware(self):
        for name in capabilities()['modules']:
            with self.subTest(module=name):
                self.assertIsNotNone(module(name))

    def test_missing_weights_cannot_be_ready(self):
        status = capabilities(verify_weights=True)['larryzero']
        if not status['present']:
            self.assertFalse(status['ready'])
            self.assertIn('missing', status['reason'])

    def test_remote_access_requires_explicit_enable(self):
        with self.assertRaisesRegex(ValueError, 'disabled'):
            access_client({}, 'unused')

    def test_original_mask_refuses_enemy_backline_for_hog(self):
        masks = module('crforge_mask')
        mask = placement_mask('HogRider', 0, masks.opening_field(1), 1)
        self.assertEqual(mask.shape, (576,))
        self.assertTrue(mask.any())
        self.assertFalse(mask.reshape(32, 18)[28:].any())


if __name__ == '__main__':
    unittest.main()
