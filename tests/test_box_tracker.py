"""Live YOLO overlay tracker (royale.box_tracker): real code, synthetic detections."""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale.box_tracker import BoxTracker, iou


def det(x, y, conf=0.8, name="knight", mine=True, w=0.06, h=0.05):
    return {"n": name, "m": mine, "c": conf, "b": [x - w / 2, y - h / 2, x + w / 2, y + h / 2]}


def center(box):
    return (box["b"][0] + box["b"][2]) / 2, (box["b"][1] + box["b"][3]) / 2


class BoxTrackerTest(unittest.TestCase):
    def test_box_on_frames_between_inferences(self):
        tr = BoxTracker()
        tr.update([det(0.5, 0.5)], 0.0)
        tr.update([det(0.5, 0.5)], 0.1)
        for t in (0.11, 0.133, 0.166, 0.19):                 # frames the detector never saw
            boxes = tr.boxes_at(t)
            self.assertEqual(len(boxes), 1)
            self.assertFalse(boxes[0]["pred"])

    def test_stable_id_while_moving(self):
        tr = BoxTracker()
        ids = set()
        for k in range(30):
            tr.update([det(0.2 + 0.006 * k, 0.5)], k * 0.1)
            ids |= {b["id"] for b in tr.boxes_at(k * 0.1)}
        self.assertEqual(len(ids), 1)

    def test_tentative_low_conf_never_drawn(self):
        tr = BoxTracker()
        tr.update([det(0.5, 0.5, conf=0.4)], 0.0)
        self.assertEqual(tr.boxes_at(0.0), [])                # one weak sighting: not confirmed
        tr.update([], 0.1)
        tr.update([], 0.6)
        self.assertEqual(tr.tracks, [])                       # never confirmed -> dropped

    def test_low_conf_keeps_but_never_starts(self):
        tr = BoxTracker()
        tr.update([det(0.5, 0.5, conf=0.25)], 0.0)
        self.assertEqual(tr.tracks, [])
        tr.update([det(0.5, 0.5, conf=0.9)], 0.1)
        tr.update([det(0.5, 0.5, conf=0.25)], 0.2)
        boxes = tr.boxes_at(0.2)
        self.assertEqual(len(boxes), 1)
        self.assertFalse(boxes[0]["pred"])

    def test_miss_is_predicted_then_expires(self):
        tr = BoxTracker()
        tr.update([det(0.5, 0.5)], 0.0)
        tr.update([det(0.52, 0.5)], 0.1)
        tr.update([], 0.2)
        boxes = tr.boxes_at(0.2)
        self.assertEqual(len(boxes), 1)
        self.assertTrue(boxes[0]["pred"])                     # never shown as an observation
        self.assertEqual(tr.boxes_at(0.1 + tr.DRAW_AGE + 0.01), [])
        for t in (0.3, 0.5, 0.75):
            tr.update([], t)
        self.assertEqual(tr.tracks, [])                       # removed after MAX_AGE

    def test_same_id_after_short_occlusion(self):
        tr = BoxTracker()
        tr.update([det(0.5, 0.5)], 0.0)
        first = tr.boxes_at(0.0)[0]["id"]
        tr.update([], 0.1)
        tr.update([], 0.2)
        tr.update([det(0.5, 0.5)], 0.3)
        self.assertEqual(tr.boxes_at(0.3)[0]["id"], first)

    def test_duplicates_merged(self):
        tr = BoxTracker()
        tr.update([det(0.5, 0.5), det(0.502, 0.501, conf=0.7)], 0.0)
        self.assertEqual(len(tr.boxes_at(0.0)), 1)

    def test_crossing_units_keep_ids_by_team(self):
        tr = BoxTracker()
        for k in range(12):
            t = k * 0.1
            tr.update([det(0.3 + 0.03 * k, 0.5, mine=True), det(0.63 - 0.03 * k, 0.5, mine=False)], t)
        boxes = {b["m"]: b for b in tr.boxes_at(1.1)}
        self.assertLess(center(boxes[True])[0], 0.7)
        self.assertGreater(center(boxes[True])[0], 0.55)
        self.assertNotEqual(boxes[True]["id"], boxes[False]["id"])
        self.assertEqual(sorted(b["id"] for b in boxes.values()), [1, 2])

    def test_jitter_smoothed(self):
        tr = BoxTracker()
        noise = [0.006, -0.006] * 10
        xs = []
        for k, n in enumerate(noise):
            tr.update([det(0.5 + n, 0.5)], k * 0.1)
            xs.append(center(tr.boxes_at(k * 0.1)[0])[0])
        self.assertLess(max(abs(x - 0.5) for x in xs[5:]), 0.006)

    def test_no_box_before_first_sighting_and_out_of_order_ignored(self):
        tr = BoxTracker()
        tr.update([det(0.5, 0.5)], 1.0)
        self.assertEqual(tr.boxes_at(0.9), [])
        tr.update([det(0.1, 0.1)], 0.5)                       # an older result arriving late
        self.assertEqual(len(tr.tracks), 1)

    def test_unknown_setting_rejected(self):
        with self.assertRaises(ValueError):
            BoxTracker(draw_agee=1)
        self.assertEqual(BoxTracker(draw_age=0.6).DRAW_AGE, 0.6)

    def test_iou(self):
        self.assertAlmostEqual(iou([0, 0, 1, 1], [0, 0, 1, 1]), 1.0)
        self.assertEqual(iou([0, 0, 1, 1], [2, 2, 3, 3]), 0.0)


class LiveTrackerWiringTest(unittest.TestCase):
    def test_boxes_for_frame_time_uses_tracker(self):
        from qt_ui.live_tracker import LiveTracker
        lt = LiveTracker(exact_frames=True)
        lt.box_tracker.update([det(0.5, 0.5)], 10.0)
        self.assertEqual(lt.boxes_for(7), ())                 # legacy: only exact inferred frames
        self.assertEqual(len(lt.boxes_for(7, 10.05)), 1)      # any frame: tracked box for its own time


if __name__ == "__main__":
    unittest.main()
