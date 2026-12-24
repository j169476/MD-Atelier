"""Animation contract, point cache, interrupted recording and export checks without MD."""
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from apps.md.mdatelier.animation import validate
from apps.md.mdatelier.pointcache import cache_info, sample, spec, avatar_meshes, max_error
from apps.md.mdatelier.recording import directory, read_state
from apps.md.mdatelier.service import Service
from test_md import FakeNative, PIECE, ROOT
from test_v04 import FACE


def mdd(times=(0.0, 1/30, 2/30), x=3.):
    return (struct.pack(">ii", len(times), 3) + struct.pack(">"+str(len(times))+"f", *times)
            + b"".join(struct.pack(">9f", i, 0, 0, x+i, 0, 0, i, 4, 0) for i in range(len(times))))


class CacheTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"a.mdd"

    def test_mdd_interpolation_signed_axes_and_units(self):
        self.path.write_bytes(mdd((1, 1 + 2/30, 1 + 4/30)))
        meta = cache_info(self.path)
        self.assertEqual((meta["lastFrame"], meta["points"]), (4, 3))
        params = spec({"axes": ["Z", "Y", "-X"], "unit": "cm", "translationMm": [2, 5, 1]})
        row = sample(self.path, meta, 1, params)
        self.assertLess(max_error(row, [(2, 5, -4), (2, 5, -34), (2, 45, -4)]), .0001)

    def test_pc2_header_requires_fps_and_respects_spacing(self):
        path = self.path.with_suffix(".pc2")
        path.write_bytes(struct.pack("<12siiffi", b"POINTCACHE2\0", 1, 3, 10, 2, 2) +
                         struct.pack("<18f", *range(18)))
        with self.assertRaises(ValueError):
            cache_info(path)
        meta = cache_info(path, 30)
        self.assertEqual(meta["lastFrame"], 2)
        self.assertAlmostEqual(sample(path, meta, 1, spec({}))[0][0], 4.5)
        path.write_bytes(b"invalid!" + path.read_bytes()[8:])
        with self.assertRaises(ValueError):
            cache_info(path, 30)

    def test_cache_header_dimension_and_time_guards(self):
        for blob in (b"", b"abc", mdd()[:-1], mdd()+b"x", mdd((0,0)), mdd((0,2,1)),
                     mdd((0,float("nan"))), struct.pack(">ii", 100000000, 200000000)):
            self.path.write_bytes(blob)
            with self.assertRaises(ValueError):
                cache_info(self.path)

    def test_mismatched_or_nonfinite_references_are_not_accepted(self):
        for points in ([], [(0,1,0)], [(float("nan"),0,0)]):
            with self.assertRaises(ValueError):
                max_error(points, [(0,0,0)])

    def test_separate_avatars_are_not_combined(self):
        a = "v 0 0 0\nv 1 0 0\nv 0 1 0\n"
        obj = self.path.with_suffix(".obj")
        obj.write_text(a+"f 1 2 3\n"+a+"f 4//1 5//2 6//3\n")
        pieces = avatar_meshes(obj)
        self.assertEqual(len(pieces),2)
        self.assertEqual(pieces[0]["faces"],pieces[1]["faces"])
        obj.write_text(a+"f 1 2 3\n"+a+"f 2 4 5\n")
        with self.assertRaises(ValueError):
            avatar_meshes(obj)

    def test_range_and_roll_validation(self):
        timeline = {"playback":[0,9],"simulation":[2,7]}
        for args in ({"action":"range","simulation":[3,10]}, {"action":"seek","frame":10},
                     {"action":"range","playback":[1,1]}, {"action":"record","preRoll":True},
                     {"action":"record","preRoll":3}, {"action":"record","maps":["normal"]},
                     {"action":"bind","asset":"a","avatar":0,"executable":"tool"}):
            with self.assertRaises(ValueError):
                validate(args,timeline)
        r=validate({"action":"record","preRoll":2},timeline)
        self.assertEqual((r["frames"],r["startsAt"]),(6,0))


class Native(FakeNative):
    def __init__(self):
        super().__init__()
        self.scene.update(patterns=[PIECE], avatars=["Collider"],
                          simulation={"animationFrame":0, "playbackStart":0, "playbackEnd":6})
        self.steps=[]
        self.change=None

    def seek(self,frame):
        self.scene["simulation"]["animationFrame"]=frame

    def playback(self,start,end):
        self.scene["simulation"].update(playbackStart=start, playbackEnd=end)

    def record_step(self,current):
        self.steps.append(current)
        self.seek(current+1)

    def export(self,path,args):
        if path.suffix==".zprj":
            return super().export(path,args)
        at=self.scene["simulation"]["animationFrame"]
        text=FACE.replace("v 3 0 0", f"v 3 0 {at}")
        if at==self.change:
            text=text.replace("vt 1 0","vt 0.9 0")
        path.write_text(text)
        path.with_suffix(".mtl").write_text("newmtl blue\nKd 0 0 1\n")


class AnimationTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        (self.root/"core").mkdir()
        (self.root/"inbox").mkdir()
        (self.root/"runtime").mkdir()
        for file in ("operations.json","edits.json"):
            (self.root/"core"/file).write_bytes((ROOT/"core"/file).read_bytes())
        self.native=Native()
        self.svc=Service(self.root,self.native)
        self.svc.session="1"*32

    def plan(self, action, **args):
        return self.svc.call("md_animation",dict(expectedRevision=self.svc.snapshot()[1],action=action,**args))

    def apply(self,action,**args):
        plan=self.plan(action,**args)
        return self.svc.call("md_apply",{"planId":plan["planId"]})

    def query(self,action="status",**kwargs):
        return self.svc.call("md_animation",dict(action=action,**kwargs))

    def start(self):
        self.apply("range", simulation=[2,5])
        r=self.apply("record",preRoll=2)
        self.assertTrue(Path(r["checkpoint"]["path"]).exists())
        self.id=r["recordingId"]

    def finish(self):
        for _ in range(7):
            self.svc.animation.tick()
        return self.query()["recording"]

    def export(self,**kwargs):
        return self.svc.call("md_export",dict(format="animation",recordingId=self.id,
                             expectedRevision=self.svc.snapshot()[1],**kwargs))["artifact"]

    def test_pre_roll_once_native_advances_and_portable_mdd(self):
        self.start()
        self.assertEqual(self.query()["recording"]["state"],"preroll")
        r=self.finish()
        self.assertEqual(self.native.steps,[0,1,2,3,4])
        self.assertEqual((r["capturedFrames"],r["preRollCompleted"],r["state"],r["verification"]),
                         (4,2,"completed","passed"))
        self.apply("seek",frame=0)
        a=self.export()
        self.assertTrue(self.svc.store.verify("exports",a["id"])["verified"])
        with ZipFile(a["path"]) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(set(z.namelist()),{"motion.json","garment.obj","garment.mtl","garment.mdd"})
            data=z.read("garment.mdd")
            self.assertEqual(struct.unpack(">ii",data[:8]),(4,3))
            self.assertEqual(struct.unpack_from(">f",data,24+20)[0],2)
            self.assertEqual(struct.unpack_from(">f",data,24+20+3*36)[0],5)
            self.assertEqual(json.loads(z.read("motion.json"))["firstFrame"],2)

    def test_stale_or_consumed_action_cannot_be_applied(self):
        p=self.plan("seek",frame=4)
        self.native.seek(1)
        for _ in range(2):
            with self.assertRaises(ValueError):
                self.svc.call("md_apply",{"planId":p["planId"]})
        self.assertEqual(self.query()["timeline"]["frame"],1)

    def test_export_timebase_and_project_scope(self):
        self.apply("range", simulation=[2,5])
        self.id=self.apply("record",outputFps=24)["recordingId"]
        self.finish()
        with ZipFile(self.export()["path"]) as archive:
            self.assertAlmostEqual(struct.unpack_from(">f",archive.read("garment.mdd"),12)[0],1/24)
        self.svc.snapshot(switched=True)
        self.assertIsNone(self.query()["recording"])
        self.assertEqual(self.query()["timeline"]["simulation"],[0,6])
        self.assertEqual(self.query("progress",recordingId=self.id)["recording"]["capturedFrames"],4)

    def test_recording_exclusion_and_id_scoped_cancel(self):
        self.start()
        for _ in range(3):
            self.svc.animation.tick()
        with self.assertRaisesRegex(ValueError,"Recording in progress"):
            self.apply("seek",frame=1)
        with self.assertRaises(ValueError):
            self.query("cancel",recordingId="9"*32)
        self.assertTrue(self.svc.animation.active)
        r=self.query("cancel",recordingId=self.id)["recording"]
        self.assertEqual((r["state"],r["capturedFrames"]),("cancelled",2))
        self.assertEqual(r,self.finish())
        self.assertEqual(r,self.query("cancel",recordingId=self.id)["recording"])
        with self.assertRaises(ValueError):
            self.export()
        self.assertTrue(self.export(allowPartial=True)["animation"]["partial"])

    def test_cancel_during_warmup(self):
        self.start()
        self.svc.animation.tick()
        r=self.query("cancel",recordingId=self.id)["recording"]
        self.assertEqual(r["capturedFrames"],0)
        with self.assertRaisesRegex(ValueError,"two captured"):
            self.export(allowPartial=True)

    def test_missing_session_is_not_live_progress(self):
        self.start()
        self.assertEqual(read_state(self.svc.store,self.id)["state"],"interrupted")
        self.assertEqual(self.query("progress",recordingId=self.id)["recording"]["state"],"preroll")

    def test_seek_outside_service_aborts_before_another_step(self):
        self.start()
        self.native.seek(4)
        r=self.finish()
        self.assertEqual((r["state"],r["capturedFrames"],self.native.steps),("failed",0,[]))
        self.assertIn("playhead",r["issue"])

    def test_uv_drift_is_not_exportable(self):
        self.native.change=4
        self.start()
        r=self.finish()
        self.assertEqual((r["state"],r["capturedFrames"]),("failed",2))
        self.assertIn("UVs",r["issue"])
        with self.assertRaises(ValueError):
            self.export(allowPartial=True)

    def test_changed_positions_are_rejected(self):
        self.start()
        self.finish()
        file=directory(self.svc.store,self.id)/"positions.bin"
        file.write_bytes(b"x"*file.stat().st_size)
        with self.assertRaisesRegex(ValueError,"changed"):
            self.export()

    def test_changed_mtl_is_rejected(self):
        self.start()
        self.finish()
        (directory(self.svc.store,self.id)/"base/garment.mtl").write_text("changed")
        with self.assertRaisesRegex(ValueError,"changed"):
            self.export()

    def test_cache_source_digest_checked_before_native_changes(self):
        path=self.root/"inbox/body.mdd"
        path.write_bytes(mdd())
        with patch("apps.md.mdatelier.motion.blender_path",return_value=True):
            p=self.plan("bind",avatar=0,asset="inbox/body.mdd")
        self.assertTrue(p["autoCheckpoint"])
        path.write_bytes(mdd(x=5))
        with self.assertRaisesRegex(ValueError,"Cache changed"):
            self.svc.call("md_apply",{"planId":p["planId"]})
        self.assertEqual(self.native.events,[])
