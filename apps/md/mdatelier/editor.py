"""Plan a bounded, explicit v0.3 edit. No native calls in this module."""

from copy import deepcopy
from collections import Counter
import math
from .edit_model import (
    check,
    model,
    coordinates,
    locate,
    normalize,
    modify_internal,
    modify_outline,
    pair_indices,
    points_of,
    transformed,
    transform_fn,
    validate_piece,
    token,
)
from .scene import fingerprint


def signature(top):
    return fingerprint([top["patterns"], top["seams"]])


def group_key(sides):
    return frozenset((i, edge) for i, edge, forward in sides)


def modify_seam(pieces, groups, op, detach):
    kind = op["op"]
    if kind == "seam.add":
        group = {
            "id": token(),
            "original": None,
            "blocked": False,
            "sides": [[None, None, True], [None, None, False]],
        }
        groups.append(group)
    else:
        index = locate(groups, op["seam"], "seam")
        group = groups[index]
        if group["original"] is not None and not group.get("changed"):
            check(not group["blocked"], "Turned or custom fold seam cannot be recreated")
            detach.append([side[0] for side in group["sides"]])
        if kind == "seam.remove":
            del groups[index]
            return
        if kind == "seam.set":
            check(len(op) > 2, "No seam changes")
    group["changed"] = True
    for n, key in enumerate(("a", "b")):
        side = group["sides"][n]
        if kind == "seam.reverse":
            if op["side"] in (key, "both"):
                side[2] = not side[2]
            continue
        field, direction = "edge" + key.upper(), "forward" + key.upper()
        if key in op and side[0] != op[key]:
            check(field in op, "Specify new edge when changing piece")
            side[0] = op[key]
        check(side[0] in pieces, "Deleted pattern in seam")
        if field in op:
            edges = pieces[side[0]]["edges"]
            side[1] = edges[locate(edges, op[field], "edge")]["id"]
        if direction in op:
            side[2] = op[direction]


def shape_summary(piece):
    if piece is None:
        return None
    pts = coordinates(piece)
    box = [round(max(values) - min(values), 4) for values in zip(*(p[:2] for p in pts))]
    length = sum(math.dist(a[:2], b[:2]) for a, b in zip(pts, pts[1:] + pts[:1]))
    return {
        "name": piece["name"],
        "corners": len(piece["edges"]),
        "controls": len(pts) - len(piece["edges"]),
        "internals": len(piece["internals"]),
        "controlBoundsMm": box,
        "controlPerimeterMm": round(length, 4),
    }


def preview(pieces, focus):
    return [
        {
            "index": i,
            "name": p["name"],
            "points": coordinates(p),
            "internals": [{"points": x["points"], "closed": x["closed"]} for x in p["internals"]],
        }
        for i, p in pieces.items()
        if i in focus
    ]


def design(scene, top, catalog, args):
    ops = normalize(catalog, args["operations"], scene)
    pieces, groups = model(top)
    original, original_groups = deepcopy(pieces), deepcopy(groups)
    created, removed, rebuild, changed, detach, moves = set(), set(), set(), set(), [], {}
    for step, op in enumerate(ops):
        kind = op["op"]
        if kind in ("pattern.transform", "internal.transform"):
            check(
                op.get("dx")
                or op.get("dy")
                or op.get("degrees", 0) % 360
                or op.get("mirror")
                or op.get("scaleX", 1) != 1
                or op.get("scaleY", 1) != 1,
                "Empty transform",
            )
        i = op.get("pattern")
        if i is not None:
            check(i in pieces, f"Pattern removed earlier at edit {step}")
        if kind.startswith("seam."):
            if kind != "seam.add":
                old = groups[locate(groups, op["seam"], "seam")]
                changed.update(v[0] for v in old["sides"])
            modify_seam(pieces, groups, op, detach)
        elif kind == "pattern.remove":
            incident = [g for g in groups if any(side[0] == i for side in g["sides"])]
            check(not incident or op.get("dropSeams"), "Remove attached seams first or specify dropSeams")
            for g in incident:
                groups.remove(g)
            removed.add(i)
            del pieces[i]
        elif kind in ("pattern.transform", "pattern.duplicate"):
            if kind == "pattern.duplicate":
                j = len(original) + len(created)
                check(not pieces[i]["blocked"], "Special piece cannot be duplicated faithfully")
                pieces[j] = {**deepcopy(pieces[i]), "name": op["name"]}
                created.add(j)
                targets = [j]
            else:
                targets = op["patterns"]
            check(all(k in pieces for k in targets), "Transform refers to deleted pattern")
            pts = [v["xy"] for j in targets for v in points_of(pieces[j])]
            fn = transform_fn(op, pts)
            translation = not any(f in op for f in ("mirror", "degrees", "scaleX", "scaleY"))
            for j in targets:
                transformed(pieces[j], fn, op.get("mirror"), groups, j)
                if j in created:
                    continue
                if translation:
                    offset = moves.setdefault(j, [0, 0])
                    offset[0] += op.get("dx", 0)
                    offset[1] += op.get("dy", 0)
                else:
                    rebuild.add(j)
                changed.add(j)
        elif kind.startswith("internal."):
            modify_internal(pieces[i], op)
            changed.add(i)
            if kind not in ("internal.create", "internal.copy"):
                rebuild.add(i)
        else:
            modify_outline(pieces[i], op)
            changed.add(i)
            rebuild.add(i)
        if kind.startswith("seam.") and kind != "seam.remove":
            for g in groups:
                if g.get("changed"):
                    changed.update(s[0] for s in g["sides"])
    check(pieces, "Cannot remove the last piece here. Use project.new for an empty scene.")
    # Removing one endpoint drops that seam in MD. Minimize the number of replacements.
    for endpoints in detach:
        if not (set(endpoints) & (rebuild | removed)):
            choices = [j for j in endpoints if not original[j]["blocked"]]
            check(choices, "No safe endpoint for detaching this seam")
            rebuild.add(min(choices, key=lambda j: (len(original[j]["internals"]), j)))
    rebuild -= removed
    drop = rebuild | removed
    for i in drop:
        check(not original[i]["blocked"], f"Cannot replace pattern {i}: {original[i]['blocked']}")
    if drop:
        check(
            not scene.get("pinCount") and not scene.get("gradingGroups"),
            "Pinned or graded projects require native editing",
        )
    for g in original_groups:
        if any(side[0] in drop for side in g["sides"]):
            check(not g["blocked"], "Cannot retain turned seam or custom seam fold")
    seen = set()
    for group in groups:
        sides = pair_indices(pieces, group)
        pair = group_key(sides)
        check(len(pair) == 2 and pair not in seen, "Repeated seam pair or self seam")
        check(all(type(f) is bool for i, e, f in sides), "Unknown native seam direction")
        seen.add(pair)
        group["write"] = (
            group["original"] is None or group.get("changed", False) or any(i in rebuild for i, e, f in sides)
        )
    focus = changed | drop | created
    curve = False
    for i in focus - removed:
        curve = validate_piece(pieces[i]) or curve

        def winding(p):
            pts = coordinates(p)
            return sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(pts, pts[1:] + pts[:1]))

        check(
            winding(pieces[i]) * winding(original[pieces[i]["origin"]]) > 0,
            "Edit would reverse the face. Use a mirror transform instead.",
        )
    check(
        sum(
            len(coordinates(pieces[i])) + sum(len(v["points"]) for v in pieces[i]["internals"])
            for i in focus - removed
        )
        <= 2048,
        "Edit exceeds 2048 points",
    )
    check(sum(bool(g["write"]) for g in groups) <= 256, "Too many seams to recreate")
    retained = sorted(set(original) - drop)
    build = sorted(rebuild | created)
    order = retained + build
    mapping = {old: new for new, old in enumerate(order)}
    keep_moves = {k: moves[k] for k in retained if k in moves}
    pairs = [pair_indices(pieces, g) for g in groups]
    warnings = []
    if drop:
        warnings.append(
            "Replaced pieces get new native IDs. Re-simulate in the work copy. 3D drape, UVs, "
            "unreadable switches, trims and unexposed properties cannot be guaranteed."
        )
    if curve:
        warnings.append(
            "Curve previews and containment checks use control polygons. Check actual curves in MD."
        )
    if any(g["write"] for g in groups):
        warnings.append("MD assigns new names and indices to rebuilt seams. Check the returned side mapping.")
    if removed:
        warnings.append("Deletes the listed pieces and any explicitly dropped seams in the working copy.")
    result = {
        "operations": ops,
        "strategy": "rebuild" if drop else "native",
        "rebuild": sorted(rebuild),
        "remove": sorted(removed),
        "create": sorted(created),
        "indexMap": mapping,
        "warnings": warnings,
        "topologyExportId": top["exportId"],
        "changes": [
            {"pattern": i, "before": shape_summary(original.get(i)), "after": shape_summary(pieces.get(i))}
            for i in sorted(focus)
        ],
        "seamsBefore": [pair_indices(original, g) for g in original_groups],
        "seamsAfter": pairs,
        "seamsToWrite": sum(bool(g["write"]) for g in groups),
        "preview": {"before": preview(original, focus), "after": preview(pieces, focus)},
    }
    work = {
        "pieces": pieces,
        "groups": groups,
        "signature": signature(top),
        "build": build,
        "drop": sorted(drop),
        "retained": retained,
        "mapping": mapping,
        "moves": keep_moves,
        "counts": {i: len(p["internals"]) for i, p in original.items()},
        "focus": sorted(focus),
    }
    return result, work


def native_steps(work, scene):
    """Emit only fixed internal commands. All original indices remain stable until descending deletion."""
    pieces, mapping = work["pieces"], work["mapping"]
    for i, (dx, dy) in work["moves"].items():
        yield {"op": "pattern.move", "pattern": i, "dx": dx, "dy": dy}
    for i in work["retained"]:
        for line in pieces[i]["internals"][work["counts"][i] :]:
            yield {"op": "pattern.internal", "pattern": i, "points": line["points"], "closed": line["closed"]}
    for j, i in enumerate(work["build"]):
        piece = pieces[i]
        src = scene["patterns"][piece["origin"]]
        index = len(scene["patterns"]) + j
        yield {
            "op": "pattern.create",
            "name": piece["name"],
            "points": coordinates(piece),
            "fabric": src["fabric"],
            "layer": src["layer"],
            "particleDistance": src["particleDistance"],
        }
        yield {"op": "edit.properties", "pattern": index, "origin": piece["origin"]}
        for line in piece["internals"]:
            yield {
                "op": "pattern.internal",
                "pattern": index,
                "points": line["points"],
                "closed": line["closed"],
            }
    for i in reversed(work["drop"]):
        yield {"op": "edit.delete", "pattern": i}
    for g in work["groups"]:
        if g["write"]:
            (a, x, da), (b, y, db) = pair_indices(pieces, g)
            yield {
                "op": "pattern.sew",
                "a": mapping[a],
                "edgeA": x,
                "b": mapping[b],
                "edgeB": y,
                "forwardA": da,
                "forwardB": db,
            }


def check_staged(work, before, staged):
    """Inspect newly created corners before any existing piece is removed."""
    from .checks import same

    n = len(before["patterns"])
    check(len(staged["patterns"]) == n + len(work["build"]), "Unexpected staged piece count")
    for i, prior in enumerate(before["patterns"]):
        check(staged["patterns"][i].get("uuid") == prior.get("uuid"), "Original piece changed during staging")
    for j, key in enumerate(work["build"]):
        want, actual = work["pieces"][key], staged["patterns"][n + j]
        corners = [edge["start"]["xy"] for edge in want["edges"]]
        check(
            actual["name"] == want["name"] and same(corners, actual["points"], 0.025),
            "MD rejected or changed the staged outline",
        )
        check(actual["fabric"] == before["patterns"][want["origin"]]["fabric"], "Staged fabric mismatch")


def inspect_result(work, before, after, live):
    from .checks import same

    expected, mapping = work["pieces"], work["mapping"]
    pieces, groups = model(live)
    problems, sizes, partial = [], [], []
    check(len(pieces) == len(expected), "Edited piece count mismatch")
    for old, new in mapping.items():
        want, got = expected[old], pieces[new]
        prior, actual = before["patterns"][want["origin"]], after["patterns"][new]
        if old in work["retained"] and prior.get("uuid") != actual.get("uuid"):
            problems.append(f"Untouched identity changed at {old}")
        if want["name"] != got["name"] or not same(coordinates(want), coordinates(got), 0.025):
            problems.append(f"Outline or name mismatch at {old}")

        def lines(p):
            return [[line["closed"], line["points"]] for line in p["internals"]]

        if not same(lines(want), lines(got), 0.025):
            problems.append(f"Internal geometry mismatch at {old}")
        for key in (
            "fabric",
            "particleDistance",
            "layer",
            "grainDegrees",
            "collisionMm",
            "shrinkage",
            "solidify",
            "category",
            "classification",
        ):
            if not same(prior.get(key), actual.get(key), 0.01):
                problems.append(f"Pattern {old} differs in {key}")
        if (prior.get("mesh") or {}).get("Mesh Type") != (actual.get("mesh") or {}).get("Mesh Type"):
            problems.append(f"Mesh type changed at {old}")
        if prior.get("solidify") and not same(
            prior.get("solidifyStrength"), actual.get("solidifyStrength"), 0.01
        ):
            problems.append(f"Solidify strength changed at {old}")
        if prior.get("arrangement") != actual.get("arrangement"):
            partial.append(f"Arrangement changed on {old}")
        if old in work["focus"]:
            sizes.append(
                {
                    "pattern": new,
                    "areaMm2": actual["areaMm2"],
                    "bounds": actual.get("bounds"),
                    "ref": actual["ref"],
                    "lengthsMm": [e["mm"] for e in actual["edges"]],
                }
            )
    if before["avatars"] != after["avatars"] or before["fabrics"] != after["fabrics"]:

        def materials(sc):
            return [{k: v for k, v in f.items() if k not in ("ref", "refScope")} for f in sc["fabrics"]]

        if before["avatars"] != after["avatars"] or materials(before) != materials(after):
            problems.append("Avatar or fabric list changed")
    actual_pairs = [pair_indices(pieces, g) for g in groups]
    expected_pairs = [[(mapping[i], e, f) for i, e, f in pair_indices(expected, g)] for g in work["groups"]]
    # Native group indices can change. Require both endpoints and both stored directions.
    key = lambda pair: tuple(sorted(pair))
    if Counter(map(key, expected_pairs)) != Counter(map(key, actual_pairs)):
        problems.append(f"Seam mismatch: expected {expected_pairs[:5]}, observed {actual_pairs[:5]}")
    check(not problems, "Post-edit validation failed. " + " | ".join(problems[:8]))
    return {
        "verification": "partial" if partial else "passed",
        "warnings": partial,
        "scope": "2D outline, curve points, internals, oriented edge pairs, retained UUIDs and observed fields",
        "measurements": sizes,
        "seamPairs": actual_pairs,
        "indexMap": mapping,
    }
