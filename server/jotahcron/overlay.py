from __future__ import annotations

import queue
import sys
import threading
import time
from typing import Any

GREEN = (34, 197, 94)
BORDER_PX = 6
ARROW = ((0, 0), (0, 25), (6, 19), (11, 30), (16, 28), (11, 18), (19, 18))
ARROW_SCALE = 1.35


class Overlay:
    def __init__(self, color: tuple[int, int, int] = GREEN, border: int = BORDER_PX):
        self.color, self.border = color, border
        self._commands: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None

    def show(self) -> None:
        if sys.platform != "win32":
            return
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, name="jotahcron-overlay", daemon=True)
            self._thread.start()
        self._commands.put("show")

    def hide(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._commands.put("hide")

    def close(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._commands.put("stop")
            self._thread.join(timeout=2)
        self._thread = None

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
        user32.PeekMessageW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
        gdi32.CreateSolidBrush.restype = ctypes.c_void_p
        gdi32.CreatePolygonRgn.restype = ctypes.c_void_p
        gdi32.CreatePolygonRgn.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]

        def proc(hwnd: Any, msg: int, wparam: Any, lparam: Any) -> int:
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
        name = f"JotahcronOverlay{id(self)}"
        klass = WNDCLASSEXW(cbSize=ctypes.sizeof(WNDCLASSEXW), lpfnWndProc=callback, hInstance=instance,
                            hbrBackground=brush, lpszClassName=name)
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
        points = [(int(px * ARROW_SCALE), int(py * ARROW_SCALE)) for px, py in ARROW]
        size_w, size_h = max(p[0] for p in points) + 2, max(p[1] for p in points) + 2
        pointer = user32.CreateWindowExW(ex_style, name, "jotahcron", 0x80000000, 0, 0, size_w, size_h, None, None,
                                         instance, None)
        user32.SetLayeredWindowAttributes(pointer, 0, 255, 2)
        array = (wintypes.POINT * len(points))(*[wintypes.POINT(x, y) for x, y in points])
        user32.SetWindowRgn(pointer, gdi32.CreatePolygonRgn(array, len(points), 2), True)
        message = wintypes.MSG()
        cursor = wintypes.POINT()
        visible, last_top = False, 0.0
        topmost = wintypes.HWND(-1)
        try:
            while True:
                try:
                    command = self._commands.get_nowait()
                except queue.Empty:
                    command = None
                if command == "stop":
                    break
                if command in ("show", "hide"):
                    visible = command == "show"
                    for hwnd in (*frames, pointer):
                        user32.ShowWindow(hwnd, 4 if visible else 0)
                    last_top = 0.0
                while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                    user32.TranslateMessage(ctypes.byref(message))
                    user32.DispatchMessageW(ctypes.byref(message))
                if visible:
                    user32.GetCursorPos(ctypes.byref(cursor))
                    user32.SetWindowPos(pointer, topmost, cursor.x - 1, cursor.y - 1, 0, 0, 0x0001 | 0x0010)
                    now = time.monotonic()
                    if now - last_top > 1.0:
                        for hwnd in frames:
                            user32.SetWindowPos(hwnd, topmost, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
                        last_top = now
                    time.sleep(0.012)
                else:
                    time.sleep(0.05)
        finally:
            for hwnd in (*frames, pointer):
                user32.DestroyWindow(hwnd)
            user32.UnregisterClassW(name, instance)
            gdi32.DeleteObject(ctypes.c_void_p(brush))
