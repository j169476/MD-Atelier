"""Use the two-piece fixture produced in MD 2025.1.107. No native calls in these tests."""

from copy import deepcopy
import json
from pathlib import Path
import unittest

from apps.md.mdatelier.checks import diff
from apps.md.mdatelier.editor import design, inspect_result, native_steps, signature, check_staged
from apps.md.mdatelier.edit_model import coordinates
from apps.md.mdatelier.scene import identify
from apps.md.mdatelier.service import ApplyError
from apps.md.mdatelier.topology import match, read_topology
import test_md

ROOT = Path(__file__).resolve().parents[1]
CAT = json.loads((ROOT / "core/edits.json").read_text(encoding="utf8"))["operations"]
DATA = json.loads((ROOT / "test/v03-fixture.json").read_text(encoding="utf8"))
A = {"name": "V03Probe_A"}
B = {"name": "V03Probe_B"}


class EditTests(unittest.TestCase):
    def setUp(self):
        self.scene = deepcopy(DATA["scene"])
        identify(self.scene, "session", "project", 0)
        self.top = {**match(DATA["raw"], self.scene), "exportId": "file", "sha256": "0" * 64}

    def plan(self, *ops):
        return design(self.scene, self.top, CAT, {"operations": list(ops)})

    def test_native_fixture_and_all_actions(self):
        self.assertTrue(self.top["fullEdgesResolved"])
        for name, entry in CAT.items():
            op = dict(entry["example"])
            if name in ("curve.move", "curve.remove"):
                op["pattern"] = B
            if name == "vertex.insert":
                op["edge"] = 0
            if name == "vertex.remove":
                op.update(pattern=B, vertex=2)
            if name == "seam.add":
                op.update(edgeA=0, edgeB=2)
            with self.subTest(name):
                p, w = self.plan(op)
                self.assertTrue(list(native_steps(w, self.scene)))
                self.assertEqual(p["operations"][0]["op"], name)
        self.assertEqual(len(CAT), 21)

    def test_vertex_and_control_ids(self):
        edge = self.top["patterns"][1]["lines"][0]
        plan, work = self.plan(
            {
                "op": "curve.move",
                "pattern": B,
                "edge": edge["id"],
                "control": edge["points"][1]["id"],
                "dy": 10,
            },
            {"op": "vertex.move", "pattern": B, "vertex": edge["points"][0]["id"], "to": [305, 1200]},
        )
        self.assertEqual(coordinates(work["pieces"][1])[:2], [[305, 1200], [400, 1260, 2]])
        self.assertEqual(plan["rebuild"], [1])
        self.assertEqual(plan["seamsToWrite"], 1)

    def test_curve_roundtrip_and_bend(self):
        _, w = self.plan(
            {"op": "curve.bend", "pattern": 0, "edge": 0, "offsetMm": 20},
            {"op": "curve.insert", "pattern": 0, "edge": 0, "index": 0, "to": [50, 1210]},
        )
        self.assertEqual(coordinates(w["pieces"][0])[1:3], [[50, 1210, 2], [100, 1220, 2]])
        _, w = self.plan({"op": "curve.set", "pattern": B, "edge": 0, "controls": []})
        self.assertEqual(len(coordinates(w["pieces"][1])), 4)
        _, w = self.plan({"op": "vertex.insert", "pattern": B, "edge": 0, "control": 0})
        self.assertEqual(len(w["pieces"][1]["edges"]), 5)

    def test_shift_edge_safely_and_reject_cut_seam(self):
        p, w = self.plan({"op": "vertex.insert", "pattern": 0, "edge": 0})
        self.assertEqual(p["seamsAfter"][0][0], (0, 2, True))
        self.assertEqual(p["indexMap"], {1: 0, 0: 1})
        self.assertEqual(list(native_steps(w, self.scene))[-1]["a"], 1)
        for edit in [
            {"op": "vertex.insert", "pattern": 0, "edge": 1},
            {"op": "vertex.remove", "pattern": 0, "vertex": 1},
        ]:
            with self.assertRaisesRegex(ValueError, "detach"):
                self.plan(edit)
        self.plan({"op": "seam.remove", "seam": 0}, {"op": "vertex.insert", "pattern": 0, "edge": 1})

    def test_corners_escaping_line_and_degenerate_geometry(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            self.plan({"op": "vertex.remove", "pattern": 0, "vertex": 3})
        for edit in [
            {"op": "vertex.move", "pattern": 0, "vertex": 0, "to": [200, 1200]},
            {"op": "vertex.move", "pattern": 0, "vertex": 0, "dx": 10, "to": [20, 20]},
            {"op": "internal.move", "pattern": 0, "internal": 0, "dx": 200},
            {"op": "pattern.transform", "patterns": [0], "scaleY": 0},
            {"op": "pattern.transform", "patterns": [0, 0], "degrees": 90},
            {"op": "curve.set", "pattern": 0, "edge": 0, "controls": [[0, float("inf")]]},
            {"op": "internal.create", "pattern": 0, "points": [[0, 1000], [20, 1000]], "closed": True},
            {"op": "edit.delete", "pattern": 0},
        ]:
            with self.subTest(edit), self.assertRaises(ValueError):
                self.plan(edit)

    def test_internals_create_move_copy_remove_and_address(self):
        info = read_topology(self.top, self.scene, {"section": "internals", "pattern": A})["internals"][0]
        p, w = self.plan({"op": "internal.copy", "pattern": A, "internal": info["id"], "dy": 30})
        self.assertEqual(p["strategy"], "native")
        self.assertEqual(list(native_steps(w, self.scene))[0]["points"][0], [20, 1130])
        p, w = self.plan(
            {"op": "internal.set", "pattern": 0, "internal": 0, "points": [[40, 1110], [80, 1110]]},
            {"op": "internal.copy", "pattern": 0, "internal": 0, "dy": 20},
            {"op": "internal.remove", "pattern": 0, "internal": 0},
            {"op": "internal.transform", "pattern": 0, "internal": 0, "degrees": 90},
        )
        self.assertEqual(w["pieces"][0]["internals"][0]["points"], [[60, 1110], [60, 1150]])

    def test_mirror_tracks_sides_preserves_winding(self):
        p, w = self.plan({"op": "pattern.transform", "patterns": [A, B], "mirror": "x", "pivot": [250, 1000]})
        self.assertEqual(p["seamsAfter"][0], [(0, 2, False), (1, 0, True)])
        self.assertEqual(w["pieces"][0]["internals"][0]["points"], [[480, 1100], [420, 1100]])
        self.assertEqual(coordinates(w["pieces"][1])[-1], [100, 1250, 2])
        self.assertEqual(p["rebuild"], [0, 1])

    def test_scale_rotate_and_native_translation(self):
        p, w = self.plan(
            {"op": "pattern.transform", "patterns": [A], "scaleX": 1.5, "degrees": 90, "pivot": [0, 1200]}
        )
        self.assertEqual(coordinates(w["pieces"][0])[1], [0, 1500])
        p, w = self.plan({"op": "pattern.transform", "patterns": [0, 1], "dx": 25, "dy": -10})
        self.assertEqual([s["op"] for s in native_steps(w, self.scene)], ["pattern.move"] * 2)
        self.assertEqual(p["seamsToWrite"], 0)

    def test_remove_and_duplicate_are_explicit(self):
        with self.assertRaisesRegex(ValueError, "attached"):
            self.plan({"op": "pattern.remove", "pattern": A})
        p, w = self.plan({"op": "pattern.remove", "pattern": A, "dropSeams": True})
        self.assertEqual(p["indexMap"], {1: 0})
        self.assertEqual(p["seamsAfter"], [])
        p, w = self.plan({"op": "pattern.duplicate", "pattern": A, "dx": 500, "name": "New"})
        self.assertEqual(p["create"], [2])
        self.assertEqual(p["rebuild"], [])
        self.assertEqual(len(w["pieces"][2]["internals"]), 1)
        self.assertEqual(len(w["groups"]), 1)

    def test_seam_edit_and_negative_plans(self):
        with self.assertRaisesRegex(ValueError, "Repeated"):
            self.plan({"op": "seam.add", "a": B, "edgeA": 3, "b": A, "edgeB": 1})
        p, w = self.plan(
            {"op": "seam.set", "seam": self.top["seams"][0]["name"], "edgeA": 0, "edgeB": 2},
            {"op": "seam.reverse", "seam": 0, "side": "both"},
        )
        self.assertEqual(p["seamsAfter"][0], [(0, 0, False), (1, 2, True)])
        self.assertEqual(len(w["build"]), 1)
        self.assertEqual(p["seamsToWrite"], 1)
        p, w = self.plan({"op": "seam.remove", "seam": 0})
        self.assertEqual(p["seamsAfter"], [])
        self.assertEqual(p["seamsToWrite"], 0)

    def test_fail_closed_on_unsupported_features(self):
        op = {"op": "curve.remove", "pattern": 1, "edge": 0, "control": 0}
        self.top["seams"][0]["fold"]["iAngle"] = 60
        with self.assertRaisesRegex(ValueError, "fold"):
            self.plan(op)
        self.top["seams"][0]["fold"]["iAngle"] = 180
        self.scene["pinCount"] = 1
        with self.assertRaisesRegex(ValueError, "Pinned"):
            self.plan(op)
        self.scene["pinCount"] = 0
        self.top["patterns"][1]["rebuildBlockers"] = ["NotchList"]
        with self.assertRaisesRegex(ValueError, "Notch"):
            self.plan(op)
        self.top["fullEdgesResolved"] = False
        with self.assertRaisesRegex(ValueError, "unresolved"):
            self.plan(op)

    def test_readback_rejects_silent_change(self):
        _, w = self.plan(
            {"op": "pattern.transform", "patterns": [0], "dx": 1},
            {"op": "pattern.transform", "patterns": [0], "dx": -1},
        )
        self.assertEqual(inspect_result(w, self.scene, self.scene, self.top)["verification"], "passed")
        bad = deepcopy(self.top)
        bad["seams"][0]["pairs"][0]["b"]["direction"] = True
        with self.assertRaisesRegex(ValueError, "Seam mismatch"):
            inspect_result(w, self.scene, self.scene, bad)
        bad = deepcopy(self.top)
        bad["patterns"][0]["internals"][0]["LineList"][0]["PointList"][0]["Position"]["x"] += 5
        with self.assertRaisesRegex(ValueError, "Internal geometry"):
            inspect_result(w, self.scene, self.scene, bad)
        self.assertNotEqual(signature(self.top), signature(bad))
        d = diff({**self.scene, "topology": self.top}, {**self.scene, "topology": bad}, {})
        self.assertTrue(d["includesTopology"])
        self.assertEqual(d["changes"][0]["field"], "patterns[0].internals")

    def test_pre_deletion_gate(self):
        p, w = self.plan({"op": "vertex.move", "pattern": A, "vertex": 0, "dx": -10})
        staged = deepcopy(self.scene)
        with self.assertRaisesRegex(ValueError, "count"):
            check_staged(w, self.scene, staged)
        staged["patterns"].append(deepcopy(staged["patterns"][0]))
        with self.assertRaisesRegex(ValueError, "outline"):
            check_staged(w, self.scene, staged)
        staged["patterns"][-1]["points"][0][0] -= 10
        check_staged(w, self.scene, staged)
        staged["patterns"][-1]["fabric"] = 3
        with self.assertRaisesRegex(ValueError, "fabric"):
            check_staged(w, self.scene, staged)

    def test_reject_duplicate_lines_and_empty_transforms(self):
        with self.assertRaisesRegex(ValueError, "Duplicate internal"):
            self.plan({"op": "internal.create", "pattern": 0, "points": [[80, 1100], [20, 1100]]})
        with self.assertRaisesRegex(ValueError, "Empty transform"):
            self.plan({"op": "pattern.transform", "patterns": [A, B], "degrees": 360})

    def test_mapped_materialization_order(self):
        p, w = self.plan(
            {"op": "pattern.transform", "patterns": [B, A], "degrees": 20},
            {"op": "seam.reverse", "seam": 0, "side": "b"},
        )
        steps = list(native_steps(w, self.scene))
        self.assertEqual([step["pattern"] for step in steps if step["op"] == "edit.delete"], [1, 0])
        self.assertEqual([x["op"] for x in steps][-3:], ["edit.delete", "edit.delete", "pattern.sew"])
        self.assertEqual(
            steps[-1],
            {"op": "pattern.sew", "a": 0, "edgeA": 1, "b": 1, "edgeB": 3, "forwardA": True, "forwardB": True},
        )


class EditServiceTests(unittest.TestCase):
    setUp = test_md.ServiceTests.setUp

    def prepare(self):
        self.native.scene = deepcopy(DATA["scene"])
        self.native.raw = deepcopy(DATA["raw"])
        export = self.native.export

        def write(path, args):
            if path.suffix == ".json":
                path.write_text(json.dumps(self.native.raw))
            else:
                export(path, args)

        self.native.export = write
        before = self.service.call("md_inspect", {})
        self.snap = self.service.call("md_export", {"format": "json", "expectedRevision": before["revision"]})
        self.request = {
            "expectedRevision": self.snap["revision"],
            "operations": [{"op": "curve.move", "pattern": B, "edge": 0, "control": 0, "dy": -10}],
        }
        self.plan = self.service.call("md_edit", self.request)
        self.assertFalse(self.plan["applied"])
        self.assertEqual(self.native.events, [])

    def apply(self):
        return self.service.call("md_apply", {"planId": self.plan["planId"]})

    def test_invalidated_artifact(self):
        self.prepare()
        Path(self.snap["artifact"]["path"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "artifact changed"):
            self.apply()
        self.assertEqual(self.native.events, [])

    def test_missing_native_capability_blocks_only_dependent_plan(self):
        self.prepare()
        self.native.edit_api = {"DeletePatternPiece": False}
        with self.assertRaisesRegex(ValueError, "DeletePatternPiece"):
            self.service.call("md_edit", self.request)
        req = {**self.request, "operations": [{"op": "pattern.transform", "patterns": [A], "dx": 30}]}
        self.assertEqual(self.service.call("md_edit", req)["strategy"], "native")

    def test_hidden_edit_detected_before_mutating(self):
        self.prepare()
        self.native.raw["PatternList"][0]["InternalLineList"][0]["FoldData"]["iAngle"] = 120
        with self.assertRaisesRegex(ValueError, "Stale topology"):
            self.apply()
        self.assertEqual(self.native.events, [])

    def test_auto_reopen_after_failed_native_call(self):
        self.prepare()

        def fail(step, scene):
            raise RuntimeError("Injected failure")

        self.native.edit_step = fail
        with self.assertRaisesRegex(ApplyError, "Injected failure") as ctx:
            self.apply()
        self.assertEqual(ctx.exception.details["state"], "checkpoint_reopened")
        self.assertEqual(self.native.events, ["save", "project.restore"])
        with self.assertRaisesRegex(ValueError, "consumed"):
            self.apply()

    def test_failed_staging_never_deletes_and_reports_failed_recovery(self):
        self.prepare()
        self.native.fail = "project.restore"
        self.native.edit_step = lambda step, scene: self.native.events.append(step["op"])
        with self.assertRaisesRegex(ApplyError, "staged piece count") as caught:
            self.apply()
        self.assertNotIn("edit.delete", self.native.events)
        self.assertEqual(caught.exception.details["state"], "possibly_partial")
        self.assertIn("recoveryError", caught.exception.details)
        self.assertTrue(Path(caught.exception.details["checkpoint"]["path"]).is_file())

    def test_edit_integration_through_service(self):
        self.prepare()

        def edit(step, scene):
            if step["op"] == "pattern.create":
                self.native.scene["patterns"].append(deepcopy(scene["patterns"][1]))
                point = self.native.raw["PatternList"][1]["ShapeInfo"]["LineList"][0]["PointList"][1]
                point["Position"]["y"] = step["points"][1][1]
            if step["op"] == "edit.delete":
                self.native.scene["patterns"].pop()
            self.native.events.append(step["op"])

        self.native.edit_step = edit
        result = self.apply()
        self.assertEqual(result["verification"], "passed")
        self.assertTrue(result["topologyAvailable"])
        self.assertEqual(self.native.events[0], "save")
        cp = result["checkpoint"]["id"]
        delta = self.service.call("md_diff", {"fromId": cp})
        self.assertEqual(delta["changes"][0]["field"], "patterns[1].controls")
