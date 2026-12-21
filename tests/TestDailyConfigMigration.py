"""Daily config migration using synthetic files; no accounts, GUI or game I/O."""

import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

from src.tasks.daily.config_migration import (
    DailyConfigMigrationError,
    migrate_daily_configs,
)
from src.tasks.daily.defaults import (
    ACTIVITY_AREA_DEFAULTS,
    DAILY_MODULE_DEFAULTS,
    DAILY_ROUTINE_DEFAULTS,
    EVENT_SUPPLY_DEFAULTS,
    PASS_REWARD_DEFAULTS,
    SUPPLEMENTAL_REWARD_DEFAULTS,
)


ROOT = Path(__file__).resolve().parents[1]
ENTRIES = ('main.py', 'main_debug.py', 'main_direct_ml.py', 'main_direct_ml_debug.py')


class TestDailyConfigMigration(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='ok-gf2-migration-')
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.legacy = self.folder / 'DailyTask.json'

    def write_legacy(self, values):
        # Preserve the exact serialized bytes, including BOM and CRLF, below.
        raw = ('\ufeff' + json.dumps(values, ensure_ascii=False, indent=3) + '\r\n').encode('utf-8')
        self.legacy.write_bytes(raw)
        return raw

    def read_module(self, name):
        return json.loads((self.folder / (name + '.json')).read_text(encoding='utf-8'))

    def snapshot(self):
        return {path.name: path.read_bytes() for path in self.folder.iterdir()}

    def test_whitelist_only_and_original_bytes_are_preserved(self):
        raw = self.write_legacy({
            '活动层': True, '自主循环': False, '活动自律': True, '大月卡': False,
            '喝水': '1.25-1.5-0.75', '吃饭': '2.25', '当前物资关卡名称': '合成测试活动',
            '用户名': 'synthetic-account', '密码': 'synthetic-password',
            'Token': 'synthetic-token', 'Cookie': 'synthetic-cookie',
            '邮件': True, '购买免费礼包': True, '商店心愿单购买': True,
            'Exit After Task': True, '公共区/调度室': True,
        })
        created = migrate_daily_configs(self.folder)
        self.assertEqual(set(created), {name + '.json' for name in DAILY_MODULE_DEFAULTS})
        self.assertEqual(self.legacy.read_bytes(), raw)
        self.assertEqual(self.read_module('DailyRoutineTask'), {
            '限时活动签到': False,
            '周常任务': False,
            '活动区日常': True, '游戏自主循环': False, '活动物资': True,
            '社区与官网签到': False,
            '邮件与免费礼包': False, '巡录领奖': False,
            '自动切换账号': True,
        })
        self.assertEqual(self.read_module('ActivityAreaTask'), ACTIVITY_AREA_DEFAULTS)
        self.assertEqual(set(self.read_module('ActivityAreaTask')),
                         {'茶歇一刻', '美味烹调', '栽培与浇水', '逸趣奖励'})
        self.assertEqual(self.read_module('EventSupplyTask'), EVENT_SUPPLY_DEFAULTS)
        self.assertEqual(self.read_module('SupplementalRewardTask'), SUPPLEMENTAL_REWARD_DEFAULTS)
        self.assertEqual(self.read_module('NativeLoopTask'), {})
        self.assertEqual(self.read_module('PassRewardTask'), PASS_REWARD_DEFAULTS)
        for name in created:
            data = (self.folder / name).read_text(encoding='utf-8')
            self.assertNotIn('synthetic-', data)
            self.assertEqual(set(json.loads(data)), set(DAILY_MODULE_DEFAULTS[Path(name).stem]))

    def test_missing_legacy_is_new_installation_without_writing_defaults(self):
        absent = self.folder / 'not-created'
        self.assertEqual(migrate_daily_configs(absent), ())
        self.assertFalse(absent.exists())
        self.assertEqual(migrate_daily_configs(self.folder), ())
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertIs(DAILY_ROUTINE_DEFAULTS['社区与官网签到'], False)
        self.assertIs(DAILY_ROUTINE_DEFAULTS['邮件与免费礼包'], False)
        self.assertTrue(all(value for key, value in DAILY_ROUTINE_DEFAULTS.items()
                            if key not in ('社区与官网签到', '邮件与免费礼包')))

    def test_missing_legacy_booleans_are_false(self):
        self.write_legacy({'邮件': True, '公共区/调度室': True})
        migrate_daily_configs(self.folder)
        self.assertEqual(self.read_module('DailyRoutineTask'),
                         dict.fromkeys(DAILY_ROUTINE_DEFAULTS, False) | {'自动切换账号': True})

    def test_only_exact_boolean_true_preserves_selection(self):
        for index, value in enumerate((True, False, None, 1, 0, 1.0, 'true', 'False', [], {}, {'x': True})):
            with self.subTest(value=value):
                folder = self.folder / str(index)
                folder.mkdir()
                (folder / 'DailyTask.json').write_text(json.dumps(dict.fromkeys(
                    ('活动层', '自主循环', '活动自律', '大月卡'), value)), encoding='utf-8')
                migrate_daily_configs(folder)
                actual = json.loads((folder / 'DailyRoutineTask.json').read_text(encoding='utf-8'))
                self.assertEqual(actual, dict.fromkeys(DAILY_ROUTINE_DEFAULTS, value is True)
                                 | {'限时活动签到': False, '周常任务': False,
                                    '社区与官网签到': False, '邮件与免费礼包': False,
                                    '自动切换账号': True})

    def test_retired_text_options_are_ignored_without_stringifying_private_data(self):
        self.write_legacy({'喝水': {'密码': 'synthetic-secret'}, '吃饭': 2, '当前物资关卡名称': '  '})
        migrate_daily_configs(self.folder)
        self.assertEqual(self.read_module('ActivityAreaTask'), ACTIVITY_AREA_DEFAULTS)
        self.assertEqual(self.read_module('EventSupplyTask'), EVENT_SUPPLY_DEFAULTS)

    def test_existing_module_bytes_are_never_overwritten(self):
        self.write_legacy({'活动层': True, '自主循环': True, '活动自律': True, '大月卡': True})
        existing = self.folder / 'DailyRoutineTask.json'
        raw = b'{"user-kept-custom-file": false}\r\n'
        existing.write_bytes(raw)
        created = migrate_daily_configs(self.folder)
        self.assertNotIn(existing.name, created)
        self.assertEqual(existing.read_bytes(), raw)
        self.assertEqual(len(created), len(DAILY_MODULE_DEFAULTS) - 1)

    def test_retired_activity_name_is_not_migrated_and_legacy_is_preserved(self):
        raw = self.write_legacy({'当前物资关卡名称': '金翅雀与橄榄枝', '活动自律': True})
        migrate_daily_configs(self.folder)
        self.assertEqual(self.read_module('EventSupplyTask'), EVENT_SUPPLY_DEFAULTS)
        self.assertIs(self.read_module('DailyRoutineTask')['活动物资'], True)
        self.assertEqual(self.legacy.read_bytes(), raw)

    def test_existing_activity_name_file_is_preserved_without_remigration(self):
        self.write_legacy({'当前物资关卡名称': '另一项旧活动'})
        path = self.folder / 'EventSupplyTask.json'
        raw = json.dumps({'活动名称': '金翅雀与橄榄枝'}, ensure_ascii=False).encode('utf-8') + b'\r\n'
        path.write_bytes(raw)
        created = migrate_daily_configs(self.folder)
        self.assertNotIn(path.name, created)
        self.assertEqual(path.read_bytes(), raw)

    def test_only_missing_event_config_needs_no_retired_legacy_read(self):
        self.legacy.write_bytes(b'{retired malformed legacy')
        for module, defaults in DAILY_MODULE_DEFAULTS.items():
            if module != 'EventSupplyTask':
                (self.folder / (module + '.json')).write_text(
                    json.dumps(defaults, ensure_ascii=False), encoding='utf-8')
        before = self.snapshot()
        with patch('src.tasks.daily.config_migration._read_legacy', side_effect=AssertionError('No legacy read')):
            self.assertEqual(migrate_daily_configs(self.folder), ('EventSupplyTask.json',))
        self.assertEqual(self.read_module('EventSupplyTask'), EVENT_SUPPLY_DEFAULTS)
        for name, raw in before.items():
            self.assertEqual((self.folder / name).read_bytes(), raw)

    def test_only_missing_activity_config_needs_no_retired_calibration_read(self):
        self.legacy.write_bytes(b'{retired malformed legacy')
        for module, defaults in DAILY_MODULE_DEFAULTS.items():
            if module != 'ActivityAreaTask':
                (self.folder / (module + '.json')).write_text(
                    json.dumps(defaults, ensure_ascii=False), encoding='utf-8')
        before = self.snapshot()
        with patch('src.tasks.daily.config_migration._read_legacy', side_effect=AssertionError('No legacy read')):
            self.assertEqual(migrate_daily_configs(self.folder), ('ActivityAreaTask.json',))
        self.assertEqual(self.read_module('ActivityAreaTask'), ACTIVITY_AREA_DEFAULTS)
        for name, raw in before.items():
            self.assertEqual((self.folder / name).read_bytes(), raw)

    def test_migration_preserves_existing_activity_file_for_sdk_schema_cleanup(self):
        legacy_bytes = self.write_legacy({'喝水': '1-2-3', '吃饭': '4'})
        path = self.folder / 'ActivityAreaTask.json'
        choices = ACTIVITY_AREA_DEFAULTS | {'茶歇一刻': False, '茶歇行走校准': '3-2-1', '烹调行走校准': '5'}
        raw = (json.dumps(choices, ensure_ascii=False, indent=3) + '\r\n').encode('utf-8')
        path.write_bytes(raw)
        self.assertNotIn(path.name, migrate_daily_configs(self.folder))
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(self.legacy.read_bytes(), legacy_bytes)

    def test_migration_preserves_existing_pass_weapon_choices_and_legacy_bytes(self):
        legacy_bytes = self.write_legacy({'大月卡': True})
        path = self.folder / 'PassRewardTask.json'
        choices = {'标准武器自选': '测试紫色武器', '远行守护自选': '测试金色武器'}
        raw = (json.dumps(choices, ensure_ascii=False, indent=3) + '\r\n').encode('utf-8')
        path.write_bytes(raw)
        self.assertNotIn(path.name, migrate_daily_configs(self.folder))
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(self.legacy.read_bytes(), legacy_bytes)

    def test_legacy_dawn_supply_reward_preference_is_migrated_and_unknown_refuses_guess(self):
        for index, (legacy_value, expected) in enumerate((
            ('数据链路', '数据链路'),
            ('  大容量内存条  ', '大容量内存条'),
            ('坍塌晶条', '坍塌晶条'),
            ('', ''),
            (None, ''),
            ('未知奖励', ''),
            ({'secret': 'synthetic-secret'}, ''),
        )):
            with self.subTest(legacy_value=legacy_value):
                folder = self.folder / f'dawn-{index}'
                folder.mkdir()
                (folder / 'DailyTask.json').write_text(
                    json.dumps({'大月卡': True, '拂晓之光补给包奖励': legacy_value}, ensure_ascii=False),
                    encoding='utf-8',
                )
                migrate_daily_configs(folder)
                raw = (folder / 'PassRewardTask.json').read_text(encoding='utf-8')
                self.assertNotIn('synthetic-secret', raw)
                migrated = json.loads(raw)
                self.assertEqual(migrated['拂晓之光补给包奖励'], expected)

    def test_restart_is_idempotent_and_preserves_new_user_choices(self):
        self.write_legacy({'活动层': True, '自主循环': True})
        migrate_daily_configs(self.folder)
        edited = self.folder / 'DailyRoutineTask.json'
        edited.write_text(json.dumps(dict.fromkeys(DAILY_ROUTINE_DEFAULTS, False)), encoding='utf-8')
        self.legacy.write_bytes(b'old file may no longer be valid')
        before = self.snapshot()
        with patch('src.tasks.daily.config_migration._read_legacy', side_effect=AssertionError('No legacy read')):
            self.assertEqual(migrate_daily_configs(self.folder), ())
        self.assertEqual(self.snapshot(), before)

    def test_upgrade_adds_only_supplement_defaults_without_reading_retired_legacy(self):
        self.legacy.write_bytes(b'{retired malformed legacy')
        for module, defaults in DAILY_MODULE_DEFAULTS.items():
            if module != 'SupplementalRewardTask':
                values = defaults.copy()
                if module == 'DailyRoutineTask':
                    values.pop('邮件与免费礼包')
                    values['游戏自主循环'] = False
                (self.folder / (module + '.json')).write_text(
                    json.dumps(values, ensure_ascii=False), encoding='utf-8')
        before = self.snapshot()
        with patch('src.tasks.daily.config_migration._read_legacy', side_effect=AssertionError('No legacy read')):
            self.assertEqual(migrate_daily_configs(self.folder), ('SupplementalRewardTask.json',))
        for name, raw in before.items():
            self.assertEqual((self.folder / name).read_bytes(), raw)
        self.assertEqual(self.read_module('SupplementalRewardTask'), SUPPLEMENTAL_REWARD_DEFAULTS)
        self.assertNotIn('邮件与免费礼包', self.read_module('DailyRoutineTask'))

    def test_existing_supplement_choices_are_never_overwritten_by_legacy(self):
        self.write_legacy({'邮件': True, '购买免费礼包': True, '商店心愿单购买': True})
        path = self.folder / 'SupplementalRewardTask.json'
        raw = json.dumps({'邮件': False, '每日免费礼包': False, '每周免费礼包': True},
                         ensure_ascii=False, indent=3).encode('utf-8') + b'\r\n'
        path.write_bytes(raw)
        created = migrate_daily_configs(self.folder)
        self.assertNotIn(path.name, created)
        self.assertEqual(path.read_bytes(), raw)
        self.assertIs(self.read_module('DailyRoutineTask')['邮件与免费礼包'], False)

    def test_malformed_legacy_stops_before_any_new_config_is_written(self):
        cases = (
            b'', b'{', b'[]', b'null', b'1', b'"synthetic-secret"', b'\xff\xfe',
            '{"自主循环": false, "自主循环": true}'.encode('utf-8'),
            b'{"extra": NaN}', b'{"extra": Infinity}',
        )
        for index, raw in enumerate(cases):
            with self.subTest(index=index):
                folder = self.folder / str(index)
                folder.mkdir()
                old = folder / 'DailyTask.json'
                old.write_bytes(raw)
                with self.assertRaises(DailyConfigMigrationError) as raised:
                    migrate_daily_configs(folder)
                self.assertNotIn('synthetic-secret', str(raised.exception))
                self.assertEqual(old.read_bytes(), raw)
                self.assertEqual(list(folder.iterdir()), [old])

    def test_unreadable_legacy_stops_without_exposing_error_details(self):
        raw = self.write_legacy({'自主循环': True})
        with patch.object(Path, 'read_text', side_effect=PermissionError('synthetic-secret')):
            with self.assertRaises(DailyConfigMigrationError) as raised:
                migrate_daily_configs(self.folder)
        self.assertNotIn('synthetic-secret', str(raised.exception))
        self.assertEqual(self.legacy.read_bytes(), raw)
        self.assertEqual(list(self.folder.iterdir()), [self.legacy])

    def test_existing_configs_survive_malformed_legacy_with_other_modules_missing(self):
        self.legacy.write_bytes(b'{')
        existing = self.folder / 'EventSupplyTask.json'
        existing.write_bytes(b'{"keep": true}\r\n')
        before = self.snapshot()
        with self.assertRaises(DailyConfigMigrationError):
            migrate_daily_configs(self.folder)
        self.assertEqual(self.snapshot(), before)

    def test_failed_publication_leaves_no_partial_or_temporary_file(self):
        raw = self.write_legacy({'自主循环': False})
        with patch('src.tasks.daily.config_migration.os.link', side_effect=OSError('synthetic-secret')):
            with self.assertRaises(DailyConfigMigrationError) as raised:
                migrate_daily_configs(self.folder)
        self.assertNotIn('synthetic-secret', str(raised.exception))
        self.assertEqual(self.snapshot(), {'DailyTask.json': raw})

    def test_racing_new_config_is_not_overwritten(self):
        self.write_legacy({'自主循环': True})
        real_link = os.link
        external = b'{"created-by-another-startup": true}\r\n'

        def publish(source, destination):
            if destination.name == 'DailyRoutineTask.json':
                destination.write_bytes(external)
                raise FileExistsError()
            return real_link(source, destination)

        with patch('src.tasks.daily.config_migration.os.link', side_effect=publish):
            created = migrate_daily_configs(self.folder)
        self.assertEqual((self.folder / 'DailyRoutineTask.json').read_bytes(), external)
        self.assertNotIn('DailyRoutineTask.json', created)
        self.assertFalse(list(self.folder.glob('*.tmp')))

    def test_publication_uses_complete_json_and_does_not_mutate_defaults(self):
        self.write_legacy({'自主循环': False, '喝水': '2-3-4'})
        before = {name: values.copy() for name, values in DAILY_MODULE_DEFAULTS.items()}
        real_link = os.link
        published = []

        def publish(source, destination):
            value = json.loads(source.read_text(encoding='utf-8'))
            self.assertIsInstance(value, dict)
            self.assertFalse(destination.exists())
            published.append(destination.name)
            return real_link(source, destination)

        with patch('src.tasks.daily.config_migration.os.link', side_effect=publish):
            migrate_daily_configs(self.folder)
        self.assertEqual(len(published), len(DAILY_MODULE_DEFAULTS))
        self.assertEqual(DAILY_MODULE_DEFAULTS, before)

    def test_partial_migration_can_resume_without_replacing_published_files(self):
        raw = self.write_legacy({'自主循环': False})
        real_link = os.link

        def publish(source, destination):
            if destination.name == 'EventRewardTask.json':
                raise OSError('Simulated interruption')
            return real_link(source, destination)

        with patch('src.tasks.daily.config_migration.os.link', side_effect=publish):
            with self.assertRaises(DailyConfigMigrationError):
                migrate_daily_configs(self.folder)
        existing = self.folder / 'DailyRoutineTask.json'
        existing_bytes = existing.read_bytes()
        created = migrate_daily_configs(self.folder)
        self.assertEqual(len(created), len(DAILY_MODULE_DEFAULTS) - 1)
        self.assertEqual(existing.read_bytes(), existing_bytes)
        self.assertEqual(self.legacy.read_bytes(), raw)

    def test_all_entries_migrate_before_constructing_the_framework(self):
        for entry in ENTRIES:
            with self.subTest(entry=entry):
                folder = self.folder / Path(entry).stem
                folder.mkdir()
                raw = json.dumps({'自主循环': False}).encode('utf-8')
                (folder / 'DailyTask.json').write_bytes(raw)
                settings = {'config_folder': str(folder), 'ocr': {'params': {'use_openvino': True}}}
                config_module = types.ModuleType('src.config')
                config_module.config = settings
                framework = types.ModuleType('ok')
                instance = Mock()

                def create(config):
                    self.assertIs(config, settings)
                    migrated = json.loads((folder / 'DailyRoutineTask.json').read_text(encoding='utf-8'))
                    self.assertEqual(migrated, dict.fromkeys(DAILY_ROUTINE_DEFAULTS, False)
                                     | {'自动切换账号': True})
                    return instance

                framework.OK = Mock(side_effect=create)
                with patch.dict(sys.modules, {'ok': framework, 'src.config': config_module}), \
                        patch('src.launcher_compat.prepare_startup') as prepare:
                    runpy.run_path(str(ROOT / entry), run_name='__main__')
                prepare.assert_called_once_with()
                framework.OK.assert_called_once_with(settings)
                instance.start.assert_called_once_with()
                self.assertEqual((folder / 'DailyTask.json').read_bytes(), raw)
                self.assertEqual(settings.get('debug', False), 'debug' in entry)

    def test_malformed_legacy_prevents_framework_construction_in_every_entry(self):
        self.legacy.write_bytes(b'{')
        for entry in ENTRIES:
            with self.subTest(entry=entry):
                config_module = types.ModuleType('src.config')
                config_module.config = {'config_folder': str(self.folder), 'ocr': {'params': {}}}
                framework = types.ModuleType('ok')
                framework.OK = Mock(side_effect=AssertionError('The application must not start'))
                with patch.dict(sys.modules, {'ok': framework, 'src.config': config_module}), \
                        patch('src.launcher_compat.prepare_startup'):
                    with self.assertRaises(DailyConfigMigrationError):
                        runpy.run_path(str(ROOT / entry), run_name='__main__')
                framework.OK.assert_not_called()
                self.assertEqual(list(self.folder.iterdir()), [self.legacy])


if __name__ == '__main__':
    unittest.main()
