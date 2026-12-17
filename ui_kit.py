# -*- coding: utf-8 -*-
"""浅色主题通用控件：模块大卡、资源卡（商城式）、圆角按钮、搜索框、滚动区。

每个模块有自己的主色，用于图标块、竖条、副标题、按钮与描边。
"""

import tkinter as tk
import tkinter.font as tkfont

# 浅色配色：浅灰页面 + 纯白卡片 + 深灰文字
BG = "#F5F6F8"
CARD_BG = "#FFFFFF"
CARD_HOVER = "#FAFBFC"
BORDER = "#E5E7EB"
BORDER_HOVER = "#C7CCD4"
TEXT = "#15171C"
SUB = "#6B7280"
SOFT = "#EEF0F4"
ON_ACCENT = "#FFFFFF"
SHADOW = "#E8EAEF"

# 三个模块的主色（浅色底上略加深，保证对比）
ACCENTS = {
    "video": "#3B6FF6",   # 视频：蓝
    "book": "#D9901A",    # 书籍：琥珀
    "audio": "#8355F0",   # 音频：紫
    "translate": "#0E9F6E",  # 翻译：青绿
}
ACCENT_FALLBACK = "#64748B"

# 模块图标（Segoe MDL2 Assets 字形）
ICONS = {
    "video": "\uE714",   # 摄像机
    "book": "\uE8F1",    # 书库
    "audio": "\uE8D6",   # 音频
    "page": "\uE774",    # 地球（网页资源）
    "repo": "\uE943",    # 代码（GitHub 仓库）
    "translate": "译",   # 文字图标，用中文字体绘制
}


def accent_of(key):
    return ACCENTS.get(key, ACCENT_FALLBACK)


def icon_of(key):
    return ICONS.get(key, "\uE946")


def tint(hex_color, amount):
    """与黑色混合：amount 越小越暗。"""
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"#{int(r * amount):02x}{int(g * amount):02x}{int(b * amount):02x}"


def lighten(hex_color, amount=0.22):
    """向白色靠拢。"""
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    r = int(r + (255 - r) * amount)
    g = int(g + (255 - g) * amount)
    b = int(b + (255 - b) * amount)
    return f"#{r:02x}{g:02x}{b:02x}"


def _blend(c1, c2, t):
    """线性插值：t=0 取 c1，t=1 取 c2。"""
    a = [int(c1.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    b = [int(c2.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    return "#%02x%02x%02x" % tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def wash(hex_color, amount):
    """把颜色冲淡成浅色底（浅色主题的染色方式）。"""
    return _blend(hex_color, "#ffffff", amount)


def scale_of(widget, low=1.0, high=3.0):
    """取当前屏幕的界面缩放系数（96DPI = 1.0）。"""
    try:
        s = float(widget.tk.call("tk", "scaling")) / (96.0 / 72.0)
    except Exception:  # noqa: BLE001
        s = 1.0
    return max(low, min(high, s))


def _rrect(cv, x1, y1, x2, y2, r, **kw):
    """在任意 Canvas 上画圆角矩形。"""
    r = max(2, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return cv.create_polygon(pts, smooth=True, **kw)


def _clip(text, max_px, font):
    """按像素宽度截断文字并加省略号。"""
    f = tkfont.Font(family=font[0], size=font[1],
                    weight=font[2] if len(font) > 2 else "normal")
    if f.measure(text) <= max_px:
        return text
    out = ""
    for ch in text:
        if f.measure(out + ch + "…") > max_px:
            break
        out += ch
    return out + "…"


class Card(tk.Canvas):
    """首页模块大卡：白底卡片 + 彩色图标块 + 左侧竖条，悬停轻微染色。"""

    def __init__(self, master, text, command, accent=ACCENT_FALLBACK, icon="",
                 subtitle="", right_text="", font_size=17, radius=16, height=0,
                 icon_font=None):
        self._h = int(height)
        super().__init__(master, bg=BG, highlightthickness=0, bd=0, cursor="hand2",
                         width=1, height=max(1, self._h))
        self.text = text
        self.subtitle = subtitle
        self.right_text = right_text
        self.command = command
        self.accent = accent
        self.icon = icon
        self.icon_font = icon_font
        self.radius = radius
        self.font_size = font_size
        self.scale = scale_of(master)
        self._hover = False
        self._pressed = False
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)

    def _enter(self, _e=None):
        self._hover = True
        self._draw()

    def _leave(self, _e=None):
        self._hover = False
        self._pressed = False
        self._draw()

    def _press(self, _e=None):
        self._pressed = True
        self._draw()

    def _release(self, _e=None):
        was = self._pressed
        self._pressed = False
        self._draw()
        if was:
            self.command()

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 2 or h <= 2:
            return

        s = self.scale
        r = self.radius
        drop = int(2 * s) if self._pressed else 0
        thick = max(3, int(4 * s)) - drop
        a = self.accent

        x1, y1, x2, y2 = 3, 2 + drop, w - 4, h - 4 - thick

        # 底部投影层
        if thick > 0:
            _rrect(self, x1, y1 + thick, x2, y2 + thick, r, fill=SHADOW, outline="")
        # 卡面
        fill = wash(a, 0.955) if self._hover else CARD_BG
        outline = wash(a, 0.55) if self._hover else wash(a, 0.82)
        _rrect(self, x1, y1, x2, y2, r, fill=fill, outline=outline, width=1)

        # 左侧强调竖条
        bar_h = (y2 - y1) * 0.40
        cy = (y1 + y2) / 2
        self.create_line(x1 + int(5 * s), cy - bar_h / 2, x1 + int(5 * s), cy + bar_h / 2,
                         fill=a, width=int(3.5 * s), capstyle="round")

        # 图标块
        box = int(46 * s)
        bx1 = x1 + int(21 * s)
        by1 = cy - box / 2
        _rrect(self, bx1, by1, bx1 + box, by1 + box, int(12 * s),
               fill=wash(a, 0.86), outline=wash(a, 0.70), width=1)
        self.create_text(bx1 + box / 2, by1 + box / 2, text=self.icon,
                         font=self.icon_font or ("Segoe MDL2 Assets", int(19 * s / 1.6)),
                         fill=a)

        # 标题 + 副标题
        tx = bx1 + box + int(16 * s)
        title_y = cy - (int(11 * s) if self.subtitle else 0)
        self.create_text(tx, title_y, text=self.text, anchor="w",
                         font=("Microsoft YaHei UI", self.font_size, "bold"), fill=TEXT)
        if self.subtitle:
            self.create_text(tx, title_y + int(24 * s), text=self.subtitle, anchor="w",
                             font=("Microsoft YaHei UI", 9), fill=SUB)

        # 右侧信息 + 箭头
        if self.right_text:
            self.create_text(x2 - int(46 * s), cy, text=self.right_text, anchor="e",
                             font=("Microsoft YaHei UI", 9), fill=SUB)
        self.create_text(x2 - int(20 * s), cy, text="\uE76C",
                         font=("Segoe MDL2 Assets", int(14 * s / 1.6)),
                         fill=a if self._hover else "#C0C4CC")


class StoreCard(tk.Canvas):
    """资源卡：商城式网格里的单元，显示资源名、来源、标签，点击打开或下载。"""

    def __init__(self, master, title, meta, tag, accent, command, height=158,
                 icon="\uE774", subtitle="", play_command=None):
        self.scale = scale_of(master)
        super().__init__(master, bg=BG, highlightthickness=0, bd=0, cursor="hand2",
                         width=int(240 * self.scale), height=int(height * self.scale))
        self.title = title
        self.subtitle = subtitle
        self.meta = meta
        self.tag = tag
        self.icon = icon
        self.accent = accent
        self.command = command
        self.play_command = play_command
        self._play_box = None
        self._hover = False
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<Button-1>", self._click)

    def _click(self, event):
        """右下角播放钮优先，其余区域走卡片本身的动作。"""
        if self._play_box:
            x1, y1, x2, y2 = self._play_box
            if x1 <= event.x <= x2 and y1 <= event.y <= y2 and self.play_command:
                self.play_command()
                return
        self.command()

    def _enter(self, _e=None):
        self._hover = True
        self._draw()

    def _leave(self, _e=None):
        self._hover = False
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 2 or h <= 2:
            return

        s = self.scale
        a = self.accent
        r = int(14 * s)

        # 投影 + 卡面
        _rrect(self, 2, 4, w - 3, h - 1, r, fill=SHADOW, outline="")
        _rrect(self, 2, 2, w - 3, h - 4, r, fill=CARD_BG,
               outline=a if self._hover else BORDER, width=1)

        pad = int(16 * s)
        box = int(42 * s)
        _rrect(self, pad, pad, pad + box, pad + box, int(10 * s),
               fill=wash(a, 0.86), outline=wash(a, 0.72), width=1)
        self.create_text(pad + box / 2, pad + box / 2, text=self.icon,
                         font=("Segoe MDL2 Assets", int(16 * s / 1.6)), fill=a)

        # 标签（右上）
        tag_font = ("Microsoft YaHei UI", 8)
        tw = tkfont.Font(family=tag_font[0], size=tag_font[1]).measure(self.tag) + int(14 * s)
        th = int(20 * s)
        tx2 = w - pad
        _rrect(self, tx2 - tw, pad + int(2 * s), tx2, pad + int(2 * s) + th, int(10 * s),
               fill=wash(a, 0.90) if self._hover else SOFT, outline="")
        self.create_text(tx2 - tw / 2, pad + int(2 * s) + th / 2, text=self.tag,
                         font=tag_font, fill=a if self._hover else SUB)

        # 标题与来源：右侧留出箭头位置，避免文字压到箭头上
        text_w = w - pad * 2 - int(16 * s)
        title_font = ("Microsoft YaHei UI", 11, "bold")
        ty = pad + box + int(12 * s)
        self.create_text(pad, ty, text=_clip(self.title, text_w, title_font),
                         anchor="nw", font=title_font, fill=TEXT)

        offset = int(28 * s)
        if self.subtitle:
            # 译文为主标题时，原文用小字留一行，方便对照
            self.create_text(pad, ty + offset,
                             text=_clip(self.subtitle, text_w, ("Microsoft YaHei UI", 8)),
                             anchor="nw", font=("Microsoft YaHei UI", 8), fill="#A0A6B2")
            offset += int(22 * s)

        # 来源
        self.create_text(pad, ty + offset,
                         text=_clip(self.meta, text_w, ("Microsoft YaHei UI", 8)),
                         anchor="nw", font=("Microsoft YaHei UI", 8), fill=SUB)

        # 右下角箭头（悬停点亮）
        self.create_text(w - pad, h - int(22 * s), text="\uE72A", anchor="e",
                         font=("Segoe MDL2 Assets", int(11 * s / 1.6)),
                         fill=a if self._hover else "#C0C4CC")

        # 可在线试听的卡片：箭头左边一个播放圆钮
        self._play_box = None
        if self.play_command is not None:
            rr = int(13 * s)
            cy = h - int(22 * s)
            cx = w - pad - int(26 * s)
            gap = int(4 * s)
            self._play_box = (cx - rr - gap, cy - rr - gap, cx + rr + gap, cy + rr + gap)
            self.create_oval(cx - rr, cy - rr, cx + rr, cy + rr,
                             fill=wash(a, 0.84) if self._hover else wash(a, 0.93),
                             outline=a if self._hover else wash(a, 0.74), width=1)
            self.create_text(cx + int(1 * s), cy, text="\uE768",
                             font=("Segoe MDL2 Assets", int(10 * s / 1.6)), fill=a)


class Toggle(tk.Canvas):
    """文字 + 胶囊开关，点一下切换，用来控制「标题自动中文」。"""

    def __init__(self, master, text, value=True, command=None, accent=ACCENT_FALLBACK,
                 bg=None, height=26):
        import tkinter.font as tkfont
        self.scale = scale_of(master)
        s = self.scale
        self._bg = bg or BG
        self._font = tkfont.Font(family="Microsoft YaHei UI", size=9)
        self._tw = self._font.measure(text)
        self._sw = int(34 * s)
        self._sh = int(18 * s)
        width = self._tw + int(10 * s) + self._sw + int(4 * s)
        super().__init__(master, bg=self._bg, highlightthickness=0, bd=0,
                         width=width, height=int(height * s), cursor="hand2")
        self.text = text
        self.value = value
        self.command = command
        self.accent = accent
        self._hover = False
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

    def _click(self, _e=None):
        self.value = not self.value
        self._draw()
        if self.command:
            self.command(self.value)

    def set(self, value):
        self.value = bool(value)
        self._draw()

    def _draw(self):
        self.delete("all")
        h = self.winfo_height()
        if h <= 2:
            return
        s = self.scale
        cy = h / 2
        fg = TEXT if self.value else SUB
        self.create_text(0, cy, text=self.text, anchor="w",
                         font=("Microsoft YaHei UI", 9), fill=fg)

        x1 = self._tw + int(10 * s)
        y1 = cy - self._sh / 2
        r = self._sh / 2
        fill = self.accent if self.value else ("#C9CED8" if self._hover else "#D8DCE4")
        _rrect(self, x1, y1, x1 + self._sw, y1 + self._sh, r, fill=fill, outline="")

        dot = r - int(2.5 * s)
        cx = (x1 + self._sw - r) if self.value else (x1 + r)
        self.create_oval(cx - dot, cy - dot, cx + dot, cy + dot,
                         fill="#FFFFFF", outline="")


class RoundButton(tk.Canvas):
    """圆角按钮：主按钮用模块主色实心，次按钮白底细描边。"""

    def __init__(self, master, text, command, primary=False, accent=None, bg=None,
                 pad_x=18, height=36):
        self.scale = scale_of(master)
        self.primary = primary
        self.accent = accent or TEXT
        self._bg = bg or BG
        self._hover = False
        self._pressed = False
        self.command = command
        self._pad = int(pad_x * self.scale)
        font = ("Microsoft YaHei UI", 9, "bold" if primary else "normal")
        self._font = font
        width = tkfont.Font(family=font[0], size=font[1],
                            weight=font[2] if len(font) > 2 else "normal").measure(text) + self._pad * 2
        super().__init__(master, bg=self._bg, highlightthickness=0, bd=0,
                         width=int(width), height=int(height * self.scale), cursor="hand2")
        self.text = text
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)

    def _enter(self, _e=None):
        self._hover = True
        self._draw()

    def _leave(self, _e=None):
        self._hover = False
        self._pressed = False
        self._draw()

    def _press(self, _e=None):
        self._pressed = True
        self._draw()

    def _release(self, _e=None):
        was = self._pressed
        self._pressed = False
        self._draw()
        if was:
            self.command()

    def set_text(self, text, pad_x=None):
        """改按钮文字（播放 / 暂停切换用），宽度跟着重算。"""
        self.text = text
        if pad_x is not None:
            self._pad = int(pad_x * self.scale)
        width = tkfont.Font(family=self._font[0], size=self._font[1],
                            weight=self._font[2] if len(self._font) > 2 else "normal"
                            ).measure(text) + self._pad * 2
        self.configure(width=int(width))
        self._draw()

    def set_primary(self, primary, pad_x=None):
        """切换主按钮 / 次按钮样式（频道条、音源条、榜单条选中态用）。"""
        self.primary = bool(primary)
        self._font = ("Microsoft YaHei UI", 9, "bold" if self.primary else "normal")
        if pad_x is not None:
            self._pad = int(pad_x * self.scale)
        width = tkfont.Font(family=self._font[0], size=self._font[1],
                            weight=self._font[2] if len(self._font) > 2 else "normal"
                            ).measure(self.text) + self._pad * 2
        self.configure(width=int(width))
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 2 or h <= 2:
            return
        s = self.scale
        r = int(9 * s)
        dy = int(1 * s) if self._pressed else 0

        if self.primary:
            fill = _blend(self.accent, "#000000", 0.10) if self._hover else self.accent
            fg = ON_ACCENT
            outline = ""
            if not self._pressed:
                _rrect(self, 1, 3, w - 1, h - 1, r, fill=SHADOW, outline="")
        else:
            fill = CARD_BG if not self._hover else SOFT
            fg = TEXT
            outline = BORDER_HOVER if self._hover else BORDER

        _rrect(self, 1, 1 + dy, w - 1, h - 3 + dy, r, fill=fill, outline=outline, width=1)
        self.create_text(w / 2, (h - 2) / 2 + dy, text=self.text, fill=fg, font=self._font)


class IconButton(tk.Label):
    """图标按钮（返回 / 齿轮）。"""

    def __init__(self, master, glyph, command, font=None):
        super().__init__(master, text=glyph, bg=BG, fg=TEXT, cursor="hand2",
                         padx=int(9 * scale_of(master)), pady=int(4 * scale_of(master)),
                         font=font or ("Segoe MDL2 Assets", 12))
        self.command = command
        self.bind("<Button-1>", lambda _e: self.command())
        self.bind("<Enter>", lambda _e: self.configure(fg="#000000", bg=SOFT))
        self.bind("<Leave>", lambda _e: self.configure(fg=TEXT, bg=BG))


class CircleDownloadButton(tk.Canvas):
    """「圆圈里一个向下的箭头」图标按钮：放在右上角设置齿轮旁边，点开下载管理页面。"""

    def __init__(self, master, command, bg=None, size=30):
        s = scale_of(master)
        self._s = s
        self._bg = bg or BG
        self._size = int(size * s)
        super().__init__(master, width=self._size, height=self._size, bg=self._bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.command = command
        self._hover = False
        self._draw()
        self.bind("<Button-1>", lambda _e: self.command())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))

    def _set_hover(self, hover):
        self._hover = hover
        self.configure(bg=SOFT if hover else self._bg)
        self._draw()

    def _draw(self):
        self.delete("all")
        s = self._s
        u = self._size
        cx = cy = u / 2.0
        fg = "#000000" if self._hover else TEXT
        stroke = max(1.5, 1.45 * s)
        # 外圈
        r = u / 2.0 - max(3.0, 2.8 * s)
        self.create_oval(cx - r, cy - r, cx + r, cy + r, outline=fg, width=stroke)
        # 向下的箭头：竖杆 + 两撇箭头
        top = cy - 6.2 * s
        tip = cy + 5.6 * s
        self.create_line(cx, top, cx, tip, fill=fg, width=max(1.6, 1.55 * s),
                         capstyle="round")
        wing = 4.2 * s
        self.create_line(cx - wing, tip - 4.0 * s, cx, tip, cx + wing, tip - 4.0 * s,
                         fill=fg, width=max(1.6, 1.55 * s),
                         capstyle="round", joinstyle="round")


class LineEntry(tk.Entry):
    """输入框：白底 + 细描边，聚焦时描边变模块主色。"""

    def __init__(self, master, textvariable=None, width=None, font_size=9, accent=None, bg=None):
        self.accent = accent or TEXT
        super().__init__(
            master, textvariable=textvariable, relief="flat", bd=0,
            bg=bg or CARD_BG, fg=TEXT, insertbackground=self.accent,
            highlightthickness=1, highlightbackground=BORDER, highlightcolor=self.accent,
            font=("Microsoft YaHei UI", font_size),
        )
        if width:
            self.configure(width=width)


class SearchBox(tk.Frame):
    """带放大镜图标的搜索框。"""

    def __init__(self, master, variable, accent, placeholder="搜索资源…", bg=None):
        s = scale_of(master)
        self._bg = bg or BG
        super().__init__(master, bg=self._bg)
        self.accent = accent
        self._s = s

        wrap = tk.Frame(self, bg=CARD_BG, highlightthickness=1,
                        highlightbackground=BORDER, highlightcolor=accent)
        wrap.pack(fill="x")
        self._wrap = wrap

        icon = tk.Label(wrap, text="\uE721", bg=CARD_BG, fg=SUB,
                        font=("Segoe MDL2 Assets", int(11 * s / 1.6)))
        icon.pack(side="left", padx=(int(10 * s), int(4 * s)))
        entry = tk.Entry(wrap, textvariable=variable, relief="flat", bd=0, bg=CARD_BG,
                         fg=TEXT, insertbackground=accent,
                         font=("Microsoft YaHei UI", 10))
        entry.pack(side="left", fill="x", expand=True, ipady=int(7 * s),
                   padx=(0, int(8 * s)))
        self.entry = entry

        entry.bind("<FocusIn>", lambda _e: wrap.configure(highlightbackground=accent))
        entry.bind("<FocusOut>", lambda _e: wrap.configure(highlightbackground=BORDER))
        self._placeholder = placeholder
        self._var = variable
        self._show_placeholder()
        entry.bind("<FocusIn>", lambda _e: self._clear_placeholder(), add="+")
        entry.bind("<FocusOut>", lambda _e: self._show_placeholder(), add="+")

    def _show_placeholder(self):
        if not self._var.get():
            self.entry.configure(fg="#9CA3AF")
            self._var.set(self._placeholder)
            self._ph = True
        else:
            self._ph = False

    def _clear_placeholder(self):
        if getattr(self, "_ph", False):
            self._var.set("")
            self.entry.configure(fg=TEXT)
            self._ph = False


class ScrollFrame(tk.Frame):
    """垂直滚动容器：把内容放进 .inner。"""

    def __init__(self, master, bg=None):
        self._bg = bg or BG
        super().__init__(master, bg=self._bg)
        self.canvas = tk.Canvas(self, bg=self._bg, highlightthickness=0, bd=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.bar = tk.Scrollbar(self, orient="vertical", command=self.canvas.yview,
                                width=10, bg=self._bg, troughcolor=self._bg,
                                activebackground=BORDER_HOVER, relief="flat", bd=0)
        self.bar.grid(row=0, column=1, sticky="ns")
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.canvas.configure(yscrollcommand=self._on_scroll)

        self.inner = tk.Frame(self.canvas, bg=self._bg)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.canvas.bind("<Enter>", lambda _e: self._bind_wheel(True))
        self.canvas.bind("<Leave>", lambda _e: self._bind_wheel(False))

    def _on_inner(self, _e=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event):
        self.canvas.itemconfigure(self._win, width=event.width)

    def _on_scroll(self, first, last):
        self.bar.set(first, last)
        # 内容不满一屏时隐藏滚动条
        if float(first) <= 0.0 and float(last) >= 1.0:
            self.bar.grid_remove()
        else:
            self.bar.grid()

    def _bind_wheel(self, on):
        if on:
            self.canvas.bind_all("<MouseWheel>", self._wheel)
        else:
            self.canvas.unbind_all("<MouseWheel>")

    def _wheel(self, event):
        self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")


def label(master, text, size=9, bold=False, fg=TEXT, bg=BG, **kwargs):
    font = ("Microsoft YaHei UI", size, "bold") if bold else ("Microsoft YaHei UI", size)
    return tk.Label(master, text=text, bg=bg, fg=fg, font=font, anchor="w", **kwargs)


def topbar(view, title, on_back=None, on_settings=None, scale=1.0, accent=None, bg=None,
           on_downloads=None):
    """统一的顶部栏：左侧返回箭头 + 标题，右侧「圆圈下箭头（下载管理）」+ 齿轮设置。"""
    bg = bg or BG
    bar = tk.Frame(view, bg=bg)
    bar.pack(fill="x", padx=int(22 * scale), pady=(int(16 * scale), int(8 * scale)))
    if on_back is not None:
        back = IconButton(bar, "\uE72B", on_back)
        back.configure(bg=bg)
        back.pack(side="left", padx=(0, int(4 * scale)))
    title_label = label(bar, title, size=12, bold=True, fg=accent or TEXT, bg=bg)
    title_label.pack(side="left")
    if on_settings is not None:
        gear = IconButton(bar, "\uE713", on_settings)
        gear.configure(bg=bg)
        gear.pack(side="right")
    if on_downloads is not None:
        dl_btn = CircleDownloadButton(bar, on_downloads, bg=bg)
        dl_btn.pack(side="right", padx=(0, int(4 * scale)), pady=(0, int(1 * scale)))
    return bar, title_label


def channel_tabs(master, tabs, active, command, accent=ACCENT_FALLBACK, scale=1.0,
                 note="", bg=None):
    """频道切换条：[素材库] [电影片库] … 当前频道用主色实心。

    tabs: [(id, 显示文字)]；command(id) 在点击时调用。返回 (row, {id: RoundButton})。
    """
    row = tk.Frame(master, bg=bg or BG)
    buttons = {}
    for tid, text in tabs:
        btn = RoundButton(row, text, lambda t=tid: command(t),
                          primary=(tid == active), accent=accent,
                          bg=bg, height=32, pad_x=14)
        btn.pack(side="left", padx=(0, int(8 * scale)))
        buttons[tid] = btn
    if note:
        label(row, note, size=8, fg="#9CA3AF", bg=bg or BG).pack(
            side="left", padx=(int(8 * scale), 0))
    return row, buttons
