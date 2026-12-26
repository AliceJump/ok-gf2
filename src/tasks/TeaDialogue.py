"""PC tea dialogue: wait between skips and choose a new topic when available."""

import re
import time

from src.tasks.TeaTopicRecognition import read_tea_topics
from src.tasks.FixedText import fixed_pattern


class TeaDialogue:
    # The first skip can leave an animation before the topic buttons appear.
    # These are bounded fallbacks, not a requirement to see exactly six topics.
    topic_wait_seconds = 15.0
    skip_retry_seconds = 3.0
    topic_retry_seconds = 1.5
    topic_selection_seconds = 10.0

    def __init__(self, task, deadline):
        self.task = task
        self.deadline = deadline
        self.skips = 0
        self.next_skip_at = 0.0
        self.pending_skip = False
        self.skip_confirms = 0
        self.topic_signature = None
        self.topic_frames = 0
        self.chosen = None
        self.chosen_text = None
        self.chosen_attempts = 0
        self.next_topic_at = 0.0
        self.topic_left_frames = 0
        self.topic_finished = False
        self.start_attempts = 0
        self.reward_closes = 0
        self.missing_reported = False
        self.last_skip_after_topic = False
        self.topics_started_at = None

    def find(self, boxes, pattern, region=(0, 0, 1, 1)):
        return self.task._food_find(boxes, pattern, region)

    def click(self, box, *, after_sleep):
        self.task.sleep(.01)
        if time.monotonic() >= self.deadline:
            return False
        self.task.click(box, after_sleep=after_sleep)
        return True

    def skip_confirmation(self, boxes):
        """Only confirm a skip requested by this instance, never other dialogs."""
        title = self.find(boxes, r'是否跳过.*|确认跳过.*', (.2, .15, .8, .7))
        if not title or not self.pending_skip:
            return None
        if self.find(boxes, r'购买|支付|消耗|充值|退出游戏|返回登录'):
            return 'failed'
        confirm = self.find(boxes, fixed_pattern('确认', '确定'), (.5, .45, .85, .88))
        if len(confirm) != 1:
            self.task.sleep(.5)
            return 'handled'
        if self.skip_confirms >= 4:
            return 'failed'
        if not self.click(confirm[0], after_sleep=1.0):
            return 'failed'
        self.skip_confirms += 1
        return 'handled'

    @staticmethod
    def key(topic, width, height):
        # OCR can move a few pixels, and gray out text after a click. Neither
        # should make a retry pick a different topic from the same screen.
        if topic.button is not None:
            x, y, w, h = topic.button
            # The title can alternate between OCR and the hidden-icon fallback.
            # The same current capsule still identifies the same topic.
            return ('capsule', int((x + w / 2) / width >= .5), round((y + h / 2) / height, 1))
        return (re.sub(r'\s+', '', topic.text),
                int((topic.box.x + topic.box.width / 2) / width >= .5),
                round((topic.box.y + topic.box.height / 2) / height, 1))

    def step(self, boxes, now):
        task = self.task
        if self.find(boxes, r'确认|确定|取消|购买|开启|下一个|请选择奖励'):
            # Only the known result / owned skip confirmation is handled by
            # the caller. Never act on topic text behind another modal.
            task.sleep(.5)
            return 'handled'
        observed = read_tea_topics(getattr(task, 'frame', None), boxes, task.width, task.height)
        topics = [topic for topic in observed if topic.status != 'locked']
        if observed and not topics:
            task.info_set('茶歇话题', '可见话题均未解锁，继续茶歇收尾')
            return self.skip(boxes, now, after_topic=True)
        if topics:
            if self.topics_started_at is None:
                self.topics_started_at = now
            if not self.topic_finished and now - self.topics_started_at >= self.topic_selection_seconds:
                task.info_set('茶歇话题', '话题识别或点击未稳定，继续茶歇收尾')
                task.screenshot('tea_topic_selection_timeout')
                self.topic_finished = True
            self.pending_skip = False
            self.topic_left_frames = 0
            signature = tuple(sorted(self.key(t, task.width, task.height) for t in topics))
            self.topic_frames = self.topic_frames + 1 if signature == self.topic_signature else 1
            self.topic_signature = signature
            if self.topic_finished:
                # A topic may return to this menu after its line has finished.
                # We already chose once today; proceed to the drink result.
                return self.skip(boxes, now, after_topic=True)
            if self.chosen is None:
                if self.topic_frames < 2:
                    task.sleep(.35)
                    return 'handled'
                preferred = topics[0]
                self.chosen = self.key(preferred, task.width, task.height)
                self.chosen_text = preferred.text
                detail = ('优先未聊话题：' if preferred.status == 'unread' else
                          '未确认新话题，使用可见话题：') + preferred.text
                task.info_set('茶歇话题', detail)
                task.screenshot('tea_topics_before_choice')
            target = next((t for t in topics if self.key(t, task.width, task.height) == self.chosen), None)
            if target is None:
                # Text can fade while the selected line starts; never switch
                # to another choice during this pending selection.
                if self.topic_frames >= 2 and now >= self.next_topic_at:
                    self.topic_finished = True
                    task.info_set('茶歇话题', '所选话题界面已变化，继续茶歇收尾')
                    return self.skip(boxes, now, after_topic=True)
                task.sleep(.5)
                return 'handled'
            if now < self.next_topic_at:
                task.sleep(.5)
                return 'handled'
            if self.chosen_attempts >= 4:
                task.info_set('茶歇话题', '话题点击未确认，继续茶歇收尾')
                task.screenshot('tea_topic_choice_unconfirmed')
                self.topic_finished = True
                return self.skip(boxes, now, after_topic=True)
            if not self.click(target.box, after_sleep=1.0):
                return 'failed'
            self.chosen_attempts += 1
            self.next_topic_at = now + self.topic_retry_seconds
            return 'handled'

        self.topic_frames = 0
        self.topic_signature = None
        if self.chosen is not None and not self.topic_finished:
            self.topic_left_frames += 1
            if self.topic_left_frames < 2:
                task.sleep(.5)
                return 'handled'
            self.topic_finished = True
            task.info_set('茶歇话题', '已选择：' + self.chosen_text)

        # Some characters expose an explicit consume verb before the dialogue.
        # This is only reached after this tea's known 制作/确认 sequence.
        consume = self.find(boxes, r'^(?!.*(?:已饮用|未饮用|未解锁|不可|无法)).*(?:饮用|品尝|享用)',
                            (.15, .3, .95, .95))
        if consume and not self.skips and self.chosen is None:
            if len(consume) != 1 or self.start_attempts >= 4:
                return 'failed'
            if not self.click(consume[0], after_sleep=1.0):
                return 'failed'
            self.start_attempts += 1
            return 'handled'

        reward = self.find(boxes, r'获得(?:道具|奖励)', (.2, .05, .8, .35))
        close = self.find(boxes, r'点击空白处关闭|点击屏幕任意位置继续|点击任意位置继续',
                          (.1, .7, .9, 1))
        if reward or close:
            if self.chosen is not None and len(reward) == len(close) == 1 and self.reward_closes < 4:
                if not self.click(close[0], after_sleep=1.0):
                    return 'failed'
                self.reward_closes += 1
            else:
                task.sleep(.5)
            return 'handled'
        return self.skip(boxes, now, after_topic=self.topic_finished)

    def skip(self, boxes, now, *, after_topic):
        task = self.task
        if self.skips and not after_topic and now < self.next_skip_at:
            task.sleep(.5)
            return 'handled'
        if after_topic and self.last_skip_after_topic and now < self.next_skip_at:
            task.sleep(.5)
            return 'handled'
        if self.skips >= 4:
            # A temporarily unavailable skip need not fail the daily task:
            # keep observing until its shared deadline or the actual result.
            task.sleep(.5)
            return 'handled'
        skip = task._food_dialogue_skip(boxes)
        if skip is None:
            # Let unskippable animations finish naturally, without ESC.
            task.sleep(.5)
            return 'handled'
        if self.skips and not after_topic and not self.missing_reported:
            task.info_set('茶歇话题', '等待后未识别到话题，继续原茶歇流程')
            task.screenshot('tea_topics_not_detected')
            self.missing_reported = True
        if not self.click(skip, after_sleep=.8):
            return 'failed'
        self.skips += 1
        self.pending_skip = True
        self.last_skip_after_topic = after_topic
        self.next_skip_at = now + (self.skip_retry_seconds if after_topic else self.topic_wait_seconds)
        return 'handled'
