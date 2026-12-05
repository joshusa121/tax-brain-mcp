"""응답 형식 비교 도구. 값이 아니라 필드 경로·형식·고정 길이 배열의 길이만 본다."""
from __future__ import annotations

import json
from pathlib import Path

CASES = Path(__file__).parent / 'fixtures' / 'contract_v030' / 'cases.json'
SHAPES = Path(__file__).parent / 'fixtures' / 'contract_v030' / 'shapes_v030.json'


def _type(value) -> str:
    return {type(None): 'null', bool: 'bool', int: 'int', float: 'float', str: 'str', list: 'list', dict: 'dict'}[type(value)]


def shape(value, path: str = '') -> dict[str, set]:
    """{경로: {형식...}}. 배열 원소는 '[]' 경로. 배열 안의 스칼라 배열은 '경로[]#len'에 길이 집합을 둔다(근거 [법령, 조, 항] 같은 고정 길이 배열)."""
    out: dict[str, set] = {}

    def add(p, v):
        out.setdefault(p, set()).add(v)

    def walk(v, p):
        add(p, _type(v))
        if isinstance(v, dict):
            for k, child in v.items():
                walk(child, f'{p}.{k}' if p else k)
        elif isinstance(v, list):
            if p.endswith('[]') and v and all(not isinstance(x, (dict, list)) for x in v):
                add(p + '#len', len(v))
            for child in v:
                walk(child, p + '[]')

    walk(value, path)
    return out


def merge(shapes: list[dict]) -> dict[str, list]:
    merged: dict[str, set] = {}
    for sh in shapes:
        for k, v in sh.items():
            merged.setdefault(k, set()).update(v)
    return {k: sorted(v, key=str) for k, v in sorted(merged.items())}


def call(name: str, args: dict):
    from tax_brain_mcp import server
    return getattr(server, name)(**args)


def load_cases() -> list[dict]:
    return json.loads(CASES.read_text(encoding='utf-8'))
