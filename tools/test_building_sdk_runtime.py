"""Verify the Blender test fixture through the existing PTC GLB loader."""

import json
import sys
from pathlib import Path

import numpy as np

from engine.gltf_loader import load_glb


def verify(path):
    expected = json.loads(path.with_suffix(".expected.json").read_text())
    mesh = load_glb(path, convert_coordinates=False)
    assert len(mesh.nodes) == len(expected)
    for node in mesh.nodes:
        record = expected[node.name]
        assert node.extras == record["props"], node.name
        assert bool(node.meshes) == record["mesh"], node.name
        assert (node.parent.name if node.parent else None) == record["parent"], node.name
        np.testing.assert_allclose(node.world_matrix, record["world_matrix"], atol=2e-6, rtol=0)
    print(f"PTC loader verified {len(expected)} GLB nodes")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
