"""Tests for pipeline/validate_walls.py validation orchestrator."""

import json
import os
import pytest

from pipeline.validate_walls import (
    new_validation_report,
    new_iteration_report,
    add_issue,
    should_continue,
    generate_overview_camera_code,
    generate_room_camera_code,
    generate_cleanup_cameras_code,
    generate_add_wall_code,
    generate_remove_wall_code,
    generate_move_wall_code,
    build_full_scene_analysis_prompt,
    build_room_analysis_prompt,
    get_room_walls,
)
from pipeline.adapt_gemini_output import adapt_gemini_output


@pytest.fixture
def production_data():
    path = os.path.join(
        os.path.dirname(__file__), "..", "output", "variant_production_hybrid.json"
    )
    with open(path) as f:
        raw = json.load(f)
    return raw["result"]


@pytest.fixture
def adapted(production_data):
    walls, bounds, room_bounds = adapt_gemini_output(production_data)
    return walls, bounds, room_bounds


@pytest.fixture
def sample_bounds():
    return {"x_min": -0.6, "y_min": 0.0, "x_max": 7.5, "y_max": 22.5}


@pytest.fixture
def sample_wall():
    return {
        "name": "test_wall",
        "x1": 0.0, "y1": 0.0, "x2": 5.0, "y2": 0.0,
        "thickness": 0.2,
        "wall_type": "external",
        "rooms": ["BED 2"],
    }


# ── Report Structures ───────────────────────────────────────────────────


class TestReportStructures:
    def test_new_validation_report(self):
        report = new_validation_report()
        assert report["iterations"] == []
        assert report["final_status"] is None
        assert "started_at" in report

    def test_new_iteration_report(self):
        ir = new_iteration_report(1)
        assert ir["iteration"] == 1
        assert ir["issues"] == []
        assert ir["corrections_made"] == []

    def test_add_issue(self):
        ir = new_iteration_report(1)
        add_issue(ir, "missing_wall", "Wall W1 not visible", {"wall_name": "W1"}, "critical")
        assert len(ir["issues"]) == 1
        assert ir["issues"][0]["type"] == "missing_wall"
        assert ir["issues"][0]["severity"] == "critical"
        assert ir["issues"][0]["location"]["wall_name"] == "W1"

    def test_add_issue_default_severity(self):
        ir = new_iteration_report(1)
        add_issue(ir, "minor", "Small gap")
        assert ir["issues"][0]["severity"] == "warning"


class TestConvergence:
    def test_no_iterations(self):
        report = new_validation_report()
        cont, reason = should_continue(report)
        assert cont is True

    def test_max_iterations(self):
        report = new_validation_report()
        for i in range(5):
            ir = new_iteration_report(i + 1)
            add_issue(ir, "gap", "Still broken", severity="critical")
            report["iterations"].append(ir)
        cont, reason = should_continue(report)
        assert cont is False
        assert "max 5" in reason

    def test_no_critical_issues_passes(self):
        report = new_validation_report()
        ir = new_iteration_report(1)
        add_issue(ir, "minor", "Small thing", severity="warning")
        report["iterations"].append(ir)
        cont, reason = should_continue(report)
        assert cont is False
        assert report["final_status"] == "passed"

    def test_not_converging(self):
        report = new_validation_report()
        # Iteration 1: 2 critical issues
        ir1 = new_iteration_report(1)
        add_issue(ir1, "gap", "Gap 1", severity="critical")
        add_issue(ir1, "gap", "Gap 2", severity="critical")
        report["iterations"].append(ir1)
        # Iteration 2: still 2 critical issues (not improving)
        ir2 = new_iteration_report(2)
        add_issue(ir2, "gap", "Gap 1", severity="critical")
        add_issue(ir2, "gap", "Gap 3", severity="critical")
        report["iterations"].append(ir2)
        cont, reason = should_continue(report)
        assert cont is False
        assert "not converging" in reason

    def test_improving_continues(self):
        report = new_validation_report()
        # Iteration 1: 3 critical
        ir1 = new_iteration_report(1)
        for _ in range(3):
            add_issue(ir1, "gap", "Gap", severity="critical")
        report["iterations"].append(ir1)
        # Iteration 2: 1 critical (improving)
        ir2 = new_iteration_report(2)
        add_issue(ir2, "gap", "Gap", severity="critical")
        report["iterations"].append(ir2)
        cont, reason = should_continue(report)
        assert cont is True
        assert "1 critical" in reason


# ── Camera Code Generation ──────────────────────────────────────────────


class TestCameraCode:
    def test_overview_camera_compiles(self, sample_bounds):
        code = generate_overview_camera_code(sample_bounds)
        compile(code, "<overview_cam>", "exec")
        assert "OverviewCamera" in code
        assert "ORTHO" in code

    def test_room_camera_compiles(self):
        room_bounds = {"x_min": 0, "y_min": 0, "x_max": 4.4, "y_max": 5.0}
        code = generate_room_camera_code("BED 2", room_bounds)
        compile(code, "<room_cam>", "exec")
        assert "ValidationCam_BED_2" in code

    def test_room_camera_handles_special_chars(self):
        room_bounds = {"x_min": 0, "y_min": 13.8, "x_max": 7.5, "y_max": 16.8}
        code = generate_room_camera_code("KITCHEN/DINING", room_bounds)
        compile(code, "<room_cam>", "exec")
        assert "ValidationCam_KITCHEN_DINING" in code

    def test_room_camera_handles_apostrophe(self):
        room_bounds = {"x_min": 0, "y_min": 16.8, "x_max": 3.0, "y_max": 18.6}
        code = generate_room_camera_code("L'DRY", room_bounds)
        compile(code, "<room_cam>", "exec")
        assert "ValidationCam_LDRY" in code

    def test_cleanup_cameras_compiles(self):
        code = generate_cleanup_cameras_code()
        compile(code, "<cleanup>", "exec")
        assert "ValidationCam_" in code
        assert "OverviewCamera" in code


# ── Wall Code Generation ────────────────────────────────────────────────


class TestWallCode:
    def test_add_wall_compiles(self, sample_wall):
        code = generate_add_wall_code(sample_wall)
        compile(code, "<add_wall>", "exec")
        assert "test_wall" in code

    def test_add_wall_external_material(self, sample_wall):
        code = generate_add_wall_code(sample_wall)
        assert "ExternalWallMaterial" in code

    def test_add_wall_internal_material(self, sample_wall):
        sample_wall["wall_type"] = "internal"
        sample_wall["name"] = "wall_int_test"
        code = generate_add_wall_code(sample_wall)
        assert "WallMaterial" in code

    def test_remove_wall_compiles(self):
        code = generate_remove_wall_code("test_wall")
        compile(code, "<remove_wall>", "exec")
        assert "test_wall" in code

    def test_move_wall_compiles(self):
        code = generate_move_wall_code("test_wall", 0, 0, 5, 0, thickness=0.2)
        compile(code, "<move_wall>", "exec")
        # Should contain both remove and add logic
        assert "Removed wall" in code or "remove" in code.lower()
        assert "Added wall" in code or "add" in code.lower()

    def test_move_wall_default_thickness(self):
        code = generate_move_wall_code("test_wall", 0, 0, 5, 0)
        compile(code, "<move_wall>", "exec")

    def test_add_wall_with_production_walls(self, adapted):
        walls, _, _ = adapted
        for wall in walls[:5]:  # Test first 5
            code = generate_add_wall_code(wall)
            compile(code, f"<add_{wall['name']}>", "exec")


# ── Analysis Prompts ─────────────────────────────────────────────────────


class TestAnalysisPrompts:
    def test_full_scene_prompt(self, adapted):
        walls, bounds, _ = adapted
        prompt = build_full_scene_analysis_prompt(walls, bounds)
        assert "WALL VALIDATION" in prompt
        assert "COMPLETENESS" in prompt
        assert str(len(walls)) in prompt

    def test_room_analysis_prompt(self, adapted):
        walls, _, room_bounds = adapted
        room_walls = get_room_walls("BED 2", walls)
        prompt = build_room_analysis_prompt("BED 2", room_walls, room_bounds["BED 2"])
        assert "BED 2" in prompt
        assert "ENCLOSURE" in prompt

    def test_get_room_walls(self, adapted):
        walls, _, _ = adapted
        bed2_walls = get_room_walls("BED 2", walls)
        assert len(bed2_walls) > 0
        for w in bed2_walls:
            assert "BED 2" in w["rooms"]

    def test_get_room_walls_empty_for_unknown(self, adapted):
        walls, _, _ = adapted
        result = get_room_walls("NONEXISTENT_ROOM", walls)
        assert result == []

    def test_room_walls_coverage(self, adapted):
        walls, _, room_bounds = adapted
        # Every room with bounds should have at least 1 wall
        for room_name in room_bounds:
            room_walls = get_room_walls(room_name, walls)
            assert len(room_walls) > 0, f"Room '{room_name}' has bounds but no walls"
