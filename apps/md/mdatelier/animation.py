"""Animation lifecycle. Native actions are scheduled only on the MD thread."""
import time
import uuid

from .motion import bind, binding_plan, prepare
from .obj import export_options
from .pointcache import FPS, MAX_FRAMES, blender_path
from .policy import check, valid_id
from .recording import Recording, read_state

ACTIONS = {
    "bind": ({"avatar", "asset"}, {"referenceObj", "unit", "scale", "axes", "translationMm", "fps"}),
    "range": (set(), {"playback", "simulation"}),
    "seek": ({"frame"}, set()),
    "record": (set(), {"preRoll", "unifiedUV", "maps", "textureSize", "outputFps"}),
}


def frame_range(value):
    check(isinstance(value, list) and len(value) == 2 and
          all(type(v) is int for v in value) and 0 <= value[0] < value[1] < MAX_FRAMES,
          "Expected an inclusive frame range [start,end] with 0 <= start < end < 100000")
    return value


def validate(args, timeline):
    action = args.get("action")
    check(action in ACTIONS, "Unknown animation operation")
    required, optional = ACTIONS[action]
    keys = set(args) - {"expectedRevision", "action"}
    check(required <= keys <= required | optional, "Unexpected or missing animation fields")
    play = timeline["playback"]
    if action == "range":
        check(keys, "Set playback and/or simulation range")
        play = frame_range(args.get("playback", play))
        clip = frame_range(args.get("simulation", play))
        check(play[0] <= clip[0] and clip[1] <= play[1], "Simulation range must fit inside playback")
        return {"playback": play, "simulation": clip}
    if action == "seek":
        check(type(args["frame"]) is int and play[0] <= args["frame"] <= play[1], "Frame outside playback")
    if action == "record":
        clip = frame_range(timeline["simulation"])
        warm = args.get("preRoll", 0)
        check(type(warm) is int and warm >= 0 and play[0] <= clip[0]-warm and clip[1] <= play[1],
              "Pre-roll and simulation must fit inside playback")
        fps = args.get("outputFps", FPS)
        check(type(fps) is int and 1 <= fps <= 240, "Invalid export fps")
        export_options({k: v for k, v in args.items() if k in optional - {"preRoll", "outputFps"}})
        return {"simulation": clip, "preRoll": warm, "startsAt": clip[0]-warm, "outputFps": fps,
                "frames": clip[1]-clip[0]+1}
    if action == "bind":
        for k in ("asset", "referenceObj"):
            if k in args:
                check(isinstance(args[k], str) and 0 < len(args[k]) <= 512, "Invalid cache asset")
    return {}


class Animation:
    def __init__(self, service):
        self.owner = service
        self.active = None
        self.last = None
        self.simulation = None
        self.project = None

    def capabilities(self):
        return {"native": getattr(self.owner.native, "animation_api", {}),
                "blenderAvailable": bool(blender_path()), "cacheFormats": ["mdd", "pc2"], "fps": FPS,
                "recording": "One native advance per MD tick. Cancel at the next frame boundary.",
                "binding": "Animated Alembic replacement of an existing OBJ collider. Requires Blender.",
                "simulationRange": "MD Atelier, session and project scoped", "playbackRange": "MD native"}

    def timeline(self, scene):
        sim = scene["simulation"]
        play = [sim["playbackStart"], sim["playbackEnd"]]
        check(all(isinstance(v, (float, int)) for v in play), "MD timeline API unavailable")
        play = [int(v) if int(v) == v else v for v in play]
        if self.project != self.owner.project_id:
            self.project = self.owner.project_id
            self.simulation = None
            self.last = None
        return {"frame": sim["animationFrame"], "playback": play, "simulation": self.simulation or play,
                "simulationScope": "plugin_session", "playbackScope": "native", "fps": FPS,
                "fpsScope": "Alembic sampling and default export rate. Project fps is not exposed."}

    def call(self, args, scene, rev):
        svc = self.owner
        action = args.get("action", "status")
        if action in ("status", "progress", "cancel"):
            check(set(args) <= {"action", "recordingId"}, "Unexpected recording query fields")
            key = args.get("recordingId")
            if action != "status":
                check(valid_id(key), "Supply the recording ID")
            if action == "cancel":
                if self.active and self.active.state["recordingId"] == key:
                    self.finish("cancelled")
                    scene, rev = svc.snapshot()
                else:
                    check(read_state(svc.store, key)["state"] == "cancelled", "Not an active recording")
            timeline = self.timeline(scene)
            key = key or self.last
            current = self.active and self.active.state["recordingId"] == key
            state = dict(self.active.state) if current else (read_state(svc.store, key) if key else None)
            return {"timeline": timeline, "recording": state, "revision": rev}
        check(not self.active, "Recording in progress")
        check(args.get("expectedRevision") == rev, "Stale animation revision")
        timeline = self.timeline(scene)
        details = validate(args, timeline)
        warnings = []
        if action == "bind":
            details = binding_plan(svc.store, scene, args)
            warnings.append("Replaces this OBJ collider after validating the animated copy. Avatar index may "
                            "change. Rigging and materials are not retained. Updates native playback to 30 fps samples.")
        if action == "record":
            check(scene["patterns"], "Recording requires garment pieces")
            warnings.append("Overwrites native cloth animation in this range. Check progress using recordingId.")
        if action == "range":
            warnings.append("Playback is native. Simulation bounds belong to this plugin session.")
        now = time.monotonic()
        svc.plans = {k: p for k,p in svc.plans.items() if p["expires"] > now}
        check(len(svc.plans) < 64, "Too many pending plans")
        plan_id = uuid.uuid4().hex
        plan = {"planId": plan_id, "revision": rev, "projectId": svc.project_id,
                "animation": args, "details": details, "warnings": warnings,
                "autoCheckpoint": action in ("bind","record"), "replacesScene": False}
        svc.plans[plan_id] = {**plan, "expires": now+600}
        return {**plan, "applied": False, "expiresInSeconds": 600}

    def apply(self, plan, scene, rev):
        svc = self.owner
        args, details = plan["animation"], plan["details"]
        action = args["action"]
        checkpoint = None
        if action == "bind":
            prepared = prepare(svc.store, svc.native, scene, args, details)
            check(svc.snapshot()[1] == rev, "Scene changed during cache conversion")
        from .service import ApplyError
        try:
            if plan["autoCheckpoint"]:
                checkpoint = svc.store.save(svc.native, "checkpoints", "zprj", rev,
                                            {"automatic": True, "label": "Before animation " + action},
                                            svc.with_topology(scene))
                svc.snapshot(saved=True)
            svc.serial += 1
            svc.topology = None
            result = {"verification": "passed"}
            if action == "bind":
                result = bind(svc.store, svc.native, scene, args, details, prepared)
                self.simulation = [0, details["cache"]["lastFrame"]]
            elif action == "range":
                svc.native.playback(*details["playback"])
                self.simulation = details["simulation"]
            elif action == "seek":
                svc.native.seek(args["frame"])
            elif action == "record":
                self.active = Recording(svc.native, svc.store, args, details["simulation"],
                                        checkpoint, rev, svc.project_id)
                self.last = self.active.state["recordingId"]
                result = {"recordingId": self.last, "recording": dict(self.active.state), "verification": "partial"}
            after, revision = svc.snapshot()
            return {"revision": revision, "projectId": svc.project_id, "previousRevision": rev,
                    "checkpoint": checkpoint, "planId": plan["planId"], "applied": True,
                    "timeline": self.timeline(after), **result}
        except Exception as exc:
            if self.active:
                self.finish("failed", exc)
            raise ApplyError(exc, state="possibly_partial", checkpoint=checkpoint, planId=plan["planId"],
                             recovery="Inspect the timeline and checkpoint. Do not replay.") from exc

    def finish(self, status, issue=None):
        job, self.active = self.active, None
        self.owner.serial += 1
        job.finish(status, issue)

    def tick(self):
        if self.active:
            try:
                done = self.active.step()
            except Exception as exc:
                self.finish("failed", exc)
            else:
                if done:
                    self.finish("completed")
