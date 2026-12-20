"""Capture only the GF2 PC client area without activating or controlling it."""

import argparse
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import psutil
from PIL import Image, ImageStat
import win32gui
import win32process
import win32ui


def find_game_window():
    candidates = []

    def visit(hwnd, _):
        if win32gui.GetClassName(hwnd) != "UnityWndClass":
            return
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        try:
            process = psutil.Process(pid)
            if process.name().casefold() == "gf2_exilium.exe":
                candidates.append((hwnd, pid, process.exe()))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            return

    win32gui.EnumWindows(visit, None)
    if not candidates:
        raise RuntimeError("No accessible GF2_Exilium.exe / UnityWndClass window was found.")
    if len(candidates) != 1:
        raise RuntimeError(f"Found {len(candidates)} game windows; refusing to choose an ambiguous target.")
    return candidates[0]


def capture_client(hwnd):
    window_rect = win32gui.GetWindowRect(hwnd)
    client_rect = win32gui.GetClientRect(hwnd)
    client_origin = win32gui.ClientToScreen(hwnd, (0, 0))
    width = window_rect[2] - window_rect[0]
    height = window_rect[3] - window_rect[1]
    client_width, client_height = client_rect[2:]
    x = client_origin[0] - window_rect[0]
    y = client_origin[1] - window_rect[1]
    if min(width, height, client_width, client_height) <= 0:
        raise RuntimeError("The game window has an empty client area.")
    if x < 0 or y < 0 or x + client_width > width or y + client_height > height:
        raise RuntimeError("Client bounds do not fit inside the window capture.")

    window_dc = win32gui.GetWindowDC(hwnd)
    source_dc = memory_dc = bitmap = previous_bitmap = None
    try:
        source_dc = win32ui.CreateDCFromHandle(window_dc)
        memory_dc = source_dc.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(source_dc, width, height)
        previous_bitmap = memory_dc.SelectObject(bitmap)
        # PW_RENDERFULLCONTENT requests the window's rendered content even
        # when another window covers it. No desktop DC or screen copy is used.
        print_window = ctypes.windll.user32.PrintWindow
        print_window.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
        print_window.restype = wintypes.BOOL
        if not print_window(hwnd, memory_dc.GetSafeHdc(), 2):
            raise RuntimeError("PrintWindow(PW_RENDERFULLCONTENT) failed.")
        image = Image.frombytes("RGB", (width, height), bitmap.GetBitmapBits(True), "raw", "BGRX")
        if (win32gui.GetClientRect(hwnd) != client_rect or
                win32gui.ClientToScreen(hwnd, (0, 0)) != client_origin):
            raise RuntimeError("The game window moved or resized during capture; retry once stable.")
        return image.crop((x, y, x + client_width, y + client_height))
    finally:
        if memory_dc is not None and previous_bitmap is not None:
            memory_dc.SelectObject(previous_bitmap)
        if bitmap is not None:
            win32gui.DeleteObject(bitmap.GetHandle())
        if memory_dc is not None:
            memory_dc.DeleteDC()
        if source_dc is not None:
            source_dc.DeleteDC()
        win32gui.ReleaseDC(hwnd, window_dc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("screenshots/manual"))
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc)
    stem = "gf2-" + timestamp.strftime("%Y%m%dT%H%M%S.%fZ")
    metadata_path = args.output_dir / (stem + ".json")
    image_path = args.output_dir / (stem + ".png")
    metadata = {"timestamp_utc": timestamp.isoformat(), "method": "PrintWindow(PW_RENDERFULLCONTENT=2)",
                "status": "failed"}
    try:
        # Set only this diagnostic process's DPI awareness; do not resize the game.
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        hwnd, pid, process_path = find_game_window()
        client_rect = win32gui.GetClientRect(hwnd)
        metadata.update(hwnd=hwnd, pid=pid, process_path=process_path, window_class="UnityWndClass",
                        client_width=client_rect[2], client_height=client_rect[3],
                        minimized=bool(win32gui.IsIconic(hwnd)), visible=bool(win32gui.IsWindowVisible(hwnd)))
        if metadata["minimized"] or not metadata["visible"]:
            raise RuntimeError("The game window is minimized or hidden; capture will not restore or activate it.")
        image = capture_client(hwnd)
        extrema = image.getextrema()
        metadata.update(pixel_min=[pair[0] for pair in extrema], pixel_max=[pair[1] for pair in extrema],
                        channel_stddev=ImageStat.Stat(image).stddev)
        if max(pair[1] for pair in extrema) <= 5 or all(pair[1] - pair[0] <= 1 for pair in extrema):
            raise RuntimeError("PrintWindow returned a black or uniform frame; a valid game screenshot was not captured.")
        image.save(image_path)
        metadata.update(status="ok", screenshot=str(image_path.resolve()),
                        client_width=image.width, client_height=image.height)
    except Exception as error:
        metadata["error"] = f"{type(error).__name__}: {error}"
    metadata_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({**metadata, "metadata": str(metadata_path.resolve())}, ensure_ascii=False, indent=2))
    return 0 if metadata["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
