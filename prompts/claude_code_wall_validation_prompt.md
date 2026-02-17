# Claude Code Prompt: Recursive Wall Validation Pipeline

## Context

You are working in a floor plan to 3D pipeline located at the project root. The pipeline works as follows:

1. A 2D floor plan image is analyzed by Gemini vision using the prompt in `prompts/gemini_floorplan_prompt.md`
2. Gemini outputs structured JSON matching `schemas/floorplan_schema.json` — containing rooms (position, dimensions), doors, windows, and scale metadata
3. `pipeline/compute_walls.py` transforms the room data into wall segments with coordinates, thickness, and classification (internal/external)
4. `pipeline/generate_blender.py` produces executable Blender Python code that creates the walls, places the floor plan image as a semi-transparent overlay at z=0.001, sets up an orthographic top-down camera, and applies materials
5. The generated code is sent to the Blender MCP server (`addon.py` running on localhost:9876) via the `execute_code` command

The Blender MCP also exposes a `get_viewport_screenshot` command that captures the 3D viewport and returns the image filepath.

## Your Task

Implement a recursive vision-based wall validation system. The goal is to generate the 3D walls from the floor plan JSON, then use AI vision to verify — from a top-down orthographic view — that every wall in the determination matches the floor plan overlay exactly. No walls should be missing, no extra walls should exist, and wall positions/lengths must align with the floor plan image underneath.

### Critical Rule: Solid Enclosure

For this process, **all openings are treated as solid wall**. Doors, windows, glass panels, sliding doors, bifold doors — all of these are to be built as continuous wall segments. The purpose is to produce a fully enclosed solid-wall model where every exterior and interior wall boundary is a closed, unbroken wall. Do not create gaps for any door or window. The wall computation already does not cut openings — confirm this remains the case and that no step in the pipeline introduces gaps.

### Step-by-Step Implementation

#### 1. Pre-Validation: JSON Integrity Check

Before generating any Blender geometry, validate the floor plan JSON:

- Confirm every room has valid `x_min_m`, `y_min_m`, `width_m`, `depth_m` (all > 0)
- Confirm no two rooms overlap (their bounding rectangles should not intersect, except at shared wall boundaries within the 0.05m tolerance)
- Confirm the sum of room areas is within 10% of `metadata.total_floor_area_m2`
- Confirm coordinate consistency: where two rooms share a wall, their coordinates align at that boundary (e.g., Room A's `x_min_m + width_m` equals Room B's `x_min_m` within 0.05m tolerance)
- Log all validation results. If critical failures are found, stop and report — do not proceed to Blender

#### 2. Wall Generation & Floor Plan Overlay

Run the existing pipeline:

- Use `compute_walls()` from `pipeline/compute_walls.py` to produce the wall list
- Use `generate_code()` from `pipeline/generate_blender.py` with the floor plan image path to produce the Blender script
- Execute the generated code via the Blender MCP `execute_code` command
- Confirm execution succeeds (check for error responses)

After execution, the Blender scene should contain:
- All wall objects (named `wall_int_XXX` or `wall_ext_XXX`)
- A `FloorplanOverlay` plane at z=0.001 with the floor plan image texture at 60% opacity
- A `Floor` plane at z=0
- An `OverviewCamera` positioned top-down with orthographic projection
- A `Sun` light

#### 3. Full Scene Top-Down Validation (First Pass)

Take a viewport screenshot from the `OverviewCamera` perspective:

- Use the Blender MCP `get_viewport_screenshot` command (set max_size to at least 1600 for detail)
- Save to a known path like `/tmp/validation_full_topdown.png`

Analyze this screenshot with AI vision. Evaluate:

- **Wall completeness**: Every wall segment visible in the floor plan overlay should have a corresponding 3D wall on top of it. The walls (shown in beige/tan) should trace over the floor plan lines beneath them.
- **No extra walls**: There should be no wall geometry that does NOT correspond to a line in the floor plan. If you see walls where the floor plan shows open space, something is wrong.
- **Wall alignment**: Walls should sit centered on the floor plan wall lines. If walls are offset or rotated incorrectly relative to the floor plan, the coordinates or angles are wrong.
- **Scale match**: The overall wall footprint should fill the floor plan overlay exactly — not smaller, not larger, not shifted. The building outline formed by the exterior walls should match the building outline in the floor plan image.
- **Enclosure check**: The exterior boundary should be fully closed — no gaps anywhere along the perimeter. Interior walls should connect to other walls or to the exterior boundary with no floating endpoints.

Record your findings as a structured validation report:
```
{
  "pass": true/false,
  "issues": [
    {
      "type": "missing_wall" | "extra_wall" | "misaligned_wall" | "gap_in_perimeter" | "scale_mismatch",
      "description": "Human-readable description of the issue",
      "location": "Approximate location or room name",
      "severity": "critical" | "warning"
    }
  ]
}
```

If the validation passes with zero critical issues, proceed to per-room validation (Step 4). If there are critical issues, proceed to correction (Step 5).

#### 4. Per-Room Close-Up Validation

For each room in the floor plan JSON, create a temporary camera positioned directly above that room for a close-up view:

```python
# For each room:
room_cx = room["x_min_m"] + room["width_m"] / 2
room_cy = room["y_min_m"] + room["depth_m"] / 2
room_size = max(room["width_m"], room["depth_m"])

# Create camera
bpy.ops.object.camera_add(
    location=(room_cx, room_cy, room_size * 2.0)
)
cam = bpy.context.active_object
cam.name = f"ValidationCam_{room['name']}"
cam.rotation_euler = (0, 0, 0)
cam.data.type = 'ORTHO'
cam.data.ortho_scale = room_size * 1.5  # Some padding to see surrounding walls
bpy.context.scene.camera = cam
```

For each room camera:
- Set it as the active scene camera
- Take a screenshot via `get_viewport_screenshot` (max_size=1600)
- Save as `/tmp/validation_room_{room_name}.png`
- Analyze with AI vision, checking:
  - All walls bounding this room are present
  - Walls align with the floor plan lines for this room
  - Wall intersections/corners are clean (walls meet, no gaps, no overlaps)
  - No spurious walls cutting through the room interior
  - The room appears fully enclosed by walls on all sides

After all room validations, compile results. If all rooms pass, the model is validated — output a success report. If any room fails, proceed to correction (Step 5).

After validation is complete, clean up the temporary validation cameras and reset the scene camera back to `OverviewCamera`.

#### 5. Recursive Correction Loop

When issues are found, apply corrections and re-validate. **Maximum 5 correction iterations** to prevent infinite loops.

For each iteration:

**A. Diagnose the root cause:**
- If walls are missing: Check if the room that should produce those walls exists in the JSON. Check if `compute_walls()` produced the wall segment. Check if the Blender code includes the `create_wall()` call. The issue is in whichever stage dropped the wall.
- If extra walls exist: Identify which wall objects in Blender don't correspond to any expected wall. Delete them via `execute_code` with `bpy.data.objects.remove(bpy.data.objects["wall_name"], do_unlink=True)`.
- If walls are misaligned: Compare the wall's Blender coordinates (get via `get_object_info`) against the expected coordinates from the wall JSON. If they differ, the generation step has a bug. Correct by moving the object or regenerating.
- If there are perimeter gaps: Identify which exterior wall segment is missing or too short. This usually means a room edge wasn't classified as exterior when it should be, or a shared segment was subtracted incorrectly.
- If scale is wrong: Compare the `FloorplanOverlay` plane dimensions against the building bounds used for wall generation. They must match exactly (`bw` × `bh`).

**B. Apply the fix:**
- For missing walls: Generate and execute the specific `create_wall()` call for the missing segment
- For extra walls: Delete the specific object by name
- For misalignment: Adjust the object's location/rotation via `execute_code`
- For scale issues: Regenerate the overlay plane with corrected dimensions
- For perimeter gaps: Add the missing wall segment

**C. Re-validate:**
- Take a new full top-down screenshot
- Re-run the vision analysis from Step 3
- If issues remain, loop back to Step 5A
- If all clear, proceed to per-room validation (Step 4)

**D. Convergence check:**
- Track the number of issues per iteration
- If the issue count is not decreasing after 2 consecutive iterations, there may be a systematic problem — log a detailed diagnostic report and stop
- If after 5 iterations issues persist, output a final report listing all unresolved issues with screenshots

#### 6. Final Output

When validation passes (or max iterations reached), produce:

- A final full top-down screenshot saved to the project's `output/` directory as `output/final_topdown_validated.png`
- A validation summary JSON saved as `output/validation_report.json` containing:
  - Total iterations required
  - Issues found and resolved per iteration
  - Per-room validation results
  - Final pass/fail status
  - Timestamp
- Reset the Blender scene camera to `OverviewCamera`
- Clean up any temporary validation cameras

### Key Technical References

- **Wall computation**: `pipeline/compute_walls.py` — `compute_walls(rooms_data)` returns list of wall dicts with x1, y1, x2, y2, thickness, wall_type, name, rooms
- **Code generation**: `pipeline/generate_blender.py` — `generate_code(walls, bounds, wall_height=2.7, floorplan_image_path=None)`
- **Blender MCP commands**: `execute_code`, `get_viewport_screenshot`, `get_object_info`, `get_scene_info`
- **Wall naming convention**: `wall_int_001` (internal), `wall_ext_001` (external)
- **Coordinate system**: Origin at building bottom-left, X right, Y up, metres
- **Wall thickness**: 0.10m internal, 0.15m external
- **Default wall height**: 2.7m
- **Floor plan overlay**: z=0.001, 60% opacity, UV-flipped vertically
- **Screenshot command**: `{"type": "get_viewport_screenshot", "params": {"max_size": 1600, "filepath": "/tmp/screenshot.png"}}`

### What NOT To Do

- Do NOT cut openings for doors or windows — every wall is solid
- Do NOT add walls that aren't in the computed wall list — only what `compute_walls()` determines
- Do NOT modify the floor plan image or its placement after initial setup
- Do NOT skip the per-room validation — the full top-down view can miss small issues that close-ups catch
- Do NOT continue past 5 correction iterations — report and stop
- Do NOT change wall thickness values (0.10m internal, 0.15m external) during correction
- Do NOT delete and regenerate all walls during correction — only fix the specific issues identified
