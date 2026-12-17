# -*- coding: utf-8 -*-
"""下载管理页面：列出所有通过「懒人爬虫助手」下载的文件 / 任务。

- 顶部「全部 / 下载中 / 视频 / 书籍 / 音频」筛选 + 汇总（条数、完成数、占用空间）
- 每行：模块图标块、文件名 / 标题、模块 · 大小 · 时间 · 保存路径、状态
  - 已完成：打开文件 / 打开所在文件夹 / 删除（连文件一起删，先确认）
  - 下载中：进度条 + 百分比 + 取消
  - 失败 / 已取消 / 文件已不见：重试 / 移除记录
- 记录来自 downloads.py（engines.download_to 每次下载自动登记）
"""
import os
import subprocess
import time
import tkinter as tk
from tkinter import messagebox

import downloads
from ui_kit import (
    BG, BORDER, CARD_BG, SUB, TEXT, RoundButton, ScrollFrame, _clip, accent_of, icon_of,
    label, scale_of, topbar, wash,
)

FILTERS = (("all", "全部"), ("active", "下载中"), ("video", "视频"), ("book", "书籍"), ("audio", "音频"))
STATUS_COLOR = {"done": "#16A34A", "failed": "#C2410C", "cancelled": "#9CA3AF",
                "downloading": "#3B6FF6"}


def _fmt_size(n):
    try:
        n = float(n or 0)
    except (TypeError, ValueError):
        return "--"
    if n <= 0:
        return "0 B"
    if n >= 1024 * 1024 * 1024:
        return f"{n / 1073741824:.2f} GB"
    if n >= 1024 * 1024:
        return f"{n / 1048576:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.0f} KB"
    return f"{int(n)} B"


def _fmt_time(ts):
    try:
        return time.strftime("%m-%d %H:%M", time.localtime(float(ts)))
    except Exception:  # noqa: BLE001
        return ""


class DownloadRow(tk.Frame):
    """下载列表里的一行（白底圆角感卡片）。"""

    def __init__(self, master, rec, handlers, scale):
        self.s = scale
        self.rec = rec
        self.handlers = handlers
        s = scale
        mod = rec.get("module") or "video"
        accent = accent_of(mod)
        super().__init__(master, bg=CARD_BG, highlightthickness=1,
                         highlightbackground=BORDER)
        self.accent = accent
        self._hover = False

        # ---- 左侧模块图标块 ----
        self.icon_box = tk.Canvas(self, width=int(40 * s), height=int(40 * s), bg=CARD_BG,
                                  highlightthickness=0, bd=0)
        self.icon_box.pack(side="left", padx=(int(12 * s), int(10 * s)), pady=int(10 * s))
        self._draw_icon()

        # ---- 右侧状态与按钮（先占住右边，避免被长文件名挤掉） ----
        self.right = tk.Frame(self, bg=CARD_BG)
        self.right.pack(side="right", padx=(int(8 * s), int(12 * s)), pady=int(8 * s))

        status = rec.get("status", "")
        exists = bool(rec.get("exists", True))

        # 状态行
        top = tk.Frame(self.right, bg=CARD_BG)
        top.pack(anchor="e")
        self.status_label = label(top, "", size=9, bold=True, fg=STATUS_COLOR.get(status, SUB),
                                  bg=CARD_BG)
        self.status_label.pack(side="right")
        self.progress = None
        if status == "downloading":
            self.progress = tk.Canvas(top, width=int(130 * s), height=int(12 * s), bg=CARD_BG,
                                      highlightthickness=0, bd=0)
            self.progress.pack(side="right", padx=(0, int(8 * s)))
            self.progress.bind("<Configure>", lambda _e: self._draw_progress())
            self._progress_ratio = 0.0

        # 按钮行
        btns = tk.Frame(self.right, bg=CARD_BG)
        btns.pack(anchor="e", pady=(int(6 * s), 0))
        if status == "downloading":
            self._btn(btns, "取消", lambda: self.handlers["cancel"](rec), primary=False)
        elif status == "done" and exists:
            self._btn(btns, "打开", lambda: self.handlers["open"](rec), primary=True)
            self._btn(btns, "文件夹", lambda: self.handlers["folder"](rec), primary=False)
            self._btn(btns, "删除", lambda: self.handlers["delete"](rec), primary=False, danger=True)
        elif status == "done" and not exists:
            self._btn(btns, "重试", lambda: self.handlers["retry"](rec), primary=True)
            self._btn(btns, "移除", lambda: self.handlers["remove"](rec), primary=False)
        else:  # failed / cancelled
            self._btn(btns, "重试", lambda: self.handlers["retry"](rec), primary=True)
            self._btn(btns, "移除", lambda: self.handlers["remove"](rec), primary=False)

        # ---- 中间文字 ----
        self.text = tk.Frame(self, bg=CARD_BG)
        self.text.pack(side="left", fill="both", expand=True, pady=int(10 * s))
        self.text.bind("<Configure>", self._on_text_resize)

        title = rec.get("filename") or rec.get("title") or "未命名"
        self._title_raw = title
        self.title_label = label(self.text, "", size=10, bold=True, fg=TEXT, bg=CARD_BG)
        self.title_label.pack(anchor="w", fill="x")

        meta = [downloads.MODULE_NAMES.get(mod, mod)]
        if status == "done" and exists:
            meta.append(_fmt_size(rec.get("size")))
        if status in ("failed", "cancelled") and rec.get("error"):
            meta.append(str(rec["error"]))
        if rec.get("created"):
            meta.append(_fmt_time(rec["created"]))
        self._sub_raw = " · ".join(meta)
        self.sub_label = label(self.text, "", size=8, fg=SUB, bg=CARD_BG)
        self.sub_label.pack(anchor="w", fill="x", pady=(int(3 * s), 0))

        path = rec.get("path") or rec.get("dir") or rec.get("url") or ""
        if rec.get("url") and not rec.get("path"):
            path = rec.get("url")
        self._path_raw = path
        self.path_label = label(self.text, "", size=8, fg="#9CA3AF", bg=CARD_BG)
        self.path_label.pack(anchor="w", fill="x", pady=(int(2 * s), 0))

        self._apply_status(status, exists)
        self._bind_hover(self)

    def _btn(self, parent, text, cmd, primary=False, danger=False):
        accent = "#C2410C" if danger else self.accent
        b = RoundButton(parent, text, cmd, primary=primary, accent=accent, bg=CARD_BG,
                        height=28, pad_x=10)
        b.pack(side="left", padx=(int(4 * self.s), 0))
        return b

    def _draw_icon(self):
        from ui_kit import _rrect  # noqa: PLC0415
        cv = self.icon_box
        s = self.s
        u = int(40 * s)
        cv.delete("all")
        _rrect(cv, 1, 1, u - 1, u - 1, int(11 * s), fill=wash(self.accent, 0.88),
               outline=wash(self.accent, 0.74), width=1)
        cv.create_text(u / 2, u / 2, text=icon_of(self.rec.get("module") or "video"),
                       font=("Segoe MDL2 Assets", int(15 * s / 1.6)), fill=self.accent)

    def _apply_status(self, status, exists):
        if status == "downloading":
            self.update_progress(self.rec.get("done", 0), self.rec.get("total", 0))
        elif status == "done" and exists:
            self.status_label.configure(text="已完成", fg="#16A34A")
        elif status == "done" and not exists:
            self.status_label.configure(text="文件已不见", fg="#9CA3AF")
        elif status == "cancelled":
            self.status_label.configure(text="已取消", fg="#9CA3AF")
        else:
            self.status_label.configure(text="下载失败", fg="#C2410C")

    def update_progress(self, done, total):
        """更新下载中任务的进度（由 DownloadsView 每 400ms 调一次）。"""
        done = int(done or 0)
        total = int(total or 0)
        self.rec["done"], self.rec["total"] = done, total
        if total > 0:
            pct = max(0, min(100, int(done * 100 / total)))
            self._progress_ratio = done / float(total)
            self.status_label.configure(text=f"下载中 {pct}% · {_fmt_size(done)}", fg=self.accent)
        else:
            self._progress_ratio = 0.0
            self.status_label.configure(text=f"下载中 · {_fmt_size(done)}", fg=self.accent)
        self._draw_progress()

    def _draw_progress(self):
        cv = self.progress
        if cv is None:
            return
        cv.delete("all")
        w, h = cv.winfo_width(), cv.winfo_height()
        if w <= 4 or h <= 2:
            return
        from ui_kit import _rrect  # noqa: PLC0415
        bar_h = max(4, int(5 * self.s))
        y1 = (h - bar_h) / 2
        y2 = y1 + bar_h
        r = bar_h / 2
        _rrect(cv, 0, y1, w, y2, r, fill=wash(self.accent, 0.80), outline="")
        ratio = max(0.0, min(1.0, getattr(self, "_progress_ratio", 0.0)))
        if ratio > 0:
            _rrect(cv, 0, y1, max(bar_h, w * ratio), y2, r, fill=self.accent, outline="")

    def _on_text_resize(self, event):
        width = max(60, event.width - int(4 * self.s))
        self.title_label.configure(
            text=_clip(self._title_raw, width, ("Microsoft YaHei UI", 10, "bold")))
        self.sub_label.configure(
            text=_clip(self._sub_raw, width, ("Microsoft YaHei UI", 8)))
        self.path_label.configure(
            text=_clip(self._path_raw, width, ("Microsoft YaHei UI", 8)))

    def _bind_hover(self, widget):
        widget.bind("<Enter>", lambda _e: self._set_hover(True), add="+")
        widget.bind("<Leave>", lambda _e: self._set_hover(False), add="+")
        for child in widget.winfo_children():
            if isinstance(child, (tk.Frame, tk.Label)):
                self._bind_hover(child)

    def _set_hover(self, hover):
        # 用 pointer 是否还在控件内来判断（避免子控件间移动时闪烁）
        try:
            x, y = self.winfo_pointerxy()
            inside = (0 <= x - self.winfo_rootx() < self.winfo_width()
                      and 0 <= y - self.winfo_rooty() < self.winfo_height())
        except tk.TclError:
            inside = hover
        self.configure(highlightbackground=self.accent if inside else BORDER)


class DownloadsView(tk.Frame):
    """「下载管理」页面。"""

    def __init__(self, master, app):
        super().__init__(master, bg=BG)
        self.app = app
        self.config = app.config
        self.s = app.scale
        self.accent = accent_of("video")
        self.filter = "all"
        self.rows = {}
        self._alive = True
        self._sig = None
        self._snap = []
        self._job = None
        self.filter_buttons = {}
        self._build()
        self.bind("<Destroy>", self._on_destroy)
        self.refresh()
        self._job = self.after(400, self._tick)

    # ---------- 界面 ----------

    def _build(self):
        s = self.s
        pad = int(24 * s)

        topbar(self, "下载管理", on_back=self.app.back_from_downloads,
               on_settings=self.app.show_settings, on_downloads=self.refresh, scale=s)

        row = tk.Frame(self, bg=BG)
        row.pack(fill="x", padx=pad, pady=(0, int(6 * s)))
        self.filter_host = tk.Frame(row, bg=BG)
        self.filter_host.pack(side="left")
        self.summary_label = label(row, "", size=9, fg=SUB, bg=BG)
        self.summary_label.pack(side="right")

        self.scroll = ScrollFrame(self, bg=BG)
        self.scroll.pack(fill="both", expand=True, padx=pad, pady=(int(2 * s), 0))
        self.host = self.scroll.inner

        foot = tk.Frame(self, bg=BG)
        foot.pack(fill="x", padx=pad, pady=(int(6 * s), int(14 * s)))
        self.hint_label = label(foot, "下载完成的任务可以打开文件、定位文件夹或连文件一起删除；失败 / 已取消的任务可以重试",
                                size=8, fg=SUB, bg=BG)
        self.hint_label.pack(side="left")
        self.status_label = label(foot, "", size=8, fg=SUB, bg=BG)
        self.status_label.pack(side="right")

    # ---------- 数据刷新 ----------

    def _signature(self, snap):
        return (
            self.filter,
            tuple((r["id"], r.get("status"), r.get("path", ""), r.get("filename", ""),
                   bool(r.get("exists")), r.get("error", "")) for r in snap),
        )

    def refresh(self):
        if not self._alive:
            return
        snap = downloads.snapshot()
        self._snap = snap
        self._sig = self._signature(snap)
        self._render(snap)
        try:
            self.scroll.canvas.yview_moveto(0.0)
        except Exception:  # noqa: BLE001
            pass

    def _tick(self):
        self._job = None
        if not self._alive:
            return
        try:
            snap = downloads.snapshot()
        except Exception:  # noqa: BLE001
            snap = self._snap
        if self._signature(snap) != self._sig:
            self._snap = snap
            self._sig = self._signature(snap)
            self._render(snap)
        else:
            self._update_progress(snap)
        try:
            self._job = self.after(400, self._tick)
        except tk.TclError:
            pass

    def _update_progress(self, snap):
        for rec in snap:
            row = self.rows.get(rec["id"])
            if row is not None and rec.get("status") == "downloading":
                try:
                    row.update_progress(rec.get("done", 0), rec.get("total", 0))
                except tk.TclError:
                    pass

    # ---------- 渲染 ----------

    def _render(self, snap):
        s = self.s
        counts = {"all": len(snap), "active": 0, "video": 0, "book": 0, "audio": 0}
        done_count, total_size = 0, 0
        for rec in snap:
            mod = rec.get("module") or "video"
            if mod in counts:
                counts[mod] += 1
            status = rec.get("status")
            if status == "downloading":
                counts["active"] += 1
            elif status == "done":
                done_count += 1
                if rec.get("exists"):
                    total_size += int(rec.get("size") or 0)

        # 筛选按钮
        for child in list(self.filter_host.winfo_children()):
            child.destroy()
        self.filter_buttons = {}
        for key, name in FILTERS:
            text = f"{name} {counts[key]}" if counts[key] else name
            btn = RoundButton(self.filter_host, text, lambda k=key: self._set_filter(k),
                              primary=(key == self.filter), accent=self.accent, height=30, pad_x=12)
            btn.pack(side="left", padx=(0, int(6 * s)))
            self.filter_buttons[key] = btn

        self.summary_label.configure(
            text=f"共 {len(snap)} 条记录 · 已完成 {done_count} · 占用 {_fmt_size(total_size)}")

        # 列表
        for child in list(self.host.winfo_children()):
            child.destroy()
        self.rows = {}
        shown = []
        for rec in snap:
            status = rec.get("status")
            mod = rec.get("module") or "video"
            if self.filter == "active" and status != "downloading":
                continue
            if self.filter in ("video", "book", "audio") and mod != self.filter:
                continue
            shown.append(rec)

        if not shown:
            if not snap:
                msg = ("还没有下载记录。\n"
                       "在视频 / 书籍 / 音频模块里点击资源下载后，这里会出现记录：\n"
                       "可以打开文件、打开所在文件夹、删除（连文件一起删），失败或取消的任务可以重试。\n"
                       "右上角的「圆圈 + 向下箭头」按钮就在每个页面的设置齿轮旁边。")
            elif self.filter == "active":
                msg = "现在没有正在下载的任务。"
            else:
                msg = "这个分类下还没有记录。"
            label(self.host, msg, size=9, fg=SUB, bg=BG, justify="left").pack(
                anchor="w", padx=int(10 * s), pady=int(22 * s))
            return

        handlers = {
            "open": self._open, "folder": self._folder, "delete": self._delete,
            "retry": self._retry, "cancel": self._cancel, "remove": self._remove,
        }
        for rec in shown:
            row = DownloadRow(self.host, rec, handlers, s)
            row.pack(fill="x", padx=int(4 * s), pady=int(4 * s))
            self.rows[rec["id"]] = row

    def _set_filter(self, key):
        if key == self.filter:
            return
        self.filter = key
        snap = downloads.snapshot()
        self._snap = snap
        self._sig = self._signature(snap)
        self._render(snap)
        try:
            self.scroll.canvas.yview_moveto(0.0)
        except Exception:  # noqa: BLE001
            pass

    # ---------- 操作 ----------

    def _say(self, text, color=None):
        try:
            self.status_label.configure(text=text, fg=color or SUB)
        except tk.TclError:
            pass

    def _open(self, rec):
        path = rec.get("path") or ""
        if not path or not os.path.exists(path):
            self._say("文件不存在，可能已被移动或删除", "#C2410C")
            return
        try:
            os.startfile(path)  # type: ignore[attr-defined]
            self._say(f"已用默认程序打开：{os.path.basename(path)}")
        except Exception as exc:  # noqa: BLE001
            self._say(f"打不开文件：{exc}", "#C2410C")

    def _folder(self, rec):
        path = rec.get("path") or ""
        folder = os.path.dirname(path) if path else (rec.get("dir") or "")
        if path and os.path.exists(path):
            try:
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
                self._say("已在资源管理器中定位文件")
                return
            except Exception:  # noqa: BLE001
                pass
        if folder and os.path.isdir(folder):
            try:
                os.startfile(folder)  # type: ignore[attr-defined]
                self._say("已打开下载文件夹")
            except Exception as exc:  # noqa: BLE001
                self._say(f"打不开文件夹：{exc}", "#C2410C")
        else:
            self._say("文件夹不存在", "#C2410C")

    def _delete(self, rec, ask=True):
        filename = rec.get("filename") or rec.get("title") or "文件"
        if ask:
            try:
                yes = messagebox.askyesno(
                    "删除文件",
                    f"会把磁盘上的文件一起删掉（不可恢复）：\n\n{filename}\n\n确定删除吗？",
                    parent=self.winfo_toplevel())
            except tk.TclError:
                yes = False
            if not yes:
                return
        ok, err = downloads.delete_record(rec["id"], delete_file=True)
        if not ok:
            self._say(err or "删除失败", "#C2410C")
            return
        self._say(f"已删除：{filename}")
        self.refresh()

    def _remove(self, rec):
        ok, err = downloads.remove_record_only(rec["id"])
        if not ok:
            self._say(err or "移除失败", "#C2410C")
            return
        self._say("已移除记录（文件未动）")
        self.refresh()

    def _retry(self, rec):
        ok, err = downloads.retry(rec["id"])
        if not ok:
            self._say(err or "重试失败", "#C2410C")
            return
        self._say("已重新开始下载…")
        self._snap = downloads.snapshot()
        self._sig = self._signature(self._snap)
        self._render(self._snap)

    def _cancel(self, rec):
        if downloads.cancel(rec["id"]):
            self._say("正在取消…")

    def _on_destroy(self, event=None):
        if event is None or event.widget is self:
            self._alive = False
            if self._job is not None:
                try:
                    self.after_cancel(self._job)
                except Exception:  # noqa: BLE001
                    pass
                self._job = None