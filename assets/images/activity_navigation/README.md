These four grayscale templates were cropped from the user's 2026-09-26 PC
capture `tea-corner-01/after.png`, normalized to 1920x1080. They contain only
game HUD icons; no account identifiers or complete screenshots are included.

| Template | Crop (left, top, right, bottom) | Meaning |
| --- | --- | --- |
| exit.png | 32, 27, 78, 80 | Activity-area exit |
| map.png | 216, 22, 267, 79 | Activity-area map |
| archive.png | 1321, 21, 1376, 80 | Right-side archive/book |
| storage.png | 1514, 18, 1579, 83 | Right-side cube/storage |

`has_activity_world_icons` requires all four icons near their expected positions,
with matching shape and undimmed bright pixels. Key-label white blocks and
level/account text are not templates. Known OCR overlay blockers must be
checked first by callers; HUD presence alone does not prove a teleport landing,
station arrival or completed daily action.
