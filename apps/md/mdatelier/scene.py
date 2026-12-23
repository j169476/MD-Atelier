"""Live snapshot identity, selectors and bounded views. No MD imports or writes."""
import hashlib
import json
from collections import Counter


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()[:24]


def identify(scene, session, project_id, serial):
    scene["projectId"] = project_id
    revision = fingerprint([session, serial, scene])
    for kind in ("patterns", "fabrics"):
        counts = Counter(item.get("uuid") for item in scene[kind])
        for i, item in enumerate(scene[kind]):
            item["index"] = i
            uid = item.get("uuid")
            # Raw indices (and names) are never durable IDs. If no unique native
            # identity exists, make this handle usable only on this revision.
            unique = uid and counts[uid] == 1
            key = ["uuid", uid, item.get("nativeId")] if unique else [revision, i]
            item["ref"] = kind[0] + "_" + fingerprint([session, project_id, key])
            item["refScope"] = "nativeUUID" if unique else "revision"
    return revision


def resolve(objects, selector, label="pattern"):
    if type(selector) is int:
        if 0 <= selector < len(objects):
            return selector
        raise ValueError(f"{label} index out of range")
    if isinstance(selector, str):
        selector = {"ref": selector}
    if not isinstance(selector, dict) or len(selector) != 1:
        raise ValueError(f"Specify exactly one selector for {label}")
    key, value = next(iter(selector.items()))
    if key == "index" and type(value) is int:
        return resolve(objects, value, label)
    if not ((key in ("name", "uuid", "ref") and isinstance(value, str) and value.strip()) or
            (key == "nativeId" and type(value) is int)):
        raise ValueError(f"Invalid {label} selector")
    hits = [i for i, item in enumerate(objects) if item.get(key) == value]
    if not hits:
        raise ValueError(f"Unknown or stale {label} {key}. Inspect again.")
    if len(hits) != 1:
        raise ValueError(f"Ambiguous {label} {key}. Use a unique ref or index.")
    return hits[0]


def summary(s):
    selected = [p["index"] for p in s["patterns"] if p.get("selected") is True]
    return {"project": s["project"], "projectId": s["projectId"], "unsaved": s["unsaved"],
            "patternCount": len(s["patterns"]), "fabricCount": len(s["fabrics"]),
            "pinCount": s.get("pinCount"), "gradingGroups": s.get("gradingGroups"),
            "avatars": s["avatars"], "avatarCount": s.get("avatarCount") if s.get("avatarCount") is not None
            else len(s["avatars"]), "selected": selected, "seamCount": s["seamCount"]}


def page(items, args):
    offset = args.get("offset", 0)
    subset = items[offset:offset + args.get("limit", 40)]
    end = offset + len(subset)
    return subset, {"total": len(items), "offset": offset, "nextOffset": end if end < len(items) else None}


def inspect(scene, args, arrangements):
    section = args.get("section", "scene")
    result = {"path": scene.get("path"), "source": "live", "simulation": scene.get("simulation")}
    if section == "simulation":
        return result
    if section == "arrangements":
        items = [{"index": int(a.get("ArrangementIndex", i)), "info": a} for i, a in enumerate(arrangements())]
        # Keep v0.1's complete arrangement list for callers with no paging options.
        if "offset" not in args and "limit" not in args:
            return {**result, "arrangements": items, "total": len(items), "nextOffset": None}
        key = "arrangements"
    elif section == "seams":
        key = "seamGroups"
        items = [{**g, "patterns": [p["index"] for p in scene["patterns"] if g["index"] in p.get("seams", [])]}
                 for g in scene.get("seamGroups", [])]
    elif section == "avatars":
        key = "avatarObjects"
        items = [{"index": i, "name": name or None} for i, name in enumerate(scene["avatars"])]
    elif section == "fabrics":
        key = "fabrics"
        items = scene[key]
        if "fabric" in args:
            items = [items[resolve(items, args["fabric"], "fabric")]]
        items = [{**f, "patterns": [p["index"] for p in scene["patterns"] if p.get("fabric") == f["index"]]}
                 for f in items]
    else:
        if section not in ("scene", "geometry", "selection"):
            raise ValueError("Unknown inspection section")
        key = "patterns"
        items = scene[key]
        if "pattern" in args:
            items = [items[resolve(items, args["pattern"])]]
        if "fabric" in args:
            fabric = resolve(scene["fabrics"], args["fabric"], "fabric")
            items = [p for p in items if p["fabric"] == fabric]
        if section == "selection" or args.get("selectedOnly"):
            items = [p for p in items if p.get("selected")]
        result["fabrics"] = scene["fabrics"]
    if args.get("query"):
        query = args["query"].casefold()
        items = [p for p in items if query in (p.get("name") or p.get("info", {}).get("ArrangementName") or "").casefold()]
    items, pagination = page(items, args)
    if key == "patterns":
        pieces = []
        for p in items:
            piece = {k: v for k, v in p.items() if k not in ("points", "edges", "arrangement")}
            piece["edgeCount"] = len(p["edges"])
            piece["unavailable"] = [k for k, v in piece.items() if v is None]
            if section == "geometry":
                piece.update(p)
                n = len(p.get("points", []))
                piece["vertices"] = [{"index": i, "xy": xy} for i, xy in enumerate(p.get("points", []))]
                if n and n == len(p["edges"]):
                    piece["edges"] = [{**e, "from": e["index"], "to": (e["index"] + 1) % n} for e in p["edges"]]
            pieces.append(piece)
        items = pieces
    return {**result, key: items, **pagination}
