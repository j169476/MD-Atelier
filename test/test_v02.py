from copy import deepcopy
from pathlib import Path
import json
import unittest

from apps.md.mdatelier.checks import diagnose, diff, verify
from apps.md.mdatelier.geometry import check_internal, measure
from apps.md.mdatelier.policy import plan_operations, valid
from apps.md.mdatelier.scene import identify, inspect, resolve, summary
from apps.md.mdatelier.topology import match, capture
import test_md
from test_md import EMPTY, PIECE, CATALOG


def rectangle(x=0, name="A", uid="uid"):
    p = deepcopy(PIECE)
    p.update(name=name, uuid=uid, nativeId=100+x, points=[[px+x, py] for px, py in p["points"]],
             position=[x, 1075], bounds={"widthMm": 200, "heightMm": 250})
    return p


def example_scene():
    s = deepcopy(EMPTY)
    s["patterns"] = [rectangle(), rectangle(250, "B", "other")]
    identify(s, "s", "p", 0)
    return s


def sewn_scene():
    s = example_scene()
    s["seamCount"] = 1
    shapes = []
    for p in s["patterns"]:
        p["seams"] = [0]
        ring = p["points"]
        lines = [{"PointList": [{"Position": {"x": x, "y": y}} for x, y in span]}
                 for span in zip(ring, ring[1:] + ring[:1])]
        shapes.append({"Name": p["name"], "ID": p["uuid"], "ShapeInfo": {"LineList": lines}})
    pair = {"First": {"ShapeID": "uid", "LengthParam": {"fStart": 0, "fEnd": 0.222222}},
            "Second": {"ShapeID": "other", "LengthParam": {"fStart": 0.722222, "fEnd": 0.5}}}
    return s, {"PatternList": shapes, "SeamLinePairGroupList": [{"PairList": [pair]}]}


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.s = example_scene()

    def test_distance_angle_and_points(self):
        pts = [{"pattern": {"name": "A"}, "point": n} for n in range(3)]
        self.assertEqual(measure(self.s, {"kind": "angle", "points": pts})["degrees"], 90)
        self.assertEqual(measure(self.s, {"kind": "distance", "points": pts[:2]})["mm"], 200)
        self.assertEqual(measure(self.s, {"kind": "distance", "points": [[0, 0], [3, 4]]})["mm"], 5)
        for p in [[pts[0]] * 3, [pts[1], pts[0], {"pattern": 1, "point": -1}]]:
            with self.assertRaises(ValueError):
                measure(self.s, {"kind": "angle", "points": p})

    def test_native_arcs_area_bounds_and_tolerance(self):
        self.s["patterns"][0]["edges"][0].update(mm=212.5, type="")
        values = lambda k: measure(self.s, {"kind": k, "pattern": {"nativeId": 100}})
        self.assertEqual(values("area")["areaMm2"], 50000)
        self.assertEqual(values("bounds")["widthMm"], 200)
        self.assertEqual(values("perimeter")["mm"], 912.5)
        m = {"kind": "compare", "a": {"pattern": 0, "edges": [0, 1]}, "b": {"pattern": 1, "edges": [0, 1]}}
        self.assertFalse(measure(self.s, m)["withinTolerance"])
        self.assertTrue(measure(self.s, {**m, "toleranceMm": 12.5})["withinTolerance"])
        for edges in ([], [1, 1], [4]):
            with self.assertRaises(ValueError):
                measure(self.s, {"kind": "edges", "pattern": 0, "edges": edges})

    def test_concave_containment_and_boundary(self):
        ring = [[0, 0], [10, 0], [10, 10], [7, 10], [7, 5], [6, 5], [6, 10], [0, 10]]
        check_internal(ring, [[0, 0], [5, 5]], False)
        check_internal(ring, [[0, 5], [10, 5]], False)
        for line, closed in [([[1, 7], [9, 7]], False), ([[1, 7], [6, 1], [9, 7]], True),
                             ([[8700, 8200], [9100, 8500]], False)]:
            with self.assertRaisesRegex(ValueError, "outside"):
                check_internal(ring, line, closed)

    def test_internal_follows_batch_transforms(self):
        ops = [{"op": "pattern.move", "pattern": 0, "dx": 500, "dy": 5},
               {"op": "pattern.copy", "pattern": 0, "dx": 300, "dy": 0, "name": "C", "ref": "c"},
               {"op": "pattern.internal", "pattern": "c", "points": [[800, 1100], [810, 1100]], "closed": False}]
        self.assertEqual(plan_operations(CATALOG, ops, self.s, None)[0][2]["pattern"], 2)
        ops[-1]["pattern"] = 0
        with self.assertRaisesRegex(ValueError, "outside"):
            plan_operations(CATALOG, ops, self.s, None)

    def test_curve_requires_explicit_approximation(self):
        p = self.s["patterns"][0]
        p["edges"][0].update(mm=202, type="")
        op = {"op": "pattern.internal", "pattern": 0, "points": [[0, 1000], [20, 1000]], "closed": False}
        with self.assertRaisesRegex(ValueError, "curves"):
            plan_operations(CATALOG, [op], self.s, None)
        with self.assertRaisesRegex(ValueError, "outside native"):
            plan_operations(CATALOG, [{**op, "points": [[8700, 8200], [9100, 8500]]}], self.s, None)
        with self.assertRaisesRegex(ValueError, "format=json"):
            plan_operations(CATALOG, [{**op, "curvePolicy": "controlPolygon"}], self.s, None)

    def test_references_selection_ambiguity_and_scope(self):
        a, b = self.s["patterns"]
        a["selected"] = True
        b["name"] = a["name"]
        for target in ({"name": "A"}, {"ref": a["ref"], "index": 0}, True, -1):
            with self.assertRaises(ValueError):
                resolve([a, b], target)
        self.assertEqual(resolve([b, a], a["ref"]), 1)
        self.assertEqual(inspect(self.s, {"section": "selection"}, None)["total"], 1)
        self.assertEqual(inspect(self.s, {"limit": 1}, None)["nextOffset"], 1)
        old, fab = a["ref"], self.s["fabrics"][0]["ref"]
        identify(self.s, "s", "p", 1)
        self.assertEqual(old, a["ref"])
        self.assertNotEqual(fab, self.s["fabrics"][0]["ref"])
        identify(self.s, "s", "other", 1)
        with self.assertRaisesRegex(ValueError, "stale"):
            resolve(self.s["patterns"], old)

    def test_fabric_resolution_and_reserved_alias(self):
        op = {"op": "pattern.set", "pattern": {"uuid": "uid"}, "fabric": {"name": "F"}}
        self.assertEqual(plan_operations(CATALOG, [op], self.s, None)[0][0]["fabric"], 0)
        self.s["fabrics"].append({"name": "F"})
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            plan_operations(CATALOG, [op], self.s, None)
        with self.assertRaisesRegex(ValueError, "reserved"):
            plan_operations(CATALOG, [{**CATALOG["pattern.create"]["example"], "ref": self.s["patterns"][0]["ref"]}],
                            self.s, None)

    def test_cross_batch_reversed_and_unresolved_seams(self):
        s, raw = sewn_scene()
        op = {"op": "pattern.sew", "a": 1, "b": 0, "edgeA": 2, "edgeB": 0}
        t = match(raw, s)
        self.assertTrue(t["fullEdgesResolved"])
        with self.assertRaisesRegex(ValueError, "Repeated"):
            plan_operations(CATALOG, [op], s, None, t)
        plan_operations(CATALOG, [{**op, "edgeA": 0}], s, None, t)
        raw["SeamLinePairGroupList"][0]["PairList"][0]["Second"]["LengthParam"]["fEnd"] = 0.6
        for data in [None, match(raw, s)]:
            with self.assertRaisesRegex(ValueError, "Unresolved"):
                plan_operations(CATALOG, [op], s, None, data)

    def test_mismatched_export_rejected(self):
        s, raw = sewn_scene()
        raw["PatternList"][0]["ID"] = "unknown"
        with self.assertRaisesRegex(ValueError, "bind"):
            match(raw, s)
        raw["PatternList"][0]["ID"] = "uid"
        raw["PatternList"][0]["ShapeInfo"]["LineList"][0]["PointList"][1]["Position"]["y"] += 5
        with self.assertRaisesRegex(ValueError, "endpoint"):
            match(raw, s)
        with self.assertRaisesRegex(ValueError, "verification"):
            capture({"path": __file__, "sha256": "abc"}, s, "r")

    def test_conditions_and_unavailable_attributes(self):
        s, raw = sewn_scene()
        test = {"expect": {"seamPairs": [{"a": 0, "edgeA": 0, "b": 1, "edgeB": 2}],
                           "patterns": [{"target": {"name": "B"}, "fields": {"areaMm2": 50000.05}}]}}
        self.assertEqual(verify(s, summary(s), test)["verification"], "partial")
        self.assertTrue(verify(s, summary(s), test, match(raw, s))["verified"])
        self.assertFalse(verify(s, summary(s), {**test, "areaToleranceMm2": 0})["verified"])
        s["patterns"][1]["fabric"] = 10
        self.assertEqual(diagnose(s, None, {})["errors"], 1)
        self.assertEqual(verify(s, summary(s), {"expect": {"patternCount": 3}})["verification"], "failed")

    def test_diff_identity_and_counts(self):
        modified = deepcopy(self.s)
        modified["patterns"][0]["name"] = "renamed"
        modified["patterns"][0]["areaMm2"] += 0.05
        modified["patterns"][1]["layer"] = 1
        rows = diff(self.s, modified, {"limit": 1})
        self.assertEqual(rows["total"], 2)
        self.assertEqual(rows["changes"][0]["matchedBy"], "uuid")
        self.assertEqual(rows["nextOffset"], 1)


class DocumentTests(unittest.TestCase):
    setUp = test_md.ServiceTests.setUp
    plan = test_md.ServiceTests.plan
    apply = test_md.ServiceTests.apply

    def test_copy_and_new_project_ids(self):
        first = self.service.call("md_document", {})
        plan = self.service.call("md_document", {"action": "saveAs", "name": "版型 A", "expectedRevision": first["revision"]})
        self.assertFalse(plan["applied"])
        self.assertFalse(plan["replacesScene"])
        copy = self.apply(plan)
        self.assertEqual(first["projectId"], copy["projectId"])
        self.assertEqual(Path(copy["path"]).name, "版型 A.zprj")
        self.assertNotEqual(copy["path"], copy["results"][0]["artifact"]["path"])
        switched = self.apply(self.plan({"op": "project.new"}))
        self.assertNotEqual(switched["projectId"], copy["projectId"])
        self.assertIsNotNone(switched["checkpoint"])
        self.native.scene["path"] = "external.zprj"
        self.assertNotEqual(switched["projectId"], self.service.call("md_document", {})["projectId"])

    def test_safe_filenames_and_no_mixed_switch(self):
        for name in ("", "../a", "foo.", "a:b", "NUL", "com1.any", "x.zprj", " leading", "d/e", "f\\g"):
            self.assertFalse(valid("filename", name))
        with self.assertRaisesRegex(ValueError, "separate"):
            self.plan({"op": "project.new"}, {"op": "camera", "view": "top"})
        self.assertEqual(self.native.events, [])

    def test_legacy_and_tampered_checkpoint(self):
        cp = self.service.call("md_checkpoint", {"action": "create", "label": "start", "note": "first",
                                                 "expectedRevision": self.service.snapshot()[1]})["artifact"]
        self.assertEqual(self.service.call("md_document", {"action": "history"})["checkpoints"][0]["label"], "start")
        self.assertTrue(self.service.call("md_diff", {"fromId": cp["id"]})["equal"])
        Path(cp["scene"]["path"]).write_text("bad")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.service.call("md_diff", {"fromId": cp["id"]})
        self.assertFalse(self.service.store.verify("checkpoints", cp["id"])["verified"])
        del cp["scene"]
        (Path(cp["path"]).parent / "manifest.json").write_text(json.dumps(cp))
        self.assertTrue(self.service.store.verify("checkpoints", cp["id"])["verified"])
        with self.assertRaisesRegex(ValueError, "Legacy"):
            self.service.call("md_diff", {"fromId": cp["id"]})
