"""
Format adapter: Gemini wall-direct output → generate_blender.py input.

Gemini now outputs walls as explicit segments (x1,y1,x2,y2) instead of
room rectangles. This module bridges that format to what generate_blender
expects.

Field mapping:
  Gemini id              → name
  x1,y1,x2,y2           → passthrough
  thickness_m            → thickness
  wall_type              → passthrough
  rooms_left+rooms_right → rooms (list, nulls filtered)
  openings               → dropped (all walls treated as solid)
"""

import math

REQUIRED_WALL_FIELDS = {"id", "x1", "y1", "x2", "y2", "wall_type", "thickness_m"}
VALID_WALL_TYPES = {"external", "internal"}


def validate_gemini_json(data):
    """Validate Gemini wall-direct JSON structure.

    Args:
        data: parsed JSON dict (the 'result' field from variant output)

    Returns:
        list of issue strings (empty = valid)
    """
    issues = []

    if not isinstance(data, dict):
        return ["Root is not a dict"]

    # Check walls array exists
    walls = data.get("walls")
    if not isinstance(walls, list):
        issues.append("Missing or invalid 'walls' array")
        return issues

    if len(walls) == 0:
        issues.append("'walls' array is empty")

    seen_ids = set()
    for i, wall in enumerate(walls):
        prefix = f"walls[{i}]"

        if not isinstance(wall, dict):
            issues.append(f"{prefix}: not a dict")
            continue

        # Required fields
        missing = REQUIRED_WALL_FIELDS - set(wall.keys())
        if missing:
            issues.append(f"{prefix}: missing fields {missing}")
            continue

        # Duplicate IDs
        wid = wall["id"]
        if wid in seen_ids:
            issues.append(f"{prefix}: duplicate id '{wid}'")
        seen_ids.add(wid)

        # Coordinates must be numbers
        for coord in ("x1", "y1", "x2", "y2"):
            if not isinstance(wall[coord], (int, float)):
                issues.append(f"{prefix}: '{coord}' is not a number")

        # Non-zero wall length
        try:
            dx = wall["x2"] - wall["x1"]
            dy = wall["y2"] - wall["y1"]
            length = math.sqrt(dx * dx + dy * dy)
            if length < 0.001:
                issues.append(f"{prefix} (id={wid}): zero-length wall")
        except (TypeError, KeyError):
            pass  # Already caught by coord check above

        # Valid wall type
        if wall.get("wall_type") not in VALID_WALL_TYPES:
            issues.append(f"{prefix} (id={wid}): invalid wall_type '{wall.get('wall_type')}'")

        # Thickness must be positive number
        t = wall.get("thickness_m")
        if not isinstance(t, (int, float)) or t <= 0:
            issues.append(f"{prefix} (id={wid}): invalid thickness_m '{t}'")

    # Check rooms array
    rooms = data.get("rooms")
    if rooms is not None and not isinstance(rooms, list):
        issues.append("'rooms' is present but not an array")

    return issues


def adapt_walls(data):
    """Convert Gemini wall-direct walls to generate_blender format.

    Args:
        data: parsed JSON dict with 'walls' array

    Returns:
        list of wall dicts with keys: name, x1, y1, x2, y2, thickness, wall_type, rooms
    """
    adapted = []
    for wall in data.get("walls", []):
        rooms = []
        if wall.get("rooms_left"):
            rooms.append(wall["rooms_left"])
        if wall.get("rooms_right"):
            rooms.append(wall["rooms_right"])

        adapted.append({
            "name": wall["id"],
            "x1": wall["x1"],
            "y1": wall["y1"],
            "x2": wall["x2"],
            "y2": wall["y2"],
            "thickness": wall["thickness_m"],
            "wall_type": wall["wall_type"],
            "rooms": rooms,
        })

    return adapted


def compute_bounds(data):
    """Compute building bounding box from wall endpoints.

    Excludes walls only touching rooms marked is_separate_structure.

    Args:
        data: parsed JSON dict with 'walls' and optionally 'rooms'

    Returns:
        dict with x_min, y_min, x_max, y_max
    """
    # Identify separate structure room names
    separate_names = set()
    for room in data.get("rooms", []):
        if room.get("is_separate_structure", False):
            separate_names.add(room["name"])

    x_min = float("inf")
    y_min = float("inf")
    x_max = float("-inf")
    y_max = float("-inf")

    for wall in data.get("walls", []):
        # Check if wall only references separate structures
        room_refs = []
        if wall.get("rooms_left"):
            room_refs.append(wall["rooms_left"])
        if wall.get("rooms_right"):
            room_refs.append(wall["rooms_right"])

        if room_refs and all(r in separate_names for r in room_refs):
            continue

        x_min = min(x_min, wall["x1"], wall["x2"])
        y_min = min(y_min, wall["y1"], wall["y2"])
        x_max = max(x_max, wall["x1"], wall["x2"])
        y_max = max(y_max, wall["y1"], wall["y2"])

    return {"x_min": x_min, "y_min": y_min, "x_max": x_max, "y_max": y_max}


def compute_room_bounds(data):
    """Compute per-room bounding boxes from walls referencing each room.

    Args:
        data: parsed JSON dict with 'walls'

    Returns:
        dict mapping room_name → {x_min, y_min, x_max, y_max}
    """
    room_points = {}  # room_name → list of (x, y)

    for wall in data.get("walls", []):
        rooms_for_wall = []
        if wall.get("rooms_left"):
            rooms_for_wall.append(wall["rooms_left"])
        if wall.get("rooms_right"):
            rooms_for_wall.append(wall["rooms_right"])

        for room_name in rooms_for_wall:
            if room_name not in room_points:
                room_points[room_name] = []
            room_points[room_name].append((wall["x1"], wall["y1"]))
            room_points[room_name].append((wall["x2"], wall["y2"]))

    room_bounds = {}
    for name, points in room_points.items():
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        room_bounds[name] = {
            "x_min": min(xs),
            "y_min": min(ys),
            "x_max": max(xs),
            "y_max": max(ys),
        }

    return room_bounds


def adapt_gemini_output(data):
    """Main entry point: adapt Gemini output for generate_blender.

    Args:
        data: parsed JSON dict (the 'result' field from variant output)

    Returns:
        tuple of (walls, bounds, room_bounds)
        - walls: list of dicts for generate_code()
        - bounds: building bounding box dict
        - room_bounds: dict mapping room_name → bounding box
    """
    walls = adapt_walls(data)
    bounds = compute_bounds(data)
    room_bounds = compute_room_bounds(data)
    return walls, bounds, room_bounds
