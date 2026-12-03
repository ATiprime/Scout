# -*- coding: utf-8 -*-
r"""翻译内核：资源标题中文化 + 中文检索词转英文。

四条通道（按顺序自动降级）：
- MyMemory：免费接口，整句翻译，标题批量并发；
- 有道词典 / 百度词典：整句额度用完后接管单词与短语；
- 自建 LibreTranslate：如果在设置里填了地址，作为额外备份；
- 离线词典（assets/en_zh.txt）：真断网时逐词直译。

译好的标题落盘到 …\cache\titles.json，避免重复消耗接口额度。
对外常用：translate_titles() / zh_to_en() / quick_zh() / offline_translate()。
"""

import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

MODES = ("auto", "online", "offline")
MODE_NAMES = {"auto": "自动", "online": "在线", "offline": "离线"}

MAX_ONLINE_CHARS = 480       # MyMemory 单次请求上限约 500 字节
TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z'’\-]*")
SENTENCE_RE = re.compile(r"(?<=[.!?;:。！？；：])\s+|\n+")

# 常见不规则变化，查不到原形时用
IRREGULAR = {
    "am": "be", "is": "be", "are": "be", "was": "be", "were": "be", "been": "be",
    "being": "be", "has": "have", "had": "have", "having": "have", "does": "do",
    "did": "do", "done": "do", "doing": "do", "went": "go", "gone": "go",
    "said": "say", "made": "make", "took": "take", "taken": "take", "came": "come",
    "got": "get", "gotten": "get", "saw": "see", "seen": "see", "knew": "know",
    "known": "know", "thought": "think", "bought": "buy", "brought": "bring",
    "found": "find", "gave": "give", "given": "give", "left": "leave", "felt": "feel",
    "kept": "keep", "held": "hold", "wrote": "write", "written": "write", "ran": "run",
    "sent": "send", "built": "build", "lost": "lose", "met": "meet", "paid": "pay",
    "spoke": "speak", "spoken": "speak", "stood": "stand", "taught": "teach",
    "told": "tell", "understood": "understand", "won": "win", "children": "child",
    "men": "man", "women": "woman", "feet": "foot", "teeth": "tooth", "mice": "mouse",
    "better": "good", "best": "good", "worse": "bad", "worst": "bad", "more": "many",
    "most": "many", "less": "little", "further": "far", "farther": "far",
}

# 高频短语，直译前先整体替换
PHRASES = (
    ("as well as", "以及"), ("in order to", "为了"), ("such as", "例如"),
    ("because of", "因为"), ("instead of", "而不是"), ("according to", "根据"),
    ("due to", "由于"), ("in terms of", "在……方面"), ("at least", "至少"),
    ("a lot of", "许多"), ("lots of", "许多"), ("plenty of", "大量"),
    ("as a result", "结果"), ("for example", "例如"), ("in fact", "事实上"),
    ("of course", "当然"), ("by the way", "顺便"), ("on the other hand", "另一方面"),
    ("so far", "到目前为止"), ("take place", "发生"), ("look for", "寻找"),
    ("find out", "找出"), ("set up", "建立"), ("carry out", "执行"),
    ("deal with", "处理"), ("depend on", "取决于"), ("refer to", "参考"),
    ("be able to", "能够"), ("be going to", "将要"), ("had better", "最好"),
    ("make sure", "确保"), ("point out", "指出"), ("come from", "来自"),
    ("look like", "看起来像"), ("run out of", "用完"), ("give up", "放弃"),
    ("turn on", "打开"), ("turn off", "关闭"), ("work out", "解决"),
    ("bring about", "带来"), ("break down", "崩溃"), ("check out", "查看"),
)

PUNCT_MAP = {",": "，", ".": "。", "!": "！", "?": "？", ":": "：", ";": "；"}

# 高频功能词直接给人工译法：词典里这些词多半是字母或词性释义，逐词翻会很怪
CORE = {
    "i": "我", "you": "你", "he": "他", "she": "她", "it": "它", "we": "我们",
    "they": "他们", "me": "我", "him": "他", "them": "他们", "us": "我们",
    "the": "", "a": "一个", "an": "一个", "to": "", "of": "的", "in": "在",
    "on": "在", "at": "在", "for": "为了", "with": "和", "and": "和", "or": "或",
    "but": "但是", "is": "是", "are": "是", "was": "是", "were": "是", "be": "是",
    "this": "这", "that": "那", "these": "这些", "those": "那些", "my": "我的",
    "your": "你的", "his": "他的", "her": "她的", "its": "它的", "our": "我们的",
    "their": "他们的", "do": "做", "does": "做", "did": "做", "not": "不",
    "no": "不", "yes": "是", "will": "将", "would": "会", "can": "能",
    "could": "能", "should": "应该", "may": "可能", "might": "可能", "must": "必须",
    "have": "有", "has": "有", "had": "有", "from": "从", "by": "通过",
    "as": "作为", "if": "如果", "there": "那里", "here": "这里", "what": "什么",
    "which": "哪个", "who": "谁", "when": "何时", "where": "哪里", "why": "为什么",
    "how": "如何", "all": "全部", "any": "任何", "some": "一些", "many": "许多",
    "much": "许多", "more": "更多", "most": "最多", "other": "其他", "one": "一",
    "two": "二", "first": "第一", "only": "只", "also": "也", "very": "非常",
    "file": "文件", "files": "文件", "download": "下载", "video": "视频",
    "audio": "音频", "book": "书", "books": "书", "search": "搜索", "link": "链接",
    "click": "点击", "open": "打开", "close": "关闭", "save": "保存",
    "folder": "文件夹", "website": "网站", "page": "页面", "data": "数据",
    "error": "错误", "code": "代码", "system": "系统", "user": "用户",
    "name": "名称", "type": "类型", "value": "值", "list": "列表", "item": "条目",
    "text": "文本", "image": "图片", "free": "免费", "music": "音乐", "song": "歌曲",
    "want": "想要", "need": "需要", "make": "制作", "sure": "确定", "get": "获取",
    "set": "设置", "run": "运行", "add": "添加", "remove": "移除", "delete": "删除",
    "update": "更新", "create": "创建", "show": "显示", "start": "开始", "stop": "停止",
    "time": "时间", "date": "日期", "size": "大小", "path": "路径", "key": "键",
    "button": "按钮", "window": "窗口", "icon": "图标", "font": "字体", "color": "颜色",
    "theme": "主题", "light": "浅色", "dark": "深色", "black": "黑色", "white": "白色",
    "red": "红色", "green": "绿色", "blue": "蓝色", "tool": "工具", "crawler": "爬虫",
    "crawl": "爬取", "spider": "爬虫", "scrape": "抓取", "translate": "翻译",
    "translation": "翻译", "english": "英文", "chinese": "中文", "word": "单词",
    "sentence": "句子", "language": "语言", "offline": "离线", "online": "在线",
    "network": "网络", "request": "请求", "response": "响应", "cache": "缓存",
    "speed": "速度", "fast": "快", "slow": "慢", "easy": "简单", "simple": "简单",
    "small": "小", "large": "大", "big": "大", "long": "长", "short": "短",
    "high": "高", "low": "低", "top": "顶部", "bottom": "底部", "left": "左",
    "right": "右", "center": "居中", "next": "下一个", "back": "返回", "home": "首页",
    "settings": "设置", "config": "配置", "version": "版本", "license": "许可",
    "author": "作者", "project": "项目", "source": "源码", "build": "构建",
    "install": "安装", "default": "默认", "sure": "确定", "please": "请",
    "web": "网页", "over": "越过", "jump": "跳", "resource": "资源",
    "resources": "资源", "content": "内容", "site": "站点", "media": "媒体",
    "quality": "质量", "style": "风格", "design": "设计", "support": "支持",
    "import": "导入", "export": "导出", "copy": "复制", "paste": "粘贴",
    "clear": "清空", "select": "选择", "mode": "模式", "auto": "自动",
    "manual": "手动", "test": "测试", "result": "结果", "loading": "加载中",
}

# 去掉 "n." "art." "prep." 这类词性前缀，以及 "[计]" 这类领域标签
POS_RE = re.compile(r"^(?:[a-z]{1,5}\.\s*)+", re.I)
TAG_RE = re.compile(r"\[[^\]]{1,10}\]")

_LEXICON = None


class TranslateError(Exception):
    """翻译失败，message 直接给界面展示。"""


def _asset_path(name):
    """兼容源码运行与 PyInstaller 单文件解压目录。"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", name)


# ---------------- 离线词典 ----------------

def load_lexicon():
    """惰性加载词典，失败返回空字典（此时离线模式会给出提示）。"""
    global _LEXICON
    if _LEXICON is not None:
        return _LEXICON
    table = {}
    try:
        with open(_asset_path("en_zh.txt"), encoding="utf-8") as handle:
            for line in handle:
                if not line or line.startswith("#") or "\t" not in line:
                    continue
                word, _, meaning = line.partition("\t")
                table[word.strip()] = meaning.strip()
    except Exception:  # noqa: BLE001
        table = {}
    _LEXICON = table
    return table


def lexicon_size():
    return len(load_lexicon())


def lemma_candidates(word):
    """给出可能的原形候选（复数、过去式、进行时、比较级…）。"""
    w = word.lower()
    if w in IRREGULAR:
        yield IRREGULAR[w]
    yield w
    if len(w) <= 3:
        return
    if w.endswith("ies"):
        yield w[:-3] + "y"
    if w.endswith("ied"):
        yield w[:-3] + "y"
    if w.endswith("es"):
        yield w[:-2]
    if w.endswith("s") and not w.endswith("ss"):
        yield w[:-1]
    if w.endswith("ing"):
        stem = w[:-3]
        yield stem
        yield stem + "e"
        if len(stem) > 2 and stem[-1] == stem[-2]:
            yield stem[:-1]
    if w.endswith("ed"):
        stem = w[:-2]
        yield stem
        yield stem + "e"
        if len(stem) > 2 and stem[-1] == stem[-2]:
            yield stem[:-1]
    if w.endswith("er"):
        yield w[:-2]
        yield w[:-1]
    if w.endswith("est"):
        yield w[:-3]
    if w.endswith("ly"):
        yield w[:-2]


def _clean_meaning(text):
    """词条释义太长，只留一条最短可读的中文。"""
    text = TAG_RE.sub("", text)
    text = POS_RE.sub("", text).strip()
    text = text.replace("...", "…")
    # 去掉 "（某个事件或场合的）" 这类补充说明前缀
    text = re.sub(r"^[（(][^）)]{1,20}[）)]", "", text).strip()
    first = re.split(r"[；;]", text)[0]
    first = re.split(r"[,，]", first)[0]
    return first.strip(" ，,;；。")


def lookup(word):
    """查词，命中返回中文，否则返回 None。"""
    table = load_lexicon()
    for cand in lemma_candidates(word):
        low = cand.lower()
        if low in CORE:
            return CORE[low]
        meaning = table.get(cand) or table.get(low)
        if meaning:
            return _clean_meaning(meaning)
    return None


def _convert_punct(text):
    return "".join(PUNCT_MAP.get(ch, ch) for ch in text)


def offline_translate(text, punct=True):
    """逐词直译：短语优先、词形还原、保留数字与未登录词。

    punct=False 用于标题：不把 ". :" 转成全角句号，避免 "Node.js" 变成 "节点。js"。
    """
    if not load_lexicon():
        raise TranslateError("离线词典缺失，请重新安装程序")

    # 先整体替换高频短语（长短语优先，避免被单词拆开）
    work = text
    for phrase, chinese in sorted(PHRASES, key=lambda p: -len(p[0])):
        work = re.sub(rf"\b{re.escape(phrase)}\b", f" {chinese} ", work, flags=re.I)

    out, pos = [], 0
    for match in TOKEN_RE.finditer(work):
        gap = work[pos:match.start()]
        if gap:
            out.append(_convert_punct(gap) if punct else gap)
        token = match.group(0)
        meaning = lookup(token)
        out.append(meaning if meaning is not None else token)
        pos = match.end()
    tail = work[pos:]
    if tail:
        out.append(_convert_punct(tail) if punct else tail)

    result = "".join(out)
    result = re.sub(r"[ \t]+", " ", result)
    # 中文之间不需要空格，中文与标点之间也不需要
    result = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff，。！？；：])", "", result)
    result = re.sub(r"(?<=[，。！？；：])\s+(?=[\u4e00-\u9fff])", "", result)
    result = re.sub(r"\s*([，。！？；：])\s*", r"\1", result)
    return result.strip()


# ---------------- 在线 ----------------

def _http_json(url, timeout):
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as exc:
        raise TranslateError(f"接口返回 {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise TranslateError("网络不通") from exc
    except TimeoutError as exc:
        raise TranslateError("请求超时") from exc
    except json.JSONDecodeError as exc:
        raise TranslateError("接口返回内容异常") from exc


def _http_post_json(url, payload, timeout):
    data = json.dumps(payload).encode()
    request = urllib.request.Request(url, data=data, headers={
        "User-Agent": UA, "Content-Type": "application/json",
        "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as exc:
        raise TranslateError(f"接口返回 {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise TranslateError("网络不通") from exc
    except TimeoutError as exc:
        raise TranslateError("请求超时") from exc
    except json.JSONDecodeError as exc:
        raise TranslateError("接口返回内容异常") from exc


# ---------------- 多通道在线翻译 ----------------
# 排序即优先级：整句优先 MyMemory；额度用完后自动退到词典通道与离线词典。

_PROVIDER_COOLDOWN = {}     # 通道名 -> 解除冷却的时间戳
_SETTINGS = {"email": "", "libre": ""}


def configure(email=None, libre_url=None):
    """由界面在启动 / 保存设置时注入可选配置（都留空也能正常工作）。"""
    if email is not None:
        _SETTINGS["email"] = (email or "").strip()
    if libre_url is not None:
        url = (libre_url or "").strip()
        if url and not url.startswith("http"):
            url = "https://" + url
        _SETTINGS["libre"] = url.rstrip("/")


def provider_status():
    """给设置页看的通道状态：[(名称, 是否可用)]。"""
    now = time.time()
    rows = [("MyMemory", now >= _PROVIDER_COOLDOWN.get("mymemory", 0)),
            ("有道词典", now >= _PROVIDER_COOLDOWN.get("youdao", 0)),
            ("百度词典", now >= _PROVIDER_COOLDOWN.get("baidu", 0))]
    if _SETTINGS["libre"]:
        rows.append(("自建 LibreTranslate", now >= _PROVIDER_COOLDOWN.get("libre", 0)))
    rows.append(("离线词典", bool(load_lexicon())))
    return rows


def _is_available(name):
    return time.time() >= _PROVIDER_COOLDOWN.get(name, 0)


def _mark_fail(name, seconds=600):
    _PROVIDER_COOLDOWN[name] = time.time() + seconds


def _mark_ok(name):
    _PROVIDER_COOLDOWN.pop(name, None)


def _wordlike(text):
    """词典通道只处理单词和两三个词的短语，整句交给它只会返回垃圾。"""
    words = [w for w in re.split(r"\s+", text.strip()) if w]
    return len(words) <= 3 and len(text) <= 40


def _p_mymemory(text, timeout, pair):
    query = urllib.parse.quote(text)
    url = (f"https://api.mymemory.translated.net/get?q={query}"
           f"&langpair={urllib.parse.quote(pair)}")
    if _SETTINGS["email"]:
        url += "&de=" + urllib.parse.quote(_SETTINGS["email"])
    data = _http_json(url, timeout)
    status = str(data.get("responseStatus", ""))
    if status != "200":
        message = str(data.get("responseDetails") or "通道不可用")
        if "QUERY LENGTH" in message.upper():
            raise TranslateError("这一段太长")
        if "DAILY" in message.upper() or "LIMIT" in message.upper():
            raise TranslateError("今日额度已用完")
        raise TranslateError(message[:50])
    out = html.unescape((data.get("responseData") or {}).get("translatedText") or "").strip()
    if not out:
        raise TranslateError("空结果")
    if "MYMEMORY WARNING" in out.upper():
        raise TranslateError("今日额度已用完")
    return out


def _p_youdao(text, timeout, pair):
    if not _wordlike(text):
        raise TranslateError("跳过")
    url = ("https://dict.youdao.com/suggest?num=1&doctype=json&q="
           + urllib.parse.quote(text))
    data = _http_json(url, timeout)
    entries = ((data.get("data") or {}).get("entries") or [])
    if not entries:
        raise TranslateError("词典里没有这个词")
    explain = str(entries[0].get("explain") or "").strip()
    meaning = _clean_meaning(explain)
    if not meaning or not re.search(r"[\u4e00-\u9fff]", meaning):
        raise TranslateError("没有中文释义")
    return meaning


def _p_baidu(text, timeout, pair):
    if not _wordlike(text):
        raise TranslateError("跳过")
    body = urllib.parse.urlencode({"kw": text}).encode()
    request = urllib.request.Request("https://fanyi.baidu.com/sug", data=body, headers={
        "User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
    except Exception as exc:  # noqa: BLE001
        raise TranslateError("接口不可用") from exc
    items = data.get("data") or []
    if not items:
        raise TranslateError("词典里没有这个词")
    meaning = _clean_meaning(str(items[0].get("v") or ""))
    if not meaning or not re.search(r"[\u4e00-\u9fff]", meaning):
        raise TranslateError("没有中文释义")
    return meaning


def _p_libre(text, timeout, pair):
    if not _SETTINGS["libre"]:
        raise TranslateError("未配置自建实例")
    source, target = (pair.split("|") + ["", ""])[:2]
    payload = {"q": text, "source": source.split("-")[0],
               "target": target.split("-")[0], "format": "text"}
    data = _http_post_json(_SETTINGS["libre"] + "/translate", payload, timeout)
    out = str(data.get("translatedText") or "").strip()
    if not out:
        raise TranslateError("空结果")
    return out


_PROVIDERS = {"mymemory": _p_mymemory, "youdao": _p_youdao,
              "baidu": _p_baidu, "libre": _p_libre}


def _provider_order(text, pair):
    order = ["mymemory"]
    if _wordlike(text):
        order += ["youdao", "baidu"]
    order.append("libre")
    return [name for name in order if _is_available(name)]


def _translate_chunk(chunk, timeout, pair):
    errors = []
    for name in _provider_order(chunk, pair):
        try:
            out = _PROVIDERS[name](chunk, timeout, pair)
            if out:
                _mark_ok(name)
                return out
        except TranslateError as exc:
            message = str(exc)
            if message != "跳过":
                _mark_fail(name)
                errors.append(f"{message}")
    if errors:
        raise TranslateError(errors[0])
    raise TranslateError("所有翻译通道都在冷却中")


def _split_chunks(text):
    """按句子切分并拼到不超过 MAX_ONLINE_CHARS 的块。"""
    chunks, current = [], ""
    for piece in SENTENCE_RE.split(text):
        piece = piece.strip()
        if not piece:
            continue
        if len(piece) > MAX_ONLINE_CHARS:
            # 超长单句直接硬切
            for i in range(0, len(piece), MAX_ONLINE_CHARS):
                part = piece[i:i + MAX_ONLINE_CHARS]
                if current:
                    chunks.append(current)
                    current = ""
                chunks.append(part)
            continue
        if len(current) + len(piece) + 1 > MAX_ONLINE_CHARS and current:
            chunks.append(current)
            current = piece
        else:
            current = f"{current} {piece}".strip()
    if current:
        chunks.append(current)
    return chunks


def online_translate(text, timeout=12, pair="en|zh-CN"):
    chunks = _split_chunks(text)
    if not chunks:
        raise TranslateError("没有可翻译的内容")
    parts = []
    for chunk in chunks:
        parts.append(_translate_chunk(chunk, timeout, pair))
    return " ".join(parts)


# ---------------- 对外 ----------------

class TranslateResult:
    def __init__(self, text, provider, note="", elapsed=0.0):
        self.text = text
        self.provider = provider
        self.note = note
        self.elapsed = elapsed


def translate(text, mode="auto", timeout=12):
    """翻译入口；mode: auto / online / offline。失败抛 TranslateError。"""
    text = (text or "").strip()
    if not text:
        raise TranslateError("请先输入要翻译的英文")
    if not re.search(r"[A-Za-z]", text):
        raise TranslateError("没有检测到英文内容")

    started = time.time()

    if mode == "offline":
        return TranslateResult(offline_translate(text), "离线词典",
                               "逐词直译，适合单词和短语", time.time() - started)

    if mode in ("auto", "online"):
        try:
            result = online_translate(text, timeout=timeout)
            return TranslateResult(result, "在线 · MyMemory", "", time.time() - started)
        except TranslateError as exc:
            if mode == "online":
                raise
            offline = offline_translate(text)
            return TranslateResult(offline, "离线词典",
                                   f"在线失败：{exc}；已切换离线直译",
                                   time.time() - started)

    raise TranslateError("未知的翻译模式")


# ---------------- 资源标题速译 ----------------

_TITLE_CACHE = {}      # 在线译名（空串表示这条没翻成）
_OFFLINE_CACHE = {}    # 离线兜底译名
_FAIL_COUNT = {}       # 翻不动的次数：两轮都失败就认定是专有名词，别再耗额度
_CORE_REVERSE = None
_REVERSE = None


def _core_reverse():
    """把人工小词表翻过来：中文 → 英文，准确率最高，优先用。"""
    global _CORE_REVERSE
    if _CORE_REVERSE is None:
        table = {}
        for english, chinese in CORE.items():
            if chinese and chinese not in table:
                table[chinese] = english
        _CORE_REVERSE = table
    return _CORE_REVERSE


def _build_reverse():
    """整本词典反查：中文短义 → 英文词（首次构建约 0.2 秒）。"""
    global _REVERSE
    if _REVERSE is not None:
        return _REVERSE
    table = {}
    for word, meaning in load_lexicon().items():
        cleaned = TAG_RE.sub("", meaning)
        for seg in re.split(r"[；;，,、]", cleaned):
            seg = POS_RE.sub("", seg).strip(" ，,;；。…")
            if not 1 <= len(seg) <= 6:
                continue
            if re.search(r"[\u4e00-\u9fff]", seg) and seg not in table:
                table[seg] = word
    _REVERSE = table
    return table


def quick_zh(text):
    """把英文资源标题速译成中文（纯本地逐词，带缓存）。

    返回空串表示不值得显示译名：原文已含中文，或者一个词都没命中词典。
    """
    text = (text or "").strip()
    if not text:
        return ""
    if text in _OFFLINE_CACHE:
        return _OFFLINE_CACHE[text]
    if re.search(r"[\u4e00-\u9fff]", text):
        _OFFLINE_CACHE[text] = ""
        return ""
    try:
        out = offline_translate(text, punct=False)
    except TranslateError:
        out = ""
    # 中文占比太低说明基本没命中，宁可不显示，也别给一串原文
    if len(re.findall(r"[\u4e00-\u9fff]", out)) < 2:
        out = ""
    _OFFLINE_CACHE[text] = out
    return out


def _title_cache_path():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "LazyCrawlerAssistant", "cache")
    try:
        os.makedirs(folder, exist_ok=True)
    except Exception:  # noqa: BLE001
        return None
    return os.path.join(folder, "titles.json")


def load_title_cache():
    """读磁盘上的历史译名，省掉重复请求（额度很宝贵）。"""
    global _TITLE_CACHE
    path = _title_cache_path()
    if not path or _TITLE_CACHE or not os.path.exists(path):
        return _TITLE_CACHE
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            _TITLE_CACHE = {str(k): str(v) for k, v in data.items() if isinstance(v, str)}
    except Exception:  # noqa: BLE001
        pass
    return _TITLE_CACHE


def save_title_cache():
    path = _title_cache_path()
    if not path:
        return
    try:
        data = dict(list(_TITLE_CACHE.items())[-3000:])
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        pass


def translate_titles(titles, timeout=8, workers=3):
    """批量在线翻译资源标题，返回 {原文: 中文}；翻不出来的条目不在结果里。

    免费接口偶尔会拒掉并发请求，所以失败的条目隔一会儿再补一轮。
    """
    load_title_cache()
    unique = [t for t in dict.fromkeys(titles) if t]
    todo = [t for t in unique
            if not _TITLE_CACHE.get(t)
            and _FAIL_COUNT.get(t, 0) < 2
            and not re.search(r"[\u4e00-\u9fff]", t)]

    if todo:
        from concurrent.futures import ThreadPoolExecutor

        def _one(title):
            try:
                return title, online_translate(title, timeout=timeout)
            except TranslateError:
                return title, ""

        def _run(batch):
            failed = []
            try:
                with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                    for title, chinese in pool.map(_one, batch):
                        chinese = chinese.strip()
                        if chinese and re.search(r"[\u4e00-\u9fff]", chinese):
                            _TITLE_CACHE[title] = chinese
                        else:
                            failed.append(title)
            except Exception:  # noqa: BLE001
                failed = list(batch)
            for title in failed:
                _FAIL_COUNT[title] = _FAIL_COUNT.get(title, 0) + 1
            return failed

        failed = _run(todo)
        # 第一轮偶发超时的补一轮；两轮都不行的，多半是专有名词，返回原文即可
        retry = [t for t in failed if _FAIL_COUNT.get(t, 0) < 2]
        if retry:
            time.sleep(0.6)
            _run(retry)
        save_title_cache()

    return {t: _TITLE_CACHE[t] for t in unique if _TITLE_CACHE.get(t)}


def reverse_lookup(zh):
    """中文 → 英文的离线兜底：先整体命中，再按最长片段拼。"""
    zh = re.sub(r"[\s，,。;；:：!！?？]", "", (zh or ""))
    if not zh:
        return ""
    core = _core_reverse()
    rev = _build_reverse()
    for table in (core, rev):
        if zh in table:
            return table[zh]

    out, i = [], 0
    while i < len(zh):
        for size in (4, 3, 2, 1):
            piece = zh[i:i + size]
            if len(piece) < size:
                continue
            word = core.get(piece) or rev.get(piece)
            if word:
                out.append(word)
                i += size
                break
        else:
            i += 1
    return " ".join(out)


def zh_to_en(text, timeout=10):
    """中文检索词 → 英文。在线优先（准），失败退回离线反查。返回 (英文, 来源)。"""
    text = (text or "").strip()
    if not text:
        raise TranslateError("请先输入中文关键词")
    if not re.search(r"[\u4e00-\u9fff]", text):
        return text, "原文"
    try:
        result = online_translate(text, timeout=timeout, pair="zh-CN|en")
        if result and re.search(r"[A-Za-z]", result):
            return result.strip(), "在线"
    except TranslateError:
        pass
    fallback = reverse_lookup(text)
    if fallback:
        return fallback, "离线"
    raise TranslateError("没能翻成英文，换个更常见的词试试")
