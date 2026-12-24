"""Explicit allowlist for Marvelous Designer 2025.1.107. Never dispatch user-supplied function names."""
import json
import math

import ApiTypes
import export_api as ex
import fabric_api as fabric
import import_api as imp
import pattern_api as pat
import utility_api as util
from .obj import configure_export, configure_avatar, is_obj_import
from .evidence import layout, simulate_with_evidence


CAMERAS = {"bottom": 0, "threeQuarterRight": 1, "front": 2, "threeQuarterLeft": 3,
           "right": 4, "top": 5, "left": 6, "back": 8, "fit": 9}


def optional(module, method, *args):
    """Names are constants below. An unavailable accessor must not look like zero or False."""
    try:
        value = getattr(module, method)(*args)
        return json.loads(json.dumps(value, allow_nan=False))
    except (AttributeError, TypeError, ValueError, RuntimeError, OverflowError):
        return None


def dimensions(i):
    data = optional(pat, "GetBoundingBoxOfPattern", i) or {}
    try:
        w, h = float(data["Width"]), float(data["Height"])
        if math.isfinite(w) and math.isfinite(h):
            return {"widthMm": w, "heightMm": h}
    except (KeyError, ValueError, TypeError):
        pass
    return None


def fabric_id(i):
    info = optional(fabric, "GetFabricInformationW", i)
    if isinstance(info, dict):
        for key, value in info.items():
            if key.lower().replace(" ", "") in ("uuid", "fabricuuid") and value:
                return value
    try:
        info = json.loads(optional(fabric, "GetFabricInfoW", i) or "{}")
        if isinstance(info, dict):
            return info.get("uuid") or info.get("FabricUUID") or info.get("UUID")
    except (TypeError, ValueError):
        pass
    return None


def geometry(item):
    points = [[round(pt["Point positionX"], 4), round(pt["Point positionY"], 4)]
              for pt in item["PointList"] if "Point index" in pt]
    edges = [{"index": int(line["Line index"]), "mm": round(line["Line length"], 4),
              "type": line["Line type"]} for line in item["LineList"] if "Line index" in line]
    return points, edges


def piece(i, item):
    if item is None or item.get("Pattern name") != pat.GetPatternPieceName(i):
        # The one-index overload numbers its response from zero even for pattern i > 0.
        parts = json.loads(pat.GetPatternInputInformationW(i))["Pattern InputInformation"]
        if len(parts) != 1 or parts[0].get("Pattern name") != pat.GetPatternPieceName(i):
            raise ValueError(f"Inconsistent MD geometry for pattern {i}")
        item = parts[0]
    points, edges = geometry(item)
    info = json.loads(pat.GetPatternInformationW(i))
    return {
        "index": i, "name": pat.GetPatternPieceName(i), "uuid": info.get("uuid"), "nativeId": info.get("id"),
        "linkedPatterns": optional(pat, "GetLinkedPatternIndex", i),
        "topstitchCount": optional(pat, "GetPatternAssignedTopstitchCount", i),
        "category": optional(pat, "GetPatternPieceCategory", i),
        "classification": optional(pat, "GetPatternPieceClassification", i),
        "trim": info.get("isTrimItem"), "seamlessBlock": info.get("isSeamlessBlock"),
        "bounds": dimensions(i), "grainDegrees": optional(pat, "GetPatternPieceGrainDirection", i),
        "shrinkage": optional(pat, "GetShrinkagePercentage", i),
        "collisionMm": optional(pat, "GetAddlThicknessCollisionValue", i),
        "mesh": optional(pat, "GetMeshCountByType", i),
        "solidify": optional(pat, "IsPatternPieceSolidify", i),
        "solidifyStrength": optional(pat, "GetPatternPieceSolidifyStrengthen", i),
        "freeze": optional(pat, "GetPatternFreeze", i), "lock": optional(pat, "GetPatternLock", i),
        "strengthen": optional(pat, "GetPatternStrengthen", i), "hide3D": optional(pat, "GetPatternHide3D", i),
        "position": pat.GetPatternPiecePos(i), "areaMm2": round(pat.GetPatternPieceArea(i), 2),
        "particleDistance": pat.GetParticleDistanceOfPattern(i),
        "fabric": pat.GetPatternPieceFabricIndex(i), "layer": pat.GetPatternLayer(i),
        "selected": pat.GetSelectedPatternViaIndex(i),
        "seams": pat.GetSeamlinePairGroupListInPattern(i),
        "arrangement": pat.GetArrangementOfPattern(i), "points": points, "edges": edges,
    }


def material(i):
    rgba = fabric.GetFabricPBRMaterialBaseColor(i, 0)
    return {"index": i, "name": fabric.GetFabricNameW(i), "uuid": fabric_id(i),
            "frontMaterial": optional(fabric, "GetMaterialType", i, 0),
            "roughness": optional(fabric, "GetRoughnessValueIntensity", i, 0),
            "metalness": optional(fabric, "GetMetalness", i, 0),
            "color": "#" + "".join(f"{max(0, min(255, round(c * 255))):02X}" for c in rgba[:3])}


def materials():
    # This version may report zero even when the Object Browser has a default fabric.
    count = max(fabric.GetFabricCount(True), len(fabric.GetFabricStyleNameList()))
    if not count and fabric.GetFabricNameW(0):
        count = 1
    return [material(i) for i in range(count)]


def set_piece(i, op):
    for field, fn in (("name", pat.SetPatternPieceName), ("fabric", pat.SetPatternPieceFabricIndex),
                      ("particleDistance", pat.SetParticleDistanceOfPattern), ("layer", pat.SetPatternLayer),
                      ("freeze", pat.SetPatternFreeze), ("strengthen", pat.SetPatternStrengthen),
                      ("hide3D", pat.SetPatternHide3D), ("lock", pat.SetPatternLock),
                      ("selected", pat.SelectPatternViaIndex)):
        if field in op:
            fn(i, op[field])


def vertices(op):
    return [(float(x), float(y), extra[0] if extra else 0) for x, y, *extra in op["points"]]


def require_success(value, method):
    if not value:
        raise RuntimeError("MD returned failure: " + method)


class Native:
    obj_api = {"importOBJW": callable(getattr(imp, "ImportOBJW", None)),
               "fit": callable(getattr(util, "FitAllUV", None)),
               "pack": callable(getattr(util, "UVPacking", None)),
               "explicitWeld": hasattr(ApiTypes, "WELD_TYPE")}
    version = ".".join(map(str, [util.GetMajorVersion(), util.GetMinorVersion(), util.GetPatchVersion()]))
    animation_api = {name: callable(getattr(util, name, None)) for name in (
        "MoveAnimationFrame", "GetCurrentAnimationFrame", "GetStartAnimationFrame", "GetEndAnimationFrame",
        "SetStartAnimationFrame", "SetEndAnimationFrame", "RunAnimationRecording", "SetAnimationRecording",
        "DeleteAvatar")}
    animation_api["ImportAlembic"] = callable(getattr(imp, "ImportAlembic", None))
    edit_api = {name: callable(getattr(pat, name, None)) for name in (
        "CreatePatternWithPoints", "CreateInternalShapeWithPoints", "AddSeamlinePairGroup",
        "DeletePatternPiece", "SetPatternPieceMove", "ExportPatternJSON",
        "GetPatternInformationW", "GetPatternInputInformationW")}

    def snapshot(self):
        count = pat.GetPatternCount()
        parts = json.loads(pat.GetPatternInputInformationW())["Pattern InputInformation"] if count else []
        shapes = {int(item["Pattern index"]): item for item in parts}
        seams = pat.GetSeamlinePairGroupCount()
        path = util.GetProjectFilePathW()
        return {"project": util.GetProjectNameW(), "path": None if path == "NULL" else path,
                "pinCount": optional(pat, "GetPinListSize"), "gradingGroups": optional(pat, "GetValidGradingSizeGroupCount"),
                "unsaved": util.CheckZPRJForUnsavedChanges(),
                "patterns": [piece(i, shapes.get(i)) for i in range(count)],
                "fabrics": materials(),
                "avatars": ex.GetAvatarNameListW(), "avatarCount": optional(ex, "GetAvatarCount"),
                "simulation": {"quality": optional(util, "GetSimulationQuality"),
                               "animationFrame": optional(util, "GetCurrentAnimationFrame"),
                               "playbackStart": optional(util, "GetStartAnimationFrame"),
                               "playbackEnd": optional(util, "GetEndAnimationFrame"),
                               "viewPoint": optional(util, "GetViewPoint"),
                               "showAvatar": optional(util, "IsShowAvatar")},
                "seamCount": seams, "seamGroups": [
                    {"index": i, "name": optional(pat, "GetSeamlinePairGroupNameW", i)} for i in range(seams)]}

    def arrangements(self):
        return pat.GetArrangementList()

    def seek(self, frame):
        util.MoveAnimationFrame(frame)
        if abs(util.GetCurrentAnimationFrame() - frame) > .0001:
            raise RuntimeError("MD did not seek to the requested frame")

    def playback(self, start, end):
        if start > util.GetEndAnimationFrame():
            util.SetEndAnimationFrame(end)
        util.SetStartAnimationFrame(start)
        util.SetEndAnimationFrame(end)
        if (util.GetStartAnimationFrame(), util.GetEndAnimationFrame()) != (start, end):
            raise RuntimeError("MD did not accept playback range")

    def import_motion(self, path):
        options = ApiTypes.ImportAlembicOption()
        options.aLoadType = True
        # MD 2025.1.107 reads a metre in the Blender ABC as 100 mm at scale 1.
        options.aScale = 10
        options.aUnit = 1.0
        options.boolAddArrangementPoints = False
        options.boolAutoCreateFittingSuit = False
        options.boolAlignBottonToGround = False
        options.boolMoveGarmentToStartPosition = False
        options.morphingFrameCount = 1
        require_success(imp.ImportAlembic(path.as_posix(), options), "ImportAlembic")

    def delete_avatar(self, index):
        require_success(util.DeleteAvatar([index]), "DeleteAvatar")

    def record_step(self, current):
        # This build advances one native cache frame per call. Never count an unconfirmed advance.
        util.RunAnimationRecording(current, current + 1)
        if abs(util.GetCurrentAnimationFrame() - current - 1) > .0001:
            raise RuntimeError("Native recording did not advance exactly one frame")

    def edit_step(self, op, scene):
        """Private lowering targets. Neither is exposed to raw MCP operations."""
        kind = op["op"]
        i = op.get("pattern")
        if kind == "edit.delete":
            count = pat.GetPatternCount()
            check_info = json.loads(pat.GetPatternInformationW(i))
            if not check_info.get("uuid") or check_info["uuid"] != scene["patterns"][i]["uuid"]:
                raise ValueError("Replacement target changed before deletion")
            pat.DeletePatternPiece(i)
            if pat.GetPatternCount() != count - 1:
                raise RuntimeError("MD did not remove the requested piece")
            return
        if kind == "edit.properties":
            src = scene["patterns"][op["origin"]]
            if src["category"]:
                pat.SetPatternPieceCategory(i, src["category"])
            if src["classification"] not in (None, "", "None"):
                pat.SetPatternPieceClassification(i, src["classification"])
            if src["collisionMm"] is not None and src["collisionMm"] != pat.GetAddlThicknessCollisionValue(i):
                pat.SetAddlThicknessCollision(i, src["collisionMm"])
            if src["grainDegrees"]:
                pat.SetPatternPieceGrainDirection(i, src["grainDegrees"])
            shrink = src.get("shrinkage") or {}
            for key, fn in (("Height", pat.SetHeightShrinkagePercentage), ("Width", pat.SetWidthShrinkagePercentage)):
                value = float(shrink.get(key, 100))
                if value != 100:
                    fn(i, value)
            mesh = (src.get("mesh") or {}).get("Mesh Type")
            if mesh and mesh != (pat.GetMeshCountByType(i) or {}).get("Mesh Type"):
                pat.SetMeshType(i, mesh)
            if src["solidify"]:
                pat.SetPatternPieceSolidify(i, True)
                pat.SetPatternPieceSolidifyStrengthen(i, src["solidifyStrength"])
            arr = src.get("arrangement") or {}
            name = arr.get("ArrangementName")
            if name not in (None, "", "Arrangement Point", "None"):
                hits = [int(a.get("ArrangementIndex", j)) for j, a in enumerate(self.arrangements())
                        if a.get("ArrangementName") == name]
                if len(hits) != 1:
                    raise ValueError("Cannot identify arrangement point " + name)
                pat.SetArrangement(i, hits[0])
                if arr.get("ArrangementType") in ("Flat", "Curved"):
                    pat.SetArrangementShapeStyleW(i, arr["ArrangementType"])
                pat.SetArrangementPosition(i, *(int(float(arr["ArrangementOffset"+axis])) for axis in "XYZ"))
                if arr.get("ArrangementOrientation") is not None:
                    pat.SetArrangementOrientation(i, int(float(arr["ArrangementOrientation"])))
            return
        if kind not in ("pattern.move", "pattern.create", "pattern.internal", "pattern.sew"):
            raise ValueError("Unsupported edit step")
        self.execute(op)

    def execute(self, op, source=None):
        kind = op["op"]
        i = op.get("pattern")
        if kind in ("pattern.create", "pattern.copy"):
            before = pat.GetPatternCount()
            if kind == "pattern.create":
                i = pat.CreatePatternWithPoints(vertices(op))
            else:
                i = pat.CopyPatternPieceMove(i, op["dx"], op["dy"])
            if i != before or pat.GetPatternCount() != before + 1:
                raise RuntimeError(f"Unexpected new pattern index {i}, expected {before}")
            set_piece(i, op)
        elif kind == "pattern.set":
            set_piece(i, op)
        elif kind == "pattern.move":
            pat.SetPatternPieceMove(i, op["dx"], op["dy"])
        elif kind == "pattern.internal":
            line = pat.CreateInternalShapeWithPoints(i, vertices(op), op["closed"])
            if not 0 <= line < 2**31:
                raise RuntimeError("MD rejected the internal line")
            return {"pattern": i, "internal": line}
        elif kind == "pattern.arrange":
            pat.SetArrangement(i, op["arrangement"])
            if "shape" in op:
                pat.SetArrangementShapeStyleW(i, op["shape"])
            if "placement" in op:
                pat.SetArrangementPosition(i, *op["placement"])
            return {"pattern": i, "arrangement": pat.GetArrangementOfPattern(i)}
        elif kind == "pattern.sew":
            ok = pat.AddSeamlinePairGroup(op["a"], op["edgeA"], op["b"], op["edgeB"],
                                          op.get("forwardA", True), op.get("forwardB", False))
            require_success(ok, kind)
            return {"seamCount": pat.GetSeamlinePairGroupCount()}
        elif kind == "fabric.set":
            j = op["fabric"]
            if "name" in op:
                fabric.SetFabricNameW(j, op["name"])
            if "color" in op:
                rgb = [n / 255 for n in bytes.fromhex(op["color"][1:])]
                require_success(fabric.SetFabricPBRMaterialBaseColor(j, 0, *rgb, 1.0), kind)
            return {"fabric": material(j)}
        elif kind == "fabric.import":
            index = fabric.AddFabricW(source.as_posix())
            if not 0 <= index < len(materials()):
                raise RuntimeError("MD failed to add the fabric")
            return {"fabric": material(index)}
        elif kind == "project.new":
            util.NewProject()
            if pat.GetPatternCount() or pat.GetSeamlinePairGroupCount() or ex.GetAvatarNameListW():
                raise RuntimeError("NewProject left objects in the project")
        elif kind in ("project.open", "project.restore"):
            options = ApiTypes.ImportZPRJOption()
            options.bAppend = False
            require_success(imp.ImportZprjW(source.as_posix(), options), kind)
        elif is_obj_import(op):
            options = ApiTypes.ImportExportOption()
            details = configure_avatar(options, op)
            require_success(imp.ImportOBJW(source.as_posix(), options), kind)
            return {"obj": details}
        elif kind in ("avatar.import", "garment.import"):
            options = ApiTypes.ImportExportOption()
            options.bAdd = True
            function = imp.ImportAvatar if kind == "avatar.import" else imp.ImportZpac
            require_success(function(source.as_posix(), options), kind)
        elif kind == "uv.layout":
            return layout(self, util, op, source)
        elif kind == "simulate":
            return simulate_with_evidence(self, util.Simulate, op, source)
        elif kind == "camera":
            util.SetCamViewPoint(CAMERAS[op["view"]])
            if op.get("fit"):
                util.SetCamViewPoint(9)
        else:
            raise ValueError("Unsupported instruction")
        return {"pattern": i} if i is not None else {}

    def refresh(self):
        util.Refresh3DWindow()

    def export(self, path, args):
        name = path.as_posix()
        fmt = path.suffix[1:]
        if fmt == "zprj":
            result = ex.ExportZPrjW(name, False)
        elif fmt == "zpac":
            result = ex.ExportZPacW(name)
        elif fmt == "png":
            result = ex.ExportThumbnail3DW(name)
        elif fmt == "json":
            result = pat.ExportPatternJSON(name)
        elif fmt in ("obj", "fbx", "glb"):
            options = ApiTypes.ImportExportOption()
            options.bExportGarment = True
            options.bExportAvatar = args.get("includeAvatar", False)
            options.bIncludeAvatarShape = options.bExportAvatar
            options.bSingleObject = args.get("singleObject", True)
            options.bThin = args.get("thin", True)
            options.bSaveInZip = False
            options.scale = args.get("scale", 0.001 if fmt == "glb" else 1.0)
            if fmt == "glb":
                result = ex.ExportGLTFW(name, options, True)
            elif fmt == "obj":
                configure_export(options, args, getattr(ApiTypes, "WELD_TYPE", None))
                result = ex.ExportOBJW(name, options)
            else:
                result = ex.ExportFBXW(name, options)
        else:
            raise ValueError("Unsupported export format")
        require_success(result, "export " + fmt)
        if not path.is_file() or not path.stat().st_size:
            raise RuntimeError(f"MD didn't write the requested {fmt} file. Inspect {path.parent}")
