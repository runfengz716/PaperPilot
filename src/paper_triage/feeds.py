"""Small allowlist of public lab publications lists; paste additional public links as plain text."""

import json
import re
import time
from datetime import datetime

from .retrieval import CN, PID, norm, read
from .storage import digest, write_json

SITES = {
    "tsail": (
        [
            "TSAIL",
            "Tsinghua Statistical Artificial Intelligence and Learning Group",
            "清华 TSAIL",
            "清华大学TSAIL",
            "清华大学 TSAIL",
            "清华统计人工智能与学习实验室",
        ],
        ["https://ml.cs.tsinghua.edu.cn/publications.html"],
    ),
    "sail": (
        [
            "Stanford AI Lab",
            "SAIL",
            "Stanford Artificial Intelligence Laboratory",
            "斯坦福 AI Lab",
            "斯坦福人工智能实验室",
        ],
        [
            "https://ai.stanford.edu/blog/neurips-2026/",
            "https://ai.stanford.edu/blog/icml-2025/",
            "https://ai.stanford.edu/blog/cvpr-2025/",
        ],
    ),
    "vision": (
        ["Stanford Computer Vision Lab", "Stanford Vision Lab", "斯坦福计算机视觉实验室"],
        ["https://vision.stanford.edu/publications.html"],
    ),
}


def match_site(name):
    return next((k for k, (names, _) in SITES.items() if norm(name) in map(norm, names)), None)


def get_ids(text):
    return list(dict.fromkeys(re.findall(r"(?<![\w.])(" + PID + r")(?:v\d+)?(?!\d)", text)))


def public_ids(key, cache, log):
    refs = {}
    for url in SITES[key][1]:
        file = cache / (digest(url) + ".json")
        try:
            if file.exists() and time.time() - file.stat().st_mtime < 86400:
                ids = json.loads(file.read_text(encoding="utf-8"))
            else:
                raw = read(url, 4_000_000).decode("utf-8", "replace")
                ids = list(dict.fromkeys(re.findall(r"arxiv\.org/(?:abs|pdf)/(" + PID + ")", raw, re.I)))
                if ids:
                    write_json(file, ids)
            if not ids:
                log("成果页暂未解析出 arXiv 链接 " + url)
            refs.update({pid: url for pid in ids})
        except (OSError, ValueError):
            log("无法读取成果页 " + url)
    return refs


def trending():
    items = json.loads(read("https://huggingface.co/api/daily_papers?limit=50"))
    rows = []
    for entry in items:
        item = entry["paper"]
        pid = re.sub("v[0-9]+$", "", item["id"])
        if re.fullmatch(PID, pid) and item.get("title"):
            repo = item.get("githubRepo") or ""
            rows.append(
                dict(
                    id=pid,
                    title=item["title"],
                    abstract=item.get("summary") or "",
                    authors=[p["name"] for p in item.get("authors", []) if p.get("name")],
                    published=item.get("publishedAt") or "",
                    updated="",
                    categories=[],
                    source="Hugging Face Daily Papers",
                    url="https://arxiv.org/abs/" + pid,
                    relation="社区精选 · " + datetime.now(CN).date().isoformat(),
                    repo=repo if re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+/?", repo) else "",
                )
            )
    return rows


def read_list(reader, refs, limit, local, log):
    known = {p["id"]: p for p in local}
    ids = list(refs)[: limit or None]
    if len(ids) < len(refs):
        log(f"成果页只核对 {len(ids)}/{len(refs)} 个公开链接。")
    rows = [known[i] for i in ids if i in known]
    missing = [i for i in ids if i not in known]
    for offset in range(0, len(missing), 50):
        batch = missing[offset : offset + 50]
        try:
            rows.extend(reader.feed("", "", "", len(batch), batch))
        except InterruptedError:
            raise
        except (OSError, ValueError):
            log("部分论文元数据加载失败，请稍后重试。")
            break
    if len(rows) < len(ids):
        log(f"仅找到 {len(rows)}/{len(ids)} 篇可读取的元数据。")
    return [dict(p, collection_page=refs[p["id"]]) for p in rows if p["id"] in refs]
