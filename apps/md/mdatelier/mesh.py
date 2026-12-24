"""Read MD's indexed OBJ stream. Only compare positions after checking vertex correspondence."""
import hashlib
import math
import re
import struct
from collections import defaultdict, Counter

from .policy import check


def index(s, count):
    n = int(s)
    i = n - 1 if n > 0 else count + n
    check(0 <= i < count, "Invalid OBJ face index")
    return i


class Mesh:
    def __init__(self, path, *, edges=False, correspondence=False):
        self.vertices = []
        self.groups = defaultdict(set)
        self.faces = self.corners = self.uv_corners = 0
        self.libraries = set()
        self.materials = set()
        self.uv_min = [math.inf, math.inf]
        self.uv_max = [-math.inf, -math.inf]
        self.tiles = set()
        topology, mapping = hashlib.sha256(), hashlib.sha256()
        vt = []
        group = ""
        with path.open(encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                row = line.split("#", 1)[0].split()
                if not row:
                    continue
                tag = row[0]
                if tag == "v":
                    xyz = tuple(map(float, row[1:4]))
                    check(len(xyz) == 3 and all(map(math.isfinite, xyz)), "Invalid OBJ position")
                    self.vertices.append(xyz)
                elif tag == "vt":
                    uv = tuple(map(float, row[1:3]))
                    check(len(uv) == 2 and all(map(math.isfinite, uv)), "Invalid OBJ UV")
                    vt.append(uv)
                elif tag in ("g", "o"):
                    group = " ".join(row[1:])
                    mapping.update(group.encode() + b'\0')
                elif tag == "mtllib":
                    self.libraries.add(" ".join(row[1:]))
                elif tag == "usemtl":
                    self.materials.add(" ".join(row[1:]))
                elif tag == "f":
                    ids, uvs = [], []
                    for part in row[1:]:
                        p = part.split("/")
                        ids.append(index(p[0], len(self.vertices)))
                        if len(p) > 1 and p[1]:
                            uv = vt[index(p[1], len(vt))]
                            uvs.append(uv)
                            for k in (0, 1):
                                self.uv_min[k] = min(self.uv_min[k], uv[k])
                                self.uv_max[k] = max(self.uv_max[k], uv[k])
                            if edges or correspondence:
                                mapping.update(struct.pack("<dd", *uv))
                    n = len(ids)
                    check(n >= 3 and len(set(ids)) == n, "Invalid OBJ face")
                    self.faces += 1
                    self.corners += n
                    self.uv_corners += len(uvs)
                    if correspondence and not edges:
                        self.groups.setdefault(group, None)
                    topology.update(struct.pack("<" + "I" * (n + 1), n, *ids))
                    if uvs:
                        self.tiles.add(tuple(math.floor(sum(x[k] for x in uvs)/len(uvs)) for k in (0, 1)))
                    if edges:
                        pairs = self.groups[group]
                        for a, b in zip(ids, ids[1:] + ids[:1]):
                            pairs.add((min(a,b) << 32) | max(a,b))
        check(self.vertices and self.faces, "No mesh in native OBJ")
        topology.update(struct.pack("<QQ", len(self.vertices), self.faces))
        self.signature = topology.hexdigest()
        self.mapping = mapping.hexdigest()
        self.uv_count = len(vt)

    def info(self):
        return {"vertexCount": len(self.vertices), "faceCount": self.faces,
                "topologySha256": self.signature, "correspondenceSha256": self.mapping}

    def uv(self):
        return {"count": self.uv_count, "complete": self.uv_corners == self.corners,
                "missingCorners": self.corners - self.uv_corners,
                "bounds": [self.uv_min, self.uv_max] if self.uv_corners else None,
                "faceCenterTiles": sorted(self.tiles)[:100],
                "insideUnitTile": self.uv_corners == self.corners and
                min(self.uv_min) >= -1e-5 and max(self.uv_max) <= 1.00001}


def stats(values):
    if not values:
        return {"count": 0}
    data = sorted(values)
    def q(fraction):
        i = (len(data) - 1) * fraction
        a, b = math.floor(i), math.ceil(i)
        return round(data[a] + (data[b] - data[a]) * (i - a), 6)
    return {"count": len(data), "min": q(0), "median": q(.5), "p90": q(.9),
            "p95": q(.95), "p99": q(.99), "max": q(1)}


def compare_meshes(before, after, patterns, stretch_limit=1.2):
    same = before.signature == after.signature
    result = {"before": before.info(), "after": after.info(), "topologyMatches": same,
              "comparable": False, "patterns": [], "displacementMm": None}
    if not same:
        return {**result, "state": "topology_changed"}
    if before.mapping != after.mapping or before.uv_corners != before.corners or after.uv_corners != after.corners:
        return {**result, "state": "correspondence_unverified"}
    distance = [math.dist(a, b) for a, b in zip(before.vertices, after.vertices)]
    summary = stats(distance)
    result.update(comparable=True, displacementMm=summary,
                  state="changed" if summary["max"] > 0.00001 else "stationary")
    # Match only unambiguous group names, never infer identity by ordinal.
    norm = lambda v: re.sub(r"\s+", "_", v.strip())
    labels = [norm(p["name"]) for p in patterns]
    unique = Counter(labels)
    names = Counter(norm(v) for v in before.groups)
    matches = set()
    for group, edges in before.groups.items():
        label = norm(group)
        matched = bool(label and unique[label] == 1 and names[label] == 1)
        if matched:
            matches.add(labels.index(label))
        vertices, ratios = set(), []
        worst = None
        for edge in edges:
            a, b = edge >> 32, edge & 0xffffffff
            vertices.update((a, b))
            initial = math.dist(before.vertices[a], before.vertices[b])
            if initial > 1e-8:
                length = math.dist(after.vertices[a], after.vertices[b])
                ratio = length / initial
                ratios.append(ratio)
                if ratio > stretch_limit and (worst is None or ratio > worst["ratio"]):
                    worst = {"objVertexIndices": [a + 1, b + 1], "beforeMm": initial,
                             "afterMm": length, "ratio": ratio}
        result["patterns"].append({
            "group": group, "pattern": labels.index(label) if matched else None,
            "displacementMm": stats([distance[v] for v in vertices]),
            "stretch": {"ratio": stats(ratios), "limit": stretch_limit,
                        "aboveLimit": sum(r > stretch_limit for r in ratios), "worstAboveLimit": worst,
                        "skippedZeroLength": len(edges) - len(ratios)}})
    result["unmatchedPatterns"] = [i for i in range(len(patterns)) if i not in matches]
    result["allGroupsResolved"] = bool(patterns) and len(matches) == len(patterns) == len(before.groups)
    return result
