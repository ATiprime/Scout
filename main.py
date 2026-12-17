# -*- coding: utf-8 -*-
"""懒人爬虫助手 —— 程序入口。"""
import ctypes
import sys
import tkinter as tk
from tkinter import ttk

from app import CrawlerApp
from ui_kit import ACCENTS


def _enable_dpi_awareness():
    """开启高 DPI 感知，避免 125%/150% 缩放系统下窗口被放大出屏。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass


def _apply_theme(root):
    """浅色主题：白底、无重边框，尺寸随系统缩放等比放大。"""
    style = ttk.Style(root)
    for theme in ("clam", "default", "vista"):
        try:
            style.theme_use(theme)
            break
        except Exception:  # noqa: BLE001
            continue
    try:
        scale = float(root.tk.call("tk", "scaling")) / (96.0 / 72.0)
    except Exception:  # noqa: BLE001
        scale = 1.0
    scale = max(1.0, min(3.0, scale))

    style.configure("TNotebook.Tab", padding=(int(16 * scale), int(7 * scale)),
                    font=("Microsoft YaHei UI", 10))

    # 浅色滚动条（设置页与资源列表共用）
    style.configure("Light.Vertical.TScrollbar", background="#D8DBE2", troughcolor="#F5F6F8",
                    bordercolor="#F5F6F8", arrowcolor="#7A808C",
                    lightcolor="#D8DBE2", darkcolor="#D8DBE2", width=int(8 * scale))
    style.map("Light.Vertical.TScrollbar", background=[("active", "#B9BEC9")])

    # 每个模块一条主色进度条（备用，供后续接入真实下载时使用）
    for key, color in ACCENTS.items():
        style.configure(
            f"Accent{key}.Horizontal.TProgressbar",
            troughcolor="#EAECF1", background=color, bordercolor="#EAECF1",
            lightcolor=color, darkcolor=color, borderwidth=0, thickness=int(4 * scale),
        )


def main():
    _enable_dpi_awareness()
    # 调试用：--module=video|book|audio|movies / --settings 直接打开对应页面；
    # --crawl 进入后自动采集；--search=关键词 进入后自动搜一次（自测截图用）
    start = None
    auto_crawl = False
    auto_search = ""
    for arg in sys.argv[1:]:
        if arg.startswith("--module="):
            start = arg.split("=", 1)[1]
        elif arg == "--settings":
            start = "settings"
        elif arg == "--crawl":
            auto_crawl = True
        elif arg.startswith("--search="):
            auto_search = arg.split("=", 1)[1]
    root = tk.Tk()
    root.option_add("*Font", ("Microsoft YaHei UI", 9))
    _apply_theme(root)
    app = CrawlerApp(root, start, auto_crawl=auto_crawl)
    if auto_search:
        def kick():
            view = app._view
            if view is not None and (hasattr(view, "query_var") or hasattr(view, "query")):
                try:
                    var = getattr(view, "query_var", None) or getattr(view, "query")
                    var.set(auto_search)
                    if hasattr(view, "start_search"):
                        view.start_search()
                    elif hasattr(view, "start_parse"):
                        view.start_parse()
                    elif hasattr(view, "start_crawl"):
                        view.start_crawl()
                except Exception:  # noqa: BLE001
                    pass
        root.after(900, kick)
    root.mainloop()


if __name__ == "__main__":
    main()

