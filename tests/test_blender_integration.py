"""Integration tests for the Blender code generation pipeline.

Includes:
- Pure Python tests (pytest) that validate generated code syntax
- A convenience function to produce a full Blender test script
  for execution via MCP execute_blender_code
"""

import json
import os

import pytest

from pipeline.compute_walls import compute_walls
from pipeline.generate_blender import generate_code


SCHEMAS_DIR = os.path.join(os.path.dirname(__file__), "..", "schemas")
SAMPLES_DIR = os.path.join(os.path.dirname(__file__), "..", "testing_samples")


# ── Code generation validation (pure Python, no Blender) ──────

def test_generate_code_valid_python(example_floorplan):
    walls, bounds = compute_walls(example_floorplan)
    code = generate_code(walls, bounds)
    compile(code, "<generated>", "exec")


def test_generate_code_with_image_valid_python(example_floorplan):
    walls, bounds = compute_walls(example_floorplan)
    code = generate_code(walls, bounds,
                         floorplan_image_path="/tmp/test_floorplan.jpg")
    compile(code, "<generated>", "exec")
    assert "FloorplanOverlay" in code
    assert "FloorplanMaterial" in code
    assert "bmesh" in code


def test_generate_code_without_image_no_overlay(example_floorplan):
    walls, bounds = compute_walls(example_floorplan)
    code = generate_code(walls, bounds)
    assert "FloorplanOverlay" not in code
    assert "FloorplanMaterial" not in code


def test_generate_code_thorough_clearing(example_floorplan):
    walls, bounds = compute_walls(example_floorplan)
    code = generate_code(walls, bounds)
    assert "bpy.data.meshes" in code
    assert "bpy.data.materials" in code
    assert "bpy.data.images" in code


def test_generate_code_wall_count(example_floorplan):
    walls, bounds = compute_walls(example_floorplan)
    code = generate_code(walls, bounds)
    assert f"SUCCESS: {len(walls)} walls created" in code


# ── Full Blender integration script generator ─────────────────

def generate_blender_test_script(floorplan_path=None, image_path=None):
    """Generate a complete Blender Python script for integration testing.

    The script clears the scene, builds walls, optionally places the
    floorplan image, and runs assertions inside Blender.

    Args:
        floorplan_path: path to floorplan JSON (defaults to example)
        image_path: optional path to floorplan image for overlay

    Returns:
        Python code string ready for execute_blender_code
    """
    if floorplan_path is None:
        floorplan_path = os.path.join(SCHEMAS_DIR, "example_floorplan.json")

    with open(floorplan_path) as f:
        floorplan_data = json.load(f)

    walls, bounds = compute_walls(floorplan_data)
    code = generate_code(walls, bounds, floorplan_image_path=image_path)

    # Append verification assertions
    num_walls = len(walls)
    num_external = len([w for w in walls if w["wall_type"] == "external"])
    has_overlay = image_path is not None

    verification = f'''

# ========================================
# Integration test assertions
# ========================================
wall_objects = [o for o in bpy.data.objects if o.name.startswith("wall_")]
print(f"Wall objects: {{len(wall_objects)}}")
assert len(wall_objects) == {num_walls}, \\
    f"Expected {num_walls} walls, got {{len(wall_objects)}}"

ext_walls = [o for o in wall_objects if "ext" in o.name or "carport" in o.name]
print(f"External wall objects: {{len(ext_walls)}}")
assert len(ext_walls) >= {num_external}, \\
    f"Expected >={num_external} external walls, got {{len(ext_walls)}}"

assert "Floor" in bpy.data.objects, "Floor plane missing"
assert "OverviewCamera" in bpy.data.objects, "Camera missing"
assert "Sun" in bpy.data.objects, "Sun light missing"
'''

    if has_overlay:
        verification += '''
assert "FloorplanOverlay" in bpy.data.objects, "Floorplan overlay missing"
print("Floorplan overlay: present")
'''

    verification += '''
print("ALL INTEGRATION CHECKS PASSED")
'''

    return code + verification
