"""Safe OCR character confusion patch (ported from upstream ok-gf2 / ok-end-field).

Transforms match patterns to accept OCR-confused characters without mutating OCR output text.
"""

from __future__ import annotations

import itertools
import json
import re
from pathlib import Path

_PATCH_INSTALLED = False
_MAX_VARIANTS = 32
_REGEX_METACHARS = set(r".^$*+?{}()[]\|")
_FIX_RELPATH = Path("assets") / "ocr_fix" / "ocr_text_fix.json"
_CHAR_CONFUSION: dict[str, tuple[str, ...]] = {}


def _candidate_paths() -> list[Path]:
    paths = [Path.cwd() / _FIX_RELPATH]
    try:
        here = Path(__file__).resolve()
        paths.append(here.parents[2] / _FIX_RELPATH)
    except Exception:
        pass
    return paths


def _load_fix_map() -> dict[str, str]:
    for fix_file in _candidate_paths():
        try:
            if not fix_file.is_file():
                continue
            data = json.loads(fix_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        fix_map = {}
        for wrong_text, correct_text in data.items():
            wrong = str(wrong_text).strip()
            correct = str(correct_text).strip()
            if wrong and correct:
                fix_map[wrong] = correct
        if fix_map:
            return fix_map
    return {}


def _build_char_confusion(fix_map: dict[str, str]) -> dict[str, tuple[str, ...]]:
    char_map: dict[str, set[str]] = {}
    for wrong, correct in fix_map.items():
        if len(wrong) != len(correct):
            continue
        for wc, cc in zip(wrong, correct, strict=True):
            if wc != cc:
                char_map.setdefault(cc, set()).add(wc)
    return {correct_char: tuple(sorted(wrong_chars)) for correct_char, wrong_chars in char_map.items()}


def _tokenize_pattern(pattern: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    i = 0
    n = len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "\\" and i + 1 < n:
            tokens.append(("ESCAPE", pattern[i : i + 2]))
            i += 2
            continue
        if ch == "[":
            j = i + 1
            while j < n:
                if pattern[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if pattern[j] == "]":
                    break
                j += 1
            if j < n and pattern[j] == "]":
                tokens.append(("CHAR_CLASS", pattern[i : j + 1]))
                i = j + 1
            else:
                tokens.append(("OTHER", ch))
                i += 1
            continue
        if ch in r".^$*+?{}()|":
            tokens.append(("OTHER", ch))
            i += 1
            continue
        tokens.append(("LITERAL", ch))
        i += 1
    return tokens


def _confused_chars(char: str) -> str:
    return "".join(c for c in _CHAR_CONFUSION.get(char, ()) if c not in _REGEX_METACHARS)


def _apply_confusion_to_str(text: str) -> object:
    char_options = [((ch, *tuple(_CHAR_CONFUSION[ch]))) if ch in _CHAR_CONFUSION else (ch,) for ch in text]
    variants = []
    seen = set()
    for combo in itertools.product(*char_options):
        candidate = "".join(combo)
        if candidate not in seen:
            seen.add(candidate)
            variants.append(candidate)
            if len(variants) >= _MAX_VARIANTS:
                break
    return text if len(variants) <= 1 else variants


def _apply_confusion_to_regex(pattern: re.Pattern):
    raw = pattern.pattern
    flags = pattern.flags
    if not any(ch in _CHAR_CONFUSION for ch in raw):
        return pattern

    tokens = _tokenize_pattern(raw)
    result_parts = []
    modified = False
    for typ, val in tokens:
        if typ == "LITERAL":
            confused = _confused_chars(val)
            if confused:
                result_parts.append("[" + confused + val + "]")
                modified = True
            else:
                result_parts.append(val)
        elif typ == "CHAR_CLASS":
            inner = val[1:-1]
            new_inner = []
            j = 0
            while j < len(inner):
                c = inner[j]
                if c == "\\" and j + 1 < len(inner):
                    new_inner.append(inner[j : j + 2])
                    j += 2
                    continue
                new_inner.append(c)
                confused = _confused_chars(c)
                if confused:
                    new_inner.append(confused)
                    modified = True
                j += 1
            result_parts.append("[" + "".join(new_inner) + "]")
        else:
            result_parts.append(val)

    if not modified:
        return pattern
    try:
        return re.compile("".join(result_parts), flags)
    except re.error:
        return pattern


def _apply_confusion_to_match(match):
    if not _CHAR_CONFUSION:
        return match
    try:
        if isinstance(match, str):
            return _apply_confusion_to_str(match)
        if isinstance(match, re.Pattern):
            return _apply_confusion_to_regex(match)
        if isinstance(match, list):
            result = []
            for item in match:
                transformed = _apply_confusion_to_match(item)
                if isinstance(transformed, list):
                    result.extend(transformed)
                else:
                    result.append(transformed)
            return result
        return match
    except Exception:
        return match


def reload_ocr_text_fix() -> dict[str, tuple[str, ...]]:
    global _CHAR_CONFUSION
    _CHAR_CONFUSION = _build_char_confusion(_load_fix_map())
    return _CHAR_CONFUSION


def install_ocr_text_fix_patch() -> bool:
    global _PATCH_INSTALLED
    if _PATCH_INSTALLED:
        return True
    try:
        from ok.task.task import OCR
    except Exception:
        return False

    reload_ocr_text_fix()
    original_fix_match_regex = OCR.fix_match_regex

    def patched_fix_match_regex(self, match):
        match = original_fix_match_regex(self, match)
        return _apply_confusion_to_match(match)

    OCR.fix_match_regex = patched_fix_match_regex
    _PATCH_INSTALLED = True
    return True
