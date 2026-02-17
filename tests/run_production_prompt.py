"""Test the production prompt from prompts/gemini_floorplan_prompt.md and score it."""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from google import genai
from google.genai import types
from PIL import Image
from prompt_variants import score_result

def main():
    api_key = os.environ.get("GEMINI_API_KEY")
    client = genai.Client(api_key=api_key)
    model = os.environ.get("GEMINI_PRIMARY_MODEL", "gemini-3-pro-preview")
    image = Image.open("testing_samples/cropped.jpg")

    # Load production prompt
    prompt_path = Path(__file__).resolve().parent.parent / "prompts" / "gemini_floorplan_prompt.md"
    prompt = prompt_path.read_text().replace("<filename>", "cropped.jpg")

    print(f"Model: {model}")
    print(f"Prompt: {prompt_path}")
    print(f"Running production prompt test...", flush=True)

    start = time.time()
    try:
        response = client.models.generate_content(
            model=model,
            contents=[image, prompt],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
            ),
        )
        elapsed = time.time() - start
        raw = response.text.strip()
        result = json.loads(raw)
        score = score_result(result, "production_hybrid")

        output = {
            "variant": "production_hybrid",
            "score": score,
            "elapsed": round(elapsed, 1),
            "result": result,
            "error": None,
        }
    except Exception as e:
        elapsed = time.time() - start
        output = {
            "variant": "production_hybrid",
            "score": {"total": -100},
            "elapsed": round(elapsed, 1),
            "result": None,
            "error": str(e),
        }

    outpath = "output/variant_production_hybrid.json"
    with open(outpath, "w") as f:
        json.dump(output, f, indent=2)

    s = output["score"]
    if output["error"]:
        print(f"ERROR: {output['error']}")
    else:
        print(f"\nProduction hybrid: score={s['total']:.1f}")
        print(f"  Rooms:          {s.get('rooms_matched','?')}/{s.get('rooms_expected','?')}  matched={s.get('matched_rooms',[])}")
        print(f"  Missing:        {s.get('missing_rooms', [])}")
        print(f"  FPs:            {s.get('false_positives',[])}  penalty={s.get('fp_penalty',0)}")
        print(f"  Kitchen/Dining: {s.get('kitchen_dining',0)}/10")
        print(f"  Exterior:       {s.get('exterior_handling',0)}/10")
        print(f"  Coords:         {s.get('coords_non_negative',0)}/5")
        print(f"  Perimeter:      {s.get('perimeter_closes',0)}/5")
        print(f"  Connectivity:   {s.get('wall_connectivity',0)}/10")
        print(f"  Wall count:     {s.get('wall_count',0)}/10  ({s.get('ext_wall_count',0)}ext+{s.get('int_wall_count',0)}int)")
        print(f"  Scale:          {s.get('scale_confidence',0)}/5")
        print(f"  Openings:       {s.get('openings',0)}/5  count={s.get('opening_count',0)}")
        print(f"  Time:           {output['elapsed']}s")
        print(f"\nCompare: v08_twophase=73.0  v02_openplan=63.9")

    print(f"\nFull result saved to {outpath}")

if __name__ == "__main__":
    main()
