# -*- coding: utf-8 -*-
"""Scrapling 采集层。

职责：把设置里配置的资源库网址抓成一条条可用资源（CrawlItem），
供模块页以商城卡片展示。所有网络请求都走 Scrapling 的 Fetcher
（基于 curl_cffi 的浏览器指纹请求），解析统一用它的 CSS 选择器。

设计要点：
- 延迟导入：Scrapling 首次导入约 1 秒，放到后台线程里做，避免拖慢启动。
- 多适配器：GitHub 仓库 → 读 README 抽链接；Gutenberg → 搜索页；Wikimedia → API；
  其他站点 → 抓页面里的媒体直链。
- 结果缓存：按「模块 + 库地址 + 关键词」缓存，默认 30 分钟，减少重复请求与限流。
- 失败可解释：网络异常翻译成短中文，交给界面显示，不抛到主线程。
"""

import base64
import hashlib
import json
import logging
import os
import re
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse

logging.getLogger("scrapling").setLevel(logging.ERROR)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

VIDEO_EXT = {"mp4", "webm", "ogv", "mkv", "mov", "m3u8", "flv", "avi", "m4v"}
AUDIO_EXT = {"mp3", "wav", "flac", "m4a", "ogg", "opus", "aac", "wma", "aiff"}
BOOK_EXT = {"epub", "pdf", "mobi", "azw3", "djvu", "cbz"}

# 资源库 README 里常见、但并不是资源的链接
SKIP_HOSTS = (
    "shields.io", "badgen.net", "badge", "travis-ci", "codecov.io", "coveralls.io",
    "snyk.io", "security", "twitter.com", "x.com", "discord.gg", "opencollective.com",
    "patreon.com", "paypal.me", "creativecommons.org", "choosealicense.com",
    "github.com/sindresorhus/awesome", "awesome.re", "raw.githubusercontent.com",
    "contributing.md", "code_of_conduct",
)
SKIP_SUFFIX = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".webp")

LINK_RE = re.compile(r"(?<!!)\[([^\]\n]{1,100})\]\(([^)\s]{2,300})\)")
MD_HEAD_RE = re.compile(r"^(#{1,6})\s*(.+?)\s*$")

# README 里哪些小标题下的链接属于哪个模块（用于把 3D 模型、图标之类的段落剔掉）
SECTION_WORDS = {
    "video": ("video", "videos", "footage", "film", "movie", "clip", "视频", "影像", "短片"),
    "audio": ("sound", "sounds", "music", "audio", "sfx", "音频", "音乐", "音效", "配乐"),
    "book": ("book", "books", "ebook", "ebooks", "reading", "图书", "书籍", "电子书", "书单"),
}

_fetcher_mod = None


def _load_fetcher():
    """首次调用时才导入 Scrapling（约 1 秒），并复用同一个 Fetcher。"""
    global _fetcher_mod
    if _fetcher_mod is None:
        from scrapling.fetchers import Fetcher  # noqa: PLC0415
        _fetcher_mod = Fetcher
    return _fetcher_mod


@dataclass
class CrawlItem:
    title: str
    url: str
    source: str          # 来源（仓库名或站点域名）
    label: str           # 卡片右上角标签：MP4 / 站点 / 图书 …
    kind: str            # video / audio / book / page
    downloadable: bool = False
    note: str = ""       # 卡片第二行的补充说明

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        return cls(**{k: data.get(k, "") for k in
                      ("title", "url", "source", "label", "kind")}
                   | {"downloadable": bool(data.get("downloadable")),
                      "note": data.get("note", "")})


def ext_of(url):
    path = urlparse(url).path
    name = os.path.basename(path)
    return os.path.splitext(name)[1].lower().lstrip(".")


def kind_of_ext(ext, fallback="page"):
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in BOOK_EXT:
        return "book"
    return fallback


def _clean(text):
    text = " ".join((text or "").split())
    text = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", "", text)
    return text.strip(" -–—|·")


def _write_log(exc):
    """把采集异常的完整堆栈写到配置目录，方便排查打包环境问题。"""
    try:
        import traceback
        path = (Path(os.environ.get("APPDATA") or Path.home())
                / "LazyCrawlerAssistant" / "crawl.log")
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] {exc!r}\n")
            handle.write(traceback.format_exc())
    except Exception:  # noqa: BLE001
        pass


def _cert_issue(exc):
    """判断是不是证书链校验失败（curl 60 / unable to get local issuer）。"""
    raw = f"{type(exc).__name__}: {exc}".lower()
    return ("certificate" in raw or "ca cert" in raw or "(60)" in raw
            or "verify" in raw and "ssl" in raw)


def _short_error(exc):
    """把底层异常翻译成用户能看懂的一句话。"""
    raw = f"{type(exc).__name__}: {exc}"
    low = raw.lower()
    if "timed out" in low or "timeout" in low:
        return "连接超时"
    if "could not connect" in low or "connection" in low and "reset" in low:
        return "无法连接"
    if "ssl" in low or "certificate" in low:
        return "证书校验失败"
    if "403" in raw or "429" in raw:
        return "请求被限流"
    if "404" in raw:
        return "页面不存在"
    return raw[:60]


def _section_matches(section, key):
    """小标题是否属于该模块（Videos 属于视频、Sounds & Music 属于音频…）。"""
    low = (section or "").lower()
    return any(word in low for word in SECTION_WORDS.get(key, ()))


def _label(key, ext):
    """卡片右上角的标签：有扩展名用扩展名，否则按模块给中文。"""
    if ext:
        return ext.upper()
    return {"video": "视频站", "audio": "音频站", "book": "书单"}.get(key, "站点")


def _looks_like_resource(url):
    low = url.lower()
    if any(low.endswith(sfx) for sfx in SKIP_SUFFIX):
        return False
    if any(host in low for host in SKIP_HOSTS):
        return False
    return True


class Crawler:
    """一次采集任务的执行者。线程内使用，不要跨线程共享实例。"""

    def __init__(self, proxy="", timeout=15, limit=24, cache_ttl=1800, cache_dir=None, token=""):
        self.proxy = (proxy or "").strip()
        self.token = (token or "").strip()
        self.timeout = max(5, int(timeout or 15))
        self.limit = max(6, int(limit or 24))
        self.cache_ttl = int(cache_ttl or 0)
        self.cache_dir = Path(cache_dir) if cache_dir else (
            Path(os.environ.get("APPDATA") or Path.home()) / "LazyCrawlerAssistant" / "cache")
        self.requests = 0
        self.last_error = ""
        self.relaxed_ssl = False

    # ---------- 网络 ----------

    def fetch(self, url, timeout=None):
        """GET 一个页面，失败返回 None 并记录 last_error。

        证书链在本机不完整时（公司代理、中间 CA 缺证书，curl 报 60），
        降级一次不校验证书的重试——公开资源站，能读内容比校验更重要。
        """
        self.last_error = ""
        # retries=1：国内网络下不通的域名不要反复重试，界面等不起
        kwargs = {"timeout": int(timeout or self.timeout), "retries": 1}
        if self.proxy:
            kwargs["proxy"] = self.proxy
        if self.token and "api.github.com" in url:
            # Token 只发给 GitHub 接口，避免泄露给其他站点
            kwargs["headers"] = {
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": USER_AGENT,
            }
        try:
            fetcher = _load_fetcher()
            self.requests += 1
            return fetcher.get(url, **kwargs)
        except Exception as exc:  # noqa: BLE001
            if _cert_issue(exc):
                try:
                    fetcher = _load_fetcher()
                    self.requests += 1
                    page = fetcher.get(url, **dict(kwargs, verify=False))
                    self.relaxed_ssl = True
                    return page
                except Exception as exc2:  # noqa: BLE001
                    self.last_error = _short_error(exc2)
                    _write_log(exc2)
                    return None
            self.last_error = _short_error(exc)
            _write_log(exc)
            return None

    def fetch_json(self, url):
        page = self.fetch(url)
        if page is None:
            return None
        try:
            return page.json()
        except Exception:  # noqa: BLE001
            self.last_error = "返回内容不是 JSON"
            return None

    # ---------- 缓存 ----------

    def _cache_path(self, key, url, keyword):
        raw = f"{key}|{url}|{keyword}|{self.limit}".encode("utf-8")
        return self.cache_dir / f"crawl_{hashlib.sha1(raw).hexdigest()[:16]}.json"

    def _read_cache(self, key, url, keyword):
        if self.cache_ttl <= 0:
            return None
        path = self._cache_path(key, url, keyword)
        try:
            if not path.exists():
                return None
            if time.time() - path.stat().st_mtime > self.cache_ttl:
                return None
            data = json.loads(path.read_text(encoding="utf-8"))
            return [CrawlItem.from_dict(d) for d in data.get("items", [])]
        except Exception:  # noqa: BLE001
            return None

    def _write_cache(self, key, url, keyword, items):
        if self.cache_ttl <= 0:
            return
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path = self._cache_path(key, url, keyword)
            payload = {"url": url, "time": time.time(),
                       "items": [i.to_dict() for i in items]}
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def clear_cache():
        folder = (Path(os.environ.get("APPDATA") or Path.home())
                  / "LazyCrawlerAssistant" / "cache")
        count = 0
        try:
            for path in folder.glob("crawl_*.json"):
                path.unlink(missing_ok=True)
                count += 1
        except Exception:  # noqa: BLE001
            pass
        return count

    # ---------- 对外入口 ----------

    def crawl(self, key, libraries, keyword="", progress=None):
        """采集一个模块的全部资源库，返回 (items, errors, cached_count)。"""
        keyword = (keyword or "").strip()
        items, errors, cached = [], [], 0
        seen = set()
        for url in libraries[:8]:
            url = (url or "").strip()
            if not url:
                continue
            host = (urlparse(url).netloc or "").replace("www.", "")
            if progress:
                progress(f"正在采集 {host or url} …")

            cached_items = self._read_cache(key, url, keyword)
            if cached_items is not None:
                cached += 1
                fresh = cached_items
            else:
                fresh = self._crawl_one(key, url, keyword)
                if fresh is None:            # None 表示这个库失败了
                    errors.append(f"{host or url}：{self.last_error or '采集失败'}")
                    continue
                self._write_cache(key, url, keyword, fresh)

            # 单个库最多贡献一半条数，避免某个大目录把整屏占满
            per_lib = max(8, self.limit // 2)
            for item in fresh[:per_lib]:
                if item.url in seen:
                    continue
                seen.add(item.url)
                items.append(item)

        items.sort(key=lambda i: (-self._score(i, keyword), 0 if i.downloadable else 1))
        return items[: self.limit], errors, cached

    @staticmethod
    def _score(item, keyword):
        score = 1 if item.downloadable else 0
        if keyword:
            hay = f"{item.title} {item.url} {item.note}".lower()
            if keyword.lower() in hay:
                score += 2
        return score

    def _crawl_one(self, key, url, keyword):
        """按站点类型分派适配器；返回 None 表示失败。"""
        parsed = urlparse(url if "://" in url else "https://" + url)
        host = parsed.netloc.lower()
        parts = [p for p in parsed.path.split("/") if p]

        if "github.com" in host and len(parts) >= 2:
            return self._from_github(key, parts[0], parts[1], keyword)
        if "gutenberg.org" in host:
            return self._from_gutenberg(key, keyword)
        if "wikimedia.org" in host or "wikipedia.org" in host:
            return self._from_wikimedia(key, keyword)
        return self._from_generic(key, url, keyword)

    # ---------- 适配器：GitHub ----------

    def _from_github(self, key, owner, repo, keyword):
        """读仓库 README，抽其中的资源链接（README 本身就是资源索引）。"""
        api = f"https://api.github.com/repos/{owner}/{repo}/readme"
        page = self.fetch(api)
        if page is None:
            return None
        if page.status == 403:
            self.last_error = "GitHub 接口限流（每小时 60 次，设置里填 Token 可提到 5000 次）"
            return None
        if page.status == 404:
            self.last_error = "仓库没有 README"
            return None
        if page.status != 200:
            self.last_error = f"GitHub 返回 {page.status}"
            return None
        try:
            data = page.json()
            markdown = base64.b64decode(data.get("content", "")).decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            self.last_error = "README 解析失败"
            return None

        return self._parse_markdown(markdown, owner, repo, key, keyword)

    def _parse_markdown(self, markdown, owner, repo, key, keyword):
        """把 README 里的 [标题](链接) 抽成资源条目，并按小标题归到对应模块。"""
        section = ""
        found, seen = [], set()
        for line in markdown.splitlines():
            head = MD_HEAD_RE.match(line.strip())
            if head:
                section = _clean(head.group(2))
                continue
            for title, link in LINK_RE.findall(line):
                item = self._make_item(_clean(title), link, owner, repo, key, section)
                if item is None or item.url in seen:
                    continue
                seen.add(item.url)
                found.append(item)

        # 只留该模块小标题下的段落（如 Videos / Sounds & Music / Books），
        # 否则「音频模块」会抓到同仓库里的 3D 模型和图标包。
        picked = [i for i in found if _section_matches(i.note, key)]
        if not picked and key == "book":
            picked = found          # 书库的 README 常常直接用一级标题罗列书目
        elif not picked:
            # 视频/音频库混着 3D、图标、字体等段落，没命中就只留关键词命中的条目
            picked = self._keyword_fallback(found, key)
        if key == "book" and len(picked) < 10:
            picked = picked + self._expand_sheets(found, owner, repo, key)
        if not picked:
            self.last_error = "这个库的 README 里没有该模块的资源"
            return []
        return self._filter(picked, keyword)

    @staticmethod
    def _keyword_fallback(items, key):
        """段落没命中时的兜底：只保留标题/链接里带模块词条目。"""
        words = {"video": ("video", "footage", "film", "movie", "视频", "影像"),
                 "audio": ("sound", "music", "audio", "sfx", "音频", "音乐", "音效")}
        words = words.get(key, ())
        return [i for i in items
                if any(w in f"{i.title} {i.url} {i.note}".lower() for w in words)]

    def _expand_sheets(self, items, owner, repo, key):
        """书库首页往往只是「书单目录」，再抓一层书单正文里的书名链接。"""
        sheets = [i for i in items if "/blob/HEAD/" in i.url and i.url.endswith(".md")]
        # 优先抓「书单」类文档，别去展开 CONTRIBUTING 这类仓库说明
        sheets.sort(key=lambda i: 0 if (
            "book" in i.note.lower() or "电子书" in i.note or "/books/" in i.url) else 1)
        sheets = sheets[:2]
        extra = []
        for sheet in sheets:
            path = sheet.url.split("/blob/HEAD/", 1)[1]
            # 用 GitHub contents 接口拿正文（raw.githubusercontent.com 在部分网络下不可达）
            data = self.fetch_json(
                f"https://api.github.com/repos/{owner}/{repo}/contents/{path}")
            if not data or "content" not in data:
                continue
            try:
                body = base64.b64decode(data["content"]).decode("utf-8", "ignore")
            except Exception:  # noqa: BLE001
                continue
            section = sheet.title
            for line in body.splitlines():
                head = MD_HEAD_RE.match(line.strip())
                if head:
                    section = _clean(head.group(2)) or section
                    continue
                for title, link in LINK_RE.findall(line):
                    if not link.startswith("http"):
                        continue
                    item = self._make_item(_clean(title), link, owner, repo, key, section)
                    if item is not None:
                        extra.append(item)
            if len(extra) >= self.limit * 2:
                break
        return extra

    @staticmethod
    def _make_item(title, link, owner, repo, key, section):
        """单条链接 → CrawlItem；不可用的链接返回 None。"""
        if len(title) < 2 or not link:
            return None
        if re.fullmatch(r":[a-z0-9_+\-]{2,20}:", title):
            return None          # README 里的 :copyright: 之类表情短码
        if link.startswith(("http://", "https://")):
            if not _looks_like_resource(link):
                return None
            url = link
        elif link.startswith(("#", "mailto:", "javascript:")):
            return None
        else:
            # README 里的相对链接：书单 .md 转成仓库浏览页，媒体文件转成 raw 直链
            path = link.split("#")[0].lstrip("./")
            ext = os.path.splitext(path)[1].lower().lstrip(".")
            if ext in (VIDEO_EXT | AUDIO_EXT | BOOK_EXT):
                url = f"https://raw.githubusercontent.com/{owner}/{repo}/HEAD/{path}"
            elif ext in ("md", "markdown"):
                url = f"https://github.com/{owner}/{repo}/blob/HEAD/{path}"
            else:
                return None

        ext = ext_of(url)
        return CrawlItem(
            title=title, url=url, source=f"{owner}/{repo}",
            label=_label(key, ext),
            kind=kind_of_ext(ext, key),
            downloadable=ext in (VIDEO_EXT | AUDIO_EXT | BOOK_EXT),
            note=section or f"github.com/{owner}/{repo}",
        )

    def _filter(self, items, keyword):
        """有关键词时优先返回命中的；没有关键词时按小标题交替取样，避免整屏同类。"""
        if not keyword:
            return self._interleave(items)
        kw = keyword.lower()
        hit = [i for i in items if kw in f"{i.title} {i.url} {i.note}".lower()]
        if len(hit) >= 6:
            return hit[: self.limit]
        rest = [i for i in items if i not in hit]
        return (hit + rest)[: self.limit]

    def _interleave(self, items):
        """按小标题分组，每组轮流取一条，让书单/素材站的分类都能露脸。"""
        groups, order = {}, []
        for item in items:
            key = item.note or ""
            if key not in groups:
                groups[key] = []
                order.append(key)
            groups[key].append(item)
        out = []
        while len(out) < self.limit:
            added = False
            for key in order:
                if groups[key]:
                    out.append(groups[key].pop(0))
                    added = True
                    if len(out) >= self.limit:
                        break
            if not added:
                break
        return out

    # ---------- 适配器：Gutenberg ----------

    def _from_gutenberg(self, key, keyword):
        if not keyword:
            self.last_error = "该站点需要关键词"
            return None
        url = f"https://www.gutenberg.org/ebooks/search/?query={quote(keyword)}"
        page = self.fetch(url)
        if page is None:
            return None
        if page.status != 200:
            self.last_error = f"站点返回 {page.status}（可能在维护）"
            return None
        items = []
        for card in page.css("li.booklink"):
            title = " ".join(card.css("span.title::text").getall()).strip()
            author = " ".join(card.css("span.subtitle::text").getall()).strip()
            links = card.css("a.link")
            if not links or not title:
                continue
            href = links[0].attrib.get("href", "")
            items.append(CrawlItem(
                title=_clean(title), url=urljoin("https://www.gutenberg.org", href),
                source="gutenberg.org", label="图书", kind="book",
                note=_clean(author) or "Project Gutenberg",
            ))
        return items[: self.limit]

    # ---------- 适配器：Wikimedia ----------

    def _from_wikimedia(self, key, keyword):
        if not keyword:
            self.last_error = "该站点需要关键词"
            return None
        search = f"filetype:{'video' if key == 'video' else 'audio'} {keyword}"
        api = ("https://commons.wikimedia.org/w/api.php?action=query&format=json"
               "&generator=search&gsrnamespace=6&gsrlimit=20"
               f"&gsrsearch={quote(search)}"
               "&prop=imageinfo&iiprop=url|mime|size")
        data = self.fetch_json(api)
        if not data:
            return None
        pages = (data.get("query") or {}).get("pages") or {}
        items = []
        for page_data in pages.values():
            info = (page_data.get("imageinfo") or [{}])[0]
            link = info.get("url")
            if not link:
                continue
            ext = ext_of(link)
            size = info.get("size") or 0
            items.append(CrawlItem(
                title=page_data.get("title", "").replace("File:", ""),
                url=link, source="commons.wikimedia.org",
                label=ext.upper() or "文件", kind=kind_of_ext(ext, key),
                downloadable=ext in (VIDEO_EXT | AUDIO_EXT),
                note=f"{size / 1048576:.1f} MB" if size else "Wikimedia Commons",
            ))
        return items[: self.limit]

    # ---------- 适配器：通用站点 ----------

    def _from_generic(self, key, url, keyword):
        """抓目标页面，收集其中的音视频/电子书直链。"""
        page = self.fetch(url)
        if page is None:
            return None
        if page.status >= 400:
            self.last_error = f"站点返回 {page.status}"
            return None
        items, seen = [], set()
        for anchor in page.css("a[href]"):
            href = (anchor.attrib.get("href") or "").strip()
            if not href or href.startswith(("javascript:", "#", "mailto:")):
                continue
            full = urljoin(url, href)
            ext = ext_of(full)
            if ext not in (VIDEO_EXT | AUDIO_EXT | BOOK_EXT):
                continue
            if full in seen:
                continue
            seen.add(full)
            title = _clean(anchor.text) or os.path.basename(urlparse(full).path)
            items.append(CrawlItem(
                title=title, url=full,
                source=(urlparse(url).netloc or "").replace("www.", ""),
                label=ext.upper(), kind=kind_of_ext(ext, key),
                downloadable=True, note="页面内直链",
            ))
        if not items:
            self.last_error = "页面里没有找到可下载的媒体直链"
            return None
        return items[: self.limit]
