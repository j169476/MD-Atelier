"""Offline planning from a captured MD fixture, without loading any native modules."""

from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.md.mdatelier.editor import design
from apps.md.mdatelier.scene import identify
from apps.md.mdatelier.topology import match


def load(path):
    return json.loads((ROOT / path).read_text(encoding="utf8"))


def example():
    data = load("test/v03-fixture.json")
    scene = data["scene"]
    identify(scene, "offline", "example", 0)
    topo = {**match(data["raw"], scene), "exportId": "offline"}
    catalog = load("core/edits.json")["operations"]
    request = load("examples/edits.json")
    result, _ = design(scene, topo, catalog, request)
    return {**result, "source": "offline fixture", "applied": False}


if __name__ == "__main__":
    print(json.dumps(example()))
