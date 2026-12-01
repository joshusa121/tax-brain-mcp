"""실행 전 법령 조회 MCP 서버와 LAW_OC가 설정된 로컬 MCP JSON 설정(--config/LAW_MCP_CONFIG)이 필요하다.

Read-only statute audit. Uses the installed korean-tax stdio MCP server.

Run with a Python environment containing this project's dependencies (mcp<2,
pydantic). The server can use its own separate venv. No credentials are printed or
persisted. The JSON evidence cache defaults to the OS temporary directory;
only the script and the reviewed Markdown report belong in git.
"""
from __future__ import annotations

import argparse
import ast
import asyncio
from collections import defaultdict
from datetime import date, timedelta
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.redact_evidence import Redactor
BASELINE = "20251001"
AUDIT_DATE = "20261201"
LAW = "상속세 및 증여세법"
DECREE = LAW + " 시행령"
RULE = LAW + " 시행규칙"
LAWS = [LAW, DECREE, RULE, "민법", "국세기본법", "지방세법", "지방세기본법",
        "국고금 관리법", "가족관계의 등록 등에 관한 법률"]
ALIASES = {"LAW": LAW, "L": LAW, "DECREE": DECREE, "D": DECREE,
           "RULE": RULE, "CIVIL": "민법", "NTBA": "국세기본법"}
CIRCLES = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
ARTICLE = r"제\d+조(?:의\d+)?"


def paragraphs(value):
    """Normalize to article/paragraph, retaining whole-article references.

    Ho and text fragments are retained in provenance, not counted as hang.
    """
    found = [str(CIRCLES.index(c) + 1) for c in value if c in CIRCLES]
    found += re.findall(r"제(\d+)항", value)
    return sorted(set(found), key=int) or [""]


def inventory():
    citations = defaultdict(set)
    raw = []
    excluded = []

    def add(law, article, paragraph, source, kind):
        if law not in LAWS or not re.fullmatch(ARTICLE, article):
            excluded.append({"law": law, "article": article, "source": source})
            return
        for p in paragraphs(paragraph):
            citations[(law, article, p)].add((kind, source))
        raw.append({"law": law, "article": article, "paragraph": paragraph,
                    "source": source, "kind": kind})

    def literal(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return ALIASES.get(node.id)
        return None

    # Structured citations, including branches never exercised by the examples.
    for path in sorted((ROOT / "tax_brain_mcp").rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(source)
        article_laws = defaultdict(set)
        covered_spans = defaultdict(list)
        lines = source.splitlines()
        for node in ast.walk(tree):
            if isinstance(node, (ast.List, ast.Tuple)) and len(node.elts) >= 3:
                vals = [literal(n) for n in node.elts[:3]]
                if all(v is not None for v in vals) and re.fullmatch(ARTICLE, vals[1]):
                    add(*vals, f"{rel}:{node.lineno}", "static")
                    article_laws[vals[1]].add(vals[0])
                    # AST columns are UTF-8 byte offsets, regex columns characters.
                    for number in range(node.lineno, node.end_lineno + 1):
                        encoded = lines[number - 1].encode("utf-8")
                        start = node.col_offset if number == node.lineno else 0
                        end = node.end_col_offset if number == node.end_lineno else len(encoded)
                        covered_spans[number].append((len(encoded[:start].decode("utf-8")), len(encoded[:end].decode("utf-8"))))
        # Comments, docstrings and prose contain additional citations (e.g. 921).
        # A law prefix applies to the following connected article list; unprefixed
        # article references otherwise mean the Inheritance and Gift Tax Act.
        prefix = "|".join(re.escape(x) for x in sorted(LAWS, key=len, reverse=True))
        pattern = re.compile(rf"(?:(?P<law>{prefix}|상증법|규칙|영|법)\s+)?(?P<art>{ARTICLE})(?P<hang>[{CIRCLES}·]*)(?:\s*제(?P<num>\d+)항)?")
        for lineno, line in enumerate(source.splitlines(), 1):
            previous = None
            last_end = 0
            for match in pattern.finditer(line):
                if any(start <= match.start() < end for start, end in covered_spans[lineno]):
                    continue  # already handled structured literal
                # References to amending-law addenda are provenance, not main articles.
                if re.search(r"부칙(?:\s+제\d+호)?\s*$", line[:match.start()]):
                    continue
                explicit = match["law"]
                if explicit:
                    law = {"상증법": LAW, "법": LAW, "영": DECREE, "규칙": RULE}.get(explicit, explicit)
                elif previous and re.fullmatch(r"[\s·,→]*", line[last_end:match.start()]):
                    law = previous
                elif len(article_laws[match["art"]]) == 1:
                    law = next(iter(article_laws[match["art"]]))
                else:
                    law = LAW
                hang = match["hang"] or (f"제{match['num']}항" if match["num"] else "")
                add(law, match["art"], hang, f"{rel}:{lineno}", "static")
                previous, last_end = law, match.end()

    for path in sorted((ROOT / "tax_brain_mcp").rglob("*.json")):
        source = path.read_text(encoding="utf-8")
        # JSON arrays may have a fourth explanatory cell; retain first three.
        pattern = re.compile(r'\[\s*"([^"\n]+)"\s*,\s*"(' + ARTICLE + r')"\s*,\s*"([^"\n]*)"')
        for match in pattern.finditer(source):
            line = source.count("\n", 0, match.start()) + 1
            add(*match.groups(), f"{path.relative_to(ROOT).as_posix()}:{line}", "static")

    sys.path.insert(0, str(ROOT))
    from tax_brain_mcp.server import (inheritance_intake, inheritance_review,
                                     inheritance_deadlines, inheritance_split_plans)
    functions = [inheritance_intake, inheritance_review, inheritance_deadlines, inheritance_split_plans]
    examples = []
    for path in sorted((ROOT / "docs/examples").glob("0[1-4]-*.입력.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for function in functions:
            kwargs = {"intake": data}
            if function is not inheritance_intake:
                kwargs["today"] = "2026-12-01"
            envelope = function(**kwargs)
            name = f"{path.name}:{function.__name__}"
            before = len(raw)
            for basis in envelope["근거"]:
                m = re.match(rf"({ARTICLE})\s*(.*)", basis["조항"])
                if m:
                    add(basis["법령"], m[1], m[2], name, "example")
                else:
                    excluded.append({"law": basis["법령"], "article": basis["조항"], "source": name})
            examples.append({"source": name, "basis_count": len(envelope["근거"]),
                             "statute_citations": len(raw) - before})
    for article in ["제1008조", "제1008조의2"] + [f"제{n}조" for n in range(1112, 1119)]:
        add("민법", article, "", "task: reserved-share additional scope", "extra")
    rows = [{"law": k[0], "article": k[1], "paragraph": k[2],
             "sources": [{"kind": s[0], "location": s[1]} for s in sorted(v)]}
            for k, v in sorted(citations.items(), key=lambda kv: (kv[0][0], [int(x) for x in re.findall(r"\d+", kv[0][1])], int(kv[0][2] or 0)))]
    return {"citations": rows, "raw": raw, "examples": examples, "excluded": excluded}


def decode(result):
    if getattr(result, "isError", False):
        raise ValueError("MCP tool error")
    data = getattr(result, "structuredContent", None)
    if data is not None:
        return data
    text = "\n".join(c.text for c in result.content if getattr(c, "type", "") == "text")
    return json.loads(text)


async def run(args):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    inv = inventory()
    if args.inventory:
        print(json.dumps(inv, ensure_ascii=False, indent=2))
        return
    # Never display config, environment, exception text or server stderr.
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))["mcpServers"]["korean-tax"]
    secrets = [str(v) for v in config.get("env", {}).values() if v]
    redactor = Redactor(secrets=secrets)
    env = dict(os.environ)
    env.update(config.get("env", {}))
    parameters = StdioServerParameters(command=config["command"], args=config.get("args", []), env=env)
    cache_path = Path(args.cache)
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {"calls": {}}
    cache.update({"baseline": BASELINE, "audit_date": AUDIT_DATE, "retrieved_on": date.today().isoformat(), "inventory": inv})

    def persist():
        serialized = json.dumps(cache, ensure_ascii=False, indent=2)
        # Defense in depth: API error URLs can include credentials.
        for secret in secrets:
            serialized = serialized.replace(secret, "[REDACTED]")
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        redactor.write_text(cache_path, serialized)

    last_finished = 0.0
    with open(os.devnull, "w") as errlog:
        async with stdio_client(parameters, errlog=errlog) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=180)) as session:
                await session.initialize()

                async def call(tool, arguments):
                    nonlocal last_finished
                    key = json.dumps([tool, arguments], ensure_ascii=False, sort_keys=True)
                    if key in cache["calls"] and not args.refresh:
                        return cache["calls"][key]
                    for attempt in range(3):
                        await asyncio.sleep(max(0, 0.55 - (time.monotonic() - last_finished)))
                        try:
                            data = decode(await session.call_tool(tool, arguments))
                            if "error" in data or "오류" in data:
                                raise ValueError("Tool returned failure")
                            entry = {"ok": True, "attempts": attempt + 1, "result": data}
                            break
                        except Exception as exc:
                            entry = {"ok": False, "attempts": attempt + 1, "error_type": type(exc).__name__}
                        finally:
                            last_finished = time.monotonic()
                    cache["calls"][key] = entry
                    persist()
                    return entry

                if args.query or args.queries_file:
                    queries = [json.loads(args.query)] if args.query else json.loads(Path(args.queries_file).read_text(encoding="utf-8"))
                    for tool, arguments in queries:
                        result = await call(tool, arguments)
                        if args.query:
                            safe = json.dumps(result, ensure_ascii=False, indent=2)
                            for secret in secrets:
                                safe = safe.replace(secret, "[REDACTED]")
                            print(redactor.text(safe))
                        else:
                            print(f"{tool}: {'ok' if result['ok'] else '조회 실패'}", flush=True)
                    return
                groups = defaultdict(set)
                for row in inv["citations"]:
                    groups[(row["law"], row["article"])].add(row["paragraph"])
                for i, ((law, article), hang) in enumerate(groups.items(), 1):
                    h = await call("article_history", {"law_name": law, "article": article, "last": 12})
                    if not h["ok"]:
                        print(f"{i}/{len(groups)} {law} {article}: 조회 실패", flush=True)
                        continue
                    rows = h["result"].get("연혁", [])
                    changes = [r for r in rows if BASELINE < r["시행일"] <= AUDIT_DATE and r["이 조 변경"] == "바뀜"]
                    # Never call a history window complete if it does not reach baseline.
                    incomplete = not rows or min(r["시행일"] for r in rows) > BASELINE or any(r["이 조 변경"] == "확인 불가" for r in rows if r["시행일"] <= AUDIT_DATE)
                    if changes or incomplete or law == "민법":
                        body_args = {"law_name": law, "article": article}
                        for as_of in [BASELINE, ""]:
                            a = dict(body_args)
                            if as_of:
                                a["as_of"] = as_of
                            full = await call("law_article", a)
                            if full["ok"] and (len(full["result"].get("본문", "")) > 3500 or "항 목록" in str(full["result"]) or full["result"].get("반환 범위") == "항 목록"):
                                for p in sorted(hang - {""}, key=int):
                                    await call("law_article", {**a, "paragraph": p})
                        for change in changes:
                            await call("article_addenda", {"law_name": law, "promulgated": change["공포일"]})
                            # Intermediate revisions distinguish multiple changes.
                            await call("law_article", {**body_args, "as_of": change["시행일"]})
                    print(f"{i}/{len(groups)} {law} {article}: {len(changes)} changed editions" + ("; incomplete history" if incomplete else ""), flush=True)
                # Context necessary to interpret the reserved-share changes and
                # the generation-skipping exemption; not additional code citations.
                context_queries = [
                    ("article_addenda", {"law_name": "민법", "promulgated": "20240920"}),
                    ("law_article", {"law_name": "민법", "article": "제1112조", "as_of": "20240919"}),
                    ("law_article", {"law_name": "민법", "article": "제1112조", "as_of": "20240920"}),
                    ("law_article", {"law_name": "민법", "article": "제1112조", "as_of": "20260101"}),
                    ("law_article", {"law_name": "민법", "article": "제1004조의2", "as_of": "20260101"}),
                    ("law_article", {"law_name": "민법", "article": "제1004조의2"}),
                    ("law_article", {"law_name": LAW, "article": "제27조"}),
                    ("law_article", {"law_name": LAW, "article": "제65조", "paragraph": "2"}),
                    # history collapses editions sharing an effective date; the
                    # local tax article's text identifies a different promulgation.
                    ("article_addenda", {"law_name": "지방세법", "promulgated": "20251231"}),
                ]
                for tool, arguments in context_queries:
                    result = await call(tool, arguments)
                    print(f"context {tool} {arguments.get('article', '')}: {'ok' if result['ok'] else '조회 실패'}", flush=True)
    persist()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=os.environ.get("LAW_MCP_CONFIG", str(Path.home() / ".claude.json")), help="MCP client JSON configuration; never copied into evidence")
    parser.add_argument("--inventory", action="store_true", help="collect static and 16 example-tool envelopes without network")
    parser.add_argument("--cache", default=str(Path(tempfile.gettempdir()) / "tax-brain-law-recheck-2026-12-01.json"))
    parser.add_argument("--query", help='one extra MCP call as JSON: ["law_article", {"law_name": "민법", "article": "제1112조"}]')
    parser.add_argument("--queries-file", help="UTF-8 JSON array of extra MCP calls, sequential with the same delay/retry policy")
    parser.add_argument("--refresh", action="store_true", help="repeat cached calls")
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
