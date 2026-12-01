#!/usr/bin/env python3
"""Fetch latest CursorBench (effort-tier table) and BenchLM coding/agentic leaderboards.

Zero third-party dependencies (Python 3 stdlib only).
"""

import argparse
import json
import sys
import urllib.request
from html.parser import HTMLParser

CURSORBENCH_URL = "https://cursor.com/cursorbench"
BENCHLM_API = (
    "https://benchlm.ai/api/data/leaderboard"
    "?format=json&category={category}&mode=bench-align-v5"
)
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"


def fetch_text(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


class _CursorBenchParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._in_cell = False
        self._row: list[str] = []
        self._cell: list[str] = []
        self.rows: list[list[str]] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th"):
            self._in_cell = True
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th"):
            self._in_cell = False
            self._row.append(" ".join("".join(self._cell).split()))
        elif tag == "tr" and self._row:
            self.rows.append(self._row)

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cell.append(data)


def fetch_cursorbench() -> list[dict]:
    html = fetch_text(CURSORBENCH_URL)
    parser = _CursorBenchParser()
    parser.feed(html)
    records = []
    for row in parser.rows:
        if len(row) >= 6 and row[0].isdigit():
            records.append(
                {
                    "rank": int(row[0]),
                    "model": row[1],
                    "score": row[2],
                    "cost": row[3],
                    "tokens": row[4],
                    "steps": row[5],
                }
            )
    return records


def fetch_benchlm(category: str = "coding") -> dict:
    url = BENCHLM_API.format(category=category)
    data = json.loads(fetch_text(url))
    models = []
    for m in data.get("models") or []:
        cats = m.get("categoryScores") or {}
        models.append(
            {
                "rank": m.get("rank"),
                "model": m.get("model"),
                "creator": m.get("creator"),
                "overall": m.get("overallScore"),
                "coding": cats.get("coding"),
                "agentic": cats.get("agentic"),
                "reasoning": cats.get("reasoning"),
                "inputPrice": m.get("inputPrice"),
                "outputPrice": m.get("outputPrice"),
            }
        )
    return {
        "lastUpdated": data.get("lastUpdated"),
        "methodologyVersion": data.get("methodologyVersion"),
        "category": category,
        "models": models,
    }


def _match(name: str, filters: list[str]) -> bool:
    if not filters:
        return True
    low = name.lower()
    return any(f.lower() in low for f in filters)


def print_cursorbench(rows: list[dict], filters: list[str], top: int) -> None:
    filtered = [r for r in rows if _match(r["model"], filters)][:top]
    print(f"=== CursorBench ({CURSORBENCH_URL}) — {len(filtered)}/{len(rows)} rows ===")
    print(f"{'Rank':>4}  {'Model & Effort':36}  {'Score':>6}  {'Cost':>7}  {'Tokens':>9}  {'Steps':>5}")
    print("-" * 78)
    for r in filtered:
        print(
            f"{r['rank']:>4}  {r['model'][:36]:36}  {r['score']:>6}  "
            f"{r['cost']:>7}  {r['tokens']:>9}  {r['steps']:>5}"
        )


def print_benchlm(data: dict, filters: list[str], top: int) -> None:
    rows = data["models"]
    filtered = [r for r in rows if _match(r["model"] or "", filters)][:top]
    print(
        f"=== BenchLM [{data['category']}] (updated {data['lastUpdated']}, "
        f"{data['methodologyVersion']}) — {len(filtered)}/{len(rows)} rows ==="
    )
    print(
        f"{'Rank':>4}  {'Model':28}  {'Code':>5}  {'Agent':>5}  "
        f"{'Reason':>6}  {'In$/M':>6}  {'Out$/M':>6}"
    )
    print("-" * 74)
    for r in filtered:
        fmt = lambda v: f"{v:.1f}" if isinstance(v, (int, float)) else "-"
        pfmt = lambda v: f"{v:g}" if isinstance(v, (int, float)) else "-"
        print(
            f"{str(r['rank']):>4}  {str(r['model'])[:28]:28}  {fmt(r['coding']):>5}  "
            f"{fmt(r['agentic']):>5}  {fmt(r['reasoning']):>6}  "
            f"{pfmt(r['inputPrice']):>6}  {pfmt(r['outputPrice']):>6}"
        )


def main() -> int:
    ap = argparse.ArgumentParser(description="Fetch latest CursorBench and BenchLM rankings.")
    ap.add_argument(
        "--source",
        choices=("all", "cursorbench", "benchlm"),
        default="all",
        help="Which benchmark source to fetch (default: all)",
    )
    ap.add_argument(
        "--category",
        default="coding",
        help="BenchLM category: coding, agentic, reasoning, overall (default: coding)",
    )
    ap.add_argument(
        "--filter",
        "-f",
        action="append",
        default=[],
        help="Case-insensitive substring filter on model name (repeatable)",
    )
    ap.add_argument(
        "--top",
        "-n",
        type=int,
        default=30,
        help="Max rows per source to display (default: 30)",
    )
    ap.add_argument("--json", action="store_true", help="Output raw structured JSON")
    args = ap.parse_args()

    out: dict = {}
    if args.source in ("all", "cursorbench"):
        out["cursorbench"] = fetch_cursorbench()
    if args.source in ("all", "benchlm"):
        out["benchlm"] = fetch_benchlm(args.category)

    if args.json:
        if args.filter:
            if "cursorbench" in out:
                out["cursorbench"] = [
                    r for r in out["cursorbench"] if _match(r["model"], args.filter)
                ][: args.top]
            if "benchlm" in out:
                out["benchlm"]["models"] = [
                    r for r in out["benchlm"]["models"] if _match(r["model"] or "", args.filter)
                ][: args.top]
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if "cursorbench" in out:
        print_cursorbench(out["cursorbench"], args.filter, args.top)
        if "benchlm" in out:
            print()
    if "benchlm" in out:
        print_benchlm(out["benchlm"], args.filter, args.top)
    return 0


if __name__ == "__main__":
    sys.exit(main())
