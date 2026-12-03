# -*- coding: utf-8 -*-
"""从 endict（ECDICT 数据集）里抽取常用词，生成离线英汉词典 assets/en_zh.txt。

用法：python build_offline_dict.py <endict 仓库目录> [输出文件]
不传参数时，默认读当前目录下的 endict-main，写到 ../assets/en_zh.txt。

只保留小学 / 初中 / 高中 / CET4 / CET6 / 考研 词表里的词，避免把 340 万词条全塞进 exe。
输出格式：每行 `word<TAB>释义`，按字母序。
"""
import io
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "endict-main"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE.parent / "assets" / "en_zh.txt"

vocab_dir = SRC / "vocabulary"
wanted = set()
for path in sorted(vocab_dir.glob("*.json")):
    words = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(words, list):
        for w in words:
            if isinstance(w, str):
                wanted.add(w.strip().lower())
print(f"词表合计 {len(wanted)} 个词")

found = {}
start = time.time()
files = sorted((SRC / "dict").glob("*.json"))
for index, path in enumerate(files, 1):
    with io.open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or '"translation"' not in line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            word = (rec.get("word") or "").strip().lower()
            if word not in wanted or word in found:
                continue
            trans = [t.strip() for t in (rec.get("translation") or []) if t and t.strip()]
            if not trans:
                continue
            text = "；".join(trans)
            text = text.replace("\t", " ").replace("\r", " ").replace("\n", " ")
            if len(text) > 120:
                text = text[:118] + "…"
            found[word] = text
    if index % 100 == 0:
        print(f"  进度 {index}/{len(files)}，已收录 {len(found)}，{time.time()-start:.0f}s")

OUT.parent.mkdir(parents=True, exist_ok=True)
with io.open(OUT, "w", encoding="utf-8", newline="\n") as handle:
    handle.write("# 离线英汉词典：从 endict（数据源 ECDICT，MIT License）抽取常用词\n")
    for word in sorted(found):
        handle.write(f"{word}\t{found[word]}\n")

print(f"完成：{len(found)} 条 -> {OUT} ({OUT.stat().st_size/1024:.0f} KB), 用时 {time.time()-start:.0f}s")
