"""Attach indexed animation to an existing OBJ collider on MD 2025.1."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import uuid

from .obj import collision_obj
from .pointcache import avatar_meshes, blender_path, cache_info, convert, max_error, sample, spec
from .policy import check
from .storage import digest


def source(store, asset):
    return store.source({"op": "avatar.import", "asset": asset})


def binding_plan(store, scene, args):
    check(blender_path(), "Blender required for MDD / PC2 conversion. Set MD_ATELIER_BLENDER before starting MD.")
    i = args["avatar"]
    check(type(i) is int and 0 <= i < len(scene["avatars"]) and scene["avatars"][i],
          "Select an existing named OBJ avatar by index")
    path = store.source({"op": "avatar.bind", "asset": args["asset"]})
    meta = cache_info(path, args.get("fps"))
    meta.pop("times")
    data = {"target": {"index": i, "name": scene["avatars"][i]}, "assetSha256": digest(path),
            "cache": meta, "transform": spec(args), "method": "verified_alembic_replacement"}
    if "referenceObj" in args:
        ref = source(store, args["referenceObj"])
        check(ref.suffix.lower() == ".obj" and collision_obj(ref)["vertexCount"] == meta["points"],
              "Reference OBJ and animation have different point counts")
        data["referenceSha256"] = digest(ref)
    return data


def compile_cache(store, folder, meta, params, faces):
    config = {"cache": meta, "transform": params, "faces": faces}
    (folder / "input.json").write_text(json.dumps(config, allow_nan=False), encoding="utf8")
    run_blender(store, folder, "cache-to-abc.py")
    check((folder / "motion.abc").is_file(), "Alembic conversion produced no file")


def run_blender(store, folder, name):
    exe = blender_path()
    check(exe, "Blender executable unavailable")
    script = store.runtime.parent / "scripts" / name
    with TemporaryDirectory(dir=store.runtime, prefix="blender-") as tmp:
        _invoke(exe, script, folder, Path(tmp))


def _invoke(exe, script, folder, temp):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "BLENDER_"))}
    for key in ("RESOURCES", "CONFIG", "SCRIPTS", "EXTENSIONS"):
        sub = temp / key.lower()
        sub.mkdir()
        env["BLENDER_USER_" + key] = str(sub)
    log = temp / "conversion.log"
    cmd = [str(exe), "--background", "--factory-startup", "--disable-autoexec", "--python-exit-code",
           "1", "--python", str(script), "--", str(folder)]
    with log.open("wb") as out:
        result = subprocess.run(cmd, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT, creationflags=0x08000000, timeout=1800)
    if result.returncode:
        raise RuntimeError("Blender conversion failed. " + log.read_text(encoding="utf8", errors="replace")[-950:])


def read_avatars(native, folder, count):
    with TemporaryDirectory(dir=folder) as tmp:
        obj = Path(tmp) / "collider.obj"
        native.export(obj, {"format": "obj", "includeAvatar": True, "includeGarment": False,
                            "singleObject": False, "thin": True})
        blocks = avatar_meshes(obj)
        check(len(blocks) == count, "Ambiguous avatar blocks. Isolate the OBJ collider before binding.")
        return blocks


def prepare(store, native, scene, args, data):
    path = store.source({"op": "avatar.bind", "asset": args["asset"]})
    check(digest(path) == data["assetSha256"], "Cache changed after planning")
    i, count = args["avatar"], len(scene["avatars"])
    blocks = read_avatars(native, store.runtime, count)
    mesh, params = blocks[i], data["transform"]
    with TemporaryDirectory(dir=store.runtime, prefix="convert-") as tmp:
        folder = Path(tmp)
        staged = folder / ("source" + path.suffix.lower())
        shutil.copyfile(path, staged)
        check(digest(staged) == data["assetSha256"], "Cache changed while staging")
        cache = cache_info(staged, args.get("fps"))
        check(cache["points"] == len(mesh["points"]), "Cache point count differs from existing OBJ")
        if "referenceObj" in args:
            ref = source(store, args["referenceObj"])
            with ref.open("rb") as f:
                reference = [convert(tuple(map(float, s[1:4])), params) for line in f
                             if (s := line.removeprefix(b'\xef\xbb\xbf').split()) and s[0] == b'v']
            check(digest(ref) == data["referenceSha256"], "Reference OBJ changed after planning")
        else:
            reference = sample(staged, cache, 0, params)
        ref_error = max_error(mesh["points"], reference)
        probes = {k: sample(staged, cache, k, params) for k in (0, cache["lastFrame"] // 2, cache["lastFrame"])}
        compile_cache(store, folder, cache, params, mesh["faces"])
        motion = store.runtime / "work" / uuid.uuid4().hex / ("Motion_" + uuid.uuid4().hex[:10] + ".abc")
        motion.parent.mkdir(parents=True)
        shutil.copyfile(folder / "motion.abc", motion)
    return motion, probes, ref_error, mesh


def bind(store, native, scene, args, data, prepared):
    """Validate the newly animated copy before removing the static original."""
    motion, probes, error, original = prepared
    names, i = scene["avatars"], args["avatar"]
    check(native.snapshot()["avatars"] == names, "Avatar order changed")
    native.seek(0)
    native.import_motion(motion)
    check(native.snapshot()["avatars"] == names + [motion.stem], "Unexpected avatar order after append")
    end = data["cache"]["lastFrame"]
    native.playback(0, end)
    evidence = []
    for frame, expected in probes.items():
        native.seek(frame)
        actual = read_avatars(native, store.runtime, len(names) + 1)[-1]
        check(actual["faces"] == original["faces"], "Animated collider topology changed")
        evidence.append({"frame": frame, "maxErrorMm": max_error(actual["points"], expected)})
    native.seek(0)
    check(native.snapshot()["avatars"] == names + [motion.stem], "Avatar order changed during binding")
    native.delete_avatar(i)
    remaining = names[:i] + names[i+1:] + [motion.stem]
    after = native.snapshot()
    check(after["avatars"] == remaining and after["seamCount"] == scene["seamCount"] and
          [p["points"] for p in scene["patterns"]] == [p["points"] for p in after["patterns"]],
          "Check animated avatar, garment pieces and sewing after binding")
    native.seek(0)
    max_error(read_avatars(native, store.runtime, len(names))[-1]["points"], probes[0])
    return {**data, "verification": "passed", "referenceMaxErrorMm": error, "samples": evidence,
            "avatar": {"index": len(remaining) - 1, "name": motion.stem}, "alembic": str(motion)}
