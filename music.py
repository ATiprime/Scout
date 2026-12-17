# -*- coding: utf-8 -*-
"""MusicFree 风格「音乐模块（音源插件）」层。

参照 MusicFree 的插件约定，把每个音乐平台封装成统一接口的「音源」：
  - search(keyword, page, limit)  -> (tracks, has_more)   搜索歌曲
  - resolve(track)                -> (url, headers) | None 取播放地址
  - lyric(track)                  -> LRC 文本               取歌词
  - charts()                      -> [(id, 名称)]          榜单列表
  - chart_tracks(chart_id, limit) -> [Track]              榜单歌曲

内置 5 个音源（均可单独开关）：
  netease  网易云音乐  搜索 + 播放地址 + 歌词 + 热歌/飙升/新歌/原创榜
  kuwo     酷我音乐    搜索 + 播放地址 + 歌词
  audius   Audius      免费独立音乐，搜索 + 直链 + 热门趋势
  itunes   iTunes      官方 30 秒试听片段
  library  素材库      设置里「音频」网址列表采集到的音频素材
"""

import ast
import json
import re
from dataclasses import dataclass, field
from html import unescape

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
TIMEOUT = 12

# (id, 显示名, 一句话说明) —— 设置页「音乐源」与模块顶部音源条共用
SOURCE_INFO = (
    ("netease", "网易云音乐", "搜索 · 歌词 · 热歌 / 飙升 / 新歌 / 原创榜"),
    ("kuwo", "酷我音乐", "搜索 · 歌词"),
    ("audius", "Audius", "免费独立音乐 · 直链播放与下载"),
    ("itunes", "iTunes 试听", "官方 30 秒试听片段"),
    ("library", "素材库", "设置里「音频」网址采集到的音频素材"),
)

NETEASE_CHARTS = (
    ("3778678", "热歌榜"),
    ("19723756", "飙升榜"),
    ("3779629", "新歌榜"),
    ("2884035", "原创榜"),
)


@dataclass
class Track:
    source: str
    id: str
    title: str
    artist: str = ""
    album: str = ""
    duration: int = 0            # 秒
    cover: str = ""
    extra: dict = field(default_factory=dict)

    def key(self):
        return f"{self.source}:{self.id}"

    def display(self):
        return f"{self.title} - {self.artist}" if self.artist else self.title


def _short(exc):
    raw = f"{type(exc).__name__}: {exc}"
    low = raw.lower()
    if "timed out" in low or "timeout" in low:
        return "连接超时"
    if "connection" in low:
        return "无法连接"
    if "certificate" in low or "ssl" in low:
        return "证书校验失败"
    return raw[:70]


def _get(url, params=None, headers=None, timeout=TIMEOUT):
    h = {"User-Agent": UA}
    if headers:
        h.update(headers)
    resp = requests.get(url, params=params, headers=h, timeout=timeout)
    resp.raise_for_status()
    return resp


def _clock_text(sec):
    sec = int(sec or 0)
    return f"{sec // 60}:{sec % 60:02d}"


def safe_filename(name, limit=80):
    """把「歌手 - 歌名」清成 Windows 能用的文件名。"""
    text = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", name or "")
    text = " ".join(text.split()).strip(" .")
    return (text[:limit] or "audio").strip(" .")


# ---------- 音源基类 ----------


class MusicSource:
    id = "base"
    name = "音源"
    tagline = ""
    needs_english = False        # 搜英文内容更准的音源（会自动把中文关键词译成英文）
    supports_lyric = True
    mci_ok = True                # 取到的流能否交给系统 MCI 播放（m4a/AAC 试听片段不行）

    def search(self, keyword, page=1, limit=20):
        """返回 (list[Track], has_more)。"""
        raise NotImplementedError

    def resolve(self, track):
        """返回 (直链, 附加请求头) 或 None（版权 / 试听受限等）。"""
        return None

    def lyric(self, track):
        """返回 LRC 文本，没有就返回空串。"""
        return ""

    def charts(self):
        return []

    def chart_tracks(self, chart_id, limit=30):
        return []


# ---------- 网易云音乐 ----------

NE_HEADERS = {"Referer": "https://music.163.com/"}


class NeteaseSource(MusicSource):
    id = "netease"
    name = "网易云音乐"
    tagline = "搜索 · 歌词 · 四大榜单"

    @staticmethod
    def _track(song):
        album = song.get("album") or {}
        artists = song.get("artists") or song.get("ar") or []
        artist = " / ".join(a.get("name", "") for a in artists if a.get("name"))
        duration = song.get("duration") or song.get("dt") or 0
        cover = album.get("picUrl") or (song.get("al") or {}).get("picUrl") or ""
        return Track(
            source="netease", id=str(song.get("id")), title=song.get("name", ""),
            artist=artist, album=album.get("name") or (song.get("al") or {}).get("name") or "",
            duration=int(duration) // 1000, cover=cover,
            extra={"fee": song.get("fee", 0)},
        )

    def search(self, keyword, page=1, limit=20):
        resp = _get("https://music.163.com/api/search/get/",
                    params={"s": keyword, "type": 1, "limit": limit,
                            "offset": max(0, page - 1) * limit},
                    headers=NE_HEADERS)
        data = (resp.json().get("result") or {})
        songs = data.get("songs") or []
        return [self._track(s) for s in songs], bool(data.get("hasMore"))

    def resolve(self, track):
        try:
            sid = int(track.id)
        except (TypeError, ValueError):
            return None
        resp = _get("https://music.163.com/api/song/enhance/player/url",
                    params={"ids": json.dumps([sid]), "br": 128000}, headers=NE_HEADERS)
        rows = (resp.json().get("data") or [])
        if rows and rows[0].get("url") and rows[0].get("code") == 200:
            return rows[0]["url"], {"Referer": "https://music.163.com/"}
        return None

    def lyric(self, track):
        resp = _get("https://music.163.com/api/song/lyric",
                    params={"id": track.id, "lv": 1, "kv": 1, "tv": -1}, headers=NE_HEADERS)
        return ((resp.json().get("lrc") or {}).get("lyric") or "").strip()

    def charts(self):
        return list(NETEASE_CHARTS)

    def chart_tracks(self, chart_id, limit=30):
        resp = _get("https://music.163.com/api/playlist/detail",
                    params={"id": chart_id}, headers=NE_HEADERS)
        result = resp.json().get("result") or {}
        tracks = result.get("tracks") or []
        return [self._track(t) for t in tracks[:limit]]


# ---------- 酷我音乐 ----------


def _loose_json(text):
    """酷我返回的是单引号 JS 对象，先按 JSON 解，不行再当 Python 字面量解。"""
    try:
        return json.loads(text.replace("'", '"'))
    except Exception:  # noqa: BLE001
        pass
    cleaned = text.replace(":null", ":None").replace(":true", ":True").replace(":false", ":False")
    return ast.literal_eval(cleaned)


def _clean_kuwo(text):
    text = unescape(str(text or "")).replace("\xa0", " ")
    text = text.replace("\\u0026", "&").replace("\\u0027", "'")
    return " ".join(text.split())


class KuwoSource(MusicSource):
    id = "kuwo"
    name = "酷我音乐"
    tagline = "搜索 · 歌词"

    @staticmethod
    def _track(item):
        rid = str(item.get("DC_TARGETID") or item.get("MUSICRID") or "").replace("MUSIC_", "")
        try:
            duration = int(item.get("DURATION") or 0)
        except (TypeError, ValueError):
            duration = 0
        pic = item.get("PICPATH") or ""
        if pic and not pic.startswith("http"):
            pic = "https://img4.kuwo.cn/star/starheads/" + pic.lstrip("/")
        return Track(
            source="kuwo", id=rid, title=_clean_kuwo(item.get("SONGNAME")),
            artist=_clean_kuwo(item.get("ARTIST")), album=_clean_kuwo(item.get("ALBUM")),
            duration=duration, cover=pic, extra={"pay": item.get("PAY", "0")},
        )

    def search(self, keyword, page=1, limit=20):
        resp = _get("https://search.kuwo.cn/r.s", params={
            "all": keyword, "ft": "music", "itemset": "web_2013", "client": "kt",
            "pn": max(0, page - 1), "rn": limit, "rformat": "json", "encoding": "utf8",
        })
        data = _loose_json(resp.text)
        rows = [self._track(x) for x in (data.get("abslist") or [])]
        try:
            total = int(data.get("TOTAL") or 0)
            has_more = page * limit < total
        except (TypeError, ValueError):
            has_more = len(rows) >= limit
        return rows, has_more

    def resolve(self, track):
        resp = _get("https://antiserver.kuwo.cn/anti.s", params={
            "type": "convert_url", "format": "mp3", "response": "url",
            "rid": f"MUSIC_{track.id}",
        })
        url = resp.text.strip()
        if url.startswith("http"):
            return url, {"Referer": "https://www.kuwo.cn/"}
        return None

    def lyric(self, track):
        resp = _get("https://m.kuwo.cn/newh5/singles/songinfoandlrc",
                    params={"musicId": track.id})
        rows = ((resp.json().get("data") or {}).get("lrclist") or [])
        lines = []
        for row in rows:
            try:
                sec = float(row.get("time") or 0)
            except (TypeError, ValueError):
                sec = 0.0
            text = (row.get("lineLyric") or "").strip()
            lines.append(f"[{int(sec) // 60:02d}:{sec % 60:05.2f}]{text}")
        return "\n".join(lines)


# ---------- Audius ----------


class AudiusSource(MusicSource):
    id = "audius"
    name = "Audius"
    tagline = "免费独立音乐"
    needs_english = True
    supports_lyric = False
    BASE = "https://discoveryprovider.audius.co/v1"

    @staticmethod
    def _track(item):
        cover = (item.get("artwork") or {}).get("150x150") or ""
        user = item.get("user") or {}
        return Track(
            source="audius", id=str(item.get("id")), title=item.get("title") or "",
            artist=user.get("name") or "", album=item.get("genre") or "",
            duration=int(item.get("duration") or 0), cover=cover,
            extra={"permalink": item.get("permalink") or ""},
        )

    def search(self, keyword, page=1, limit=20):
        resp = _get(self.BASE + "/tracks/search", params={
            "query": keyword, "limit": limit, "offset": max(0, page - 1) * limit,
            "app_name": "Scout",
        }, timeout=TIMEOUT + 4)
        rows = [self._track(x) for x in (resp.json().get("data") or [])]
        return rows, len(rows) >= limit

    def resolve(self, track):
        resp = requests.get(f"{self.BASE}/tracks/{track.id}/stream",
                            params={"app_name": "Scout"},
                            headers={"User-Agent": UA}, timeout=TIMEOUT + 6,
                            allow_redirects=True, stream=True)
        try:
            url = resp.url
            ok = resp.status_code == 200 and url.startswith("http")
        finally:
            resp.close()
        return (url, {}) if ok else None

    def charts(self):
        return [("trending", "热门趋势")]

    def chart_tracks(self, chart_id, limit=30):
        resp = _get(self.BASE + "/tracks/trending", params={
            "limit": limit, "app_name": "Scout"}, timeout=TIMEOUT + 4)
        return [self._track(x) for x in (resp.json().get("data") or [])[:limit]]


# ---------- iTunes 试听 ----------


class ItunesSource(MusicSource):
    id = "itunes"
    name = "iTunes 试听"
    tagline = "30 秒官方试听"
    needs_english = True
    supports_lyric = False
    mci_ok = False

    def search(self, keyword, page=1, limit=20):
        if page > 1:
            return [], False
        resp = _get("https://itunes.apple.com/search", params={
            "term": keyword, "media": "music", "entity": "song",
            "country": "us", "limit": min(limit, 50),
        })
        rows = []
        for item in resp.json().get("results") or []:
            preview = item.get("previewUrl") or ""
            if not preview:
                continue
            rows.append(Track(
                source="itunes", id=str(item.get("trackId") or ""),
                title=item.get("trackName") or "", artist=item.get("artistName") or "",
                album=item.get("collectionName") or "",
                duration=int(item.get("trackTimeMillis") or 0) // 1000,
                cover=item.get("artworkUrl100") or "",
                extra={"preview": preview},
            ))
        return rows, False

    def resolve(self, track):
        preview = (track.extra or {}).get("preview")
        if preview:
            return preview, {}
        return None


# ---------- 素材库（原「音频资源库」采集） ----------


class LibrarySource(MusicSource):
    id = "library"
    name = "素材库"
    tagline = "设置里「音频」网址采集"
    needs_english = True
    supports_lyric = False

    def __init__(self, libraries, crawl=None):
        self.libraries = list(libraries or [])
        self.crawl = dict(crawl or {})

    def search(self, keyword, page=1, limit=20):
        if page > 1:
            return [], False
        from scraper import Crawler  # 延迟导入，启动更快
        crawler = Crawler(proxy=self.crawl.get("proxy", ""),
                          timeout=self.crawl.get("timeout", 15),
                          limit=max(limit, 24),
                          cache_ttl=self.crawl.get("cache_ttl", 3600),
                          token=self.crawl.get("token", ""))
        items, _errors, _cached = crawler.crawl("audio", self.libraries, keyword)
        rows = []
        for item in items:
            rows.append(Track(
                source="library", id=item.url, title=item.title, artist=item.source,
                album=item.note, duration=0, cover="",
                extra={"url": item.url, "label": item.label,
                       "downloadable": bool(item.downloadable), "kind": item.kind},
            ))
        return rows[:limit], False

    def resolve(self, track):
        url = (track.extra or {}).get("url") or track.id
        if not url:
            return None
        path = url.split("?", 1)[0].split("#", 1)[0].lower()
        if path.endswith((".mp3", ".wav", ".m4a", ".aac", ".ogg", ".oga", ".flac", ".opus")):
            return url, {}
        return None


# ---------- 音源注册表 ----------


def build_sources(config):
    """按配置创建全部音源实例（不联网），返回 {id: MusicSource}（保持展示顺序）。"""
    crawl = getattr(config, "crawl", {}) or {}
    libs = (getattr(config, "libraries", {}) or {}).get("audio", [])
    sources = {
        "netease": NeteaseSource(),
        "kuwo": KuwoSource(),
        "audius": AudiusSource(),
        "itunes": ItunesSource(),
        "library": LibrarySource(libs, crawl),
    }
    return sources


def enabled_ids(config):
    flags = getattr(config, "music_sources", {}) or {}
    return [sid for sid, _n, _d in SOURCE_INFO if flags.get(sid, True) and sid in buildable()]


def buildable():
    return {"netease", "kuwo", "audius", "itunes", "library"}


def name_of(source_id):
    for sid, name, _d in SOURCE_INFO:
        if sid == source_id:
            return name
    return source_id


def _norm_title(text):
    text = (text or "").lower()
    text = re.sub(r"[\(\[（【].*?[\)\]）】]", "", text)
    text = re.sub(r"[^\w\u4e00-\u9fff]+", "", text)
    return text


def resolve_with_fallback(track, sources, enabled, note=None, skip=()):
    """先找当前音源；放不了（VIP / 版权受限）就按歌名去别的已启用音源换源。

    skip：播放时系统解码器放不了的音源（如 iTunes 的 m4a 试听），直接跳过。
    返回 (url, headers, 实际用到的 Track) 或 (None, None, None)。
    """
    skip = set(skip or ())
    src = sources.get(track.source)
    if src is not None and track.source not in skip:
        try:
            got = src.resolve(track)
        except Exception:  # noqa: BLE001
            got = None
        if got and got[0]:
            return got[0], got[1], track
    if note:
        note("这个音源放不了，正在换源…")
    query = f"{track.title} {track.artist.split('/')[0].strip()}"[:60]
    want = _norm_title(track.title)
    for sid in enabled:
        if sid == track.source or sid == "library" or sid in skip:
            continue
        other = sources.get(sid)
        if other is None:
            continue
        try:
            cands, _more = other.search(query, 1, 6)
        except Exception:  # noqa: BLE001
            continue
        for cand in cands:
            have = _norm_title(cand.title)
            if not want or not have or not (want in have or have in want or have[:4] == want[:4]):
                continue
            try:
                got = other.resolve(cand)
            except Exception:  # noqa: BLE001
                got = None
            if got and got[0]:
                return got[0], got[1], cand
    return None, None, None


def parse_lrc(text):
    """把 LRC 文本解析成 [(毫秒, 文本)]，去掉作词/作曲等元信息行。"""
    rows = []
    for raw in (text or "").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        stamps = re.findall(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]", raw)
        if not stamps:
            continue
        lyric = re.sub(r"\[[^\]]+\]", "", raw).strip()
        if not lyric:
            continue
        for m, s, frac in stamps:
            ms = int(m) * 60000 + int(s) * 1000
            if frac:
                ms += int(frac.ljust(3, "0")[:3])
            rows.append((ms, lyric))
    rows.sort(key=lambda r: r[0])
    return rows


__all__ = [
    "Track", "SOURCE_INFO", "NeteaseSource", "KuwoSource", "AudiusSource", "ItunesSource",
    "LibrarySource", "build_sources", "enabled_ids", "name_of", "resolve_with_fallback",
    "parse_lrc", "safe_filename", "_short",
]