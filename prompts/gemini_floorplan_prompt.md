You are extracting precise floorplan geometry in two phases.

## COORDINATE SYSTEM

- Origin (0, 0) is at the BOTTOM-LEFT corner of the main building footprint
- X increases to the RIGHT
- Y increases UPWARD
- All measurements in METRES
- ALL coordinates must be >= 0. If ANY part of the building (bay windows, protrusions, steps) extends left of or below the origin, you MUST shift the origin so that the leftmost/bottommost point becomes (0,0). No negative coordinates allowed.

## PHASE 1: DIMENSIONS AND LAYOUT (do this FIRST, before any geometry)

### 1A. CALIBRATE SCALE

1. Find the scale bar. Measure its pixel length. Calculate pixels_per_metre.
2. List EVERY labeled dimension in the image (e.g., "MASTER BED 4.8m x 3.9m").
3. Verify: measure each labeled room in pixels, convert to metres, compare to label. Adjust scale if needed.
4. Record scale_confidence: "high" if within 5%, "medium" within 10%, "low" if >10%.
5. Determine overall building width and depth.

### 1B. OPEN-PLAN DETECTION (CRITICAL)

Before extracting any geometry, scan for open-plan areas:

- If KITCHEN and DINING have NO wall between them (just an opening or shared space), treat as ONE room: "KITCHEN/DINING"
- If LIVING and DINING flow together with no wall, treat as ONE room
- A room boundary REQUIRES a physical wall. No wall = same room.

### 1C. ROOM INVENTORY

List every space you can identify:

- Read all text labels in the image
- For each label, note the room name and any dimension text
- If two labels share one open space (no dividing wall), combine them (e.g., "KITCHEN/DINING")
- Classify: interior (enclosed by walls) vs exterior (deck, carport — open, no walls)
- Only list rooms you can clearly see. No guessing.

## PHASE 2: WALL GEOMETRY

### 2A. TRACE BUILDING PERIMETER

Walk clockwise around the exterior walls starting from bottom-left. Record EVERY corner as [x,y].

- Include every change of direction — don't skip small indentations or steps
- Buildings are NOT always rectangular. Follow the actual shape.
- Must form a closed polygon (last point = first point)
- Each straight segment between corners = one external wall (see 2B)

### 2B. EXTRACT EVERY WALL

Walls are the thick black lines in the floorplan.

**External walls:**

- Each straight segment of the building perimeter between two corners is ONE external wall
- If the perimeter has 12 corners, you should have approximately 12 external wall segments
- These walls form a continuous connected chain around the building

**Internal walls:**

- Every wall line INSIDE the building that divides one room from another
- Each must connect at both ends to either external walls or other internal walls
- A long wall broken by a door is ONE wall segment with an opening, not two separate segments
- Only create walls where wall LINES exist in the image

**For each wall segment:**

- `id`: descriptive identifier (e.g., "wall_ext_south", "wall_int_bed3_top")
- `x1`, `y1`: start point in metres
- `x2`, `y2`: end point in metres
- `wall_type`: "external" or "internal"
- `thickness_m`: measure from image (external ~0.15-0.20m, internal ~0.10-0.15m)
- `rooms_left`: room name on left side (facing from start to end), or null
- `rooms_right`: room name on right side, or null
- `openings`: list of doors/windows (see 2D)

**Wall connectivity rules:**

- Wall endpoints that meet at the same corner MUST have matching coordinates
- Every internal wall must connect at BOTH ends
- No floating wall segments
- Walls CAN be at any angle — not just horizontal/vertical. Trace the actual direction.
- Walls CAN be curved — approximate with multiple short straight segments

### 2C. ROOMS

- Interior rooms: enclosed by walls on all sides
- Open-plan areas: if two labeled spaces have no wall between them, they are ONE combined room
- Exterior spaces (decks, covered areas, carport): listed but NOT walled — they are open
- Do NOT create false rooms. Only list spaces you can clearly identify.

### 2D. OPENINGS

Doors (arc=single, two arcs=double, parallel lines=sliding, zigzag=bifold) and windows (thin parallel lines on walls).
For each: type, position_along_wall_m (distance from wall start to opening center), width_m.

## VALIDATION CHECKLIST (verify before outputting)

- Every perimeter point forms a closed polygon
- External wall count ≈ number of perimeter corners
- Every internal wall connects at both ends to other walls
- Every labeled room is accounted for
- No duplicate or overlapping walls
- Labeled room dimensions match wall-to-wall distances within 10%
- All coordinates are non-negative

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
