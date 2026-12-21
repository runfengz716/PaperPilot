"""Local signal directory. A name hit is a lead, never verified authorship."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import sqlite3
import unicodedata
import urllib.parse
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .retrieval import PID, openalex, read
from .storage import ROOT, digest

DEFAULT_CSV = ROOT / ".local" / "signals" / "信号源信息.csv"
KINDS = ("author", "institution", "lab")
STATUSES = ("seed", "followed", "candidate", "ignored")
CN = timezone(timedelta(hours=8))
TOPICS = {
    "多智能体": r"multi[ -]?agent",
    "Agent": r"\bagents?\b|agentic",
    "工具调用": r"tool[- ](?:use|using|calling)|function calling",
    "记忆": r"\bmemor(?:y|ies)\b",
    "规划": r"\bplanning\b",
    "评测": r"benchmark|evaluat",
    "多模态": r"multimodal|vision.language",
    "语言模型": r"language model|\bllms?\b",
    "强化学习": r"reinforcement learning",
    "机器人": r"\brobot",
    "检索": r"retrieval",
    "推理": r"\breasoning\b",
}


def _now():
    return datetime.now(CN).isoformat(timespec="seconds")


def _text(s):
    return " ".join(str(s or "").split())[:300]


def _key(s):
    return unicodedata.normalize("NFKC", _text(s)).casefold()


def _split(s):
    parts = s if isinstance(s, list) else re.split("[,，;；、]", str(s or ""))
    return list(dict.fromkeys(_text(x) for x in parts if _text(x)))[:80]


def _kind(name):
    return "lab" if re.search(r"实验室|\blabs?\b|\blaborator(?:y|ies)\b", name, re.I) else "institution"


def _pack(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


def _public(query, kind):
    if not query or kind not in KINDS:
        raise ValueError("请选择对象类型并输入名称")
    people = kind == "author"
    found = []
    errors = []
    try:
        records = openalex("authors" if people else "institutions", search=query, per_page=8)["results"]
        for row in records:
            org = "、".join(i["display_name"] for i in (row.get("last_known_institutions") or [])[:3])
            aliases = row.get("display_name_alternatives") or row.get("display_name_acronyms") or []
            found.append(
                dict(
                    name=row["display_name"],
                    kind=kind,
                    org=org or row.get("country_code") or "",
                    aliases=_split(aliases),
                    external_id=row["id"],
                    reason="OpenAlex · 索引成果 " + str(row.get("works_count", "?")),
                    orcid=row.get("orcid"),
                    ror=row.get("ror"),
                )
            )
    except (RuntimeError, KeyError, TypeError, ValueError):
        errors.append("OpenAlex 暂时不可用")
    if not people:
        try:
            base = "https://api.ror.org/v2/organizations?"
            rows = json.loads(read(base + urllib.parse.urlencode({"query": query})))["items"]
            for row in rows[:6]:
                names = row["names"]
                primary = next((n for n in names if "ror_display" in n["types"]), names[0])
                aliases = _split([n["value"] for n in names if n != primary])
                found.append(
                    dict(
                        name=primary["value"],
                        kind=kind,
                        aliases=aliases,
                        org="",
                        external_id=row["id"],
                        reason="ROR · 机构名称与别名",
                    )
                )
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            errors.append("ROR 暂时不可用")
    return {
        "items": found,
        "message": " · ".join([f"找到 {len(found)} 条公开索引记录，请核验后添加"] + errors),
    }


def references_fallback(pid: str):
    """Bounded public citation lookup. Only return works linked to an arXiv record."""
    if not re.fullmatch(PID, pid):
        raise ValueError("需要 arXiv 编号")
    fields = "externalIds,title,authors,publicationDate,abstract"
    url = "https://api.semanticscholar.org/graph/v1/paper/ARXIV:" + pid + "?"
    items = {}
    for direction, label in (("references", "参考文献 "), ("citations", "后续引用 ")):
        params = {"fields": ",".join(direction + "." + field for field in fields.split(","))}
        try:
            rows = json.loads(read(url + urllib.parse.urlencode(params)))[direction]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        for row in (rows or [])[:250]:
            paper_id = ((row or {}).get("externalIds") or {}).get("ArXiv") or ""
            if not re.fullmatch(PID, paper_id) or not row.get("title") or paper_id == pid:
                continue
            items[paper_id] = dict(
                id=paper_id,
                title=row["title"],
                published=row.get("publicationDate") or "",
                authors=[a["name"] for a in row.get("authors") or [] if a.get("name")],
                abstract=row.get("abstract") or "",
                url="https://arxiv.org/abs/" + paper_id,
                relation=label + pid,
                source="Semantic Scholar",
                categories=[],
                updated="",
            )
            if len(items) >= (40 if direction == "references" else 80):
                break
    return list(items.values())


def _records(raw):
    if raw is None:
        path = Path(os.getenv("PAPER_SIGNAL_DIR") or DEFAULT_CSV.parent) / DEFAULT_CSV.name
        if not path.is_file():
            raise ValueError("未找到默认信号源信息.csv，请选择 UTF-8 CSV 文件")
        raw = path.read_text(encoding="utf-8-sig")
    if not isinstance(raw, str) or len(raw) > 8_000_000:
        raise ValueError("请上传不超过 800 万字符的 CSV")
    stream = csv.DictReader(io.StringIO(raw.lstrip("\ufeff")))
    if "name" not in (stream.fieldnames or []):
        raise ValueError("CSV 缺少 name 列")
    records = {}
    seen = Counter()
    names = Counter()
    for row in stream:
        name = _text(row["name"])
        if not name:
            raise ValueError(f"第 {stream.line_num} 行缺少名称")
        names[_key(name)] += 1
        # Never assume a Twitter URL is an author ID. Repeated handles stay separate.
        key = _key(row.get("id") or row.get("screen_name") or name)
        seen[key] += 1
        uid = "csv:" + digest(key) + ":" + str(seen[key])
        records[uid] = _pack(
            dict(
                name=name,
                kind="author",
                org=_text(row.get("组织/机构/单位")),
                topics=_split(row.get("研究方向")),
                tags=_split(row.get("label")),
                activity=_text(row.get("论文活跃度")),
                qi=_text(row.get("是否为qi信号源")),
                handle=_text(row.get("screen_name")),
                origin="本地名单",
            )
        )
    if not records:
        raise ValueError("CSV 中没有可导入的姓名")
    return records, sum(n > 1 for n in names.values())


def _base(row):
    obj = dict(aliases=[], org="", external_id="", topics=[], origin="手动添加")
    obj.update(json.loads(row["data"]))
    obj.update(json.loads(row["override"]))
    obj.update(
        id=row["id"],
        status=row["status"],
        first_seen=row["created"],
        last_seen=row["changed"],
        archived=bool(row["archived"]),
        merged=[],
        duplicate=False,
    )
    return obj


def _fields(body):
    values = {k: _text(body[k]) for k in ("name", "kind", "org", "external_id", "ror", "orcid") if k in body}
    for key in ("aliases", "topics"):
        if key in body:
            values[key] = _split(body[key])
    if values.get("kind", "author") not in KINDS or not values.get("name", "ok"):
        raise ValueError("名称或类型无效")
    return values


class Network:
    def __init__(self, db: Path):
        self.db = Path(db)
        self.db.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS sn_entity (
                    id INTEGER PRIMARY KEY, uid TEXT UNIQUE, data TEXT NOT NULL,
                    override TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL, target INTEGER,
                    archived INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL, changed TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sn_paper (pid TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sn_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sn_log (
                    id INTEGER PRIMARY KEY, at TEXT NOT NULL, event TEXT NOT NULL,
                    entity INTEGER, before TEXT, after TEXT
                );
            """)

    @contextmanager
    def _connection(self, write=False):
        with closing(sqlite3.connect(self.db, timeout=20)) as con, con:
            con.row_factory = sqlite3.Row
            con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield con

    @staticmethod
    def _import(con, body):
        records, duplicates = _records(body.get("csv"))
        prior = dict(con.execute("SELECT uid,data FROM sn_entity WHERE uid LIKE 'csv:%' AND archived=0"))
        added = records.keys() - prior.keys()
        removed = prior.keys() - records.keys()
        changed = [key for key in records.keys() & prior.keys() if prior[key] != records[key]]
        info = dict(
            total=len(records),
            duplicates=duplicates,
            added=len(added),
            removed=len(removed),
            changed=len(changed),
            digest=digest(_pack(records)),
        )
        if body["action"] == "preview":
            return dict(message="仅预览，本次未写入名单", preview=info)
        if body.get("digest") and body["digest"] != info["digest"]:
            raise ValueError("文件内容已变化，请重新预览")
        now = _now()
        con.executemany("UPDATE sn_entity SET archived=1,changed=? WHERE uid=?", ((now, k) for k in removed))
        con.executemany(
            """
            INSERT INTO sn_entity(uid,data,status,created,changed) VALUES(?,?,'seed',?,?)
            ON CONFLICT(uid) DO UPDATE SET data=excluded.data,archived=0,changed=excluded.changed
        """,
            ((k, records[k], now, now) for k in list(added) + changed),
        )
        con.executemany(
            "INSERT INTO sn_log(at,event,entity,before,after) SELECT ?, 'csv', id, ?, ? FROM sn_entity WHERE uid=?",
            ((now, prior.get(k), records.get(k), k) for k in changed + list(removed)),
        )
        con.execute("INSERT OR REPLACE INTO sn_meta VALUES('imported_at',?)", (now,))
        return dict(message=f"已导入 {len(records)} 条，保留人工纠正。移除的记录仅归档。", preview=info)

    def action(self, body: dict):
        action = body.get("action")
        if action == "lookup":
            return _public(_text(body.get("q")), body.get("kind") or "author")
        now = _now()
        with self._connection(True) as con:
            if action in ("preview", "import"):
                return self._import(con, body)
            if action == "add":
                info = _fields(body)
                if not info.get("name"):
                    raise ValueError("请输入名称")
                info.setdefault("kind", "author")
                if info.get("external_id"):
                    if con.execute(
                        "SELECT id FROM sn_entity WHERE COALESCE(json_extract(override,'$.external_id'),json_extract(data,'$.external_id'))=? AND archived=0",
                        (info["external_id"],),
                    ).fetchone():
                        raise ValueError("该外部标识已存在，请编辑已有信号源")
                key = con.execute(
                    "INSERT INTO sn_entity(data,status,created,changed) VALUES(?,'candidate',?,?)",
                    (_pack(info), now, now),
                ).lastrowid
                return {"message": "已添加到候选库", "id": key}
            if action not in ("follow", "watch", "ignore", "merge", "undo", "edit"):
                raise ValueError("未知信号源操作")
            eid = int(body.get("id") or 0)
            row = con.execute("SELECT * FROM sn_entity WHERE id=?", (eid,)).fetchone()
            if not row or (row["target"] and action != "undo"):
                raise ValueError("信号源已合并或不存在")
            if action == "edit":
                patch = json.loads(row["override"]) | _fields(body)
                old = _base(row)
                if "name" in patch and patch["name"] != old["name"]:
                    patch["aliases"] = _split(patch.get("aliases", old["aliases"]) + [old["name"]])
                con.execute("UPDATE sn_entity SET override=?,changed=? WHERE id=?", (_pack(patch), now, eid))
            elif action == "merge":
                dest = int(body.get("target") or 0)
                target = con.execute(
                    "SELECT * FROM sn_entity WHERE id=? AND target IS NULL AND archived=0", (dest,)
                ).fetchone()
                if not target or dest == eid or _base(row)["kind"] != _base(target)["kind"]:
                    raise ValueError("请选择另一个同类型主记录")
                con.execute("UPDATE sn_entity SET target=?,changed=? WHERE id=?", (dest, now, eid))
            elif action == "undo":
                if not row["target"]:
                    last = con.execute(
                        "SELECT entity FROM sn_log JOIN sn_entity ON entity=sn_entity.id WHERE target=? AND event='merge' ORDER BY sn_log.id DESC LIMIT 1",
                        (eid,),
                    ).fetchone()
                    if not last:
                        raise ValueError("没有可撤销的合并")
                    eid = last[0]
                    row = con.execute("SELECT * FROM sn_entity WHERE id=?", (eid,)).fetchone()
                con.execute("UPDATE sn_entity SET target=NULL,changed=? WHERE id=?", (now, eid))
            else:
                status = {"follow": "followed", "watch": "candidate", "ignore": "ignored"}[action]
                con.execute("UPDATE sn_entity SET status=?,changed=? WHERE id=?", (status, now, eid))
            after = con.execute("SELECT * FROM sn_entity WHERE id=?", (eid,)).fetchone()
            con.execute(
                "INSERT INTO sn_log(at,event,entity,before,after) VALUES(?,?,?,?,?)",
                (now, action, eid, _pack(dict(row)), _pack(dict(after))),
            )
            return {
                "message": {
                    "merge": "已合并，可从主记录撤销",
                    "undo": "已撤销合并",
                    "edit": "已保存人工纠正",
                    "follow": "已关注",
                    "watch": "已加入观察",
                    "ignore": "已忽略",
                }[action]
            }

    @staticmethod
    def _directory(con):
        rows = {r["id"]: r for r in con.execute("SELECT * FROM sn_entity")}
        entities = {
            i: _base(r)
            for i, r in rows.items()
            if not r["target"] and (not r["archived"] or r["status"] == "followed" or r["override"] != "{}")
        }
        for row in rows.values():
            root = row["target"]
            if not root:
                continue
            while rows[root]["target"]:
                root = rows[root]["target"]
            if root not in entities:
                continue
            e = entities[root]
            extra = _base(row)
            e["merged"].append(row["id"])
            e["aliases"] = list(dict.fromkeys(e["aliases"] + [extra["name"]] + extra["aliases"]))
            for k in ("external_id", "org", "orcid", "ror"):
                if not e.get(k) and extra.get(k):
                    e[k] = extra[k]
            e["topics"] = list(dict.fromkeys(e["topics"] + extra["topics"]))
        index = defaultdict(set)
        for eid, e in entities.items():
            for term in [e["name"], *e["aliases"]]:
                index[(e["kind"], _key(term))].add(eid)
            if e["external_id"]:
                index[(e["kind"], _key(e["external_id"]))].add(eid)
        for ids in index.values():
            if len(ids) > 1:
                for eid in ids:
                    entities[eid]["duplicate"] = True
        return entities, index

    def resolve(self, name: str):
        with self._connection() as con:
            entities, index = self._directory(con)
            return [entities[i] for kind in KINDS for i in sorted(index.get((kind, _key(name)), ()))]

    def follows(self):
        with self._connection() as con:
            return [e for e in self._directory(con)[0].values() if e["status"] == "followed"]

    def members(self, name: str):
        """CSV affiliation candidates, not proof of an individual paper's attribution."""
        with self._connection() as con:
            entities, index = self._directory(con)
            keys = {_key(name)}
            for kind in ("institution", "lab"):
                for i in index.get((kind, _key(name)), ()):
                    keys.update(map(_key, [entities[i]["name"], *entities[i]["aliases"]]))
            return [
                e
                for e in entities.values()
                if e["kind"] == "author"
                and e["status"] != "ignored"
                and keys.intersection(map(_key, _split(e["org"])))
            ]

    def bookmark(self, pid, saved):
        with self._connection(True) as con:
            row = con.execute("SELECT data FROM sn_paper WHERE pid=?", (pid,)).fetchone()
            if row:
                data = json.loads(row[0])
                data["saved"] = saved
                con.execute("UPDATE sn_paper SET data=? WHERE pid=?", (_pack(data), pid))

    def discover(self, papers: list[dict]):
        now = _now()
        new = updated = count = 0
        with self._connection(True) as con:
            _, index = self._directory(con)
            for p in papers:
                pid = re.sub(r"v\d+$", "", _text(p.get("id")))
                if not pid or not p.get("title"):
                    continue
                record = con.execute("SELECT data FROM sn_paper WHERE pid=?", (pid,)).fetchone()
                old = json.loads(record[0]) if record else {}
                # Partial scans must not erase evidence from richer sources.
                authors = list(dict.fromkeys(_text(s) for s in (p.get("authors") or []) if _text(s)))
                orgs = list(
                    dict.fromkeys(
                        old.get("orgs", []) + [_text(s) for s in (p.get("affiliations") or []) if _text(s)]
                    )
                )
                content = str(p["title"]) + " " + (p.get("abstract") or "")[:4000]
                topics = [k for k, pat in TOPICS.items() if re.search(pat, content, re.I)]
                item = dict(
                    title=_text(p["title"]),
                    authors=authors or old.get("authors", []),
                    orgs=orgs,
                    topics=topics or old.get("topics", []) or _split(p.get("categories")),
                    saved=bool(p.get("saved", old.get("saved"))),
                    relation=p.get("relation") or old.get("relation", ""),
                    rating=p.get("rating") or old.get("rating"),
                    open_code=bool(
                        p.get("repo")
                        or old.get("open_code")
                        or re.search(r"github\.com/|huggingface\.co/", content, re.I)
                    ),
                    date=(p.get("published") or old.get("date", ""))[:10],
                    url="https://arxiv.org/abs/" + pid if re.fullmatch(PID, pid) else "",
                    first=old.get("first", now),
                )
                if item != old:
                    con.execute("INSERT OR REPLACE INTO sn_paper VALUES(?,?)", (pid, _pack(item)))
                    updated += bool(record)
                    count += 1
                for kind, name in [("author", s) for s in item["authors"]] + [(_kind(s), s) for s in orgs]:
                    key = (kind, _key(name))
                    if key in index:
                        continue
                    info = dict(kind=kind, name=name, origin="论文署名线索")
                    uid = "paper:" + kind + ":" + digest(key[1])
                    made = con.execute(
                        "INSERT OR IGNORE INTO sn_entity(uid,data,status,created,changed) VALUES(?,?,'candidate',?,?)",
                        (uid, _pack(info), now, now),
                    ).rowcount
                    index[key] = set()
                    new += made
            con.execute("INSERT OR REPLACE INTO sn_meta VALUES('scanned_at',?)", (now,))
        return dict(
            added=new,
            updated=updated,
            papers=count,
            message=f"扫描 {len(papers)} 篇，新增论文 {count - updated} 篇，更新 {updated} 篇，发现 {new} 个候选",
        )

    @staticmethod
    def _annotate(entities, index, papers):
        seen = defaultdict(list)
        edges = Counter()
        matched = 0
        for p in papers:
            found = []
            for kind, s in [("author", n) for n in p["authors"]] + [(_kind(n), n) for n in p["orgs"]]:
                ids = index.get((kind, _key(s)), ())
                if len(ids) == 1:
                    found.append(next(iter(ids)))
            found = list(dict.fromkeys(found))
            known = {i for i in found if entities[i]["status"] in ("seed", "followed")}
            if known:
                matched += 1
            for i in found:
                seen[i].append((p, bool(known - {i})))
            # Keep each work's contribution to graph construction bounded.
            people = [
                i for i in found if entities[i]["kind"] == "author" and entities[i]["status"] != "ignored"
            ]
            people.sort(key=lambda i: i not in known)
            for pos, a in enumerate(people[:10]):
                for b in people[pos + 1 : 12]:
                    edges[tuple(sorted((a, b)))] += 1

        today = datetime.now(CN).date()
        cutoff = str(today - timedelta(days=89))
        for i, e in entities.items():
            links = sorted(seen[i], key=lambda z: z[0]["date"], reverse=True)
            rel = set()
            recent = saved = 0
            direct = False
            topics = Counter()
            for p, hit in links:
                recent += cutoff <= p["date"] <= str(today)
                direct |= hit
                saved += p["saved"]
                topics.update(p["topics"])
                if p["relation"]:
                    rel.add(p["relation"])
            n = len(links)
            ratings = [p["rating"] for p, _ in links if p.get("rating") is not None]
            code = sum(bool(p.get("open_code")) for p, _ in links)
            # Strength of observed local signals only. No missing metrics are inferred.
            parts = {
                "兴趣相关": min(25, saved * 15 + sum(t in e["topics"] for t in topics) * 5),
                "近期活跃": min(20, recent * 7),
                "已评代表作": round(max(ratings, default=0) * 0.20),
                "新近持续产出": min(15, max(0, recent - 1) * 5),
                "引用线索": 10 if any(x.startswith(("参考文献", "后续引用")) for x in rel) else 0,
                "开源线索": min(10, code * 5),
            }
            score = sum(parts.values())
            hints = [e["origin"]]
            if n:
                hints += ["与名单共同出现" if direct else "独立发现", f"90 天内 {recent} 篇"]
                if saved:
                    hints.append(f"收藏 {saved} 篇")
                hints.extend(sorted(rel)[:2])
                hints.append("按署名匹配，待核验")
            if e["duplicate"]:
                hints.append("同名记录，需区分身份")
            topics = list(dict.fromkeys(e["topics"] + [t for t, _ in topics.most_common(5)]))
            e.update(
                papers=n,
                score=score,
                breakdown=parts,
                rated=len(ratings),
                level="S" if score >= 90 else "A" if score >= 75 else "B" if score >= 60 else "C",
                reason=" · ".join(hints),
                direct=direct,
                topics=topics,
                recent=recent,
                saved=saved,
                eligible=bool(recent >= 2 or saved),
                links=[
                    dict(title=p["title"], url=p["url"], date=p["date"]) for p, _ in links[:6] if p["url"]
                ],
            )
            if links:
                e["last_seen"] = max(e["last_seen"], max(p["first"] for p, _ in links))
        graph = [
            dict(source=entities[a]["name"], target=entities[b]["name"], source_id=a, target_id=b, weight=w)
            for (a, b), w in edges.most_common(32)
        ]
        return matched, graph

    def overview(self, q="", status="", kind="", page=1):
        with self._connection() as con:
            meta = dict(con.execute("SELECT key,value FROM sn_meta"))
            entities, index = self._directory(con)
            papers = [json.loads(row[0]) for row in con.execute("SELECT data FROM sn_paper")]
        matched, edges = self._annotate(entities, index, papers)
        stats = Counter(e["status"] for e in entities.values())
        stats.update(e["kind"] for e in entities.values())
        duplicates = sum(e["duplicate"] for e in entities.values())
        summary = {k: stats[k] for k in KINDS + STATUSES}
        summary.update(
            all=len(entities),
            duplicates=duplicates,
            papers=len(papers),
            matched=matched,
            coverage=round(matched * 100 / len(papers), 1) if papers else 0,
        )
        term = _key(q)
        items = []
        for e in entities.values():
            if kind in KINDS and kind != e["kind"]:
                continue
            if status in STATUSES and status != e["status"]:
                continue
            if status == "duplicate" and not e["duplicate"]:
                continue
            if status == "rising" and not (
                e["status"] == "candidate" and e["recent"] >= 2 and not e["duplicate"]
            ):
                continue
            if status == "recommended" and (
                e["status"] != "candidate" or e["duplicate"] or not e["eligible"]
            ):
                continue
            if term and not any(
                term in _key(v)
                for v in [
                    e["id"],
                    e["name"],
                    e["org"],
                    e["external_id"],
                    e.get("activity"),
                    e.get("handle"),
                    *e["topics"],
                    *e["aliases"],
                ]
            ):
                continue
            items.append(e)
        items.sort(key=lambda e: (-e["score"], -e["papers"], e["id"]))
        if status == "recommended":
            independent = [e for e in items if not e["direct"]][:3]
            items = independent + [e for e in items if e not in independent][: 10 - len(independent)]
            items.sort(key=lambda e: -e["score"])
        pages = max(1, (len(items) + 19) // 20)
        page = min(pages, max(1, int(page)))
        return dict(
            total=len(items),
            page=page,
            pages=pages,
            stats=summary,
            edges=edges,
            items=items[(page - 1) * 20 : page * 20],
            imported_at=meta.get("imported_at", ""),
            scanned_at=meta.get("scanned_at", ""),
        )
