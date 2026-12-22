"""Rebuildable local evidence index. Only original metadata and cached PDF pages enter FTS."""

import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from .retrieval import CN, PID, localdate
from .storage import digest

# Apply the same vocabulary to documents and questions. These are retrieval aliases,
# never substitutions in the displayed source or text supplied to the reader.
_TERMS = {
    "rag": "检索增强生成|检索增强|retrieval augmented generation",
    "retrieval": "检索|召回",
    "agent": "智能体|代理智能体|agents|agentic",
    "multiagent": "多智能体|multi agent|multi agents",
    "toolcalling": "工具调用|函数调用|tool calling|function calling|tool use",
    "memory": "记忆|memories",
    "reasoning": "推理",
    "planning": "任务规划|规划",
    "llm": "大语言模型|大型语言模型|语言大模型|大模型|large language model|large language models|llms",
    "vlm": "视觉语言模型|vision language model|vision language models|vlms",
    "multimodal": "多模态|multi modal",
    "hallucination": "幻觉|hallucinations",
    "alignment": "对齐",
    "safety": "安全性|安全",
    "evaluation": "评测|评估|evaluations",
    "benchmark": "基准测试|基准|benchmarks",
    "rl": "强化学习|reinforcement learning",
    "ml": "机器学习|machine learning",
    "nlp": "自然语言处理|natural language processing",
    "vision": "计算机视觉|computer vision|视觉",
    "deeplearning": "深度学习|deep learning",
    "diffusion": "扩散模型|扩散",
    "transformer": "变换器|transformers",
    "attention": "注意力机制|注意力",
    "finetuning": "微调|fine tuning",
    "distillation": "知识蒸馏|蒸馏",
    "robot": "机器人|robots|robotics",
    "embodied": "具身智能|具身",
    "recommendation": "推荐系统|推荐|recommender",
    "gnn": "图神经网络|graph neural network|graph neural networks|gnns",
    "graph": "图学习|graphs",
    "timeseries": "时间序列|时序预测|time series",
    "embedding": "嵌入|向量表示|embeddings",
}
_ALIASES = {a: k for k, v in _TERMS.items() for a in v.split("|")}
_SORTED = sorted(_ALIASES, key=len, reverse=True)
_EN = "|".join(re.escape(a) for a in _SORTED if a.isascii())
_ZH = "|".join(a for a in _SORTED if not a.isascii())
_ALIAS_RE = re.compile(rf"(?<![a-z0-9])(?:{_EN})(?![a-z0-9])|{_ZH}")
_INDEX_VERSION = 2  # Increment for tokenizer or chunking changes.
_QUALIFIERS = {
    "evaluation",
    "benchmark",
    "safety",
    "alignment",
    "reasoning",
    "memory",
    "planning",
    "hallucination",
}
_FILLER = re.compile(
    "请问|请|帮我|根据|这些|论文|文章|文献|知识库|总结|概括|介绍|关于|相关|最新|最近|如何|哪些|有什么|研究|进展|发展|趋势|方向|方法|分析|技术|领域|比较|有哪些|以及|的|中|和|与|了|是|吗|[0-9]+天"
)
_STOP = frozenset(
    [
        "a",
        "an",
        "the",
        "by",
        "in",
        "to",
        "for",
        "or",
        "on",
        "of",
        "as",
        "are",
        "and",
        "is",
        "at",
        "from",
        "with",
        "into",
        "that",
        "we",
        "our",
        "this",
        "these",
        "how",
        "what",
        "which",
        "about",
        "paper",
        "papers",
        "work",
        "research",
        "recent",
        "summarize",
        "explain",
        "find",
        "latest",
        "using",
        "based",
    ]
)


def _tokens(text, *, document=False):
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"(?<=[一-鿿])\s+(?=[一-鿿])", "", text)
    text = re.sub(r"[\s‐‑–—-]+", " ", text)
    text = _ALIAS_RE.sub(lambda m: " " + _ALIASES[m[0]] + " ", text)
    text = _FILLER.sub(" ", text)
    for word in re.findall(r"[一-鿿]+|[^\W_一-鿿]+", text):
        if "一" <= word[0] <= "鿿":
            yield from (word[i : i + 2] for i in range(len(word) - 1))
        elif word not in _STOP and len(word) > 1 and not word.isdigit():
            yield word
            if document:
                if word == "multiagent":
                    yield "agent"
                elif word == "rag":
                    yield "retrieval"
                elif word == "gnn":
                    yield "graph"


def _segments(raw):
    start = 0
    while start < len(raw):
        end = min(start + 900, len(raw))
        if end < len(raw):
            # Keep a sentence boundary when possible and overlap for phrases across windows.
            cut = max(raw.rfind(mark, start + 550, end) for mark in (". ", "。", "\n", " "))
            if cut >= 0:
                end = cut + 1
        if snippet := raw[start:end].strip():
            yield snippet
        if end == len(raw):
            break
        start = end - 140


def identifiers(query):
    """Map a requested arXiv identifier to its acceptable revisions (empty means latest)."""
    requested = {}
    for pid, rev in re.findall(r"(?<![a-z0-9])(" + PID + r")(v\d+)?(?![a-z0-9])", query, re.IGNORECASE):
        requested.setdefault(pid.casefold(), set()).add(rev.casefold())
    return requested


def has_new_topic(question):
    """Only generic follow-ups like '研究局限是什么' may fall back to the selected papers."""
    return bool(identifiers(question) or set(_tokens(question)).intersection(_TERMS))


def _pages(cache, p):
    # Use the same version-sensitive key as analysis_agents._pdf, never another
    # version, a cached generated summary, or a freshly downloaded document.
    key = digest(p["url"] + str(p.get("updated")) + str(p.get("version")))
    if key not in cache:
        return []
    try:
        level, pages = json.loads(cache[key].read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return []
    if level not in ("full", "excerpt") or not isinstance(pages, dict):
        return []
    return [
        (int(m[1]), s)
        for label, s in pages.items()
        if (m := re.fullmatch(r"第([1-9]\d{0,4})页", label)) and isinstance(s, str) and s.strip()
    ]


def canonical_papers(papers):
    """Resolve each revision once, retaining the same source row for the paper details pane."""
    latest = {}
    for row in papers:
        if not isinstance(row, dict):
            continue
        raw = str(row.get("id") or "").strip()
        pid = re.sub(r"v\d{1,4}$", "", raw)
        title = str(row.get("title") or "").strip()
        if not re.fullmatch(PID, pid) or not title:
            continue
        ver = str(row.get("version") or "")
        if ver.startswith(pid) and re.fullmatch(r"v\d{1,4}", ver[len(pid) :]):
            raw = ver
        version_number = int(raw[len(pid) + 1 :] or 0)
        rank = (version_number, str(row.get("updated") or ""), len(str(row.get("abstract") or "")))
        if pid not in latest or rank > latest[pid][0]:
            if pid != row.get("id"):
                row = dict(row, id=pid, version=raw, url="https://arxiv.org/abs/" + raw)
            latest[pid] = (rank, row)
    return {pid: row for pid, (_, row) in latest.items()}


def _snapshot(papers):
    result = {}
    for pid, row in papers.items():
        ver = str(row.get("version") or "")
        raw = ver if ver.startswith(pid) and re.fullmatch(r"v\d{1,4}", ver[len(pid) :]) else pid
        authors = row.get("authors") or []
        p = {
            "id": pid,
            "title": str(row["title"]).strip(),
            "url": "https://arxiv.org/abs/" + raw,
            "authors": authors if isinstance(authors, list) else [str(authors)],
            "published": str(row.get("published") or ""),
            "version": row.get("version"),
            "updated": row.get("updated"),
            "abstract": str(row.get("abstract") or ""),
            "arxiv_date": str(row["arxiv_date"]) if row.get("arxiv_date") else None,
        }
        result[pid] = p
    return result


class Knowledge:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "knowledge.db"
        with closing(self._connect()) as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS documents (
                    pid TEXT PRIMARY KEY, signature TEXT, metadata TEXT, day TEXT,
                    chunks INTEGER, pdf INTEGER, first_row INTEGER, last_row INTEGER
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS passages USING fts5(
                    pid UNINDEXED, source UNINDEXED, page UNINDEXED, raw UNINDEXED,
                    body, title, authors, tokenize='unicode61 remove_diacritics 0'
                );
            """)

    def _connect(self):
        return sqlite3.connect(self.path, timeout=30)

    @staticmethod
    def _stats(db, updated=0, removed=0):
        papers, chunks, pdfs = db.execute(
            "SELECT count(*),total(chunks),total(pdf) FROM documents"
        ).fetchone()
        return {
            "papers": papers,
            "chunks": int(chunks),
            "pdfPapers": int(pdfs),
            "updated": updated,
            "removed": removed,
        }

    def stats(self):
        with closing(self._connect()) as db:
            return self._stats(db)

    def sync(self, papers: list[dict]):
        """Atomically mirror a complete Workbench.library() snapshot."""
        return self.sync_canonical(canonical_papers(papers))

    def sync_canonical(self, papers):
        snapshot = _snapshot(papers)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            cache = {f.stem: f for f in (self.root / "cards" / "pages").glob("*.json")}
            old = {
                pid: (sig, a, b)
                for pid, sig, a, b in db.execute("SELECT pid,signature,first_row,last_row FROM documents")
            }
            removed = old.keys() - snapshot.keys()
            updated = 0
            for pid in [*removed, *snapshot]:
                p = snapshot.get(pid)
                if p:
                    pages = _pages(cache, p) if cache else []
                    signature = digest(
                        json.dumps([_INDEX_VERSION, p, pages], sort_keys=True, ensure_ascii=False)
                    )
                    if pid in old and old[pid][0] == signature:
                        continue
                if pid in old:
                    db.execute("DELETE FROM passages WHERE rowid BETWEEN ? AND ?", old[pid][1:])
                    db.execute("DELETE FROM documents WHERE pid=?", (pid,))
                if not p:
                    continue
                updated += 1
                abstract = p.pop("abstract")
                title = " ".join(_tokens(p["title"], document=True))
                authors = " ".join(_tokens(" ".join(map(str, p["authors"]))))
                texts = [("abstract", None, abstract)] if abstract.strip() else [("title", None, p["title"])]
                texts.extend(("pdf", n, s) for n, s in pages)
                first = last = None
                for source, page, text in texts:
                    for snippet in _segments(text):
                        last = db.execute(
                            "INSERT INTO passages VALUES (?,?,?,?,?,?,?)",
                            (
                                pid,
                                source,
                                page,
                                snippet,
                                " ".join(_tokens(snippet, document=True)),
                                title,
                                authors,
                            ),
                        ).lastrowid
                        first = first or last
                db.execute(
                    "INSERT INTO documents VALUES (?,?,?,?,?,?,?,?)",
                    (
                        pid,
                        signature,
                        json.dumps(p, ensure_ascii=False),
                        localdate(p),
                        last - first + 1,
                        int(bool(pages)),
                        first,
                        last,
                    ),
                )
            return self._stats(db, updated, len(removed))

    def search(self, query, limit=8, *, saved=None, days=0, kind="all"):
        """Return one contiguous, unmodified passage per paper. Scores are for ranking only."""
        if kind not in ("all", "abstract", "pdf"):
            raise ValueError("kind must be all, abstract or pdf")
        if limit <= 0 or (saved is not None and not saved):
            return []
        query = unicodedata.normalize("NFKC", str(query or ""))[:1024]
        ids = identifiers(query)
        terms = list(dict.fromkeys(_tokens(query)))[:32]
        # A general qualifier such as "evaluation" by itself cannot establish
        # relevance to "RAG evaluation". Allow several alternative subject areas.
        subjects = set(terms).intersection(_TERMS) - _QUALIFIERS
        # A broad term such as "LLM" must not replace a named technique in a
        # focused question. Explicit alternatives can match either subject.
        required = set()
        if not re.search(r"或者|或是|或|分别|对比|比较|\bor\b|\bvs\b", query, re.IGNORECASE):
            required = subjects.intersection({"rag", "multiagent", "toolcalling"})
            if "memory" in terms and subjects.intersection({"agent", "multiagent"}):
                required.add("memory")
        where = []
        params = []
        rank = "1.0"
        if ids:
            where.append("d.pid COLLATE NOCASE IN (" + ",".join("?" for _ in ids) + ")")
            params.extend(ids)
        elif terms:
            where.append("passages MATCH ?")
            params.append(" OR ".join('"' + t + '"' for t in terms))
            rank = "-bm25(passages,0,0,0,0,1,2,2)"
        else:
            return []
        if kind != "all":
            where.append("source=?")
            params.append(kind)
        if days > 0:
            today = datetime.now(CN).date()
            where.append("day BETWEEN ? AND ?")
            params.extend([(today - timedelta(days=min(days, 36500) - 1)).isoformat(), today.isoformat()])
        if saved is not None:
            where.append("d.pid IN (SELECT value FROM json_each(?))")
            params.append(json.dumps(list(saved)))
        # A virtual table scan to look up exact IDs otherwise touches every full-text row.
        join = (
            "documents d CROSS JOIN passages ON passages.rowid BETWEEN d.first_row AND d.last_row"
            if ids
            else "passages JOIN documents d ON d.pid=passages.pid"
        )
        sql = f"""SELECT d.pid,metadata,source,page,raw,body,title,authors,{rank},day
            FROM {join}
            WHERE {" AND ".join(where)} ORDER BY passages.rowid"""
        best = {}
        with closing(self._connect()) as db:
            for pid, meta, source, page, raw, body, title, authors, bm, day in db.execute(sql, params):
                if ids and pid in best:
                    continue
                body_words = set() if ids else set(body.split())
                words = body_words.union(title.split(), authors.split())
                matched = [pid] if ids else [t for t in terms if t in words]
                if not matched or (not ids and subjects and subjects.isdisjoint(matched)):
                    continue
                if not ids and not required.issubset(words):
                    continue
                body_matches = not ids and not body_words.isdisjoint(matched)
                if (
                    kind == "pdf"
                    and not ids
                    and not body_matches
                    and not set(matched).intersection(authors.split())
                ):
                    continue
                # Coverage dominates; use BM25 within a coverage tier. Prefer a passage
                # with actual text evidence over an arbitrary title-only PDF match.
                if ids:
                    score = 1.0
                else:
                    score = len(matched) + (0.5 + 0.5 * bm / (1 + bm) if body_matches else 0.0)
                if pid in best and best[pid][0] >= score:
                    continue
                paper = json.loads(meta)
                if ids:
                    versions = ids[pid.casefold()]
                    revision = paper["url"].removeprefix("https://arxiv.org/abs/")[len(pid) :]
                    if "" not in versions and revision not in versions:
                        continue
                best[pid] = (
                    score,
                    day,
                    dict(paper, source=source, page=page, snippet=raw, score=score, matched=matched),
                )
        return [
            row[2]
            for row in sorted(best.values(), key=lambda x: (x[0], x[1], x[2]["id"]), reverse=True)[:limit]
        ]
