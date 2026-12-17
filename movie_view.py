# -*- coding: utf-8 -*-
"""视频模块「电影片库」频道：豆瓣电影榜单 / 搜索（海报卡片网格）+ B 站免费片源。

- 片库：豆瓣高分榜 / 热门电影 / 最新上映 / 华语电影，或直接搜片名
- 点一张电影卡片 → 自动去 B 站按片名搜免费片源（含正片 / 完整版 / 解说等，按「像正片的程度」排序）
- 片源卡片：右下角 ▶ 用浏览器播放（B 站网页），点卡片本身下载 mp4 到视频目录
"""
import io
import os
import queue
import re
import threading
import time
import webbrowser
import tkinter as tk

import movies
from engines import download_to
from feedback import flash, play_done_sound
from ui_kit import (
    BG, BORDER, CARD_BG, SHADOW, SUB, TEXT, RoundButton, ScrollFrame, SearchBox, StoreCard,
    _clip, _rrect, accent_of, channel_tabs, icon_of, label, lighten, scale_of, topbar, wash,
)

try:  # 封面图：Pillow 生成圆角缩略图；没有 Pillow 时自动退回占位图
    from PIL import Image, ImageDraw, ImageTk
except Exception:  # noqa: BLE001
    Image = ImageDraw = ImageTk = None

SEARCH_HINT = "搜索电影名，例如：流浪地球 / 黑客帝国"
POSTER_W, POSTER_H = 86, 124


def _fmt_duration(text):
    return str(text or "")


def _safe_title(title, limit=70):
    text = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", title or "")
    return (" ".join(text.split()).strip(" .")[:limit] or "video").strip(" .")


def _make_photo(data, w, h, radius, bg_hex="#FFFFFF"):
    """封面 bytes → 圆角 JPEG → PhotoImage（必须主线程调用）。"""
    if Image is None or ImageTk is None or not data:
        return None
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
        sw, sh = img.size
        if sw <= 0 or sh <= 0:
            return None
        target = w / float(h)
        ratio = sw / float(sh)
        if ratio > target:            # 太宽：左右裁
            new_w = int(sh * target)
            left = (sw - new_w) // 2
            img = img.crop((left, 0, left + new_w, sh))
        else:                          # 太高：上下裁
            new_h = int(sw / target)
            top = max(0, (sh - new_h) // 3)
            img = img.crop((0, top, sw, top + new_h))
        resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", 1)
        img = img.resize((w, h), resample)
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
        canvas = Image.new("RGB", (w, h), bg_hex)
        canvas.paste(img, (0, 0), mask)
        return ImageTk.PhotoImage(canvas)
    except Exception:  # noqa: BLE001
        return None


class MovieCard(tk.Canvas):
    """电影海报卡片：左侧圆角海报，右侧片名 / 年份 / 类型 / 评分 / 主演。"""

    def __init__(self, master, movie, accent, command, height=150):
        self.scale = scale_of(master)
        s = self.scale
        super().__init__(master, bg=BG, highlightthickness=0, bd=0, cursor="hand2",
                         width=int(268 * s), height=int(height * s))
        self.movie = movie
        self.accent = accent
        self.command = command
        self.photo = None
        self._hover = False
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", lambda _e: self._enter())
        self.bind("<Leave>", lambda _e: self._leave())
        self.bind("<Button-1>", lambda _e: self.command())

    def _enter(self):
        self._hover = True
        self._draw()

    def _leave(self):
        self._hover = False
        self._draw()

    def set_photo(self, photo):
        self.photo = photo
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 4 or h <= 4:
            return
        s = self.scale
        a = self.accent
        r = int(14 * s)
        m = self.movie

        _rrect(self, 2, 4, w - 3, h - 1, r, fill=SHADOW, outline="")
        _rrect(self, 2, 2, w - 3, h - 4, r, fill=CARD_BG,
               outline=a if self._hover else BORDER, width=1)

        pad = int(13 * s)
        pw, ph = int(POSTER_W * s), int(POSTER_H * s)
        px = pad
        py = int(2 + max(4, (h - 4 - ph) // 2))

        if self.photo is not None:
            self.create_image(px + pw / 2, py + ph / 2, image=self.photo)
        else:
            _rrect(self, px, py, px + pw, py + ph, int(10 * s),
                   fill=wash(a, 0.88), outline=wash(a, 0.72), width=1)
            self.create_text(px + pw / 2, py + ph / 2, text=icon_of("video"),
                             font=("Segoe MDL2 Assets", int(22 * s / 1.6)), fill=a)

        tx = px + pw + int(13 * s)
        ty = int(18 * s)
        right = w - int(13 * s)
        maxw = right - tx

        # 评分药丸（右上）
        rating = str(m.get("rating") or "").strip()
        title_w = maxw
        if rating and rating not in ("0", "0.0"):
            pill_h = int(20 * s)
            pill_w = max(int(38 * s), len(rating) * int(8 * s) + int(14 * s))
            x2 = right
            x1 = x2 - pill_w
            _rrect(self, x1, ty, x2, ty + pill_h, pill_h / 2,
                   fill=a if self._hover else wash(a, 0.88), outline="")
            self.create_text((x1 + x2) / 2, ty + pill_h / 2, text=rating,
                             font=("Microsoft YaHei UI", 9, "bold"),
                             fill="#FFFFFF" if self._hover else a)
            title_w = maxw - pill_w - int(6 * s)

        title_font = ("Microsoft YaHei UI", 11, "bold")
        self.create_text(tx, ty, text=_clip(m.get("title") or "", title_w, title_font),
                         anchor="nw", font=title_font, fill=TEXT)

        line2 = " · ".join([p for p in (m.get("year"), m.get("genres")) if p])
        if line2:
            self.create_text(tx, ty + int(27 * s),
                             text=_clip(line2, maxw, ("Microsoft YaHei UI", 8)),
                             anchor="nw", font=("Microsoft YaHei UI", 8), fill=SUB)

        line3 = m.get("people") or m.get("sub") or ""
        if line3:
            self.create_text(tx, ty + int(48 * s),
                             text=_clip(line3, maxw, ("Microsoft YaHei UI", 8)),
                             anchor="nw", font=("Microsoft YaHei UI", 8), fill="#9CA3AF")

        # 底部：左边来源小字，右边箭头
        self.create_text(tx, h - int(25 * s), text="点开看 B 站免费片源", anchor="w",
                         font=("Microsoft YaHei UI", 8),
                         fill=a if self._hover else "#B3B8C4")
        self.create_text(w - int(16 * s), h - int(22 * s), text="\uE72A", anchor="e",
                         font=("Segoe MDL2 Assets", int(11 * s / 1.6)),
                         fill=a if self._hover else "#C0C4CC")


class MovieView(tk.Frame):
    """电影片库视图（视频模块的「电影片库」频道）。"""

    def __init__(self, master, app):
        super().__init__(master, bg=BG)
        self.app = app
        self.config = app.config
        self.accent = accent_of("video")
        self.s = app.scale
        self.movies = []
        self.sources = []
        self.current_movie = None
        self.mode = "grid"          # grid = 电影列表，sources = 某部电影的 B 站片源
        self.chart_id = "top"
        self.mode_text = ""
        self.busy = False
        self.queue = queue.Queue()
        self._cols = 0
        self._resize_job = None
        self._cards = []
        self._alive = True
        self._source_gen = 0

        # 封面缓存
        self._photos = {}            # url -> PhotoImage（会话内复用，防止被 GC）
        self._poster_waiters = {}    # url -> [MovieCard]
        self._poster_requested = set()
        self._poster_gen = 0

        self.chart_buttons = {}
        self._build()
        self.bind("<Destroy>", self._on_destroy)
        self.after(120, self._poll)
        self.after(150, lambda: self._relayout(force=True))
        self.after(260, lambda: self._load_chart("top"))

    # ---------- 界面 ----------

    def _build(self):
        s = self.s
        pad = int(24 * s)

        topbar(self, "视频 · 电影片库", on_back=self.app.show_home,
               on_settings=self.app.show_settings, on_downloads=self.app.show_downloads,
               scale=s, accent=self.accent)

        tabs, self.tab_buttons = channel_tabs(
            self, [("libs", "素材库"), ("movies", "电影片库"), ("link", "链接下载")], "movies",
            self._on_tab, accent=self.accent, scale=s,
            note="豆瓣电影榜单 / 搜索，自动匹配 B 站免费片源")
        tabs.pack(fill="x", padx=pad, pady=(0, int(8 * s)))

        # 搜索行
        row = tk.Frame(self, bg=BG)
        row.pack(fill="x", padx=pad, pady=(int(2 * s), int(8 * s)))
        self.query_var = tk.StringVar()
        self.search = SearchBox(row, self.query_var, self.accent, SEARCH_HINT, bg=BG)
        self.search.pack(side="left", fill="x", expand=True)
        self.search.entry.bind("<Return>", lambda _e: self.start_search())
        self.btn_search = RoundButton(row, "搜索电影", self.start_search, primary=True,
                                      accent=self.accent)
        self.btn_search.pack(side="left", padx=(int(8 * s), 0))

        # 榜单行
        chips = tk.Frame(self, bg=BG)
        chips.pack(fill="x", padx=pad, pady=(0, int(8 * s)))
        label(chips, "片库", size=8, fg="#9CA3AF", bg=BG).pack(side="left",
                                                             padx=(0, int(6 * s)))
        for kind, name, desc in movies.CHARTS:
            btn = RoundButton(chips, name, lambda k=kind: self._load_chart(k),
                              primary=(kind == "top"), accent=self.accent,
                              height=30, pad_x=12)
            btn.pack(side="left", padx=(0, int(6 * s)))
            self.chart_buttons[kind] = btn
        self.count_label = label(chips, "", size=8, fg=SUB, bg=BG)
        self.count_label.pack(side="right")

        # 片源页的顶部信息条（默认隐藏，点开某部电影才出现）
        tint = wash(self.accent, 0.94)
        self.source_header = tk.Frame(self, bg=tint, highlightthickness=1,
                                      highlightbackground=wash(self.accent, 0.78))
        hrow = tk.Frame(self.source_header, bg=tint)
        hrow.pack(fill="x", padx=int(12 * s), pady=int(8 * s))
        self.btn_back_grid = RoundButton(hrow, "← 返回电影列表", self._back_to_grid,
                                         accent=self.accent, bg=tint, height=30, pad_x=12)
        self.btn_back_grid.pack(side="left")
        self.src_title = label(hrow, "", size=11, bold=True, fg=TEXT, bg=tint)
        self.src_title.pack(side="left", padx=(int(12 * s), 0))
        self.src_meta = label(hrow, "", size=8, fg=SUB, bg=tint)
        self.src_meta.pack(side="left", padx=(int(8 * s), 0))
        self.btn_bili_search = RoundButton(hrow, "B 站搜索页", self._open_bili_search,
                                           accent=self.accent, bg=tint, height=30, pad_x=10)
        self.btn_bili_search.pack(side="right")
        self.btn_douban = RoundButton(hrow, "豆瓣详情", self._open_douban,
                                      accent=self.accent, bg=tint, height=30, pad_x=10)
        self.btn_douban.pack(side="right", padx=(0, int(6 * s)))

        # 列表滚动区
        self.scroll = ScrollFrame(self, bg=BG)
        self.scroll.pack(fill="both", expand=True, padx=pad)
        self.grid_host = self.scroll.inner
        self.grid_host.bind("<Configure>", lambda _e: self._relayout())

        foot = tk.Frame(self, bg=BG)
        foot.pack(fill="x", padx=pad, pady=(int(6 * s), int(14 * s)))
        self.hint_label = label(foot, "点一张电影卡片，自动去 B 站找免费片源；▶ 用浏览器播放，点卡片下载",
                                size=8, fg=SUB, bg=BG)
        self.hint_label.pack(side="left")
        self.status_label = label(foot, "", size=8, fg=SUB, bg=BG)
        self.status_label.pack(side="right")

    # ---------- 事件 ----------

    def _on_tab(self, tid):
        if tid == "libs":
            self.app.show_module("video")
        elif tid == "link":
            self.app.show_link()

    def _proxy(self):
        return self.config.crawl.get("proxy", "")

    def _query(self):
        q = self.query_var.get().strip()
        return "" if q == SEARCH_HINT else q

    # ---------- 加载电影列表 ----------

    def _set_chart_active(self, active_kind):
        for kind, btn in self.chart_buttons.items():
            btn.set_primary(kind == active_kind)

    def _load_chart(self, kind):
        if self.busy or not self._alive:
            return
        self.busy = True
        self.chart_id = kind
        self._set_chart_active(kind)
        self.mode = "grid"
        self.current_movie = None
        self._hide_sources_header()
        name = next((n for k, n, _d in movies.CHARTS if k == kind), "榜单")
        self._placeholder(f"正在加载豆瓣「{name}」…")
        self.status_label.configure(text="正在加载…", fg=SUB)
        self.hint_label.configure(text="点一张电影卡片，自动去 B 站找免费片源；▶ 用浏览器播放，点卡片下载")

        def work():
            try:
                rows = movies.douban_chart(kind, 24, proxy=self._proxy())
                self.queue.put(("movies", (name, rows, "")))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("movies", (name, [], movies._short(exc))))

        threading.Thread(target=work, daemon=True).start()

    def start_search(self):
        if self.busy:
            return
        keyword = self._query()
        if not keyword:
            self.status_label.configure(text="先输入电影名，例如「流浪地球」", fg="#C2410C")
            return
        self.busy = True
        self._set_chart_active("")
        self.mode = "grid"
        self.current_movie = None
        self._hide_sources_header()
        self._placeholder(f"正在豆瓣搜索电影「{keyword}」…")
        self.status_label.configure(text="正在搜索…", fg=SUB)

        def work():
            try:
                rows = movies.douban_search(keyword, 20, proxy=self._proxy())
                self.queue.put(("movies", (f"搜索 · {keyword}", rows, "")))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("movies", (f"搜索 · {keyword}", [], movies._short(exc))))

        threading.Thread(target=work, daemon=True).start()

    def _on_movies(self, label_text, rows, err):
        self.busy = False
        if err:
            self._placeholder(f"加载失败：{err}")
            self.status_label.configure(text="加载失败，检查网络或代理后再试", fg="#C2410C")
            return
        self.movies = list(rows)
        self.mode = "grid"
        self.mode_text = label_text
        self._render_current()
        if self.movies:
            self.count_label.configure(text=f"{label_text} · {len(self.movies)} 部")
            self.status_label.configure(text=f"{label_text} · 共 {len(self.movies)} 部", fg=SUB)
        else:
            self.count_label.configure(text=f"{label_text} · 0 部")
            self.status_label.configure(text="没有找到这部电影，换个名字试试", fg="#C2410C")

    # ---------- 渲染 ----------

    def _relayout(self, force=False):
        if not self._alive:
            return
        if self._resize_job:
            try:
                self.after_cancel(self._resize_job)
            except Exception:  # noqa: BLE001
                pass
        self._resize_job = self.after(120, lambda: self._apply_cols(force))

    def _apply_cols(self, force=False):
        self._resize_job = None
        s = self.s
        width = max(self.scroll.canvas.winfo_width(), 1)
        card_w = int(268 * s)
        cols = max(1, min(4, int(width // card_w)))
        if cols != self._cols or force:
            self._cols = cols
            self._render_current()

    def _clean(self):
        self._poster_gen += 1
        self._poster_waiters = {}
        for child in self.grid_host.grid_slaves():
            child.destroy()
        self._cards = []

    def _placeholder(self, text):
        s = self.s
        self._clean()
        for col in range(4):
            self.grid_host.grid_columnconfigure(col, weight=0)
        label(self.grid_host, text, size=10, fg=SUB, bg=BG, justify="left").grid(
            row=0, column=0, sticky="w", padx=int(6 * s), pady=int(24 * s))

    def _render_current(self):
        if self._cols == 0:
            return
        if self.mode == "sources":
            self._render_sources()
        else:
            self._render_grid()

    def _grid_setup(self):
        s = self.s
        cols = max(1, self._cols)
        self._clean()
        for col in range(4):
            self.grid_host.grid_columnconfigure(col, weight=1 if col < cols else 0)
        return s, cols

    def _render_grid(self):
        s, cols = self._grid_setup()
        if not self.movies:
            label(self.grid_host, "没有电影可以显示，换个榜单或搜个片名吧", size=10, fg=SUB, bg=BG).grid(
                row=0, column=0, sticky="w", padx=int(6 * s), pady=int(20 * s))
            return
        for index, movie in enumerate(self.movies):
            card = MovieCard(self.grid_host, movie, self.accent,
                             lambda m=movie: self._open_sources(m), height=150)
            card.grid(row=index // cols, column=index % cols, sticky="nsew",
                      padx=int(6 * s), pady=int(6 * s))
            self._cards.append(card)
            self._request_poster(movie.get("cover", ""), card)

    # ---------- 封面 ----------

    def _request_poster(self, url, card):
        if not url:
            return
        url = url.replace("\\/", "/")
        photo = self._photos.get(url)
        if photo is not None:
            card.set_photo(photo)
            return
        self._poster_waiters.setdefault(url, []).append(card)
        if url in self._poster_requested:
            return
        self._poster_requested.add(url)

        def work():
            data = movies.fetch_cover(url, proxy=self._proxy())
            self.queue.put(("poster", (url, data)))

        threading.Thread(target=work, daemon=True).start()

    def _on_poster(self, url, data):
        if not data:
            self._poster_requested.discard(url)
            return
        s = self.s
        photo = _make_photo(data, int(POSTER_W * s), int(POSTER_H * s),
                            int(10 * s), CARD_BG)
        waiters = self._poster_waiters.pop(url, [])
        if photo is None:
            self._poster_requested.discard(url)
            return
        self._photos[url] = photo
        for card in waiters:
            try:
                if card.winfo_exists():
                    card.set_photo(photo)
            except Exception:  # noqa: BLE001
                pass

    # ---------- 片源 ----------

    def _show_sources_header(self, movie):
        meta_parts = []
        if movie.get("year"):
            meta_parts.append(str(movie["year"]))
        if movie.get("rating"):
            meta_parts.append(f"豆瓣 {movie['rating']}")
        if movie.get("genres"):
            meta_parts.append(movie["genres"])
        self.src_title.configure(text=f"《{movie.get('title', '')}》")
        self.src_meta.configure(text=" · ".join(meta_parts)[:56])
        self.source_header.pack(fill="x", padx=int(24 * self.s),
                                pady=(0, int(6 * self.s)), before=self.scroll)

    def _hide_sources_header(self):
        try:
            self.source_header.pack_forget()
        except Exception:  # noqa: BLE001
            pass

    def _open_sources(self, movie):
        if self.busy:
            return
        self.busy = True
        self._source_gen += 1
        gen = self._source_gen
        self.mode = "sources"
        self.current_movie = movie
        self.sources = []
        self._show_sources_header(movie)
        self._placeholder(f"正在 B 站搜索《{movie.get('title', '')}》的免费片源…")
        self.status_label.configure(text="正在搜索 B 站片源…", fg=SUB)
        self.hint_label.configure(text="片源来自 B 站公开视频：右下角 ▶ 用浏览器播放，点卡片本身下载 mp4")

        def work():
            try:
                items = movies.bilibili_sources(movie.get("title", ""), movie.get("year", ""),
                                                limit=12, proxy=self._proxy())
                self.queue.put(("sources", (gen, movie, items, "")))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("sources", (gen, movie, [], movies._short(exc))))

        threading.Thread(target=work, daemon=True).start()

    def _on_sources(self, gen, movie, items, err):
        if gen != self._source_gen or self.mode != "sources":
            return
        self.busy = False
        if err:
            self._placeholder(f"搜片源失败：{err}\n可以点右上角「B 站搜索页」用浏览器搜，或换一部电影")
            self.status_label.configure(text="搜片源失败", fg="#C2410C")
            return
        self.sources = list(items)
        self._render_sources()
        if self.sources:
            self.status_label.configure(
                text=f"《{movie.get('title', '')}》找到 {len(self.sources)} 个 B 站片源（越长、越像正片的排前面）",
                fg=SUB)
        else:
            self.status_label.configure(
                text=f"没找到《{movie.get('title', '')}》的现成片源，点右上角「B 站搜索页」手动看看", fg="#C2410C")

    def _render_sources(self):
        s, cols = self._grid_setup()
        if not self.sources:
            label(self.grid_host, "没在 B 站找到这部电影的现成片源。\n"
                                 "可以点右上角「B 站搜索页」用浏览器搜，或者返回换一部电影。",
                  size=10, fg=SUB, bg=BG, justify="left").grid(
                row=0, column=0, sticky="w", padx=int(6 * s), pady=int(22 * s))
            return
        icon = icon_of("video")
        for index, src in enumerate(self.sources):
            data = dict(
                title=src["title"], url=src["url"], bvid=src["bvid"],
                meta=f"{src['author']} · {_fmt_duration(src['duration'])} · 播放 {src['play_text']}",
                tag="B站", icon=icon, downloadable=True,
            )
            card = StoreCard(
                self.grid_host, data["title"], data["meta"], "B站", self.accent,
                lambda d=data: self._download_source(d), height=140, icon=icon,
                play_command=lambda d=data: webbrowser.open(d["url"]),
            )
            card.grid(row=index // cols, column=index % cols, sticky="nsew",
                      padx=int(6 * s), pady=int(6 * s))
            self._cards.append(card)

    def _back_to_grid(self):
        self.busy = False
        self._source_gen += 1
        self.mode = "grid"
        self.current_movie = None
        self.sources = []
        self._hide_sources_header()
        self.hint_label.configure(text="点一张电影卡片，自动去 B 站找免费片源；▶ 用浏览器播放，点卡片下载")
        self._render_current()
        self.status_label.configure(text=f"{self.mode_text} · 共 {len(self.movies)} 部", fg=SUB)

    def _open_douban(self):
        movie = self.current_movie
        if movie and movie.get("url"):
            webbrowser.open(movie["url"])

    def _open_bili_search(self):
        movie = self.current_movie
        title = movie.get("title", "") if movie else self._query()
        if title:
            webbrowser.open(movies.bilibili_search_url(f"{title} 完整版"))

    # ---------- 下载 ----------

    def _download_source(self, data):
        folder = self.config.download_dir_for("video")
        title = data["title"]
        self.hint_label.configure(text=f"正在解析 B 站视频地址：{title[:24]}…")
        self.status_label.configure(text="解析地址中…", fg=SUB)

        def work():
            try:
                info = movies.bilibili_play_url(data["bvid"], proxy=self._proxy())
                self.queue.put(("dl_url", (data, info)))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("dl_err", (data, movies._short(exc))))

        threading.Thread(target=work, daemon=True).start()

    def _on_dl_url(self, data, info):
        folder = self.config.download_dir_for("video")
        filename = _safe_title(data["title"]) + ".mp4"
        self.hint_label.configure(text=f"正在下载（{info.get('size', 0) / 1048576:.0f} MB）：{data['title'][:22]}…")
        self.status_label.configure(text="下载中… → " + os.path.basename(folder), fg=SUB)

        def done(path, error):
            self.queue.put(("dl_done", (data, path, error)))

        download_to(info["url"], folder, done, referer=info.get("referer", ""), filename=filename,
                    module="video", title=data.get("title") or filename)

    def _on_dl_done(self, data, path, error):
        if error is not None:
            self.hint_label.configure(text=f"「{data['title'][:20]}」下载失败：{error}")
            self.status_label.configure(text="下载失败", fg="#C2410C")
            return
        play_done_sound()
        flash(self.status_label, "fg", self.accent, "#16A34A", times=6, interval=110)
        flash(self.count_label, "fg", self.accent, lighten(self.accent, 0.45), times=6)
        self.hint_label.configure(text=f"已保存：{path}")
        self.status_label.configure(text="下载完成", fg="#16A34A")

    # ---------- 事件循环 ----------

    def _poll(self):
        if not self._alive:
            return
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "movies":
                    self._on_movies(*payload)
                elif kind == "sources":
                    self._on_sources(*payload)
                elif kind == "poster":
                    self._on_poster(*payload)
                elif kind == "dl_url":
                    self._on_dl_url(*payload)
                elif kind == "dl_done":
                    self._on_dl_done(*payload)
                elif kind == "dl_err":
                    data, msg = payload
                    self.hint_label.configure(text=f"「{data['title'][:20]}」下载失败：{msg}")
                    self.status_label.configure(text="下载失败", fg="#C2410C")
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