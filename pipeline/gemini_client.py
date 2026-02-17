"""
Direct Google Gemini API client for the 2D-to-3D pipeline.

Primary use: Floorplan image → JSON extraction (gemini-3-pro-preview)
Fallback use: Review/validation when Claude Vision struggles (gemini-2.5-flash-lite)
"""

import json
import os
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types
from PIL import Image

# Load .env from project root
_project_root = Path(__file__).resolve().parent.parent
load_dotenv(_project_root / ".env")

# Defaults
_DEFAULT_PRIMARY_MODEL = "gemini-3-pro-preview"
_DEFAULT_FALLBACK_MODEL = "gemini-2.5-flash-lite"


def _get_client() -> genai.Client:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set in environment or .env file")
    return genai.Client(api_key=api_key)


def _model_name(tier: str) -> str:
    if tier == "primary":
        return os.environ.get("GEMINI_PRIMARY_MODEL", _DEFAULT_PRIMARY_MODEL)
    return os.environ.get("GEMINI_FALLBACK_MODEL", _DEFAULT_FALLBACK_MODEL)


def _load_prompt(prompt_name: str) -> str:
    prompt_path = _project_root / "prompts" / prompt_name
    if not prompt_path.exists():
        raise FileNotFoundError(f"Prompt file not found: {prompt_path}")
    return prompt_path.read_text()


def analyze_floorplan(image_path: str, source_filename: str = None) -> dict:
    """Send a floorplan image to Gemini 3 Pro Preview for JSON extraction.

    Args:
        image_path: Path to the floorplan image file.
        source_filename: Optional filename to embed in the prompt for metadata.

    Returns:
        Parsed JSON dict with rooms, doors, windows, and metadata.

    Raises:
        RuntimeError: If the API call fails or response isn't valid JSON.
    """
    client = _get_client()
    model = _model_name("primary")

    image = Image.open(image_path)
    prompt = _load_prompt("gemini_floorplan_prompt.md")

    if source_filename:
        prompt = prompt.replace("<filename>", source_filename)
    else:
        prompt = prompt.replace("<filename>", Path(image_path).name)

    response = client.models.generate_content(
        model=model,
        contents=[image, prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
        ),
    )

    raw = response.text.strip()

    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise RuntimeError(
            f"Gemini returned invalid JSON from {model}.\n"
            f"Parse error: {e}\n"
            f"Raw response (first 500 chars): {raw[:500]}"
        )


def review_output(content: str, task: str) -> str:
    """Send content to Gemini for review/validation (uses cheap fallback model).

    Args:
        content: The content to review (JSON, code, description, etc.)
        task: What to review for (e.g. "Check wall segments for gaps or overlaps")

    Returns:
        Gemini's review text response.
    """
    client = _get_client()
    model = _model_name("fallback")

    prompt = (
        f"You are reviewing output from a 2D-to-3D floorplan pipeline.\n\n"
        f"TASK: {task}\n\n"
        f"CONTENT:\n{content}"
    )

    response = client.models.generate_content(
        model=model,
        contents=[prompt],
    )

    return response.text


def review_image(image_path: str, task: str) -> str:
    """Send an image to Gemini for visual review (uses cheap fallback model).

    Args:
        image_path: Path to the image file.
        task: What to check for (e.g. "Does this 3D render match the floorplan?")

    Returns:
        Gemini's review text response.
    """
    client = _get_client()
    model = _model_name("fallback")

    image = Image.open(image_path)
    prompt = (
        f"You are reviewing output from a 2D-to-3D floorplan pipeline.\n\n"
        f"TASK: {task}"
    )

    response = client.models.generate_content(
        model=model,
        contents=[image, prompt],
    )

    return response.text
