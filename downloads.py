# -*- coding: utf-8 -*-
"""下载记录与任务登记：所有走 engines.download_to 的下载都会在这里留一条记录。

- 记录存到 %APPDATA%\\LazyCrawlerAssistant\\downloads.json（最新在前，最多 500 条）
- 下载中的实时进度只放内存（_active），完成 / 失败 / 取消时才落盘
- 「下载管理」页面通过 snapshot() 取数据，通过 cancel / retry / delete_record 操作
"""
import json
import os
import threading
import time
import uuid
from pathlib import Path

MODULE_NAMES = {"video": "视频", "book": "书籍", "audio": "音频"}
STATUS_TEXT = {"downloading": "下载中", "done": "已完成", "failed": "失败", "cancelled": "已取消"}
MAX_RECORDS = 500

_lock = threading.RLock()
_records = []          # list[dict]，最新在前
_loaded = False
_active = {}           # record_id -> {"done": int, "total": int, "cancel": bool}


def _store_path():
    base = Path(os.environ.get("APPDATA") or Path.home()) / "LazyCrawlerAssistant"
    return base / "downloads.json"


def _load():
    global _loaded, _records
    if _loaded:
        return
    _loaded = True
    try:
        path = _store_path()
        if not path.exists():
            return
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = data.get("records") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            return
        out = []
        for row in rows:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            row.setdefault("module", "video")
            row.setdefault("title", "")
            row.setdefault("filename", "")
            row.setdefault("path", "")
            row.setdefault("error", "")
            row.setdefault("size", 0)
            row.setdefault("total", 0)
            row.setdefault("created", time.time())
            row.setdefault("updated", row["created"])
            if row.get("status") == "downloading":
                row["status"] = "failed"
                row["error"] = "上次下载被中断"
            out.append(row)
        _records = out
    except Exception:  # noqa: BLE001
        _records = []


def _save():
    try:
        path = _store_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 1, "records": _records[:MAX_RECORDS]},
                                  ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:  # noqa: BLE001
        pass


def _find(rid):
    for rec in _records:
        if rec.get("id") == rid:
            return rec
    return None


def _short_error(exc):
    text = str(exc or "").strip()
    low = text.lower()
    if "timed out" in low or "timeout" in low:
        return "连接超时"
    if "404" in text:
        return "资源不存在（404）"
    if "403" in text:
        return "被拒绝访问（403），可能需要 Referer 或登录"
    if "connection" in low:
        return "无法连接"
    if text in ("已取消",):
        return text
    return f"{type(exc).__name__}: {text}"[:90] if exc is not None and not isinstance(exc, str) else text[:90]


# ---------- 供 engines.download_to 调用 ----------


def record_start(module, title, url, dest_dir, referer="", filename=""):
    """新建一条「下载中」记录，返回 record_id。"""
    with _lock:
        _load()
        rid = uuid.uuid4().hex[:12]
        now = time.time()
        rec = {
            "id": rid, "module": module or "video",
            "title": (title or filename or "未命名").strip()[:120],
            "url": url or "", "referer": referer or "",
            "dir": dest_dir or "", "filename": filename or "",
            "path": "", "status": "downloading", "error": "",
            "size": 0, "total": 0, "created": now, "updated": now,
        }
        _records.insert(0, rec)
        if len(_records) > MAX_RECORDS:
            del _records[MAX_RECORDS:]
        _active[rid] = {"done": 0, "total": 0, "cancel": False}
        _save()
        return rid


def record_restart(rid, filename="", path=""):
    """重试：把已有记录重新置为「下载中」。"""
    with _lock:
        _load()
        rec = _find(rid)
        if rec is None:
            return False
        rec["status"] = "downloading"
        rec["error"] = ""
        rec["path"] = path or ""
        rec["size"] = 0
        rec["total"] = 0
        rec["updated"] = time.time()
        if filename:
            rec["filename"] = filename
        _active[rid] = {"done": 0, "total": 0, "cancel": False}
        _save()
        return True


def progress(rid, done, total=0):
    """更新内存里的实时进度（不落盘，界面轮询读取）。"""
    item = _active.get(rid)
    if item is not None:
        item["done"] = int(done or 0)
        if total:
            item["total"] = int(total)


def is_cancelled(rid):
    item = _active.get(rid)
    return bool(item and item.get("cancel"))


def record_done(rid, path=None, error=None, cancelled=False):
    """下载结束：写最终状态并落盘。"""
    with _lock:
        _load()
        _active.pop(rid, None)
        rec = _find(rid)
        if rec is None:
            return
        rec["updated"] = time.time()
        if error is None and path:
            rec["status"] = "done"
            rec["path"] = path
            rec["error"] = ""
            rec["filename"] = os.path.basename(path)
            try:
                rec["size"] = os.path.getsize(path)
            except OSError:
                rec["size"] = 0
            rec["total"] = rec["size"]
        elif cancelled:
            rec["status"] = "cancelled"
            rec["error"] = "已取消"
            rec["size"] = 0
        else:
            rec["status"] = "failed"
            rec["error"] = _short_error(error)
            rec["size"] = 0
        _save()


# ---------- 供下载管理页面调用 ----------


def snapshot():
    """返回所有记录的副本（最新在前），合并实时进度与文件是否存在。"""
    with _lock:
        _load()
        out = []
        for rec in _records:
            item = dict(rec)
            act = _active.get(item["id"])
            if act is not None:
                item["done"] = act.get("done", 0)
                item["total"] = act.get("total", 0)
            else:
                item["done"] = item.get("size", 0)
            path = item.get("path") or ""
            item["exists"] = bool(path) and os.path.exists(path)
            out.append(item)
        return out


def is_active(rid):
    return rid in _active


def has_active():
    return bool(_active)


def cancel(rid):
    """取消一个正在下载的任务；返回是否取消成功。"""
    with _lock:
        _load()
        item = _active.get(rid)
        if item is None:
            return False
        item["cancel"] = True
        return True


def delete_record(rid, delete_file=True):
    """移除一条记录；delete_file=True 时顺带删掉磁盘上的文件。返回 (是否成功, 错误文本)。"""
    with _lock:
        _load()
        if rid in _active:
            return False, "任务还在下载中，请先取消"
        rec = _find(rid)
        if rec is None:
            return False, "记录不存在"
        path = rec.get("path") or ""
        if delete_file and path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError as exc:
                return False, f"删除文件失败：{exc}"
        _records.remove(rec)
        _save()
        return True, ""


def remove_record_only(rid):
    """只移除记录，不动文件（失败 / 已取消的任务用）。"""
    return delete_record(rid, delete_file=False)


def retry(rid):
    """按原链接重新下载一次；返回 (是否已开始, 错误文本)。"""
    with _lock:
        _load()
        if rid in _active:
            return False, "任务正在下载中"
        rec = _find(rid)
        if rec is None:
            return False, "记录不存在"
        if not rec.get("url") or not rec.get("dir"):
            return False, "这条记录没有可重试的下载地址"
        url = rec["url"]
        folder = rec["dir"]
        referer = rec.get("referer", "")
        filename = rec.get("filename") or rec.get("title") or ""
        module = rec.get("module", "video")
        title = rec.get("title") or filename
    try:
        from engines import download_to  # noqa: PLC0415  （避免循环导入）
        download_to(url, folder, None, referer=referer, filename=filename,
                    module=module, title=title, record_id=rid)
        return True, ""
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def clear_missing():
    """清掉所有「文件已不在」的已完成记录，返回清掉的条数。"""
    with _lock:
        _load()
        keep, dropped = [], 0
        for rec in _records:
            if rec.get("status") == "done":
                path = rec.get("path") or ""
                if not path or not os.path.exists(path):
                    dropped += 1
                    continue
            keep.append(rec)
        if dropped:
            _records[:] = keep
            _save()
        return dropped


__all__ = [
    "MODULE_NAMES", "STATUS_TEXT", "record_start", "record_restart", "progress",
    "is_cancelled", "record_done", "snapshot", "is_active", "has_active", "cancel",
    "delete_record", "remove_record_only", "retry", "clear_missing",
]