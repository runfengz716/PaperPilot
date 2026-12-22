"""Bounded, resumable public literature queries. Never let a model supply a URL."""

import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

from .paper_collector import ENDPOINT, NS, parse_feed
from .storage import ROOT, digest, write_json

CN = timezone(timedelta(hours=8))
PID = r"(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})"
CATEGORIES = {
    "cs.AI",
    "cs.LG",
    "cs.CL",
    "cs.CV",
    "cs.MA",
    "cs.RO",
    "cs.IR",
    "cs.HC",
    "cs.DB",
    "cs.NE",
    "cs.SE",
    "cs.DC",
    "cs.SI",
    "cs.SD",
    "cs.CR",
    "stat.ML",
    "eess.AS",
    "math.OC",
    "q-bio.QM",
}
ARXIV_LOCK = threading.Lock()
last_request = 0.0
INDEX_LOCK = threading.Lock()


def norm(s):
    return " ".join(str(s).casefold().split())


def clean(s):
    return re.sub(r"[^\w .'-]", " ", str(s))[:100].strip()


def localdate(paper):
    raw = paper.get("arxiv_date") or paper.get("published", "")
    try:
        if len(raw) == 10:
            return str(date.fromisoformat(raw))
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return str(value.astimezone(CN).date())
    except (ValueError, TypeError):
        return ""


def read(url, cap=16_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": "PaperPilot/1.0 (personal academic research)"})
    with urllib.request.urlopen(req, timeout=18) as resp:
        raw = resp.read(cap + 1)
    if len(raw) > cap:
        raise ValueError("单页过大，请缩小检索范围")
    return raw


def openalex(path, **params):
    key = digest(path + json.dumps(params, sort_keys=True))
    cache = ROOT / ".local" / "indexes" / (key + ".json")
    with INDEX_LOCK:
        if cache.exists() and time.time() - cache.stat().st_mtime < 21600:
            try:
                cached = json.loads(cache.read_text(encoding="utf-8"))
                if isinstance(cached, dict) and not cached.get("error"):
                    return cached
            except (ValueError, OSError):
                pass
        data = _openalex(path, params)
        write_json(cache, data)
        return data


def _openalex(path, params):
    if os.getenv("OPENALEX_API_KEY"):
        params["api_key"] = os.environ["OPENALEX_API_KEY"]
    try:
        data = json.loads(read("https://api.openalex.org/" + path + "?" + urllib.parse.urlencode(params)))
        if not isinstance(data, dict) or data.get("error"):
            raise ValueError("索引响应异常")
        return data
    except (OSError, ValueError) as exc:
        if getattr(exc, "code", 0) == 429:
            raise RuntimeError(
                "OpenAlex 请求失败（429），当前额度或速率受限。可稍后重试，或在本地 .env 设置 OPENALEX_API_KEY。"
            ) from None
        raise RuntimeError(
            f"OpenAlex 请求失败（{getattr(exc, 'code', '网络或接口异常')}），请稍后重试"
        ) from None


def identity_choices(name, kind, network):
    """Return typed IDs. Neither profile names nor an affiliation today prove a historical byline."""
    local = network.resolve(name)
    people = kind == "author"
    choices = []
    for item in local:
        if item["kind"] != kind:
            continue
        ext = str(item.get("external_id") or "").split("/")[-1]
        if not re.fullmatch("A[0-9]+" if people else "I[0-9]+", ext):
            continue
        choices.append(dict(id=ext, name=item["name"], description=item["org"] or "本地标识", kind=kind))
    if kind != "lab" and not choices:
        results = openalex("authors" if people else "institutions", search=name, per_page=6).get(
            "results", []
        )
        for item in results:
            oid = item["id"].split("/")[-1]
            desc = "、".join(x["display_name"] for x in (item.get("last_known_institutions") or [])[:3])
            if not people:
                desc = " · ".join(filter(None, [item.get("country_code"), item.get("type")]))
            if not any(o["id"] == oid for o in choices):
                choices.append(
                    dict(
                        id=oid,
                        name=item["display_name"],
                        kind=kind,
                        description=f"{desc} · 索引作品 {item.get('works_count', '?')} · {oid}",
                    )
                )
    return choices


def alex_paper(work):
    for loc in work.get("locations") or []:
        match = re.search(
            r"(?:arxiv\.org/(?:abs|pdf)/|arxiv[.:])(" + PID + ")",
            str(loc.get("landing_page_url") or loc.get("id") or ""),
            re.I,
        )
        if match:
            break
    else:
        return None
    pid = match[1]
    idx = work.get("abstract_inverted_index") or {}
    words = sorted((pos, word) for word, positions in idx.items() for pos in positions)
    bylines = []
    for a in work.get("authorships") or []:
        au = a.get("author") or {}
        bylines.append(
            dict(
                name=au.get("display_name") or a.get("raw_author_name") or "",
                id=(au.get("id") or "").split("/")[-1],
                institutions=[(i.get("id") or "").split("/")[-1] for i in a.get("institutions") or []],
                raw=a.get("raw_affiliation_strings") or [],
            )
        )
    return dict(
        id=pid,
        title=work.get("title") or pid,
        abstract=" ".join(w for _, w in words),
        published=work.get("publication_date") or "",
        updated="",
        source="OpenAlex",
        url="https://arxiv.org/abs/" + pid,
        authors=[a["name"] for a in bylines if a["name"]],
        categories=[],
        bylines=bylines,
        affiliations=sorted(
            {
                i["display_name"]
                for a in work.get("authorships") or []
                for i in a.get("institutions") or []
                if i.get("display_name")
            }
        ),
        evidence=work["id"],
        work_id=work["id"],
    )


def references(pid):
    if not re.fullmatch(PID, pid):
        raise ValueError("需要 arXiv 编号")
    work = openalex("works/https://doi.org/10.48550/arXiv." + pid)
    wid = work["id"].split("/")[-1]
    filters = ["cites:" + wid]
    refs = [i.split("/")[-1] for i in work.get("referenced_works", [])[:40]]
    if refs:
        filters.append("openalex:" + "|".join(refs))
    results = {}
    for f in filters:
        for w in openalex("works", filter=f + ",locations.source.id:S4306400194", per_page=40)["results"]:
            if p := alex_paper(w):
                p["relation"] = ("后续引用 " if f.startswith("cites") else "参考文献 ") + pid
                results[p["id"]] = p
    return list(results.values())


def arxiv(params):
    global last_request
    with ARXIV_LOCK:
        time.sleep(max(0, last_request + 3.2 - time.monotonic()))
        try:
            raw = read(ENDPOINT + "?" + urllib.parse.urlencode(params))
        finally:
            last_request = time.monotonic()
    rows, total, bad, count = parse_feed(raw)
    items = {p["id"]: p for p in rows}
    for entry in ET.fromstring(raw).findall("a:entry", NS):
        full = entry.findtext("a:id", default="", namespaces=NS).split("/abs/")[-1]
        pid = re.sub(r"v\d+$", "", full)
        if pid in items:
            p = items[pid]
            p.update(
                version=full,
                source="arXiv",
                affiliations=sorted(
                    {
                        e.text.strip()
                        for e in entry.findall("a:author/{http://arxiv.org/schemas/atom}affiliation", NS)
                        if e.text
                    }
                ),
            )
    if bad:
        raise ValueError(f"arXiv 元数据缺失 {bad} 条，建议重试")
    return dict(rows=rows, total=total, count=count)


def in_scope(p, plan):
    if plan.get("ids"):
        return p["id"] in plan["ids"]
    if plan.get("entity"):
        return True
    cats = plan.get("categories") or []
    if cats and p.get("categories") and not set(cats).intersection(p["categories"]):
        return False
    terms = plan.get("terms") or []
    text = norm(p["title"] + " " + p.get("abstract", ""))
    return not terms or any(norm(t) in text for t in terms)


def classify(p, plan):
    """Decide membership from evidence attached to this work only."""
    name, kind = plan.get("entity", ""), plan.get("kind")
    if not name:
        return True
    if p["id"] in plan.get("confirmed", {}):
        if not plan["confirmed"][p["id"]]:
            return None
        p["evidence"] = "已人工确认 · " + plan["confirmed"][p["id"]]
        return True
    target = plan.get("oid")
    if p.get("collection_page"):
        from .feeds import SITES, match_site

        site = match_site(name)
        if site and p["collection_page"] in SITES[site][1]:
            p["evidence"] = "实验室公开成果页 · " + p["collection_page"]
            return True
    if target and any(
        (a["id"] == target if kind == "author" else target in a["institutions"]) for a in p.get("bylines", [])
    ):
        p["evidence"] = f"OpenAlex 单篇署名 {target} · " + p.get("work_id", "")
        return True
    aliases = {norm(x) for x in [name, *plan.get("aliases", [])] if len(x.strip()) > 1}
    if kind == "author":
        if not any(norm(a) in aliases for a in p["authors"]):
            return None
    else:
        labels = [*p.get("affiliations", []), *(s for a in p.get("bylines", []) for s in a["raw"])]
        if not target and any(
            norm(s) in aliases
            or (
                kind == "lab"
                and len(alias) > 5
                and re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", norm(s))
            )
            for s in labels
            for alias in aliases
        ):
            p["evidence"] = "当篇单位署名 · " + p.get("work_id", p.get("url", ""))
            return True
        if not (
            any(a in norm(s) for a in aliases for s in labels)
            or set(map(norm, p["authors"])).intersection(plan.get("members", []))
            or (p.get("candidate_for") and p["candidate_for"] == name)
        ):
            return None
    p["evidence"] = "姓名、成员或单位线索，尚未证实当篇归属"
    return False


def date_query(start, end):
    def utc(d, hi):
        dt = datetime.fromisoformat(d).replace(tzinfo=CN, hour=23 if hi else 0, minute=59 if hi else 0)
        return dt.astimezone(timezone.utc).strftime("%Y%m%d%H%M")

    return f"submittedDate:[{utc(start, False)} TO {utc(end, True)}]"


class Retriever:
    def __init__(self, folder, progress, warn):
        self.folder, self.progress, self.warn = folder, progress, warn
        self.metrics = []

    def page(self, key, fetch):
        path = self.folder / (digest(json.dumps(key, sort_keys=True)) + ".json")
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if self.valid_page(data) and ("cursor" not in key or "next" in data):
                    return data
            except (OSError, ValueError):
                pass
            self.warn("分页缓存损坏，已跳过缓存并重新请求该页。")
        data = fetch()
        if not self.valid_page(data):
            raise ValueError("检索服务返回了不完整的分页数据")
        write_json(path, data)
        return data

    @staticmethod
    def valid_page(data):
        return (
            isinstance(data, dict)
            and isinstance(data.get("rows"), list)
            and all(
                isinstance(row, dict) and isinstance(row.get("id"), str) and isinstance(row.get("title"), str)
                for row in data["rows"]
            )
            and all(type(data.get(k)) is int and data[k] >= 0 for k in ("total", "count"))
            and len(data["rows"]) <= data["count"]
            and (data.get("next") is None or isinstance(data["next"], str))
        )

    def indexed(self, filters, limit, entity="", search=""):
        cursor = "*"
        scanned = 0
        visited = set()
        while cursor:
            if cursor in visited:
                self.warn("OpenAlex 重复返回已访问的分页，已停止并保留已有结果。")
                break
            visited.add(cursor)
            params = dict(
                filter=filters + ",locations.source.id:S4306400194"
                if filters
                else "locations.source.id:S4306400194",
                per_page=min(100, limit - scanned) if limit else 100,
                cursor=cursor,
                sort="publication_date:desc",
            )
            if search:
                params["search"] = search
            self.progress(f"OpenAlex · 已扫描 {scanned} 条，正在核对 arXiv 链接")

            def fetch():
                data = openalex("works", **params)
                rows = [p for w in data["results"] if (p := alex_paper(w))]
                return dict(
                    rows=rows,
                    count=len(data["results"]),
                    next=data["meta"].get("next_cursor"),
                    total=data["meta"]["count"],
                )

            data = self.page(params, fetch)
            scanned += data["count"]
            for p in data["rows"]:
                if entity:
                    p["candidate_for"] = entity
                yield p
            if scanned >= data["total"] or not data["count"] or (limit and scanned >= limit):
                break
            cursor = data.get("next")
        self.cover("OpenAlex " + entity, scanned, data["total"])

    def cover(self, source, scanned, total):
        self.metrics.append(dict(source=source, scanned=scanned, total=total))
        if scanned < total:
            self.warn(f"{source} 仅扫描 {scanned}/{total} 条，结论基于样本。可增大上限或选择全量。")

    def changed(self, plan):
        """Use the update ordering to pick up new versions of older submissions."""
        clauses = []
        for key, prefix in [("categories", "cat:"), ("terms", "all:")]:
            if plan[key]:
                clauses.append(
                    "("
                    + " OR ".join(prefix + ('"' + clean(s) + '"' if key == "terms" else s) for s in plan[key])
                    + ")"
                )
        if not clauses:
            raise ValueError("请指定更新主题")
        params = dict(
            search_query=" AND ".join(clauses),
            start=0,
            max_results=150,
            sortBy="lastUpdatedDate",
            sortOrder="descending",
        )
        while True:
            self.progress("增量同步 · 复查修订版本")
            data = self.page(params, lambda: arxiv(params))
            for p in data["rows"]:
                if localdate({"published": p["updated"]}) < plan["start"]:
                    return
                if in_scope(p, plan):
                    yield p
            params["start"] += data["count"]
            if not data["count"] or params["start"] >= data["total"]:
                return
            if params["start"] >= 10000:
                self.warn("修订记录达到单次查询分页上限")
                return

    def feed(self, query, start, end, limit, ids=None):
        scanned = 0
        while True:
            params = dict(
                start=scanned,
                max_results=min(150, limit - scanned) if limit else 150,
                sortBy="submittedDate",
                sortOrder="descending",
            )
            if ids:
                params["id_list"] = ",".join(ids)
            else:
                params["search_query"] = query + (" AND " + date_query(start, end) if start else "")
            self.progress(f"arXiv · {start or '全部年份'} · 已扫描 {scanned} 条")
            data = self.page(params, lambda: arxiv(params))
            total = data["total"]
            if total > 10000 and not limit and not ids and start != end:
                low = date.fromisoformat(start or "1991-01-01")
                high = date.fromisoformat(end)
                mid = low + (high - low) // 2
                yield from self.feed(query, str(mid + timedelta(days=1)), end, 0)
                yield from self.feed(query, str(low), str(mid), 0)
                return
            scanned += data["count"]
            yield from data["rows"]
            if (
                not data["count"]
                or scanned >= total
                or (limit and scanned >= limit)
                or scanned >= 10000
                or ids
            ):
                break
        self.cover("arXiv " + str(start or query[:45]), scanned, total)

    def collect(self, plan, local):
        papers = {}
        start, end = plan["start"], plan["end"]
        entity, kind = plan["entity"], plan["kind"]
        limit = plan["limit"]
        base = plan.get("baseline_start", "")

        def include(row, window=None):
            p = dict(row)
            d = localdate(p)
            if not in_scope(p, plan) or (start and not (base or start) <= d <= end):
                return
            if entity and plan.get("terms") and not in_scope(p, dict(plan, entity="", categories=[])):
                return
            fit = classify(p, plan)
            if fit is None:
                return
            p["window"] = ("current" if not start or d >= start else "baseline") if fit else "pending"
            old = papers.get(p["id"])
            if old and old["window"] != "pending" and not fit:
                return
            if old and old.get("work_id") and not p.get("work_id") and old["window"] != "pending":
                return
            if old and old.get("source", "").startswith("arXiv") and p.get("work_id"):
                p.update(
                    {
                        k: old[k]
                        for k in ("abstract", "published", "updated", "version", "categories")
                        if old.get(k)
                    }
                )
                p["source"] = "arXiv + OpenAlex"
            papers[p["id"]] = p

        if plan["source"] != "auto":
            for p in local:
                include(p)
            self.warn("本次仅基于指定的本地论文，不能代表全领域。")
        else:
            windows = [(start, end)]
            if base:
                windows.append((base, str(date.fromisoformat(start) - timedelta(days=1))))
            cats = "(" + " OR ".join("cat:" + c for c in plan["categories"]) + ")"
            terms = "(" + " OR ".join('all:"' + t + '"' for t in plan["terms"]) + ")"
            query = " AND ".join(t for t in (cats, terms) if t != "()")
            if kind == "author" and entity:
                names = list(dict.fromkeys(clean(x) for x in [entity, *plan.get("aliases", [])] if clean(x)))
                query = "(" + " OR ".join('au:"' + x + '"' for x in names[:5]) + ")"
            if entity:
                self.warn(
                    "统计限可核实的 arXiv 成果。OpenAlex 日期可能为正式发表日期，索引及实验室署名可能不完整。"
                )
            use_local = False
            for lo, hi in windows:
                failed = False
                if not entity or kind == "author" or plan.get("ids"):
                    try:
                        for p in self.feed(query, lo, hi, limit, plan.get("ids")):
                            include(p)
                    except InterruptedError:
                        raise
                    except (OSError, ValueError, ET.ParseError) as e:
                        failed = True
                        use_local = True
                        self.warn(
                            f"arXiv 暂时不可用（{getattr(e, 'code', type(e).__name__)}），保留已读页，尝试其他来源。"
                        )
                if (entity or failed) and not plan.get("ids"):
                    filters = []
                    if lo:
                        filters.extend(["from_publication_date:" + lo, "to_publication_date:" + hi])
                    if plan.get("oid"):
                        filters.append(
                            ("authorships.author.id:" if kind == "author" else "authorships.institutions.id:")
                            + plan["oid"]
                        )
                    elif entity:
                        if kind == "author":
                            continue
                        filters.append("raw_affiliation_strings.search:" + clean(entity))
                    if not entity:
                        self.warn(
                            "备用 OpenAlex 使用关键词和索引发表日期，无法复原 arXiv 精确分类及首发窗口。"
                        )
                    try:
                        for p in self.indexed(
                            ",".join(filters),
                            limit,
                            entity,
                            ""
                            if entity
                            else (plan["terms"] or [plan.get("english") or "machine learning"])[0],
                        ):
                            include(p)
                    except RuntimeError as e:
                        self.warn(str(e))
                    except InterruptedError:
                        raise
                    except (OSError, ValueError, TypeError, KeyError, AttributeError):
                        self.warn("OpenAlex 请求失败，分页数据不可用。")
                        use_local = True
            if entity or not papers or use_local:
                if not papers:
                    self.warn("在线未返回匹配记录，已补查本地论文库。")
                for p in local:
                    if p["id"] not in papers or (
                        entity
                        and (p.get("work_id") or p.get("collection_page"))
                        and papers[p["id"]]["window"] == "pending"
                    ):
                        include(p)
        ordered = sorted(papers.values(), key=lambda p: (localdate(p), p["id"]), reverse=True)
        if not limit:
            return ordered
        # Apply the user budget after merging all sources, including local fallback.
        keep = set()
        for window in ("current", "baseline", "pending"):
            group = [p for p in ordered if p["window"] == window]
            if len(group) > limit:
                label = {"current": "当期", "baseline": "对照期", "pending": "待核实"}[window]
                self.warn(f"{label}共匹配 {len(group)} 篇，按检索上限保留最新 {limit} 篇。")
            keep.update(p["id"] for p in group[:limit])
        return [p for p in ordered if p["id"] in keep]
