"""Stage clearing task powered by dedicated 1920-normalized MapRecognizer."""

from ok import Logger

from src.data.FeatureList import FeatureList as fL
from src.tasks.BaseGfTask import BaseGfTask, map_re
from src.tasks.FixedText import fixed_text_matches
from src.tasks.map_recognition import MapRecognizer, extract_map_name, stable_map_names

logger = Logger.get_logger(__name__)


class ClearMapTask(BaseGfTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "推图"
        self.description = "从要推的图的最左边开始（新版 1920 统一尺度关卡识别）"
        self._map_recognizer = MapRecognizer()

    def find_map_names(self):
        """Recognize complete stage codes on the current frame."""
        boxes = self._map_recognizer.recognize(self.frame)
        self.draw_boxes("map_names", boxes, color="green")
        self.log_debug(f"关卡编号: {boxes}")
        return boxes

    def wait_stable_map_names(self, *, raise_if_not_found=True):
        """Wait for two consecutive frames with matching stage codes and coordinates."""
        self._map_recognizer.prepare()
        previous = None

        def stable():
            nonlocal previous
            self.sleep(0.15)
            if self.frame is None:
                previous = None
                return None
            current = self.find_map_names()
            if previous is not None and stable_map_names(previous, current, 8 / 1920 * self.width):
                return (current,)
            previous = current
            return None

        result = self.wait_until(stable, time_out=15)
        if result is None:
            if raise_if_not_found:
                raise RuntimeError("关卡页面仍在移动或编号识别不稳定，请等待地图静止后重试")
            return None
        return result[0]

    def wait_stable_map_by_name(self, name):
        canonical = extract_map_name(name)
        if canonical is None:
            return []
        boxes = self.wait_stable_map_names(raise_if_not_found=False)
        if boxes is None:
            self.log_warning("地图编号或位置未稳定，跳过本次关卡重试")
            return []
        return [box for box in boxes if box.name == canonical]

    def find_boxes(self, boxes, match=None, boundary=None):
        """Route map_re end-match checks through MapRecognizer."""
        patterns = match if isinstance(match, list) else [match]
        if not any(pattern is map_re for pattern in patterns):
            return super().find_boxes(boxes, match=match, boundary=boundary)
        other_patterns = [pattern for pattern in patterns if pattern is not map_re]
        result = super().find_boxes(boxes, match=other_patterns, boundary=boundary) if other_patterns else []
        if result:
            return result
        return super().find_boxes(self.find_map_names(), boundary=boundary)

    def run(self):
        count = 0
        clicked = []
        last_fallback_name = None
        last_failed_name = None
        last_failed_flag = False
        map_ocr_box = self.box_of_screen(x=0, y=100 / 1080, to_x=1.0, to_y=980 / 1080)

        while True:
            last_clicked = None
            self.sleep(2)
            self.next_frame()
            maps = self.wait_stable_map_names()
            map_name_groups = []
            if last_failed_flag and last_failed_name:
                canonical = extract_map_name(last_failed_name)
                retry_maps = [box for box in maps if canonical is not None and box.name == canonical]
                if retry_maps:
                    maps = [retry_maps[0]]
                    maps[0].name = "before_one_" + maps[0].name
                    maps[0].x = max(0, int(maps[0].x - 80 / 256 * self.width))
                    map_name_groups = [{maps[0].name}]
                last_failed_flag = False

            if not map_name_groups:
                maps.extend(self.find_feature(feature_name=fL.not_clear_one, box=map_ocr_box))
                now_icon_y_offset = 0.489 - 0.380
                now_icon = [self.wait_feature(feature=fL.now_icon, box=map_ocr_box, time_out=1)]
                if now_icon[0]:
                    for item in now_icon:
                        item.y = int(item.y + now_icon_y_offset * self.height)
                else:
                    now_icon = []

                maps.extend(now_icon)
                maps, map_name_groups = merge_maps(
                    maps, x_threshold=40 / 1920 * self.width, y_threshold=40 / 1080 * self.height
                )

            ordered = sorted(zip(maps, map_name_groups, strict=True), key=lambda item: item[0].x)
            maps = [box for box, _ in ordered]
            map_name_groups = [names for _, names in ordered]
            self.log_debug(f"maps: {maps}")

            if len(maps) == 0:
                if count == 0:
                    raise Exception("未找到要推的图!")
                self.log_info(f"推图完成, 共{count}个!", notify=True)
                return

            checked = False
            current_map = None
            name_group = set()
            for i, current_map in enumerate(maps):
                name_group = map_name_groups[i]
                if fL.not_clear_one in name_group or fL.now_icon in name_group:
                    checked = True
                    last_clicked = current_map
                    self.click(current_map, after_sleep=2)
                    break
                if not any(name in clicked for name in name_group):
                    clicked.extend(name_group)
                    checked = True
                    last_clicked = current_map
                    self.click(current_map, after_sleep=2)
                    break

            if not checked:
                fallback = maps[-1]
                if last_fallback_name == fallback.name:
                    self.log_info(f"推图完成, 共{count}个!", notify=True)
                    return
                last_fallback_name = fallback.name
                self.click(fallback, after_sleep=2)
                self.back(after_sleep=2)
                continue

            self.sleep(1)
            if boxes := self.wait_ocr(box="right", match=["特殊奖励", "观看", "挑战"], time_out=3, log=True):
                if self.find_boxes(boxes, match=["特殊奖励"]):
                    text = self.find_boxes(boxes, match=["观看", "挑战"])
                    if not text:
                        last_failed_name = current_map.name
                        last_failed_flag = True
                        clicked = [name for name in clicked if name not in name_group]
                        self.back(after_sleep=2)
                        continue

                    self.click(text, after_sleep=2)
                    count += 1
                    if fixed_text_matches(text[0].name, "挑战"):
                        self.auto_battle(end_match=map_re, has_dialog=True)
                    else:
                        self.skip_dialogs(end_match=map_re)

                    if last_clicked:
                        self.log_debug(f"重新点击上一次关卡: {last_clicked.name}")
                        if retry_boxes := self.wait_stable_map_by_name(last_clicked.name):
                            self.click(retry_boxes, after_sleep=1)
                            self.back(after_sleep=2)
                else:
                    self.back(after_sleep=2)
            self.sleep(1)


def merge_maps(maps, x_threshold=40, y_threshold=40):
    """Merge nearby OCR/feature boxes while keeping all candidate identities per tile."""
    merged = []
    merged_names = []
    for m in maps:
        for i, exist in enumerate(merged):
            if abs(m.x - exist.x) < x_threshold and abs(m.y - exist.y) < y_threshold:
                exist.x = int((exist.x + m.x) / 2)
                exist.y = int((exist.y + m.y) / 2)
                merged_names[i].add(m.name)
                break
        else:
            merged.append(m)
            merged_names.append({m.name})
    return merged, merged_names
