UI evidence from the user's PC game captures on 2026-09-20 (1918x1053):

- `cleared_star.png`: red four-point clear-star mask, crop x=313..333,
  y=503..517 from `probe-20260920T085827.209632Z.png`.
- `selected_marker.png`: yellow selected-stage pointer mask from crop
  x=1296..1342, y=385..443 of `probe-20260920T090136.623795Z.png`, trimmed to
  its nonzero pixels.

The stage identifier is parsed from current OCR; no CF prefix or final stage
number is hardcoded. Other event layouts or unrecognized clear/selection
markers stop without confirming a sweep. The small list/selection strips in
`tests/images/activity_supply_*.png` cover y=375..567 of these same captures.

Synapse (静默突触·初篇) uses separate evidence from PC captures on 2026-09-27.
The source images are 3838x2133; resize them to 1918x1053 with `cv2.resize`
before applying these `(x, y, width, height)` crops:

- `synapse_cleared_stars.png`: grayscale crop `(1197, 497, 93, 34)` from
  `build/maa-port-20260927/inspect-123509.png`. This is the complete row of
  three white stars to the left of AF-1-5, without its name or completion badge.
- `synapse_selected_marker.png`: grayscale crop `(1295, 413, 35, 21)` from
  `build/maa-port-20260927/inspect-123618.png`. This is the white downward
  pointer above the selected AF-1-5 card, including its dark outline.

An orange check is present on every cleared card in the list and is not a
selection marker. Selection needs the pointer, the card's gold top border,
and the verified detail controls. The unselected list has a purple border.
Do not match these grayscale templates using the old red/yellow color masks.

`tests/images/activity_supply_synapse_list.png` and `_selected.png` retain
only rows `400:550` after normalization. Their original source captures are
listed above. `activity_supply_synapse_ocr.json` stores only relevant controls
from `ocr-123310/123404/123436/123509/123618/123657/123814.json` in that build
directory. Full-frame OCR and same-frame banner/ticket/tab/detail-cost crop
OCR remain separate records. Coordinates are rounded after scaling each axis.
The OCR fixture intentionally preserves `*** AF-1-4`, the missing full-frame
物资 tab, and the missing full-frame detail cost; those are observed OCR limits,
not hand-corrected inputs. No account names or unrelated HUD values are retained.
OCR used `onnxocr-ppocrv5==0.0.11` with OpenVINO CPU, `use_angle_cls=False`,
and the SDK's `ocr_default_threshold=0.2`. Full-frame OCR used `target_height=0`;
the same-frame crops used `target_height=1080`. The initial threshold-0.6 export
was rerun at 0.2; all retained relevant labels and coordinates stayed identical.

Observed grayscale correlation for the star row is 0.9704/0.9912/1.0 across
AF-1-3/4/5. The selected-pointer template scores 1.0 on the selected AF-1-5
and 0.3871 on the same unselected location. These are capture-specific checks,
not guarantees for other resolutions, interface revisions, or incomplete stages.
