# -*- coding: utf-8 -*-
"""主程序：首页（视频 / 书籍 / 音频 三大模块）+ 模块页（资源商城 + 搜索 + 自动中文）+ 设置页。"""

import ctypes
import os
import queue
import re
import threading
import time
import webbrowser
from types import SimpleNamespace
from urllib.parse import urlparse

import tkinter as tk

import translate as tr
import music
import player
from config_manager import Config, config_path
from engines import VideoEngine, AudioEngine, BookEngine, download_to
from feedback import flash, play_done_sound
from movie_view import MovieView
from music_view import MusicView
from link_view import LinkView
from downloads_view import DownloadsView
from settings_view import SettingsView
from ui_kit import (
    BG, BORDER, CARD_HOVER, SUB, TEXT,
    Card, RoundButton, SearchBox, ScrollFrame, StoreCard, Toggle,
    accent_of, channel_tabs, icon_of, label, lighten, scale_of, topbar, wash,
)

# 顺序按手绘稿：视频 → 书籍 → 音频
MODULES = (
    ("video", "视频", VideoEngine),
    ("book", "书籍", BookEngine),
    ("audio", "音频", AudioEngine),
)

SUBTITLES = {
    "video": "视频素材 · 电影片库",
    "book": "电子书 · 免费书库",
    "audio": "音乐播放 · 多音源模块",
}

SEARCH_HINT = "搜索资源名称或来源"


def _log_exception(tag):
    """把异常堆栈写到配置目录，打包版排查用（界面只显示一句话）。"""
    import traceback
    try:
        path = config_path().with_name("error.log")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"\n===== {tag} {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
            handle.write(traceback.format_exc())
    except Exception:  # noqa: BLE001
        pass


def _screen_px(index):
    """物理屏幕宽(0)/高(1)，用于高 DPI 下的窗口尺寸计算。"""
    try:
        return int(ctypes.windll.user32.GetSystemMetrics(index))
    except Exception:  # noqa: BLE001
        return 0


def _build_resources(urls):
    """把配置里的资源库网址转成卡片数据（名称 / 来源 / 标签）。"""
    items = []
    for url in urls:
        url = (url or "").strip()
        if not url:
            continue
        parsed = urlparse(url if "://" in url else "https://" + url)
        host = (parsed.netloc or "").replace("www.", "")
        parts = [p for p in (parsed.path or "").split("/") if p]
        if "github.com" in host and len(parts) >= 2:
            title = parts[1]
            meta = f"github.com/{parts[0]}"
            tag = "GitHub"
        elif host:
            title = host.split(".")[0].replace("-", " ").title()
            meta = host
            tag = "资源站"
        else:
            continue
        items.append(SimpleNamespace(title=title, meta=meta, tag=tag, url=url))
    return items


class HomeView(tk.Frame):
    """首页：标题、齿轮 和 三个大模块入口。"""

    def __init__(self, master, app):
        super().__init__(master, bg=BG)
        s = app.scale

        bar, _title = topbar(self, "懒人爬虫助手", on_settings=app.show_settings,
                             on_downloads=app.show_downloads, scale=s)
        label(bar, "1.0 测试版", size=8, fg=SUB, bg=BG).pack(side="left", padx=(int(8 * s), 0))

        box = tk.Frame(self, bg=BG)
        box.pack(fill="both", expand=True, padx=int(28 * s), pady=(int(8 * s), int(14 * s)))

        for index, (key, title, _cls) in enumerate(MODULES):
            libs = app.config.libraries.get(key, [])
            if key == "audio":
                right_text = f"{len(music.enabled_ids(app.config) or ['netease'])} 个音源"
            elif key == "video":
                right_text = f"{len(libs)} 个素材库 + 电影片库"
            else:
                right_text = f"{len(libs)} 个资源库"
            card = Card(
                box, title,
                lambda k=key: app.show_module(k),
                accent=accent_of(key),
                icon=icon_of(key),
                subtitle=SUBTITLES.get(key, ""),
                right_text=right_text,
                font_size=17,
                radius=int(16 * s),
                height=int(138 * s),
            )
            card.pack(fill="x", pady=(0 if index == 0 else int(16 * s), 0))

        tk.Frame(box, bg=BG).pack(expand=True)
        label(box, "资源网址、音乐源与下载目录都在右上角设置里；视频有「电影片库」，音频是多音源播放器",
              size=9, fg="#9CA3AF", bg=BG).pack(anchor="w")


class ModuleView(tk.Frame):
    """模块页：搜索 + 「采集」按钮，用 Scrapling 把资源库抓成商城卡片。

    打开后自动把英文资源标题译成中文（可在页面里关掉）；搜索框支持中文关键词一键转英文再检索。
    """

    def __init__(self, master, app, key):
        super().__init__(master, bg=BG)
        self.app = app
        self.key = key
        self.accent = accent_of(key)
        self.title = {k: t for k, t, _c in MODULES}[key]
        self.config = app.config
        self.resources = _build_resources(self.config.libraries.get(key, []))
        self.crawl_items = []
        self.mode = "libs"          # libs = 资源库目录，crawl = 采集结果
        self.busy = False
        self.translating = False
        self.queue = queue.Queue()
        self.status_var = tk.StringVar(value="")
        self._cards = []
        self._cols = 0
        self._resize_job = None
        self._zh_map = {}           # 原标题 -> 中文
        self._offline_mode = False  # 在线翻不动时改走离线逐词
        self._show_all_crawl = False   # 刚采集回来时先全显示，不拿关键词再筛一遍
        self._crawl_query = ""         # 采集时输入框里的原文
        self._crawl_query_used = ""    # 实际拿去检索的词（中文会先译成英文）
        self._last_matched = -1
        self._build()
        self.after(30, lambda: self._relayout(force=True))

    def _build(self):
        s = self.app.scale
        topbar(self, self.title, on_back=self.app.show_home,
                on_settings=self.app.show_settings, on_downloads=self.app.show_downloads,
                scale=s, accent=self.accent)

        pad = int(24 * s)

        if self.key == "video":
            tabs, self.tab_buttons = channel_tabs(
                self, [("libs", "素材库"), ("movies", "电影片库"), ("link", "链接下载")], "libs",
                self._on_tab, accent=self.accent, scale=s,
                note="「素材库」按设置里的网址采集；找电影去「电影片库」，有 B 站链接去「链接下载」")
            tabs.pack(fill="x", padx=pad, pady=(0, int(8 * s)))

        row = tk.Frame(self, bg=BG)
        row.pack(fill="x", padx=pad, pady=(int(2 * s), int(8 * s)))

        self.query = tk.StringVar()
        self.search = SearchBox(row, self.query, self.accent, SEARCH_HINT, bg=BG)
        self.search.pack(side="left", fill="x", expand=True)
        self.search.entry.bind("<Return>", lambda _e: self.start_crawl())

        self.btn_en = RoundButton(row, "中 → 英", self.translate_query,
                                  accent=self.accent, height=36)
        self.btn_en.pack(side="left", padx=(int(8 * s), 0))

        self.btn_crawl = RoundButton(row, "采集资源", self.start_crawl,
                                     primary=True, accent=self.accent)
        self.btn_crawl.pack(side="left", padx=(int(8 * s), 0))

        # 第二行：自动中文开关（可关）+ 提示 + 计数
        tools = tk.Frame(self, bg=BG)
        tools.pack(fill="x", padx=pad, pady=(0, int(10 * s)))
        self.toggle_zh = Toggle(tools, "标题自动译成中文", self.config.translate_enabled,
                                self._toggle_zh, accent=self.accent, bg=BG)
        self.toggle_zh.pack(side="left")
        self.zh_tip = label(tools, "开着的时候，采集来的英文标题会显示中文，原文保留一行小字",
                            size=8, fg="#9CA3AF", bg=BG)
        self.zh_tip.pack(side="left", padx=(int(10 * s), 0))
        self.count_label = label(tools, "", size=9, fg=SUB, bg=BG)
        self.count_label.pack(side="right")
        self.query.trace_add("write", self._on_query_change)

        self.scroll = ScrollFrame(self, bg=BG)
        self.scroll.pack(fill="both", expand=True, padx=pad)
        self.grid_host = self.scroll.inner
        self.grid_host.bind("<Configure>", lambda _e: self._relayout())

        foot = tk.Frame(self, bg=BG)
        foot.pack(fill="x", padx=pad, pady=(int(6 * s), int(14 * s)))
        self.hint_label = label(foot, "卡片点开或下载；标题自动译成中文，可用上方开关随时关掉",
                                size=8, fg=SUB, bg=BG)
        self.hint_label.pack(side="left")
        self.status_label = label(foot, "", size=8, fg=SUB, bg=BG)
        self.status_label.pack(side="right")

        # 试听条（只给音频模块，默认不显示；点了卡片右下角的播放钮才出现）
        self._foot = foot
        self.player = player.MciPlayer()
        self._playing_title = ""
        self._play_tick = None
        self._player_hidden = True
        if self.key == "audio":
            self.hint_label.configure(text="点卡片右下角的 ▶ 在线试听；点卡片本身是下载或打开网页")
            self._build_player_bar(s)

    def _build_player_bar(self, s):
        tint = wash(self.accent, 0.93)
        self.player_bar = tk.Frame(self, bg=tint, highlightthickness=1,
                                   highlightbackground=wash(self.accent, 0.76))
        row = tk.Frame(self.player_bar, bg=tint)
        row.pack(fill="x", padx=int(14 * s), pady=int(8 * s))

        self.btn_play = RoundButton(row, "播放", self._toggle_play,
                                    primary=True, accent=self.accent,
                                    bg=tint, height=30, pad_x=14)
        self.btn_play.pack(side="left")

        text_box = tk.Frame(row, bg=tint)
        text_box.pack(side="left", fill="x", expand=True, padx=(int(12 * s), 0))
        self.track_label = label(text_box, "", size=9, bold=True, fg=TEXT, bg=tint)
        self.track_label.pack(side="left")
        self.time_label = label(text_box, "", size=8, fg=SUB, bg=tint)
        self.time_label.pack(side="left", padx=(int(10 * s), 0))

        self.btn_close = RoundButton(row, "\u2715 关闭", self._close_player,
                                     accent=self.accent, bg=tint, height=30, pad_x=12)
        self.btn_close.pack(side="right")

        self.bind("<Destroy>", self._on_destroy)

    # ---------- 采集 ----------

    def _on_tab(self, tid):
        if tid == "movies":
            self.app.show_movies()
        elif tid == "link":
            self.app.show_link()

    def start_crawl(self):
        if self.busy:
            return
        keyword = self.query.get().strip()
        if keyword == SEARCH_HINT:
            keyword = ""
        self.busy = True
        self.status_label.configure(text="正在采集…", fg=SUB)
        self._clean()
        self._placeholder(f"正在用 Scrapling 采集「{self.title}」资源，请稍候…")

        threading.Thread(target=self._worker, args=(keyword,), daemon=True).start()
        self.after(120, self._poll)

    def _worker(self, keyword):
        used = keyword
        try:
            from scraper import Crawler  # 延迟导入，启动更快
            # 中文关键词先翻成英文再检索，命中的资源库多得多
            if keyword and re.search(r"[\u4e00-\u9fff]", keyword):
                try:
                    english, src = tr.zh_to_en(keyword, timeout=6)
                    if english and english != keyword:
                        self.queue.put(("progress", f"关键词「{keyword}」→「{english}」（{src}）"))
                        keyword = english
                        used = english
                except tr.TranslateError:
                    pass
            cfg = self.config.crawl
            crawler = Crawler(proxy=cfg.get("proxy", ""),
                              timeout=cfg.get("timeout", 15),
                              limit=cfg.get("limit", 24),
                              cache_ttl=cfg.get("cache_ttl", 3600),
                              token=cfg.get("token", ""))
            started = time.time()
            items, errors, cached = crawler.crawl(
                self.key, self.config.libraries.get(self.key, []), keyword,
                progress=lambda msg: self.queue.put(("progress", msg)))
            self.queue.put(("done", (items, errors, cached,
                                     time.time() - started, crawler.requests, used)))
        except Exception as exc:  # noqa: BLE001
            _log_exception("采集失败")
            self.queue.put(("error", str(exc)[:120]))

    def _poll(self):
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "progress":
                    self.status_label.configure(text=payload)
                elif kind == "done":
                    self._finish(*payload)
                elif kind == "titles":
                    self._titles_done(*payload)
                elif kind == "error":
                    self.busy = False
                    self.status_label.configure(text=f"采集失败：{payload}", fg="#C2410C")
        except queue.Empty:
            pass
        if self.busy or self.translating:
            try:
                self.after(120, self._poll)
            except tk.TclError:
                pass

    def _finish(self, items, errors, cached, cost, requests, query_used=""):
        self.busy = False
        self.crawl_items = items
        self.mode = "crawl"
        # 采集结果本身就是按关键词抓回来的，先全显示，不要再拿关键词筛掉一遍
        self._crawl_query = self.query.get().strip()
        self._crawl_query_used = query_used or self._crawl_query
        self._show_all_crawl = True
        if not items:
            self._render()
            detail = errors[0] if errors else "资源库里没有可提取的内容"
            self.status_label.configure(text=f"没抓到资源：{detail}", fg="#C2410C")
            return
        self._render()
        parts = [f"用时 {cost:.1f} 秒", f"请求 {requests} 次"]
        if self._crawl_query_used and self._crawl_query_used != self._crawl_query:
            parts.insert(0, f"关键词「{self._crawl_query}」→「{self._crawl_query_used}」")
        if cached:
            parts.append(f"缓存命中 {cached}")
        if errors:
            parts.append(f"{len(errors)} 个库失败：{errors[0]}")
        self.status_label.configure(text=" · ".join(parts), fg=SUB)
        if self.config.translate_enabled:
            self._start_titles()
        # 采集很快返回时网格可能还没完成布局，等一帧后按真实宽度重排一次
        self.update_idletasks()
        self.after(150, lambda: self._apply_cols(force=True))

    # ---------- 标题自动中文 ----------

    def _start_titles(self):
        """后台批量把标题译成中文，翻完再重绘一次卡片。"""
        if self.translating or not self.crawl_items:
            return
        titles = [item.title for item in self.crawl_items]
        if all(t in self._zh_map for t in titles):
            return
        self.translating = True
        self.zh_tip.configure(text="正在翻译标题…", fg=SUB)

        def work():
            try:
                mapping = tr.translate_titles(titles, timeout=8, workers=4)
            except Exception:  # noqa: BLE001
                mapping = {}
            self.queue.put(("titles", (mapping, len(titles))))

        threading.Thread(target=work, daemon=True).start()
        self.after(120, self._poll)

    def _titles_done(self, mapping, total):
        self.translating = False
        self._zh_map.update(mapping)
        if mapping:
            rest = total - len(mapping)
            tail = f"，其余 {rest} 条是专有名词保留原文" if rest else ""
            self.zh_tip.configure(text=f"{len(mapping)} 条标题已中文化{tail}", fg="#9CA3AF")
        elif total:
            # 一条都没翻成，基本就是断网或额度用完，改走本地词典
            self._offline_mode = True
            self.zh_tip.configure(text="在线翻译不可用，已改用本地词典逐词翻译", fg="#C2410C")
        self._render()

    def _toggle_zh(self, value):
        self.config.translate_enabled = bool(value)
        self.config.save()
        if value:
            self.zh_tip.configure(text="标题将显示中文，原文保留一行小字", fg="#9CA3AF")
            if self.mode == "crawl":
                self._start_titles()
        else:
            self.zh_tip.configure(text="已关闭，卡片显示英文原名", fg="#9CA3AF")
        self._render()

    def _zh_of(self, title):
        """取一条标题的中文版；返回空串表示照原样显示。"""
        if not self.config.translate_enabled:
            return ""
        zh = self._zh_map.get(title)
        if zh:
            return zh
        if self._offline_mode:
            return tr.quick_zh(title)
        return ""

    # ---------- 搜索词中译英 ----------

    def translate_query(self):
        q = self.query.get().strip()
        if q == SEARCH_HINT:
            q = ""
        if not q:
            self._status_text("先输入中文关键词，例如「爬山」", warn=True)
            return
        if not re.search(r"[\u4e00-\u9fff]", q):
            self._status_text("关键词已经是英文，直接点「采集资源」就行")
            return
        self._status_text(f"正在把「{q}」翻成英文…")

        def work():
            try:
                english, src = tr.zh_to_en(q, timeout=8)
            except tr.TranslateError as exc:
                message = str(exc)
                self.app.root.after(0, lambda: self._status_text(f"翻译失败：{message}", warn=True))
                return
            self.app.root.after(0, lambda: self._query_ready(q, english, src))

        threading.Thread(target=work, daemon=True).start()

    def _query_ready(self, zh, english, src):
        self.query.set(english)
        self._status_text(f"「{zh}」→「{english}」（{src}），开始检索")
        self.start_crawl()

    def _status_text(self, text, warn=False):
        self.status_label.configure(text=text, fg="#C2410C" if warn else SUB)

    # ---------- 布局 ----------

    def _relayout(self, force=False):
        """根据可用宽度决定列数，变化时重排。"""
        if self._resize_job:
            self.after_cancel(self._resize_job)
        self._resize_job = self.after(120, lambda: self._apply_cols(force))

    def _apply_cols(self, force=False):
        self._resize_job = None
        s = self.app.scale
        width = max(self.scroll.canvas.winfo_width(), 1)
        card_w = int(260 * s)
        cols = max(1, min(4, int(width // card_w)))
        if cols != self._cols or force:
            self._cols = cols
            self._render()

    def _clean(self):
        for child in self.grid_host.grid_slaves():
            child.destroy()
        self._cards = []

    def _placeholder(self, text):
        s = self.app.scale
        self._clean()
        for col in range(4):
            self.grid_host.grid_columnconfigure(col, weight=0)
        label(self.grid_host, text, size=10, fg=SUB, bg=BG).grid(
            row=0, column=0, sticky="w", padx=int(6 * s), pady=int(24 * s))

    def _pool(self):
        """当前要展示的卡片数据（资源库目录 或 采集结果）。"""
        if self.mode == "crawl":
            pool = []
            for item in self.crawl_items:
                source = item.source.split("/")[-1] if "/" in item.source else item.source
                note = item.note if item.note and not item.note.startswith("github.com/") else ""
                zh = self._zh_of(item.title)
                pool.append(dict(
                    title=zh or item.title,
                    subtitle=item.title if zh else "",
                    meta=f"{source} · {note}" if note else source,
                    tag=item.label, url=item.url,
                    downloadable=item.downloadable,
                    icon=icon_of(item.kind),
                ))
            return pool
        pool = []
        for resource in self.resources:
            zh = self._zh_of(resource.title)
            pool.append(dict(title=zh or resource.title,
                             subtitle=resource.title if zh else "",
                             meta=resource.meta, tag=resource.tag, url=resource.url,
                             downloadable=False, icon=icon_of(self.key)))
        return pool

    def _render(self):
        if self._cols == 0:
            return
        q = self.query.get().strip()
        if q == SEARCH_HINT:
            q = ""
        ql = q.lower()
        pool = self._pool()
        if self.mode == "crawl" and self._show_all_crawl:
            matched = list(pool)
        else:
            matched = [r for r in pool
                       if ql in (r["title"] + " " + r.get("subtitle", "") + " "
                                 + r["meta"] + " " + r["tag"]).lower()]

        self._clean()
        s = self.app.scale
        cols = max(1, self._cols)
        for col in range(4):
            self.grid_host.grid_columnconfigure(col, weight=1 if col < cols else 0)

        if not matched:
            if self.mode == "crawl" and self.crawl_items:
                tip = (f"「{q}」没有匹配到标题；清空搜索框就能看到这 {len(self.crawl_items)} 条采集结果")
            else:
                tip = "没有匹配的资源，换个关键词，或点「采集资源」抓一遍"
            label(self.grid_host, tip, size=10, fg=SUB, bg=BG).grid(
                row=0, column=0, sticky="w", padx=int(6 * s), pady=int(20 * s))
        else:
            for index, item in enumerate(matched):
                play_cmd = None
                if self.key == "audio" and self.mode == "crawl":
                    play_cmd = (lambda d=item: self._play(d))
                card = StoreCard(
                    self.grid_host, item["title"], item["meta"], item["tag"], self.accent,
                    lambda d=item: self._activate(d),
                    height=140, icon=item["icon"], subtitle=item.get("subtitle", ""),
                    play_command=play_cmd,
                )
                card.grid(row=index // cols, column=index % cols, sticky="nsew",
                          padx=int(7 * s), pady=int(7 * s))
                self._cards.append(card)

        scope = "采集结果" if self.mode == "crawl" else "资源库"
        self.count_label.configure(text=f"{scope} {len(pool)} 条")
        self.status_var.set(f"显示 {len(matched)} 个")
        if not self.busy and not self.translating:
            self.status_label.configure(text=f"当前显示 {len(matched)} 个")

        # 结果条数变了就把列表滚回顶部，否则清空/重抓后可能停在空白处
        if len(matched) != self._last_matched:
            self._last_matched = len(matched)
            try:
                self.scroll.canvas.yview_moveto(0.0)
            except Exception:  # noqa: BLE001
                pass

    def _on_query_change(self, *_args):
        """用户改了搜索框才重新按关键词筛；刚采集回来时的那一轮不筛。"""
        current = self.query.get().strip()
        if self.mode == "crawl" and current != self._crawl_query:
            self._show_all_crawl = False
        self._render()

    # ---------- 打开 / 下载 ----------

    def _activate(self, data):
        if data.get("downloadable"):
            self._download(data)
        else:
            webbrowser.open(data["url"])

    def _download(self, data):
        title = data["title"]
        folder = self.config.download_dir_for(self.key)
        self.hint_label.configure(text=f"正在下载：{title[:22]}")
        self.status_label.configure(text=f"下载中… → {os.path.basename(folder)}")

        def done(path, error):
            self.app.root.after(0, lambda: self._download_done(data, path, error))

        download_to(data["url"], folder, done, referer=data.get("referer", ""),
                    module=self.key, title=title)

    def _download_done(self, data, path, error):
        if error is not None:
            self.hint_label.configure(text=f"「{data['title'][:18]}」下载失败：{error}")
            self.status_label.configure(text="下载失败", fg="#C2410C")
            return
        play_done_sound()
        flash(self.status_label, "fg", self.accent, "#16A34A", times=6, interval=110)
        flash(self.count_label, "fg", self.accent, lighten(self.accent, 0.45), times=6)
        self.hint_label.configure(text=f"已保存：{path}")
        self.status_label.configure(text="下载完成")

    # ---------- 在线试听（只给音频模块） ----------

    def _show_player(self):
        if self._player_hidden:
            pad = int(24 * self.app.scale)
            self.player_bar.pack(fill="x", padx=pad, pady=(0, int(8 * self.app.scale)),
                                 before=self._foot)
            self._player_hidden = False

    def _play(self, data):
        """点卡片右下角 ▶：直链就地流式播放，网页链接交给浏览器。"""
        url = data["url"]
        if not player.looks_playable(url):
            self.hint_label.configure(text="这个来源是网页而不是音频直链，已在浏览器里打开")
            webbrowser.open(url)
            return
        self._show_player()
        self._playing_title = data["title"]
        self.track_label.configure(text=data["title"][:38])
        self.time_label.configure(text="正在连接…")
        self.btn_play.set_text("暂停")
        self._stop_tick()
        threading.Thread(target=self._open_worker, args=(url,), daemon=True).start()

    def _open_worker(self, url):
        ok, err = self.player.open(url)
        try:
            self.app.root.after(0, lambda: self._play_opened(ok, err))
        except Exception:  # noqa: BLE001
            pass

    def _play_opened(self, ok, err):
        if not ok:
            self.time_label.configure(text=f"打不开（{err}）；可以点卡片用浏览器播放")
            self.btn_play.set_text("播放")
            return
        self.player.play()
        self.btn_play.set_text("暂停")
        self.time_label.configure(text=f"0:00 / {player.clock(self.player.length)}")
        self.status_label.configure(text="试听中", fg=self.accent)
        self._tick()

    def _start_tick(self):
        self._stop_tick()
        self._tick()

    def _stop_tick(self):
        if self._play_tick is not None:
            try:
                self.after_cancel(self._play_tick)
            except Exception:  # noqa: BLE001
                pass
            self._play_tick = None

    def _tick(self):
        if not self.player.opened:
            self._play_tick = None
            return
        total = self.player.length
        if self.player.finished():
            self.player.stop()
            self.btn_play.set_text("播放")
            self.time_label.configure(text=f"已播完 · {player.clock(total)}")
            self._play_tick = None
            return
        self.time_label.configure(
            text=f"{player.clock(self.player.position())} / {player.clock(total)}")
        self._play_tick = self.after(500, self._tick)

    def _toggle_play(self):
        if not self.player.opened:
            self.time_label.configure(text="先在卡片右下角点 ▶ 选一首")
            return
        mode = self.player.mode()
        if mode == "playing":
            self.player.pause()
            self.btn_play.set_text("继续")
            self._stop_tick()
        elif mode == "paused":
            self.player.resume()
            self.btn_play.set_text("暂停")
            self._start_tick()
        else:
            self.player.stop()
            self.player.play()
            self.btn_play.set_text("暂停")
            self._start_tick()

    def _close_player(self):
        self._stop_tick()
        self.player.close()
        self.player_bar.pack_forget()
        self._player_hidden = True
        self.status_label.configure(text="", fg=SUB)
        self.hint_label.configure(text="点卡片右下角的 ▶ 在线试听；点卡片本身是下载或打开网页")

    def _on_destroy(self, event):
        if event.widget is self:
            self._stop_tick()
            self.player.close()


class CrawlerApp:
    def __init__(self, root, start_view=None, auto_crawl=False):
        self.root = root
        self.root.title("懒人爬虫助手 1.0 测试版")
        self.scale = scale_of(root)
        self.config = Config()
        tr.configure(email=self.config.translate.get("email", ""),
                     libre_url=self.config.translate.get("libre", ""))
        self.auto_crawl = auto_crawl
        self.engines = {key: cls() for key, _t, cls in MODULES}
        self.root.configure(bg=BG)
        self.body = tk.Frame(root, bg=BG)
        self.body.pack(fill="both", expand=True)
        self._view = None
        self._dl_back = None
        if start_view in ("video", "book", "audio"):
            self.show_module(start_view)
        elif start_view in ("movies", "movie"):
            self.show_movies()
        elif start_view in ("link", "links"):
            self.show_link()
        elif start_view in ("downloads", "download"):
            self.show_downloads()
        elif start_view == "settings":
            self.show_settings()
        else:
            self.show_home()
        root.after(120, self._fit_window)
        root.after(260, self._window_chrome)

    def _window_chrome(self):
        """浅色标题栏 + 窗口圆角（Win11 生效，旧系统自动忽略）。"""
        try:
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            value = ctypes.c_int(0)  # 0 = 浅色标题栏
            for attr in (20, 19):
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                    break
            corner = ctypes.c_int(2)  # DWMWCP_ROUND
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 33, ctypes.byref(corner), ctypes.sizeof(corner))
        except Exception:  # noqa: BLE001
            pass

    # ---------- 窗口 ----------

    def _fit_window(self):
        s = self.scale
        sw = _screen_px(0) or self.root.winfo_screenwidth()
        sh = _screen_px(1) or self.root.winfo_screenheight()
        w = min(int(980 * s), int(sw * 0.84))
        h = min(int(680 * s), int(sh * 0.86))
        x = max(10, (sw - w) // 2)
        y = max(10, (sh - h) // 2 - int(16 * s))
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.minsize(min(int(700 * s), w), min(int(520 * s), h))

    # ---------- 视图切换 ----------

    def _swap(self, view_cls, *args):
        if self._view is not None:
            self._view.destroy()
        self._view = view_cls(self.body, self, *args)
        self._view.pack(fill="both", expand=True)

    def show_home(self):
        self._swap(HomeView)

    def show_module(self, key):
        if key == "audio":
            # 音频模块是 MusicFree 风格的多音源播放器
            self._swap(MusicView)
            return
        self._swap(ModuleView, key)
        if self.auto_crawl:
            # --crawl：方便截图与自测，进模块页后自动采一次
            self.root.after(600, lambda: getattr(self._view, "start_crawl", lambda: None)())
            self.auto_crawl = False

    def show_movies(self):
        self._swap(MovieView)

    def show_link(self):
        self._swap(LinkView)

    def show_downloads(self):
        """打开下载管理；记住当前页面，点返回时回到原处。"""
        cur = self._view
        back = self.show_home
        if isinstance(cur, MusicView):
            back = lambda: self.show_module("audio")
        elif isinstance(cur, ModuleView):
            key = cur.key
            back = lambda k=key: self.show_module(k)
        elif isinstance(cur, MovieView):
            back = self.show_movies
        elif isinstance(cur, LinkView):
            back = self.show_link
        elif isinstance(cur, SettingsView):
            back = self.show_settings
        self._dl_back = back
        self._swap(DownloadsView)

    def back_from_downloads(self):
        fn = self._dl_back or self.show_home
        self._dl_back = None
        fn()

    def show_settings(self):
        self._swap(SettingsView)

    def log(self, msg):
        view = self._view
        if view is not None and hasattr(view, "status_var"):
            view.status_var.set(msg)
