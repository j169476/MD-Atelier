"""Frame-by-frame, cancellable MD recording with a frozen material and UV reference."""
from array import array
import hashlib
import json
from pathlib import Path
import shutil
import struct
import sys
from tempfile import TemporaryDirectory
import uuid
import zipfile

from .host import publish
from .materials import audit_obj
from .mesh import Mesh
from .motion import run_blender
from .pointcache import FPS
from .policy import check, valid_id
from .storage import record, digest


def positions(vertices):
    values = array("f", (v for xyz in vertices for v in xyz))
    if sys.byteorder == "little":
        values.byteswap()
    return values.tobytes()


def directory(store, key):
    check(valid_id(key), "Expected recording ID")
    root = store.runtime / "recordings" / key
    check(root.resolve() == root.absolute(), "Invalid recording directory")
    return root


def read_state(store, key):
    file = directory(store, key) / "status.json"
    check(file.is_file(), "No such recording")
    data = json.loads(file.read_text(encoding="utf8"))
    check(data["recordingId"] == key, "Wrong recording ID")
    if data["state"] in ("preroll", "recording"):
        data.update(state="interrupted", verification="failed",
                    issue="The original MD session is no longer recording. Inspect the checkpoint.")
    return data


def guard(scene):
    return (scene.get("path"), scene["avatars"], scene["seamCount"],
            [(p.get("name"), p.get("points"), p.get("fabric"), p.get("particleDistance")) for p in scene["patterns"]],
            [(f.get("name"), f.get("color")) for f in scene["fabrics"]])


class Recording:
    def __init__(self, native, store, args, clip, checkpoint, revision, project_id):
        key = uuid.uuid4().hex
        self.root = directory(store, key)
        self.bundle = self.root / "base"
        self.bundle.mkdir(parents=True)
        self.raw = self.root / "positions.bin"
        self.digest = hashlib.sha256()
        self.native = native
        self.first, self.last = clip
        self.at = self.first - args.get("preRoll", 0)
        self.args = {"format": "obj", "includeGarment": True, "singleObject": False, "thin": True,
                     "includeHidden": True, "includeAvatar": False, "scale": 1.0,
                     **{k: args[k] for k in ("unifiedUV", "textureSize", "maps") if k in args}}
        self.state = {
            "recordingId": key, "projectId": project_id, "sourceRevision": revision,
            "state": "preroll" if self.at < self.first else "recording",
            "checkpointId": checkpoint["id"], "fps": args.get("outputFps", FPS), "simulation": clip,
            "preRoll": self.first - self.at, "preRollCompleted": 0, "currentFrame": self.at,
            "totalFrames": self.last - self.first + 1, "capturedFrames": 0, "nativeAdvances": 0,
            "lastCapturedFrame": None, "verification": "partial", "progress": 0.0}
        self.reference = None
        self.initial = None
        self.native.seek(self.at)
        scene = native.snapshot()
        self.initial = guard(scene)
        self.playback = [scene["simulation"][k] for k in ("playbackStart", "playbackEnd")]
        publish(self.root / "status.json", self.state)

    def step(self):
        scene = self.native.snapshot()
        sim = scene["simulation"]
        check(guard(scene) == self.initial and sim["animationFrame"] == self.at and
              self.playback == [sim["playbackStart"], sim["playbackEnd"]],
              "Scene, range or playhead changed while recording")
        if self.at < self.first or self.state["capturedFrames"]:
            self.native.record_step(self.at)
            self.at += 1
            self.state["currentFrame"] = self.at
            self.state["nativeAdvances"] += 1
            if self.at <= self.first:
                self.state["preRollCompleted"] += 1
        if self.at >= self.first:
            self.state["state"] = "recording"
            self.capture()
        self.state["progress"] = round((self.state["capturedFrames"] + self.state["preRollCompleted"]) /
                                       (self.state["totalFrames"] + self.state["preRoll"]), 6)
        publish(self.root / "status.json", self.state)
        return self.at == self.last

    def capture(self):
        if self.reference is None:
            path = self.bundle / "garment.obj"
            self.native.export(path, self.args)
            meta = audit_obj(path, self.args)
            mesh = Mesh(path, correspondence=True)
            check(mesh.uv()["complete"], "Dynamic garment requires UVs on every face corner")
            size = len(mesh.vertices) * self.state["totalFrames"] * 12
            check(shutil.disk_usage(self.root).free >= size, "Insufficient space for captured positions")
            self.state["positionBytes"] = size
            self.reference = mesh.info()
            self.state.update(mesh=self.reference, groups=list(mesh.groups), materials=meta["materials"],
                              objVerification=meta["verification"], issues=meta["issues"], warnings=meta["warnings"])
            publish(self.root / "materials.json", meta)
            self.state["files"] = {p.relative_to(self.bundle).as_posix(): digest(p) for p in
                                   self.bundle.rglob("*") if p.is_file() and p.resolve().is_relative_to(self.bundle)}
            self.state["materialSha256"] = digest(self.root / "materials.json")
        else:
            with TemporaryDirectory(dir=self.root) as tmp:
                path = Path(tmp) / "garment.obj"
                options = {k: v for k, v in self.args.items() if k not in ("maps", "textureSize")}
                self.native.export(path, {**options, "createUnifiedTexture": False})
                mesh = Mesh(path, correspondence=True)
                check(mesh.uv()["complete"] and mesh.info() == self.reference,
                      "Topology, vertex order evidence, piece groups or UVs changed at frame " + str(self.at))
        raw = positions(mesh.vertices)
        with self.raw.open("ab") as out:
            check(out.tell() == self.state["capturedFrames"] * len(raw), "Unexpected recording file size")
            check(out.write(raw) == len(raw), "Incomplete frame write")
        self.digest.update(raw)
        self.state.update(capturedFrames=self.state["capturedFrames"] + 1, lastCapturedFrame=self.at,
                          positionSha256=self.digest.hexdigest())

    def finish(self, status, issue=None):
        # RunAnimationRecording advances once. Calling SetAnimationRecording(False)
        # here unexpectedly starts free-running playback in MD 2025.1.107.
        self.state["state"] = status
        if issue:
            self.state["issue"] = str(issue)[:700]
        if status == "completed":
            self.state["verification"] = self.state["objVerification"]
        elif status == "failed":
            self.state["verification"] = "failed"
        publish(self.root / "status.json", self.state)


def export_motion(store, args, revision):
    key = args["recordingId"]
    status = read_state(store, key)
    partial = status["state"] == "cancelled" and args.get("allowPartial") is True
    check(status["state"] == "completed" or partial,
          "Use a completed recording or explicitly allowPartial for a cancelled take")
    frames = status["capturedFrames"]
    check(frames >= 2, "At least two captured frames required for dynamic export")
    root = directory(store, key)
    raw = root / "positions.bin"
    n = status["mesh"]["vertexCount"]
    fps = status["fps"]
    check(raw.stat().st_size == frames * n * 12 and digest(raw) == status["positionSha256"],
          "Recording is incomplete or has changed")
    check(digest(root / "materials.json") == status["materialSha256"], "Material evidence changed")
    obj = json.loads((root / "materials.json").read_text(encoding="utf8"))
    uid = uuid.uuid4().hex
    out = store.runtime / "exports" / uid
    out.mkdir(parents=True)
    for name, sha in status["files"].items():
        path = root / "base" / name
        dst = out / name
        check(path.resolve().is_relative_to(root / "base") and dst.resolve().is_relative_to(out),
              "Unsafe recording path")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dst)
        check(digest(dst) == sha, "Recorded asset changed")
    mdd = out / "garment.mdd"
    with mdd.open("xb") as f, raw.open("rb") as stream:
        f.write(struct.pack(">ii", frames, n))
        f.write(struct.pack(">" + str(frames) + "f", *(i / fps for i in range(frames))))
        shutil.copyfileobj(stream, f)
    motion = {"recordingId": key, "frames": frames, "fps": fps, "firstFrame": status["simulation"][0],
              "lastFrame": status["lastCapturedFrame"], "preRoll": status["preRoll"],
              "sourceRevision": status["sourceRevision"], "partial": partial,
              "mesh": status["mesh"], "groups": status["groups"], "materials": status["materials"],
              "coordinates": "OBJ + MDD in mm, Y up. Relative MDD timestamps from 0. OBJ vertex order.",
              "positionSha256": status["positionSha256"], "maps": obj["maps"],
              "verification": "partial" if partial else status["verification"], "issues": obj["issues"],
              "warnings": obj["warnings"], "base": "garment.obj", "cache": "garment.mdd"}
    publish(out / "motion.json", motion)
    if args.get("makeBlend"):
        run_blender(store, out, "build-blend.py")
        blender = json.loads((out / "blender.json").read_text(encoding="utf8"))
        check((out / "garment.blend").is_file() and blender["verified"], "Blender verification failed")
        motion["blender"] = blender
        publish(out / "motion.json", motion)
    archive = out / "garment-animation.zip"
    files = sorted(p for p in out.rglob("*") if p.is_file())
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        for file in files:
            z.write(file, file.relative_to(out).as_posix())
    artifact = {**record(archive), "id": uid, "format": "animation", "sourceRevision": revision,
                "files": [record(p) for p in files], "animation": motion}
    publish(out / "manifest.json", artifact)
    return artifact
