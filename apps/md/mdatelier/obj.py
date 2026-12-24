"""MD OBJ input and export policy. No user-specified native attribute names."""
import math
import re
import uuid
from .policy import check, numeric

UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8}
MAPS = {
    "diffuse": ("bUnifiedDiffuseMap", "map_Kd"),
    "normal": ("bUnifiedNormalMap", "map_bump"),
    "metalness": ("bUnifiedMetalnessMap", "map_Pm"),
    "roughness": ("bUnifiedRoughnessMap", "map_Pr"),
    "opacity": ("bUnifiedOpacityMap", "map_d"),
    "displacement": ("bUnifiedDisplacementMap", "disp"),
}
FLAGS = {
    "includeGarment": "bExportGarment", "includeAvatar": "bExportAvatar",
    "singleObject": "bSingleObject", "thin": "bThin",
    "includeHidden": "bIncludeHiddenObject", "includeInternal": "bIncludeInnerShape",
    "diffuseColorCombined": "bDiffuseColorCombined", "excludeAmbient": "bExcludeAmbient",
    "opacityMap": "bOpacityMap", "exportFabric": "bExportFabric", "metadata": "bMetaData",
    "infiniteSeams": "bUseInifinteSeams", "relativeMargin": "unifiedTextureBakeRelateive",
}
SIZES = {"textureSize": "unifiedTextureSize", "fillSeamSize": "unifiedTextureFillSeamSize",
         "bakeMargin": "unifiedTextureBakeMargin"}
AXES = ("X", "Y", "Z")
OBJ_KEYS = set(FLAGS) | set(SIZES) | {"axes", "unit", "maps", "unifiedUV", "createUnifiedTexture",
                                    "scale", "packageZip", "weld"}
BAKE_KEYS = set(SIZES) | {"infiniteSeams", "relativeMargin", "maps"}


def transform(args, importing):
    check(not ("unit" in args and "scale" in args), "Specify unit or scale, not both")
    unit, axes = args.get("unit", "mm"), args.get("axes", list(AXES))
    check(isinstance(unit, str) and unit in UNITS, "Unknown OBJ unit")
    check(isinstance(axes, list) and len(axes) == 3 and
          all(isinstance(a, str) and re.fullmatch("-?[XYZ]", a) for a in axes)
          and {a[-1] for a in axes} == set(AXES), "axes must be a signed permutation of X,Y,Z")
    scale = args.get("scale", UNITS[unit] if importing else 1.0 / UNITS[unit])
    check(numeric(scale, 0.0001, 1000), "OBJ scale out of range")
    return {"axes": axes, "unit": None if "scale" in args else unit, "scale": scale}


def is_obj_import(op):
    return op["op"] == "avatar.import" and op["asset"].lower().endswith(".obj")


def configure_transform(options, args, importing):
    spec = transform(args, importing)
    options.scale = spec["scale"]
    for key, axis in zip(AXES, spec["axes"]):
        setattr(options, "axis" + key, AXES.index(axis[-1]))
        setattr(options, "bInvert" + key, axis.startswith("-"))
    return spec


def configure_avatar(options, args):
    spec = configure_transform(options, args, True)
    options.bAdd = True
    options.ImportObjectType = 0
    options.bMoveGarment = False
    options.bTrace2DPatternsUVMap = False
    options.bAutoTranslate = args.get("autoTranslate", False)
    offsets = args.get("translationMm", [0, 0, 0])
    for axis, value in zip(AXES, offsets):
        setattr(options, "translationValue" + axis, value)
    return {**spec, "mode": "add", "type": "avatar", "translationMm": offsets,
            "autoTranslate": options.bAutoTranslate, "geometryOnly": True}


def collision_obj(source, dest=None):
    """Stream only positions and face indices. Drop material, path and script directives."""
    vertices = faces = 0
    lo, hi = [math.inf]*3, [-math.inf]*3
    with source.open("rb") as src:
        for i, line in enumerate(src, 1):
            if i == 1:
                line = line.removeprefix(b'\xef\xbb\xbf')
            parts = line.split(b'#', 1)[0].split()
            if not parts:
                continue
            if parts[0] == b'v':
                v = [float(n) for n in parts[1:4]]
                check(len(v) == 3 and all(math.isfinite(n) and abs(n) <= 1e9 for n in v),
                      f"Invalid OBJ vertex at line {i}")
                for k, n in enumerate(v):
                    lo[k], hi[k] = min(lo[k], n), max(hi[k], n)
                vertices += 1
                if dest:
                    dest.write("v " + " ".join(map(str, v)) + "\n")
            elif parts[0] == b'f':
                face = [int(x.split(b'/', 1)[0]) for x in parts[1:]]
                face = [v if v >= 0 else vertices + v + 1 for v in face]
                check(3 <= len(face) <= 4096 and min(face) > 0 and max(face) <= vertices
                      and len(set(face)) == len(face), f"Invalid OBJ face at line {i}")
                faces += 1
                if dest:
                    dest.write("f " + " ".join(map(str, face)) + "\n")
    check(vertices >= 3 and faces > 0, "OBJ needs vertices and faces")
    return {"vertexCount": vertices, "faceCount": faces, "sourceBounds": [lo, hi]}


def stage_avatar(runtime, source):
    folder = runtime / "work" / uuid.uuid4().hex
    folder.mkdir(parents=True)
    target = folder / source.name
    with target.open("x", encoding="ascii", newline="\n") as f:
        collision_obj(source, f)
    return target


def export_options(args):
    check(not (set(args) - OBJ_KEYS - {"format", "expectedRevision"}), "Unexpected OBJ option")
    for key in (set(FLAGS) | {"unifiedUV", "createUnifiedTexture", "packageZip"}) & args.keys():
        check(type(args[key]) is bool, f"{key} should be boolean")
    transform(args, False)
    check(args.get("includeGarment", True) or args.get("includeAvatar", False), "Nothing selected for export")
    check(args.get("weld", "native") in ("native", "welded", "unwelded"), "Invalid weld mode")
    uv = args.get("unifiedUV", False)
    bake = args.get("createUnifiedTexture", uv)
    check(not bake or uv, "Texture baking requires unifiedUV=true")
    check(bake or not BAKE_KEYS.intersection(args), "Bake options require unified UV texture creation")
    maps = args.get("maps", ["diffuse"] if bake else [])
    check(isinstance(maps, list) and (not bake or maps) and all(isinstance(i, str) and i in MAPS for i in maps)
          and len(set(maps)) == len(maps), "Choose distinct OBJ texture maps")
    size = args.get("textureSize", 2048)
    check(type(size) is int and size in (128, 256, 512, 1024, 2048, 4096, 8192), "Invalid texture size")
    fill = args.get("fillSeamSize", 10)
    check(type(fill) is int and 0 <= fill <= size // 2, "Invalid seam fill size")
    check(numeric(args.get("bakeMargin", 0.01), 0, 1 if args.get("relativeMargin", True) else size),
          "Invalid bake margin")
    result = {"includeGarment": True, "includeAvatar": False, "thin": True, "singleObject": True,
              "weld": "native", **{k: v for k, v in args.items() if k in OBJ_KEYS},
              "unifiedUV": uv, "createUnifiedTexture": bake}
    if bake:
        result.update(maps=maps, textureSize=size)
    return result


def configure_export(options, args, weld_type=None):
    opts = export_options(args)
    spec = configure_transform(options, opts, False)
    options.bSaveInZip = False
    options.bIncludeAvatarShape = opts["includeAvatar"]
    for key, attr in {**FLAGS, **SIZES}.items():
        if key in opts:
            value = opts[key]
            setattr(options, attr, value)
    if hasattr(options, "bClothUnifiedUVCoordinates"):
        options.bClothUnifiedUVCoordinates = opts["unifiedUV"] and opts["includeGarment"]
        options.bAvatarUnifiedUVCoordinates = opts["unifiedUV"] and opts["includeAvatar"]
    else:
        options.bUnifiedUVCoordinates = opts["unifiedUV"]
    if hasattr(options, "bCreateUnifiedTexture"):
        options.bCreateUnifiedTexture = opts["createUnifiedTexture"]
    for key, (attr, _) in MAPS.items():
        if opts["createUnifiedTexture"]:
            setattr(options, attr, key in opts["maps"])
    if opts["weld"] != "native":
        member = "FULLY_WELDED" if opts["weld"] == "welded" else "FULLY_UNWELDED"
        check(hasattr(weld_type, member), "This MD build has no writable WELD_TYPE. Use weld=native.")
        options.weldType = getattr(weld_type, member)
    return {**opts, **spec}
