# -*- coding: utf-8 -*-
"""极简在线音频播放：直接调 Windows 自带的 MCI（winmm.dll），不加任何第三方依赖。

只负责四件事：打开一个 http(s) 音频地址、播 / 暂停、读进度、关掉。
mp3 / m4a / wav 走系统解码器；ogg、flac 看系统有没有相应解码器，打不开就报错。

注意：MCI 设备是绑定线程的，在 A 线程 open、B 线程 status 会查不到。
所以这里开了一条常驻播放线程，所有 MCI 命令都排队到它里面执行；
open 可能因为网络慢阻塞几秒，调用方把它丢到自己的后台线程里就不会卡界面。
"""

import ctypes
import queue
import threading

_winmm = ctypes.WinDLL("winmm")
_counter = 0


def _mci(cmd, size=512):
    buf = ctypes.create_unicode_buffer(size)
    code = _winmm.mciSendStringW(cmd, buf, size, 0)
    return code, buf.value


def _err_text(code):
    buf = ctypes.create_unicode_buffer(256)
    try:
        _winmm.mciGetErrorStringW(code, buf, 256)
    except Exception:  # noqa: BLE001
        pass
    return buf.value.strip() or f"MCI 错误码 {code}"


class MciPlayer:
    """一条播放通道。一个实例同时只放一首，换歌先 close。"""

    def __init__(self):
        global _counter
        _counter += 1
        self.alias = f"lzplay{_counter}"
        self.url = ""
        self._opened = False
        self._length = 0
        self._queue = queue.Queue()
        self._ready = threading.Event()
        threading.Thread(target=self._loop, daemon=True, name="mci-player").start()
        self._ready.wait(2.0)

    # ---------- 播放线程 ----------

    def _loop(self):
        self._ready.set()
        while True:
            func, args, box, done = self._queue.get()
            try:
                box["r"] = func(*args)
            except Exception as exc:  # noqa: BLE001
                box["e"] = exc
            finally:
                done.set()

    def _call(self, func, *args, timeout=8.0):
        """把一条 MCI 操作排进播放线程并等结果（毫秒级，除了 open）。"""
        box, done = {}, threading.Event()
        self._queue.put((func, args, box, done))
        if not done.wait(timeout):
            return None
        if "e" in box:
            return None
        return box.get("r")

    # ---------- 内部（只在播放线程里跑） ----------

    def _do_open(self, url):
        self._close_raw()
        code = 0
        for device in ("mpegvideo", "waveaudio"):
            code, _ = _mci(f'open "{url}" type {device} alias {self.alias}')
            if code == 0:
                self._opened = True
                self.url = url
                _, value = _mci(f"status {self.alias} length")
                try:
                    self._length = int(value)
                except (TypeError, ValueError):
                    self._length = 0
                return True, ""
        return False, _err_text(code)

    def _close_raw(self):
        if self._opened:
            try:
                _mci(f"stop {self.alias}")
                _mci(f"close {self.alias}")
            except Exception:  # noqa: BLE001
                pass
        self._opened = False
        self._length = 0

    # ---------- 对外接口 ----------

    @property
    def opened(self):
        return self._opened

    @property
    def length(self):
        return self._length

    def open(self, url):
        """打开地址。可能阻塞数秒（网络），调用方自己丢后台线程。返回 (ok, 错误文本)。"""
        safe = url.replace('"', "%22").replace(" ", "%20")
        result = self._call(self._do_open, safe, timeout=90.0)
        if result is None:
            return False, "打开超时"
        return result

    def close(self):
        self._call(self._close_raw, timeout=5.0)

    def play(self):
        return bool(self._opened) and self._call(
            lambda: _mci(f"play {self.alias}")[0] == 0) is True

    def pause(self):
        return bool(self._opened) and self._call(
            lambda: _mci(f"pause {self.alias}")[0] == 0) is True

    def resume(self):
        return bool(self._opened) and self._call(
            lambda: _mci(f"resume {self.alias}")[0] == 0) is True

    def stop(self):
        if not self._opened:
            return False

        def _stop():
            _mci(f"stop {self.alias}")
            _mci(f"seek {self.alias} to start")
            return True

        return self._call(_stop) is True

    def position(self):
        if not self._opened:
            return 0

        def _pos():
            code, value = _mci(f"status {self.alias} position")
            try:
                return int(value) if code == 0 else 0
            except (TypeError, ValueError):
                return 0

        return self._call(_pos) or 0

    def mode(self):
        if not self._opened:
            return "closed"
        value = self._call(lambda: _mci(f"status {self.alias} mode")[1])
        return value or "unknown"

    def finished(self):
        """轮询不一定撞到结尾，所以用「停住且到尾巴」判断。"""
        if self.mode() != "stopped":
            return False
        if self._length <= 0:
            return True
        return self.position() >= self._length - 800


def clock(ms):
    """毫秒转 m:ss。"""
    total = max(0, int(ms)) // 1000
    return f"{total // 60}:{total % 60:02d}"


PLAYABLE_SUFFIXES = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".oga", ".flac", ".opus")


def looks_playable(url):
    """粗判是不是可以直接流式播放的音频直链。"""
    if not url:
        return False
    path = url.split("?", 1)[0].split("#", 1)[0].lower()
    return path.endswith(PLAYABLE_SUFFIXES)
