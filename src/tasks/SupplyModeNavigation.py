"""Locate a low-contrast supply tab beside a readable story tab.

This is a last resort for a verified chapter's story page. It deliberately
does not depend on the selected tab being red or its lettering being white.
The caller must still observe the supply-mode header after clicking.
"""

from ok import Box

from src.tasks.FixedText import fixed_text_matches, normalize_text


def adjacent_supply_tab(boxes, width, height):
    """Return the neighbour of one bottom-right 剧情 label, or no candidate.

    The captured pair has centres 1624/1806 in a 1914-wide client: the next
    centre lies 63% of the way from the story centre to the right edge. Using
    that live edge distance keeps the offset tied to the UI, including wider
    windows, rather than stretching a fixed full-screen coordinate.
    """
    if min(width, height) <= 0:
        return None
    scale = min(width / 1918, height / 1053)
    labels = []
    for box in boxes:
        cx, cy = box.x + box.width / 2, box.y + box.height / 2
        if not (150 * scale <= width - cx <= 420 * scale
                and 12 * scale <= height - cy <= 110 * scale):
            continue
        text = normalize_text(box.name)
        if not fixed_text_matches(text, '剧情'):
            continue
        # Containment tolerates decoration, but a description/progress row or
        # the page heading cannot become a clickable tab anchor.
        if (any(word in text for word in ('模式', '进度', '%', '物资', '未开', '锁'))
                or not 18 * scale <= box.width <= 100 * scale
                or not 12 * scale <= box.height <= 50 * scale):
            continue
        labels.append(box)
    if len(labels) != 1:
        return None
    story = labels[0]
    cx, cy = story.x + story.width / 2, story.y + story.height / 2
    dx = .63 * (width - cx)
    if not 110 * scale <= dx <= 240 * scale:
        return None
    # Do not bypass a readable but unavailable/ambiguous supply tab. This
    # fallback is for absent text, never a replacement availability rule.
    for box in boxes:
        bx, by = box.x + box.width / 2, box.y + box.height / 2
        if (cx < bx < width and abs(by - cy) <= 60 * scale
                and fixed_text_matches(box.name, '物资', '未开', '未开放', '未解锁', '已结束')):
            return None
    size = 20 * scale
    return Box(cx + dx - size / 2, cy - size / 2, size, size,
               name='物资（剧情相邻页签）')
