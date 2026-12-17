# -*- coding: utf-8 -*-
"""电影片源层：豆瓣电影（榜单 / 搜索 / 资料）+ 哔哩哔哩（免费片源检索与取流）。

不依赖界面，所有函数都是阻塞的网络请求，调用方放到后台线程里执行。
本机网络实测可达：movie.douban.com 的榜单/搜索接口、img*.doubanio.com 封面（需带 Referer）、
api.bilibili.com 的搜索 / 播放地址接口（需 curl_cffi 浏览器指纹 + Referer）。
"""

import hashlib
import json
import os
import re
import threading
import time
from html import unescape
from pathlib import Path
from urllib.parse import quote, urlparse

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
DOUBAN_HEADERS = {"User-Agent": UA, "Referer": "https://movie.douban.com/"}
BILI_HEADERS = {"User-Agent": UA, "Referer": "https://search.bilibili.com/"}
TIMEOUT = 15

# 电影片库的四个频道（与设置无关，开箱即用）
CHARTS = (
    ("top", "豆瓣高分", "豆瓣高分榜"),
    ("hot", "热门电影", "豆瓣实时热门"),
    ("new", "最新上映", "豆瓣新片速递"),
    ("chinese", "华语电影", "豆瓣热门华语片"),
)

BILI_SEARCH_API = "https://api.bilibili.com/x/web-interface/search/type"
BILI_VIEW_API = "https://api.bilibili.com/x/web-interface/view"
BILI_PLAY_API = "https://api.bilibili.com/x/player/playurl"


def _cache_dir(sub):
    base = Path(os.environ.get("APPDATA") or Path.home()) / "LazyCrawlerAssistant" / "cache"
    folder = base / sub
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except Exception:  # noqa: BLE001
        pass
    return folder


def _short(exc):
    raw = f"{type(exc).__name__}: {exc}"
    low = raw.lower()
    if "timed out" in low or "timeout" in low:
        return "连接超时"
    if "connection" in low:
        return "无法连接"
    if "ssl" in low or "certificate" in low:
        return "证书校验失败"
    return raw[:70]


def _get_json(url, params=None, headers=None, proxy=""):
    kwargs = {"params": params, "headers": headers or {"User-Agent": UA},
              "timeout": TIMEOUT}
    if proxy:
        kwargs["proxies"] = {"http": proxy, "https": proxy}
    resp = requests.get(url, **kwargs)
    resp.raise_for_status()
    return resp.json()


# ---------- 豆瓣电影 ----------


def _movie(**kw):
    base = dict(id="", title="", sub="", year="", rating="", cover="", url="",
                genres="", people="", source="豆瓣")
    base.update({k: ("" if v is None else str(v)) for k, v in kw.items()})
    return base


def _year_of(text):
    m = re.search(r"(19|20)\d{2}", str(text or ""))
    return m.group(0) if m else ""


def douban_chart(kind="top", limit=24, proxy=""):
    """豆瓣榜单：返回 list[movie dict]。"""
    if kind == "top":
        data = _get_json("https://movie.douban.com/j/chart/top_list",
                         params={"type": "11", "interval_id": "100:90", "action": "",
                                 "start": 0, "limit": limit},
                         headers=DOUBAN_HEADERS, proxy=proxy)
        out = []
        for it in data or []:
            rank = it.get("rank")
            out.append(_movie(
                id=it.get("id"), title=it.get("title", ""),
                year=f"Top {rank}" if rank else _year_of(it.get("release_date")),
                rating=it.get("score", ""),
                cover=it.get("cover_url", ""),
                url=it.get("url", ""),
                genres=" / ".join(it.get("types") or []),
                people="主演：" + " / ".join((it.get("actors") or [])[:3])
                if it.get("actors") else "",
            ))
        return out[:limit]

    if kind == "hot":
        tag = "热门"
    elif kind == "chinese":
        tag = "华语"
    else:
        tag = ""
    if tag:
        data = _get_json("https://movie.douban.com/j/search_subjects",
                         params={"type": "movie", "tag": tag, "page_limit": limit,
                                 "page_start": 0},
                         headers=DOUBAN_HEADERS, proxy=proxy)
        out = []
        for it in (data or {}).get("subjects", []):
            out.append(_movie(
                id=it.get("id"), title=it.get("title", ""),
                rating=it.get("rate", ""), cover=it.get("cover", ""),
                url=it.get("url", ""),
                genres="新片" if it.get("is_new") else "",
            ))
        return out[:limit]

    # 最新上映：new_search_subjects（按时间倒序）
    data = _get_json("https://movie.douban.com/j/new_search_subjects",
                     params={"sort": "U", "range": "0,10", "tags": "电影", "start": 0},
                     headers={**DOUBAN_HEADERS, "Referer": "https://movie.douban.com/explore"},
                     proxy=proxy)
    out = []
    for it in (data or {}).get("data", []):
        directors = it.get("directors") or []
        casts = it.get("casts") or []
        people = ""
        if directors:
            people = "导演：" + " / ".join(directors[:2])
        elif casts:
            people = "主演：" + " / ".join(casts[:3])
        out.append(_movie(
            id=it.get("id"), title=it.get("title", ""),
            rating=it.get("rate", ""), cover=it.get("cover", ""),
            url=it.get("url", ""), people=people,
        ))
    return out[:limit]


def douban_search(keyword, limit=20, proxy=""):
    """豆瓣电影搜索（suggest 接口）：返回 list[movie dict]。"""
    keyword = (keyword or "").strip()
    if not keyword:
        return []
    data = _get_json("https://movie.douban.com/j/subject_suggest",
                     params={"q": keyword}, headers=DOUBAN_HEADERS, proxy=proxy)
    out = []
    for it in data or []:
        if it.get("type") != "movie":
            continue
        title = it.get("title", "")
        sub = it.get("sub_title", "")
        if sub == title:
            sub = ""              # 华语片 sub_title 就是片名本身，别重复显示一行
        out.append(_movie(
            id=it.get("id"), title=title, sub=sub, year=it.get("year", ""),
            cover=it.get("img", ""), url=it.get("url", ""),
        ))
    return out[:limit]


# ---------- 封面缓存 ----------

_cover_lock = threading.Lock()
_cover_mem = {}      # url -> bytes


def fetch_cover(url, proxy=""):
    """下载封面图并缓存，返回 bytes（或 None）。豆瓣图床要求带 Referer。"""
    if not url:
        return None
    url = url.replace("\\/", "/")
    with _cover_lock:
        if url in _cover_mem:
            return _cover_mem[url]
    path = _cache_dir("posters") / (hashlib.md5(url.encode("utf-8")).hexdigest() + ".img")
    data = None
    try:
        if path.exists() and time.time() - path.stat().st_mtime < 7 * 86400:
            data = path.read_bytes()
    except Exception:  # noqa: BLE001
        data = None
    if not data:
        try:
            kwargs = {"headers": {"User-Agent": UA, "Referer": "https://movie.douban.com/"},
                      "timeout": TIMEOUT}
            if proxy:
                kwargs["proxies"] = {"http": proxy, "https": proxy}
            resp = requests.get(url, **kwargs)
            if resp.status_code == 200 and len(resp.content) > 500:
                data = resp.content
                try:
                    path.write_bytes(data)
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001
            data = None
    if data:
        with _cover_lock:
            _cover_mem[url] = data
    return data


# ---------- 哔哩哔哩 ----------

_session_lock = threading.Lock()
_bili_sessions = {}   # proxy -> curl_cffi session


def _bili_session(proxy=""):
    """取一个带浏览器指纹的会话（curl_cffi）；首次打开首页拿 buvid 等 Cookie。"""
    key = (proxy or "").strip()
    with _session_lock:
        sess = _bili_sessions.get(key)
        if sess is not None:
            return sess
        try:
            from curl_cffi import requests as creq  # noqa: PLC0415
        except Exception:  # noqa: BLE001
            creq = None
        if creq is None:
            sess = requests.Session()
            sess.headers.update(BILI_HEADERS)
        else:
            kwargs = {"impersonate": "chrome"}
            if key:
                kwargs["proxies"] = {"http": key, "https": key}
            sess = creq.Session(**kwargs)
        try:
            sess.get("https://www.bilibili.com/", timeout=TIMEOUT)
        except Exception:  # noqa: BLE001
            pass
        _bili_sessions[key] = sess
        return sess


def _clean_title(text):
    text = re.sub(r"<[^>]+>", "", text or "")
    text = unescape(text)
    return " ".join(text.split()).strip()


def _duration_seconds(text):
    """B 站时长可能是 '298:39' 或 '1:02:03' 或纯秒数。"""
    if isinstance(text, (int, float)):
        return int(text)
    parts = str(text or "").strip().split(":")
    try:
        nums = [int(p) for p in parts if p != ""]
    except ValueError:
        return 0
    total = 0
    for n in nums:
        total = total * 60 + n
    return total


def _fmt_count(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return ""
    if n >= 100000000:
        return f"{n / 100000000:.1f} 亿"
    if n >= 10000:
        return f"{n / 10000:.1f} 万"
    return str(n)


def bilibili_search(query, page=1, proxy=""):
    """B 站综合搜索（视频），返回 list[dict]：[{bvid,title,author,duration,duration_sec,play,play_text,pic,url,desc}]"""
    sess = _bili_session(proxy)
    params = {"search_type": "video", "keyword": query, "page": page}
    headers = {"Referer": "https://search.bilibili.com/"}
    try:
        resp = sess.get(BILI_SEARCH_API, params=params, headers=headers, timeout=TIMEOUT)
        data = resp.json()
    except Exception:  # noqa: BLE001
        raise
    if data.get("code") != 0:
        raise RuntimeError(data.get("message") or "B 站搜索接口返回异常")
    out = []
    for it in (data.get("data") or {}).get("result") or []:
        bvid = it.get("bvid") or ""
        if not bvid:
            continue
        pic = it.get("pic") or ""
        if pic.startswith("//"):
            pic = "https:" + pic
        dur_sec = _duration_seconds(it.get("duration"))
        out.append(dict(
            bvid=bvid, title=_clean_title(it.get("title")),
            author=it.get("author", ""), duration=it.get("duration", ""),
            duration_sec=dur_sec, play=it.get("play", 0),
            play_text=_fmt_count(it.get("play")), pic=pic,
            url=f"https://www.bilibili.com/video/{bvid}",
            desc=_clean_title(it.get("description", ""))[:80],
        ))
    return out


def _rank_source(item, title, year=""):
    """给片源候选打分：越像「正片 / 完整版」越靠前，解说、预告、原声带往后退。"""
    text = f"{item['title']} {item.get('desc', '')}".lower()
    score = 0.0
    for word, delta in (("完整版", 22), ("全片", 18), ("正片", 16), ("电影", 4),
                        ("国语", 5), ("中字", 3), ("高清", 3), ("4k", 2), ("1080", 2),
                        ("修复", 6)):
        if word in text:
            score += delta
    for word, delta in (("解说", -28), ("一口气", -20), ("锐评", -18), ("影评", -22),
                        ("评论", -20), ("预告", -42), ("花絮", -18), ("片段", -16), ("混剪", -20),
                        ("reaction", -42), ("第一次看", -30), ("有声书", -60), ("有声", -24),
                        ("小说", -22), ("教学", -22), ("英语", -16), ("盘点", -14),
                        ("原声", -42), ("ost", -30), ("bgm", -30), ("配乐", -24), ("主题曲", -26),
                        ("合集", -22), ("电台", -24), ("广播", -22), ("精讲", -34),
                        ("无障碍", -12), ("伴奏", -20), ("ktv", -16)):
        if word in text:
            score += delta
    dur = item.get("duration_sec") or 0
    if dur >= 4800:        # 80 分钟以上，基本是正片
        score += 70
    elif dur >= 3600:
        score += 55
    elif dur >= 2400:
        score += 36
    elif dur >= 1200:
        score += 14
    elif dur >= 600:
        score -= 6
    elif dur > 0:
        score -= 18
    try:
        import math
        score += min(10.0, math.log10(max(1, int(item.get("play") or 0))) * 2.0)
    except Exception:  # noqa: BLE001
        pass
    if title and title[:4] in item["title"]:
        score += 4
    if year and str(year) in item["title"]:
        score += 6
    return score


def bilibili_sources(title, year="", limit=12, proxy=""):
    """按片名在 B 站找免费片源，返回按「像正片的程度」排好序的列表。"""
    title = (title or "").strip()
    if not title:
        return []
    queries = [f"{title} 完整版", f"{title} 电影"]
    merged, seen = [], set()
    errors = []
    for query in queries:
        try:
            rows = bilibili_search(query, 1, proxy)
        except Exception as exc:  # noqa: BLE001
            errors.append(_short(exc))
            continue
        for row in rows:
            if row["bvid"] in seen:
                continue
            seen.add(row["bvid"])
            row = dict(row)
            row["score"] = round(_rank_source(row, title, year), 1)
            merged.append(row)
    merged.sort(key=lambda r: -r["score"])
    # 4 秒以内的短视频基本不是片源，除非实在没得选
    good = [r for r in merged if r["duration_sec"] == 0 or r["duration_sec"] >= 240]
    return (good or merged)[:limit]


def bilibili_play_url(bvid, proxy="", qn=64, cid=None, title=""):
    """取 B 站视频的真实 mp4+音频合流地址（durl 形式，免登录最高约 720P）。

    qn：期望清晰度（120=4K 80=1080P 64=720P 32=480P 16=360P）；站点没开放时自动降到能给的画质。
    cid：分 P 的 cid，不给就自动取第 1P。
    """
    sess = _bili_session(proxy)
    referer = f"https://www.bilibili.com/video/{bvid}"
    headers = {"Referer": referer}
    if not cid:
        view = sess.get(BILI_VIEW_API, params={"bvid": bvid}, headers=headers,
                        timeout=TIMEOUT).json()
        if view.get("code") != 0:
            raise RuntimeError(view.get("message") or "取视频信息失败")
        data = view.get("data") or {}
        cid = data.get("cid")
        title = _clean_title(data.get("title", ""))
        if not cid:
            raise RuntimeError("没有拿到 cid")
    last_msg = ""
    tried = []
    for q in [qn, 64, 32, 16]:
        if q in tried:
            continue
        tried.append(q)
        resp = sess.get(BILI_PLAY_API, params={"bvid": bvid, "cid": cid, "qn": q,
                                               "fnval": 1, "fourk": 1},
                        headers=headers, timeout=TIMEOUT)
        try:
            info = resp.json()
        except Exception:  # noqa: BLE001
            last_msg = "播放地址接口返回异常"
            continue
        if info.get("code") != 0:
            last_msg = info.get("message") or "播放地址接口返回异常"
            continue
        durl = (info.get("data") or {}).get("durl") or []
        if not durl or not durl[0].get("url"):
            last_msg = "这个视频没有可下载的 mp4 流（可能是充电专属或付费内容）"
            continue
        return dict(
            url=durl[0]["url"], referer=referer, title=title,
            size=int(durl[0].get("size") or 0),
            quality=int(info["data"].get("quality") or q),
            format=info["data"].get("format") or "mp4",
        )
    raise RuntimeError(last_msg or "取播放地址失败")


# ---------- B 站链接解析（粘贴链接 / 短链 / BV 号 → 视频信息 + 可选清晰度） ----------

BVID_RE = re.compile(r"BV[0-9A-Za-z]{10}")
AV_RE = re.compile(r"(?<![0-9A-Za-z])[aA][vV](\d+)")
BILI_SHORT_RE = re.compile(r"(?:https?://)?(?:b23\.tv|bili2233\.cn)/[0-9A-Za-z]+")


def resolve_bilibili_link(text, proxy=""):
    """把粘贴进来的 B 站链接 / 分享文本 / BV 号解析成 BV 号。返回 (bvid, 错误文本)。"""
    src = (text or "").strip()
    if not src:
        return "", "先粘贴 B 站视频链接"
    m = BVID_RE.search(src)
    if m:
        return m.group(0), ""
    m = AV_RE.search(src)
    if m:
        return f"av{m.group(1)}", ""
    m = BILI_SHORT_RE.search(src)
    if m:
        short = m.group(0)
        if not short.startswith("http"):
            short = "https://" + short
        try:
            kwargs = {"headers": {"User-Agent": UA}, "timeout": TIMEOUT}
            if proxy:
                kwargs["proxies"] = {"http": proxy, "https": proxy}
            resp = requests.get(short, **kwargs)   # 跟随 302 到 bilibili.com/video/BV…
        except Exception as exc:  # noqa: BLE001
            return "", f"短链解析失败：{_short(exc)}"
        final = resp.url or ""
        hit = BVID_RE.search(final) or BVID_RE.search(resp.text or "")
        if hit:
            return hit.group(0), ""
        hit = AV_RE.search(final)
        if hit:
            return f"av{hit.group(1)}", ""
        return "", "短链没有跳到视频页，可能已失效"
    return "", "没识别到 B 站视频链接（支持 bilibili.com/video/BV…、b23.tv 短链、BV 号）"


def bilibili_video_info(target, proxy=""):
    """取 B 站视频详情（支持 BV 号或 av123），返回 dict（含标题、UP 主、封面、分 P、cid）。"""
    sess = _bili_session(proxy)
    target = (target or "").strip()
    params = {"aid": target[2:]} if target.lower().startswith("av") else {"bvid": target}
    headers = {"Referer": "https://www.bilibili.com/"}
    try:
        resp = sess.get(BILI_VIEW_API, params=params, headers=headers, timeout=TIMEOUT)
        data = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"取视频信息失败：{_short(exc)}") from exc
    if data.get("code") != 0:
        raise RuntimeError(data.get("message") or "取视频信息失败（视频可能已失效）")
    d = data.get("data") or {}
    pages = []
    for i, p in enumerate(d.get("pages") or []):
        pages.append(dict(
            page=int(p.get("page") or i + 1), cid=p.get("cid"),
            part=_clean_title(p.get("part") or f"P{i + 1}"),
            duration=int(p.get("duration") or 0),
        ))
    if not pages and d.get("cid"):
        pages.append(dict(page=1, cid=d.get("cid"), part="",
                          duration=int(d.get("duration") or 0)))
    bvid = d.get("bvid") or target
    pic = d.get("pic") or ""
    if pic.startswith("//"):
        pic = "https:" + pic
    return dict(
        bvid=bvid, aid=d.get("aid"), title=_clean_title(d.get("title") or ""),
        owner=((d.get("owner") or {}).get("name")) or "",
        duration=int(d.get("duration") or 0), pic=pic,
        desc=_clean_title(d.get("desc") or "")[:140],
        url=f"https://www.bilibili.com/video/{bvid}",
        pages=pages, cid=pages[0]["cid"] if pages else None,
    )


def bilibili_play_options(bvid, cid, proxy=""):
    """查询某视频（某分 P）当前免登录可选的清晰度。

    返回 dict：qualities=[{qn, desc}]（按站点给的顺序，通常由高到低），
    best=实际最高 qn，format='mp4'，size=字节。
    """
    sess = _bili_session(proxy)
    headers = {"Referer": f"https://www.bilibili.com/video/{bvid}"}
    resp = sess.get(BILI_PLAY_API, params={"bvid": bvid, "cid": cid, "qn": 120,
                                           "fnval": 1, "fourk": 1},
                    headers=headers, timeout=TIMEOUT)
    try:
        info = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("播放地址接口返回异常") from exc
    if info.get("code") != 0:
        raise RuntimeError(info.get("message") or "播放地址接口返回异常")
    d = info.get("data") or {}
    qns = d.get("accept_quality") or []
    descs = d.get("accept_description") or []
    qualities, seen = [], set()
    for i, qn in enumerate(qns):
        try:
            qn = int(qn)
        except (TypeError, ValueError):
            continue
        if qn in seen:
            continue
        seen.add(qn)
        desc = str(descs[i]) if i < len(descs) else f"清晰度 {qn}"
        qualities.append(dict(qn=qn, desc=desc))
    if not qualities:
        qn = int(d.get("quality") or 32)
        qualities = [dict(qn=qn, desc="默认画质")]
    durl = d.get("durl") or [{}]
    return dict(qualities=qualities, best=int(d.get("quality") or qualities[0]["qn"]),
                format=d.get("format") or "mp4", size=int(durl[0].get("size") or 0))


def bilibili_search_url(query):
    return "https://search.bilibili.com/all?keyword=" + quote(query)


def douban_search_url(keyword):
    return "https://www.douban.com/search?cat=1002&q=" + quote(keyword)


def domain_of(url):
    try:
        return (urlparse(url).netloc or "").replace("www.", "")
    except Exception:  # noqa: BLE001
        return ""


def dump_json(obj):
    return json.dumps(obj, ensure_ascii=False)