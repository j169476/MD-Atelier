"""Session-scoped planning, readback and single-use application."""
import json
import time
import uuid

from .policy import ASSETS, check, plan_operations, valid_id
from .storage import Store, digest
from .obj import MAPS, UNITS, OBJ_KEYS, collision_obj, stage_avatar, is_obj_import, export_options, transform
from .evidence import SimulationInterrupted
from .animation import Animation
from .recording import export_motion
from .scene import identify, inspect, summary
from .checks import diagnose, diff, readback, verify
from .geometry import measure
from .topology import capture, read_topology
from .editor import design, native_steps, signature, inspect_result, check_staged


class ApplyError(RuntimeError):
    def __init__(self, exc, **details):
        super().__init__(str(exc))
        self.details = details


class Service:
    def __init__(self, root, native):
        self.native = native
        self.store = Store(root)
        self.catalog = json.loads((root / "core/operations.json").read_text(encoding="utf-8"))["operations"]
        self.edits = json.loads((root / "core/edits.json").read_text(encoding="utf-8"))["operations"]
        self.session = ""
        self.plans = {}
        self.serial = 0
        self.project_id = uuid.uuid4().hex
        self.last_path = None
        self.topology = None
        self.animation = Animation(self)

    def snapshot(self, *, saved=False, switched=False):
        scene = self.native.snapshot()
        path = scene.get("path") or ""
        if switched or (not saved and self.last_path is not None and self.last_path != path):
            self.project_id = uuid.uuid4().hex
        self.last_path = path
        revision = identify(scene, self.session, self.project_id, self.serial)
        if self.topology and self.topology["revision"] != revision:
            self.topology = None
        return scene, revision

    def call(self, tool, args):
        if tool == "md_assets":
            return self.store.assets(args)
        if ((tool == "md_checkpoint" and args.get("action") == "list") or
                (tool == "md_document" and args.get("action") == "history")):
            return {"checkpoints": self.store.checkpoints(args)}
        if tool == "md_verify" and "id" in args:
            return self.store.verify(args["category"], args["id"])
        scene, rev = self.snapshot()
        base = {"revision": rev, "topologyAvailable": self.topology is not None, **summary(scene)}
        if tool == "md_capabilities":
            return {**base, "connected": True, "backend": "marvelous", "version": self.native.version,
                    "pluginVersion": "0.5.0", "sessionId": self.session,
                    "animation": self.animation.capabilities(),
                    "obj": {"avatarImport": "avatar.import with .obj, add only, collision geometry",
                            "units": list(UNITS), "exportOptions": sorted(OBJ_KEYS), "maps": list(MAPS),
                            "native": getattr(self.native, "obj_api", {}),
                            "layout": "uv.layout is a separate, checkpointed UV edit"},
                    "simulationEvidence": {"default": "counted", "modes": ["counted", "batch"],
                        "solverCounterAvailable": False, "quantiles": ["median", "p90", "p95", "p99", "max"]},
                    "editOperations": list(self.edits), "editRequires": "current md_export format=json",
                    "editApi": getattr(self.native, "edit_api", {}),
                    "editUnsupported": ["custom folds", "partial or compound seams", "3D drape retention",
                                        "unobserved switches", "direct native point mutation", "JSON import"],
                    "editConstraints": ["whole-edge single-pair seams", "default internal folds",
                                        "2D replacement can reset drape and native IDs", "no custom script execution"],
                    "selectors": ["index", "name", "uuid", "nativeId (patterns)", "ref"],
                    "topologySource": "explicit md_export format=json, current revision only",
                    "measurements": ["distance", "angle", "edge", "edges", "compare", "perimeter", "area", "bounds"],
                    "unobservable": ["full 3D pose", "live seam intervals", "live internal lines"],
                    "operations": list(self.catalog), "planTtlSeconds": 600, "maxOperations": 32,
                    "coordinates": "2D mm, +Y up, zero-based indices", "formats": ["zprj", "zpac", "obj", "fbx", "glb", "png", "json", "animation"]}
        if tool == "md_animation":
            return {**base, **self.animation.call(args, scene, rev)}
        if self.animation.active:
            check(tool in ("md_inspect", "md_diagnose", "md_measure", "md_verify", "md_diff") or
                  tool == "md_document" and args.get("action", "status") == "status",
                  "Recording in progress. Query md_animation progress or cancel first.")
        if tool == "md_inspect":
            return {**base, **inspect(scene, args, self.native.arrangements)}
        if tool == "md_document" and args.get("action", "status") == "status":
            return {**base, "path": scene.get("path"), "sessionId": self.session,
                    "workRoot": str(self.store.runtime / "work")}
        if tool == "md_measure":
            return {**base, "kind": args["kind"], **measure(scene, args)}
        if tool == "md_topology":
            return {**base, **read_topology(self.topology, scene, args)}
        if tool == "md_diagnose":
            return {**base, **diagnose(scene, self.topology, args)}
        if tool == "md_diff":
            left = self.store.checkpoint_scene(args["fromId"])
            right = self.store.checkpoint_scene(args["toId"]) if "toId" in args else self.with_topology(scene)
            return {**base, "fromId": args["fromId"], "toId": args.get("toId", "current"),
                    **diff(left, right, args)}
        if tool == "md_view":
            if args.get("view", "3d") == "2d":
                return {**base, "source": "2D vertex schematic, curves approximated",
                        "outlines": [{"index": p["index"], "points": p["points"], "name": p["name"],
                                      "fabric": p["fabric"]} for p in scene["patterns"]], "fabrics": scene["fabrics"]}
            return {**base, "source": "ExportThumbnail3DW",
                    "image": self.store.save(self.native, "views", "png", rev, {})}
        if tool == "md_verify":
            return {**base, **verify(scene, base, args, self.topology)}
        if tool == "md_apply":
            return self.apply(args, scene, rev)
        check(args.get("expectedRevision") == rev, "Stale revision. Inspect again and plan against the new revision.")
        if tool in ("md_plan", "md_edit"):
            if tool == "md_edit":
                return self.edit_plan(args, scene, rev)
            return self.plan(args, scene, rev)
        if tool == "md_document":
            action = args["action"]
            check(action in ("open", "restore", "new", "saveAs"), "Invalid document action")
            operation = {"op": "project." + action, **{k: args[k] for k in ("name", "asset", "checkpointId") if k in args}}
            return self.plan({"operations": [operation]}, scene, rev)
        if tool in ("md_export", "md_checkpoint"):
            category = "checkpoints" if tool == "md_checkpoint" else "exports"
            fmt = "zprj" if category == "checkpoints" else args["format"]
            if fmt == "animation":
                check(set(args) <= {"expectedRevision", "format", "recordingId", "allowPartial", "makeBlend"}
                      and valid_id(args.get("recordingId")) and all(type(args.get(k, False)) is bool
                      for k in ("allowPartial", "makeBlend")), "Invalid animation export options")
                artifact = export_motion(self.store, args, rev)
                return {**base, "artifact": artifact, "category": category,
                        "verification": artifact["animation"]["verification"]}
            check(fmt in ("zprj", "zpac", "obj", "fbx", "glb", "png", "json"), "Unsupported format")
            if fmt == "obj":
                opts = export_options(args)
                check(not opts["includeGarment"] or scene["patterns"], "No garment to export")
                check(opts["includeGarment"] or base["avatarCount"], "No avatar to export")
            else:
                check(not args.keys() & (OBJ_KEYS - {"includeAvatar", "singleObject", "thin", "scale"}),
                      "OBJ options require format=obj")
                check(fmt in ("png", "zprj", "json") or scene["patterns"], "No garment to export")
            if category == "checkpoints":
                check(args.get("action") == "create", "Expected create or list")
            artifact = self.store.save(self.native, category, fmt, rev, args, self.with_topology(scene))
            prior = self.topology
            after, current = self.snapshot(saved=fmt == "zprj")
            if prior and fmt == "zprj" and scene["patterns"] == after["patterns"] and scene.get("seamGroups") == after.get("seamGroups"):
                self.topology = {**prior, "revision": current}
            extra = {}
            if fmt == "obj":
                extra["verification"] = artifact["obj"]["verification"]
            if fmt == "json":
                self.topology = None
                try:
                    self.topology = capture(artifact, after, current)
                    extra["fullEdgesResolved"] = self.topology["fullEdgesResolved"]
                except (OSError, KeyError, TypeError, ValueError, IndexError) as exc:
                    extra["topologyError"] = str(exc)
            return {"artifact": artifact, "category": category, "revision": current, **summary(after),
                    "topologyAvailable": self.topology is not None, **extra}
        raise ValueError("Unknown tool")

    def with_topology(self, scene):
        return {**scene, "topology": self.topology} if self.topology else scene

    def edit_plan(self, args, scene, rev):
        now = time.monotonic()
        self.plans = {k: p for k,p in self.plans.items() if p["expires"] > now}
        check(len(self.plans) < 64, "Too many pending plans")
        result, work = design(scene, self.topology, self.edits, args)
        methods = {"pattern.create":"CreatePatternWithPoints", "pattern.internal":"CreateInternalShapeWithPoints",
                   "pattern.move":"SetPatternPieceMove", "pattern.sew":"AddSeamlinePairGroup",
                   "edit.delete":"DeletePatternPiece"}
        needed = {methods[step["op"]] for step in native_steps(work, scene) if step["op"] in methods}
        missing = sorted(k for k in needed if getattr(self.native,"edit_api",{}).get(k) is False)
        check(not missing, "Missing native edit operations: " + ", ".join(missing))
        if self.native.version != "2025.1.107":
            result["warnings"].append("This MD build differs from the v0.3 target version 2025.1.107.")
        key = uuid.uuid4().hex
        self.plans[key] = {"planId": key, "revision": rev, "expires": now+600, "work": work,
                           "topologyExportId": result["topologyExportId"], "operations": result["operations"]}
        return {**result, "revision": rev, "planId": key, "projectId": self.project_id,
                "autoCheckpoint": True, "replacesScene": False, "expiresInSeconds": 600, "applied": False}

    def plan(self, args, scene, rev):
        now = time.monotonic()
        self.plans = {k: p for k, p in self.plans.items() if p["expires"] > now}
        check(len(self.plans) < 64, "Too many pending plans")
        operations, refs = plan_operations(self.catalog, args["operations"], scene, self.native.arrangements, self.topology)
        first = operations[0]["op"]
        asset_hash = None
        if first in ASSETS or first == "project.restore":
            source = self.store.source(operations[0])
            asset_hash = digest(source)
        replace = first in ("project.open", "project.restore", "project.new")
        protect = any(o["op"] != "camera" for o in operations) and bool(
            replace or scene["patterns"] or scene["avatars"] or scene.get("avatarCount") or scene["unsaved"] or len(scene["fabrics"]) > 1
            or any(o["op"] == "fabric.set" for o in operations))
        key = uuid.uuid4().hex
        plan = {"planId": key, "revision": rev, "projectId": scene["projectId"], "operations": operations, "refs": refs,
                "replacesScene": replace, "autoCheckpoint": protect, "assetSha256": asset_hash}
        if is_obj_import(operations[0]):
            plan["obj"] = {**collision_obj(source), **transform(operations[0], True),
                           "mode": "add", "type": "avatar", "geometryOnly": True}
            plan["warnings"] = ["Only positions and faces are imported. Material and texture references are ignored."]
            plan["autoCheckpoint"] = True
        if first == "uv.layout":
            plan["warnings"] = ["This changes garment UVs in the active scene. Existing textures may need rebaking."]
        if any(o.get("curvePolicy") == "controlPolygon" for o in operations):
            plan["warnings"] = ["Approximate control polygon only. Check actual spline containment in MD."]
        if self.topology and any(o["op"] in ("pattern.sew", "pattern.internal") for o in operations):
            plan["topologyExportId"] = self.topology["exportId"]
        self.plans[key] = {**plan, "expires": now + 600}
        return {**plan, "expiresInSeconds": 600, "applied": False}

    def apply(self, args, scene, rev):
        key = args["planId"]
        check(valid_id(key), "Invalid plan ID")
        plan = self.plans.pop(key, None)
        check(plan and plan["expires"] > time.monotonic(), "Plan absent, expired or already consumed")
        check(plan["revision"] == rev, "Stale plan. Read the current scene and plan again.")
        if "animation" in plan:
            return self.animation.apply(plan, scene, rev)
        if "topologyExportId" in plan:
            check(self.topology and self.topology["exportId"] == plan["topologyExportId"],
                  "Stale topology. Inspect and plan again.")
        if "work" in plan:
            return self.apply_edit(plan, scene, rev)
        source = None
        if plan["assetSha256"]:
            source = self.store.source(plan["operations"][0])
            check(digest(source) == plan["assetSha256"], "Source changed after planning")
            if is_obj_import(plan["operations"][0]):
                staged = stage_avatar(self.store.runtime, source)
                check(digest(source) == plan["assetSha256"], "Source changed during OBJ staging")
                source = staged
            if plan["replacesScene"]:
                source = self.store.work_copy(source)
                check(digest(source) == plan["assetSha256"], "Working copy digest mismatch")
        checkpoint = None
        completed = []
        self.serial += 1
        try:
            if plan["autoCheckpoint"]:
                checkpoint = self.store.save(self.native, "checkpoints", "zprj", rev,
                                             {"automatic": True, "label": "Before " + plan["operations"][0]["op"]},
                                             self.with_topology(scene))
            for op in plan["operations"]:
                if op["op"] == "project.saveAs":
                    outcome = {"artifact": self.store.save(self.native, "exports", "zprj", rev, op)}
                elif op["op"] in ("simulate", "uv.layout"):
                    outcome = self.native.execute(op, self.store.runtime)
                else:
                    outcome = self.native.execute(op, source)
                completed.append({"op": op["op"], **outcome})
            self.native.refresh()
            after, current = self.snapshot(saved=bool(checkpoint) or op["op"] == "project.saveAs",
                                           switched=plan["replacesScene"])
            checks = readback(scene, after, plan["operations"], completed, source)
            return {**summary(after), "revision": current, "planId": key, "checkpoint": checkpoint,
                    "path": after.get("path"), "previousRevision": rev, "results": completed, "refs": plan["refs"],
                    "applied": True, "readback": checks, "verification": checks["verification"]}
        except Exception as exc:
            detail = {"simulation": exc.progress} if isinstance(exc, SimulationInterrupted) else {}
            raise ApplyError(exc, planId=key, checkpoint=checkpoint, completed=completed, **detail,
                             state="possibly_partial", recovery="Inspect before continuing. Do not replay.") from exc

    def apply_edit(self, plan, scene, rev):
        work = plan["work"]
        original = self.store.verify("exports", plan["topologyExportId"])
        check(original["verified"] and original["artifact"]["sha256"] == self.topology["sha256"],
              "Topology artifact changed since planning")
        # Ordinary scene getters miss manual curve, internal and seam changes.
        # Re-export only at explicit apply time, never on inspect or plan.
        fresh = self.store.save(self.native, "exports", "json", rev, {})
        current_scene, current_rev = self.snapshot()
        check(rev == current_rev, "Scene changed during topology preflight. Re-inspect before editing.")
        current = capture(fresh, current_scene, current_rev)
        if signature(current) != work["signature"]:
            self.topology = current
            raise ValueError("Stale topology. No pieces changed. Inspect and plan again.")
        checkpoint = self.store.save(self.native, "checkpoints", "zprj", rev,
                                     {"automatic":True, "label":"Before " + plan["operations"][0]["op"]},
                                     self.with_topology(scene))
        completed = []
        self.serial += 1
        self.topology = None
        try:
            staged = False
            for step in native_steps(work, scene):
                if step["op"] == "edit.delete" and not staged:
                    check_staged(work, scene, self.native.snapshot())
                    staged = True
                self.native.edit_step(step, scene)
                completed.append(step["op"])
            self.native.refresh()
            _, rev_after_steps = self.snapshot(saved=True)
            artifact = self.store.save(self.native, "exports", "json", rev_after_steps, {})
            after, rev_after_json = self.snapshot(saved=True)
            top = capture(artifact, after, rev_after_json)
            result = inspect_result(work, scene, after, top)
            self.topology = top
            return {**summary(after), "revision": rev_after_json, "previousRevision":rev,
                    "path":after.get("path"), "checkpoint":checkpoint, "planId":plan["planId"],
                    "applied":True, "topologyAvailable":True, "topologyExport":artifact,
                    "verification":result["verification"], "readback":result, "results":completed,
                    "saveHint":"The edited scene is active. Use md_document saveAs to persist an edited ZPRJ."}
        except Exception as exc:
            details = {"planId":plan["planId"], "checkpoint":checkpoint, "completed":completed,
                       "state":"possibly_partial", "recovery":"Inspect before proceeding. Do not replay."}
            try:
                source = self.store.source({"op":"project.restore","checkpointId":checkpoint["id"]})
                copy = self.store.work_copy(source)
                check(digest(copy) == checkpoint["sha256"], "Recovery copy digest mismatch")
                self.native.execute({"op":"project.restore"}, copy)
                self.native.refresh()
                restored, revision = self.snapshot(switched=True)
                check(len(restored["patterns"]) == len(scene["patterns"]) and
                      restored["seamCount"] == scene["seamCount"], "Recovery count mismatch")
                details.update(state="checkpoint_reopened", revision=revision,
                               recovery="Checkpoint reopened in a new copy. Counts checked. Inspect before continuing.")
            except Exception as recovery:
                details["recoveryError"] = str(recovery)
            raise ApplyError(exc, **details) from exc
