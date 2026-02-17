"""
Stage 2: Compute wall segments from room rectangles.

Input:  Floorplan JSON with rooms as axis-aligned rectangles
Output: List of wall segments with position, thickness, type
"""

EXTERNAL_WALL_THICKNESS = 0.15
INTERNAL_WALL_THICKNESS = 0.10
TOLERANCE = 0.05  # metres — matching tolerance for shared edges
EPSILON = 0.01  # metres — offset for exterior-side sampling


def extract_edges(rooms):
    """Extract 4 edges from each room rectangle.

    Each edge is a dict with:
      - axis: 'h' (horizontal, constant y) or 'v' (vertical, constant x)
      - coord: the constant coordinate value
      - start: start of the varying coordinate
      - end: end of the varying coordinate
      - room: room name
      - side: 'bottom', 'top', 'left', 'right'
    """
    edges = []
    for room in rooms:
        if room.get("is_separate_structure", False):
            continue

        name = room["name"]
        x0 = room["x_min_m"]
        y0 = room["y_min_m"]
        w = room["width_m"]
        d = room["depth_m"]
        x1 = x0 + w
        y1 = y0 + d

        # Bottom edge: horizontal at y0, from x0 to x1
        edges.append({"axis": "h", "coord": y0, "start": x0, "end": x1, "room": name, "side": "bottom"})
        # Top edge: horizontal at y1, from x0 to x1
        edges.append({"axis": "h", "coord": y1, "start": x0, "end": x1, "room": name, "side": "top"})
        # Left edge: vertical at x0, from y0 to y1
        edges.append({"axis": "v", "coord": x0, "start": y0, "end": y1, "room": name, "side": "left"})
        # Right edge: vertical at x1, from y0 to y1
        edges.append({"axis": "v", "coord": x1, "start": y0, "end": y1, "room": name, "side": "right"})

    return edges


def find_shared_segments(edges):
    """Find overlapping edge pairs that represent shared walls.

    Returns a list of shared segments, each with:
      - axis, coord, start, end (the overlapping portion)
      - rooms: list of room names sharing this edge
    """
    from collections import defaultdict

    # Group edges by (axis, rounded coord)
    groups = defaultdict(list)
    for edge in edges:
        key = (edge["axis"], round(edge["coord"] / TOLERANCE) * TOLERANCE)
        groups[key].append(edge)

    shared = []
    processed_pairs = set()

    for key, group in groups.items():
        if len(group) < 2:
            continue

        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                e1, e2 = group[i], group[j]

                # Skip if same room
                if e1["room"] == e2["room"]:
                    continue

                # Skip if same side (e.g., two rooms' "bottom" edges at same y
                # doesn't mean they share a wall — they could be side by side)
                # Shared walls are opposite sides: one room's "top" meets another's "bottom",
                # or one room's "right" meets another's "left"
                opposite_pairs = {("bottom", "top"), ("top", "bottom"), ("left", "right"), ("right", "left")}
                if (e1["side"], e2["side"]) not in opposite_pairs:
                    continue

                # Check overlap in the varying coordinate
                overlap_start = max(e1["start"], e2["start"])
                overlap_end = min(e1["end"], e2["end"])

                if overlap_end - overlap_start > TOLERANCE:
                    pair_key = tuple(sorted([e1["room"], e2["room"]])) + (key,)
                    if pair_key not in processed_pairs:
                        processed_pairs.add(pair_key)
                        shared.append({
                            "axis": key[0],
                            "coord": (e1["coord"] + e2["coord"]) / 2,
                            "start": overlap_start,
                            "end": overlap_end,
                            "rooms": [e1["room"], e2["room"]]
                        })

    return shared


def compute_building_bounds(rooms):
    """Compute the bounding box of all non-separate rooms."""
    x_min = float("inf")
    y_min = float("inf")
    x_max = float("-inf")
    y_max = float("-inf")

    for room in rooms:
        if room.get("is_separate_structure", False):
            continue
        x0 = room["x_min_m"]
        y0 = room["y_min_m"]
        x1 = x0 + room["width_m"]
        y1 = y0 + room["depth_m"]
        x_min = min(x_min, x0)
        y_min = min(y_min, y0)
        x_max = max(x_max, x1)
        y_max = max(y_max, y1)

    return {"x_min": x_min, "y_min": y_min, "x_max": x_max, "y_max": y_max}


def is_exterior_edge(edge, seg_start, seg_end, rooms):
    """Check if a non-shared edge segment is exposed to the building exterior.

    Samples a point slightly outside the edge on its exterior side.
    If no room covers that point, the edge is an exterior wall.
    """
    mid = (seg_start + seg_end) / 2

    if edge["side"] == "bottom":
        sx, sy = mid, edge["coord"] - EPSILON
    elif edge["side"] == "top":
        sx, sy = mid, edge["coord"] + EPSILON
    elif edge["side"] == "left":
        sx, sy = edge["coord"] - EPSILON, mid
    elif edge["side"] == "right":
        sx, sy = edge["coord"] + EPSILON, mid
    else:
        return False

    for room in rooms:
        if room.get("is_separate_structure", False):
            continue
        rx0 = room["x_min_m"]
        ry0 = room["y_min_m"]
        rx1 = rx0 + room["width_m"]
        ry1 = ry0 + room["depth_m"]
        if rx0 <= sx <= rx1 and ry0 <= sy <= ry1:
            return False

    return True


def subtract_shared_from_edge(edge, shared_segments):
    """Remove shared portions from an edge, returning remaining segments."""
    remaining = [(edge["start"], edge["end"])]

    for seg in shared_segments:
        if seg["axis"] != edge["axis"]:
            continue
        if abs(seg["coord"] - edge["coord"]) > TOLERANCE:
            continue

        new_remaining = []
        for r_start, r_end in remaining:
            # Subtract the shared segment
            if seg["end"] <= r_start + TOLERANCE or seg["start"] >= r_end - TOLERANCE:
                # No overlap
                new_remaining.append((r_start, r_end))
            else:
                # Split
                if seg["start"] > r_start + TOLERANCE:
                    new_remaining.append((r_start, seg["start"]))
                if seg["end"] < r_end - TOLERANCE:
                    new_remaining.append((seg["end"], r_end))
        remaining = new_remaining

    return remaining


def compute_walls(floorplan_data):
    """Main function: compute wall segments from floorplan JSON.

    Returns list of wall dicts:
      - x1, y1, x2, y2: wall centerline endpoints
      - thickness: wall thickness in metres
      - wall_type: 'external' or 'internal'
      - name: descriptive wall name
    """
    rooms = floorplan_data["rooms"]

    # Separate main building rooms and separate structures
    main_rooms = [r for r in rooms if not r.get("is_separate_structure", False)]
    separate_rooms = [r for r in rooms if r.get("is_separate_structure", False)]

    edges = extract_edges(main_rooms)
    shared = find_shared_segments(edges)
    bounds = compute_building_bounds(main_rooms)

    walls = []
    wall_id = 0

    # Internal walls from shared segments
    for seg in shared:
        wall_id += 1
        if seg["axis"] == "h":
            walls.append({
                "x1": seg["start"], "y1": seg["coord"],
                "x2": seg["end"], "y2": seg["coord"],
                "thickness": INTERNAL_WALL_THICKNESS,
                "wall_type": "internal",
                "name": f"wall_int_{wall_id:03d}",
                "rooms": seg["rooms"]
            })
        else:
            walls.append({
                "x1": seg["coord"], "y1": seg["start"],
                "x2": seg["coord"], "y2": seg["end"],
                "thickness": INTERNAL_WALL_THICKNESS,
                "wall_type": "internal",
                "name": f"wall_int_{wall_id:03d}",
                "rooms": seg["rooms"]
            })

    # External and remaining non-shared walls
    for edge in edges:
        remaining = subtract_shared_from_edge(edge, shared)

        for seg_start, seg_end in remaining:
            if seg_end - seg_start < TOLERANCE:
                continue

            wall_id += 1
            exterior = is_exterior_edge(edge, seg_start, seg_end, main_rooms)
            thickness = EXTERNAL_WALL_THICKNESS if exterior else INTERNAL_WALL_THICKNESS
            wtype = "external" if exterior else "internal"

            if edge["axis"] == "h":
                walls.append({
                    "x1": seg_start, "y1": edge["coord"],
                    "x2": seg_end, "y2": edge["coord"],
                    "thickness": thickness,
                    "wall_type": wtype,
                    "name": f"wall_{wtype[:3]}_{wall_id:03d}",
                    "rooms": [edge["room"]]
                })
            else:
                walls.append({
                    "x1": edge["coord"], "y1": seg_start,
                    "x2": edge["coord"], "y2": seg_end,
                    "thickness": thickness,
                    "wall_type": wtype,
                    "name": f"wall_{wtype[:3]}_{wall_id:03d}",
                    "rooms": [edge["room"]]
                })

    # Separate structures (all walls are external)
    for room in separate_rooms:
        x0 = room["x_min_m"]
        y0 = room["y_min_m"]
        x1 = x0 + room["width_m"]
        y1 = y0 + room["depth_m"]

        for label, sx, sy, ex, ey in [
            ("bottom", x0, y0, x1, y0),
            ("top", x0, y1, x1, y1),
            ("left", x0, y0, x0, y1),
            ("right", x1, y0, x1, y1),
        ]:
            wall_id += 1
            walls.append({
                "x1": sx, "y1": sy, "x2": ex, "y2": ey,
                "thickness": EXTERNAL_WALL_THICKNESS,
                "wall_type": "external",
                "name": f"wall_{room['name'].lower().replace(' ', '_')}_{label}",
                "rooms": [room["name"]]
            })

    return walls, bounds
