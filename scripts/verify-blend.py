"""Blender background test. Pass an unpacked animation folder after --."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct
import sys

import bpy
import numpy as np

if not bpy.app.background:
    raise RuntimeError("Use a separate Blender background process with --disable-autoexec")
base = Path(sys.argv[sys.argv.index("--")+1]).resolve()
info = json.loads((base / "motion.json").read_text(encoding="utf8"))
bpy.ops.wm.open_mainfile(filepath=str(base/"garment.blend"), load_ui=False, use_scripts=False)
scene = bpy.context.scene
assert (scene.frame_start, scene.frame_end, scene.render.fps) == (
    info["firstFrame"], info["lastFrame"], info["fps"])
objects = [obj for obj in scene.objects if obj.type == "MESH"]
assert len(objects) == len(info["blender"]["objects"])
assert all(obj.data.uv_layers.active and len(obj.data.materials) for obj in objects)
references = [o.modifiers[0].filepath for o in objects]
references += [im.filepath for im in bpy.data.images if im.source == "FILE"]
for path in references:
    actual = Path(bpy.path.abspath(path)).resolve()
    assert path.startswith("//") and actual.is_relative_to(base) and actual.is_file()
for files in info["maps"].values():
    for file in files:
        assert "//"+file["path"] in references, file["path"]
expected, uv = Counter(), []
with (base/"garment.obj").open(encoding="utf-8-sig") as f:
    for line in f:
        if line.startswith("vt "):
            uv.append(tuple(map(float,line.split()[1:3])))
        elif line.startswith("f "):
            for corner in line.split()[1:]:
                v, t = (int(x)-1 for x in corner.split("/")[:2])
                expected[(v, *np.float32(uv[t]))] += 1
actual = Counter()
order = {}
for obj in objects:
    mesh = obj.data
    ids = np.empty(len(mesh.vertices), dtype=np.int32)
    mesh.attributes["md_vertex_index"].data.foreach_get("value", ids)
    assert (np.diff(ids) > 0).all()
    order[obj.name] = ids
    for i, loop in enumerate(mesh.loops):
        actual[(ids[loop.vertex_index], *mesh.uv_layers.active.data[i].uv)] += 1
assert expected == actual and sum(actual.values()) == info["blender"]["uvCorners"]
with (base/"garment.mdd").open("rb") as f:
    count, n = struct.unpack(">ii", f.read(8))
    stamps = struct.unpack(">"+str(count)+"f", f.read(count*4))
    assert count == info["frames"] and n == info["mesh"]["vertexCount"]
    assert np.allclose(stamps, np.arange(count)/info["fps"])
    assert hashlib.file_digest(f, "sha256").hexdigest() == info["positionSha256"]
positions = np.memmap(base/"garment.mdd", mode="r", dtype=">f4", offset=8+4*count, shape=(count,n,3))
assert set(np.concatenate(list(order.values()))) == set(range(n))
worst = 0.
for frame in range(count):
    scene.frame_set(scene.frame_start+frame)
    graph = bpy.context.evaluated_depsgraph_get()
    for obj in objects:
        ids = order[obj.name]
        evaluated = obj.evaluated_get(graph)
        xyz = np.empty((len(ids), 3), dtype=np.float32)
        evaluated.data.vertices.foreach_get("co", xyz.ravel())
        expected_xyz = positions[frame, ids][:, (0,2,1)] * [1, -1, 1]
        diff = np.linalg.norm(xyz*1000-expected_xyz,axis=1).max()
        assert np.isfinite(diff) and diff < .05, (frame, diff)
        worst = max(worst, float(diff))
print("MD_ATELIER_VERIFIED",json.dumps({"blender":bpy.app.version_string, "frames":count, "vertices":n,
    "objects":len(objects),"uvCorners":sum(actual.values()),"relativeReferences":len(references),
    "maxErrorMm":round(worst,6),"images":info["blender"]["images"]}))
