"""Make native OBJ bundles portable and report what was actually written."""
from collections import defaultdict
import re
import struct
import zipfile

from .mesh import Mesh
from .obj import MAPS, export_options


def _image_size(file):
    with file.open("rb") as stream:
        header = stream.read(24)
    if header[:8] == b'\x89PNG\r\n\x1a\n' and header[12:16] == b"IHDR" and len(header) == 24:
        return list(struct.unpack(">II", header[16:24]))
    return None


def _texture(name):
    """Identify MD's generated maps by channel and optional UDIM tile."""
    m = re.fullmatch(r".*_(diffuse|normal|opacity|roughness|metalness|displacement)(?:_(\d{4,}))?"
                     r"(?:_R\d+_G\d+_B\d+)?\.(?:png|tiff?|jpe?g|bmp|exr)", name, re.I)
    return (m[1].lower(), int(m[2]) if m[2] else None) if m else (None, None)


def _map_reference(value):
    """Preserve MTL options (e.g. bump strength) when making paths relative."""
    fields = value.split()
    i = 0
    while i < len(fields) and fields[i].startswith("-"):
        key = fields[i].lower()
        i += 1
        if key in ("-o", "-s", "-t"):
            for _ in range(3):
                if i >= len(fields) or not re.fullmatch(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", fields[i]):
                    break
                i += 1
        else:
            i += 2 if key == "-mm" else 1
    return " ".join(fields[:i]), " ".join(fields[i:])


def audit_obj(path, args):
    options = export_options(args)
    mesh = Mesh(path)
    uv = mesh.uv()
    root = path.parent.resolve()
    issues, warnings, fixed, missing = [], [], [], []
    assets, channels = {}, defaultdict(list)
    files = [p for p in sorted(root.rglob("*")) if p.is_file() and p.resolve().is_relative_to(root)]
    for p in files:
        rel = p.relative_to(root).as_posix()
        assets[rel] = p
        channel, tile = _texture(p.name)
        if channel:
            size = _image_size(p)
            channels[channel].append({"path": rel, "tile": tile, "pixels": size})
            if options.get("textureSize") and size != [options["textureSize"]] * 2:
                issues.append("Unverified or unexpected texture dimensions: " + rel)
    if not uv["complete"]:
        issues.append("Some face corners have no valid UVs")
    if options["unifiedUV"] and not uv["insideUnitTile"]:
        warnings.append("UVs extend outside [0,1]. Use a separate uv.layout plan for a single tile.")
    for channel in options.get("maps", []):
        if not channels.get(channel):
            issues.append("Missing requested map: " + channel)
    declared, linked = set(), set()
    ambient_removed = 0
    def local(ref):
        # Resolve only against files already emitted in this new directory. Never read MTL paths.
        key = ref.strip('"').replace("\\", "/")
        if key in assets:
            return key
        basename = key.split("/")[-1]
        hits = [n for n, f in assets.items() if f.name == basename]
        if len(hits) == 1:
            return hits[0]
        # MD can point at an ephemeral tinted diffuse file rather than the exported atlas.
        kind, tile = _texture(basename)
        choices = [m["path"] for m in channels.get(kind, []) if m["tile"] == tile]
        if kind and len(choices) == 1:
            return choices[0]
        missing.append(basename)
        return None

    if not mesh.libraries or not mesh.materials:
        issues.append("OBJ does not declare both a material library and material assignments")
    for lib in sorted(mesh.libraries):
        mtl = assets.get(lib)
        if not mtl or mtl.suffix.lower() != ".mtl":
            issues.append("Missing local MTL: " + lib)
            continue
        text = mtl.read_text(encoding="utf-8-sig", errors="replace")
        result = []
        for block in re.split(r"(?m)(?=^newmtl\s)", text):
            lines = block.splitlines()
            if not lines:
                continue
            if not re.match(r"^newmtl\s+\S", lines[0]):
                result.extend(lines)
                continue
            material = lines[0].split(None, 1)[1].strip()
            declared.add(material)
            if options.get("excludeAmbient"):
                trimmed = [row for row in lines if not re.match(r"^\s*(?:Ka|map_Ka)\s", row, re.I)]
                ambient_removed += len(lines) - len(trimmed)
                lines = trimmed
            found = set()
            for i, line in enumerate(lines):
                parts = line.strip().split(None, 1)
                if len(parts) != 2:
                    continue
                key, ref = parts
                if key.lower() not in ("bump", "disp", "norm", "decal", "refl") and not key.lower().startswith("map_"):
                    continue
                params, ref = _map_reference(ref)
                rel = local(ref)
                if rel is None:
                    # A missing file should never turn into a link to the sender's machine.
                    lines[i] = ""
                    continue
                found.add(key.lower())
                linked.add(rel)
                if ref != rel:
                    lines[i] = " ".join(filter(None, (key, params, rel)))
                    fixed.append({"material": material, "map": key, "path": rel})
                    tint = re.search(r"_R(\d+)_G(\d+)_B(\d+)\.", ref, re.I)
                    # In .107 the unified diffuse PNG already contains the tint. Applying
                    # the RGB suffix again via Kd would darken the exported garment.
                    if key.lower() == "map_kd" and tint and "_R" not in rel and not options["createUnifiedTexture"]:
                        rgb = [int(c) / 255 for c in tint.groups()]
                        for k, row in enumerate(lines):
                            if row.startswith("Kd "):
                                lines[k] = "Kd " + " ".join(f"{v:.6f}" for v in rgb)
            # Single-tile baking often emits PBR files but omits them from the MTL.
            if options["createUnifiedTexture"] and uv["insideUnitTile"] and not options["includeAvatar"]:
                for channel in options["maps"]:
                    token = MAPS[channel][1]
                    if token.lower() in found or (channel == "normal" and found & {"bump", "norm"}):
                        continue
                    matches = channels.get(channel, [])
                    if len(matches) == 1:
                        rel = matches[0]["path"]
                        lines.append(token + " " + rel)
                        linked.add(rel)
                        fixed.append({"material": material, "map": token, "path": rel})
            result.extend(lines)
        if fixed or ambient_removed or missing:
            mtl.write_text("\n".join(result) + "\n", encoding="utf-8", newline="\n")
    if missing:
        issues.append("MTL has texture references outside the exported set or missing on disk")
    if mesh.materials - declared:
        issues.append("Undefined material assignments")
    if options["createUnifiedTexture"]:
        unlinked = [m["path"] for ch in options["maps"] for m in channels.get(ch, []) if m["path"] not in linked]
        if unlinked:
            issues.append("Some baked maps are not linked by the MTL. Check tiles and renderer support.")
    if options.get("packageZip"):
        with zipfile.ZipFile(root / "garment.zip", "x", zipfile.ZIP_DEFLATED) as bundle:
            for rel, file in sorted(assets.items()):
                bundle.write(file, rel)
    return {"verification": "partial" if issues else "passed", "options": options,
            "vertexCount": len(mesh.vertices), "faceCount": mesh.faces, "topologySha256": mesh.signature,
            "bounds": [[fn(v[k] for v in mesh.vertices) for k in range(3)] for fn in (min, max)],
            "ambientLinesRemoved": ambient_removed,
            "uv": uv, "materials": sorted(declared), "usedMaterials": sorted(mesh.materials),
            "libraries": sorted(mesh.libraries), "maps": dict(channels), "portableLinks": fixed,
            "missingTextures": missing, "issues": issues, "warnings": warnings,
            "scope": "Observed OBJ face UVs, material links and emitted map files. Not pixel or shading equivalence."}
