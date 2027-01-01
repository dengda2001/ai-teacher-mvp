from copy import deepcopy
from math import dist
import unittest

from app.openmaic_visual_geometry import correct_geometry


class GeometryTest(unittest.TestCase):
    def setUp(self):
        self.spec = dict(objects=[
            dict(type="circle", cx=200, cy=200, r=100),
            dict(type="arc", cx=200, cy=200, r=100, start=0, end=90),
            dict(type="line", x1=200, y1=200, x2=307, y2=199),
            dict(type="line", x1=199, y1=299, x2=200, y2=200),
            dict(type="line", id="c", x1=307, y1=199, x2=199, y2=299),
            dict(type="polygon", id="t", points=[[200,200],[307,199],[199,299]]),
            dict(type="rect", id="p", x=275, y=275, width=10, height=10, role="given")],
            steps=[dict(actions=[dict(type="show", target=k) for k in "ctp"])])

    def test_shared_endpoints_and_segment(self):
        raw = deepcopy(self.spec)
        result, hashes = correct_geometry(self.spec)
        self.assertEqual(raw, self.spec)
        self.assertNotEqual(hashes["original_sha256"], hashes["corrected_sha256"])
        a, b, chord, triangle, segment = result["objects"][2:]
        self.assertEqual([a["x2"], a["y2"]], [300, 200])
        self.assertEqual([b["x1"], b["y1"]], [200, 300])
        self.assertEqual(chord["x1"], 300)
        self.assertEqual(chord["y2"], 300)
        self.assertEqual(triangle["points"][1:], [[300,200],[200,300]])
        self.assertEqual(segment["type"], "polygon")
        for p in segment["points"]:
            self.assertAlmostEqual(dist(p, [200,200]), 100)
        self.assertEqual(result["steps"][0]["actions"][-1]["type"], "fill")
        self.assertEqual(correct_geometry(result)[0], result)

    def test_reject_uncertain_and_leave_unrelated_alone(self):
        self.spec["objects"][-1]["width"] = 90
        with self.assertRaisesRegex(ValueError, "ambiguous_region_patch"):
            correct_geometry(self.spec)
        self.spec["objects"][2]["x2"] = 400
        with self.assertRaisesRegex(ValueError, "ambiguous_arc_endpoint"):
            correct_geometry(self.spec)
        self.spec["objects"].pop(1)
        self.assertEqual(correct_geometry(self.spec)[0], self.spec)
