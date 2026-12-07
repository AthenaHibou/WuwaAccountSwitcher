import ctypes
from contextlib import contextmanager


@contextmanager
def per_monitor_dpi():
    set_context = ctypes.windll.user32.SetThreadDpiAwarenessContext
    set_context.argtypes = [ctypes.c_void_p]
    set_context.restype = ctypes.c_void_p
    previous = set_context(ctypes.c_void_p(-4))
    if not previous:
        raise OSError("无法切换为每显示器 DPI 感知模式")
    try:
        yield
    finally:
        set_context(previous)
