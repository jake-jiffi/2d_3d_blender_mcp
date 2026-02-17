"""Unit tests for pipeline/compute_walls.py"""

import pytest
from pipeline.compute_walls import (
    extract_edges,
    find_shared_segments,
    subtract_shared_from_edge,
    is_exterior_edge,
    compute_walls,
    TOLERANCE,
)


# ── extract_edges ──────────────────────────────────────────────

def test_extract_edges_single_room():
    rooms = [{"name": "A", "x_min_m": 1.0, "y_min_m": 2.0,
              "width_m": 3.0, "depth_m": 4.0}]
    edges = extract_edges(rooms)
    assert len(edges) == 4

    by_side = {e["side"]: e for e in edges}
    assert by_side["bottom"] == {"axis": "h", "coord": 2.0, "start": 1.0,
                                  "end": 4.0, "room": "A", "side": "bottom"}
    assert by_side["top"] == {"axis": "h", "coord": 6.0, "start": 1.0,
                               "end": 4.0, "room": "A", "side": "top"}
    assert by_side["left"] == {"axis": "v", "coord": 1.0, "start": 2.0,
                                "end": 6.0, "room": "A", "side": "left"}
    assert by_side["right"] == {"axis": "v", "coord": 4.0, "start": 2.0,
                                 "end": 6.0, "room": "A", "side": "right"}


def test_extract_edges_skips_separate_structures():
    rooms = [
        {"name": "Main", "x_min_m": 0, "y_min_m": 0, "width_m": 5, "depth_m": 5},
        {"name": "Shed", "x_min_m": 10, "y_min_m": 0, "width_m": 3, "depth_m": 3,
         "is_separate_structure": True},
    ]
    edges = extract_edges(rooms)
    assert all(e["room"] == "Main" for e in edges)
    assert len(edges) == 4


def test_extract_edges_count(main_rooms):
    edges = extract_edges(main_rooms)
    assert len(edges) == len(main_rooms) * 4


# ── find_shared_segments ──────────────────────────────────────

def test_shared_segments_two_adjacent_rooms():
    rooms = [
        {"name": "A", "x_min_m": 0, "y_min_m": 0, "width_m": 3, "depth_m": 4},
        {"name": "B", "x_min_m": 3, "y_min_m": 0, "width_m": 3, "depth_m": 4},
    ]
    edges = extract_edges(rooms)
    shared = find_shared_segments(edges)
    assert len(shared) == 1
    seg = shared[0]
    assert seg["axis"] == "v"
    assert abs(seg["coord"] - 3.0) < TOLERANCE
    assert abs(seg["start"] - 0.0) < TOLERANCE
    assert abs(seg["end"] - 4.0) < TOLERANCE
    assert set(seg["rooms"]) == {"A", "B"}


def test_shared_segments_stacked_rooms():
    rooms = [
        {"name": "A", "x_min_m": 0, "y_min_m": 0, "width_m": 4, "depth_m": 3},
        {"name": "B", "x_min_m": 0, "y_min_m": 3, "width_m": 4, "depth_m": 3},
    ]
    edges = extract_edges(rooms)
    shared = find_shared_segments(edges)
    assert len(shared) == 1
    seg = shared[0]
    assert seg["axis"] == "h"
    assert abs(seg["coord"] - 3.0) < TOLERANCE
    assert abs(seg["start"] - 0.0) < TOLERANCE
    assert abs(seg["end"] - 4.0) < TOLERANCE


def test_shared_segments_partial_overlap():
    rooms = [
        {"name": "A", "x_min_m": 0, "y_min_m": 0, "width_m": 4, "depth_m": 3},
        {"name": "B", "x_min_m": 2, "y_min_m": 3, "width_m": 4, "depth_m": 3},
    ]
    edges = extract_edges(rooms)
    shared = find_shared_segments(edges)
    assert len(shared) == 1
    seg = shared[0]
    assert abs(seg["start"] - 2.0) < TOLERANCE
    assert abs(seg["end"] - 4.0) < TOLERANCE


def test_shared_segments_no_overlap():
    """Rooms side by side with no shared edge."""
    rooms = [
        {"name": "A", "x_min_m": 0, "y_min_m": 0, "width_m": 3, "depth_m": 3},
        {"name": "B", "x_min_m": 5, "y_min_m": 0, "width_m": 3, "depth_m": 3},
    ]
    edges = extract_edges(rooms)
    shared = find_shared_segments(edges)
    assert len(shared) == 0


# ── subtract_shared_from_edge ─────────────────────────────────

def test_subtract_shared_basic():
    edge = {"axis": "h", "coord": 5.0, "start": 0.0, "end": 10.0,
            "room": "A", "side": "top"}
    shared = [{"axis": "h", "coord": 5.0, "start": 2.0, "end": 5.0},
              {"axis": "h", "coord": 5.0, "start": 7.0, "end": 9.0}]
    remaining = subtract_shared_from_edge(edge, shared)
    assert len(remaining) == 3
    assert abs(remaining[0][0] - 0.0) < TOLERANCE
    assert abs(remaining[0][1] - 2.0) < TOLERANCE
    assert abs(remaining[1][0] - 5.0) < TOLERANCE
    assert abs(remaining[1][1] - 7.0) < TOLERANCE
    assert abs(remaining[2][0] - 9.0) < TOLERANCE
    assert abs(remaining[2][1] - 10.0) < TOLERANCE


def test_subtract_shared_full_coverage():
    """Shared segment covers the entire edge."""
    edge = {"axis": "v", "coord": 3.0, "start": 0.0, "end": 4.0,
            "room": "A", "side": "right"}
    shared = [{"axis": "v", "coord": 3.0, "start": 0.0, "end": 4.0}]
    remaining = subtract_shared_from_edge(edge, shared)
    assert len(remaining) == 0


# ── is_exterior_edge ──────────────────────────────────────────

def test_is_exterior_edge_exposed():
    """L-shaped layout: Room A's right edge below Room B is exposed."""
    rooms = [
        {"name": "A", "x_min_m": 0, "y_min_m": 0, "width_m": 5, "depth_m": 5},
        {"name": "B", "x_min_m": 5, "y_min_m": 3, "width_m": 3, "depth_m": 5},
    ]
    edge = {"axis": "v", "coord": 5.0, "start": 0.0, "end": 5.0,
            "room": "A", "side": "right"}
    # After shared subtraction, remaining segment is y=0..3 (below Room B)
    assert is_exterior_edge(edge, 0.0, 3.0, rooms) is True


def test_is_exterior_edge_covered():
    """Room on the other side means the edge is internal."""
    rooms = [
        {"name": "A", "x_min_m": 0, "y_min_m": 0, "width_m": 3, "depth_m": 3},
        {"name": "B", "x_min_m": 3, "y_min_m": 0, "width_m": 3, "depth_m": 3},
        {"name": "C", "x_min_m": 0, "y_min_m": 3, "width_m": 3, "depth_m": 3},
    ]
    edge = {"axis": "h", "coord": 3.0, "start": 0.0, "end": 3.0,
            "room": "A", "side": "top"}
    # Room C is directly above A — the exterior side (y+epsilon) is covered
    assert is_exterior_edge(edge, 0.0, 3.0, rooms) is False


def test_is_exterior_edge_bottom_exposed():
    """Bottom edge of a room at the building base is exterior."""
    rooms = [
        {"name": "A", "x_min_m": 0, "y_min_m": 0, "width_m": 5, "depth_m": 5},
    ]
    edge = {"axis": "h", "coord": 0.0, "start": 0.0, "end": 5.0,
            "room": "A", "side": "bottom"}
    assert is_exterior_edge(edge, 0.0, 5.0, rooms) is True


def test_is_exterior_edge_left_exposed():
    """Left edge with nothing to the left is exterior."""
    rooms = [
        {"name": "A", "x_min_m": 2, "y_min_m": 0, "width_m": 3, "depth_m": 3},
    ]
    edge = {"axis": "v", "coord": 2.0, "start": 0.0, "end": 3.0,
            "room": "A", "side": "left"}
    assert is_exterior_edge(edge, 0.0, 3.0, rooms) is True


# ── compute_walls (full pipeline) ─────────────────────────────

def test_compute_walls_total_count(example_floorplan):
    walls, bounds = compute_walls(example_floorplan)
    assert len(walls) == 65


def test_compute_walls_external_count(example_floorplan):
    walls, _ = compute_walls(example_floorplan)
    external = [w for w in walls if w["wall_type"] == "external"]
    assert len(external) >= 30, f"Expected >=30 external walls, got {len(external)}"


def test_compute_walls_known_exterior_edges(example_floorplan):
    """Previously misclassified walls should now be external."""
    walls, _ = compute_walls(example_floorplan)
    by_name = {w["name"]: w for w in walls}

    # Deck South right edge (x=8.5)
    assert by_name["wall_ext_026"]["wall_type"] == "external"
    # Entry right edge (x=7.5)
    assert by_name["wall_ext_027"]["wall_type"] == "external"
    # Bed 3 right edge (x=3.4)
    assert by_name["wall_ext_030"]["wall_type"] == "external"
    # Bath right edge (x=3.3)
    assert by_name["wall_ext_032"]["wall_type"] == "external"
    # Living top edge (y=11.9)
    assert by_name["wall_ext_036"]["wall_type"] == "external"
    # Living right edge above CED (x=7.4)
    assert by_name["wall_ext_038"]["wall_type"] == "external"
    # CED bottom edge
    assert by_name["wall_ext_039"]["wall_type"] == "external"
    # Dining right edge (x=7.9)
    assert by_name["wall_ext_051"]["wall_type"] == "external"
    # Deck North right edge (x=8.5)
    assert by_name["wall_ext_061"]["wall_type"] == "external"


def test_compute_walls_shared_walls_still_internal(example_floorplan):
    """Shared walls between adjacent rooms should remain internal."""
    walls, _ = compute_walls(example_floorplan)
    by_name = {w["name"]: w for w in walls}

    # Bed 2 / Bed 3 shared wall
    assert by_name["wall_int_001"]["wall_type"] == "internal"
    assert len(by_name["wall_int_001"]["rooms"]) == 2
    # Kitchen / Dining shared wall
    assert by_name["wall_int_014"]["wall_type"] == "internal"
    # ENS / WIR shared wall
    assert by_name["wall_int_019"]["wall_type"] == "internal"


def test_compute_walls_carport_all_external(example_floorplan):
    walls, _ = compute_walls(example_floorplan)
    carport_walls = [w for w in walls if "carport" in w["name"]]
    assert len(carport_walls) == 4
    assert all(w["wall_type"] == "external" for w in carport_walls)


def test_compute_walls_bounds(example_floorplan):
    _, bounds = compute_walls(example_floorplan)
    assert bounds["x_min"] == 0.0
    assert bounds["y_min"] == 0.0
    assert abs(bounds["x_max"] - 13.7) < TOLERANCE
    assert abs(bounds["y_max"] - 21.1) < TOLERANCE
