# PC activity mode tabs, 2026-10-16

Two user-provided screenshots of the same event chapter, before and after switching from story to supplies. Only the chapter/mode header and bottom-right tabs are retained; unrelated scenery is omitted. These are offline evidence, not a recorded successful automation run.

`captures.json` records the original dimensions, original-file SHA-256, crop placement and OCR boxes. Reconstruct each capture into a blank `(height, width, 3)` frame and paste each PNG at its recorded `x, y`; all OCR coordinates already refer to that full-frame coordinate system. Do not resize the crops independently.

| Capture | Original size | Header crop x/y/w/h | Tab crop x/y/w/h |
| --- | --- | --- | --- |
| story | 1913 x 1040 | 765 / 16 / 383 / 98 | 1530 / 936 / 364 / 94 |
| supply | 1914 x 1051 | 766 / 16 / 382 / 100 | 1531 / 946 / 364 / 94 |

OCR uses the project's ONNX Paddle OCR with OpenVINO. `full_boxes` are the original full-frame readings within these two regions. `header_boxes` and `tabs_boxes` are same-frame 2x local readings, mapped back into original coordinates. `right_tab_boxes` is the 2x reading of x=.90–.99, y=.90–.99. The story screenshot's full-frame OCR misses the header; local OCR restores the selected chapter and story mode. Its inactive supplies tab remains unreadable at full-frame and 1x/2x/3x local scales.

The supply screenshot has both tabs readable in a single local crop. At 1x, the story center is `(1624, 993)`, supplies center `(1806.5, 993.5)`: horizontal separation **182.5 px** with **290 px** between the story center and screen's right edge, ratio **0.62931**. At 2x/3x, measured separation is 182.25/183.0 px. This supports a neighbor estimate `story_center_x + .63 * (width - story_center_x)`. In the saved screenshot this lies inside the selected supplies button rectangle `(1723, 971, 167, 47)`.

Color is not a precondition: the user explicitly states the story tab's foreground/background may change. The neighboring-tab fallback requires the confirmed chapter/story page and a unique bottom-right story text anchor, and must verify a fresh supplies-mode header after clicking. A click attempt alone is not transition evidence.
