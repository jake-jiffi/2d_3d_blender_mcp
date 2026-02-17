"""Run a single prompt variant and save result to output/variant_<name>.json"""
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

# Import variant functions and scoring
from prompt_variants import VARIANTS, score_result

def main():
    variant_name = sys.argv[1]
    if variant_name not in VARIANTS:
        print(f"Unknown variant: {variant_name}")
        sys.exit(1)

    api_key = os.environ.get("GEMINI_API_KEY")
    client = genai.Client(api_key=api_key)
    model = os.environ.get("GEMINI_PRIMARY_MODEL", "gemini-3-pro-preview")
    image = Image.open("testing_samples/cropped.jpg")
    prompt_fn = VARIANTS[variant_name]
    prompt = prompt_fn().replace("<filename>", "cropped.jpg")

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
        score = score_result(result, variant_name)

        output = {
            "variant": variant_name,
            "score": score,
            "elapsed": round(elapsed, 1),
            "result": result,
            "error": None,
        }
    except Exception as e:
        elapsed = time.time() - start
        output = {
            "variant": variant_name,
            "score": {"total": -100},
            "elapsed": round(elapsed, 1),
            "result": None,
            "error": str(e),
        }

    outpath = f"output/variant_{variant_name}.json"
    with open(outpath, "w") as f:
        json.dump(output, f, indent=2)

    s = output["score"]
    print(f"{variant_name}: score={s['total']:.1f}  "
          f"rooms={s.get('rooms_matched','?')}/{s.get('rooms_expected','?')}  "
          f"FP={s.get('false_positives',[])}  "
          f"time={output['elapsed']}s")

if __name__ == "__main__":
    main()
