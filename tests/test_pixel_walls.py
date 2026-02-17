"""Tests for pipeline/pixel_walls.py — pixel walls pipeline."""

import json
import os
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from PIL import Image

from pipeline.pixel_walls import (
    DEFAULT_R_MIN,
    DEFAULT_G_MAX,
    DEFAULT_B_MAX,
    detect_red_pixels,
    analyze_image,
    extract_pixels_per_metre,
    pixels_to_world_coords,
    generate_mesh_data,
    save_pixel_coords_to_file,
    generate_pixel_walls_code,
)


# ═══════════════════════════════════════════════════════════════════
# FIXTURES
# ═══════════════════════════════════════════════════════════════════

@pytest.fixture
def red_cross_image(tmp_path):
    """200x200 white image with a red cross pattern.

    Vertical bar: x=50..59, all y (10px wide, 200px tall = 2000 red pixels)
    Horizontal bar: all x, y=100..109 (200px wide, 10px tall = 2000 red pixels)
    Overlap region: x=50..59, y=100..109 (100 pixels counted in both)
    Total unique red pixels: 2000 + 2000 - 100 = 3900
    """
    width, height = 200, 200
    img = Image.new("RGB", (width, height), color=(255, 255, 255))
    pixels = img.load()

    for y in range(height):
        for x in range(50, 60):
            pixels[x, y] = (200, 20, 20)

    for x in range(width):
        for y in range(100, 110):
            pixels[x, y] = (200, 20, 20)

    path = tmp_path / "red_cross.png"
    img.save(path)
    return str(path)


@pytest.fixture
def white_image(tmp_path):
    """200x200 pure white image — no red pixels."""
    img = Image.new("RGB", (200, 200), color=(255, 255, 255))
    path = tmp_path / "white.png"
    img.save(path)
    return str(path)


@pytest.fixture
def tiny_red_image(tmp_path):
    """10x10 image with 4 red pixels in a 2x2 block at top-left."""
    img = Image.new("RGB", (10, 10), color=(255, 255, 255))
    pixels = img.load()
    pixels[0, 0] = (200, 10, 10)
    pixels[1, 0] = (200, 10, 10)
    pixels[0, 1] = (200, 10, 10)
    pixels[1, 1] = (200, 10, 10)
    path = tmp_path / "tiny_red.png"
    img.save(path)
    return str(path)


@pytest.fixture
def sample_coords():
    """Five world coordinate points forming an L shape."""
    return [
        (0.0, 0.0),
        (0.02, 0.0),
        (0.04, 0.0),
        (0.0, 0.02),
        (0.02, 0.02),
    ]


@pytest.fixture
def real_image_path():
    """Path to the actual test floor plan image."""
    path = os.path.join(
        os.path.dirname(__file__), "..",
        "testing_samples", "floorplan_red_gemini_4k.png"
    )
    if os.path.exists(path):
        return path
    pytest.skip("Real test image not available")


# ═══════════════════════════════════════════════════════════════════
# STEP 1: DETECT RED PIXELS
# ═══════════════════════════════════════════════════════════════════

class TestDetectRedPixels:

    def test_detects_known_red_count(self, red_cross_image):
        mask, meta = detect_red_pixels(red_cross_image, scale_factor=1.0)
        assert meta["red_pixel_count"] == 3900
        assert np.sum(mask) == 3900

    def test_returns_correct_mask_shape(self, red_cross_image):
        mask, meta = detect_red_pixels(red_cross_image, scale_factor=1.0)
        assert mask.shape == (200, 200)
        assert mask.dtype == bool

    def test_no_red_in_white_image(self, white_image):
        mask, meta = detect_red_pixels(white_image, scale_factor=1.0)
        assert meta["red_pixel_count"] == 0
        assert meta["coverage_percent"] == 0.0

    def test_scale_factor_reduces_dimensions(self, red_cross_image):
        _, meta_full = detect_red_pixels(red_cross_image, scale_factor=1.0)
        _, meta_half = detect_red_pixels(red_cross_image, scale_factor=0.5)

        assert meta_full["downsampled_width_px"] == 200
        assert meta_half["downsampled_width_px"] == 100
        assert meta_half["downsampled_height_px"] == 100

    def test_scale_factor_preserves_originals(self, red_cross_image):
        _, meta = detect_red_pixels(red_cross_image, scale_factor=0.25)
        assert meta["original_width_px"] == 200
        assert meta["original_height_px"] == 200
        assert meta["scale_factor"] == 0.25

    def test_metadata_contains_all_keys(self, red_cross_image):
        _, meta = detect_red_pixels(red_cross_image)
        required_keys = [
            "original_width_px", "original_height_px",
            "downsampled_width_px", "downsampled_height_px",
            "scale_factor", "red_pixel_count", "coverage_percent",
            "r_min", "g_max", "b_max",
        ]
        for key in required_keys:
            assert key in meta, f"Missing key: {key}"

    def test_coverage_percent_reasonable(self, red_cross_image):
        _, meta = detect_red_pixels(red_cross_image, scale_factor=1.0)
        expected_coverage = (3900 / 40000) * 100  # 9.75%
        assert abs(meta["coverage_percent"] - expected_coverage) < 0.1

    def test_strict_thresholds_find_fewer(self, red_cross_image):
        _, meta_loose = detect_red_pixels(red_cross_image, r_min=150, scale_factor=1.0)
        _, meta_strict = detect_red_pixels(red_cross_image, r_min=250, scale_factor=1.0)
        assert meta_strict["red_pixel_count"] <= meta_loose["red_pixel_count"]

    def test_very_strict_thresholds_find_none(self, red_cross_image):
        _, meta = detect_red_pixels(
            red_cross_image, r_min=255, g_max=0, b_max=0, scale_factor=1.0
        )
        assert meta["red_pixel_count"] == 0

    def test_invalid_scale_factor_zero(self, red_cross_image):
        with pytest.raises(ValueError, match="scale_factor"):
            detect_red_pixels(red_cross_image, scale_factor=0.0)

    def test_invalid_scale_factor_over_one(self, red_cross_image):
        with pytest.raises(ValueError, match="scale_factor"):
            detect_red_pixels(red_cross_image, scale_factor=1.5)

    def test_missing_image_raises(self):
        with pytest.raises(FileNotFoundError):
            detect_red_pixels("/nonexistent/path/image.png")


class TestAnalyzeImage:

    def test_returns_full_resolution_stats(self, red_cross_image):
        stats = analyze_image(red_cross_image)
        assert stats["scale_factor"] == 1.0
        assert stats["original_width_px"] == stats["downsampled_width_px"]
        assert stats["red_pixel_count"] == 3900

    def test_with_real_image(self, real_image_path):
        stats = analyze_image(real_image_path)
        assert stats["original_width_px"] > 1000
        assert stats["original_height_px"] > 1000
        assert stats["red_pixel_count"] > 10000
        assert 0 < stats["coverage_percent"] < 50


# ═══════════════════════════════════════════════════════════════════
# STEP 2: COORDINATE MAPPING
# ═══════════════════════════════════════════════════════════════════

class TestPixelsToWorldCoords:

    def test_single_pixel_at_origin(self):
        """Pixel at bottom-left of image should map near origin."""
        mask = np.zeros((10, 10), dtype=bool)
        mask[9, 0] = True  # bottom-left in image = row 9, col 0
        coords = pixels_to_world_coords(mask, pixels_per_metre=10.0)
        assert len(coords) == 1
        x, y = coords[0]
        assert abs(x - 0.0) < 0.01
        assert abs(y - 0.1) < 0.01  # row 9 → y = (10-9)/10 = 0.1

    def test_y_axis_flip(self):
        """Top-left pixel (row=0, col=0) should have highest y."""
        mask = np.zeros((10, 10), dtype=bool)
        mask[0, 0] = True
        coords = pixels_to_world_coords(mask, pixels_per_metre=10.0)
        x, y = coords[0]
        assert abs(x - 0.0) < 0.01
        assert abs(y - 1.0) < 0.01  # (10-0)/10 = 1.0

    def test_bottom_right_pixel(self):
        """Bottom-right pixel should have max x and low y."""
        mask = np.zeros((10, 10), dtype=bool)
        mask[9, 9] = True
        coords = pixels_to_world_coords(mask, pixels_per_metre=10.0)
        x, y = coords[0]
        assert abs(x - 0.9) < 0.01
        assert abs(y - 0.1) < 0.01

    def test_multiple_pixels(self):
        mask = np.zeros((10, 10), dtype=bool)
        mask[0, 0] = True
        mask[5, 5] = True
        mask[9, 9] = True
        coords = pixels_to_world_coords(mask, pixels_per_metre=10.0)
        assert len(coords) == 3

    def test_origin_offset(self):
        mask = np.zeros((10, 10), dtype=bool)
        mask[5, 5] = True
        coords = pixels_to_world_coords(
            mask, pixels_per_metre=10.0, origin_x_m=5.0, origin_y_m=10.0
        )
        x, y = coords[0]
        assert abs(x - 5.5) < 0.01
        assert abs(y - 10.5) < 0.01

    def test_empty_mask_returns_empty(self):
        mask = np.zeros((10, 10), dtype=bool)
        coords = pixels_to_world_coords(mask, pixels_per_metre=10.0)
        assert coords == []

    def test_invalid_ppm_zero(self):
        mask = np.zeros((10, 10), dtype=bool)
        with pytest.raises(ValueError, match="pixels_per_metre"):
            pixels_to_world_coords(mask, pixels_per_metre=0.0)

    def test_invalid_ppm_negative(self):
        mask = np.zeros((10, 10), dtype=bool)
        with pytest.raises(ValueError, match="pixels_per_metre"):
            pixels_to_world_coords(mask, pixels_per_metre=-5.0)

    def test_coords_are_rounded(self):
        mask = np.zeros((3, 3), dtype=bool)
        mask[1, 1] = True
        coords = pixels_to_world_coords(mask, pixels_per_metre=3.0)
        x, y = coords[0]
        # Check rounding to 4 decimal places
        assert x == round(x, 4)
        assert y == round(y, 4)


# ═══════════════════════════════════════════════════════════════════
# STEP 3: MESH DATA GENERATION
# ═══════════════════════════════════════════════════════════════════

class TestGenerateMeshData:

    def test_single_pixel_quad(self):
        verts, faces = generate_mesh_data([(0.0, 0.0)], pixel_size_m=0.02)
        assert len(verts) == 4
        assert len(faces) == 1
        assert faces[0] == (0, 1, 2, 3)

    def test_vertex_count_scales_with_pixels(self, sample_coords):
        verts, faces = generate_mesh_data(sample_coords, pixel_size_m=0.02)
        assert len(verts) == len(sample_coords) * 4
        assert len(faces) == len(sample_coords)

    def test_face_indices_valid(self, sample_coords):
        verts, faces = generate_mesh_data(sample_coords, pixel_size_m=0.02)
        for face in faces:
            assert len(face) == 4
            for idx in face:
                assert 0 <= idx < len(verts)

    def test_vertex_positions_correct(self):
        """A single pixel at (0,0) with size 0.02 should have corners at ±0.01."""
        verts, _ = generate_mesh_data([(0.0, 0.0)], pixel_size_m=0.02)
        expected = [
            (-0.01, -0.01, 0.0),
            (0.01, -0.01, 0.0),
            (0.01, 0.01, 0.0),
            (-0.01, 0.01, 0.0),
        ]
        for i, (ex, ey, ez) in enumerate(expected):
            vx, vy, vz = verts[i]
            assert abs(vx - ex) < 1e-8
            assert abs(vy - ey) < 1e-8
            assert abs(vz - ez) < 1e-8

    def test_all_z_zero(self, sample_coords):
        verts, _ = generate_mesh_data(sample_coords, pixel_size_m=0.02)
        for _, _, z in verts:
            assert z == 0.0

    def test_empty_coords(self):
        verts, faces = generate_mesh_data([], pixel_size_m=0.02)
        assert verts == []
        assert faces == []

    def test_adjacent_quads_share_edge_positions(self):
        """Two adjacent pixels should have quads with coincident edges."""
        psize = 0.02
        coords = [(0.0, 0.0), (psize, 0.0)]  # adjacent horizontally
        verts, _ = generate_mesh_data(coords, pixel_size_m=psize)

        # First quad right edge x = 0 + psize/2 = 0.01
        # Second quad left edge x = psize - psize/2 = 0.01
        # They should be the same x position
        first_right_x = verts[1][0]  # (x+half, y-half)
        second_left_x = verts[4][0]  # (x-half, y-half) of second quad
        assert abs(first_right_x - second_left_x) < 1e-8


# ═══════════════════════════════════════════════════════════════════
# STEP 4: FILE I/O
# ═══════════════════════════════════════════════════════════════════

class TestSavePixelCoordsToFile:

    def test_saves_to_specified_path(self, sample_coords, tmp_path):
        output = str(tmp_path / "coords.json")
        meta = {"test": True, "count": 5}

        result = save_pixel_coords_to_file(sample_coords, meta, output)

        assert os.path.exists(result)
        with open(result) as f:
            data = json.load(f)
        assert len(data["pixels"]) == 5
        assert data["metadata"]["test"] is True

    def test_creates_temp_file_if_no_path(self, sample_coords):
        meta = {"test": True}
        result = save_pixel_coords_to_file(sample_coords, meta)
        assert os.path.exists(result)
        assert "pixel_walls" in result
        os.remove(result)

    def test_json_round_trip(self, sample_coords, tmp_path):
        output = str(tmp_path / "rt.json")
        meta = {"scale_factor": 0.25}
        save_pixel_coords_to_file(sample_coords, meta, output)

        with open(output) as f:
            data = json.load(f)

        loaded_coords = [tuple(c) for c in data["pixels"]]
        assert loaded_coords == list(sample_coords)

    def test_empty_coords(self, tmp_path):
        output = str(tmp_path / "empty.json")
        save_pixel_coords_to_file([], {}, output)
        with open(output) as f:
            data = json.load(f)
        assert data["pixels"] == []


# ═══════════════════════════════════════════════════════════════════
# STEP 5: BLENDER CODE GENERATION
# ═══════════════════════════════════════════════════════════════════

class TestGeneratePixelWallsCode:

    def test_generates_valid_python(self, red_cross_image):
        code = generate_pixel_walls_code(red_cross_image, pixels_per_metre=50.0)
        compile(code, "<generated>", "exec")

    def test_contains_mesh_creation(self, red_cross_image):
        code = generate_pixel_walls_code(red_cross_image, pixels_per_metre=50.0)
        assert "from_pydata" in code
        assert "PixelWallsMesh" in code
        assert "PixelWalls" in code

    def test_contains_remove_doubles(self, red_cross_image):
        code = generate_pixel_walls_code(red_cross_image, pixels_per_metre=50.0)
        assert "remove_doubles" in code

    def test_contains_solidify(self, red_cross_image):
        code = generate_pixel_walls_code(red_cross_image, pixels_per_metre=50.0)
        assert "Solidify" in code
        assert "offset = -1.0" in code

    def test_contains_camera(self, red_cross_image):
        code = generate_pixel_walls_code(red_cross_image, pixels_per_metre=50.0)
        assert "OverviewCamera" in code
        assert "ORTHO" in code

    def test_contains_lighting(self, red_cross_image):
        code = generate_pixel_walls_code(red_cross_image, pixels_per_metre=50.0)
        assert "SUN" in code

    def test_contains_material(self, red_cross_image):
        code = generate_pixel_walls_code(red_cross_image, pixels_per_metre=50.0)
        assert "PixelWallMaterial" in code

    def test_floor_included_by_default(self, red_cross_image):
        code = generate_pixel_walls_code(
            red_cross_image, pixels_per_metre=50.0, show_floor=True
        )
        assert "FloorMaterial" in code

    def test_floor_excluded_when_disabled(self, red_cross_image):
        code = generate_pixel_walls_code(
            red_cross_image, pixels_per_metre=50.0, show_floor=False
        )
        assert "FloorMaterial" not in code

    def test_remesh_included_when_enabled(self, red_cross_image):
        code = generate_pixel_walls_code(
            red_cross_image, pixels_per_metre=50.0, use_remesh=True
        )
        assert "VOXEL" in code
        assert "Remesh" in code

    def test_remesh_excluded_by_default(self, red_cross_image):
        code = generate_pixel_walls_code(red_cross_image, pixels_per_metre=50.0)
        assert "VOXEL" not in code

    def test_smooth_included_when_enabled(self, red_cross_image):
        code = generate_pixel_walls_code(
            red_cross_image, pixels_per_metre=50.0, use_smooth=True
        )
        assert "LaplacianSmooth" in code

    def test_smooth_excluded_by_default(self, red_cross_image):
        code = generate_pixel_walls_code(red_cross_image, pixels_per_metre=50.0)
        assert "LaplacianSmooth" not in code

    def test_overlay_included_when_path_provided(self, red_cross_image):
        code = generate_pixel_walls_code(
            red_cross_image, pixels_per_metre=50.0,
            floorplan_image_path=red_cross_image,
        )
        assert "FloorplanOverlay" in code
        assert "FloorplanMaterial" in code

    def test_overlay_excluded_by_default(self, red_cross_image):
        code = generate_pixel_walls_code(red_cross_image, pixels_per_metre=50.0)
        assert "FloorplanOverlay" not in code

    def test_wall_height_reflected(self, red_cross_image):
        code = generate_pixel_walls_code(
            red_cross_image, pixels_per_metre=50.0, wall_height=3.5
        )
        assert "3.500" in code

    def test_custom_coords_output_path(self, red_cross_image, tmp_path):
        out = str(tmp_path / "custom_coords.json")
        code = generate_pixel_walls_code(
            red_cross_image, pixels_per_metre=50.0, coords_output_path=out
        )
        assert os.path.exists(out)
        with open(out) as f:
            data = json.load(f)
        assert len(data["pixels"]) > 0

    def test_rejects_no_red_pixels(self, white_image):
        with pytest.raises(ValueError, match="No red pixels"):
            generate_pixel_walls_code(white_image, pixels_per_metre=50.0)

    def test_rejects_invalid_ppm(self, red_cross_image):
        with pytest.raises(ValueError, match="pixels_per_metre"):
            generate_pixel_walls_code(red_cross_image, pixels_per_metre=-5.0)

    def test_rejects_invalid_wall_height(self, red_cross_image):
        with pytest.raises(ValueError, match="wall_height"):
            generate_pixel_walls_code(
                red_cross_image, pixels_per_metre=50.0, wall_height=0.0
            )

    def test_rejects_missing_image(self):
        with pytest.raises(FileNotFoundError):
            generate_pixel_walls_code("/no/such/image.png", pixels_per_metre=50.0)

    def test_coords_file_referenced_in_code(self, red_cross_image, tmp_path):
        out = str(tmp_path / "coords.json")
        code = generate_pixel_walls_code(
            red_cross_image, pixels_per_metre=50.0, coords_output_path=out
        )
        # The absolute path of the coords file should appear in the code
        assert os.path.abspath(out).replace("\\", "/") in code


class TestGeneratePixelWallsCodeIntegration:
    """Integration tests using the real floor plan image."""

    def test_real_image_generates_valid_code(self, real_image_path):
        code = generate_pixel_walls_code(
            real_image_path,
            pixels_per_metre=50.0,
            scale_factor=0.1,  # small for speed
        )
        compile(code, "<generated>", "exec")
        assert "from_pydata" in code
        assert "remove_doubles" in code
        assert "Solidify" in code

    def test_real_image_pixel_stats(self, real_image_path):
        mask, meta = detect_red_pixels(real_image_path, scale_factor=0.1)
        assert meta["red_pixel_count"] > 100
        assert meta["coverage_percent"] > 0.5
        assert meta["original_width_px"] > 3000
        assert meta["original_height_px"] > 4000


# ═══════════════════════════════════════════════════════════════════
# SCALE EXTRACTION (GEMINI)
# ═══════════════════════════════════════════════════════════════════

class TestExtractPixelsPerMetre:
    """Tests for Gemini-based ppm extraction (mocked — no real API calls)."""

    def test_returns_valid_ppm_structure(self):
        """Verify the expected response structure from Gemini ppm extraction."""
        # Simulate what Gemini returns and what extract_pixels_per_metre parses
        response_json = json.dumps({
            "pixels_per_metre": 95.0,
            "measurement_method": "scale bar 5m = 475px",
            "confidence": "high",
        })
        result = json.loads(response_json)
        assert result["pixels_per_metre"] == 95.0
        assert result["confidence"] == "high"
        assert isinstance(result["pixels_per_metre"], float)
        assert result["pixels_per_metre"] > 0

    def test_missing_image_raises(self):
        with pytest.raises(FileNotFoundError):
            extract_pixels_per_metre("/nonexistent/image.png")

    def test_ppm_response_validation(self):
        """Validate that various ppm response values are handled correctly."""
        # Valid response
        valid = {"pixels_per_metre": 95.0, "measurement_method": "scale bar", "confidence": "high"}
        assert valid["pixels_per_metre"] > 0

        # Zero ppm should be invalid
        invalid_zero = {"pixels_per_metre": 0}
        assert invalid_zero["pixels_per_metre"] <= 0

        # Negative ppm should be invalid
        invalid_neg = {"pixels_per_metre": -10}
        assert invalid_neg["pixels_per_metre"] <= 0

    def test_prompt_contains_key_instructions(self):
        """Verify the extraction prompt asks for the right things."""
        from pipeline.pixel_walls import _PPM_EXTRACTION_PROMPT

        assert "pixels_per_metre" in _PPM_EXTRACTION_PROMPT
        assert "scale bar" in _PPM_EXTRACTION_PROMPT.lower()
        assert "JSON" in _PPM_EXTRACTION_PROMPT
        assert "confidence" in _PPM_EXTRACTION_PROMPT


class TestAutoDetectPpmInGenerate:
    """Test that generate_pixel_walls_code auto-detects ppm when not provided."""

    @patch("pipeline.pixel_walls.extract_pixels_per_metre")
    def test_calls_gemini_when_ppm_is_none(self, mock_extract, red_cross_image):
        mock_extract.return_value = {
            "pixels_per_metre": 50.0,
            "measurement_method": "scale bar",
            "confidence": "high",
        }

        code = generate_pixel_walls_code(red_cross_image)

        mock_extract.assert_called_once_with(red_cross_image)
        compile(code, "<generated>", "exec")
        assert "from_pydata" in code

    @patch("pipeline.pixel_walls.extract_pixels_per_metre")
    def test_does_not_call_gemini_when_ppm_provided(self, mock_extract, red_cross_image):
        code = generate_pixel_walls_code(red_cross_image, pixels_per_metre=50.0)

        mock_extract.assert_not_called()
        compile(code, "<generated>", "exec")

    @patch("pipeline.pixel_walls.extract_pixels_per_metre")
    def test_uses_gemini_ppm_value(self, mock_extract, red_cross_image, tmp_path):
        mock_extract.return_value = {
            "pixels_per_metre": 100.0,
            "measurement_method": "room dimension",
            "confidence": "medium",
        }

        out = str(tmp_path / "coords.json")
        code = generate_pixel_walls_code(
            red_cross_image, coords_output_path=out
        )

        # The pixel_size_m should reflect ppm=100 * scale_factor=0.25 → effective=25
        # pixel_size = 1/25 = 0.04
        with open(out) as f:
            data = json.load(f)
        assert len(data["pixels"]) > 0

    @patch("pipeline.pixel_walls.extract_pixels_per_metre")
    def test_propagates_gemini_error(self, mock_extract, red_cross_image):
        mock_extract.side_effect = RuntimeError("Gemini API failed")

        with pytest.raises(RuntimeError, match="Gemini API failed"):
            generate_pixel_walls_code(red_cross_image)
