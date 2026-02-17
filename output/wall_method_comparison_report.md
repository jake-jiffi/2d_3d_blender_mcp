# Wall Extraction Method Comparison Report

**Date**: 2026-02-10
**Floorplan**: Rydalmere, 30 Myrtle Street
**Test Image**: `testing_samples/cropped.jpg` (1822x2061)
**Test Method**: Each method's walls rendered as red 3D geometry in Blender overlaid on floorplan image. Visual alignment assessed via top-down orthographic screenshots (overview + zoomed per-area).

---

## Summary Ranking

| Rank  | Method                    | Score    | Right Wall X | Walls  | Key Issue                                                        |
| ----- | ------------------------- | -------- | ------------ | ------ | ---------------------------------------------------------------- |
| **1** | **A: Current Production** | **8/10** | **7.1**      | **31** | **Best alignment. Missing some interior partitions.**            |
| 2     | G: Hybrid LSD Corrected   | 5/10     | 6.5          | 31     | Right wall too far LEFT — building too narrow                    |
| 3     | B: Gemini Red 4K          | 4/10     | 8.0          | 35     | Right wall too far RIGHT into DECK. Bay window misplaced at BATH |
| 4     | E: LSD Reconstructed      | 4/10     | 8.0          | 20     | Right wall too far RIGHT. Simplified (missing many walls)        |
| 5     | C: Gemini Original        | 3/10     | 8.0          | 21     | Right wall too far RIGHT. Very simplified, no bay window         |
| 6     | H: Current + Right=8.0    | 3/10     | 8.0          | 31     | Same as A but right wall too far RIGHT                           |
| 7     | F: Skeleton Reconstructed | 3/10     | 8.1          | 20     | Right wall furthest RIGHT. Internal wall positions shifted       |
| 8     | D: Gemini Dims            | 2/10     | 8.0          | 40     | BED 2 width=5.0 (wrong), top extends to y=23.3 (wrong)           |

---

## Critical Finding: Right Wall Position

The most differentiating factor across all methods is the **right external wall X position**:

- **x=6.5** (Method G): Clearly TOO SHORT. Building visibly narrower than floorplan.
- **x=7.1** (Method A): **CORRECT.** Confirmed by:
  - Pixel analysis: strongest vertical dark feature at MASTER level is at cols 924-933 = x~7.04-7.15
  - Dimension annotation: LIVING "7.5m x 3.7m" — width 3.7m from spine (x=3.4) to right wall = x=7.1
  - Dimension annotation: MASTER "4.8m x 3.9m" — width 4.8m from ENS divider (x=2.4) to right = x=7.2 (close to 7.1)
  - Visual alignment in Blender: right wall sits on floorplan wall line
- **x=8.0** (Methods B, C, D, E, H): Clearly TOO FAR RIGHT. Wall extends into DECK/ENTERTAINING area. Gemini likely detected the DECK outer edge, not the building wall.
- **x=8.1** (Method F): Even further right than 8.0. Skeleton picked up deck edge.

**Conclusion**: x=7.1 is the correct right wall position. All Gemini-based methods and CV methods that reported x=8.0 were detecting the DECK boundary, not the building wall.

---

## Detailed Method Analysis

### Method A: Current Production Data (WINNER)

- **Walls**: 31 (21 external, 10 internal)
- **Bounds**: X=[-0.6, 7.1], Y=[0, 22.5]
- **Perimeter**: Full external perimeter with entry porch notch and kitchen bay window
- **Assessment**:
  - Left wall (x=0): Aligns well
  - Right wall (x=7.1): Aligns well (confirmed correct)
  - Top wall (y=22.5): Aligns well
  - Bottom wall (y=0): Aligns well
  - Entry porch: Present, notch at y=7.5 may be ~0.5m too high
  - Bay window: Present on kitchen area (left side)
  - Spine wall (x=3.4): Aligns well with hallway boundary
  - Horizontal room dividers: All reasonably aligned
  - ENS/WIR divider (x=2.4): Approximately correct
- **Issues**:
  - Missing ROBE partition in BED 2
  - Missing LINEN closet walls (between BED 4 and hallway)
  - Missing LDRY-to-ENS horizontal divider
  - Missing ENS internal subdivisions
  - Entry notch position (y=7.5) may be slightly high
  - ~0.1m systematic leftward shift observed in zoomed views

### Method B: Gemini on Red 4K Image

- **Walls**: 35 (19 external, 16 internal)
- **Bounds**: X=[-0.4, 8.0], Y=[0, 20.9]
- **Assessment**:
  - Right wall at x=8.0 clearly extends past building into DECK
  - Top at y=20.9 is too low (should be ~22.5)
  - Bay window misplaced at BATH area (y=8.8-9.8) instead of KITCHEN
  - No entry porch
  - More internal walls than Method A but positions less accurate
- **Score**: 4/10

### Method C: Gemini on Original Image

- **Walls**: 21 (6 external, 15 internal)
- **Bounds**: X=[0, 8.0], Y=[0, 20.7]
- **Assessment**:
  - Right wall at x=8.0 too far right
  - Top at y=20.7 too low
  - Only 6 external walls — simplified perimeter (no notch detail)
  - No bay window
  - No entry porch
  - Internal wall layout reasonable but simplified
- **Score**: 3/10

### Method D: Gemini Dimension-Focused

- **Walls**: 40 (room-by-room approach with shared/exposed wall segments)
- **Bounds**: X=[0, 8.0], Y=[0, 23.3]
- **Assessment**:
  - BED 2 right wall at x=5.0 — **wrong**. BED 2 is only ~3.4m wide, not 5.0m
  - Top at y=23.3 extends well above building
  - Room-by-room approach creates duplicate walls at shared boundaries
  - Right wall at x=8.0 too far right
  - No entry porch, no bay window
  - LIVING bottom at y=8.5 instead of ~7.5
  - Worst structural accuracy of all methods
- **Score**: 2/10

### Method E: LSD Reconstructed

- **Walls**: 20 (10 external, 10 internal)
- **Bounds**: X=[0, 8.0], Y=[0, 22.5]
- **Assessment**:
  - Right wall at x=8.0 too far right (used wrong CV detection)
  - Top at y=22.5 correct
  - Entry porch present with reasonable shape
  - Internal walls match Method A patterns
  - Only 20 walls — missing many partitions
  - Used same base structure as Method A but with wrong right wall
- **Score**: 4/10

### Method F: Skeleton Reconstructed

- **Walls**: 20 (10 external, 10 internal)
- **Bounds**: X=[0, 8.1], Y=[0, 22.5]
- **Assessment**:
  - Right wall at x=8.1 — furthest right of all methods
  - BED 2 top at y=5.5 (should be 5.0) — off by 0.5m
  - BATH top at y=9.6 (should be ~10.5) — off by 0.9m
  - BED 4 top at y=12.9 (should be ~13.8) — off by 0.9m
  - Skeleton detection shifted several horizontal wall positions significantly
  - Spine at x=3.5 instead of 3.4
- **Score**: 3/10

### Method G: Hybrid LSD Corrected (Current + Right=6.5)

- **Walls**: 31 (same as Method A but right wall moved to x=6.5)
- **Bounds**: X=[-0.6, 6.5], Y=[0, 22.5]
- **Assessment**:
  - Right wall at x=6.5 clearly too far LEFT — building visibly narrower than floorplan
  - All other walls same as Method A (good alignment)
  - Bay window and entry porch present
  - LSD detected x=6.47 on the original image — this was likely the HALLWAY/INTERNAL wall, not the external right wall
- **Score**: 5/10 (only because everything except right wall is good)

### Method H: Current + Right=8.0

- **Walls**: 31 (same as Method A but right wall moved to x=8.0)
- **Bounds**: X=[-0.6, 8.0], Y=[0, 22.5]
- **Assessment**:
  - Right wall at x=8.0 clearly too far RIGHT
  - All other walls same as Method A (good alignment)
  - Bay window and entry porch present
- **Score**: 3/10

---

## Missing Walls in Method A (Best Method)

The following walls are visible in the floorplan but absent from Method A:

1. **ROBE partition** in BED 2 — vertical wall on left side of BED 2 creating wardrobe
2. **LINEN closet** — small closet between BED 4 area and hallway (3 walls)
3. **LDRY-to-ENS divider** — horizontal wall separating laundry from ensuite
4. **ENS-to-WIR divider** — horizontal wall separating ensuite from walk-in robe
5. **Hallway-to-LIVING boundary** — the left wall of LIVING/hallway may need refinement
6. **Kitchen-to-Dining vertical** — possible partition between kitchen and dining

---

## JSON Transfer Assessment

The user asked whether the JSON-to-Blender transfer process itself could be the problem. **Answer: The transfer process is NOT the problem.** The `generate_blender.py` code correctly:

- Converts wall segments (x1,y1,x2,y2) to Blender cubes with proper position, rotation, and scaling
- Applies wall thickness correctly
- Places the floorplan overlay with correct calibration (ppm_x=78.75, ppm_y=79.42)

The issues are in the **source wall data** — specifically:

1. Right wall X position (Gemini methods all get 8.0 instead of 7.1)
2. Missing interior partitions (ROBE, LINEN, LDRY/ENS dividers)
3. Entry porch geometry (notch position may be ~0.5m off)

---

## Recommendation

**Use Method A (current production data) as the base** and improve it by:

1. Adding the ~6 missing interior partition walls listed above
2. Verifying entry porch notch position (y=7.5 vs actual ~y=7.0)
3. Fine-tuning any walls that show ~0.1m systematic offset
4. The right wall at x=7.1 is confirmed correct — do NOT change it

Method A's wall positions are fundamentally sound. The improvement needed is **completeness** (adding missing walls), not **correction** (moving existing walls).
