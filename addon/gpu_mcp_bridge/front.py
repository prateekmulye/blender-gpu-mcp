"""Bring the live view in front of the artist, on their biggest screen (macOS).

Blender has no call for this, and a Blender started by another program opens behind whatever is in use: with an app
in full screen it stays on another desktop, and the artist sees nothing. So macOS is asked directly, in this process.
On other systems this does nothing: there a new window opens in front, where the system puts it.
"""

import ctypes
import platform
import sys


class _Rect(ctypes.Structure):
    _fields_ = [(k, ctypes.c_double) for k in ("x", "y", "w", "h")]


JOIN_ACTIVE_DESKTOP, OVER_FULL_SCREEN = 1 << 1, 1 << 8  # NSWindowCollectionBehavior
VISIBLE = 1 << 1  # NSWindowOcclusionState


def _tools():
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]
    plain = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value

    def send(to, name, *args, types=(), gives=ctypes.c_void_p):
        sel = objc.sel_registerName(name.encode())
        if gives is _Rect and platform.machine() == "x86_64":  # there a rectangle comes back through memory
            out = _Rect()
            far = ctypes.cast(objc.objc_msgSend_stret, ctypes.c_void_p).value
            ctypes.CFUNCTYPE(None, ctypes.POINTER(_Rect), ctypes.c_void_p, ctypes.c_void_p, *types)(far)(ctypes.byref(out), to, sel, *args)
            return out
        return ctypes.CFUNCTYPE(gives, ctypes.c_void_p, ctypes.c_void_p, *types)(plain)(to, sel, *args)

    return objc, send


def _all(send, array):
    n = send(array, "count", gives=ctypes.c_ulong)
    return [send(array, "objectAtIndex:", i, types=(ctypes.c_ulong,)) for i in range(n)]


def _window(send, app):
    """Blender's first window. A menu or a tooltip cannot be the main window."""
    return next((w for w in _all(send, send(app, "windows")) if send(w, "canBecomeMainWindow", gives=ctypes.c_bool)), None)


def seen():
    """Main thread only. Can the artist see any of the window right now? macOS may say it is in front while it is on a hidden desktop."""
    if sys.platform != "darwin":
        return True
    objc, send = _tools()
    window = _window(send, send(objc.objc_getClass(b"NSApplication"), "sharedApplication"))
    return window is not None and bool(send(window, "occlusionState", gives=ctypes.c_ulong) & VISIBLE)


def show(move):
    """Main thread only. With `move` the window fills the biggest screen. Returns what was done, in words."""
    if sys.platform != "darwin":
        return "not needed"
    objc, send = _tools()
    app = send(objc.objc_getClass(b"NSApplication"), "sharedApplication")
    window = _window(send, app)
    if window is None:
        return "no window"
    was = send(window, "collectionBehavior", gives=ctypes.c_ulong)
    send(window, "setCollectionBehavior:", was | JOIN_ACTIVE_DESKTOP | OVER_FULL_SCREEN, types=(ctypes.c_ulong,), gives=None)
    said = "brought forward"
    screens = [send(s, "visibleFrame", gives=_Rect) for s in _all(send, send(objc.objc_getClass(b"NSScreen"), "screens"))]
    if move and screens:
        big = max(screens, key=lambda r: r.w * r.h)
        send(window, "setFrame:display:", big, True, types=(_Rect, ctypes.c_bool), gives=None)
        said += f", {big.w:.0f} x {big.h:.0f}, the biggest of {len(screens)} screen{'' if len(screens) == 1 else 's'}"
    send(app, "activateIgnoringOtherApps:", True, types=(ctypes.c_bool,), gives=None)
    send(window, "makeKeyAndOrderFront:", None, types=(ctypes.c_void_p,), gives=None)
    send(window, "orderFrontRegardless", gives=None)
    send(window, "setCollectionBehavior:", was, types=(ctypes.c_ulong,), gives=None)
    return said
