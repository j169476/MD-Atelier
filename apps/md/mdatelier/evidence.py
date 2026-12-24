"""Measure dress motion independently from MD's boolean simulation result."""
from pathlib import Path
from tempfile import TemporaryDirectory

from .mesh import Mesh, compare_meshes


class SimulationInterrupted(RuntimeError):
    def __init__(self, message, progress):
        super().__init__(message)
        self.progress = progress


def run_steps(simulate, op):
    steps = op["steps"]
    counted = op.get("stepMode", "counted") == "counted" or steps == 1
    calls = steps if counted else 1
    progress = {"steps": steps, "requestedSteps": steps, "completedSteps": 0 if counted else None,
                "stepEvidence": "single_step_acknowledgements" if counted else "batch_boolean",
                "solverCounterAvailable": False, "successfulCalls": 0}
    for i in range(calls):
        try:
            if simulate(1 if counted else steps) is not True:
                raise RuntimeError("Simulate returned no success acknowledgement")
        except Exception as exc:
            raise SimulationInterrupted(str(exc), {**progress, "verification": "failed",
                                        "failedCall": i + 1}) from exc
        progress["successfulCalls"] += 1
        if counted:
            progress["completedSteps"] += 1
    return progress


def sample(native, folder, name, *, edges):
    with TemporaryDirectory(dir=folder, prefix="md-" + name + "-") as work:
        obj = Path(work) / "garment.obj"
        native.export(obj, {"format": "obj", "includeAvatar": False, "singleObject": False,
                            "scale": 1.0, "thin": True, "includeHidden": True})
        return Mesh(obj, edges=edges)


def simulate_with_evidence(native, simulate, op, folder):
    patterns = native.snapshot()["patterns"]
    problems = []
    def take(label):
        try:
            return sample(native, folder, label, edges=True)
        except Exception as exc:
            problems.append(label + ": " + str(exc)[:280])
            return None
    before = take("before")
    progress = run_steps(simulate, op)
    after = take("after")
    observation = {"state": "unavailable", "comparable": False, "displacementMm": None,
                   "before": before.info() if before else None, "after": after.info() if after else None,
                   "topologyMatches": None, "patterns": []}
    if before and after:
        try:
            observation = compare_meshes(before, after, patterns, op.get("stretchLimit", 1.2))
        except Exception as exc:
            problems.append("comparison: " + str(exc)[:280])
    if progress["completedSteps"] is None:
        problems.append("MD acknowledged the batch without reporting an individual step count.")
    if observation["state"] == "stationary":
        problems.append("No motion above 0.00001 mm. The garment may already be at rest.")
    if observation["state"] == "topology_changed":
        problems.append("Ordered faces or vertex counts changed. Displacements were not computed.")
    if observation["state"] == "correspondence_unverified":
        problems.append("Face UVs or groups changed or UVs are missing. Displacements were not computed.")
    if observation.get("allGroupsResolved") is False:
        problems.append("Some OBJ groups cannot be assigned uniquely to a pattern.")
    return {**progress, **observation, "verification": "partial" if problems else "passed",
            "issues": problems, "scope": "Garment-only thin OBJ in mm. Ordered faces and UVs. "
            "Edge ratios use the pre-step mesh, not material rest lengths."}


def layout(native, util, op, folder):
    margin = op.get("margin", .01)
    if op["mode"] == "pack":
        if not util.UVPacking(True, False, False, margin, 3, [0, 90, 180, 270]):
            raise RuntimeError("MD could not pack the UVs")
    else:
        # In 2025.1.107 FitAllUV takes thousandths of the tile. UVPacking takes a fraction.
        util.FitAllUV(0, 0, True, margin * 1000)
    try:
        # Read back the actual unified export rather than inferring UVs from 2D pattern coordinates.
        with TemporaryDirectory(dir=folder, prefix="md-uv-") as work:
            path = Path(work) / "garment.obj"
            native.export(path, {"format": "obj", "unifiedUV": True, "createUnifiedTexture": False})
            uv = Mesh(path).uv()
        return {"mode": op["mode"], "uv": uv, "verification": "passed" if uv["insideUnitTile"] else "partial"}
    except Exception as exc:
        return {"mode": op["mode"], "verification": "partial", "issue": str(exc)[:280]}
