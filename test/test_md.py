import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest

from apps.md.mdatelier.host import Host
from apps.md.mdatelier.policy import plan_operations
from apps.md.mdatelier.service import Service, ApplyError

ROOT = Path(__file__).resolve().parents[1]
CATALOG = json.loads((ROOT / "core/operations.json").read_text(encoding="utf8"))["operations"]
DRESS = json.loads((ROOT / "examples/atlantic.json").read_text(encoding="utf8"))
PANEL = CATALOG["pattern.create"]["example"]
EMPTY = {"project": "Test", "patterns": [], "fabrics": [{"name": "F"}],
         "seamCount": 0, "avatars": [], "unsaved": False}
PIECE = {"name": "Front", "points": [[-100, 1200], [100, 1200], [100, 950], [-100, 950]],
         "edges": [{"index": i, "mm": mm} for i, mm in enumerate([200, 250, 200, 250])],
         "fabric": 0, "areaMm2": 50000, "position": [0, 1075], "seams": [], "selected": False}


class FakeNative:
    version = "test"

    def __init__(self):
        self.scene = deepcopy(EMPTY)
        self.events = []
        self.fail = None

    def snapshot(self):
        return deepcopy(self.scene)

    def execute(self, op, source):
        self.events.append(op["op"])
        if op["op"] == self.fail:
            raise RuntimeError("simulated failure")
        if op["op"] == "pattern.create":
            self.scene["patterns"].append(PIECE)
        if op["op"] in ("project.open", "project.restore"):
            self.scene["path"] = str(source)
        return {}

    def export(self, path, args):
        self.events.append("save")
        path.write_bytes(b"test working copy")
        self.scene["path"] = str(path)

    def arrangements(self):
        return [{"ArrangementIndex": "0"}]

    def refresh(self):
        pass


class ServiceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "core").mkdir()
        (self.root / "inbox").mkdir()
        (self.root / "core/operations.json").write_text(json.dumps({"operations": CATALOG}))
        (self.root / "core/edits.json").write_bytes((ROOT / "core/edits.json").read_bytes())
        self.native = FakeNative()
        self.service = Service(self.root, self.native)
        self.service.session = "a" * 32

    def plan(self, *ops):
        return self.service.call("md_plan", {"expectedRevision": self.service.snapshot()[1],
                                               "operations": list(ops)})

    def apply(self, plan):
        return self.service.call("md_apply", {"planId": plan["planId"]})

    def test_examples_obey_contract(self):
        self.native.scene["patterns"] = [PIECE, PIECE]
        for kind, entry in CATALOG.items():
            with self.subTest(kind):
                plan_operations(CATALOG, [entry["example"]], self.native.snapshot(), self.native.arrangements)

    def test_dress_spline_edges_and_named_refs(self):
        ops = DRESS["draft"] + DRESS["seams"]
        plan = self.plan(*ops, {"op": "pattern.set", "pattern": "back", "fabric": 0})
        self.assertEqual(plan["refs"], {"front": 0, "back": 1})
        self.assertEqual(plan["operations"][-1]["pattern"], 1)
        with self.assertRaises(ValueError):
            self.plan(*ops, {"op": "pattern.sew", "a": 0, "b": 1, "edgeA": 8, "edgeB": 0})

    def test_invalid_inputs_never_reach_md(self):
        invalid = [
            {"op": "eval"}, {**PANEL, "other": 1}, {**PANEL, "particleDistance": 0},
            {**PANEL, "fabric": True}, {**PANEL, "points": [[0, 0], [50, 50], [50, 0], [0, 50]]},
            {**PANEL, "points": [[0, 0], [1, 1], [2, 2]]},
            {**PANEL, "points": [[float("nan"), 0], [20, 0], [20, 40]]},
            {"op": "pattern.set", "pattern": 1, "layer": 2},
            {"op": "pattern.move", "pattern": "missing", "dx": 1, "dy": 2},
            {"op": "project.restore", "checkpointId": "../file"},
            {"op": "simulate", "steps": 30}]
        for op in invalid:
            with self.subTest(op), self.assertRaises(ValueError):
                self.plan(op)
        for ops in [[PANEL, PANEL], [PANEL, {"op": "project.open", "asset": "inbox/test.zprj"}]]:
            with self.assertRaises(ValueError):
                self.plan(*ops)
        self.assertEqual(self.native.events, [])

    def test_single_use_and_conflicting_plans(self):
        a, b = self.plan(PANEL), self.plan(PANEL)
        self.assertEqual(self.native.events, [])
        self.apply(a)
        for plan in [a, b]:
            with self.assertRaises(ValueError):
                self.apply(plan)
        self.assertEqual(self.native.events, ["pattern.create"])

    def test_manual_change_and_expiry(self):
        plan = self.plan(PANEL)
        self.native.scene["project"] = "Another"
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.apply(plan)
        plan = self.plan(PANEL)
        self.service.plans[plan["planId"]]["expires"] = time.monotonic() - 1
        with self.assertRaisesRegex(ValueError, "expired"):
            self.apply(plan)

    def test_checkpoint_is_separate_from_save_target_and_corruption_detected(self):
        rev = self.service.snapshot()[1]
        cp = self.service.call("md_checkpoint", {"action": "create", "expectedRevision": rev})["artifact"]
        Path(self.native.scene["path"]).write_bytes(b"new edits")
        verify = lambda: self.service.call("md_verify", {"category": "checkpoints", "id": cp["id"]})
        self.assertTrue(verify()["verified"])
        self.apply(self.plan({"op": "project.restore", "checkpointId": cp["id"]}))
        self.assertNotEqual(self.native.scene["path"], cp["path"])
        Path(cp["path"]).write_bytes(b"corrupt")
        self.assertFalse(verify()["verified"])
        with self.assertRaisesRegex(ValueError, "digest"):
            self.plan({"op": "project.restore", "checkpointId": cp["id"]})

    def test_partial_failure_includes_recovery_copy(self):
        self.native.scene["patterns"] = [PIECE]
        self.native.fail = "simulate"
        with self.assertRaises(ApplyError) as caught:
            self.apply(self.plan(PANEL, {"op": "simulate", "steps": 30}))
        details = caught.exception.details
        self.assertEqual(self.native.events, ["save", "pattern.create", "simulate"])
        self.assertEqual(len(details["completed"]), 1)
        self.assertTrue(Path(details["checkpoint"]["path"]).exists())

    def test_path_boundaries_and_modified_inputs(self):
        for asset in ["inbox/../asset.zprj", "inbox/C:/asset.zprj", "inbox/..\\asset.zprj", "other/asset.zprj"]:
            with self.assertRaises(ValueError):
                self.plan({"op": "project.open", "asset": asset})
        path = self.root / "inbox" / "test.zprj"
        path.write_bytes(b"first")
        op = {"op": "project.open", "asset": "inbox/test.zprj"}
        plan = self.plan(op)
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Source changed"):
            self.apply(plan)
        self.assertEqual(self.native.events, [])
        self.apply(self.plan(op))
        self.assertTrue(Path(self.native.scene["path"]).is_relative_to(self.root / "runtime/work"))

    def test_obj_plan_checks_source_hash_before_checkpoint_and_preserves_input(self):
        asset = "inbox/Collider.OBJ"
        path = self.root / asset
        body = "mtllib secret.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf -3 -2 -1\n"
        path.write_text(body)
        self.assertEqual(self.service.call("md_assets", {"extension": "obj"})["assets"], [asset])
        op = {"op": "avatar.import", "asset": asset, "unit": "cm", "axes": ["-Y", "Z", "X"]}
        plan = self.plan(op)
        self.assertTrue(plan["autoCheckpoint"])
        self.assertFalse(plan["replacesScene"])
        self.assertEqual(plan["obj"]["scale"], 10)
        self.assertEqual(plan["obj"]["sourceBounds"], [[0, 0, 0], [1, 1, 0]])
        path.write_text(body + "# changed")
        with self.assertRaisesRegex(ValueError, "Source changed"):
            self.apply(plan)
        self.assertEqual(self.native.events, [])
        self.native.scene["patterns"] = [PIECE]
        self.native.scene["avatars"] = ["A"]

        def append(command, staged):
            self.assertTrue(staged.is_relative_to(self.root / "runtime/work"))
            self.assertNotIn("mtllib", staged.read_text())
            self.assertIn("f 1 2 3", staged.read_text())
            self.native.scene["avatars"].append("Collider")
            return {"obj": {"mode": "add"}}

        self.native.execute = append
        result = self.apply(self.plan(op))
        self.assertEqual(result["verification"], "passed")
        self.assertEqual(result["avatarCount"], 2)
        self.assertEqual(result["patternCount"], 1)
        self.assertEqual(path.read_text(), body + "# changed")

    def test_python_rejects_invalid_obj_uv_and_simulation_plans(self):
        obj = {"op": "avatar.import", "asset": "inbox/body.obj"}
        uv = {"op": "uv.layout", "mode": "pack"}
        with self.assertRaises(ValueError):
            self.plan(uv)
        self.native.scene["patterns"] = [PIECE]
        for op in [{**obj, "axes": ["X", "Y", "-X"]}, {**obj, "unit": "mm", "scale": 1},
                   {**obj, "asset": "inbox/a.avt", "unit": "cm"}, {**obj, "bAdd": False},
                   {**obj, "translationMm": [True, 0, 1]}, {**uv, "margin": .5},
                   {"op": "simulate", "steps": 5, "stretchLimit": .5},
                   {"op": "simulate", "steps": 5, "stepMode": "one"}]:
            with self.subTest(op=op), self.assertRaises(ValueError):
                self.plan(op)
        with self.assertRaises(ValueError):
            self.plan(uv, PANEL)
        self.assertEqual(self.native.events, [])

    def test_host_rejects_old_jobs_and_foreign_sessions(self):
        host = Host(self.root, self.service)
        for i, (session, until) in enumerate([(host.session, 0), ("f" * 32, time.time()*1000+9999)]):
            job = str(i) * 32
            path = host.queue / (job+".ready")
            path.write_text(json.dumps({"sessionId": session, "deadline": until,
                                        "tool": "md_capabilities", "args": {}}))
            host.accept(path)
            result = json.loads((host.results / (job+".json")).read_text())
            self.assertEqual(result["status"], "error")
            self.assertIn("expired", result["message"])
