"""Validate the narrow MD adapter against the observed function signatures, without loading MD."""

from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import json
import sys
import unittest
from unittest.mock import Mock, patch

from test_edits import DATA


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.scene = deepcopy(DATA["scene"])
        src = self.scene["patterns"][0]
        src.update(category=0, classification="None")
        lib = Path(__file__).resolve().parents[1] / "apps/md/mdatelier/native.py"
        self.pat = Mock()
        self.util = Mock()
        self.util.GetMajorVersion.return_value = 2025
        self.util.GetMinorVersion.return_value = 1
        self.util.GetPatchVersion.return_value = 107
        mocks = {
            "pattern_api": self.pat,
            "utility_api": self.util,
            "ApiTypes": Mock(),
            "export_api": Mock(),
            "fabric_api": Mock(),
            "import_api": Mock(),
        }
        with patch.dict(sys.modules, mocks):
            spec = spec_from_file_location("apps.md.mdatelier.test_native_adapter", lib)
            module = module_from_spec(spec)
            spec.loader.exec_module(module)
            self.native = module.Native()
        self.assertEqual(self.native.version, "2025.1.107")

    def test_creation_and_sewing_signatures(self):
        self.pat.GetPatternCount.side_effect = [2, 3]
        self.pat.CreatePatternWithPoints.return_value = 2
        self.native.edit_step(
            {
                "op": "pattern.create",
                "name": "Test",
                "layer": 1,
                "fabric": 0,
                "particleDistance": 10,
                "points": [[0, 0], [0, 50], [10, 65, 2], [50, 50], [50, 0]],
            },
            self.scene,
        )
        self.pat.CreatePatternWithPoints.assert_called_once_with(
            [(0, 0, 0), (0, 50, 0), (10, 65, 2), (50, 50, 0), (50, 0, 0)]
        )
        self.pat.SetPatternPieceName.assert_called_once_with(2, "Test")
        self.pat.SetPatternLayer.assert_called_once_with(2, 1)
        self.pat.AddSeamlinePairGroup.return_value = True
        self.native.edit_step(
            {
                "op": "pattern.sew",
                "a": 0,
                "b": 2,
                "edgeA": 2,
                "edgeB": 3,
                "forwardA": False,
                "forwardB": True,
            },
            self.scene,
        )
        self.pat.AddSeamlinePairGroup.assert_called_once_with(0, 2, 2, 3, False, True)
        self.pat.MovePatternPoint.assert_not_called()
        self.pat.ImportPatternJSON.assert_not_called()

    def test_restore_properties_and_known_arrangement(self):
        self.pat.GetAddlThicknessCollisionValue.return_value = 2.5
        self.pat.GetMeshCountByType.return_value = {"Mesh Type": "Triangle"}
        self.pat.GetArrangementList.return_value = [
            {"ArrangementName": "Body_Front_Waist", "ArrangementIndex": "17"}
        ]
        src = self.scene["patterns"][0]
        src.update(grainDegrees=30, collisionMm=3.5, shrinkage={"Height": "98", "Width": "99"})
        src["arrangement"]["ArrangementName"] = "Body_Front_Waist"
        self.native.edit_step({"op": "edit.properties", "origin": 0, "pattern": 2}, self.scene)
        self.pat.SetPatternPieceGrainDirection.assert_called_once_with(2, 30)
        self.pat.SetAddlThicknessCollision.assert_called_once_with(2, 3.5)
        self.pat.SetHeightShrinkagePercentage.assert_called_once_with(2, 98)
        self.pat.SetWidthShrinkagePercentage.assert_called_once_with(2, 99)
        self.pat.SetArrangement.assert_called_once_with(2, 17)
        self.pat.SetArrangementPosition.assert_called_once_with(2, 50, 50, 50)

    def test_identity_checked_before_delete(self):
        self.pat.GetPatternCount.return_value = 3
        self.pat.GetPatternInformationW.return_value = json.dumps({"uuid": "different"})
        with self.assertRaisesRegex(ValueError, "target changed"):
            self.native.edit_step({"op": "edit.delete", "pattern": 0}, self.scene)
        self.pat.DeletePatternPiece.assert_not_called()
        self.pat.GetPatternInformationW.return_value = json.dumps({"uuid": self.scene["patterns"][0]["uuid"]})
        self.pat.GetPatternCount.side_effect = [3, 2]
        self.native.edit_step({"op": "edit.delete", "pattern": 0}, self.scene)
        self.pat.DeletePatternPiece.assert_called_once_with(0)
