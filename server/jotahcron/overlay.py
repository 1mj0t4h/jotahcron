from __future__ import annotations

import queue
import struct
import sys
import threading
import time
from typing import Any

GREEN = (34, 197, 94)
BORDER_PX = 6


class Overlay:
    def __init__(self, color: tuple[int, int, int] = GREEN, border: int = BORDER_PX):
        self.color, self.border = color, border
        self._commands: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._badge: tuple[bytes, int] | None = None

    def _ensure(self) -> bool:
        if sys.platform != "win32":
            return False
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, name="jotahcron-overlay", daemon=True)
            self._thread.start()
        return True

    def show(self, badge: tuple[bytes, int] | None = None, at: tuple[int, int] = (28, 28)) -> None:
        if self._ensure():
            self._badge = badge
            self._commands.put(("show", at))

    def hide(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._commands.put(("hide", None))

    def close(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._commands.put(("stop", None))
            self._thread.join(timeout=2)
        self._thread = None
        self._badge = None

    def _loop(self) -> None:
        import ctypes
        from ctypes import wintypes

        user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass
        kernel32 = ctypes.WinDLL("kernel32")
        lresult = ctypes.c_ssize_t
        wndproc = ctypes.WINFUNCTYPE(lresult, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = lresult
        user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                           ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                           wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, wintypes.UINT]
        user32.SetWindowRgn.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.BOOL]
        user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_ubyte, wintypes.DWORD]
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.InvalidateRect.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.BOOL]
        user32.PeekMessageW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
        user32.BeginPaint.argtypes = [wintypes.HWND, ctypes.c_void_p]
        user32.BeginPaint.restype = ctypes.c_void_p
        user32.EndPaint.argtypes = [wintypes.HWND, ctypes.c_void_p]
        gdi32.CreateSolidBrush.restype = ctypes.c_void_p
        gdi32.CreateEllipticRgn.restype = ctypes.c_void_p
        gdi32.StretchDIBits.argtypes = [ctypes.c_void_p] + [ctypes.c_int] * 8 + [ctypes.c_void_p, ctypes.c_void_p,
                                                                                  wintypes.UINT, wintypes.DWORD]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
        paint = ctypes.create_string_buffer(72)

        def proc(hwnd: Any, msg: int, wparam: Any, lparam: Any) -> int:
            if msg == 0x000F and hwnd == badge_window[0] and self._badge is not None:
                pixels, side = self._badge
                hdc = user32.BeginPaint(hwnd, paint)
                header = struct.pack("<IiiHHIIiiII", 40, side, -side, 1, 32, 0, 0, 0, 0, 0, 0) + b"\0" * 4
                gdi32.StretchDIBits(hdc, 0, 0, side, side, 0, 0, side, side, pixels, header, 0, 0x00CC0020)
                user32.EndPaint(hwnd, paint)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        callback = wndproc(proc)

        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", wndproc),
                        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                        ("hIcon", wintypes.HICON), ("hCursor", ctypes.c_void_p), ("hbrBackground", ctypes.c_void_p),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
                        ("hIconSm", wintypes.HICON)]

        instance = kernel32.GetModuleHandleW(None)
        red, green, blue = self.color
        brush = gdi32.CreateSolidBrush(red | (green << 8) | (blue << 16))
        black = gdi32.CreateSolidBrush(0)
        name, badge_name = f"JotahcronOverlay{id(self)}", f"JotahcronOverlayBadge{id(self)}"
        classes = [WNDCLASSEXW(cbSize=ctypes.sizeof(WNDCLASSEXW), lpfnWndProc=callback, hInstance=instance,
                               hbrBackground=fill, lpszClassName=label)
                   for fill, label in ((brush, name), (black, badge_name))]
        for klass in classes:
            user32.RegisterClassExW(ctypes.byref(klass))
        ex_style = 0x8 | 0x80 | 0x20 | 0x80000 | 0x08000000
        width, height = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        b = self.border
        strips = [(0, 0, width, b), (0, height - b, width, b), (0, 0, b, height), (width - b, 0, b, height)]
        frames = []
        for x, y, w, h in strips:
            hwnd = user32.CreateWindowExW(ex_style, name, "jotahcron", 0x80000000, x, y, w, h, None, None, instance,
                                          None)
            user32.SetLayeredWindowAttributes(hwnd, 0, 235, 2)
            frames.append(hwnd)
        badge_window = [user32.CreateWindowExW(ex_style, badge_name, "jotahcron", 0x80000000, 0, 0, 10, 10, None,
                                               None, instance, None)]
        user32.SetLayeredWindowAttributes(badge_window[0], 0, 255, 2)
        message = wintypes.MSG()
        visible, last_top = False, 0.0
        topmost = wintypes.HWND(-1)
        try:
            while True:
                try:
                    command, arg = self._commands.get_nowait()
                except queue.Empty:
                    command, arg = None, None
                if command == "stop":
                    break
                if command in ("show", "hide"):
                    visible = command == "show"
                    for hwnd in frames:
                        user32.ShowWindow(hwnd, 4 if visible else 0)
                    badge = badge_window[0]
                    if visible and self._badge is not None:
                        side = self._badge[1]
                        user32.SetWindowRgn(badge, gdi32.CreateEllipticRgn(0, 0, side + 1, side + 1), True)
                        user32.SetWindowPos(badge, topmost, arg[0], arg[1], side, side, 0x0010)
                        user32.InvalidateRect(badge, None, True)
                        user32.ShowWindow(badge, 4)
                    else:
                        user32.ShowWindow(badge, 0)
                    last_top = 0.0
                while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                    user32.TranslateMessage(ctypes.byref(message))
                    user32.DispatchMessageW(ctypes.byref(message))
                now = time.monotonic()
                if visible and now - last_top > 1.0:
                    for hwnd in (*frames, badge_window[0]):
                        user32.SetWindowPos(hwnd, topmost, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
                    last_top = now
                time.sleep(0.05)
        finally:
            for hwnd in (*frames, badge_window[0]):
                user32.DestroyWindow(hwnd)
            user32.UnregisterClassW(name, instance)
            user32.UnregisterClassW(badge_name, instance)
            gdi32.DeleteObject(ctypes.c_void_p(brush))
            gdi32.DeleteObject(ctypes.c_void_p(black))
