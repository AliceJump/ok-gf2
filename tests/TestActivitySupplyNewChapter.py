"""Real October chapter failure, plus explicitly synthetic state transitions."""

import json
from pathlib import Path
import unittest
from unittest.mock import Mock

import cv2
import numpy as np
from ok import Box

from src.tasks.ActivitySupplyMixin import ActivitySupplyMixin
from src.tasks.SupplyStageRecognition import stage_label_enabled
from src.tasks.SupplyBattleMixin import SupplyBattleResult
from TestActivitySupply import SupplyFrames, event, home, stages
from TestActivitySupplyGeometry import reframe


FIXTURE = Path(__file__).parent / 'fixtures/activity_supply'


class ChapterHarness(ActivitySupplyMixin):
    def __init__(self):
        self.data = json.loads((FIXTURE / 'new_chapter_20261013.ocr.json').read_text(encoding='utf-8'))
        self.frame = cv2.imread(str(FIXTURE / 'new_chapter_20261013.png'))
        self.height, self.width = self.frame.shape[:2]
        self._supply_skin = 'synapse'
        self.boxes = [self.box(r) for r in self.data['full']]
        self.ocr = Mock(side_effect=self.read)
        self.next_frame = Mock(side_effect=AssertionError('Same-frame fallback only'))

    @staticmethod
    def box(r):
        return Box(r['x'], r['y'], r['width'], r['height'], name=r['name'])

    def box_of_screen(self, x1, y1, x2, y2):
        return Box(round(x1*self.width), round(y1*self.height),
                   round((x2-x1)*self.width), round((y2-y1)*self.height))

    def read(self, *, frame=None, **kwargs):
        if frame is None:
            return []  # Actual normal crop also missed the zero.
        x1,y1,x2,y2 = (round(v*s) for v,s in zip(
            self.data['regions']['tickets'], (self.width,self.height,self.width,self.height)))
        crop = self.frame[y1:y2,x1:x2]
        scale = frame.shape[0] // crop.shape[0]
        np.testing.assert_array_equal(frame, cv2.resize(crop,None,fx=scale,fy=scale,
                                                       interpolation=cv2.INTER_CUBIC))
        return [self.box(r) for r in self.data['tickets'+str(scale)]]


class TestNewChapter(unittest.TestCase):
    def test_actual_if_chapter_chooses_highest_check_not_white_or_grey_stars(self):
        task = ChapterHarness()
        self.assertEqual(task._supply_best_stage(task.boxes, task.frame).name, 'IF-1-3')
        boxes = {b.name:b for b in task._supply_stage_boxes(task.boxes)}
        self.assertTrue(task._supply_cleared(task.frame, boxes['IF-1-2']))
        self.assertIsNone(task._supply_star_group(task.frame, boxes['IF-1-2']))
        # On this skin grey unfilled stars even match the old grayscale
        # three-star template. Only the check authorizes sweeping.
        self.assertIsNotNone(task._supply_star_group(task.frame, boxes['IF-1-4']))
        self.assertFalse(task._supply_cleared(task.frame, boxes['IF-1-4']))
        self.assertEqual(task._supply_unfinished_stage(task.boxes, task.frame).name, 'IF-1-4')

    def test_actual_ticket_zero_requires_third_scale_without_changing_frame(self):
        task = ChapterHarness()
        self.assertEqual(task._supply_tickets(task.boxes), 0)
        self.assertEqual(task.ocr.call_count, 3)
        task.next_frame.assert_not_called()

    def test_only_removed_highest_check_falls_back_to_lower_checked_stage(self):
        task = ChapterHarness()
        task.frame[451:477,575:601] = (15,15,15)
        self.assertEqual(task._supply_best_stage(task.boxes,task.frame).name,'IF-1-2')

    def test_round_orange_marker_without_white_tick_cannot_authorize_stage(self):
        task = ChapterHarness()
        for x in (158,588):
            task.frame[450:478,x-14:x+14] = (15,15,15)
            cv2.circle(task.frame,(x,464),11,(20,110,245),-1)
        self.assertIsNone(task._supply_best_stage(task.boxes,task.frame))

    def test_true_shapes_remain_usable_at_multiple_sizes_and_aspects(self):
        for size in ((1280,720),(1920,1200),(2560,1080)):
            with self.subTest(size=size):
                task=ChapterHarness()
                frame,boxes=reframe(task.frame,task.boxes,size)
                task.width,task.height=size
                self.assertEqual(task._supply_best_stage(boxes,frame).name,'IF-1-3')

    def test_locked_grey_label_is_not_an_unfinished_challenge_candidate(self):
        task=ChapterHarness()
        # The OCR misses this dark label in the real frame. Supply the exact
        # known label bounds to test that a later successful OCR stays blocked.
        locked=Box(1360,478,89,28,name='IF-1-5')
        self.assertFalse(stage_label_enabled(task.frame,locked))
        self.assertEqual(task._supply_unfinished_stage([*task.boxes,locked],task.frame).name,'IF-1-4')

    def test_no_tickets_can_complete_a_verified_list_without_any_clear_stage(self):
        flow=SupplyFrames([home(),event(),stages(balance='0')])
        flow.task._supply_cleared=Mock(return_value=False)
        self.assertIs(flow.run(),True)
        self.assertEqual(flow.clicks,['金翅雀与橄榄枝','物资模式'])

    def test_default_does_not_start_battle_when_no_completed_stage_exists(self):
        flow=SupplyFrames([home(),event(),stages()])
        flow.task._supply_cleared=Mock(return_value=False)
        flow.task._supply_run_optional_battle=Mock(side_effect=AssertionError('Opt in required'))
        self.assertIs(flow.run(),False)
        self.assertIn('CF-1-5', flow.clicks)
        self.assertNotIn('挑战', flow.clicks)
        self.assertNotIn('确认', flow.clicks)
        flow.task._supply_run_optional_battle.assert_not_called()

    def test_pending_optional_battle_blocks_even_the_initial_return_home(self):
        for phase in ('submitted','active','result'):
            with self.subTest(phase=phase):
                flow=SupplyFrames([home()])
                flow.task._supply_battle_phase=phase
                flow.task.recover_pending_supply_battle=Mock(return_value=False)
                self.assertIs(flow.run(),False)
                flow.task.ensure_main.assert_not_called()
                self.assertEqual(flow.clicks,[])

    def test_optional_battle_waits_for_two_list_balances_then_rechecks_zero(self):
        flow=SupplyFrames([home(),event(),stages(balance='1'),stages(balance='1'),
                           stages(selected=True,balance='1'),stages(balance='0')])
        flow.task.config['未通关关卡自动挑战']=True
        flow.task._supply_cleared=Mock(return_value=False)
        flow.task._supply_unfinished_stage=lambda boxes,frame: next(
            b for b in boxes if b.name=='CF-1-5')
        result=SupplyBattleResult(True,True,0,1,1,'已确认返回')
        flow.task._supply_run_optional_battle=Mock(return_value=result)
        self.assertIs(flow.run(),True)
        self.assertEqual([i for i,b in flow.events if b=='CF-1-5'],[3])
        args=flow.task._supply_run_optional_battle.call_args.args
        self.assertEqual((args[0].name,args[1],args[2]),('挑战',1,'CF-1-5'))
        self.assertNotIn('自律',flow.clicks)
        self.assertEqual(flow.task.ensure_main.call_count,2)


if __name__=='__main__':
    unittest.main()
