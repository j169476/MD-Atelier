"""Read point caches without trusting the file to allocate storage or choose any paths."""
import bisect
import math
import os
from pathlib import Path
import struct

from .obj import transform
from .policy import check, numeric

FPS = 30
MAX_FRAMES = 100000
MAX_POINTS = 4000000


def blender_path():
    # Only a local installation or an operator-configured executable. No client-supplied executable.
    configured = os.environ.get("MD_ATELIER_BLENDER")
    if configured:
        path = Path(configured)
        return path if path.is_absolute() and path.is_file() and path.name.lower() == "blender.exe" else None
    base = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Blender Foundation"
    return next(iter(sorted(base.glob("Blender */blender.exe"), reverse=True)), None)


def cache_info(path, fps=None):
    kind = path.suffix.lower()[1:]
    check(kind in ("mdd", "pc2"), "Expected an MDD or PC2 cache")
    size = path.stat().st_size
    with path.open("rb") as f:
        if kind == "mdd":
            check(size >= 8 and fps is None, "MDD requires embedded timestamps. fps is for PC2.")
            frames, points = struct.unpack(">ii", f.read(8))
            offset = 8 + frames * 4
        else:
            check(size >= 32 and numeric(fps, 1, 240), "PC2 requires source fps (1..240)")
            magic, version, points, start, step, frames = struct.unpack("<12siiffi", f.read(32))
            check(magic == b"POINTCACHE2\0" and version == 1 and math.isfinite(start) and
                  math.isfinite(step) and step > 0, "Invalid PC2 header")
            offset = 32
        check(2 <= frames <= MAX_FRAMES and 3 <= points <= MAX_POINTS, "Invalid cache dimensions")
        check(size == offset + 12 * points * frames, "Truncated or oversized point cache")
        times = (struct.unpack(">" + str(frames) + "f", f.read(frames * 4)) if kind == "mdd" else
                 [(start + i * step) / fps for i in range(frames)])
    check(all(math.isfinite(t) for t in times) and all(b > a for a, b in zip(times, times[1:])),
          "Cache times must be finite and strictly increasing")
    duration = times[-1] - times[0]
    check(.5 / FPS <= duration <= (MAX_FRAMES - 1) / FPS, "Cache duration outside supported range")
    return {"format": kind, "points": points, "samples": frames, "startSeconds": times[0],
            "durationSeconds": duration, "fps": FPS, "lastFrame": round(duration * FPS),
            "offset": offset, "times": [t - times[0] for t in times]}


def spec(args):
    t = transform(args, True)
    shift = args.get("translationMm", [0, 0, 0])
    check(isinstance(shift, list) and len(shift) == 3 and all(numeric(v, -100000, 100000) for v in shift),
          "Expected translationMm in mm")
    return {"axes": t["axes"], "scale": t["scale"], "translationMm": shift}


def convert(pt, params):
    return tuple(pt["XYZ".index(a[-1])] * params["scale"] * (-1 if a.startswith("-") else 1) + shift
                 for a, shift in zip(params["axes"], params["translationMm"]))


def sample(path, meta, frame, params):
    times = meta["times"]
    t = min(frame / FPS, times[-1])
    i = min(len(times) - 2, bisect.bisect_right(times, t) - 1)
    alpha = (t - times[i]) / (times[i + 1] - times[i])
    stride = meta["points"] * 12
    with path.open("rb") as f:
        f.seek(meta["offset"] + i * stride)
        fmt = ">fff" if meta["format"] == "mdd" else "<fff"
        a, b = struct.iter_unpack(fmt, f.read(stride)), struct.iter_unpack(fmt, f.read(stride))
        return [convert([x + (y - x) * alpha for x, y in zip(p, q)], params) for p, q in zip(a, b)]


def max_error(actual, expected):
    check(len(actual) == len(expected) and actual, "Point count mismatch")
    worst = 0.0
    for x, y in zip(actual, expected):
        d = math.dist(x, y)
        check(math.isfinite(d), "Non-finite cache coordinates")
        worst = max(worst, d)
    check(worst <= .05, f"Point order, pose or units differ. Maximum error {worst:.6f} mm")
    return round(worst, 6)


def avatar_meshes(path):
    """MD 2025.1 writes one contiguous vertex and face block per OBJ collision avatar."""
    blocks = []
    count = 0
    with path.open(encoding="utf-8-sig", errors="replace") as stream:
        for line in stream:
            if line.startswith("v "):
                if not blocks or blocks[-1]["faces"]:
                    blocks.append({"base": count, "points": [], "faces": []})
                p = tuple(map(float, line.split()[1:4]))
                check(len(p) == 3 and all(map(math.isfinite, p)), "Invalid avatar position")
                blocks[-1]["points"].append(p)
                count += 1
            elif line.startswith("f "):
                check(blocks, "Faces precede vertices")
                mesh = blocks[-1]
                face = [int(v.split("/")[0]) - 1 - mesh["base"] for v in line.split()[1:]]
                check(len(face) >= 3 and min(face) >= 0 and max(face) < len(mesh["points"]),
                      "Cannot separate avatar geometry")
                mesh["faces"].append(face)
    check(blocks and all(m["faces"] for m in blocks), "No avatar geometry found")
    return blocks
