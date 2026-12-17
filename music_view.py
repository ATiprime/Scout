# -*- coding: utf-8 -*-
"""音频模块：参照 MusicFree「音乐模块（音源插件）」做的多音源播放器界面。

- 顶部音源条切换音源（网易云 / 酷我 / Audius / iTunes / 素材库），每个音源都走 music.py 的统一接口
- 搜索、分页「加载更多」、榜单快捷键、歌曲列表行（▶ 播放、⬇ 下载）
- 底部常驻播放条：上一首 / 播放暂停 / 下一首、进度条、时间、歌词开关、下载
- 播放时自动取歌词并按时间高亮当前行；当前音源放不了（VIP / 版权）自动去别的音源换源
"""
import os
import queue
import re
import threading
import tkinter as tk

import music
import player
import translate as tr
from engines import download_to
from feedback import flash, play_done_sound
from ui_kit import (
    BG, BORDER, CARD_BG, SUB, TEXT, RoundButton, ScrollFrame, SearchBox,
    _clip, accent_of, label, lighten, scale_of, topbar, wash,
)

PAGE_SIZE = 24


def _clock(sec):
    sec = max(0, int(sec or 0))
    return f"{sec // 60}:{sec % 60:02d}"


def _ext_for(url, fallback=".mp3"):
    path = (url or "").split("?", 1)[0].split("#", 1)[0].lower()
    for ext in (".mp3", ".m4a", ".mp4", ".flac", ".wav", ".ogg", ".aac"):
        if path.endswith(ext):
            return ext
    return fallback


def _cache_dir():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "LazyCrawlerAssistant", "cache", "music")
    os.makedirs(path, exist_ok=True)
    return path


def _fetch_to_cache(track, url, headers):
    """把音频下载到本地播放缓存，返回本地路径；失败返回 None。"""
    import hashlib  # noqa: PLC0415

    import requests  # noqa: PLC0415

    ext = _ext_for(url, ".mp3")
    tag = hashlib.md5(track.key().encode("utf-8", "ignore")).hexdigest()[:16]
    folder = _cache_dir()
    path = os.path.join(folder, tag + ext)
    try:
        if os.path.exists(path) and os.path.getsize(path) > 20480:
            return path
    except OSError:
        pass
    h = {"User-Agent": music.UA}
    h.update(headers or {})
    part = path + ".part"
    try:
        with requests.get(url, headers=h, timeout=(8, 25), stream=True) as resp:
            if resp.status_code != 200:
                return None
            ct = (resp.headers.get("Content-Type") or "").lower()
            if ct.startswith("text/") or "json" in ct or "html" in ct:
                return None
            with open(part, "wb") as fh:
                for chunk in resp.iter_content(65536):
                    if chunk:
                        fh.write(chunk)
        if os.path.getsize(part) < 2048:
            try:
                os.remove(part)
            except OSError:
                pass
            return None
        os.replace(part, path)
        return path
    except Exception:  # noqa: BLE001
        try:
            if os.path.exists(part):
                os.remove(part)
        except OSError:
            pass
        return None


class TrackRow(tk.Canvas):
    """歌曲列表里的一行：序号 + 歌名/歌手/专辑 + 时长 + 播放圆钮 + 下载圆钮。"""

    def __init__(self, master, index, track, accent, on_play, on_download,
                 active=False, playing=False, source_name=""):
        self.scale = scale_of(master)
        s = self.scale
        super().__init__(master, bg=BG, highlightthickness=0, bd=0, cursor="hand2",
                         width=1, height=int(58 * s))
        self.index = index
        self.track = track
        self.accent = accent
        self.on_play = on_play
        self.on_download = on_download
        self.active = active
        self.playing = playing
        self.source_name = source_name
        self._hover = False
        self._play_box = None
        self._dl_box = None
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", lambda _e: self._enter())
        self.bind("<Leave>", lambda _e: self._leave())
        self.bind("<Button-1>", self._click)

    def _enter(self):
        self._hover = True
        self._draw()

    def _leave(self):
        self._hover = False
        self._draw()

    def set_state(self, active=None, playing=None):
        if active is not None:
            self.active = bool(active)
        if playing is not None:
            self.playing = bool(playing)
        self._draw()

    def _click(self, event):
        for box, cmd in ((self._play_box, self.on_play), (self._dl_box, self.on_download)):
            if box and cmd:
                x1, y1, x2, y2 = box
                if x1 <= event.x <= x2 and y1 <= event.y <= y2:
                    cmd()
                    return
        if self.on_play:
            self.on_play()

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 4 or h <= 4:
            return
        s = self.scale
        a = self.accent
        r = int(11 * s)

        if self.active:
            fill = wash(a, 0.90)
            outline = wash(a, 0.55)
        elif self._hover:
            fill = wash(a, 0.955)
            outline = wash(a, 0.70)
        else:
            fill = CARD_BG
            outline = BORDER
        # 圆角底
        from ui_kit import _rrect  # noqa: PLC0415
        _rrect(self, 2, 2, w - 3, h - 3, r, fill=fill, outline=outline, width=1)

        cy = h / 2
        # 序号
        self.create_text(int(20 * s), cy, text=str(self.index), anchor="w",
                         font=("Microsoft YaHei UI", 9),
                         fill=a if self.active else "#9CA3AF")

        # 右侧圆钮位置
        dl_cx = w - int(28 * s)
        play_cx = w - int(64 * s)
        dur_right = w - int(86 * s)
        rr = int(13 * s)

        text_x = int(46 * s)
        text_w = max(40, dur_right - int(46 * s) - int(8 * s))
        title_font = ("Microsoft YaHei UI", 10, "bold")
        self.create_text(text_x, int(20 * s), text=_clip(self.track.title, text_w, title_font),
                         anchor="w", font=title_font, fill=TEXT)

        sub_parts = [p for p in (self.track.artist, self.track.album) if p]
        sub = " · ".join(sub_parts) or "未知歌手"
        if self.source_name:
            sub = f"{sub}  ·  {self.source_name}"
        self.create_text(text_x, int(41 * s), text=_clip(sub, text_w, ("Microsoft YaHei UI", 8)),
                         anchor="w", font=("Microsoft YaHei UI", 8), fill=SUB)

        # 时长
        dur_text = _clock(self.track.duration) if self.track.duration else "--:--"
        self.create_text(dur_right, cy, text=dur_text, anchor="e",
                         font=("Microsoft YaHei UI", 8), fill=SUB)

        # 播放圆钮
        self._play_box = (play_cx - rr - 4, cy - rr - 4, play_cx + rr + 4, cy + rr + 4)
        if self.active and self.playing:
            self.create_oval(play_cx - rr, cy - rr, play_cx + rr, cy + rr,
                             fill=a, outline=a, width=1)
            self.create_text(play_cx + int(1 * s), cy, text="\uE769",
                             font=("Segoe MDL2 Assets", int(10 * s / 1.6)), fill="#FFFFFF")
        else:
            self.create_oval(play_cx - rr, cy - rr, play_cx + rr, cy + rr,
                             fill=wash(a, 0.84) if self._hover else wash(a, 0.92),
                             outline=a if (self._hover or self.active) else wash(a, 0.72), width=1)
            self.create_text(play_cx + int(1 * s), cy, text="\uE768",
                             font=("Segoe MDL2 Assets", int(10 * s / 1.6)), fill=a)

        # 下载圆钮
        self._dl_box = (dl_cx - rr - 4, cy - rr - 4, dl_cx + rr + 4, cy + rr + 4)
        self.create_oval(dl_cx - rr, cy - rr, dl_cx + rr, cy + rr,
                         fill=wash(a, 0.84) if self._hover else wash(a, 0.93),
                         outline=a if self._hover else wash(a, 0.74), width=1)
        self.create_text(dl_cx, cy, text="\uE896",
                         font=("Segoe MDL2 Assets", int(10 * s / 1.6)), fill=a)


class MusicView(tk.Frame):
    """音频模块主界面（MusicFree 风格多音源播放器）。"""

    def __init__(self, master, app):
        super().__init__(master, bg=BG)
        self.app = app
        self.config = app.config
        self.accent = accent_of("audio")
        self.s = app.scale
        self.sources = music.build_sources(self.config)
        enabled = music.enabled_ids(self.config)
        self.enabled = enabled or ["netease"]
        self.source_id = self.enabled[0]

        self.tracks = []
        self.has_more = False
        self.page = 1
        self.query = ""
        self.busy = False
        self.mode_label = ""

        self.playlist = []
        self.play_index = -1
        self.current = None        # 当前歌曲（Track）
        self.used_track = None     # 实际出声的那条（换源后可能不同）
        self.state = "idle"        # idle / loading / playing / paused / stopped
        self.progress_ratio = 0.0
        self._tick_job = None
        self._lyric_rows = []
        self._lyric_idx = -1
        self._lyric_key = ""
        self._lyric_visible = False
        self._alive = True
        self.row_widgets = {}
        self.queue = queue.Queue()

        self.player = player.MciPlayer()
        self.status_var = tk.StringVar(value="")
        self._build()
        self.after(120, self._poll)
        # 打开模块时先放一轮热歌榜，不用空着等输入
        self.after(200, lambda: self._load_chart("3778678", "热歌榜"))
        self.bind("<Destroy>", self._on_destroy)

    # ---------- 界面 ----------

    def _build(self):
        s = self.s
        pad = int(24 * s)

        bar, _title = topbar(self, "音频", on_back=self.app.show_home,
                             on_settings=self.app.show_settings, on_downloads=self.app.show_downloads,
                             scale=s, accent=self.accent)
        label(bar, "MusicFree 风格 · 多音源音乐模块", size=8, fg="#9CA3AF", bg=BG).pack(
            side="left", padx=(int(10 * s), 0))

        # 搜索行
        row = tk.Frame(self, bg=BG)
        row.pack(fill="x", padx=pad, pady=(int(2 * s), int(8 * s)))
        self.query_var = tk.StringVar()
        self.search = SearchBox(row, self.query_var, self.accent,
                                "搜索歌曲 / 歌手 / 专辑，回车开始搜索", bg=BG)
        self.search.pack(side="left", fill="x", expand=True)
        self.search.entry.bind("<Return>", lambda _e: self.start_search())
        self.btn_search = RoundButton(row, "搜索", self.start_search, primary=True,
                                      accent=self.accent)
        self.btn_search.pack(side="left", padx=(int(8 * s), 0))

        # 音源条
        src_row = tk.Frame(self, bg=BG)
        src_row.pack(fill="x", padx=pad, pady=(0, int(4 * s)))
        label(src_row, "音源", size=8, fg="#9CA3AF", bg=BG).pack(side="left",
                                                               padx=(0, int(6 * s)))
        self.source_buttons = {}
        for sid in self.enabled:
            btn = RoundButton(src_row, music.name_of(sid), lambda i=sid: self._switch_source(i),
                              primary=(sid == self.source_id), accent=self.accent,
                              height=30, pad_x=12)
            btn.pack(side="left", padx=(0, int(6 * s)))
            self.source_buttons[sid] = btn
        self.count_label = label(src_row, "", size=8, fg=SUB, bg=BG)
        self.count_label.pack(side="right")

        # 榜单 / 状态行
        chart_row = tk.Frame(self, bg=BG)
        chart_row.pack(fill="x", padx=pad, pady=(0, int(6 * s)))
        self.chart_row = chart_row
        self.chart_buttons = {}
        self.mode_label_widget = label(chart_row, "", size=8, fg="#9CA3AF", bg=BG)
        self.mode_label_widget.pack(side="right")
        self._build_chart_chips()

        # 底部播放条（先占住底部，再让列表填满中间）
        self._build_player_bar(s)

        # 歌词面板（默认收起，点「歌词」展开）
        tint = wash(self.accent, 0.94)
        self.lyric_panel = tk.Frame(self, bg=tint, highlightthickness=1,
                                    highlightbackground=wash(self.accent, 0.78))
        self.lyric_text = tk.Text(
            self.lyric_panel, height=6, bg=tint, fg=SUB, relief="flat", bd=0,
            wrap="word", font=("Microsoft YaHei UI", 10), padx=int(24 * s),
            pady=int(10 * s), spacing1=int(4 * s), spacing3=int(4 * s),
            insertbackground=tint, highlightthickness=0, cursor="arrow",
            selectbackground=tint, state="disabled")
        self.lyric_text.pack(fill="x", expand=True)
        self.lyric_text.tag_configure("center", justify="center")
        self.lyric_text.tag_configure("cur", foreground=self.accent,
                                      font=("Microsoft YaHei UI", 11, "bold"))

        # 歌曲列表
        self.scroll = ScrollFrame(self, bg=BG)
        self.scroll.pack(fill="both", expand=True, padx=pad)
        self.rows_host = self.scroll.inner

    def _build_chart_chips(self):
        for child in list(self.chart_row.winfo_children()):
            if child is not self.mode_label_widget:
                child.destroy()
        self.chart_buttons = {}
        source = self.sources.get(self.source_id)
        charts = source.charts() if source else []
        if not charts:
            self._chart_hint = label(self.chart_row, "这个音源没有榜单，直接搜索歌名或歌手吧",
                                     size=8, fg="#9CA3AF", bg=BG)
            self._chart_hint.pack(side="left")
            return
        label(self.chart_row, "榜单", size=8, fg="#9CA3AF", bg=BG).pack(
            side="left", padx=(0, int(6 * self.s)))
        for cid, cname in charts:
            btn = RoundButton(self.chart_row, cname,
                              lambda i=cid, n=cname: self._load_chart(i, n),
                              accent=self.accent, height=28, pad_x=10)
            btn.pack(side="left", padx=(0, int(6 * self.s)))
            self.chart_buttons[cid] = btn

    def _build_player_bar(self, s):
        a = self.accent
        tint = wash(a, 0.95)
        self.player_bar = tk.Frame(self, bg=tint, highlightthickness=1,
                                   highlightbackground=wash(a, 0.78))
        self.player_bar.pack(side="bottom", fill="x")
        tk.Frame(self.player_bar, bg=tint).pack(fill="x", pady=(int(2 * s), 0))

        top = tk.Frame(self.player_bar, bg=tint)
        top.pack(fill="x", padx=int(18 * s), pady=(int(6 * s), 0))
        self.track_label = label(top, "还没有在放的歌", size=10, bold=True, fg=TEXT, bg=tint)
        self.track_label.pack(side="left")
        self.artist_label = label(top, "", size=8, fg=SUB, bg=tint)
        self.artist_label.pack(side="left", padx=(int(10 * s), 0))
        self.play_status = label(top, "", size=8, fg=SUB, bg=tint)
        self.play_status.pack(side="right")

        ctrl = tk.Frame(self.player_bar, bg=tint)
        ctrl.pack(fill="x", padx=int(18 * s), pady=(int(4 * s), int(8 * s)))

        self.btn_prev = RoundButton(ctrl, "上一首", lambda: self._step(-1),
                                    accent=a, bg=tint, height=30, pad_x=10)
        self.btn_prev.pack(side="left")
        self.btn_play = RoundButton(ctrl, "播放", self._toggle_play, primary=True,
                                    accent=a, bg=tint, height=30, pad_x=16)
        self.btn_play.pack(side="left", padx=(int(6 * s), int(6 * s)))
        self.btn_next = RoundButton(ctrl, "下一首", lambda: self._step(1),
                                    accent=a, bg=tint, height=30, pad_x=10)
        self.btn_next.pack(side="left")

        self.time_label = label(ctrl, "0:00 / 0:00", size=8, fg=SUB, bg=tint)
        self.time_label.pack(side="right", padx=(int(8 * s), 0))
        self.btn_download = RoundButton(ctrl, "下载", self._download_current,
                                        accent=a, bg=tint, height=30, pad_x=10)
        self.btn_download.pack(side="right", padx=(int(6 * s), 0))
        self.btn_lyric = RoundButton(ctrl, "歌词", self._toggle_lyric,
                                     accent=a, bg=tint, height=30, pad_x=10)
        self.btn_lyric.pack(side="right")

        self.progress = tk.Canvas(ctrl, bg=tint, highlightthickness=0, bd=0,
                                  height=int(16 * s), width=1, cursor="hand2")
        self.progress.pack(side="left", fill="x", expand=True, padx=(int(12 * s), int(6 * s)))
        self.progress.bind("<Configure>", lambda _e: self._draw_progress())

    def _draw_progress(self):
        cv = self.progress
        cv.delete("all")
        w, h = cv.winfo_width(), cv.winfo_height()
        if w <= 4 or h <= 2:
            return
        s = self.s
        bar_h = int(5 * s)
        y1 = (h - bar_h) / 2
        y2 = y1 + bar_h
        r = bar_h / 2
        from ui_kit import _rrect  # noqa: PLC0415
        _rrect(cv, 0, y1, w, y2, r, fill=wash(self.accent, 0.78), outline="")
        ratio = max(0.0, min(1.0, self.progress_ratio))
        if ratio > 0:
            _rrect(cv, 0, y1, max(bar_h, w * ratio), y2, r, fill=self.accent, outline="")

    # ---------- 音源切换 ----------

    def _switch_source(self, sid):
        if sid == self.source_id:
            return
        self.source_id = sid
        for key, btn in self.source_buttons.items():
            btn.set_primary(key == sid)
        self._build_chart_chips()
        # 切音源后把列表清空，提示去搜索
        self.tracks = []
        self.has_more = False
        self.mode_label = ""
        self._render_rows()
        self.count_label.configure(text="共 0 首")
        self.mode_label_widget.configure(text="")
        self.play_status.configure(text=f"已切到「{music.name_of(sid)}」，搜首歌试试", fg=SUB)

    # ---------- 搜索 / 榜单 ----------

    def _set_busy(self, busy):
        self.busy = busy

    def start_search(self, append=False):
        if self.busy:
            return
        keyword = self.query_var.get().strip()
        if keyword == "搜索歌曲 / 歌手 / 专辑，回车开始搜索":
            keyword = ""
        if not keyword and not append:
            self.play_status.configure(text="先输入歌名或歌手，再点搜索", fg="#C2410C")
            return
        if append:
            keyword = self.query
        else:
            self.query = keyword
        page = (self.page + 1) if append else 1
        self.busy = True
        self.play_status.configure(
            text="正在加载更多…" if append else f"正在用「{music.name_of(self.source_id)}」搜索…",
            fg=SUB)
        if not append:
            self._placeholder(f"正在搜索「{keyword}」，请稍候…")
        sid = self.source_id
        threading.Thread(target=self._search_worker, args=(sid, keyword, page, append),
                         daemon=True).start()

    def _search_worker(self, sid, keyword, page, append):
        source = self.sources.get(sid)
        try:
            kw = keyword
            if source.needs_english and re.search(r"[\u4e00-\u9fff]", kw):
                try:
                    english, src = tr.zh_to_en(kw, timeout=6)
                    if english and english != kw:
                        kw = english
                        self.queue.put(("status", f"关键词「{keyword}」→「{english}」（{src}）"))
                except Exception:  # noqa: BLE001
                    pass
            tracks, more = source.search(kw, page, PAGE_SIZE)
            self.queue.put(("search_done", (tracks, more, page, append, f"搜索 · {keyword}")))
        except Exception as exc:  # noqa: BLE001
            self.queue.put(("search_err", f"搜索失败：{music._short(exc)}"))

    def _load_chart(self, chart_id, chart_name):
        if self.busy:
            return
        self.busy = True
        self.play_status.configure(text=f"正在加载「{chart_name}」…", fg=SUB)
        self._placeholder(f"正在加载榜单「{chart_name}」…")

        def work():
            source = self.sources.get(self.source_id)
            try:
                tracks = source.chart_tracks(chart_id, 30)
                self.queue.put(("search_done", (tracks, False, 1, False,
                                                f"{music.name_of(self.source_id)} · {chart_name}")))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("search_err", f"榜单加载失败：{music._short(exc)}"))

        threading.Thread(target=work, daemon=True).start()

    def _on_search_done(self, tracks, more, page, append, label_text):
        self.busy = False
        if append:
            seen = {t.key() for t in self.tracks}
            for t in tracks:
                if t.key() not in seen:
                    seen.add(t.key())
                    self.tracks.append(t)
        else:
            self.tracks = list(tracks)
            self.page = page
            try:
                self.scroll.canvas.yview_moveto(0.0)
            except Exception:  # noqa: BLE001
                pass
        self.has_more = bool(more) and len(tracks) > 0
        self.mode_label = label_text
        self.mode_label_widget.configure(text=label_text)
        self.count_label.configure(text=f"共 {len(self.tracks)} 首")
        if not self.tracks:
            self._placeholder(f"{label_text}：没有找到歌曲，换个关键词或音源试试")
            self.play_status.configure(text=f"{label_text}：没有找到歌曲", fg="#C2410C")
            return
        self._render_rows()
        self.play_status.configure(text=f"{label_text} · {len(self.tracks)} 首", fg=SUB)

    # ---------- 列表 ----------

    def _clear_rows(self):
        for child in list(self.rows_host.winfo_children()):
            child.destroy()
        self.row_widgets = {}

    def _placeholder(self, text):
        self._clear_rows()
        s = self.s
        label(self.rows_host, text, size=10, fg=SUB, bg=BG).pack(
            anchor="w", padx=int(8 * s), pady=int(28 * s))

    def _render_rows(self):
        self._clear_rows()
        s = self.s
        if not self.tracks:
            label(self.rows_host, "搜索结果会显示在这里：点一行就能试听，右侧 ⬇ 直接下载",
                  size=9, fg=SUB, bg=BG).pack(anchor="w", padx=int(8 * s), pady=int(22 * s))
            return
        cur_key = self.current.key() if self.current else ""
        for idx, track in enumerate(self.tracks, start=1):
            row = TrackRow(
                self.rows_host, idx, track, self.accent,
                on_play=(lambda t=track: self._play_track(t)),
                on_download=(lambda t=track: self._download_track(t)),
                active=(track.key() == cur_key),
                playing=(track.key() == cur_key and self.state == "playing"),
                source_name=music.name_of(track.source),
            )
            row.pack(fill="x", padx=int(4 * s), pady=int(3 * s))
            self.row_widgets[track.key()] = row
        if self.has_more:
            more_box = tk.Frame(self.rows_host, bg=BG)
            more_box.pack(fill="x", pady=(int(8 * s), int(10 * s)))
            RoundButton(more_box, "加载更多", lambda: self.start_search(append=True),
                        accent=self.accent, height=30, pad_x=16).pack()

    def _refresh_row_states(self):
        cur_key = self.current.key() if self.current else ""
        for key, row in self.row_widgets.items():
            row.set_state(active=(key == cur_key),
                          playing=(key == cur_key and self.state == "playing"))

    # ---------- 播放 ----------

    def _play_track(self, track):
        key = track.key()
        idx = next((i for i, t in enumerate(self.playlist) if t.key() == key), None)
        if idx is None:
            self.playlist.append(track)
            idx = len(self.playlist) - 1
        self.play_index = idx
        self.current = track
        self.used_track = None
        self.state = "loading"
        self.progress_ratio = 0.0
        self._draw_progress()
        self._lyric_rows = []
        self._lyric_idx = -1
        self._lyric_key = ""
        self._show_lyric_text("正在加载歌词…")
        self._refresh_row_states()

        self.track_label.configure(text=track.title[:44])
        self.artist_label.configure(text=track.artist[:30])
        self.btn_play.set_text("…")
        self.time_label.configure(text="连接中…")
        self.play_status.configure(text=f"正在解析播放地址：{track.title[:18]}…", fg=SUB)

        def work():
            try:
                skip = {sid for sid in self.enabled
                        if not getattr(self.sources.get(sid), "mci_ok", True)}
                if track.source in skip:
                    self.queue.put(("status", f"「{music.name_of(track.source)}」的试听是 m4a 格式，"
                                              "系统播放器放不了，正在换源…"))
                url, headers, used = music.resolve_with_fallback(
                    track, self.sources, self.enabled,
                    note=lambda msg: self.queue.put(("status", msg)),
                    skip=skip)
                if not url:
                    self.queue.put(("play_error", (key, "这个音源放不了，其他音源也没找到")))
                    return
                self.queue.put(("resolved", (key, track, url, headers or {}, used)))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("play_error", (key, music._short(exc))))

        threading.Thread(target=work, daemon=True).start()

    def _open_for_play(self, key, url, headers, used):
        # MCI 的 open 对网络地址长度有限制（带防盗链 token 的直链会报 268 溢出），
        # 所以先缓冲到本地缓存文件再交给系统解码器；缓存过的歌第二次播放是秒开。
        try:
            self.queue.put(("status", "正在缓冲音频…（首次播放会先存到本地缓存）"))
            path = _fetch_to_cache(used, url, headers or {})
            if not path:
                self.queue.put(("opened", (key, False, "音频缓冲失败，链接可能失效了")))
                return
            ok, err = self.player.open(path)
            self.queue.put(("opened", (key, ok, err)))
        except Exception as exc:  # noqa: BLE001
            self.queue.put(("opened", (key, False, music._short(exc))))

    def _on_resolved(self, key, track, url, headers, used):
        if not self.current or self.current.key() != key:
            return
        self.used_track = used
        self.play_status.configure(text="正在缓冲音频…", fg=SUB)
        threading.Thread(target=self._open_for_play,
                         args=(key, url, headers, used), daemon=True).start()

    def _on_opened(self, key, ok, err):
        if not self.current or self.current.key() != key:
            return
        if not ok:
            self.state = "idle"
            self.btn_play.set_text("播放")
            self.time_label.configure(text="打不开")
            self.play_status.configure(text=f"打不开音频（{err}），可以试试别的音源或直接下载", fg="#C2410C")
            self._refresh_row_states()
            return
        self.player.play()
        self.state = "playing"
        self.btn_play.set_text("暂停")
        total = self.player.length
        self.time_label.configure(text=f"0:00 / {player.clock(total)}")
        used = self.used_track or self.current
        swapped = used.source != self.current.source
        extra = f" · 已换源：{music.name_of(used.source)}" if swapped else ""
        self.play_status.configure(text=f"正在播放 · {music.name_of(used.source)}{extra}", fg=self.accent)
        self._refresh_row_states()
        self._start_tick()
        threading.Thread(target=self._lyric_worker, args=(self.current, used), daemon=True).start()

    def _lyric_worker(self, track, used):
        text = ""
        for tr_obj in (used, track):
            src = self.sources.get(tr_obj.source)
            if src is None or not src.supports_lyric:
                continue
            try:
                text = src.lyric(tr_obj) or ""
            except Exception:  # noqa: BLE001
                text = ""
            if text:
                break
        self.queue.put(("lyric", (track.key(), text)))

    def _on_lyric(self, key, text):
        if not self.current or self.current.key() != key:
            return
        self._lyric_key = key
        rows = music.parse_lrc(text)
        self._lyric_rows = rows
        self._lyric_idx = -1
        if rows:
            body = "\n".join(r[1] for r in rows)
        else:
            body = "这首歌暂无歌词（纯音乐，或这个音源没有提供）"
        self._show_lyric_text(body)

    def _show_lyric_text(self, text):
        self.lyric_text.configure(state="normal")
        self.lyric_text.delete("1.0", "end")
        self.lyric_text.insert("1.0", text, ("center",))
        self.lyric_text.configure(state="disabled")

    def _highlight_lyric(self, pos_ms):
        rows = self._lyric_rows
        if not rows:
            return
        idx = 0
        for i, (ms, _t) in enumerate(rows):
            if ms <= pos_ms:
                idx = i
            else:
                break
        if idx == self._lyric_idx:
            return
        self._lyric_idx = idx
        self.lyric_text.tag_remove("cur", "1.0", "end")
        line = idx + 1
        self.lyric_text.tag_add("cur", f"{line}.0", f"{line}.end")
        try:
            self.lyric_text.see(f"{line}.0")
        except Exception:  # noqa: BLE001
            pass

    def _start_tick(self):
        self._stop_tick()
        self._tick()

    def _stop_tick(self):
        if self._tick_job is not None:
            try:
                self.after_cancel(self._tick_job)
            except Exception:  # noqa: BLE001
                pass
            self._tick_job = None

    def _tick(self):
        self._tick_job = None
        if not self._alive:
            return
        if self.state not in ("playing", "paused") or not self.player.opened:
            return
        total = self.player.length
        if self.state == "playing" and self.player.finished():
            self._on_finished(total)
            return
        pos = self.player.position()
        self.progress_ratio = (pos / total) if total > 0 else 0.0
        self._draw_progress()
        self.time_label.configure(text=f"{player.clock(pos)} / {player.clock(total)}")
        self._highlight_lyric(pos)
        if self.state == "playing":
            self._tick_job = self.after(400, self._tick)

    def _on_finished(self, total):
        self.player.stop()
        if len(self.playlist) > 1:
            self._step(1, auto=True)
            return
        self.state = "stopped"
        self.btn_play.set_text("播放")
        self.time_label.configure(text=f"已播完 · {player.clock(total)}")
        self.play_status.configure(text="播完了，点「播放」从头再听", fg=SUB)
        self._refresh_row_states()

    def _step(self, delta, auto=False):
        if not self.playlist:
            if not auto:
                self.play_status.configure(text="队列里还没有歌，先搜索并点一首", fg=SUB)
            return
        if self.play_index < 0:
            idx = 0
        else:
            idx = (self.play_index + delta) % len(self.playlist)
            if auto and idx == 0 and len(self.playlist) == 1:
                return
        self._play_track(self.playlist[idx])

    def _toggle_play(self):
        if self.state == "loading":
            return
        if self.state == "playing":
            self.player.pause()
            self.state = "paused"
            self.btn_play.set_text("继续")
            self._stop_tick()
            self.play_status.configure(text="已暂停", fg=SUB)
            self._refresh_row_states()
        elif self.state == "paused":
            self.player.resume()
            self.state = "playing"
            self.btn_play.set_text("暂停")
            self.play_status.configure(text="正在播放", fg=self.accent)
            self._refresh_row_states()
            self._start_tick()
        elif self.current is not None and self.player.opened:
            self.player.stop()
            self.player.play()
            self.state = "playing"
            self.btn_play.set_text("暂停")
            self._refresh_row_states()
            self._start_tick()
        elif self.current is not None:
            self._play_track(self.current)
        else:
            self.play_status.configure(text="先搜索并点一首歌", fg=SUB)

    # ---------- 歌词开关 ----------

    def _toggle_lyric(self):
        if self._lyric_visible:
            self.lyric_panel.pack_forget()
            self._lyric_visible = False
            return
        self.lyric_panel.pack(side="bottom", fill="x", padx=int(24 * self.s),
                              pady=(0, int(6 * self.s)), before=self.scroll)
        self._lyric_visible = True
        if self.current is None:
            self._show_lyric_text("点一首歌播放后，这里会跟着时间滚动显示歌词")
        elif not self._lyric_key:
            self._show_lyric_text("正在加载歌词…")

    # ---------- 下载 ----------

    def _download_current(self):
        if self.current is None:
            self.play_status.configure(text="先点一首歌，再点下载", fg=SUB)
            return
        self._download_track(self.current)

    def _download_track(self, track):
        key = track.key()
        self.play_status.configure(text=f"正在解析下载地址：{track.title[:18]}…", fg=SUB)

        def work():
            try:
                url, headers, used = music.resolve_with_fallback(track, self.sources, self.enabled)
                if not url:
                    self.queue.put(("dl_error", (key, "没有拿到可下载的地址（可能版权受限）")))
                    return
                self.queue.put(("dl_ready", (key, track, url, headers or {}, used)))
            except Exception as exc:  # noqa: BLE001
                self.queue.put(("dl_error", (key, music._short(exc))))

        threading.Thread(target=work, daemon=True).start()

    def _on_dl_ready(self, key, track, url, headers, used):
        folder = self.config.download_dir_for("audio")
        ext = _ext_for(url, ".mp3")
        base = music.safe_filename(f"{track.artist} - {track.title}" if track.artist else track.title)
        filename = base + ext
        self.play_status.configure(text=f"正在下载：{track.title[:20]}…", fg=SUB)

        def done(path, error):
            self.queue.put(("dl_done", (key, track, path, error)))

        download_to(url, folder, done, referer=headers.get("Referer", ""), filename=filename,
                    module="audio",
                    title=f"{track.artist} - {track.title}" if getattr(track, "artist", "") else track.title)

    def _on_dl_done(self, key, track, path, error):
        if error is not None:
            self.play_status.configure(text=f"「{track.title[:16]}」下载失败：{error}", fg="#C2410C")
            return
        play_done_sound()
        flash(self.play_status, "fg", self.accent, "#16A34A", times=6, interval=110)
        flash(self.count_label, "fg", self.accent, lighten(self.accent, 0.45), times=6)
        self.play_status.configure(text=f"已下载：{os.path.basename(path)}", fg="#16A34A")

    # ---------- 事件循环 ----------

    def _poll(self):
        if not self._alive:
            return
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "status":
                    self.play_status.configure(text=payload, fg=SUB)
                elif kind == "search_done":
                    self._on_search_done(*payload)
                elif kind == "search_err":
                    self.busy = False
                    self._placeholder("没有搜到结果，换个关键词或音源试试")
                    self.play_status.configure(text=payload, fg="#C2410C")
                elif kind == "resolved":
                    self._on_resolved(*payload)
                elif kind == "play_error":
                    key, msg = payload
                    if self.current and self.current.key() == key:
                        self.state = "idle"
                        self.btn_play.set_text("播放")
                        self.time_label.configure(text="无法播放")
                        self.play_status.configure(text=f"播放失败：{msg}", fg="#C2410C")
                        self._refresh_row_states()
                elif kind == "opened":
                    self._on_opened(*payload)
                elif kind == "lyric":
                    self._on_lyric(*payload)
                elif kind == "dl_ready":
                    self._on_dl_ready(*payload)
                elif kind == "dl_error":
                    _key, msg = payload
                    self.play_status.configure(text=f"下载失败：{msg}", fg="#C2410C")
                elif kind == "dl_done":
                    self._on_dl_done(*payload)
                elif kind == "status_done":
                    pass
        except queue.Empty:
            pass
        except tk.TclError:
            return
        try:
            self.after(120, self._poll)
        except tk.TclError:
            pass

    def _on_destroy(self, event):
        if event.widget is self:
            self._alive = False
            self._stop_tick()
            try:
                self.player.close()
            except Exception:  # noqa: BLE001
                pass


# 保留一个简单的状态查询给 app.log 用
def _noop():
    return None