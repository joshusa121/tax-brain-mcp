"""연도표(rules.json) 로딩·조회.

UpstageAI/korean-tax-calc-mcp(MIT) vocab.py의 rule/rule_on만 가져와 단순화했다.
항목마다 기본 '판단'에 해당 기간 '적용' 블록의 '판단'을 덮어쓴다.
"""

from __future__ import annotations

import json
from pathlib import Path

_CACHE: dict | None = None


def load() -> dict:
    global _CACHE
    if _CACHE is None:
        path = Path(__file__).parent / "data" / "rules.json"
        with open(path, encoding="utf-8") as f:
            _CACHE = json.load(f)
    return _CACHE


def _item(name: str) -> dict | None:
    for item in load()["항목"]:
        if item["이름"] == name:
            return item
    return None


def rule_on(name: str, yyyymmdd: int) -> dict:
    """기준일(YYYYMMDD 정수)에 적용되는 판단 규칙."""
    item = _item(name)
    if item is None:
        raise KeyError(f"연도표에 없는 항목: {name}")
    result = dict(item.get("판단", {}))
    for 적용 in item.get("적용", []):
        from_date = 적용.get("부터")
        to_date = 적용.get("까지")
        if from_date is not None and yyyymmdd < int(from_date):
            continue
        if to_date is not None and yyyymmdd > int(to_date):
            continue
        result.update(적용.get("판단", {}))
    return result


def rule(name: str, year: int) -> dict:
    """연도(귀속연도) 전체에 적용되는 판단 규칙. 적용 블록은 그해 1.1~12.31을 모두 덮을 때만 쓴다."""
    item = _item(name)
    if item is None:
        raise KeyError(f"연도표에 없는 항목: {name}")
    y0101, y1231 = year * 10000 + 101, year * 10000 + 1231
    result = dict(item.get("판단", {}))
    for 적용 in item.get("적용", []):
        from_date = 적용.get("부터")
        to_date = 적용.get("까지")
        if from_date is not None and y0101 < int(from_date):
            continue
        if to_date is not None and y1231 > int(to_date):
            continue
        result.update(적용.get("판단", {}))
    return result


def basis(name: str) -> list:
    """항목의 근거 조문 목록(있으면)."""
    item = _item(name) or {}
    return list(item.get("근거", []))
