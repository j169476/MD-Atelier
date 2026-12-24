"""File boundaries and verified, write-once artifact directories."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import uuid
from datetime import datetime, timezone

from .policy import ASSETS, check, valid_id


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def record(path):
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": digest(path)}


class Store:
    def __init__(self, root):
        self.runtime = root / "runtime"
        self.sources = {"inbox": root / "inbox",
                        "library": Path(os.environ.get("PUBLIC", "C:/Users/Public")) /
                        "Documents" / "MarvelousDesigner" / "New Assets"}

    def assets(self, args):
        query = args.get("query", "").casefold()
        ext = args.get("extension")
        items = []
        for prefix, root in self.sources.items():
            if not root.is_dir():
                continue
            for path in root.rglob("*"):
                if path.suffix.lower() not in (*ASSETS.values(), ".obj", ".mdd", ".pc2") or not path.is_file():
                    continue
                asset = prefix + "/" + path.relative_to(root).as_posix()
                if (not ext or path.suffix.lower() == "." + ext) and query in asset.casefold():
                    if path.resolve().is_relative_to(root.resolve()):
                        items.append(asset)
        offset, limit = args.get("offset", 0), args.get("limit", 50)
        return {"total": len(items), "assets": sorted(items)[offset:offset + limit]}

    def source(self, op):
        if op["op"] == "project.restore":
            item = self.manifest("checkpoints", op["checkpointId"])
            path = Path(item["path"])
            check(digest(path) == item["sha256"], "Checkpoint digest mismatch")
            return path
        parts = op["asset"].split("/")
        check(len(parts) >= 2 and parts[0] in self.sources and "\\" not in op["asset"] and
              ":" not in op["asset"] and all(s not in ("", ".", "..") for s in parts), "Invalid asset path")
        root = self.sources[parts[0]].resolve()
        path = root.joinpath(*parts[1:]).resolve(strict=True)
        if op["op"] == "avatar.bind":
            suffix = Path(op["asset"]).suffix.lower()
            check(suffix in (".mdd", ".pc2"), "Expected MDD or PC2")
        else:
            suffix = ".obj" if op["op"] == "avatar.import" and op["asset"].lower().endswith(".obj") else ASSETS[op["op"]]
        check(path.is_relative_to(root) and path.is_file() and path.suffix.lower() == suffix,
              "Invalid asset or format")
        return path

    def work_copy(self, path):
        dest = self.runtime / "work" / uuid.uuid4().hex / path.name
        dest.parent.mkdir(parents=True)
        shutil.copyfile(path, dest)
        return dest

    def save(self, native, category, fmt, revision, args, scene=None):
        key = uuid.uuid4().hex
        folder = self.runtime / category / key
        folder.mkdir(parents=True)
        path = folder / ("garment." + fmt)
        if fmt == "zprj":
            # ExportZPrjW is Save As. Never leave MD editing the checkpoint itself.
            name = args.get("name", "MD_Atelier") if args.get("op") == "project.saveAs" else "MD_Atelier"
            from .policy import valid
            check(valid("filename", name), "Invalid working filename")
            working = self.runtime / "work" / key / (name + ".zprj")
            working.parent.mkdir(parents=True)
            native.export(working, args)
            shutil.copyfile(working, path)
            check(digest(working) == digest(path), "ZPRJ copy verification failed")
        else:
            native.export(path, args)
        check(path.is_file() and path.stat().st_size, "Empty output")
        extra = {}
        if fmt == "obj":
            from .materials import audit_obj
            extra["obj"] = audit_obj(path, args)
        artifact = {**record(path), **extra, "id": key, "format": fmt, "sourceRevision": revision,
                    "created": datetime.now(timezone.utc).isoformat(),
                    "files": [record(s) for s in folder.rglob("*") if s.is_file() and s != path]}
        if fmt == "zprj":
            artifact["workingCopy"] = str(working)
        if category == "checkpoints":
            artifact.update(label=args.get("label"), note=args.get("note"), automatic=bool(args.get("automatic")))
            if scene is not None:
                snapshot = folder / "scene.json"
                snapshot.write_text(json.dumps(scene, ensure_ascii=False, allow_nan=False), encoding="utf-8")
                artifact["scene"] = record(snapshot)
                artifact["projectId"] = scene["projectId"]
        (folder / "manifest.json").write_text(json.dumps(artifact), encoding="utf-8")
        return artifact

    def manifest(self, category, key):
        check(valid_id(key) and category in ("checkpoints", "exports"), "Invalid artifact ID")
        folder = (self.runtime / category / key).resolve()
        check(folder.is_relative_to((self.runtime / category).resolve()), "Invalid archive directory")
        data = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        check(data["id"] == key and (category != "checkpoints" or data["format"] == "zprj"), "Invalid manifest")
        for item in self.records(data):
            check(Path(item["path"]).resolve().is_relative_to(folder), "Invalid manifest path")
        return data

    @staticmethod
    def records(data):
        return [data, *data["files"]] + ([data["scene"]] if "scene" in data else [])

    def checkpoint_scene(self, key):
        manifest = self.manifest("checkpoints", key)
        check("scene" in manifest, "Legacy checkpoint lacks a scene snapshot. Restore a copy to inspect it.")
        entry = manifest["scene"]
        path = Path(entry["path"])
        check(digest(path) == entry["sha256"], "Checkpoint scene digest mismatch")
        return json.loads(path.read_text(encoding="utf-8"))

    def verify(self, category, key):
        data = self.manifest(category, key)
        valid = all(Path(item["path"]).is_file() and digest(Path(item["path"])) == item["sha256"]
                    for item in self.records(data))
        return {"verified": valid, "artifact": data, "method": "file size at export and SHA-256 reread"}

    def checkpoints(self, args=None):
        args = args or {}
        folder = self.runtime / "checkpoints"
        items = sorted(folder.glob("*/manifest.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        offset = args.get("offset", 0)
        return [self.manifest("checkpoints", x.parent.name) for x in items[offset:offset + args.get("limit", 30)]]
