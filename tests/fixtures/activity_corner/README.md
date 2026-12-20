Recorded activity-area backgrounds, resized to 640x360 without changing their
content. These captures show game UI and scenery, with no account identifier.

- `tea_scene.png`: `probe-20260920T060214.421096Z.png`.
- `meal_scene.png`: `probe-20260920T064609.604212Z.png`.

At the detector's normalized 320x180 size, after its 3x3 smoothing, Laplacian
variance for the four scenery regions was:

| Scene | Original | Strong blur (35x35, sigma 12 on the fixture) |
| --- | --- | --- |
| Tea | 217.45, 201.47, 404.21, 49.47 | 4.58, 3.31, 10.89, 3.99 |
| Meal | 119.50, 206.53, 455.85, 9.02 | 3.18, 3.98, 4.78, 2.52 |

The threshold of 20 retains four tea regions and three meal regions, while
rejecting all strongly blurred regions. Three qualifying regions are still
required. These fixtures verify image quality and motion classification;
they do not prove arrival at a wall or authorize food preparation.
