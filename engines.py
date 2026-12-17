# -*- coding: utf-8 -*-
"""资源引擎（骨架版）。

统一对外接口：
- parse(query, libraries) -> list[ResourceItem]
- download(url, dest_dir, progress_cb, done_cb) -> None

当前已实现「直接链接下载」；各资源站的解析规则需按站点接入，
在子类下方的 TODO 处补充即可。
"""
import os
import re
import shutil
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


@dataclass
class ResourceItem:
    name: str
    url: str
    fmt: str = ""
    size: str = ""
    source: str = ""
    status: str = "待解析"


def looks_like_url(text: str) -> bool:
    return bool(re.match(r"^https?://", text.strip(), re.I))


def unique_path(path):
    """同名文件已存在时追加 (1)(2)…"""
    base, ext = os.path.splitext(path)
    counter = 1
    out = path
    while os.path.exists(out):
        out = f"{base}({counter}){ext}"
        counter += 1
    return out


_BAD_NAME = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def _safe_name(filename, url):
    """下载保存用的文件名：调用方给了就用它（补齐扩展名），否则沿用网址里的文件名。"""
    if not filename:
        return _filename_from_url(url)
    name = " ".join(_BAD_NAME.sub(" ", filename).split()).strip(" .") or "download"
    if not os.path.splitext(name)[1]:
        ext = os.path.splitext(_filename_from_url(url))[1]
        if ext:
            name += ext
    return name


def download_to(url, dest_dir, done_cb=None, referer="", filename=""):
    """后台下载一个直链；结束时回调 done_cb(保存路径, 异常)。

    referer：部分站点（B 站 CDN、网易云等）要求带 Referer 才放行；
    filename：自定义保存名（不带扩展名时自动按链接补上）。
    """
    def _run():
        try:
            os.makedirs(dest_dir, exist_ok=True)
            dest = unique_path(os.path.join(dest_dir, _safe_name(filename, url)))
            headers = {"User-Agent": UA}
            if referer:
                headers["Referer"] = referer
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=60) as resp, open(dest, "wb") as out:
                shutil.copyfileobj(resp, out, 128 * 1024)
            if done_cb:
                done_cb(dest, None)
        except Exception as exc:  # noqa: BLE001
            if done_cb:
                done_cb(None, exc)

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    return thread


def _filename_from_url(url: str) -> str:
    path = urllib.parse.urlparse(url).path
    name = os.path.basename(path)
    name = urllib.parse.unquote(name)
    return name or "download"


def _guess_fmt(url: str) -> str:
    ext = os.path.splitext(_filename_from_url(url))[1].lstrip(".")
    return ext or "?"


class BaseEngine:
    module_name = "通用"

    def parse(self, query, libraries):
        items = []
        if looks_like_url(query):
            items.append(
                ResourceItem(
                    name=_filename_from_url(query),
                    url=query,
                    fmt=_guess_fmt(query),
                    source="直接链接",
                    status="可下载",
                )
            )
        for lib in libraries:
            items.append(
                ResourceItem(
                    name=f"资源库：{lib}",
                    url=lib,
                    source=self.module_name,
                    status="待接入解析器",
                )
            )
        return items

    def download(self, url, dest_dir, progress_cb=None, done_cb=None):
        """把直接链接下载到 dest_dir，进度/结果通过回调返回（在后台线程执行）。"""
        os.makedirs(dest_dir, exist_ok=True)
        dest = os.path.join(dest_dir, _filename_from_url(url))
        base, ext = os.path.splitext(dest)
        counter = 1
        while os.path.exists(dest):
            dest = f"{base}({counter}){ext}"
            counter += 1

        def _run():
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=60) as resp:
                    total = resp.headers.get("Content-Length")
                    total = int(total) if total and total.isdigit() else 0
                    done = 0
                    with open(dest, "wb") as f:
                        while True:
                            chunk = resp.read(128 * 1024)
                            if not chunk:
                                break
                            f.write(chunk)
                            done += len(chunk)
                            if progress_cb:
                                progress_cb(done, total)
                if done_cb:
                    done_cb(dest, None)
            except Exception as exc:  # noqa: BLE001
                if done_cb:
                    done_cb(None, exc)

        threading.Thread(target=_run, daemon=True).start()


class VideoEngine(BaseEngine):
    module_name = "视频"

    # TODO: 在此接入具体视频站解析（例如提取 mp4 / m3u8 直链后放入 ResourceItem）。


class AudioEngine(BaseEngine):
    module_name = "音频"

    # TODO: 在此接入具体音频站解析（例如提取 mp3 / flac 直链后放入 ResourceItem）。


class BookEngine(BaseEngine):
    module_name = "书籍"

    # TODO: 在此接入书籍站解析（例如提取 epub / pdf / txt 下载链接后放入 ResourceItem）。
