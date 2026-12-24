"""Portable fixtures for the MD 2025.1 OBJ and simulation bridge."""
import io
import json
import struct
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock

from apps.md.mdatelier.evidence import SimulationInterrupted, run_steps, simulate_with_evidence
from apps.md.mdatelier.materials import audit_obj
from apps.md.mdatelier.mesh import Mesh, compare_meshes, stats
from apps.md.mdatelier.obj import collision_obj, configure_avatar, configure_export, export_options, MAPS
from apps.md.mdatelier.storage import Store


FACE = """mtllib garment.mtl
v 0 0 0
v 3 0 0
v 0 4 0
vt 0 0
vt 1 0
vt 0 1
g Front
usemtl blue
f 1/1 2/2 3/3
"""
MOVED = FACE.replace("v 3 0 0", "v 6 0 0")
FABRIC = """newmtl blue
Ka 1 1 1
Kd 1 1 1
map_Kd C:/temporary/garment_diffuse_1001_R39_G98_B130.png
map_bump -bm 0.2 C:/out/garment_normal_1001.png
"""
PATTERNS = [{"name": "Front"}]


def atlas(path, channels=("normal", "diffuse"), size=512):
    path.write_text(FACE)
    path.with_suffix(".mtl").write_text(FABRIC)
    for channel in channels:
        header = b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", size, size)
        (path.parent / f"garment_{channel}_1001.png").write_bytes(header)


class OBJTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.file = self.folder / "garment.obj"

    def test_collision_geometry_strips_external_references_and_handles_relative_indices(self):
        self.file.write_text("\ufeffcall remote\n" + FACE.replace("1/1 2/2 3/3", "-3//1 -2//1 -1//1"),
                             encoding="utf8")
        out = io.StringIO()
        info = collision_obj(self.file, out)
        self.assertEqual((info["vertexCount"], info["faceCount"]), (3, 1))
        self.assertEqual([line.split()[0] for line in out.getvalue().splitlines()], ["v", "v", "v", "f"])
        self.assertTrue(out.getvalue().endswith("f 1 2 3\n"))

    def test_invalid_collision_meshes(self):
        for body in ["", "v 1 2 3\n", FACE.replace("3 0 0", "nan 0 0"),
                     FACE.replace("1/1", "0/1"), FACE.replace("2/2", "4/2"),
                     FACE.replace("2/2", "-4/2"), FACE.replace("3/3", "2/3")]:
            self.file.write_text(body)
            with self.subTest(body=body), self.assertRaises(ValueError):
                collision_obj(self.file)

    def test_native_avatar_type_units_and_signed_permutation(self):
        native = SimpleNamespace()
        settings = configure_avatar(native, {"unit": "in", "axes": ["X", "-Z", "Y"],
                                             "translationMm": [1, 2, 3], "autoTranslate": True})
        self.assertTrue(native.bAdd and native.bAutoTranslate)
        self.assertFalse(native.bMoveGarment or native.bTrace2DPatternsUVMap)
        self.assertEqual(native.ImportObjectType, 0)
        self.assertEqual((native.axisX, native.axisY, native.axisZ), (0, 2, 1))
        self.assertEqual((native.bInvertX, native.bInvertY, native.bInvertZ), (False, True, False))
        self.assertEqual((native.translationValueX, native.translationValueZ), (1, 3))
        self.assertEqual((settings["scale"], native.scale), (25.4, 25.4))

    def test_native_export_maps_size_and_optional_weld(self):
        config = SimpleNamespace(bCreateUnifiedTexture=False)
        options = configure_export(config, {"unifiedUV": True, "maps": ["roughness", "displacement"],
                                            "unit": "m", "textureSize": 1024, "fillSeamSize": 20,
                                            "bakeMargin": 4, "relativeMargin": False,
                                            "infiniteSeams": True, "includeAvatar": True})
        self.assertTrue(config.bCreateUnifiedTexture and config.bUnifiedUVCoordinates)
        self.assertTrue(config.bUnifiedRoughnessMap and config.bUnifiedDisplacementMap)
        self.assertFalse(config.bUnifiedDiffuseMap or config.unifiedTextureBakeRelateive)
        self.assertTrue(config.bUseInifinteSeams and config.bExportAvatar and config.bIncludeAvatarShape)
        self.assertEqual(config.unifiedTextureSize, 1024)
        self.assertEqual(config.unifiedTextureFillSeamSize, 20)
        self.assertEqual(options["scale"], .001)
        split = SimpleNamespace(bClothUnifiedUVCoordinates=False)
        configure_export(split, {"unifiedUV": True, "createUnifiedTexture": False})
        self.assertTrue(split.bClothUnifiedUVCoordinates)
        self.assertFalse(split.bAvatarUnifiedUVCoordinates)
        with self.assertRaisesRegex(ValueError, "WELD_TYPE"):
            configure_export(config, {"weld": "welded"})

    def test_python_export_constraints(self):
        for opt in [{"maps": ["normal"]}, {"scale": 1, "unit": "m"}, {"includeGarment": False},
                    {"createUnifiedTexture": True}, {"unifiedUV": True, "textureSize": 100},
                    {"unifiedUV": True, "maps": ["diffuse"] * 2}, {"weld": "all"},
                    {"unifiedUV": True, "bakeMargin": 1.1}, {"includeInternal": 1},
                    {"axes": ["X", "Z", "-X"]}, {"path": "outside.obj"}]:
            with self.subTest(opt=opt), self.assertRaises(ValueError):
                export_options(opt)

    def test_mtl_relocation_six_channels_archive_and_final_hashes(self):
        store = Store(self.folder)
        fake = SimpleNamespace(export=lambda file, args: atlas(file, MAPS))
        args = {"format": "obj", "maps": list(MAPS), "unifiedUV": True, "textureSize": 512,
                "packageZip": True, "diffuseColorCombined": True, "excludeAmbient": True}
        a = store.save(fake, "exports", "obj", "r", args)
        self.assertEqual(a["obj"]["verification"], "passed")
        self.assertEqual(a["obj"]["uv"]["missingCorners"], 0)
        mtl = Path(a["path"]).with_suffix(".mtl")
        text = mtl.read_text()
        self.assertNotIn("C:/", text)
        self.assertNotIn("Ka ", text)
        self.assertIn("Kd 1 1 1", text)
        self.assertIn("map_bump -bm 0.2 garment_normal_1001.png", text)
        self.assertIn("map_Pr garment_roughness_1001.png", text)
        with zipfile.ZipFile(mtl.with_suffix(".zip")) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 8)
            self.assertEqual(z.read("garment.mtl"), mtl.read_bytes())
        self.assertTrue(store.verify("exports", a["id"])["verified"])
        mtl.write_text("tampered")
        self.assertFalse(store.verify("exports", a["id"])["verified"])

    def test_missing_map_uv_missing_and_wrong_dimensions_are_partial(self):
        atlas(self.file, ["normal"], 128)
        self.file.write_text(FACE.replace("1/1", "1"))
        r = audit_obj(self.file, {"unifiedUV": True, "textureSize": 512, "maps": ["normal", "diffuse"]})
        self.assertEqual(r["verification"], "partial")
        self.assertEqual(r["uv"]["missingCorners"], 1)
        self.assertFalse(r["uv"]["insideUnitTile"])
        self.assertTrue(r["missingTextures"])
        self.assertNotIn("C:/", self.file.with_suffix(".mtl").read_text())
        self.assertIn("dimensions", str(r["issues"]))

    def test_multiple_tiles_do_not_guess_material_links(self):
        atlas(self.file, list(MAPS))
        self.file.write_text(FACE.replace("vt 1 0", "vt 2 0"))
        r = audit_obj(self.file, {"unifiedUV": True, "textureSize": 512, "maps": list(MAPS)})
        self.assertEqual(r["verification"], "partial")
        self.assertTrue(r["warnings"])
        self.assertNotIn("map_Pr", self.file.with_suffix(".mtl").read_text())

    def mesh(self, text):
        self.file.write_text(text)
        return Mesh(self.file, edges=True)

    def test_mesh_quantiles_edge_stretch_and_topology(self):
        r = compare_meshes(self.mesh(FACE), self.mesh(MOVED), PATTERNS, 1.5)
        self.assertTrue(r["topologyMatches"] and r["comparable"] and r["allGroupsResolved"])
        self.assertEqual(r["state"], "changed")
        self.assertEqual(r["displacementMm"], stats([0, 3, 0]))
        self.assertEqual((r["displacementMm"]["p95"], stats([0, 3])["median"]), (2.7, 1.5))
        stretch = r["patterns"][0]["stretch"]
        self.assertEqual(stretch["aboveLimit"], 1)
        self.assertEqual(stretch["ratio"]["max"], 2)
        self.assertEqual(stretch["worstAboveLimit"]["objVertexIndices"], [1, 2])
        json.dumps(r, allow_nan=False)

    def test_unsafe_correspondence_has_no_displacements(self):
        for body, reason in [(FACE.replace("1/1 2/2", "2/2 1/1"), "topology_changed"),
                             (FACE.replace("1/1", "1/2"), "correspondence_unverified"),
                             (FACE.replace("1/1", "1"), "correspondence_unverified"),
                             (FACE.replace("Front", "Back"), "correspondence_unverified")]:
            r = compare_meshes(self.mesh(FACE), self.mesh(body), PATTERNS)
            self.assertEqual(r["state"], reason)
            self.assertIsNone(r["displacementMm"])
            self.assertFalse(r["comparable"])

    def test_simulation_stationary_batch_ambiguous_and_unavailable(self):
        for after, pieces, mode, state, verified in [
            (FACE, PATTERNS, "counted", "stationary", "partial"),
            (MOVED, PATTERNS, "batch", "changed", "partial"),
            (MOVED, PATTERNS * 2, "counted", "changed", "partial"),
            (MOVED, PATTERNS, "counted", "changed", "passed"),
            ("", PATTERNS, "counted", "unavailable", "partial"),
        ]:
            samples = iter([FACE, after])
            def export(path, args):
                self.assertFalse(args["includeAvatar"] or args["singleObject"])
                self.assertTrue(args["thin"] and args["includeHidden"])
                path.write_text(next(samples))
            native = SimpleNamespace(snapshot=lambda: {"patterns": pieces}, export=export)
            sim = Mock(return_value=True)
            op = {"steps": 3, "stepMode": mode}
            r = simulate_with_evidence(native, sim, op, self.folder)
            self.assertEqual((r["state"], r["verification"]), (state, verified))
            self.assertEqual(r["completedSteps"], 3 if mode == "counted" else None)
            self.assertEqual(sim.call_count, 3 if mode == "counted" else 1)
            self.assertEqual(bool(r["issues"]), verified == "partial")
            if len(pieces) > 1:
                self.assertIsNone(r["patterns"][0]["pattern"])
            self.assertFalse(list(self.folder.iterdir()))

    def test_failed_step_never_counts_the_requested_total(self):
        for failure in (False, None, RuntimeError("interrupted")):
            sim = Mock(side_effect=[True, True, failure, True])
            with self.assertRaises(SimulationInterrupted) as error:
                run_steps(sim, {"steps": 4})
            self.assertEqual(error.exception.progress["verification"], "failed")
            self.assertEqual(error.exception.progress["completedSteps"], 2)
            self.assertEqual(error.exception.progress["failedCall"], 3)
            self.assertEqual(sim.call_count, 3)
