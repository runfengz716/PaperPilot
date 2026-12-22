"""Real arXiv collector. Standard library only; executable inside the worker container."""

import csv
import json
import re
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

NS = {"a": "http://www.w3.org/2005/Atom", "o": "http://a9.com/-/spec/opensearch/1.1/"}
ENDPOINT = "https://export.arxiv.org/api/query"


def canonical_id(value):
    return re.sub(r"v\d+$", "", value.strip().rstrip("/").rsplit("/", 1)[-1])


def parse_feed(xml):
    root = ET.fromstring(xml)
    if root.tag != "{" + NS["a"] + "}feed":
        raise ValueError("响应不是 Atom feed，不能当作零篇论文")
    entries = root.findall("a:entry", NS)
    total = int(root.findtext("o:totalResults", default="-1", namespaces=NS))
    if total < 0 and not entries:
        raise ValueError("响应缺少 totalResults，无法确认空结果")
    papers, invalid = [], 0
    for entry in entries:
        get = lambda key: " ".join(entry.findtext("a:" + key, default="", namespaces=NS).split())
        if "/api/errors" in get("id") or get("title").casefold() == "error":
            raise ValueError("arXiv API 返回错误：" + get("summary")[:300])
        try:
            identifier = canonical_id(get("id"))
            title, abstract = get("title"), get("summary")
            published = datetime.fromisoformat(get("published").replace("Z", "+00:00"))
            if published.tzinfo is None:
                published = published.replace(tzinfo=timezone.utc)
            if not identifier or not title or not abstract:
                raise ValueError("论文缺少必要字段")
            papers.append(
                {
                    "id": identifier,
                    "title": title,
                    "abstract": abstract,
                    "authors": [n.text.strip() for n in entry.findall("a:author/a:name", NS) if n.text],
                    "published": published.astimezone(timezone.utc).isoformat(),
                    "updated": get("updated"),
                    "categories": [n.get("term", "") for n in entry.findall("a:category", NS)],
                    "url": "https://arxiv.org/abs/" + identifier,
                }
            )
        except (ValueError, TypeError):
            invalid += 1
    if total < 0:
        raise ValueError("响应缺少 totalResults，无法检查分页")
    return papers, total, invalid, len(entries)


def fetch_url(url, output, page):
    for attempt in range(3):
        print(f"请求 arXiv 第 {page + 1} 页，尝试 {attempt + 1}/3", flush=True)
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": "PaperTriageAgent/0.2 (personal research collector)"}
            )
            with urllib.request.urlopen(request, timeout=15) as response:
                data = response.read(8_000_001)
            if len(data) > 8_000_000:
                raise ValueError("单页响应超过 8MB 限制")
            (output / f"response_{page:03}.xml").write_bytes(data)
            return data
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            print(f"请求异常：{type(exc).__name__}: {exc}", flush=True)
            if isinstance(exc, urllib.error.HTTPError) and exc.code not in (500, 502, 503, 504):
                raise
            if attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))


def daily_papers(config, papers, pause):
    """Daily Papers is a curated subset. Never invent arXiv categories for this feed."""
    end = date.fromisoformat(config["end_date"])
    sources = [""] + [
        "?date=" + str(end - timedelta(days=n))
        for n in range(1, 7)
        if str(end - timedelta(days=n)) >= config["start_date"]
    ]
    for idx, suffix in enumerate(sources):
        if len(papers) >= config["max_results"]:
            break
        if idx:
            pause(3.1)
        print(f"备用来源 Hugging Face Daily Papers 第 {idx + 1} 批", flush=True)
        try:
            with urllib.request.urlopen(
                "https://huggingface.co/api/daily_papers" + suffix, timeout=15
            ) as res:
                data = json.loads(res.read(8_000_000))
            if not isinstance(data, list):
                raise ValueError("备用来源未返回数组")
        except (OSError, ValueError) as exc:
            print(f"备用请求异常 {type(exc).__name__}: {exc}", flush=True)
            if idx >= 2:
                break
            continue
        for item in data:
            try:
                raw = item["paper"]
                paper_id = canonical_id(raw["id"])
                published = datetime.fromisoformat(raw["publishedAt"]).astimezone(timezone.utc).isoformat()
                if not config["start_date"] <= published[:10] <= config["end_date"]:
                    continue
                if (
                    not re.fullmatch(r"\d{4}\.\d{4,5}", paper_id)
                    or not raw["title"].strip()
                    or not raw["summary"].strip()
                ):
                    continue
                papers.setdefault(
                    paper_id,
                    dict(
                        id=paper_id,
                        title=raw["title"].strip(),
                        authors=[a["name"] for a in raw["authors"] if a.get("name")],
                        abstract=raw["summary"].strip(),
                        published=published,
                        updated="",
                        categories=[],
                        url="https://arxiv.org/abs/" + paper_id,
                        source="Hugging Face Daily Papers",
                    ),
                )
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
        print(f"当前有 {len(papers)} 篇符合时间范围的去重论文", flush=True)


def collect(config, output, fetch=None, pause=time.sleep):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    fetch = fetch or (lambda url, page: fetch_url(url, output, page))
    start, end = config["start_date"], config["end_date"]
    query = "(" + " OR ".join("cat:" + c for c in config["categories"]) + ")"
    query += f" AND submittedDate:[{start.replace('-', '')}0000 TO {end.replace('-', '')}2359]"
    limit = config["max_results"]
    page_size = min(50, limit)
    papers, invalid, scanned, total, requests = {}, 0, 0, None, 0
    capped = False
    fallback_reason = ""
    try:
        for page in range(config.get("max_pages", 20)):
            if page:
                pause(3.1)
            params = {
                "search_query": query,
                "start": scanned,
                "max_results": page_size,
                "sortBy": "submittedDate",
                "sortOrder": "descending",
            }
            try:
                data = fetch(ENDPOINT + "?" + urllib.parse.urlencode(params), page)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                if not config.get("fallback"):
                    raise
                fallback_reason = f"{type(exc).__name__}: {exc}"[:300]
                print("主接口不可用，改用精选论文来源，覆盖范围有限。", flush=True)
                daily_papers(config, papers, pause)
                if not papers:
                    raise
                break
            rows, total, bad, count = parse_feed(data)
            requests += 1
            invalid += bad
            if not count:
                break
            scanned += count
            for paper in rows:
                paper["source"] = "arXiv API"
                if start <= paper["published"][:10] <= end:
                    previous = papers.get(paper["id"])
                    if previous is None or paper["updated"] > previous["updated"]:
                        papers[paper["id"]] = paper
            print(f"已读取 {scanned} 条，去重并过滤后 {len(papers)} 篇，服务报告总量 {total}", flush=True)
            if len(papers) >= limit:
                capped = total > scanned
                break
            if scanned >= total:
                break
        else:
            capped = total is not None and scanned < total
    finally:
        rows = sorted(papers.values(), key=lambda p: (p["published"], p["id"]), reverse=True)[:limit]
        (output / "papers.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        with (output / "papers.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            fields = ["id", "title", "authors", "published", "categories", "abstract", "url", "source"]
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            for paper in rows:
                record = {k: "; ".join(paper[k]) if isinstance(paper[k], list) else paper[k] for k in fields}
                # Prevent spreadsheet formula execution when opening scraped strings.
                record = {
                    k: "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
                    for k, v in record.items()
                }
                writer.writerow(record)
        (output / "metrics.json").write_text(
            json.dumps(
                {
                    "query": query,
                    "count": len(rows),
                    "scanned": scanned,
                    "api_total": total,
                    "invalid_records": invalid,
                    "requests": requests,
                    "limit_reached": capped,
                    "fallback_reason": fallback_reason,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    return rows


def main():
    config = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    output = Path(sys.argv[2])
    try:
        papers = collect(config, output)
        print(f"采集结束，共 {len(papers)} 篇；结果已写入 papers.csv 和 papers.json", flush=True)
    except Exception:
        traceback.print_exc()
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
