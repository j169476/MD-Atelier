"""Build a portable Blender scene from an MD Atelier garment OBJ and its indexed MDD.

Run via md_export(makeBlend=true) or in Blender background mode with -- <unpacked folder>.
This script starts with an empty scene. Never run it over an unsaved interactive project.
"""
from pathlib import Path
import json
import struct
import sys

import bpy
import numpy as np

if not bpy.app.background:
    raise RuntimeError("Use Blender background mode in a fresh process")
folder = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
motion = json.loads((folder / "motion.json").read_text(encoding="utf8"))
source = folder / "garment.obj"
cache = folder / "garment.mdd"
with cache.open("rb") as f:
    frames, points = struct.unpack(">ii", f.read(8))
if (frames, points) != (motion["frames"], motion["mesh"]["vertexCount"]):
    raise ValueError("MDD dimensions do not match motion.json")
offset = 8 + 4 * frames
data = np.memmap(cache, mode="r", dtype=">f4", offset=offset, shape=(frames, points, 3))
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = motion["fps"]
scene.frame_start = motion["firstFrame"]
scene.frame_end = motion["lastFrame"]
scene.unit_settings.system = "METRIC"


def local(name):
    p = (folder / name.replace("\\", "/")).resolve()
    if not p.is_relative_to(folder) or not p.is_file():
        raise ValueError("Only local bundle assets are accepted")
    return p


def load_materials(path):
    out = {}
    mat = None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) != 2:
            continue
        key, value = parts
        if key == "newmtl":
            mat = bpy.data.materials.new(value)
            out[value] = mat
            mat.use_nodes = True
            tree = mat.node_tree
            bsdf = tree.nodes.get("Principled BSDF")
            bsdf.location = (140, 300)
            output = tree.nodes.get("Material Output")
            output.location = (500, 300)
            color = [1., 1., 1.]
            slot = 0
        if mat is None:
            continue
        if key == "Kd":
            color = list(map(float, value.split()[:3]))
            bsdf.inputs["Base Color"].default_value = (*color, 1)
        if key == "d":
            bsdf.inputs["Alpha"].default_value = float(value)
        channels = {"map_kd": "Base Color", "map_d": "Alpha", "map_pr": "Roughness",
                    "map_pm": "Metallic", "map_bump": "Normal", "bump": "Normal", "norm": "Normal",
                    "disp": "Displacement"}
        channel = channels.get(key.lower())
        if not channel:
            continue
        ref = value.strip('"')
        if ref.startswith("-"):
            refs = [p for p in folder.rglob("*") if p.is_file() and ref.endswith(" " + p.relative_to(folder).as_posix())]
            if len(refs) != 1:
                raise ValueError("Unresolved MTL options")
            ref = refs[0].relative_to(folder).as_posix()
        p = local(ref)
        image = bpy.data.images.load(str(p), check_existing=True)
        image.filepath = "//" + p.relative_to(folder).as_posix()
        if channel != "Base Color":
            image.colorspace_settings.name = "Non-Color"
        texture = tree.nodes.new("ShaderNodeTexImage")
        texture.image = image
        texture.label = channel
        y = 520 - slot * 315
        texture.location = (-770, y)
        slot += 1
        socket = texture.outputs["Color"]
        if channel == "Normal":
            normal = tree.nodes.new("ShaderNodeNormalMap")
            normal.location = (-270, y)
            tree.links.new(socket, normal.inputs["Color"])
            socket = normal.outputs["Normal"]
        if channel == "Base Color" and color != [1., 1., 1.]:
            tint = tree.nodes.new("ShaderNodeMixRGB")
            tint.location = (-270, y)
            tint.blend_type = "MULTIPLY"
            tint.inputs[0].default_value = 1.
            tint.inputs[2].default_value = (*color, 1)
            tree.links.new(socket, tint.inputs[1])
            socket = tint.outputs[0]
        if channel == "Displacement":
            disp = tree.nodes.new("ShaderNodeDisplacement")
            disp.location = (-270, y)
            # MTL supplies no physical scale. Keep the simulated surface unchanged.
            disp.inputs["Scale"].default_value = 0
            disp.label = "Set displacement scale in metres"
            tree.links.new(socket, disp.inputs["Height"])
            tree.links.new(disp.outputs[0], output.inputs["Displacement"])
        else:
            tree.links.new(socket, bsdf.inputs[channel])
    return out


def world(row):
    return np.ascontiguousarray(row[:, [0, 2, 1]] * [.001, -.001, .001], dtype=np.float32)


materials, pieces, vt, verts = {}, [], [], []
material = None
with source.open(encoding="utf-8-sig") as f:
    for line in f:
        row = line.split("#", 1)[0].split()
        if not row:
            continue
        tag = row[0]
        if tag == "mtllib":
            materials.update(load_materials(local(" ".join(row[1:]))))
        elif tag == "v":
            verts.append(tuple(map(float, row[1:4])))
        elif tag == "vt":
            vt.append(tuple(map(float, row[1:3])))
        elif tag == "usemtl":
            material = " ".join(row[1:])
        elif tag in ("g", "o"):
            pieces.append((" ".join(row[1:]), []))
        elif tag == "f":
            if not pieces:
                pieces.append(("Garment", []))
            corners = [tuple(int(v)-1 for v in item.split("/")[:2]) for item in row[1:]]
            if any(i < 0 or t < 0 for i,t in corners):
                raise ValueError("Expected positive MD face indices")
            pieces[-1][1].append((corners, material))
if not np.array_equal(np.asarray(verts, dtype=np.float32), data[0]):
    raise ValueError("Base OBJ order does not match the first cache frame")

objects, included = [], set()
for number, (name, faces) in enumerate(pieces):
    if not faces:
        continue
    indices = sorted({i for corners, _ in faces for i, _ in corners})
    included.update(indices)
    lookup = {idx: j for j, idx in enumerate(indices)}
    polys = [[lookup[idx] for idx, _ in corners] for corners, _ in faces]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(world(data[0, indices]).tolist(), [], polys)
    if mesh.validate() or len(mesh.polygons) != len(faces):
        raise ValueError("Mesh validation would change topology")
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    attr = mesh.attributes.new("md_vertex_index", "INT", "POINT")
    attr.data.foreach_set("value", np.array(indices, dtype=np.int32))
    uv = mesh.uv_layers.new(name="UVMap")
    slots = {}
    for poly, (corners, mat) in zip(mesh.polygons, faces):
        poly.use_smooth = True
        if mat is not None:
            if mat not in slots:
                slots[mat] = len(mesh.materials)
                mesh.materials.append(materials[mat])
            poly.material_index = slots[mat]
        for loop, (idx, t) in zip(poly.loop_indices, corners):
            if mesh.loops[loop].vertex_index != lookup[idx]:
                raise ValueError("Blender changed face order")
            uv.data[loop].uv = vt[t]
    filename = f"piece-{number:04d}.mdd"
    with (folder / filename).open("wb") as out:
        out.write(struct.pack(">ii", frames, len(indices)))
        out.write(struct.pack(">"+str(frames)+"f", *(i / motion["fps"] for i in range(frames))))
        for frame in range(frames):
            out.write(world(data[frame, indices]).astype(">f4").tobytes())
    mod = obj.modifiers.new("MD point cache", "MESH_CACHE")
    mod.cache_format = "MDD"
    mod.filepath = str(folder / filename)
    mod.frame_start = motion["firstFrame"]
    mod.frame_scale = 1
    objects.append((obj, indices, filename))
if len(included) != points:
    raise ValueError("Unassigned vertices in OBJ")
report = {"version": bpy.app.version_string, "objects": [o.name for o, _, _ in objects],
          "uvCorners": sum(len(o.data.loops) for o, _, _ in objects),
          "materials": len(materials), "images": len(bpy.data.images), "samples": []}
for k in sorted({0, frames//2, frames-1}):
    scene.frame_set(scene.frame_start+k)
    deps = bpy.context.evaluated_depsgraph_get()
    worst = 0
    for obj, indices, _ in objects:
        evaluated = obj.evaluated_get(deps)
        xyz = np.empty((len(indices), 3), dtype=np.float32)
        evaluated.data.vertices.foreach_get("co", xyz.ravel())
        worst = max(worst, float(np.linalg.norm(xyz-world(data[k, indices]), axis=1).max())*1000)
    if not np.isfinite(worst) or worst > .05:
        raise ValueError(f"Blender cache position error at {k}: {worst} mm")
    report["samples"].append({"frame": scene.frame_current, "maxErrorMm": round(worst, 6)})
scene.frame_set(scene.frame_start)
for obj, _, filename in objects:
    obj.modifiers[0].filepath = "//" + filename
scene.render.filepath = "//render/"
bpy.ops.wm.save_as_mainfile(filepath=str(folder / "garment.blend"), relative_remap=False, compress=True)
report["verified"] = True
(folder / "blender.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf8")
