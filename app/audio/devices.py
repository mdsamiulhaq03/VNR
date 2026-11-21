"""Follow Windows' default sound output (speakers -> headphones and back).

PortAudio picks the output device when a stream opens, and keeps its device list from
when it started, so the player's one long-lived stream kept playing on the old device
after the user switched. DeviceWatcher asks Windows for the default playback device
(Core Audio, a sub-millisecond call) every 1.5 s on its own thread and calls on_change()
when it differs; the player then reopens its stream on the new device.
"""
from __future__ import annotations

import ctypes
import threading
from typing import Callable

from .. import applog

POLL_S = 1.5


def _core_audio():
    """The few Core Audio COM interfaces needed, defined lazily (comtypes, Windows)."""
    from ctypes import POINTER, c_uint, c_void_p
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    class IMMDevice(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [
            # (vtable order matters: Activate and OpenPropertyStore come first)
            COMMETHOD([], HRESULT, "Activate", (["in"], c_void_p), (["in"], c_uint),
                      (["in"], c_void_p), (["out"], POINTER(c_void_p))),
            COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], c_uint),
                      (["out"], POINTER(c_void_p))),
            COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(c_void_p))),
        ]

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [
            COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_uint), (["in"], c_uint),
                      (["out"], POINTER(c_void_p))),
            COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_uint),
                      (["in"], c_uint), (["out"], POINTER(POINTER(IMMDevice)))),
        ]

    clsid = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
    return comtypes, clsid, IMMDeviceEnumerator


class DeviceWatcher:
    """Calls on_change() (from its own thread) when Windows' default output changes."""

    def __init__(self, on_change: Callable[[], None], interval: float = POLL_S,
                 get_id: Callable[[], str | None] | None = None):
        self.on_change = on_change
        self.interval = interval
        self._get_id = get_id          # tests inject one; None = ask Windows
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.current: str | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="audio-device",
                                            daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        get = self._get_id
        enum = None
        if get is None:
            try:
                comtypes, clsid, iface = _core_audio()
                comtypes.CoInitialize()
                enum = comtypes.CoCreateInstance(clsid, iface, comtypes.CLSCTX_ALL)
            except Exception as e:                 # no Core Audio: nothing to follow
                applog.warn("app", f"can't follow the sound output device: {e}")
                return

            def get():
                dev = enum.GetDefaultAudioEndpoint(0, 0)      # render, console
                p = dev.GetId()                               # a string Windows allocated
                try:
                    return ctypes.wstring_at(p)
                finally:
                    ctypes.windll.ole32.CoTaskMemFree(ctypes.c_void_p(p))
        self.current = self._read(get)
        while not self._stop.wait(self.interval):
            now = self._read(get)
            if now and now != self.current:
                self.current = now
                applog.log("app", "sound output changed: playing on the new device")
                try:
                    self.on_change()
                except Exception as e:
                    applog.error("app", f"couldn't switch the sound output: {e}")

    @staticmethod
    def _read(get) -> str | None:
        try:
            return get()
        except Exception:
            return None                            # no device at all right now
