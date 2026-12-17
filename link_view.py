# -*- coding: utf-8 -*-
"""视频模块「链接下载」频道：粘贴 B 站链接 → 解析视频信息 → 选清晰度 / 分P → 下载 mp4。

参考 PeanutDL 的 B 站下载页用法：复制分享链接 → 粘贴 → 获取 → 选清晰度下载。
这里不依赖任何第三方解析服务，直接调 B 站公开的 view / playurl 接口（durl 合流 mp4，带音频）。
"""
import queue
import threading
import time
import webbrowser
import tkinter as tk

import movies
from engines import download_to
from feedback import flash, play_done_sound
from movie_view import _make_photo, _safe_title
from ui_kit import (
    BG, SUB, TEXT, RoundButton, SearchBox, accent_of, channel_tabs, label, lighten,
    scale_of, topbar, wash,
)

LINK_HINT = "粘贴 B 站视频链接或分享文本，例如 https://www.bilibili.com/video/BV1xx… 或 b23.tv 短链"


def _clock(sec):
    sec = max(0, int(sec or 0))
    if sec >= 3600:
        return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"
    return f"{sec // 60}:{sec % 60:02d}"


def _mb(n):
    try:
        n = float(n or 0)
    except (TypeError, ValueError):
        return ""
    if n <= 0:
        return ""
    if n >= 1048576:
        return f"{n / 1048576:.0f} MB"
    return f"{n / 1024:.0f} KB"


class LinkView(tk.Frame):
    """视频模块的「链接下载」视图（B 站链接解析 + 多清晰度下载）。"""

    def __init__(self, master, app):
        super().__init__(master, bg=BG)
        self.app = app
        self.config = app.config
        self.accent = accent_of("video")
        self.s = app.scale
        self.video = None
        self.page_idx = 0
        self.options = None
        self.parsed_text = ""
        self.busy = False            # 正在解析链接 / 清晰度
        self.downloading = False
        self.queue = queue.Queue()
        self._alive = True
        self._gen = 0
        self._cover_photo = None
        self.quality_buttons = []
        self.part_buttons = {}
        self._build()
        self.bind("<Destroy>", self._on_destroy)
        self.after(120, self._poll)

    # ---------- 界面 ----------

    def _build(self):
        s = self.s
        pad = int(24 * s)

        topbar(self, "视频 · 链接下载", on_back=self.app.show_home,
               on_settings=self.app.show_settings, on_downloads=self.app.show_downloads,
               scale=s, accent=self.accent)

        tabs, self.tab_buttons = channel_tabs(
            self, [("libs", "素材库"), ("movies", "电影片库"), ("link", "链接下载")],
            "link", self._on_tab, accent=self.accent, scale=s,
            note="粘贴 B 站链接，解析视频信息与可选清晰度，点清晰度直接下载 mp4")
        tabs.pack(fill="x", padx=pad, pady=(0, int(8 * s)))

        # 输入行
        row = tk.Frame(self, bg=BG)
        row.pack(fill="x", padx=pad, pady=(int(2 * s), int(8 * s)))
        self.query_var = tk.StringVar()
        self.search = SearchBox(row, self.query_var, self.accent, LINK_HINT, bg=BG)
        self.search.pack(side="left", fill="x", expand=True)
        self.search.entry.bind("<Return>", lambda _e: self.start_parse())
        self.btn_parse = RoundButton(row, "解析链接", self.start_parse, primary=True,
                                     accent=self.accent)
        self.btn_parse.pack(side="left", padx=(int(8 * s), 0))

        # 解析结果卡片（默认隐藏）
        tint = wash(self.accent, 0.94)
        self.info_card = tk.Frame(self, bg=tint, highlightthickness=1,
                                  highlightbackground=wash(self.accent, 0.78))

        head = tk.Frame(self.info_card, bg=tint)
        head.pack(fill="x", padx=int(12 * s), pady=(int(10 * s), int(6 * s)))

        self.cover_box = tk.Canvas(head, width=int(120 * s), height=int(68 * s), bg=tint,
                                   highlightthickness=0, bd=0)
        self.cover_box.pack(side="left")
        self._show_cover_placeholder()

        texts = tk.Frame(head, bg=tint)
        texts.pack(side="left", fill="x", expand=True, padx=(int(12 * s), 0))
        self.title_label = label(texts, "", size=12, bold=True, fg=TEXT, bg=tint,
                                 justify="left")
        self.title_label.pack(fill="x", anchor="w")
        self.meta_label = label(texts, "", size=8, fg=SUB, bg=tint)
        self.meta_label.pack(fill="x", anchor="w", pady=(int(3 * s), 0))
        self.desc_label = label(texts, "", size=8, fg="#9CA3AF", bg=tint)
        self.desc_label.pack(fill="x", anchor="w", pady=(int(2 * s), 0))

        side = tk.Frame(head, bg=tint)
        side.pack(side="right", anchor="n")
        self.btn_open = RoundButton(side, "浏览器打开", self._open_in_browser,
                                    accent=self.accent, bg=tint, height=30, pad_x=10)
        self.btn_open.pack(side="top")
        self.bvid_label = label(side, "", size=8, fg="#9CA3AF", bg=tint)
        self.bvid_label.pack(side="top", anchor="e", pady=(int(4 * s), 0))

        # 分 P 行（多 P 视频才显示）
        self.part_row = tk.Frame(self.info_card, bg=tint)
        self.part_hint = label(self.part_row, "分P", size=8, fg="#9CA3AF", bg=tint)
        self.part_hint.pack(side="left", padx=(0, int(6 * s)))
        self.part_host = tk.Frame(self.part_row, bg=tint)
        self.part_host.pack(side="left")

        # 清晰度行
        self.quality_row = tk.Frame(self.info_card, bg=tint)
        label(self.quality_row, "清晰度", size=8, fg="#9CA3AF", bg=tint).pack(
            side="left", padx=(0, int(6 * s)))
        self.quality_host = tk.Frame(self.quality_row, bg=tint)
        self.quality_host.pack(side="left")
        self.quality_tip = label(self.quality_row, "", size=8, fg="#9CA3AF", bg=tint)
        self.quality_tip.pack(side="right")
        self.quality_row.pack(fill="x", padx=int(12 * s), pady=(0, int(10 * s)))

        # 主体提示区
        self.body = tk.Frame(self, bg=BG)
        self.body.pack(fill="both", expand=True, padx=pad, pady=(int(10 * s), 0))
        self.placeholder = label(
            self.body,
            "把 B 站视频链接或分享文本粘贴到上面的输入框，点「解析链接」。\n"
            "支持 bilibili.com/video/BV…、b23.tv 短链、BV 号 / av 号；解析后可选分 P 与清晰度，点清晰度直接下载到视频目录。\n"
            "清晰度范围取决于 B 站对未登录用户开放的档位（常见为 720P / 360P）；更高画质需要登录态，本工具不做破解。",
            size=9, fg=SUB, bg=BG, justify="left")
        self.placeholder.pack(anchor="nw", pady=int(14 * s))

        # 底部
        foot = tk.Frame(self, bg=BG)
        foot.pack(fill="x", padx=pad, pady=(int(6 * s), int(14 * s)))
        self.hint_label = label(foot, "下载的是 B 站公开的 mp4 合流（自带声音），文件名取视频标题，存到视频下载目录",
                                size=8, fg=SUB, bg=BG)
        self.hint_label.pack(side="left")
        self.status_label = label(foot, "", size=8, fg=SUB, bg=BG)
        self.status_label.pack(side="right")

    def _show_cover_placeholder(self):
        from ui_kit import _rrect, icon_of
        s = self.s
        w, h = int(120 * s), int(68 * s)
        cv = self.cover_box
        cv.delete("all")
        _rrect(cv, 1, 1, w - 1, h - 1, int(10 * s), fill=wash(self.accent, 0.86),
               outline=wash(self.accent, 0.74), width=1)
        cv.create_text(w / 2, h / 2, text=icon_of("video"),
                       font=("Segoe MDL2 Assets", int(22 * s / 1.6)), fill=self.accent)

    # ---------- 事件 ----------

    def _on_tab(self, tid):
        if tid == "libs":
            self.app.show_module("video")
        elif tid == "movies":
            self.app.show_movies()

    def _proxy(self):
        return self.config.crawl.get("proxy", "")

    def _show_info_card(self):
        self.info_card.pack(fill="x", padx=int(24 * self.s), pady=(0, int(4 * self.s)),
                            before=self.body)

    def _hide_info_card(self):
        try:
            self.info_card.pack_forget()
        except tk.TclError:
            pass

    # ---------- 解析链接 ----------

    def start_parse(self):
        if self.busy:
            return
        raw = self.query_var.get().strip()
        if raw == LINK_HINT:
            raw = ""
        if not raw:
            self.status_label.configure(text="先粘贴 B 站视频链接", fg="#C2410C")
            return
        self.busy = True
        self._gen += 1
        gen = self._gen
        self.parsed_text = raw
        self.video = None
        self.options = None
        self.placeholder.configure(text="正在解析链接…")
        self.status_label.configure(text="正在解析链接…", fg=SUB)
        self.hint_label.configure(text="支持的格式：bilibili.com/video/BV…、b23.tv 短链、BV 号 / av 号、包含链接的分享文本")

        def work():
            try:
                bvid, err = movies.resolve_bilibili_link(raw, proxy=self._proxy())
                if not bvid:
                    self.queue.put(("info", (gen, None, err)))
                    return
                info = movies.bilibili_video_info(bvid, proxy=self._proxy())
                self.queue.put(("info", (gen, info, "")))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("info", (gen, None, movies._short(exc))))

        threading.Thread(target=work, daemon=True).start()

    def _on_info(self, gen, info, err):
        if gen != self._gen:
            return
        if err or not info:
            self.busy = False
            self._hide_info_card()
            self.placeholder.configure(text=f"解析失败：{err or '未知错误'}")
            self.status_label.configure(text="解析失败", fg="#C2410C")
            return
        self.video = info
        self.page_idx = 0
        self._render_info()
        self.placeholder.configure(text="正在查询可选清晰度…")
        self.status_label.configure(text="正在查询清晰度…", fg=SUB)
        self._load_options()

    def _render_info(self):
        v = self.video
        self._show_info_card()
        self.title_label.configure(text=v.get("title") or "（无标题）")
        self.meta_label.configure(text=self._meta_text())
        self.desc_label.configure(text=v.get("desc") or "")
        self.bvid_label.configure(text=v.get("bvid") or "")
        self._show_cover_placeholder()
        if v.get("pic"):
            threading.Thread(target=self._cover_worker, args=(v["pic"],), daemon=True).start()
        self._render_parts()
        self._clear_children(self.quality_host)
        self.quality_buttons = []
        self.quality_tip.configure(text="")

    def _meta_text(self):
        v = self.video or {}
        pages = v.get("pages") or []
        dur = v.get("duration") or 0
        extra = []
        if len(pages) > 1:
            dur = pages[self.page_idx].get("duration") or dur
            extra.append(f"P{self.page_idx + 1}/{len(pages)}")
        parts = [p for p in (v.get("owner"), _clock(dur), *extra, v.get("bvid")) if p]
        return " · ".join(parts)

    def _render_parts(self):
        """分 P 选择：一行最多放 8 个，多了用「上一组 / 下一组」翻。"""
        if not self.video:
            return
        pages = self.video.get("pages") or []
        s = self.s
        self._clear_children(self.part_host)
        self.part_buttons = {}
        if len(pages) <= 1:
            try:
                self.part_row.pack_forget()
            except tk.TclError:
                pass
            return
        tint = wash(self.accent, 0.94)
        group = 5
        start = (self.page_idx // group) * group
        end = min(len(pages), start + group)
        self.part_hint.configure(text=f"分P（共 {len(pages)}）")
        if start > 0:
            RoundButton(self.part_host, "‹ 上一组", lambda: self._select_page(start - 1),
                        accent=self.accent, bg=tint, height=28, pad_x=8).pack(
                side="left", padx=(0, int(4 * s)))
        for i in range(start, end):
            page = pages[i]
            text = f"P{page.get('page', i + 1)} {page.get('part', '')}".strip()
            if len(text) > 9:
                text = text[:8] + "…"
            btn = RoundButton(self.part_host, text,
                              lambda idx=i: self._select_page(idx),
                              primary=(i == self.page_idx), accent=self.accent,
                              bg=tint, height=28, pad_x=8)
            btn.pack(side="left", padx=(0, int(4 * s)))
            self.part_buttons[i] = btn
        if end < len(pages):
            RoundButton(self.part_host, f"下一组 › {end + 1}-{min(len(pages), end + group)}",
                        lambda: self._select_page(end),
                        accent=self.accent, bg=tint, height=28, pad_x=8).pack(
                side="left", padx=(0, int(4 * s)))
        if not self.part_row.winfo_ismapped():
            self.part_row.pack(fill="x", padx=int(12 * s), pady=(0, int(2 * s)),
                               before=self.quality_row)

    def _cover_worker(self, url):
        data = movies.fetch_cover(url, proxy=self._proxy())
        self.queue.put(("cover", data))

    def _on_cover(self, data):
        if not data:
            return
        s = self.s
        photo = _make_photo(data, int(120 * s), int(68 * s), int(10 * s), BG)
        if photo is None:
            return
        try:
            self._cover_photo = photo
            w, h = int(120 * s), int(68 * s)
            self.cover_box.delete("all")
            self.cover_box.create_image(w / 2, h / 2, image=photo)
        except tk.TclError:
            pass

    def _clear_children(self, widget):
        for child in list(widget.winfo_children()):
            child.destroy()

    def _select_page(self, idx):
        if self.busy or not self.video:
            return
        pages = self.video.get("pages") or []
        if idx < 0 or idx >= len(pages) or idx == self.page_idx:
            return
        self.page_idx = idx
        self._render_parts()
        self.meta_label.configure(text=self._meta_text())
        self._clear_children(self.quality_host)
        self.quality_buttons = []
        self._load_options()

    # ---------- 清晰度 ----------

    def _load_options(self):
        v = self.video
        if not v:
            return
        pages = v.get("pages") or []
        cid = pages[self.page_idx]["cid"] if pages else v.get("cid")
        bvid = v.get("bvid")
        gen = self._gen
        page_idx = self.page_idx
        self.busy = True
        self.options = None
        self.quality_tip.configure(text="正在查询…")
        self.status_label.configure(text="正在查询清晰度…", fg=SUB)

        def work():
            try:
                opts = movies.bilibili_play_options(bvid, cid, proxy=self._proxy())
                self.queue.put(("options", (gen, page_idx, opts, "")))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("options", (gen, page_idx, None, movies._short(exc))))

        threading.Thread(target=work, daemon=True).start()

    def _on_options(self, gen, page_idx, opts, err):
        if gen != self._gen or page_idx != self.page_idx:
            return
        self.busy = False
        if err or not opts:
            self.quality_tip.configure(text="")
            self.placeholder.configure(text=f"查询清晰度失败：{err or '未知错误'}\n可以点右上角「浏览器打开」到 B 站网页里看")
            self.status_label.configure(text="查询清晰度失败", fg="#C2410C")
            return
        self.options = opts
        self.placeholder.configure(text="点上面任意一个清晰度按钮就能开始下载 mp4。")
        self._render_qualities(opts)
        v = self.video
        self.status_label.configure(text=f"解析成功 · {v.get('title', '')[:24]} · {len(opts['qualities'])} 档清晰度", fg=SUB)
        self.hint_label.configure(text="下载的是 B 站公开的 mp4 合流（自带声音），文件名取视频标题，存到视频下载目录")

    def _render_qualities(self, opts):
        s = self.s
        self._clear_children(self.quality_host)
        self.quality_buttons = []
        tint = wash(self.accent, 0.94)
        best = opts.get("best")
        for q in opts.get("qualities") or []:
            qn, desc = q["qn"], q["desc"]
            # 标出实际能拿到的最高一档
            text = f"{desc} ★" if qn == best else desc
            btn = RoundButton(self.quality_host, text,
                              lambda n=qn, d=desc: self._download(n, d),
                              primary=(qn == best), accent=self.accent, bg=tint,
                              height=30, pad_x=12)
            btn.pack(side="left", padx=(0, int(6 * s)))
            self.quality_buttons.append(btn)
        size = _mb(opts.get("size"))
        self.quality_tip.configure(
            text=(f"最高 {size} ★ · " if size else "★ ") + "点一下就下载 mp4")

    # ---------- 下载 ----------

    def _download(self, qn, desc):
        if self.busy or self.downloading or not self.video:
            return
        v = self.video
        pages = v.get("pages") or []
        page = pages[self.page_idx] if pages else {"cid": v.get("cid"), "page": 1, "part": ""}
        self.downloading = True
        self.placeholder.configure(text=f"正在解析「{desc}」的下载地址…")
        self.status_label.configure(text=f"解析 {desc} 下载地址…", fg=SUB)
        gen = self._gen
        bvid = v["bvid"]

        def work():
            try:
                info = movies.bilibili_play_url(bvid, proxy=self._proxy(), qn=qn,
                                                cid=page.get("cid"), title=v.get("title", ""))
                self.queue.put(("dl_url", (gen, info, desc, page)))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("dl_err", (gen, movies._short(exc))))

        threading.Thread(target=work, daemon=True).start()

    def _filename_for(self, info, page):
        v = self.video or {}
        title = _safe_title(info.get("title") or v.get("title") or "video")
        if len(v.get("pages") or []) > 1:
            part = _safe_title(page.get("part") or "", 40)
            title = f"{title} - P{page.get('page', 1)} {part}".strip()
        return _safe_title(title) + ".mp4"

    def _on_dl_url(self, gen, info, desc, page):
        if gen != self._gen:
            return
        folder = self.config.download_dir_for("video")
        filename = self._filename_for(info, page)
        actual = {120: "4K", 80: "1080P", 64: "720P", 32: "480P", 16: "360P"}.get(
            int(info.get("quality") or 0), f"qn{info.get('quality')}")
        size = _mb(info.get("size"))
        self.placeholder.configure(text=f"正在下载（{actual} · {size or '大小未知'}）：{filename}")
        self.status_label.configure(text=f"下载中（{actual}）→ " + folder, fg=SUB)
        self.hint_label.configure(text="正在下载 mp4，进度慢可以去设置里换个视频下载目录")

        def done(path, error):
            self.queue.put(("dl_done", (gen, path, error, filename, actual)))

        download_to(info["url"], folder, done, referer=info.get("referer", ""), filename=filename,
                    module="video", title=filename[:-4] if filename.lower().endswith(".mp4") else filename)

    def _on_dl_done(self, gen, path, error, filename, actual):
        if gen != self._gen:
            return
        self.downloading = False
        if error is not None:
            self.placeholder.configure(text=f"「{filename}」下载失败：{error}")
            self.status_label.configure(text="下载失败", fg="#C2410C")
            return
        play_done_sound()
        flash(self.status_label, "fg", self.accent, "#16A34A", times=6, interval=110)
        self.placeholder.configure(text=f"已下载（{actual}）：{filename}\n保存位置：{path}")
        self.hint_label.configure(text=f"已保存：{path}")
        self.status_label.configure(text=f"下载完成 · {actual}", fg="#16A34A")

    def _open_in_browser(self):
        if self.video and self.video.get("url"):
            webbrowser.open(self.video["url"])

    # ---------- 事件循环 ----------

    def _poll(self):
        if not self._alive:
            return
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "info":
                    self._on_info(*payload)
                elif kind == "cover":
                    self._on_cover(payload)
                elif kind == "options":
                    self._on_options(*payload)
                elif kind == "dl_url":
                    self._on_dl_url(*payload)
                elif kind == "dl_err":
                    gen, msg = payload
                    if gen == self._gen:
                        self.downloading = False
                        self.placeholder.configure(text=f"取下载地址失败：{msg}")
                        self.status_label.configure(text="取下载地址失败", fg="#C2410C")
                elif kind == "dl_done":
                    self._on_dl_done(*payload)
        except queue.Empty:
            pass
        except tk.TclError:
            return
        try:
            self.after(120, self._poll)
        except tk.TclError:
            pass

    def _on_destroy(self, event=None):
        if event is None or event.widget is self:
            self._alive = False