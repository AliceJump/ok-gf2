These small HUD crops come from the user's PC game captures.

- `meal_inactive.png`: `probe-20260920T064609.604212Z.png`, before that day's meal.
- `meal_active.png`: `probe-20260920T065611.744220Z.png`, after the verified meal result.

Both meal crops use pixels x=143..178, y=944..978 from a 1918x1053 frame.

- `drink_inactive.png`: `build/continuous-tea-20260927/tea-01/wall-sample-01.png`,
  before that day's tea.
- `drink_active.png`: `build/continuous-tea-20260927/tea-02/wall-sample-01.png`,
  after the verified tea result.

The drink sources are 3838x2133 client captures resized to 1918x1053 with
`INTER_AREA`; both drink crops use x=103..138, y=944..978. No UID is retained.

The blue cup/cutlery samples supply their glyph silhouettes. Recognition matches
the glyph and its surrounding contour before reading blue or gray color, ignoring
the translucent circle and scene background. Blue proves the daily food was done;
an actual gray glyph proves availability. A missing blue icon, empty crop, unknown
shape, or dark modal background proves neither. The status task requires two fresh
matching world frames and does not open the B archive or send other input.

`leisure_claimed_check.png` is the green check mask from pixels x=685..709,
y=425..443 of the 1918x1053 capture
`build/daily-live-20260920-b/runs/activity-layer-01/task/screenshots/15-20-45.483_cultivation_failed_original.png`.
`leisure_claimed_rewards.png` preserves the reward-icon grid at x=485..739,
y=395..862 from the same capture for positive and altered-negative tests.
The source shows F2's event tab, progress 400/400 and all thirteen earned
reward icons checked. Recognition requires both green color and check shape,
with OCR page identity, progress and the five milestone labels; missing a
claim button alone never proves the rewards were collected.
