# -*- coding: utf-8 -*-
"""设置页：三个模块的资源库网址（1、2、3、备用）、各自的下载目录、采集与翻译设置。"""

import os
import threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk

import translate
import music
from config_manager import AUDIO_SPARE_NOTE, BOOK_SPARE_NOTE, VIDEO_SPARE_NOTE
from ui_kit import (BG, CARD_BG, SUB, RoundButton, LineEntry, Toggle, accent_of, label,
                    scale_of, topbar)

GROUPS = (
    ("video", "视频"),
    ("book", "书籍"),
    ("audio", "音频"),
)

NOTES = {"video": VIDEO_SPARE_NOTE, "book": BOOK_SPARE_NOTE, "audio": AUDIO_SPARE_NOTE}


class UrlGroup(tk.Frame):
    """一个模块的网址分组：可增可删的编号列表，标题用模块主色。

    条数不设上限——「＋ 添加网址」想加多少加多少，右侧 ✕ 删掉不要的，
    列表顺序就是采集顺序（前几条相当于主用）。
    """

    def __init__(self, master, title, urls, scale, accent=None, note=""):
        super().__init__(master, bg=BG)
        self.scale = scale
        self.accent = accent
        self.rows = []          # [(row, entry, 序号label)]
        self._actions = []

        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", pady=(0, int(6 * scale)))
        label(head, title, size=11, bold=True, fg=accent or SUB).pack(side="left")
        self.count_label = label(head, "", size=8, fg=SUB, bg=BG)
        self.count_label.pack(side="left", padx=(int(8 * scale), 0))
        self.action_box = tk.Frame(head, bg=BG)
        self.action_box.pack(side="right")
        self.status_label = label(head, "", size=8, fg=SUB, bg=BG)
        self.status_label.pack(side="right", padx=(int(10 * scale), 0))

        if note:
            tk.Label(self, text=note, bg=BG, fg=SUB, anchor="w", justify="left",
                     wraplength=int(720 * scale),
                     font=("Microsoft YaHei UI", 8)).pack(anchor="w", pady=(0, int(8 * scale)))

        self.list_box = tk.Frame(self, bg=BG)
        self.list_box.pack(fill="x")
        for url in (list(urls) or [""]):
            self.add_row(url)

        foot = tk.Frame(self, bg=BG)
        foot.pack(fill="x", pady=(int(6 * scale), 0))
        RoundButton(foot, "＋ 添加网址", self.add_row_click, pad_x=12, height=30) \
            .pack(side="left")

    # ---------- 行 ----------

    def add_row(self, value=""):
        s = self.scale
        row = tk.Frame(self.list_box, bg=BG)
        row.pack(fill="x", pady=(0, int(6 * s)))
        num = tk.Label(row, text="", bg=BG, fg=SUB, width=3, anchor="w",
                       font=("Microsoft YaHei UI", 9))
        num.pack(side="left")
        entry = LineEntry(row, accent=self.accent)
        entry.pack(side="left", fill="x", expand=True, ipady=int(4 * s))
        if value:
            entry.insert(0, value)
        kill = tk.Label(row, text="\u2715", bg=BG, fg="#BFC4CE", cursor="hand2",
                        font=("Microsoft YaHei UI", 9), padx=int(5 * s))
        kill.pack(side="left")
        kill.bind("<Button-1>", lambda _e, r=row: self.remove_row(r))
        kill.bind("<Enter>", lambda _e: kill.configure(fg="#C2410C"))
        kill.bind("<Leave>", lambda _e: kill.configure(fg="#BFC4CE"))
        self.rows.append((row, entry, num))
        self._renumber()
        return entry

    def remove_row(self, row):
        """删一行；删到只剩一行时改清空，保证始终有个输入框。"""
        if len(self.rows) <= 1:
            for _r, entry, _n in self.rows:
                entry.delete(0, "end")
            return
        for index, (r, _e, _n) in enumerate(self.rows):
            if r is row:
                r.destroy()
                del self.rows[index]
                break
        self._renumber()

    def _renumber(self):
        for index, (_r, _e, num) in enumerate(self.rows, start=1):
            num.configure(text=f"{index}.")
        self.count_label.configure(text=f"共 {len(self.rows)} 条")

    def add_row_click(self):
        entry = self.add_row("")
        entry.focus_set()

    # ---------- 外部用 ----------

    def add_action(self, text, command):
        button = RoundButton(self.action_box, text, command, pad_x=12, height=30)
        button.pack(side="left", padx=(int(8 * self.scale), int(6 * self.scale)))
        self._actions.append((text, button))
        return button

    def append_urls(self, urls):
        """把新网址接到列表末尾；先填掉末尾的空行，避免多出无意义的空框。"""
        existing = {v for v in self.values()}
        added = 0
        for url in urls:
            if url in existing:
                continue
            empty = next((e for _r, e, _n in self.rows if not e.get().strip()), None)
            if empty is not None:
                empty.delete(0, "end")
                empty.insert(0, url)
            else:
                self.add_row(url)
            existing.add(url)
            added += 1
        return added

    def values(self):
        return [entry.get().strip() for _r, entry, _n in self.rows if entry.get().strip()]


class SettingsView(tk.Frame):
    def __init__(self, master, app):
        super().__init__(master, bg=BG)
        self.app = app
        self.config = app.config
        self.scale = scale_of(self)
        self.groups = {}
        self._build()

    def _build(self):
        s = self.scale

        # 顶部栏：返回 + 标题
        topbar(self, "设置", on_back=self._cancel, scale=s)

        # 可滚动内容区
        wrap = tk.Frame(self, bg=BG)
        wrap.pack(fill="both", expand=True, padx=int(24 * s))
        canvas = tk.Canvas(wrap, bg=BG, highlightthickness=0, bd=0)
        scroll = ttk.Scrollbar(wrap, orient="vertical", command=canvas.yview,
                               style="Dark.Vertical.TScrollbar")
        inner = tk.Frame(canvas, bg=BG)
        inner_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        def _sync(_e=None):
            canvas.configure(scrollregion=canvas.bbox("all"))
            canvas.itemconfigure(inner_id, width=canvas.winfo_width())

        inner.bind("<Configure>", _sync)
        canvas.bind("<Configure>", _sync)

        # 鼠标进入时接管滚轮，离开时释放，避免视图销毁后仍持有无效绑定
        def _wheel(event):
            canvas.yview_scroll(int(-event.delta / 120), "units")

        def _grab(_e=None):
            canvas.bind_all("<MouseWheel>", _wheel)

        def _release(_e=None):
            canvas.unbind_all("<MouseWheel>")

        canvas.bind("<Enter>", _grab)
        canvas.bind("<Leave>", _release)
        self.bind("<Destroy>", lambda _e: canvas.unbind_all("<MouseWheel>"))

        for key, title in GROUPS:
            group = UrlGroup(inner, title, self.config.libraries.get(key, []), s,
                             accent=accent_of(key), note=NOTES.get(key, ""))
            group.pack(fill="x", pady=(0, int(18 * s)))
            self.groups[key] = group
            if key == "book":
                btn = group.add_action("检索可用书库", lambda g=group: self._scan_books(g))
                self._scan_button = btn

        # 音乐源（音频模块的 MusicFree 风格音源插件，可单独开关）
        label(inner, "音乐源（音频模块的模块 / 插件）", size=11, bold=True).pack(
            anchor="w", pady=(0, int(4 * s)))
        label(inner, "参照 MusicFree 的插件式音源：每个音源都能搜歌、取播放地址，"
                     "能用的还带歌词和榜单；播放时当前音源放不了会自动去别的音源换源。",
              size=8, fg=SUB).pack(anchor="w", pady=(0, int(8 * s)))
        self.music_toggles = {}
        for sid, name, desc in music.SOURCE_INFO:
            row = tk.Frame(inner, bg=BG)
            row.pack(fill="x", pady=(0, int(5 * s)))
            tg = Toggle(row, name, bool(self.config.music_sources.get(sid, True)),
                        accent=accent_of("audio"), bg=BG)
            tg.pack(side="left")
            label(row, desc, size=8, fg=SUB, bg=BG).pack(side="left", padx=(int(12 * s), 0))
            self.music_toggles[sid] = tg

        # 下载目录：三个模块分开存
        label(inner, "下载目录（视频 / 书籍 / 音频 各自一份）", size=11, bold=True).pack(
            anchor="w", pady=(0, int(6 * s)))
        label(inner, "带格式标签的卡片点一下就存到对应目录；留空则沿用系统下载夹。",
              size=8, fg=SUB).pack(anchor="w", pady=(0, int(6 * s)))
        self.dir_vars = {}
        for key, title in GROUPS:
            row = tk.Frame(inner, bg=BG)
            row.pack(fill="x", pady=(0, int(6 * s)))
            tk.Label(row, text=title, bg=BG, fg=accent_of(key), width=5, anchor="w",
                     font=("Microsoft YaHei UI", 9, "bold")).pack(side="left")
            var = tk.StringVar(value=self.config.download_dirs.get(key, ""))
            self.dir_vars[key] = var
            LineEntry(row, textvariable=var, accent=accent_of(key)).pack(
                side="left", fill="x", expand=True, ipady=int(4 * s))
            RoundButton(row, "浏览…", lambda k=key: self._pick_dir(k), pad_x=12,
                        height=30).pack(side="left", padx=(int(8 * s), 0))

        # 翻译服务
        label(inner, "翻译服务（多通道自动切换）", size=11, bold=True).pack(
            anchor="w", pady=(int(20 * s), int(6 * s)))
        label(inner, "标题中文化依次尝试：MyMemory → 有道词典 → 百度词典 → 离线词典，"
                     "某个通道报错或额度用完会自动跳到下一个，不用手动切。",
              size=8, fg=SUB).pack(anchor="w", pady=(0, int(8 * s)))

        trow = tk.Frame(inner, bg=BG)
        trow.pack(fill="x", pady=(int(4 * s), 0))
        label(trow, "MyMemory 联系邮箱（可选；留空则不发送任何信息，填了日额度 5000 → 50000 字符）",
              size=9, fg=SUB).pack(anchor="w")
        self.mail_var = tk.StringVar(value=self.config.translate.get("email", ""))
        LineEntry(trow, textvariable=self.mail_var).pack(fill="x", ipady=int(4 * s),
                                                         pady=(int(3 * s), 0))

        lrow = tk.Frame(inner, bg=BG)
        lrow.pack(fill="x", pady=(int(10 * s), 0))
        label(lrow, "自建 LibreTranslate 地址（可选，作为额外备份通道，例如 http://127.0.0.1:5000）",
              size=9, fg=SUB).pack(anchor="w")
        self.libre_var = tk.StringVar(value=self.config.translate.get("libre", ""))
        LineEntry(lrow, textvariable=self.libre_var).pack(fill="x", ipady=int(4 * s),
                                                          pady=(int(3 * s), 0))

        srow = tk.Frame(inner, bg=BG)
        srow.pack(fill="x", pady=(int(8 * s), 0))
        status = "  ·  ".join(f"{name} {'✓' if ok else '冷却中'}"
                              for name, ok in translate.provider_status())
        label(srow, f"当前通道：{status}", size=8, fg=SUB).pack(anchor="w")

        # 采集设置（Scrapling）
        label(inner, "采集设置（Scrapling）", size=11, bold=True).pack(
            anchor="w", pady=(int(20 * s), int(6 * s)))
        crawl = self.config.crawl
        boxes = tk.Frame(inner, bg=BG)
        boxes.pack(fill="x")
        self.timeout_var = tk.StringVar(value=str(crawl.get("timeout", 15)))
        self.limit_var = tk.StringVar(value=str(crawl.get("limit", 24)))
        self.ttl_var = tk.StringVar(value=str(max(1, int(crawl.get("cache_ttl", 3600)) // 60)))
        for text, var in (("超时（秒）", self.timeout_var),
                          ("单次条数", self.limit_var),
                          ("缓存（分钟）", self.ttl_var)):
            cell = tk.Frame(boxes, bg=BG)
            cell.pack(side="left", padx=(0, int(18 * s)))
            label(cell, text, size=9, fg=SUB).pack(anchor="w")
            LineEntry(cell, textvariable=var, width=6).pack(anchor="w", ipady=int(4 * s))

        prow = tk.Frame(inner, bg=BG)
        prow.pack(fill="x", pady=(int(12 * s), 0))
        label(prow, "代理（留空为直连，例如 http://127.0.0.1:7890）", size=9, fg=SUB).pack(anchor="w")
        self.proxy_var = tk.StringVar(value=crawl.get("proxy", ""))
        LineEntry(prow, textvariable=self.proxy_var).pack(fill="x", ipady=int(4 * s), pady=(int(3 * s), 0))

        trow = tk.Frame(inner, bg=BG)
        trow.pack(fill="x", pady=(int(10 * s), 0))
        label(trow, "GitHub Token（可选，留空为匿名访问 60 次/小时）", size=9, fg=SUB).pack(anchor="w")
        self.token_var = tk.StringVar(value=crawl.get("token", ""))
        LineEntry(trow, textvariable=self.token_var).pack(fill="x", ipady=int(4 * s), pady=(int(3 * s), 0))

        crow = tk.Frame(inner, bg=BG)
        crow.pack(fill="x", pady=(int(8 * s), 0))
        RoundButton(crow, "清空采集缓存", self._clear_cache, pad_x=12, height=30).pack(side="left")
        self.cache_note = label(crow, "", size=9, fg=SUB)
        self.cache_note.pack(side="left", padx=(int(10 * s), 0))

        # 底部操作
        foot = tk.Frame(self, bg=BG)
        foot.pack(fill="x", padx=int(24 * s), pady=(int(10 * s), int(18 * s)))
        RoundButton(foot, "保存", self._save, primary=True).pack(side="right")
        RoundButton(foot, "取消", self._cancel).pack(side="right", padx=(0, int(8 * s)))

    # ---------- 检索可用书库 ----------

    def _scan_books(self, group):
        """并发实测候选池里的电子书站，能打开（200 且页面够大）的自动加进书籍网址。"""
        if getattr(self, "_scanning", False):
            return
        from config_manager import BOOK_CANDIDATES

        self._scanning = True
        button = self._scan_button
        button.set_text("正在实测…", pad_x=12)
        group.status_label.configure(text=f"正在实测 {len(BOOK_CANDIDATES)} 个候选站点，约 20 秒…",
                                     fg=SUB)

        def work():
            import scraper
            crawler = scraper.Crawler(timeout=10)
            pending = list(BOOK_CANDIDATES)
            found = []
            lock = threading.Lock()

            def probe(url):
                page = crawler.fetch(url, timeout=10)
                if page is None:
                    return
                try:
                    ok = int(page.status) == 200 and len(page.body or b"") > 1500
                except Exception:  # noqa: BLE001
                    ok = False
                if ok:
                    with lock:
                        found.append(url)

            def worker():
                while True:
                    with lock:
                        if not pending:
                            return
                        url = pending.pop(0)
                    probe(url)

            threads = [threading.Thread(target=worker, daemon=True) for _ in range(6)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            usable = [u for u in BOOK_CANDIDATES if u in set(found)]
            try:
                self.app.root.after(0, lambda: self._scan_done(group, usable))
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=work, daemon=True).start()

    def _scan_done(self, group, usable):
        self._scanning = False
        try:
            self._scan_button.set_text("检索可用书库", pad_x=12)
            if not usable:
                group.status_label.configure(
                    text="这次一个都没连上，检查网络或代理后再试", fg="#C2410C")
                return
            added = group.append_urls(usable)
            if added:
                group.status_label.configure(
                    text=f"{len(usable)} 个站点可用，已加入 {added} 条新链接——记得点右下角「保存」",
                    fg="#16A34A")
            else:
                group.status_label.configure(
                    text=f"{len(usable)} 个站点可用，但都已经在列表里了", fg=SUB)
        except tk.TclError:
            pass

    def _pick_dir(self, key):
        current = self.dir_vars[key].get().strip() or self.config.download_dir_for(key)
        chosen = filedialog.askdirectory(initialdir=current)
        if chosen:
            self.dir_vars[key].set(os.path.normpath(chosen))

    def _cancel(self):
        self.app.show_home()

    def _clear_cache(self):
        from scraper import Crawler
        count = Crawler.clear_cache()
        self.cache_note.configure(text=f"已清理 {count} 个缓存文件")

    def _save(self):
        for key, group in self.groups.items():
            self.config.libraries[key] = group.values()
        for key, var in self.dir_vars.items():
            folder = var.get().strip()
            if folder:
                self.config.download_dirs[key] = os.path.normpath(folder)
        self.config.translate = {
            "email": self.mail_var.get().strip(),
            "libre": self.libre_var.get().strip(),
        }
        translate.configure(email=self.config.translate["email"],
                            libre_url=self.config.translate["libre"])
        self.config.crawl = {
            "timeout": _to_int(self.timeout_var.get(), 15, 5, 120),
            "limit": _to_int(self.limit_var.get(), 24, 6, 100),
            "cache_ttl": _to_int(self.ttl_var.get(), 60, 1, 1440) * 60,
            "proxy": self.proxy_var.get().strip(),
            "token": self.token_var.get().strip(),
        }
        self.config.music_sources = {sid: bool(tg.value)
                                     for sid, tg in self.music_toggles.items()}
        self.config.save()
        self.app.show_home()


def _to_int(text, default, low, high):
    """把输入框里的文字转成范围内的整数。"""
    try:
        value = int(str(text).strip())
    except Exception:  # noqa: BLE001
        return default
    return max(low, min(high, value))

