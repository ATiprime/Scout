# -*- coding: utf-8 -*-
"""交互反馈：下载完成时的闪光动画与提示音。"""

import threading


def play_done_sound():
    """播放两声上扬的短提示音；失败则退回系统提示音。"""
    def _run():
        try:
            import winsound
            winsound.Beep(880, 90)
            winsound.Beep(1320, 150)
        except Exception:  # noqa: BLE001
            try:
                import winsound
                winsound.MessageBeep(0x00000040)  # MB_ICONASTERISK
            except Exception:  # noqa: BLE001
                pass

    threading.Thread(target=_run, daemon=True).start()


def flash(widget, attr_color, accent, light, times=6, interval=110, on_end=None):
    """让某个控件的颜色在「主色」和「亮主色」之间闪几次，用于下载完成提醒。

    widget: 任意 tk 控件；attr_color: 需要闪的属性，如 "fg" 或 "bg"。
    """
    def _step(index):
        if index >= times:
            widget.configure(**{attr_color: accent})
            if on_end:
                on_end()
            return
        widget.configure(**{attr_color: light if index % 2 == 0 else accent})
        widget.after(interval, lambda: _step(index + 1))

    _step(0)
