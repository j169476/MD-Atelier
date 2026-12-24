"""Field-level expectations, checkpoint comparisons, postconditions and geometry diagnostics."""
import math
from collections import Counter

from .geometry import curved_outline
from .policy import intersects
from .scene import page, resolve, summary


def same(a, b, tol):
    if type(a) in (int, float) and type(b) in (int, float):
        return abs(a-b) <= tol
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(same(x, y, tol) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k], tol) for k in a)
    return type(a) is type(b) and a == b


def compare(actual, expected, key, tol):
    if key == "color":
        expected = expected.upper()
    if actual is None:
        return "unverified"
    tolerance = tol if key in ("position", "particleDistance", "areaMm2", "grainDegrees",
                               "collisionMm", "roughness", "metalness", "points") else 0
    return "passed" if same(actual, expected, tolerance) else "failed"


def verdict(values):
    if "failed" in values:
        return "failed"
    if not values or all(v == "unverified" for v in values):
        return "unverified"
    return "partial" if any(v != "passed" for v in values) else "passed"


def verify(scene, base, args, topology=None):
    details = {}

    def field(path, obj, key, wanted):
        actual = obj.get(key)
        tol = args.get("areaToleranceMm2", 0.1) if key == "areaMm2" else args.get("tolerance", 0.01)
        details[path] = {"actual": actual, "expected": wanted, "result": compare(actual, wanted, key, tol)}

    for key, wanted in args["expect"].items():
        if key == "seamPairs":
            known = []
            if topology:
                known = [frozenset((s["pattern"], s["edge"]) for s in pair.values())
                         for g in topology["seams"] for pair in g["pairs"]]
            for n, pair in enumerate(wanted):
                target = frozenset((resolve(scene["patterns"], pair[k]), pair[edge])
                                   for k, edge in (("a", "edgeA"), ("b", "edgeB")))
                exists = target in known
                complete = scene["seamCount"] == 0 or (topology and topology["fullEdgesResolved"])
                field(f"seamPairs[{n}]", {"present": exists if complete or exists else None},
                      "present", pair.get("present", True))
            continue
        if key not in ("patterns", "fabrics"):
            field(key, base, key, wanted)
            continue
        for n, spec in enumerate(wanted):
            obj = scene[key][resolve(scene[key], spec["target"], key[:-1])]
            if key == "patterns":
                obj = {**obj, "edgeCount": len(obj["edges"])}
                if topology:
                    obj["internalCount"] = len(topology["patterns"][obj["index"]]["internals"])
            for k, v in spec["fields"].items():
                field(f"{key}[{n}].{k}", obj, k, v)
    if not details:
        raise ValueError("Provide at least one expectation")
    state = verdict([v["result"] for v in details.values()])
    return {"verified": state == "passed", "verification": state, "details": details,
            "checks": {k: v["result"] == "passed" for k, v in details.items()}}


def readback(before, after, operations, results, source):
    """Verify terminal fields. Coalesce repeated assignments and accumulate translations."""
    expected = {}
    counts = summary(before)
    adds = Counter()
    evidence = []
    positions = {i: p.get("points", []) for i, p in enumerate(before["patterns"])}
    for op_index, (op, out) in enumerate(zip(operations, results)):
        kind = op["op"]
        i = op.get("pattern")
        if kind in ("pattern.create", "pattern.copy"):
            i = counts["patternCount"] + adds["patternCount"]
            adds["patternCount"] += 1
            if kind == "pattern.create":
                positions[i] = [p[:2] for p in op["points"] if len(p) == 2 or p[2] == 0]
            else:
                positions[i] = positions[op["pattern"]]
        if kind in ("pattern.move", "pattern.copy"):
            positions[i] = [[x + op["dx"], y + op["dy"]] for x, y in positions[i]]
        if kind in ("pattern.create", "pattern.move", "pattern.copy"):
            expected[("patterns", i, "points")] = positions[i]
        if kind in ("pattern.set", "pattern.create", "pattern.copy", "fabric.set"):
            material = kind == "fabric.set"
            for key in (("name", "color") if material else
                        ("name", "particleDistance", "layer", "fabric", "freeze", "lock", "strengthen",
                         "hide3D", "selected")):
                if key in op:
                    expected[("fabrics" if material else "patterns", op["fabric"] if material else i, key)] = op[key]
        elif kind == "pattern.sew":
            adds["seamCount"] += 1
        elif kind in ("fabric.import", "avatar.import"):
            adds["fabricCount" if kind == "fabric.import" else "avatarCount"] += 1
            if kind == "avatar.import" and "obj" in out:
                for key in ("patternCount", "seamCount", "fabricCount"):
                    expected[("scene", 0, key)] = counts[key]
                for j, pattern in enumerate(before["patterns"]):
                    for field in ("name", "points", "fabric"):
                        if field in pattern:
                            expected[("patterns", j, field)] = pattern[field]
                kept = not (Counter(before["avatars"]) - Counter(after["avatars"]))
                evidence.append({"field":"existingAvatars", "result":"passed" if kept else "failed"})
        elif kind in ("simulate", "uv.layout"):
            evidence.append({"field":kind, "operationIndex":op_index,
                             "result":out.get("verification", "unverified"), "state":out.get("state")})
        elif kind == "garment.import":
            expected[("scene", 0, "garmentAdded")] = True
        elif kind == "project.new":
            for key in ("patternCount", "seamCount", "avatarCount"):
                expected[("scene", 0, key)] = 0
        elif kind in ("project.open", "project.restore", "project.saveAs"):
            expected[("scene", 0, "workingPath")] = str(source or out["artifact"]["workingCopy"]).replace("\\", "/").casefold()
        elif kind not in ("pattern.move",):
            expected[("unobserved", len(expected), kind)] = True
    for field, amount in adds.items():
        expected[("scene", 0, field)] = counts[field] + amount
    observed = {**summary(after), "workingPath": (after.get("path") or "").replace("\\", "/").casefold(),
                "garmentAdded": len(after["patterns"]) > len(before["patterns"])}
    checks = evidence
    for (section, i, key), want in expected.items():
        items = after.get(section, [])
        obj = observed if section == "scene" else (items[i] if i < len(items) else {})
        actual = obj.get(key)
        state = compare(actual, want, key, 0.02)
        row = {"field": f"{section}[{i}].{key}", "result": state}
        if state == "failed":
            row.update(expected=want, actual=actual)
        checks.append(row)
    return {"verification": verdict([c["result"] for c in checks]), "checks": checks,
            "scope": "Final observable fields, counts and per-operation mesh evidence. Seam counts do not verify edge pairing."}


def diff(left, right, args):
    changes = []

    def change(path, a, b, match=None):
        tol = args.get("areaToleranceMm2", 0.1) if path.endswith(".areaMm2") else args.get("tolerance", 0.01)
        if path.split(".")[-1] in ("index", "fabric", "seams", "layer", "patternCount", "fabricCount",
                                    "seamCount", "avatarCount"):
            tol = 0
        if not same(a, b, tol):
            entry = {"field": path, "before": a, "after": b}
            if match:
                entry["matchedBy"] = match
            changes.append(entry)

    for key in ("patternCount", "fabricCount", "avatarCount", "avatars", "seamCount"):
        change(key, summary(left)[key], summary(right)[key])
    has_topology = bool(left.get("topology") and right.get("topology"))
    if has_topology:
        def spans(scene):
            return [[[s["pattern"], s["edge"], s["direction"], s["start"], s["end"]]
                     for s in pair.values()] for g in scene["topology"]["seams"] for pair in g["pairs"]]
        change("seamSpans", spans(left), spans(right))
        def paths(scene, i):
            from .edit_model import internal_path
            p = scene["topology"]["patterns"][i]
            return {"controls": [[pt["xy"] for pt in line["points"][1:-1]] for line in p["lines"]],
                    "internals": [[s["IsClosed"], internal_path(s), s.get("FoldData")] for s in p["internals"]]}
    for kind in ("patterns", "fabrics"):
        old, new = left[kind], right[kind]
        remaining = set(range(len(new)))
        matches = {}
        for field in ("uuid", "name"):
            for i, item in enumerate(old):
                if i in matches or not item.get(field):
                    continue
                hits = [j for j in remaining if new[j].get(field) == item[field]]
                if len(hits) == 1 and sum(x.get(field) == item[field] for x in old) == 1:
                    j = hits[0]
                    matches[i] = (j, field)
                    remaining.remove(j)
        for i, item in enumerate(old):
            path = f"{kind}[{i}]"
            if i not in matches:
                change(path, {"name": item.get("name")}, None)
                continue
            j, matched = matches[i]
            other = new[j]
            if kind == "patterns" and has_topology:
                x,y = paths(left,i), paths(right,j)
                for k in x:
                    change(f"{path}.{k}", x[k], y[k], matched)
            for key in sorted((item.keys() | other.keys()) - {"uuid", "ref", "refScope", "nativeId", "selected", "mesh"}):
                change(f"{path}.{key}", item.get(key), other.get(key), matched)
        for j in sorted(remaining):
            change(f"{kind}[{j}]", None, {"name": new[j].get("name")})
    rows, pagination = page(changes, args)
    return {"changes": rows, **pagination, "equal": not changes, "includesTopology": has_topology,
            "scope": "Observed 2D geometry, assignments, seam groups, avatar names and counts. "
                     "Excludes session identifiers, selection, mesh, paths, simulation and 3D pose."}


def diagnose(scene, topology, args):
    issues, gaps, pairs = [], [], set()
    tolerance = args.get("toleranceMm", 1)

    def report(code, severity="error", **data):
        issues.append({"code": code, "severity": severity, **data})

    for kind in ("patterns", "fabrics"):
        for field in ("name", "uuid"):
            for value, count in Counter(p.get(field) for p in scene[kind]).items():
                if value and count > 1:
                    report("ambiguous_selector", "warning", kind=kind, field=field, value=value, count=count)
    for p in scene["patterns"]:
        i, pts, edges = p["index"], p.get("points", []), p["edges"]
        if not 0 <= p.get("fabric", -1) < len(scene["fabrics"]):
            report("missing_fabric", pattern=i)
        if any(not 0 <= group < scene["seamCount"] for group in p.get("seams", [])):
            report("invalid_seam_reference", pattern=i)
        if (len(pts) < 3 or len(edges) != len(pts) or p.get("areaMm2", 0) <= 0 or
                [e["index"] for e in edges] != list(range(len(edges)))):
            report("invalid_outline", pattern=i)
            continue
        if len({tuple(pt) for pt in pts}) < len(pts):
            report("duplicate_corner", pattern=i)
        for n, edge in enumerate(edges):
            length = edge["mm"]
            if length <= 0 or not math.isfinite(length) or length + 0.02 < math.dist(pts[n], pts[(n+1) % len(pts)]):
                report("invalid_arc_length", pattern=i, edge=n)
            elif length < 0.5:
                report("short_edge", "warning", pattern=i, edge=n)
        if curved_outline(p) or len(pts) > 512:
            gaps.append({"pattern": i, "check": "selfIntersection", "reason": "curve or >512 corners"})
        else:
            lines = list(zip(pts, pts[1:] + pts[:1]))
            if any(intersects(a, b, *lines[j]) for k, (a, b) in enumerate(lines)
                   for j in range(k + 2, len(lines)) if k or j < len(lines)-1):
                report("self_intersection", pattern=i)
    if scene["seamCount"] and (not topology or not topology["fullEdgesResolved"]):
        gaps.append({"check": "seamPairs", "reason": "missing verified JSON or unresolved spans"})
    if topology:
        for g in topology["seams"]:
            for link in g["pairs"]:
                a, b = link["a"], link["b"]
                if None in (a["edge"], b["edge"]):
                    continue
                key = frozenset((s["pattern"], s["edge"]) for s in (a, b))
                if len(key) == 1 or key in pairs:
                    report("duplicate_or_self_seam", seam=g["index"])
                pairs.add(key)
                delta = round(abs(a["mm"] - b["mm"]), 4)
                if delta > tolerance:
                    report("seam_length_difference", "warning", seam=g["index"], deltaMm=delta)
    rows, pagination = page(issues, args)
    errors = sum(it["severity"] == "error" for it in issues)
    return {"issues": rows, **pagination, "errors": errors, "warnings": len(issues)-errors,
            "toleranceMm": tolerance, "gaps": gaps, "resolvedPairs": len(pairs),
            "verification": "failed" if errors else "partial" if gaps else "passed",
            "scope": "2D outline, references, fabric assignment and resolved full-edge seams only"}
