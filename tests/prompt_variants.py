"""
10 prompt variants for floorplan wall extraction.
Each variant modifies the base approach to test different strategies.
Run with: python3 tests/prompt_variants.py
"""

import json
import os
import sys
import time
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from google import genai
from google.genai import types
from PIL import Image
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# ─── Ground truth ───────────────────────────────────────────────
EXPECTED_INTERIOR_ROOMS = {
    "MASTER BED", "WIR", "ENS", "KITCHEN/DINING",  # kitchen+dining = one room
    "BED 4", "BATH", "LIVING", "BED 3", "ENTRY", "BED 2"
}
# Acceptable name variants
ROOM_ALIASES = {
    "MASTER BED": ["MASTER BED", "MASTER BEDROOM", "MASTER"],
    "WIR": ["WIR", "WALK-IN ROBE", "WALK IN ROBE", "W.I.R", "W.I.R."],
    "ENS": ["ENS", "ENSUITE", "EN-SUITE", "EN SUITE"],
    "KITCHEN/DINING": ["KITCHEN/DINING", "KITCHEN AND DINING", "KITCHEN & DINING",
                        "KITCHEN + DINING", "KITCHEN-DINING"],
    "BED 4": ["BED 4", "BEDROOM 4", "BED4"],
    "BATH": ["BATH", "BATHROOM", "MAIN BATH"],
    "LIVING": ["LIVING", "LIVING ROOM", "LOUNGE"],
    "BED 3": ["BED 3", "BEDROOM 3", "BED3"],
    "ENTRY": ["ENTRY", "ENTRY AREA", "ENTRANCE", "FOYER", "HALLWAY"],
    "BED 2": ["BED 2", "BEDROOM 2", "BED2"],
}

EXPECTED_EXTERIOR_SPACES = {
    "COVERED ENTERTAINING DECK", "DECK_FRONT", "DECK_REAR", "CARPORT"
}
EXTERIOR_ALIASES = {
    "COVERED ENTERTAINING DECK": ["COVERED ENTERTAINING DECK", "ENTERTAINING DECK",
                                    "COVERED DECK", "ENTERTAINMENT DECK"],
    "DECK_FRONT": ["DECK", "FRONT DECK", "DECK (FRONT)"],
    "DECK_REAR": ["DECK", "REAR DECK", "DECK (REAR)", "SIDE DECK", "DECK (SIDE)"],
    "CARPORT": ["CARPORT"],
}

# Rooms that should NOT appear (false positives)
FALSE_POSITIVE_ROOMS = [
    "ROBE", "LINEN", "HALL", "HALLWAY", "CORRIDOR", "PANTRY", "STORE",
    "LAUNDRY", "L'DRY", "LDRY", "WC", "TOILET"
]
# Actually L'DRY might be a real room - let's see what the user says
# For now, mark it as "acceptable but not expected"
ACCEPTABLE_EXTRA = ["L'DRY", "LAUNDRY", "LDRY", "L'DRY"]

IMAGE_PATH = "testing_samples/cropped.jpg"


# ─── Prompt variants ────────────────────────────────────────────

COORDINATE_SYSTEM = """
## COORDINATE SYSTEM
- Origin (0, 0) is at the BOTTOM-LEFT corner of the main building footprint
- X increases to the RIGHT
- Y increases UPWARD
- All measurements in METRES
- ALL coordinates must be non-negative (0 or positive). If the building has protrusions, shift the origin to encompass the full footprint.
"""

SCALE_CALIBRATION = """
## STEP 1: CALIBRATE SCALE
1. Find the scale bar. Measure its pixel length.
2. Calculate pixels_per_metre = scale bar pixel length / scale bar metre value.
3. Cross-validate: measure 2-3 labeled rooms in pixels. Check pixel_width / pixels_per_metre ≈ labeled width. If >10% off, recalibrate using labeled rooms.
4. Record scale_confidence: "high" if within 5%, "medium" within 10%, "low" if >10% disagreement.
"""

WALL_RULES_BASE = """
## WALL EXTRACTION RULES
- Walls are the thick black lines in the floorplan
- Each wall segment is a line from (x1,y1) to (x2,y2) with a thickness
- Walls CAN be at any angle — not just horizontal/vertical. Trace the actual direction.
- Walls CAN be curved — if so, approximate with multiple short straight segments
- Wall endpoints must connect — no floating segments
- A wall with a door/window is ONE segment with an opening, not split into pieces
- External walls form the building perimeter
- Internal walls divide interior space into rooms
"""

OUTPUT_FORMAT = """
## OUTPUT FORMAT
Return ONLY valid JSON:
{
  "metadata": {
    "source_image": "<filename>",
    "scale_reference_m": <number>,
    "pixels_per_metre": <number>,
    "scale_confidence": "<high|medium|low>",
    "total_floor_area_m2": <number>,
    "building_width_m": <number>,
    "building_depth_m": <number>
  },
  "building_perimeter": [[x,y], ...],
  "walls": [
    {
      "id": "wall_001",
      "x1": <number>, "y1": <number>,
      "x2": <number>, "y2": <number>,
      "wall_type": "<external|internal>",
      "thickness_m": <number>,
      "rooms_left": "<room name or null>",
      "rooms_right": "<room name or null>",
      "openings": [{"type": "<single|double|sliding|bifold|window>", "position_along_wall_m": <number>, "width_m": <number>}]
    }
  ],
  "rooms": [
    {
      "name": "<ROOM NAME>",
      "label_dimensions": "<text or null>",
      "center_x_m": <number>,
      "center_y_m": <number>,
      "is_exterior": <boolean>,
      "is_separate_structure": <boolean>
    }
  ]
}
"""

def variant_1():
    """Baseline: direct wall tracing"""
    return f"""You are a precise architectural floorplan analyzer. Extract walls, rooms, and openings.

{COORDINATE_SYSTEM}
{SCALE_CALIBRATION}

## STEP 2: TRACE BUILDING PERIMETER
Walk clockwise around the exterior walls. Record every corner as [x,y]. Must form a closed polygon. All coordinates non-negative.

## STEP 3: EXTRACT WALLS
{WALL_RULES_BASE}
For each wall: id, x1, y1, x2, y2, wall_type, thickness_m, rooms_left, rooms_right, openings.

## STEP 4: IDENTIFY ROOMS
List every enclosed interior space and exterior space visible in the floorplan.
- If two labeled areas share an open-plan space with no wall between them, they are ONE room (combine names like "KITCHEN/DINING")
- Exterior spaces (decks, covered areas, carport) are listed but do NOT have walls around them — they are open
- Include small rooms: robes, ensuites, walk-in robes
- Do NOT invent rooms that aren't visible

## STEP 5: OPENINGS
Doors (arc=single, two arcs=double, parallel lines=sliding, zigzag=bifold) and windows (thin parallel lines on walls).
{OUTPUT_FORMAT}"""


def variant_2():
    """Emphasis on open-plan detection"""
    return f"""You are analyzing a residential floorplan. Extract the wall geometry precisely.

{COORDINATE_SYSTEM}
{SCALE_CALIBRATION}

## CRITICAL: OPEN-PLAN DETECTION
Before extracting walls, scan for open-plan areas:
- If KITCHEN and DINING have NO wall between them (just an opening or shared space), treat as ONE room: "KITCHEN/DINING"
- If LIVING and DINING flow together with no wall, treat as ONE room
- A room boundary REQUIRES a physical wall. No wall = same room.

## STEP 2: TRACE PERIMETER (clockwise, closed polygon, all coords >= 0)

## STEP 3: EXTRACT WALLS
{WALL_RULES_BASE}

## STEP 4: ROOMS
Interior rooms only have walls. Exterior spaces (decks, carport) are open — list them but no walls.
Do NOT create false rooms. Only list spaces you can clearly identify.

## STEP 5: OPENINGS
{OUTPUT_FORMAT}"""


def variant_3():
    """Room-first: identify rooms, then trace walls between them"""
    return f"""You are analyzing a 2D floorplan to extract precise wall geometry.

{COORDINATE_SYSTEM}
{SCALE_CALIBRATION}

## STEP 2: IDENTIFY ALL ROOMS FIRST
Before tracing any walls, list every space you can identify:
- Read all text labels in the image
- For each label, note the room name and any dimension text
- If two labels share one open space (no dividing wall), combine them (e.g., "KITCHEN/DINING")
- Classify: interior (has walls) vs exterior (deck, carport — open, no walls)

## STEP 3: TRACE BUILDING PERIMETER
Walk clockwise. Closed polygon. All coordinates >= 0.
Buildings are NOT always rectangular — follow the actual shape including steps, indentations, and protrusions.

## STEP 4: TRACE WALLS BETWEEN ROOMS
{WALL_RULES_BASE}
For each wall, identify which room is on each side.
Only create walls where you see a wall line in the image. No wall line = no wall.

## STEP 5: OPENINGS
{OUTPUT_FORMAT}"""


def variant_4():
    """Shape-aware: emphasis on non-rectangular buildings"""
    return f"""You are a floorplan geometry extractor. This building may have irregular shapes.

{COORDINATE_SYSTEM}
{SCALE_CALIBRATION}

## BUILDING SHAPE AWARENESS
- Buildings are NOT always rectangular. They have steps, protrusions, L-shapes, and complex outlines.
- Shift origin so ALL coordinates are >= 0 (encompass the full footprint).
- The perimeter polygon may have many corners — include every direction change.
- Walls can be at ANY angle (0°, 45°, or any other). Curved walls should be approximated as multiple short segments.

## STEP 2: TRACE PERIMETER
Follow the outer wall edge clockwise. Every corner is a point. Close the polygon.

## STEP 3: WALLS
{WALL_RULES_BASE}
- Exterior walls: form the perimeter
- Interior walls: divide rooms. Only where wall lines exist in the image.

## STEP 4: ROOMS
- Interior rooms bounded by walls
- Open-plan areas (no dividing wall between labeled spaces) = one combined room
- Exterior spaces (decks, carport) listed but NOT walled
- Only rooms you can see. No hallucinations.

## STEP 5: OPENINGS
{OUTPUT_FORMAT}"""


def variant_5():
    """Strict validation: count and verify"""
    return f"""You are analyzing a floorplan. Extract walls with extreme precision.

{COORDINATE_SYSTEM}
{SCALE_CALIBRATION}

## STEP 2: ROOM INVENTORY (do this FIRST)
Count every labeled space in the image. For each:
- Exact label text
- Is it enclosed by walls? (interior room)
- Is it open/outdoor? (exterior space — no walls)
- Does it share open-plan space with another label? (combine as one room)
Write this inventory before proceeding.

## STEP 3: PERIMETER
Trace exterior walls clockwise as polygon. All coords >= 0. Include every step/indent.

## STEP 4: WALLS
{WALL_RULES_BASE}

## STEP 5: VALIDATE
Before outputting:
- Every interior room must be bounded by walls on all sides
- Exterior spaces must NOT have walls attributed to them
- Every wall must connect at both ends
- Labeled dimensions must match wall-to-wall distances within 10%
- No duplicate walls
- Perimeter must close

## STEP 6: OPENINGS
{OUTPUT_FORMAT}"""


def variant_6():
    """Minimalist prompt — less is more"""
    return f"""Extract the wall geometry from this floorplan image.

{COORDINATE_SYSTEM}

Scale: use the scale bar AND labeled room dimensions to calibrate. Cross-check both.

Perimeter: trace the building outline clockwise as [x,y] points. All coordinates >= 0.

Walls: every wall as a segment (x1,y1)→(x2,y2) with type (external/internal), thickness, rooms on each side, and any door/window openings.

Rooms: list each enclosed space. If two labeled areas have no wall between them, they're one room (e.g., "KITCHEN/DINING"). Outdoor spaces (decks, carport) have NO walls.

Walls can be any angle or curve. Buildings are not always rectangular.
{OUTPUT_FORMAT}"""


def variant_7():
    """Negative examples: what NOT to do"""
    return f"""You are extracting wall geometry from a floorplan.

{COORDINATE_SYSTEM}
{SCALE_CALIBRATION}

## COMMON MISTAKES TO AVOID
- Do NOT split open-plan rooms. If Kitchen and Dining share one space with no wall, output ONE room "KITCHEN/DINING"
- Do NOT add walls around exterior spaces (decks, carport). They are open.
- Do NOT invent rooms that aren't labeled or clearly visible (no "HALL", "CORRIDOR", "PASSAGE" unless explicitly shown)
- Do NOT use negative coordinates. Shift origin if building has protrusions.
- Do NOT split a wall at a door/window. It's one wall with an opening.
- Do NOT assume the building is rectangular. Follow the actual shape.

## EXTRACTION STEPS
1. Calibrate scale from scale bar + labeled room dimensions
2. Trace building perimeter clockwise (closed polygon, all coords >= 0)
3. Extract every wall segment with endpoints, type, thickness, rooms, openings
4. List rooms (interior enclosed spaces only)
5. List exterior spaces separately (no walls)

{WALL_RULES_BASE}
{OUTPUT_FORMAT}"""


def variant_8():
    """Two-phase: dimensions first, then geometry"""
    return f"""You are extracting floorplan geometry in two phases.

{COORDINATE_SYSTEM}

## PHASE 1: DIMENSIONS AND LAYOUT
1. Find the scale bar. Calculate pixels_per_metre.
2. List EVERY labeled dimension in the image (e.g., "MASTER BED 4.8m x 3.9m").
3. Verify: measure each labeled room in pixels, convert to metres, compare to label. Adjust scale if needed.
4. Determine overall building width and depth.

## PHASE 2: WALL GEOMETRY
1. Trace the building perimeter clockwise. All coordinates >= 0. Include every step/corner.
2. Trace every interior wall.
{WALL_RULES_BASE}

## ROOM IDENTIFICATION
- If two labeled areas (e.g., Kitchen, Dining) share one open space with no dividing wall, combine: "KITCHEN/DINING"
- Outdoor areas (decks, carport) are spaces, NOT walled rooms
- Only list rooms you can clearly see. No guessing.

## OPENINGS
Doors and windows within wall segments.
{OUTPUT_FORMAT}"""


def variant_9():
    """Explicit room list approach"""
    return f"""Extract wall geometry from this floorplan.

{COORDINATE_SYSTEM}
{SCALE_CALIBRATION}

## STEP 2: READ ALL LABELS
Read every text label visible in the image. List them exactly as written.

## STEP 3: CLASSIFY SPACES
For each label:
- INTERIOR ROOM: enclosed by walls (bedrooms, bathroom, kitchen, living, etc.)
- EXTERIOR SPACE: open/outdoor (deck, carport). These are NOT enclosed by walls.
- COMBINED ROOM: if two labels share one open area with no wall, combine (e.g., "KITCHEN/DINING")
- IGNORE: labels that are not spaces (address, scale text, area calculations)

## STEP 4: PERIMETER
Trace the building outline clockwise. Every direction change is a point. Closed polygon. All coordinates >= 0.
The building has SHAPE — it is not a simple rectangle. Follow the actual wall lines.

## STEP 5: WALLS
{WALL_RULES_BASE}
- Only create walls where wall LINES exist in the image
- Exterior spaces have NO walls

## STEP 6: OPENINGS
{OUTPUT_FORMAT}"""


def variant_10():
    """Structured thinking: step-by-step reasoning"""
    return f"""You are performing precise geometric extraction from a floorplan image.

{COORDINATE_SYSTEM}

## METHODOLOGY
Follow this exact sequence. Each step builds on the previous.

### A. SCALE CALIBRATION
1. Locate scale bar → measure pixel length → calculate pixels_per_metre
2. Locate 3 labeled rooms → measure in pixels → convert to metres → compare to labels
3. If disagreement > 5%, use the average of scale bar and room-based calibrations

### B. SPACE IDENTIFICATION
1. Read every text label in the image
2. For each label, determine: is it a room name? dimension text? title? area calculation?
3. Group room labels into: interior rooms, exterior spaces
4. Check for open-plan areas: if two labeled spaces have no wall between them, they are ONE room

### C. BUILDING OUTLINE
1. Find the outermost wall at the bottom-left → this is origin (0,0)
2. If building protrudes left or down, shift origin so all coords >= 0
3. Walk clockwise along exterior wall, recording every corner
4. Close the polygon

### D. WALL TRACING
{WALL_RULES_BASE}
1. Start with exterior walls (should match perimeter)
2. Then interior walls (connecting to exterior or other interior walls)
3. For each wall: measure start/end points, thickness, identify rooms on each side
4. Record any openings (doors/windows) with position and width

### E. EXTERIOR SPACES
Decks, covered areas, carport — list as spaces but do NOT add walls for them.
{OUTPUT_FORMAT}"""


VARIANTS = {
    "v01_baseline": variant_1,
    "v02_openplan": variant_2,
    "v03_roomfirst": variant_3,
    "v04_shapeaware": variant_4,
    "v05_strictval": variant_5,
    "v06_minimalist": variant_6,
    "v07_negexamples": variant_7,
    "v08_twophase": variant_8,
    "v09_explicitlist": variant_9,
    "v10_structured": variant_10,
}


# ─── Scoring ────────────────────────────────────────────────────

def match_room(name, expected_key):
    """Check if a room name matches an expected room (using aliases)."""
    aliases = ROOM_ALIASES.get(expected_key, [expected_key])
    return name.upper().strip() in [a.upper() for a in aliases]


def match_exterior(name, expected_key):
    """Check if an exterior space name matches."""
    aliases = EXTERIOR_ALIASES.get(expected_key, [expected_key])
    return name.upper().strip() in [a.upper() for a in aliases]


def score_result(result, variant_name):
    """Score a single extraction result against ground truth."""
    scores = {}
    rooms = result.get("rooms", [])
    walls = result.get("walls", [])
    perimeter = result.get("building_perimeter", [])
    meta = result.get("metadata", {})

    interior_rooms = [r for r in rooms if not r.get("is_exterior", False)]
    exterior_spaces = [r for r in rooms if r.get("is_exterior", False)]

    # 1. Room accuracy (max 30 pts)
    matched_expected = set()
    for r in interior_rooms:
        rname = r["name"].upper().strip()
        for exp_key in EXPECTED_INTERIOR_ROOMS:
            if match_room(r["name"], exp_key):
                matched_expected.add(exp_key)

    # Also check for combined kitchen/dining
    room_names_upper = [r["name"].upper().strip() for r in interior_rooms]
    kitchen_dining_combined = any("KITCHEN" in n and "DINING" in n for n in room_names_upper)
    kitchen_separate = "KITCHEN" in room_names_upper and "DINING" in room_names_upper
    if kitchen_dining_combined:
        matched_expected.add("KITCHEN/DINING")
    elif kitchen_separate:
        # Kitchen and dining exist separately — penalty
        matched_expected.discard("KITCHEN/DINING")

    room_hits = len(matched_expected)
    room_expected = len(EXPECTED_INTERIOR_ROOMS)
    room_accuracy = (room_hits / room_expected) * 30
    scores["room_accuracy"] = round(room_accuracy, 1)
    scores["rooms_matched"] = room_hits
    scores["rooms_expected"] = room_expected
    scores["matched_rooms"] = sorted(matched_expected)
    scores["missing_rooms"] = sorted(EXPECTED_INTERIOR_ROOMS - matched_expected)

    # 2. False positive penalty (max -15 pts)
    false_positives = []
    for r in interior_rooms:
        rname = r["name"].upper().strip()
        is_match = any(match_room(r["name"], k) for k in EXPECTED_INTERIOR_ROOMS)
        is_acceptable = any(rname == a.upper() for a in ACCEPTABLE_EXTRA)
        if not is_match and not is_acceptable:
            false_positives.append(r["name"])

    fp_penalty = min(len(false_positives) * 5, 15)
    scores["false_positives"] = false_positives
    scores["fp_penalty"] = -fp_penalty

    # 3. Kitchen/Dining handling (max 10 pts)
    if kitchen_dining_combined:
        scores["kitchen_dining"] = 10  # Combined correctly
    elif kitchen_separate:
        scores["kitchen_dining"] = 0   # Wrong — split them
    else:
        scores["kitchen_dining"] = 0   # Missing entirely

    # 4. Exterior spaces correct (max 10 pts)
    ext_has_walls = False
    ext_names = [r["name"].upper() for r in exterior_spaces]
    for w in walls:
        rl = (w.get("rooms_left") or "").upper()
        rr = (w.get("rooms_right") or "").upper()
        for en in ext_names:
            if en in rl or en in rr:
                if w.get("wall_type") != "external":
                    ext_has_walls = True

    exterior_correct = len(exterior_spaces) > 0 and not ext_has_walls
    scores["exterior_handling"] = 10 if exterior_correct else 0

    # 5. Coordinate quality (max 10 pts)
    all_coords = []
    for w in walls:
        all_coords.extend([w["x1"], w["y1"], w["x2"], w["y2"]])
    for pt in perimeter:
        all_coords.extend(pt)

    has_negative = any(c < -0.01 for c in all_coords) if all_coords else True
    scores["coords_non_negative"] = 0 if has_negative else 5

    # Check perimeter closes
    if len(perimeter) >= 3:
        first, last = perimeter[0], perimeter[-1]
        closes = abs(first[0] - last[0]) < 0.1 and abs(first[1] - last[1]) < 0.1
        scores["perimeter_closes"] = 5 if closes else 0
    else:
        scores["perimeter_closes"] = 0

    # 6. Wall connectivity (max 10 pts)
    if walls:
        endpoints = set()
        for w in walls:
            endpoints.add((round(w["x1"], 1), round(w["y1"], 1)))
            endpoints.add((round(w["x2"], 1), round(w["y2"], 1)))
        # Simple check: most wall endpoints should appear multiple times (connected)
        from collections import Counter
        ep_list = []
        for w in walls:
            ep_list.append((round(w["x1"], 1), round(w["y1"], 1)))
            ep_list.append((round(w["x2"], 1), round(w["y2"], 1)))
        ep_counts = Counter(ep_list)
        connected = sum(1 for c in ep_counts.values() if c >= 2)
        total_eps = len(ep_counts)
        connectivity = (connected / total_eps) if total_eps > 0 else 0
        scores["wall_connectivity"] = round(connectivity * 10, 1)
    else:
        scores["wall_connectivity"] = 0

    # 7. Wall count reasonableness (max 10 pts)
    wall_count = len(walls)
    ext_walls = len([w for w in walls if w.get("wall_type") == "external"])
    int_walls = len([w for w in walls if w.get("wall_type") == "internal"])
    # Expect roughly 15-25 external, 8-15 internal
    if 12 <= ext_walls <= 30 and 6 <= int_walls <= 20:
        scores["wall_count"] = 10
    elif 8 <= ext_walls <= 35 and 4 <= int_walls <= 25:
        scores["wall_count"] = 5
    else:
        scores["wall_count"] = 0
    scores["ext_wall_count"] = ext_walls
    scores["int_wall_count"] = int_walls

    # 8. Scale confidence (max 5 pts)
    conf = meta.get("scale_confidence", "low")
    scores["scale_confidence"] = 5 if conf == "high" else (3 if conf == "medium" else 0)

    # 9. Opening count (max 5 pts) — expect roughly 12-25 openings
    total_openings = sum(len(w.get("openings", [])) for w in walls)
    if 10 <= total_openings <= 30:
        scores["openings"] = 5
    elif 5 <= total_openings <= 35:
        scores["openings"] = 3
    else:
        scores["openings"] = 0
    scores["opening_count"] = total_openings

    # Total
    scores["total"] = (
        scores["room_accuracy"] +
        scores["fp_penalty"] +
        scores["kitchen_dining"] +
        scores["exterior_handling"] +
        scores["coords_non_negative"] +
        scores["perimeter_closes"] +
        scores["wall_connectivity"] +
        scores["wall_count"] +
        scores["scale_confidence"] +
        scores["openings"]
    )

    return scores


def run_variant(client, model, image, variant_name, prompt_fn):
    """Run a single variant and return result + score."""
    prompt = prompt_fn()
    prompt = prompt.replace("<filename>", "cropped.jpg")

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
        return {
            "variant": variant_name,
            "result": result,
            "score": score,
            "elapsed": round(elapsed, 1),
            "error": None,
        }
    except Exception as e:
        elapsed = time.time() - start
        return {
            "variant": variant_name,
            "result": None,
            "score": {"total": -100},
            "elapsed": round(elapsed, 1),
            "error": str(e),
        }


def main():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("ERROR: GEMINI_API_KEY not set")
        return

    client = genai.Client(api_key=api_key)
    model = os.environ.get("GEMINI_PRIMARY_MODEL", "gemini-3-pro-preview")
    image = Image.open(IMAGE_PATH)

    print(f"Model: {model}")
    print(f"Image: {IMAGE_PATH}")
    print(f"Running {len(VARIANTS)} variants...\n")

    results = []
    for name, fn in VARIANTS.items():
        print(f"  Running {name}...", end=" ", flush=True)
        r = run_variant(client, model, image, name, fn)
        if r["error"]:
            print(f"ERROR: {r['error'][:80]}")
        else:
            s = r["score"]
            print(f"score={s['total']:.1f}  rooms={s['rooms_matched']}/{s['rooms_expected']}  "
                  f"walls={s.get('ext_wall_count',0)}ext+{s.get('int_wall_count',0)}int  "
                  f"FP={s['false_positives']}  time={r['elapsed']}s")
        results.append(r)

    # Sort by score
    results.sort(key=lambda r: r["score"]["total"], reverse=True)

    print("\n" + "=" * 80)
    print("RANKINGS")
    print("=" * 80)
    for i, r in enumerate(results):
        s = r["score"]
        marker = " <<< WINNER" if i == 0 else ""
        print(f"  {i+1}. {r['variant']:20s}  TOTAL={s['total']:6.1f}  "
              f"rooms={s.get('rooms_matched','?')}/{s.get('rooms_expected','?')}  "
              f"FP={len(s.get('false_positives',[]))}  "
              f"KD={'OK' if s.get('kitchen_dining')==10 else 'SPLIT'}  "
              f"ext={'OK' if s.get('exterior_handling')==10 else 'BAD'}  "
              f"coords={'OK' if s.get('coords_non_negative')==5 else 'NEG'}  "
              f"time={r['elapsed']}s{marker}")

    # Print detailed breakdown of top 3
    print("\n" + "=" * 80)
    print("TOP 3 DETAILED BREAKDOWN")
    print("=" * 80)
    for r in results[:3]:
        s = r["score"]
        print(f"\n  {r['variant']}  (total={s['total']:.1f})")
        print(f"    Room accuracy:     {s.get('room_accuracy',0):5.1f}/30  matched={s.get('matched_rooms',[])}")
        print(f"    Missing rooms:     {s.get('missing_rooms', [])}")
        print(f"    False positives:   {s.get('fp_penalty',0):5.1f}/0   FP={s.get('false_positives',[])}")
        print(f"    Kitchen/Dining:    {s.get('kitchen_dining',0):5.1f}/10")
        print(f"    Exterior handling: {s.get('exterior_handling',0):5.1f}/10")
        print(f"    Coords positive:   {s.get('coords_non_negative',0):5.1f}/5")
        print(f"    Perimeter closes:  {s.get('perimeter_closes',0):5.1f}/5")
        print(f"    Wall connectivity: {s.get('wall_connectivity',0):5.1f}/10")
        print(f"    Wall count:        {s.get('wall_count',0):5.1f}/10  ({s.get('ext_wall_count',0)}ext+{s.get('int_wall_count',0)}int)")
        print(f"    Scale confidence:  {s.get('scale_confidence',0):5.1f}/5")
        print(f"    Openings:          {s.get('openings',0):5.1f}/5   count={s.get('opening_count',0)}")

    # Save all results
    output = {
        "rankings": [
            {"rank": i+1, "variant": r["variant"], "score": r["score"], "elapsed": r["elapsed"], "error": r["error"]}
            for i, r in enumerate(results)
        ],
        "winner": results[0]["variant"] if results else None,
    }

    # Save winner's full result
    if results[0]["result"]:
        with open("output/best_extraction.json", "w") as f:
            json.dump(results[0]["result"], f, indent=2)

    with open("output/variant_scores.json", "w") as f:
        json.dump(output, f, indent=2)

    print(f"\nWinner saved to output/best_extraction.json")
    print(f"All scores saved to output/variant_scores.json")


if __name__ == "__main__":
    main()
