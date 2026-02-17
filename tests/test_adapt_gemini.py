"""Tests for pipeline/adapt_gemini_output.py using production hybrid data."""

import json
import os
import pytest

from pipeline.adapt_gemini_output import (
    validate_gemini_json,
    adapt_walls,
    compute_bounds,
    compute_room_bounds,
    adapt_gemini_output,
)
from pipeline.generate_blender import generate_code


@pytest.fixture
def production_data():
    """Load the production hybrid variant JSON."""
    path = os.path.join(
        os.path.dirname(__file__), "..", "output", "variant_production_hybrid.json"
    )
    with open(path) as f:
        raw = json.load(f)
    return raw["result"]


# ── Validation ──────────────────────────────────────────────────────────


class TestValidation:
    def test_valid_production_data(self, production_data):
        issues = validate_gemini_json(production_data)
        assert issues == [], f"Unexpected issues: {issues}"

    def test_missing_walls_array(self):
        issues = validate_gemini_json({"rooms": []})
        assert any("walls" in i for i in issues)

    def test_empty_walls_array(self):
        issues = validate_gemini_json({"walls": []})
        assert any("empty" in i for i in issues)

    def test_missing_required_fields(self):
        data = {"walls": [{"id": "w1", "x1": 0}]}
        issues = validate_gemini_json(data)
        assert any("missing fields" in i for i in issues)

    def test_duplicate_ids(self):
        wall = {
            "id": "w1", "x1": 0, "y1": 0, "x2": 1, "y2": 0,
            "wall_type": "external", "thickness_m": 0.2,
        }
        data = {"walls": [wall, dict(wall)]}
        issues = validate_gemini_json(data)
        assert any("duplicate" in i for i in issues)

    def test_zero_length_wall(self):
        data = {"walls": [{
            "id": "w1", "x1": 5, "y1": 5, "x2": 5, "y2": 5,
            "wall_type": "external", "thickness_m": 0.2,
        }]}
        issues = validate_gemini_json(data)
        assert any("zero-length" in i for i in issues)

    def test_invalid_wall_type(self):
        data = {"walls": [{
            "id": "w1", "x1": 0, "y1": 0, "x2": 1, "y2": 0,
            "wall_type": "imaginary", "thickness_m": 0.2,
        }]}
        issues = validate_gemini_json(data)
        assert any("invalid wall_type" in i for i in issues)

    def test_invalid_thickness(self):
        data = {"walls": [{
            "id": "w1", "x1": 0, "y1": 0, "x2": 1, "y2": 0,
            "wall_type": "external", "thickness_m": -0.1,
        }]}
        issues = validate_gemini_json(data)
        assert any("invalid thickness" in i for i in issues)

    def test_non_numeric_coord(self):
        data = {"walls": [{
            "id": "w1", "x1": "abc", "y1": 0, "x2": 1, "y2": 0,
            "wall_type": "external", "thickness_m": 0.2,
        }]}
        issues = validate_gemini_json(data)
        assert any("not a number" in i for i in issues)


# ── Adaptation ──────────────────────────────────────────────────────────


class TestAdaptWalls:
    def test_adapted_format(self, production_data):
        walls = adapt_walls(production_data)
        assert len(walls) > 0

        for wall in walls:
            assert "name" in wall
            assert "x1" in wall and "y1" in wall
            assert "x2" in wall and "y2" in wall
            assert "thickness" in wall
            assert "wall_type" in wall
            assert "rooms" in wall
            assert isinstance(wall["rooms"], list)

    def test_no_openings_in_adapted(self, production_data):
        walls = adapt_walls(production_data)
        for wall in walls:
            assert "openings" not in wall

    def test_id_maps_to_name(self, production_data):
        walls = adapt_walls(production_data)
        # First wall in production data is wall_ext_left_bed2
        assert walls[0]["name"] == "wall_ext_left_bed2"

    def test_thickness_mapped(self, production_data):
        walls = adapt_walls(production_data)
        # External walls should have 0.2 thickness
        ext_wall = next(w for w in walls if w["wall_type"] == "external")
        assert ext_wall["thickness"] == 0.2

    def test_rooms_combined(self, production_data):
        walls = adapt_walls(production_data)
        # Find wall with both rooms_left and rooms_right
        # wall_int_bed2_top has rooms_left=BED 3, rooms_right=BED 2
        bed2_top = next(w for w in walls if w["name"] == "wall_int_bed2_top")
        assert "BED 3" in bed2_top["rooms"]
        assert "BED 2" in bed2_top["rooms"]
        assert len(bed2_top["rooms"]) == 2

    def test_null_rooms_filtered(self, production_data):
        walls = adapt_walls(production_data)
        # wall_ext_left_bed2 has rooms_left=null, rooms_right=BED 2
        ext_wall = next(w for w in walls if w["name"] == "wall_ext_left_bed2")
        assert ext_wall["rooms"] == ["BED 2"]

    def test_wall_count_matches(self, production_data):
        walls = adapt_walls(production_data)
        assert len(walls) == len(production_data["walls"])


# ── Bounds ──────────────────────────────────────────────────────────────


class TestBounds:
    def test_bounds_exclude_carport(self, production_data):
        bounds = compute_bounds(production_data)
        # CARPORT is at center (15.0, 10.0) — well outside main building
        # Main building should be roughly -0.6 to 7.5 in X, 0 to 22.5 in Y
        assert bounds["x_max"] <= 8.0, "Bounds should not include CARPORT x"
        assert bounds["x_min"] >= -1.0

    def test_bounds_cover_main_building(self, production_data):
        bounds = compute_bounds(production_data)
        # Bay window extends to x=-0.6
        assert bounds["x_min"] <= -0.6
        assert bounds["y_min"] <= 0.0
        assert bounds["x_max"] >= 7.5
        assert bounds["y_max"] >= 22.5


class TestRoomBounds:
    def test_all_referenced_rooms_have_bounds(self, production_data):
        room_bounds = compute_room_bounds(production_data)
        # Should have bounds for rooms referenced by walls
        assert "BED 2" in room_bounds
        assert "MASTER BED" in room_bounds
        assert "KITCHEN/DINING" in room_bounds

    def test_room_bounds_reasonable(self, production_data):
        room_bounds = compute_room_bounds(production_data)
        bed2 = room_bounds["BED 2"]
        # BED 2 walls: ext_left(0,0→0,5), int_top(0,5→4.4,5),
        # ext_right(4.4,7.5→4.4,0), ext_bottom(4.4,0→0,0)
        # y_max is 7.5 because wall_ext_bed2_right extends to y=7.5
        assert bed2["x_min"] == 0.0
        assert bed2["y_min"] == 0.0
        assert bed2["x_max"] == pytest.approx(4.4, abs=0.1)
        assert bed2["y_max"] == pytest.approx(7.5, abs=0.1)


# ── End-to-End ──────────────────────────────────────────────────────────


class TestEndToEnd:
    def test_full_pipeline(self, production_data):
        walls, bounds, room_bounds = adapt_gemini_output(production_data)
        assert len(walls) > 0
        assert "x_min" in bounds
        assert len(room_bounds) > 0

    def test_adapted_output_generates_valid_code(self, production_data):
        walls, bounds, _ = adapt_gemini_output(production_data)
        code = generate_code(walls, bounds, wall_height=2.7)
        assert isinstance(code, str)
        assert len(code) > 100
        # Should compile as valid Python
        compile(code, "<generated>", "exec")

    def test_adapted_output_generates_code_with_overlay(self, production_data):
        walls, bounds, _ = adapt_gemini_output(production_data)
        code = generate_code(
            walls, bounds, wall_height=2.7,
            floorplan_image_path="testing_samples/cropped.jpg"
        )
        assert "FloorplanOverlay" in code
        compile(code, "<generated>", "exec")

    def test_adapted_output_generates_code_with_calibrated_overlay(self, production_data):
        walls, bounds, _ = adapt_gemini_output(production_data)
        overlay_config = {
            "ppm": 78.0,
            "origin_col": 374,
            "origin_row": 1885,
            "image_width_px": 1822,
            "image_height_px": 2061,
        }
        code = generate_code(
            walls, bounds, wall_height=2.7,
            floorplan_image_path="testing_samples/cropped.jpg",
            overlay_config=overlay_config,
        )
        assert "FloorplanOverlay" in code
        # Should NOT contain UV flip code
        assert "uv_layer" not in code
        compile(code, "<generated>", "exec")
