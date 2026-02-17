"""
Stage 3: Generate Blender Python code from wall segments.

Input:  List of wall segments + building bounds
Output: Python code string for execute_blender_code
"""

import json
import os


def generate_code(walls, bounds, wall_height=2.7, floorplan_image_path=None,
                   overlay_config=None, show_floor=False):
    """Generate self-contained Blender Python code for wall creation.

    Args:
        walls: list of wall dicts from compute_walls()
        bounds: building bounding box dict
        wall_height: wall height in metres (default 2.7)
        floorplan_image_path: optional path to floorplan image for floor overlay
        overlay_config: optional dict with image calibration data:
            - ppm: pixels per metre (actual image scale)
            - origin_col: pixel x of world (0, 0)
            - origin_row: pixel y of world (0, 0)
            - image_width_px: image width in pixels
            - image_height_px: image height in pixels
            If not provided, falls back to stretching image to building bounds.

    Returns:
        Python code string ready for execute_blender_code
    """
    wall_calls = []
    for w in walls:
        wall_calls.append(
            f'create_wall("{w["name"]}", {w["x1"]:.3f}, {w["y1"]:.3f}, '
            f'{w["x2"]:.3f}, {w["y2"]:.3f}, {w["thickness"]:.3f}, {wall_height:.1f})'
        )

    walls_code = "\n".join(wall_calls)

    # Pre-compute layout values
    cx = (bounds["x_min"] + bounds["x_max"]) / 2
    cy = (bounds["y_min"] + bounds["y_max"]) / 2
    bw = bounds["x_max"] - bounds["x_min"]
    bh = bounds["y_max"] - bounds["y_min"]
    cam_height = max(bw, bh) * 1.5
    floor_w = bw + 2.0
    floor_d = bh + 2.0
    ortho_scale = max(bw, bh) * 1.3
    num_walls = len(walls)
    summary = f"SUCCESS: {num_walls} walls created, building bounds: {bw:.1f}m x {bh:.1f}m"

    # Build floor plane code
    floor_code = ""
    if show_floor:
        floor_code = f'''
# ========================================
# Floor plane
# ========================================
bpy.ops.mesh.primitive_plane_add(size=1, location=({cx:.3f}, {cy:.3f}, 0))
floor = bpy.context.active_object
floor.name = "Floor"
floor.scale = ({floor_w:.3f}, {floor_d:.3f}, 1)
bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

floor_mat = bpy.data.materials.new(name="FloorMaterial")
floor_mat.use_nodes = True
floor_bsdf = floor_mat.node_tree.nodes["Principled BSDF"]
floor_bsdf.inputs["Base Color"].default_value = (0.92, 0.90, 0.87, 1.0)
floor_bsdf.inputs["Roughness"].default_value = 0.8
floor.data.materials.append(floor_mat)
'''

    # Build floorplan overlay code if image path provided
    floorplan_overlay_code = ""
    if floorplan_image_path:
        abs_path = os.path.abspath(floorplan_image_path).replace("\\", "/")

        if overlay_config:
            # Calibrated overlay: use actual image scale and origin
            # Supports separate ppm_x/ppm_y for non-square aspect ratios
            ppm_x = overlay_config.get("ppm_x", overlay_config.get("ppm"))
            ppm_y = overlay_config.get("ppm_y", overlay_config.get("ppm", ppm_x))
            origin_col = overlay_config["origin_col"]
            origin_row = overlay_config["origin_row"]
            img_w_px = overlay_config["image_width_px"]
            img_h_px = overlay_config["image_height_px"]

            overlay_w = img_w_px / ppm_x
            overlay_h = img_h_px / ppm_y
            overlay_cx = (img_w_px / 2 - origin_col) / ppm_x
            overlay_cy = (origin_row - img_h_px / 2) / ppm_y
        else:
            # Fallback: stretch image to building bounds (less accurate)
            overlay_w = bw
            overlay_h = bh
            overlay_cx = cx
            overlay_cy = cy

        floorplan_overlay_code = f'''
# ========================================
# Floorplan image overlay
# ========================================
bpy.ops.mesh.primitive_plane_add(size=1, location=({overlay_cx:.3f}, {overlay_cy:.3f}, 0.001))
img_plane = bpy.context.active_object
img_plane.name = "FloorplanOverlay"
img_plane.scale = ({overlay_w:.3f}, {overlay_h:.3f}, 1)
bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

img = bpy.data.images.load("{abs_path}")

overlay_mat = bpy.data.materials.new(name="FloorplanMaterial")
overlay_mat.use_nodes = True
nodes = overlay_mat.node_tree.nodes
links = overlay_mat.node_tree.links

overlay_bsdf = nodes["Principled BSDF"]
overlay_bsdf.inputs["Alpha"].default_value = 0.6

tex_node = nodes.new("ShaderNodeTexImage")
tex_node.image = img
links.new(tex_node.outputs["Color"], overlay_bsdf.inputs["Base Color"])

img_plane.data.materials.append(overlay_mat)
'''

    code = f'''import bpy
import math

# ========================================
# Thorough scene clearing
# ========================================
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)

for block_type in [bpy.data.meshes, bpy.data.materials, bpy.data.images,
                   bpy.data.cameras, bpy.data.lights, bpy.data.node_groups]:
    for block in list(block_type):
        if block.users == 0:
            block_type.remove(block)

# ========================================
# Wall materials
# ========================================
wall_mat = bpy.data.materials.new(name="WallMaterial")
wall_mat.use_nodes = True
bsdf = wall_mat.node_tree.nodes["Principled BSDF"]
bsdf.inputs["Base Color"].default_value = (0.8, 0.15, 0.15, 1.0)
bsdf.inputs["Roughness"].default_value = 0.9

ext_wall_mat = bpy.data.materials.new(name="ExternalWallMaterial")
ext_wall_mat.use_nodes = True
bsdf_ext = ext_wall_mat.node_tree.nodes["Principled BSDF"]
bsdf_ext.inputs["Base Color"].default_value = (0.9, 0.1, 0.1, 1.0)
bsdf_ext.inputs["Roughness"].default_value = 0.95

# ========================================
# Wall creation helper
# ========================================
def create_wall(name, x1, y1, x2, y2, thickness, height):
    dx = x2 - x1
    dy = y2 - y1
    length = math.sqrt(dx * dx + dy * dy)
    if length < 0.001:
        return None
    angle = math.atan2(dy, dx)
    cx = (x1 + x2) / 2
    cy = (y1 + y2) / 2
    cz = height / 2

    bpy.ops.mesh.primitive_cube_add(size=1, location=(cx, cy, cz))
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = (length, thickness, height)
    obj.rotation_euler = (0, 0, angle)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

    if "ext" in name:
        obj.data.materials.append(ext_wall_mat)
    else:
        obj.data.materials.append(wall_mat)

    return obj

# ========================================
# Create walls
# ========================================
{walls_code}

{floor_code}{floorplan_overlay_code}
# ========================================
# Camera (top-down overview)
# ========================================
bpy.ops.object.camera_add(location=({cx:.3f}, {cy:.3f}, {cam_height:.1f}))
cam = bpy.context.active_object
cam.name = "OverviewCamera"
cam.rotation_euler = (0, 0, 0)
cam.data.type = 'ORTHO'
cam.data.ortho_scale = {ortho_scale:.3f}
bpy.context.scene.camera = cam

# ========================================
# Lighting
# ========================================
bpy.ops.object.light_add(type='SUN', location=(0, 0, 20))
sun = bpy.context.active_object
sun.name = "Sun"
sun.data.energy = 3.0
sun.rotation_euler = (0.5, 0.3, 0)

print("{summary}")
'''

    return code
