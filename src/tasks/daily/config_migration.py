"""Migrate selected legacy daily settings before the SDK loads task configs.

The SDK discards keys absent from each task's defaults. This migration instead
leaves DailyTask.json byte-for-byte intact and creates only missing module files.
It does not import the framework, load accounts, or log configuration contents.
"""

import json
import os
from pathlib import Path
import tempfile

from src.tasks.daily.defaults import DAILY_MODULE_DEFAULTS, DAWN_SUPPLY_REWARDS


ROUTINE_KEYS = {
    '活动区日常': '活动层',
    '游戏自主循环': '自主循环',
    '活动物资': '活动自律',
    '巡录领奖': '大月卡',
}
PASS_DAWN_REWARD_KEY = '拂晓之光补给包奖励'
LEGACY_KEYS = frozenset(ROUTINE_KEYS.values()) | frozenset((PASS_DAWN_REWARD_KEY,))


class DailyConfigMigrationError(RuntimeError):
    """Startup must stop instead of falling back to spending-enabled defaults."""


def _unique_settings(pairs):
    """Reject ambiguous JSON and retain only the migration's allowed keys."""
    seen = set()
    settings = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError('Duplicate configuration key')
        seen.add(key)
        if key in LEGACY_KEYS:
            settings[key] = value
    return settings


def _reject_constant(_value):
    raise ValueError('Nonstandard JSON constant')


def _read_legacy(path):
    try:
        settings = json.loads(
            path.read_text(encoding='utf-8-sig'),
            object_pairs_hook=_unique_settings,
            parse_constant=_reject_constant,
        )
    except (OSError, UnicodeError, ValueError, RecursionError):
        raise DailyConfigMigrationError(
            '旧日常配置 DailyTask.json 无法安全读取；未创建新模块配置。'
            '请修复旧文件后重试，原文件未修改。'
        ) from None
    if not isinstance(settings, dict):
        raise DailyConfigMigrationError(
            '旧日常配置 DailyTask.json 必须是 JSON 对象；未创建新模块配置，原文件未修改。'
        )
    return settings


def _module_settings(module, legacy):
    settings = DAILY_MODULE_DEFAULTS[module].copy()
    if module == 'DailyRoutineTask':
        # Only an actual JSON true carries an existing selection forward.
        # Missing keys, strings, numbers and containers cannot authorize it.
        settings['限时活动签到'] = False
        settings['周常任务'] = False
        for key, old_key in ROUTINE_KEYS.items():
            settings[key] = legacy.get(old_key) is True
    elif module == 'PassRewardTask' and PASS_DAWN_REWARD_KEY in legacy:
        value = legacy[PASS_DAWN_REWARD_KEY]
        normalized = value.strip() if isinstance(value, str) else ''
        # Preserve an explicit known legacy preference; if invalid/unknown, leave
        # empty so irreversible auto-confirmation refuses to guess.
        settings[PASS_DAWN_REWARD_KEY] = normalized if normalized in DAWN_SUPPLY_REWARDS else ''
    return settings


def _create_missing(path, settings):
    """Publish a complete file atomically, without overwriting a racing writer."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
                mode='w', encoding='utf-8', newline='\n', dir=path.parent,
                prefix='.' + path.stem + '-', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(settings, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        try:
            # A hard link makes the complete temporary file visible in one
            # operation. Unlike replace(), it fails if a new config now exists.
            os.link(temporary, path)
        except FileExistsError:
            return False
        return True
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def migrate_daily_configs(config_folder='configs'):
    """Return names of newly migrated files; never rewrite existing files.

    Without a legacy file this is a new installation, so the SDK may use normal
    module defaults. Invalid legacy JSON raises before any module is written.
    Existing module configurations are authoritative even when legacy JSON is
    no longer readable. No configuration values are returned or logged.
    """
    folder = Path(config_folder)
    missing = [name for name in DAILY_MODULE_DEFAULTS
               if not os.path.lexists(folder / (name + '.json'))]
    legacy_path = folder / 'DailyTask.json'
    if not missing or not os.path.lexists(legacy_path):
        return ()

    # Modules without migrated options need no legacy data. Event discovery
    # and corner navigation do not inherit retired names or walk calibrations.
    # Existing module files remain authoritative even if the retired legacy
    # JSON has since become unreadable. Optional reward modules stay disabled;
    # automatic two-account execution uses the user's requested default true.
    needs_legacy = 'DailyRoutineTask' in missing or 'PassRewardTask' in missing
    legacy = _read_legacy(legacy_path) if needs_legacy else {}
    created = []
    for module in missing:
        path = folder / (module + '.json')
        try:
            if _create_missing(path, _module_settings(module, legacy)):
                created.append(path.name)
        except OSError:
            raise DailyConfigMigrationError(
                '无法安全创建新日常模块配置；启动已停止，旧配置及已有模块配置未被覆盖。'
            ) from None
    return tuple(created)
