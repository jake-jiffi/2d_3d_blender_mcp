"""
Pixel Walls Pipeline: Red pixel detection → world coordinates → Blender mesh generation.

Converts every red pixel on a floorplan image into 3D wall geometry via a unified mesh
with merge-by-distance and solidify modifier. Bypasses AI interpretation — the image
IS the geometry.

Usage:
    from pipeline.pixel_walls import generate_pixel_walls_code

    # Auto-detect ppm from image via Gemini:
    code = generate_pixel_walls_code(
        image_path="testing_samples/floorplan_red_gemini_4k.png",
        wall_height=2.7,
    )

    # Or provide ppm manually:
    code = generate_pixel_walls_code(
        image_path="testing_samples/floorplan_red_gemini_4k.png",
        pixels_per_metre=50.0,
        wall_height=2.7,
    )
    # Send `code` to Blender via execute_blender_code MCP tool
"""

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

logger = logging.getLogger(__name__)


# ════════════════════════════════════════════════════════════════════════════════
# CONSTANTS & DEFAULTS
# ════════════════════════════════════════════════════════════════════════════════

DEFAULT_R_MIN = 180
DEFAULT_G_MAX = 80
DEFAULT_B_MAX = 80
DEFAULT_SCALE_FACTOR = 0.25
DEFAULT_WALL_HEIGHT = 2.7
DEFAULT_REMOVE_DOUBLES_FACTOR = 0.6

_PPM_EXTRACTION_PROMPT = """You are analyzing a floor plan image to determine its scale.

Your ONLY task: calculate the **pixels_per_metre** value for this image.

Instructions:
1. Find the scale bar or any dimension labels on the floor plan.
2. Measure (in pixels) the length of a known real-world distance.
   - If there is a scale bar, measure its pixel length for the labelled distance.
   - If there are room dimension labels (e.g., "4.8m x 3.9m"), measure the pixel
     distance of that dimension on the image and divide by the metre value.
3. Calculate: pixels_per_metre = pixel_distance / metre_distance
4. If possible, cross-check with a second measurement for accuracy.

Return ONLY valid JSON in this exact format (no markdown, no explanation):
{
  "pixels_per_metre": <number>,
  "measurement_method": "<how you measured — e.g. 'scale bar 5m = 480px' or 'room width 4.8m = 460px'>",
  "confidence": "<high|medium|low>"
}
"""


# ════════════════════════════════════════════════════════════════════════════════
# SCALE EXTRACTION (GEMINI)
# ════════════════════════════════════════════════════════════════════════════════

def extract_pixels_per_metre(image_path: str) -> Dict:
    """Use Gemini vision to extract the pixels_per_metre scale from a floor plan.

    Sends the image to Gemini with a focused prompt asking only for the scale
    measurement. Uses the primary model configured in the project .env file.

    Args:
        image_path: Path to the floor plan image.

    Returns:
        dict with keys:
        - pixels_per_metre (float): The extracted scale value.
        - measurement_method (str): How Gemini measured it.
        - confidence (str): "high", "medium", or "low".

    Raises:
        FileNotFoundError: If image_path doesn't exist.
        RuntimeError: If Gemini API call fails or returns invalid JSON.
        ImportError: If google-genai or dotenv packages are not installed.
    """
    if not os.path.exists(image_path):
        raise FileNotFoundError(f"Image not found: {image_path}")

    try:
        from dotenv import load_dotenv
        from google import genai
        from google.genai import types
    except ImportError as e:
        raise ImportError(
            f"Gemini dependencies not installed: {e}. "
            f"Install with: pip install google-genai python-dotenv"
        )

    # Load env from project root (same pattern as gemini_client.py)
    project_root = Path(__file__).resolve().parent.parent
    load_dotenv(project_root / ".env")

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set in environment or .env file")

    model = os.environ.get("GEMINI_PRIMARY_MODEL", "gemini-3-pro-preview")

    client = genai.Client(api_key=api_key)
    image = Image.open(image_path)

    logger.info("Extracting pixels_per_metre from %s via Gemini (%s)", image_path, model)

    response = client.models.generate_content(
        model=model,
        contents=[image, _PPM_EXTRACTION_PROMPT],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
        ),
    )

    raw = response.text.strip()

    try:
        result = json.loads(raw)
    except json.JSONDecodeError as e:
        raise RuntimeError(
            f"Gemini returned invalid JSON for ppm extraction.\n"
            f"Parse error: {e}\n"
            f"Raw response (first 500 chars): {raw[:500]}"
        )

    ppm = result.get("pixels_per_metre")
    if ppm is None or not isinstance(ppm, (int, float)) or ppm <= 0:
        raise RuntimeError(
            f"Gemini returned invalid pixels_per_metre value: {ppm}\n"
            f"Full response: {result}"
        )

    logger.info(
        "Extracted ppm=%.1f (method: %s, confidence: %s)",
        ppm, result.get("measurement_method", "unknown"), result.get("confidence", "unknown"),
    )

    return result


# ════════════════════════════════════════════════════════════════════════════════
# STEP 1: RED PIXEL DETECTION
# ════════════════════════════════════════════════════════════════════════════════

def detect_red_pixels(
    image_path: str,
    r_min: int = DEFAULT_R_MIN,
    g_max: int = DEFAULT_G_MAX,
    b_max: int = DEFAULT_B_MAX,
    scale_factor: float = DEFAULT_SCALE_FACTOR,
) -> Tuple[np.ndarray, Dict]:
    """Detect red pixels in a floorplan image, optionally downsampling first.

    Args:
        image_path: Path to floorplan image (any PIL-supported format).
        r_min: Minimum red channel value (0-255). Pixels with R >= r_min are candidates.
        g_max: Maximum green channel value (0-255). Pixels with G <= g_max pass.
        b_max: Maximum blue channel value (0-255). Pixels with B <= b_max pass.
        scale_factor: Downsample factor applied before detection.
            1.0 = full resolution, 0.25 = quarter resolution (default).

    Returns:
        Tuple of (mask, metadata):
        - mask: 2D boolean numpy array (height × width). True = red pixel.
        - metadata: dict with keys:
            original_width_px, original_height_px,
            downsampled_width_px, downsampled_height_px,
            scale_factor, red_pixel_count, coverage_percent,
            r_min, g_max, b_max

    Raises:
        FileNotFoundError: If image_path does not exist.
        ValueError: If scale_factor is not in (0, 1].
    """
    if not os.path.exists(image_path):
        raise FileNotFoundError(f"Image not found: {image_path}")
    if not (0 < scale_factor <= 1.0):
        raise ValueError(f"scale_factor must be in (0, 1], got {scale_factor}")

    img = Image.open(image_path).convert("RGB")
    orig_width, orig_height = img.size

    if scale_factor < 1.0:
        new_width = max(1, int(orig_width * scale_factor))
        new_height = max(1, int(orig_height * scale_factor))
        img = img.resize((new_width, new_height), Image.Resampling.LANCZOS)
    else:
        new_width, new_height = orig_width, orig_height

    img_array = np.array(img)
    r, g, b = img_array[:, :, 0], img_array[:, :, 1], img_array[:, :, 2]

    mask = (r >= r_min) & (g <= g_max) & (b <= b_max)

    red_count = int(np.sum(mask))
    total_pixels = new_width * new_height
    coverage = (red_count / total_pixels) * 100.0 if total_pixels > 0 else 0.0

    metadata = {
        "original_width_px": orig_width,
        "original_height_px": orig_height,
        "downsampled_width_px": new_width,
        "downsampled_height_px": new_height,
        "scale_factor": scale_factor,
        "red_pixel_count": red_count,
        "coverage_percent": round(coverage, 3),
        "r_min": r_min,
        "g_max": g_max,
        "b_max": b_max,
    }

    return mask, metadata


def analyze_image(
    image_path: str,
    r_min: int = DEFAULT_R_MIN,
    g_max: int = DEFAULT_G_MAX,
    b_max: int = DEFAULT_B_MAX,
) -> Dict:
    """Analyze a floorplan image at full resolution and return red pixel statistics.

    Useful for understanding image properties before running the full pipeline.

    Args:
        image_path: Path to floorplan image.
        r_min, g_max, b_max: Red pixel detection thresholds.

    Returns:
        dict with image dimensions, red pixel count, and coverage percentage.
    """
    _, metadata = detect_red_pixels(image_path, r_min, g_max, b_max, scale_factor=1.0)
    return metadata


# ════════════════════════════════════════════════════════════════════════════════
# STEP 2: COORDINATE MAPPING
# ════════════════════════════════════════════════════════════════════════════════

def pixels_to_world_coords(
    mask: np.ndarray,
    pixels_per_metre: float,
    origin_x_m: float = 0.0,
    origin_y_m: float = 0.0,
) -> List[Tuple[float, float]]:
    """Convert red pixel positions from image space to world coordinates in metres.

    Coordinate systems:
        Image: origin (0,0) at top-left, x right, y down.
        World: origin at bottom-left, x right, y up. All values in metres.

    Args:
        mask: 2D boolean array from detect_red_pixels(). Shape (height, width).
        pixels_per_metre: Scale factor — how many pixels equal one metre.
            Must account for any downsampling already applied.
        origin_x_m: World x-coordinate corresponding to image column 0.
        origin_y_m: World y-coordinate corresponding to the image bottom edge.

    Returns:
        List of (x_m, y_m) tuples, one per red pixel, rounded to 4 decimal places.

    Raises:
        ValueError: If pixels_per_metre <= 0.
    """
    if pixels_per_metre <= 0:
        raise ValueError(f"pixels_per_metre must be > 0, got {pixels_per_metre}")

    rows, cols = np.where(mask)
    if len(rows) == 0:
        return []

    img_height = mask.shape[0]

    x_m = origin_x_m + (cols.astype(float) / pixels_per_metre)
    y_m = origin_y_m + ((img_height - rows.astype(float)) / pixels_per_metre)

    coords = list(zip(
        np.round(x_m, 4).tolist(),
        np.round(y_m, 4).tolist(),
    ))

    return coords


# ════════════════════════════════════════════════════════════════════════════════
# STEP 3: MESH DATA GENERATION
# ════════════════════════════════════════════════════════════════════════════════

def generate_mesh_data(
    world_coords: List[Tuple[float, float]],
    pixel_size_m: float,
) -> Tuple[List[Tuple[float, float, float]], List[Tuple[int, int, int, int]]]:
    """Generate vertices and quad faces for Blender's mesh.from_pydata().

    Each pixel centre becomes a small quad face (4 vertices) at z=0.
    Adjacent pixel quads will share edge positions, so remove_doubles
    in Blender will fuse them into continuous surfaces.

    Args:
        world_coords: List of (x_m, y_m) pixel centre positions.
        pixel_size_m: Width and height of each pixel quad in metres.
            Typically 1.0 / pixels_per_metre.

    Returns:
        Tuple of (vertices, faces):
        - vertices: List of (x, y, z) tuples. z=0 for all.
        - faces: List of (i, j, k, l) index tuples for each quad.
    """
    if not world_coords:
        return [], []

    half = pixel_size_m / 2.0
    vertices = []
    faces = []

    for x, y in world_coords:
        base = len(vertices)
        vertices.append((x - half, y - half, 0.0))
        vertices.append((x + half, y - half, 0.0))
        vertices.append((x + half, y + half, 0.0))
        vertices.append((x - half, y + half, 0.0))
        faces.append((base, base + 1, base + 2, base + 3))

    return vertices, faces


# ════════════════════════════════════════════════════════════════════════════════
# STEP 4: DATA TRANSFER (FILE I/O)
# ════════════════════════════════════════════════════════════════════════════════

def save_pixel_coords_to_file(
    world_coords: List[Tuple[float, float]],
    metadata: Dict,
    output_path: Optional[str] = None,
) -> str:
    """Save pixel world coordinates and metadata to a JSON file.

    The generated Blender code reads this file to build the mesh,
    keeping the code string small regardless of pixel count.

    Args:
        world_coords: List of (x_m, y_m) tuples.
        metadata: Detection metadata dict from detect_red_pixels().
        output_path: Where to write the file. If None, creates a temp file.

    Returns:
        Absolute path to the written JSON file.
    """
    data = {
        "metadata": metadata,
        "pixels": [list(c) for c in world_coords],
    }

    if output_path is None:
        fd, output_path = tempfile.mkstemp(suffix=".json", prefix="pixel_walls_")
        os.close(fd)

    with open(output_path, "w") as f:
        json.dump(data, f)

    return os.path.abspath(output_path)


# ════════════════════════════════════════════════════════════════════════════════
# STEP 5: BLENDER CODE GENERATION
# ════════════════════════════════════════════════════════════════════════════════

def generate_pixel_walls_code(
    image_path: str,
    pixels_per_metre: Optional[float] = None,
    wall_height: float = DEFAULT_WALL_HEIGHT,
    scale_factor: float = DEFAULT_SCALE_FACTOR,
    r_min: int = DEFAULT_R_MIN,
    g_max: int = DEFAULT_G_MAX,
    b_max: int = DEFAULT_B_MAX,
    origin_x_m: float = 0.0,
    origin_y_m: float = 0.0,
    floorplan_image_path: Optional[str] = None,
    overlay_config: Optional[Dict] = None,
    show_floor: bool = True,
    use_remesh: bool = False,
    use_smooth: bool = False,
    coords_output_path: Optional[str] = None,
) -> str:
    """Generate complete Blender Python code for the pixel walls pipeline.

    This is the main entry point. Orchestrates:
    1. Scale extraction via Gemini (if ppm not provided)
    2. Red pixel detection (with optional downsampling)
    3. Coordinate mapping to world metres
    4. JSON file export for Blender
    5. Blender code generation (scene setup, mesh, modifiers, camera, lights)

    Args:
        image_path: Path to the floorplan image with red walls.
        pixels_per_metre: Image scale at ORIGINAL resolution. If None,
            auto-detected from the image via Gemini vision API.
            Downsampling is handled internally — pass the original image ppm.
        wall_height: Wall height in metres (default 2.7).
        scale_factor: Image downsample factor (default 0.25).
        r_min, g_max, b_max: Red pixel detection thresholds.
        origin_x_m, origin_y_m: World origin offset.
        floorplan_image_path: Optional image path for floor overlay in Blender.
        overlay_config: Optional calibration dict for overlay positioning.
        show_floor: Whether to create a floor plane (default True).
        use_remesh: Whether to apply voxel remesh for clean topology.
        use_smooth: Whether to apply Laplacian smooth for edge refinement.
        coords_output_path: Where to save the JSON coords file.
            If None, creates a temp file.

    Returns:
        Complete Blender Python code string, ready for execute_blender_code.

    Raises:
        FileNotFoundError: If image_path doesn't exist.
        ValueError: If no red pixels found or parameters are invalid.
        RuntimeError: If Gemini ppm extraction fails (when ppm not provided).
    """
    # Auto-detect ppm via Gemini if not provided
    if pixels_per_metre is None:
        logger.info("pixels_per_metre not provided — extracting via Gemini...")
        ppm_result = extract_pixels_per_metre(image_path)
        pixels_per_metre = ppm_result["pixels_per_metre"]
        logger.info(
            "Auto-detected ppm=%.1f (method: %s, confidence: %s)",
            pixels_per_metre,
            ppm_result.get("measurement_method", "unknown"),
            ppm_result.get("confidence", "unknown"),
        )

    if pixels_per_metre <= 0:
        raise ValueError(f"pixels_per_metre must be > 0, got {pixels_per_metre}")
    if wall_height <= 0:
        raise ValueError(f"wall_height must be > 0, got {wall_height}")

    # Step 1: Detect red pixels
    mask, detection_meta = detect_red_pixels(
        image_path, r_min, g_max, b_max, scale_factor
    )

    if detection_meta["red_pixel_count"] == 0:
        raise ValueError(
            f"No red pixels detected in {image_path} with thresholds "
            f"r_min={r_min}, g_max={g_max}, b_max={b_max}"
        )

    # Step 2: Map to world coordinates
    # Adjust ppm for downsampling
    effective_ppm = pixels_per_metre * scale_factor
    pixel_size_m = 1.0 / effective_ppm
    world_coords = pixels_to_world_coords(mask, effective_ppm, origin_x_m, origin_y_m)

    # Step 3: Save to file for Blender
    coords_file = save_pixel_coords_to_file(
        world_coords, detection_meta, coords_output_path
    )

    # Step 4: Compute bounds for camera/floor
    xs = [c[0] for c in world_coords]
    ys = [c[1] for c in world_coords]
    x_min, x_max = min(xs), max(xs)
    y_min, y_max = min(ys), max(ys)
    bw = x_max - x_min
    bh = y_max - y_min
    cx = (x_min + x_max) / 2.0
    cy = (y_min + y_max) / 2.0
    cam_height = max(bw, bh) * 1.5
    ortho_scale = max(bw, bh) * 1.3

    # Step 5: Build Blender code
    remove_doubles_threshold = pixel_size_m * DEFAULT_REMOVE_DOUBLES_FACTOR

    code = _build_blender_code(
        coords_file=coords_file,
        pixel_size_m=pixel_size_m,
        wall_height=wall_height,
        remove_doubles_threshold=remove_doubles_threshold,
        use_remesh=use_remesh,
        use_smooth=use_smooth,
        show_floor=show_floor,
        floorplan_image_path=floorplan_image_path,
        overlay_config=overlay_config,
        cx=cx, cy=cy,
        x_min=x_min, y_min=y_min,
        x_max=x_max, y_max=y_max,
        cam_height=cam_height,
        ortho_scale=ortho_scale,
        red_pixel_count=detection_meta["red_pixel_count"],
    )

    return code


# ════════════════════════════════════════════════════════════════════════════════
# INTERNAL: BLENDER CODE ASSEMBLY
# ════════════════════════════════════════════════════════════════════════════════

def _build_blender_code(
    coords_file: str,
    pixel_size_m: float,
    wall_height: float,
    remove_doubles_threshold: float,
    use_remesh: bool,
    use_smooth: bool,
    show_floor: bool,
    floorplan_image_path: Optional[str],
    overlay_config: Optional[Dict],
    cx: float, cy: float,
    x_min: float, y_min: float,
    x_max: float, y_max: float,
    cam_height: float,
    ortho_scale: float,
    red_pixel_count: int,
) -> str:
    """Assemble the complete Blender Python code string.

    Internal function, separated for testability.
    """
    coords_path = os.path.abspath(coords_file).replace("\\", "/")

    # Build optional sections
    modifier_code = _build_modifier_code(wall_height, use_remesh, use_smooth)
    floor_code = _build_floor_code(cx, cy, ortho_scale) if show_floor else ""
    overlay_code = ""
    if floorplan_image_path:
        abs_overlay = os.path.abspath(floorplan_image_path).replace("\\", "/")
        overlay_code = _build_overlay_code(abs_overlay, overlay_config, cx, cy, ortho_scale)

    code = f'''import bpy
import json

# ════════════════════════════════════════
# Scene clearing
# ════════════════════════════════════════
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)

for block_type in [bpy.data.meshes, bpy.data.materials, bpy.data.images,
                   bpy.data.cameras, bpy.data.lights, bpy.data.node_groups]:
    for block in list(block_type):
        if block.users == 0:
            block_type.remove(block)

# ════════════════════════════════════════
# Wall material
# ════════════════════════════════════════
wall_mat = bpy.data.materials.new(name="PixelWallMaterial")
wall_mat.use_nodes = True
bsdf = wall_mat.node_tree.nodes["Principled BSDF"]
bsdf.inputs["Base Color"].default_value = (0.8, 0.15, 0.15, 1.0)
bsdf.inputs["Roughness"].default_value = 0.9

# ════════════════════════════════════════
# Load pixel coordinates
# ════════════════════════════════════════
coords_file = r"{coords_path}"
print(f"Loading pixel coordinates from: {{coords_file}}")

with open(coords_file, 'r') as f:
    data = json.load(f)

pixels = data.get("pixels", [])
print(f"Loaded {{len(pixels)}} pixel coordinates")

if not pixels:
    print("ERROR: No pixel data loaded. Aborting.")
else:
    # ════════════════════════════════════════
    # Build mesh from pixel quads
    # ════════════════════════════════════════
    print("Building mesh from pixel quads...")
    pixel_size_m = {pixel_size_m:.8f}
    half = pixel_size_m / 2.0

    vertices = []
    faces = []

    for x, y in pixels:
        base = len(vertices)
        vertices.append((x - half, y - half, 0.0))
        vertices.append((x + half, y - half, 0.0))
        vertices.append((x + half, y + half, 0.0))
        vertices.append((x - half, y + half, 0.0))
        faces.append((base, base + 1, base + 2, base + 3))

    print(f"Vertices: {{len(vertices)}}, Faces: {{len(faces)}}")

    mesh = bpy.data.meshes.new("PixelWallsMesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    mesh.validate()

    obj = bpy.data.objects.new("PixelWalls", mesh)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)

    # ════════════════════════════════════════
    # Merge by distance (remove doubles)
    # ════════════════════════════════════════
    print("Merging by distance...")
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.mesh.remove_doubles(threshold={remove_doubles_threshold:.8f})
    bpy.ops.object.mode_set(mode='OBJECT')
    print(f"Merge complete. Vertices after: {{len(obj.data.vertices)}}")

{modifier_code}
    # ════════════════════════════════════════
    # Apply material
    # ════════════════════════════════════════
    obj.data.materials.append(wall_mat)
    print("Material applied.")

{floor_code}{overlay_code}
    # ════════════════════════════════════════
    # Camera (orthographic top-down)
    # ════════════════════════════════════════
    bpy.ops.object.camera_add(location=({cx:.4f}, {cy:.4f}, {cam_height:.2f}))
    cam = bpy.context.active_object
    cam.name = "OverviewCamera"
    cam.rotation_euler = (0, 0, 0)
    cam.data.type = 'ORTHO'
    cam.data.ortho_scale = {ortho_scale:.4f}
    bpy.context.scene.camera = cam

    # ════════════════════════════════════════
    # Lighting
    # ════════════════════════════════════════
    bpy.ops.object.light_add(type='SUN', location=(0, 0, 20))
    sun = bpy.context.active_object
    sun.name = "Sun"
    sun.data.energy = 3.0
    sun.rotation_euler = (0.5, 0.3, 0)

    print("SUCCESS: Pixel walls pipeline complete.")
    print(f"Red pixels processed: {red_pixel_count}")
    print(f"Wall height: {wall_height:.1f}m")
'''

    return code


def _build_modifier_code(
    wall_height: float,
    use_remesh: bool,
    use_smooth: bool,
) -> str:
    """Build Blender code for solidify, optional remesh, optional smooth modifiers."""
    code = f'''    # ════════════════════════════════════════
    # Solidify modifier (extrude walls upward)
    # ════════════════════════════════════════
    solidify = obj.modifiers.new(name="Solidify", type="SOLIDIFY")
    solidify.thickness = {wall_height:.3f}
    solidify.offset = -1.0  # Walls grow UP from z=0
    solidify.use_even_offset = True
    print("Solidify modifier applied: {{0:.1f}}m height".format({wall_height:.3f}))
'''

    if use_remesh:
        code += '''
    # ════════════════════════════════════════
    # Remesh modifier (clean topology)
    # ════════════════════════════════════════
    remesh = obj.modifiers.new(name="Remesh", type="REMESH")
    remesh.mode = 'VOXEL'
    remesh.voxel_size = 0.05
    remesh.use_smooth_shade = True
    print("Remesh modifier applied (voxel mode).")
'''

    if use_smooth:
        code += '''
    # ════════════════════════════════════════
    # Laplacian smooth (edge refinement)
    # ════════════════════════════════════════
    smooth = obj.modifiers.new(name="LaplacianSmooth", type="LAPLACIANSMOOTH")
    smooth.iterations = 3
    smooth.lambda_factor = 0.5
    print("Laplacian smooth applied.")
'''

    return code


def _build_floor_code(cx: float, cy: float, ortho_scale: float) -> str:
    """Build Blender code for a floor plane."""
    floor_size = ortho_scale * 2.0
    return f'''
    # ════════════════════════════════════════
    # Floor plane
    # ════════════════════════════════════════
    bpy.ops.mesh.primitive_plane_add(size=1, location=({cx:.4f}, {cy:.4f}, -0.01))
    floor = bpy.context.active_object
    floor.name = "Floor"
    floor.scale = ({floor_size:.4f}, {floor_size:.4f}, 1)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    floor_mat = bpy.data.materials.new(name="FloorMaterial")
    floor_mat.use_nodes = True
    floor_bsdf = floor_mat.node_tree.nodes["Principled BSDF"]
    floor_bsdf.inputs["Base Color"].default_value = (0.92, 0.90, 0.87, 1.0)
    floor_bsdf.inputs["Roughness"].default_value = 0.8
    floor.data.materials.append(floor_mat)
'''


def _build_overlay_code(
    image_path: str,
    overlay_config: Optional[Dict],
    cx: float, cy: float,
    ortho_scale: float,
) -> str:
    """Build Blender code for a floorplan image overlay."""
    if overlay_config:
        ppm = overlay_config.get("ppm", 50.0)
        ppm_x = overlay_config.get("ppm_x", ppm)
        ppm_y = overlay_config.get("ppm_y", ppm)
        origin_col = overlay_config.get("origin_col", 0)
        origin_row = overlay_config.get("origin_row", 0)
        img_w_px = overlay_config["image_width_px"]
        img_h_px = overlay_config["image_height_px"]

        overlay_w = img_w_px / ppm_x
        overlay_h = img_h_px / ppm_y
        overlay_cx = (img_w_px / 2.0 - origin_col) / ppm_x
        overlay_cy = (origin_row - img_h_px / 2.0) / ppm_y
    else:
        overlay_w = ortho_scale * 2.0
        overlay_h = ortho_scale * 2.0
        overlay_cx = cx
        overlay_cy = cy

    return f'''
    # ════════════════════════════════════════
    # Floorplan image overlay
    # ════════════════════════════════════════
    bpy.ops.mesh.primitive_plane_add(size=1, location=({overlay_cx:.4f}, {overlay_cy:.4f}, 0.001))
    img_plane = bpy.context.active_object
    img_plane.name = "FloorplanOverlay"
    img_plane.scale = ({overlay_w:.4f}, {overlay_h:.4f}, 1)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    img = bpy.data.images.load(r"{image_path}")

    overlay_mat = bpy.data.materials.new(name="FloorplanMaterial")
    overlay_mat.use_nodes = True
    nodes = overlay_mat.node_tree.nodes
    links = overlay_mat.node_tree.links

    overlay_bsdf = nodes["Principled BSDF"]
    overlay_bsdf.inputs["Alpha"].default_value = 0.6

    tex_node = nodes.new("ShaderNodeTexImage")
    tex_node.image = img
    links.new(tex_node.outputs["Color"], overlay_bsdf.inputs["Base Color"])

    overlay_mat.blend_method = 'BLEND' if hasattr(overlay_mat, 'blend_method') else None
    img_plane.data.materials.append(overlay_mat)
'''
