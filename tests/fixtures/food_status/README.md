Recorded activity HUD crops from the 2026-09-27 PC runs, with no account identifier.
All three images preserve client rectangle `(180,1890)-(390,2010)` from a
`3838x2133` capture. Restore each into `frame[1890:2010,180:390]` for tests.

- `before_tea_hud_20260927.png`: tea-01 screenshot
  `15-13-14.438_corner_navigation_lounge_original.png`; cup and cutlery are gray.
- `after_tea_hud_20260927.png`: tea-01 screenshot
  `15-14-15.768_food_status_world_unknown_original.png`; cup is blue, cutlery gray.
- `next_entry_hud_20260927.png`: tea-02 `wall-sample-01.png`; cup remains blue,
  cutlery gray, with a different scene behind the translucent HUD.

`TestFoodStatus` replays the glyphs at 720p, 1080p, 1440p and the original client
size. It also checks dimming, misplaced/swapped glyphs, solid blue/gray backgrounds,
missing glyphs and the two-frame read-only status contract. No B archive is opened
to decide completion. Blue proves done; an actual gray glyph proves available;
unrecognized pixels stay unknown.

`tall_window_hud_20261008.png` is the 105x55 cup/cutlery-only crop at
`frame[1055:1110,85:190]` from the 1918x1173 capture
`12-11-21.782_food_status_world_unknown_original.png`. The cup is blue and the
cutlery is gray. No account text is retained. `TestFoodHudLayout` checks the
observed bottom anchor, proportional display scaling, different window heights,
and dimming/occlusion/misplacement negatives without changing color thresholds.

The subsequent multi-scale tests keep the HUD's glyph proportions and bottom-left
layout while varying window aspect ratio and UI scale independently (720p through
4K, including 16:10 and 3440x1440). These are synthetic layout cases built from the
recorded crop, not additional live captures. The 18 retained full 2026-10-08
screenshots remain ignored under `build/cup-unknown-20261008/evidence`.
All original color/coverage/luminance checks remain. Broad scale search additionally
requires a clear contour or a strong companion at a compatible scale, and two
incompatible icon scales cannot form one HUD. A single clear icon can retain its
own status while the other is occluded; it does not prove the whole world page.
