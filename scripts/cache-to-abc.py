"""Internal Blender background converter. Run only with the bridge's staged cache and topology."""
from pathlib import Path
import json
import struct
import sys

import bpy
import numpy as np

folder = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
config = json.loads((folder / "input.json").read_text(encoding="utf8"))
cache, params = config["cache"], config["transform"]
kind = cache["format"]
assert kind in ("mdd", "pc2")
data = np.memmap(folder / ("source." + kind), dtype=">f4" if kind == "mdd" else "<f4", mode="r",
                 offset=cache["offset"], shape=(cache["samples"], cache["points"], 3))
times = np.asarray(cache["times"])
axes = ["XYZ".index(a[-1]) for a in params["axes"]]
scale = np.array([-1 if a.startswith("-") else 1 for a in params["axes"]]) * params["scale"]
end = cache["lastFrame"]
for frame in data:
    if not np.isfinite(frame).all() or np.abs(frame).max() > 1e9:
        raise ValueError("Non-finite or out-of-range cache data")
# Use a modifier to stream frames through Alembic. No shape key for each frame.
pc2 = folder / "samples.pc2"
with pc2.open("xb") as stream:
    stream.write(struct.pack("<12siiffi", b"POINTCACHE2\0", 1, cache["points"], 0., 1., end + 1))
    for i in range(end + 1):
        t = min(i / cache["fps"], times[-1])
        j = min(len(times) - 2, np.searchsorted(times, t, side="right") - 1)
        k = (t - times[j]) / (times[j+1] - times[j])
        v = data[j].astype(np.float64) * (1-k) + data[j+1] * k
        md = v[:, axes] * scale + params["translationMm"]
        if not np.isfinite(md).all() or np.abs(md).max() > 1e7:
            raise ValueError("Invalid transformed position")
        xyz = np.ascontiguousarray(md[:, (0, 2, 1)] * [0.001, -0.001, 0.001], dtype="<f4")
        if i == 0:
            initial = xyz.copy()
        stream.write(xyz.tobytes())
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = 30
scene.frame_start = 0
scene.frame_end = end
mesh = bpy.data.meshes.new("Collider")
mesh.from_pydata(initial.tolist(), [], config["faces"])
if mesh.validate() or len(mesh.vertices) != cache["points"]:
    raise ValueError("Invalid collider mesh")
obj = bpy.data.objects.new("Collider", mesh)
scene.collection.objects.link(obj)
mod = obj.modifiers.new("Points", "MESH_CACHE")
mod.cache_format = "PC2"
mod.filepath = str(pc2)
mod.frame_start = 0
mod.frame_scale = 1
scene.frame_set(0)
result = bpy.ops.wm.alembic_export(filepath=str(folder/"motion.abc"), start=0, end=end,
                                   check_existing=False, as_background_job=False)
if result != {"FINISHED"}:
    raise RuntimeError("Alembic export failed")
