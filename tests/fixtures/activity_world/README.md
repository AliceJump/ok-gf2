Small original HUD strips from `tea-corner-01/after.png` (2026-09-26), after
normalization to 1920x1080:

- `left_hud.png`: x=0..299, y=0..87.
- `right_hud.png`: x=1300..1599, y=0..87.

Only non-personal game icons and nearby background are retained. Tests assemble
the strips at their original coordinates; the full source image is not copied.

The matching `_aquarium.png` strips use the same coordinates from
`tea-corner-04/after.png`. Movement reveals a brighter aquarium behind the map
icon. This real failure verifies that HUD shape matching ignores changing
background gradients while still requiring the actual undimmed icon.

`tea_prompt_20260927.png` is the interaction strip from the user's recorded
2026-09-27 14:50:00 failure (original client 3838x2133), cropped at
x=2111..3261, y=853..1215. It contains the tea counter and its small F glyph,
with no account identifier. Full-frame OCR missed F; tests reconstruct the
same location and exercise the SDK's explicit 2x crop OCR at several scales.

`stacked_meal_prompt_20261217.png` is the interaction strip from a recorded
2026-12-17 09:19:03 navigation failure (original client 1918x1053), cropped at
x=1055..1630, y=421..632. It contains only the stacked two-row table prompt
(`[F] 半夏衔雾` above unselected `美味烹调`), with no account identifier.
Full-frame OCR missed the small F glyph on the sibling row; tests reconstruct
the same location and exercise sibling-row 2x crop OCR across several scales.
