"""Check every reference before any native write. MD indices are positional, zero-based."""
from copy import deepcopy
import math
import re

from .scene import resolve
from .geometry import check_internal, curved_outline

ASSETS = {"project.open": ".zprj", "avatar.import": ".avt", "fabric.import": ".zfab",
          "garment.import": ".zpac"}
VIEWS = ("front", "back", "left", "right", "top", "bottom", "threeQuarterLeft", "threeQuarterRight", "fit")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def valid_id(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{32}", value)


def numeric(value, low, high):
    return type(value) in (int, float) and low <= value <= high


def valid(kind, v):
    if kind == "unit":
        return v in ("mm", "cm", "m", "in", "ft")
    if kind == "axes":
        return (isinstance(v, list) and len(v) == 3 and
                all(isinstance(a, str) and re.fullmatch("-?[XYZ]", a) for a in v) and
                len({a[-1] for a in v}) == 3)
    if kind == "offset3":
        return isinstance(v, list) and len(v) == 3 and all(numeric(n, -100000, 100000) for n in v)
    if kind == "objScale":
        return numeric(v, .0001, 1000)
    if kind == "stepMode":
        return v in ("counted", "batch")
    if kind == "stretchLimit":
        return numeric(v, 1, 100)
    if kind == "uvMode":
        return v in ("fit", "pack")
    if kind == "uvMargin":
        return numeric(v, 0, .25)
    if kind == "curvePolicy":
        return v in ("strict", "controlPolygon")
    if kind == "placement":
        return (isinstance(v, list) and len(v) == 3 and
                all(type(n) is int and 0 <= n <= limit for n, limit in zip(v, (100, 100, 300))))
    if kind == "shape":
        return v in ("Flat", "Curved")
    if kind in ("polygon", "polyline"):
        return isinstance(v, list) and (3 if kind == "polygon" else 2) <= len(v) <= 128
    if kind in ("index", "layer", "steps"):
        lo, hi = {"index": (0, 1000000), "layer": (-20, 20), "steps": (1, 300)}[kind]
        return type(v) is int and lo <= v <= hi
    if kind in ("piece", "fabric"):
        return valid("index", v) or valid("key", v) or isinstance(v, dict)
    if kind == "bool":
        return type(v) is bool
    if kind == "mm":
        return numeric(v, -10000, 10000)
    if kind == "distance":
        return numeric(v, 5, 100)
    if not isinstance(v, str) or not v.strip() or not v.isprintable():
        return False
    if kind == "key":
        return re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,31}", v)
    if kind == "color":
        return re.fullmatch("#[0-9a-fA-F]{6}", v)
    if kind == "id":
        return valid_id(v)
    if kind == "name":
        return len(v) <= 80
    if kind == "filename":
        return (len(v) <= 64 and v == v.strip() and not v.endswith(".") and not v.lower().endswith(".zprj")
                and not re.search(r'[<>:"/\\|?*]', v)
                and not re.match(r"(?i)^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³]) *(?:\.|$)", v))
    if kind == "asset":
        return len(v) <= 512
    if kind == "view":
        return v in VIEWS
    return False


def intersects(a, b, c, d):
    def cross(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    for k in (0, 1):
        if max(min(a[k], b[k]), min(c[k], d[k])) > min(max(a[k], b[k]), max(c[k], d[k])):
            return False
    return cross(a, b, c) * cross(a, b, d) <= 0 and cross(c, d, a) * cross(c, d, b) <= 0


def outline(points, closed):
    for p in points:
        check(isinstance(p, list) and len(p) in (2, 3) and all(valid("mm", x) for x in p[:2])
              and (len(p) == 2 or type(p[2]) is int and p[2] in (0, 2)), "Invalid [x,y,vertexType?]")
    xy = [tuple(p[:2]) for p in points]
    check(len(set(xy)) == len(xy), "Duplicate points. Do not repeat the first point at the end.")
    straight = [i for i, p in enumerate(points) if len(p) == 2 or p[2] == 0]
    check(0 in straight and len(straight) >= (3 if closed else 2), "Too few corner points")
    check(closed or len(xy) - 1 in straight, "Internal line must end at a corner")
    lines = list(zip(xy, xy[1:] + (xy[:1] if closed else [])))
    for i, (a, b) in enumerate(lines):
        check(math.dist(a, b) >= 0.5, "Segment shorter than 0.5 mm")
        for j in range(i + 2, len(lines)):
            if closed and i == 0 and j == len(lines) - 1:
                continue
            check(not intersects(a, b, *lines[j]), "Self-intersecting outline")
    if closed:
        area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in lines)) / 2
        check(1 <= area <= 25000000, "Invalid panel area")
    return len(straight)


def plan_operations(catalog, operations, scene, arrangements, topology=None):
    check(isinstance(operations, list) and 1 <= len(operations) <= 32, "Expected 1–32 operations")
    normalized = deepcopy(operations)
    edges = [{e["index"] for e in piece["edges"]} for piece in scene["patterns"]]
    rings = [p.get("points", []) for p in scene["patterns"]]
    sizes = [p.get("bounds") for p in scene["patterns"]]
    curved = [curved_outline(p) for p in scene["patterns"]]
    detailed = [not c for c in curved]
    if topology:
        for shape in topology["patterns"]:
            i = shape["index"]
            rings[i] = [pt["xy"] for line in shape["lines"] for pt in line["points"][:-1]]
            detailed[i] = True
    refs = {}
    stitched = set()
    if topology:
        for group in topology["seams"]:
            for pair in group["pairs"]:
                stitched.add(frozenset((s["pattern"], s["edge"]) for s in pair.values()))
    budget = 0
    for n, op in enumerate(normalized):
        check(isinstance(op, dict) and op.get("op") in catalog, f"Unsupported operation at {n}")
        kind = op["op"]
        fields = catalog[kind]["fields"]
        check((op.keys() - {"op"}) <= {key.rstrip("?") for key in fields}, f"Unknown field at {n}")
        for field, typ in fields.items():
            name = field.rstrip("?")
            if name not in op and field.endswith("?"):
                continue
            check(name in op and valid(typ, op[name]), f"{kind}: invalid or missing {name} ({typ})")
            if typ == "piece":
                value = op[name]
                if isinstance(value, str) and value in refs:
                    op[name] = refs[value]
                elif type(value) is not int:
                    op[name] = resolve(scene["patterns"], value)
                check(op[name] < len(edges), "Pattern index out of range")
            if typ == "fabric":
                op[name] = resolve(scene["fabrics"], op[name], "fabric")
        if kind in ASSETS or kind.startswith("project."):
            check(len(operations) == 1, "Imports and project switches need a separate plan")
        if kind == "avatar.import":
            check(op["asset"].lower().endswith(".obj") or len(op) == 2, "OBJ options require an OBJ avatar")
            check(not ("scale" in op and "unit" in op), "Use only one of scale or unit")
        if kind == "uv.layout":
            check(len(operations) == 1 and edges, "UV layout requires a separate plan with garment pieces")
        if kind in ("fabric.set", "pattern.set"):
            check(len(op) > 2, "No property to change")
        if kind == "pattern.create":
            edges.append(set(range(outline(op["points"], True))))
            rings.append([p[:2] for p in op["points"]])
            curved.append(len(edges[-1]) != len(rings[-1]))
            sizes.append(None)
            detailed.append(True)
        if kind in ("pattern.copy", "pattern.move"):
            i = op["pattern"]
            shifted = [[x+op["dx"], y+op["dy"]] for x, y in rings[i]]
            if kind == "pattern.copy":
                edges.append(edges[i].copy())
                rings.append(shifted)
                curved.append(curved[i])
                sizes.append(sizes[i])
                detailed.append(detailed[i])
            else:
                rings[i] = shifted
        if "ref" in op:
            check(op["ref"] not in refs and not re.fullmatch(r"p_[0-9a-f]{24}", op["ref"]),
                  "Duplicate or reserved pattern ref")
            refs[op["ref"]] = len(edges) - 1
        if kind == "pattern.internal":
            outline(op["points"], op["closed"])
            i = op["pattern"]
            approx = op.get("curvePolicy") == "controlPolygon"
            check(not approx or detailed[i], "Need current md_export format=json to approximate this outline")
            check_internal(rings[i], op["points"], op["closed"], curved[i], sizes[i], approx)
        if kind == "pattern.sew":
            a, b = (op["a"], op["edgeA"]), (op["b"], op["edgeB"])
            check(a != b and all(k in edges[i] for i, k in (a, b)), "Invalid seam edge")
            pair = frozenset([a, b])
            check(pair not in stitched, "Repeated seam pair")
            if scene["seamCount"] and max(a[0], b[0]) < len(scene["patterns"]):
                check(topology and topology["fullEdgesResolved"],
                      "Unresolved existing seams. Use md_export format=json and md_topology on this revision "
                      "before sewing. Partial or internal seams require manual inspection.")
            stitched.add(pair)
        if kind == "pattern.arrange":
            check(op["arrangement"] in {int(p.get("ArrangementIndex", j)) for j, p in enumerate(arrangements())},
                  "No matching avatar arrangement point")
        if kind == "simulate":
            check(edges, "Simulation requires at least one pattern")
            budget += op["steps"]
            check(budget <= 300, "Simulation budget exceeded")
    return normalized, refs
