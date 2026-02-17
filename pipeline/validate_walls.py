"""
Validation orchestrator: helper functions for recursive wall validation.

Does NOT call MCP directly. Produces:
  - Report structures for tracking validation iterations
  - Blender Python code strings for cameras and wall modifications
  - Analysis prompts for Claude's vision review

Claude drives the validation loop by calling these helpers and
executing the generated code via mcp__blender__execute_blender_code.
"""

import math
import time


# ── Report Structures ───────────────────────────────────────────────────


def new_validation_report():
    """Create a fresh validation report."""
    return {
        "started_at": time.time(),
        "iterations": [],
        "final_status": None,  # "passed" | "max_iterations" | "not_converging"
    }


def new_iteration_report(iteration_number):
    """Create a report for one validation iteration."""
    return {
        "iteration": iteration_number,
        "issues": [],
        "corrections_made": [],
        "timestamp": time.time(),
    }


def add_issue(report, issue_type, description, location=None, severity="warning"):
    """Add an issue to an iteration report.

    Args:
        report: iteration report dict
        issue_type: category string (e.g. "missing_wall", "misaligned", "extra_wall")
        description: human-readable description
        location: optional dict with spatial info (wall_name, coords, room, etc.)
        severity: "critical" | "warning" | "info"
    """
    report["issues"].append({
        "type": issue_type,
        "description": description,
        "location": location,
        "severity": severity,
    })


def should_continue(report):
    """Check if validation should continue iterating.

    Stops if:
      - Max 5 iterations reached
      - Latest iteration has no critical issues
      - Not improving over 2 consecutive iterations

    Returns:
        (bool, reason_string)
    """
    iterations = report["iterations"]

    if len(iterations) == 0:
        return True, "no iterations yet"

    if len(iterations) >= 5:
        report["final_status"] = "max_iterations"
        return False, "max 5 iterations reached"

    latest = iterations[-1]
    critical_count = sum(
        1 for i in latest["issues"] if i["severity"] == "critical"
    )

    if critical_count == 0:
        report["final_status"] = "passed"
        return False, "no critical issues remaining"

    # Check convergence over last 2 iterations
    if len(iterations) >= 2:
        prev = iterations[-2]
        prev_critical = sum(
            1 for i in prev["issues"] if i["severity"] == "critical"
        )
        if critical_count >= prev_critical:
            report["final_status"] = "not_converging"
            return False, f"not converging: {prev_critical} → {critical_count} critical issues"

    return True, f"{critical_count} critical issues remain"


# ── Blender Code Generators ─────────────────────────────────────────────


def generate_overview_camera_code(bounds):
    """Generate code to set up/activate the overview camera.

    Args:
        bounds: dict with x_min, y_min, x_max, y_max
    """
    cx = (bounds["x_min"] + bounds["x_max"]) / 2
    cy = (bounds["y_min"] + bounds["y_max"]) / 2
    bw = bounds["x_max"] - bounds["x_min"]
    bh = bounds["y_max"] - bounds["y_min"]
    cam_height = max(bw, bh) * 1.5
    ortho_scale = max(bw, bh) * 1.3

    return f'''import bpy

# Ensure OverviewCamera exists and is active
cam_obj = bpy.data.objects.get("OverviewCamera")
if cam_obj is None:
    bpy.ops.object.camera_add(location=({cx:.3f}, {cy:.3f}, {cam_height:.1f}))
    cam_obj = bpy.context.active_object
    cam_obj.name = "OverviewCamera"
    cam_obj.rotation_euler = (0, 0, 0)
    cam_obj.data.type = 'ORTHO'

cam_obj.location = ({cx:.3f}, {cy:.3f}, {cam_height:.1f})
cam_obj.data.ortho_scale = {ortho_scale:.3f}
bpy.context.scene.camera = cam_obj
print("OverviewCamera active")
'''


def generate_room_camera_code(room_name, room_bounds):
    """Generate code to create/position a camera over one room.

    Args:
        room_name: string room name
        room_bounds: dict with x_min, y_min, x_max, y_max
    """
    cx = (room_bounds["x_min"] + room_bounds["x_max"]) / 2
    cy = (room_bounds["y_min"] + room_bounds["y_max"]) / 2
    rw = room_bounds["x_max"] - room_bounds["x_min"]
    rh = room_bounds["y_max"] - room_bounds["y_min"]
    # Add padding and ensure minimum scale
    ortho_scale = max(rw, rh) * 1.5
    ortho_scale = max(ortho_scale, 2.0)
    cam_height = ortho_scale * 1.2

    safe_name = room_name.replace("'", "").replace("/", "_").replace(" ", "_")
    cam_name = f"ValidationCam_{safe_name}"

    return f'''import bpy

cam_obj = bpy.data.objects.get("{cam_name}")
if cam_obj is None:
    bpy.ops.object.camera_add(location=({cx:.3f}, {cy:.3f}, {cam_height:.1f}))
    cam_obj = bpy.context.active_object
    cam_obj.name = "{cam_name}"
    cam_obj.rotation_euler = (0, 0, 0)
    cam_obj.data.type = 'ORTHO'

cam_obj.location = ({cx:.3f}, {cy:.3f}, {cam_height:.1f})
cam_obj.data.ortho_scale = {ortho_scale:.3f}
bpy.context.scene.camera = cam_obj
print("Camera set to {cam_name}")
'''


def generate_cleanup_cameras_code():
    """Generate code to delete all ValidationCam_* objects and reset to OverviewCamera."""
    return '''import bpy

# Delete all validation cameras
to_delete = [obj for obj in bpy.data.objects if obj.name.startswith("ValidationCam_")]
for obj in to_delete:
    bpy.data.objects.remove(obj, do_unlink=True)

# Reset to OverviewCamera
overview = bpy.data.objects.get("OverviewCamera")
if overview:
    bpy.context.scene.camera = overview

print(f"Cleaned up {len(to_delete)} validation cameras")
'''


def generate_add_wall_code(wall, wall_height=2.7):
    """Generate self-contained code to add one wall to the scene.

    Inlines the wall creation logic since Blender doesn't persist function
    definitions between MCP calls.

    Args:
        wall: dict with name, x1, y1, x2, y2, thickness, wall_type
        wall_height: height in metres
    """
    name = wall["name"]
    x1, y1 = wall["x1"], wall["y1"]
    x2, y2 = wall["x2"], wall["y2"]
    thickness = wall["thickness"]
    wall_type = wall["wall_type"]

    return f'''import bpy
import math

x1, y1 = {x1:.3f}, {y1:.3f}
x2, y2 = {x2:.3f}, {y2:.3f}
dx = x2 - x1
dy = y2 - y1
length = math.sqrt(dx * dx + dy * dy)
if length < 0.001:
    print("ERROR: zero-length wall")
else:
    angle = math.atan2(dy, dx)
    cx = (x1 + x2) / 2
    cy = (y1 + y2) / 2
    cz = {wall_height:.1f} / 2

    bpy.ops.mesh.primitive_cube_add(size=1, location=(cx, cy, cz))
    obj = bpy.context.active_object
    obj.name = "{name}"
    obj.scale = (length, {thickness:.3f}, {wall_height:.1f})
    obj.rotation_euler = (0, 0, angle)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

    mat_name = "ExternalWallMaterial" if "{wall_type}" == "external" else "WallMaterial"
    mat = bpy.data.materials.get(mat_name)
    if mat:
        obj.data.materials.append(mat)

    print("Added wall: {name}")
'''


def generate_remove_wall_code(wall_name):
    """Generate code to delete one wall object from the scene."""
    return f'''import bpy

obj = bpy.data.objects.get("{wall_name}")
if obj:
    bpy.data.objects.remove(obj, do_unlink=True)
    print("Removed wall: {wall_name}")
else:
    print("Wall not found: {wall_name}")
'''


def generate_move_wall_code(wall_name, new_x1, new_y1, new_x2, new_y2,
                             thickness=None, wall_height=2.7):
    """Generate code to move a wall by removing and recreating it.

    Args:
        wall_name: name of wall to move
        new_x1, new_y1, new_x2, new_y2: new endpoint coordinates
        thickness: wall thickness (defaults to 0.2 if not specified)
        wall_height: wall height in metres
    """
    if thickness is None:
        thickness = 0.2

    wall = {
        "name": wall_name,
        "x1": new_x1, "y1": new_y1,
        "x2": new_x2, "y2": new_y2,
        "thickness": thickness,
        "wall_type": "external" if "ext" in wall_name else "internal",
    }

    remove_code = generate_remove_wall_code(wall_name)
    add_code = generate_add_wall_code(wall, wall_height)

    # Combine into single script (strip duplicate imports)
    combined = remove_code + "\n" + add_code.replace("import bpy\nimport math\n", "")
    return combined


# ── Analysis Prompts ─────────────────────────────────────────────────────


def build_full_scene_analysis_prompt(walls, bounds):
    """Build reference text for Claude when analyzing full top-down screenshot.

    Args:
        walls: list of adapted wall dicts
        bounds: building bounding box

    Returns:
        string prompt with wall inventory and what to check
    """
    bw = bounds["x_max"] - bounds["x_min"]
    bh = bounds["y_max"] - bounds["y_min"]

    ext_walls = [w for w in walls if w["wall_type"] == "external"]
    int_walls = [w for w in walls if w["wall_type"] == "internal"]

    wall_list = ""
    for w in walls:
        dx = w["x2"] - w["x1"]
        dy = w["y2"] - w["y1"]
        length = math.sqrt(dx * dx + dy * dy)
        wall_list += (
            f"  {w['name']}: ({w['x1']:.1f},{w['y1']:.1f})->({w['x2']:.1f},{w['y2']:.1f}) "
            f"len={length:.1f}m type={w['wall_type']} rooms={w.get('rooms', [])}\n"
        )

    return f"""WALL VALIDATION — Full Scene Analysis
Building bounds: {bw:.1f}m x {bh:.1f}m (x: {bounds['x_min']:.1f} to {bounds['x_max']:.1f}, y: {bounds['y_min']:.1f} to {bounds['y_max']:.1f})
Total walls: {len(walls)} ({len(ext_walls)} external, {len(int_walls)} internal)

Expected walls:
{wall_list}
Check for:
1. COMPLETENESS: Are all {len(walls)} walls visible? Any missing segments?
2. ALIGNMENT: Do walls align with the floorplan overlay underneath?
3. PERIMETER: Is the building perimeter fully enclosed (no gaps)?
4. EXTRAS: Any walls that don't match the expected list?
5. SCALE: Do wall proportions match the expected dimensions?

Report each issue with: type, description, wall_name(s), severity (critical/warning/info).
"""


def build_room_analysis_prompt(room_name, room_walls, room_bounds):
    """Build reference text for per-room close-up analysis.

    Args:
        room_name: name of room being analyzed
        room_walls: list of wall dicts touching this room
        room_bounds: dict with x_min, y_min, x_max, y_max

    Returns:
        string prompt
    """
    rw = room_bounds["x_max"] - room_bounds["x_min"]
    rh = room_bounds["y_max"] - room_bounds["y_min"]

    wall_list = ""
    for w in room_walls:
        dx = w["x2"] - w["x1"]
        dy = w["y2"] - w["y1"]
        length = math.sqrt(dx * dx + dy * dy)
        wall_list += (
            f"  {w['name']}: ({w['x1']:.1f},{w['y1']:.1f})->({w['x2']:.1f},{w['y2']:.1f}) "
            f"len={length:.1f}m\n"
        )

    return f"""WALL VALIDATION — Room Close-Up: {room_name}
Room bounds: {rw:.1f}m x {rh:.1f}m
Walls touching this room ({len(room_walls)}):
{wall_list}
Check for:
1. ENCLOSURE: Is the room fully enclosed by walls?
2. CORNERS: Do wall endpoints meet at corners (no gaps)?
3. ALIGNMENT: Do walls align with the floorplan overlay?
4. SPURIOUS: Any extra walls inside the room that shouldn't be there?

Report each issue with: type, description, wall_name(s), severity.
"""


def get_room_walls(room_name, walls):
    """Filter walls by room reference.

    Args:
        room_name: room to filter for
        walls: list of adapted wall dicts (with 'rooms' list)

    Returns:
        list of wall dicts that reference this room
    """
    return [w for w in walls if room_name in w.get("rooms", [])]
