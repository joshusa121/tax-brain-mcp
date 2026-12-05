"""공개 0.3.0과의 응답 계약 비교(패치 버전 0.3.1은 추가만 한다).

tests/fixtures/contract_v030/shapes_v030.json은 공개 0.3.0 소스(공개 커밋 7386d842)를 같은 입력(cases.json)으로 실행해 만든
응답 형식(필드 경로·값 형식·고정 길이 배열의 길이)이다. 현재 응답은 그 모든 경로를 같은 형식으로 가지고 있어야 한다.
새 필드는 허용한다. 필드 제거, 값 형식 변경, `근거`처럼 고정 길이 배열의 길이 변경은 실패한다.
"""
import json

import pytest

from tests.contract_shape import SHAPES, call, load_cases, merge, shape

OLD = json.loads(SHAPES.read_text(encoding='utf-8'))
CASES = load_cases()


@pytest.mark.parametrize('case', CASES, ids=lambda c: c['id'])
def test_response_contract_only_adds_to_public_030(case):
    old = OLD[case['id']]
    assert old != 'ERROR'
    new = merge([shape(call(case['tool'], case['args']))])
    removed = [p for p in old if p not in new]
    assert not removed, f'0.3.0에 있던 필드 제거: {removed[:5]}'
    changed = {p: (old[p], new[p]) for p in old if set(old[p]) - set(new[p]) and p.endswith('#len') is False and set(old[p]) != {'null'}}
    assert not changed, f'값 형식 변경: {dict(list(changed.items())[:5])}'
    lengths = {p: (old[p], new[p]) for p in old if p.endswith('#len') and not set(new[p]) <= set(old[p])}
    assert not lengths, f'고정 길이 배열의 길이 변경: {dict(list(lengths.items())[:5])}'


def test_deadline_rows_keep_three_value_basis_and_add_separate_field():
    case = next(c for c in CASES if c['id'] == 'shifted-deadlines')
    env = call(case['tool'], case['args'])
    rows = {x['id']: x for x in env['결과']['항목']}
    for row in rows.values():
        assert all(len(b) == 3 for b in row['근거'])
    assert rows['filing']['기한별_근거'] and rows['spouse_split']['기한별_근거']
    for law, article, paragraph in rows['filing']['근거']:     # 0.3.0 고정 길이 파서가 그대로 동작한다
        assert law and article
    assert env['결과']['기한별_근거'] and all(b['적용말일'] for b in env['결과']['기한별_근거'])


def test_contract_comparison_detects_removed_fields_and_length_changes():
    old = merge([shape({'a': [['x', 'y', 'z']], 'b': 1})])
    assert shape({'a': [['x', 'y', 'z', 'w']], 'b': 1})['a[]#len'] == {4} and old['a[]#len'] == [3]
    assert 'b' not in shape({'a': []})


# ---- 공개 0.3.0의 봉투 모델(extra="forbid")로 새 응답을 검증한다 ----
import asyncio
import os
import sys
from importlib import util as _importutil
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import ValidationError

_spec = _importutil.spec_from_file_location('public_envelope_v030', Path(__file__).parent / 'fixtures' / 'contract_v030' / 'public_envelope_v030.py')
public030 = _importutil.module_from_spec(_spec)
_spec.loader.exec_module(public030)

EXAMPLE = json.loads(next(Path('docs/examples').glob('01-*.입력.json')).read_text(encoding='utf-8'))
KID = {'배우자': False, '자녀수': 1}
SPOUSE = {'배우자': True, '자녀수': 1}
# 기한을 옮기거나 확정하지 못하는 입력: 새 필드가 가장 많이 나오는 경로
EXTRA = [
    {'id': 'unlisted-year-review', 'tool': 'inheritance_review', 'args': {'intake': {**EXAMPLE, '상속개시일': '2023-03-20', '신고접수일': '2023-10-04'}, 'today': '2023-10-04'}},
    {'id': 'unlisted-year-plans', 'tool': 'inheritance_split_plans', 'args': {'intake': {**EXAMPLE, '상속개시일': '2023-03-20', '신고접수일': '2023-10-04'}, 'today': '2023-10-04'}},
    {'id': 'mixed-plans', 'tool': 'inheritance_split_plans', 'args': {'intake': {**EXAMPLE, '상속개시일': '2023-03-20', '신고접수일': '2023-10-02'}, 'today': '2023-10-04'}},
    {'id': 'pre-first-version', 'tool': 'inheritance_deadlines', 'args': {'intake': {'상속개시일': '2022-09-25', '상속인': KID}, 'today': '2022-12-26'}},
    {'id': 'future-year', 'tool': 'inheritance_deadlines', 'args': {'intake': {'상속개시일': '2028-11-10', '상속인': SPOUSE}, 'today': '2030-01-01'}},
    {'id': 'constitution-day', 'tool': 'inheritance_deadlines', 'args': {'intake': {'상속개시일': '2027-04-17', '상속인': KID}, 'today': '2027-05-01'}},
]
ALL = [*CASES, *EXTRA]


@pytest.mark.parametrize('case', ALL, ids=lambda c: c['id'])
def test_new_responses_validate_with_public_030_envelope_model(case):
    env = call(case['tool'], case['args'])
    assert set(env) == {'결과', '근거', '기준일', '미확인', '미반영', '적용범위', '안내'}     # 최상위 7개 키 유지
    public030.EvidenceEnvelope.model_validate(env)


def test_public_030_model_rejects_extra_top_level_key_so_the_check_has_teeth():
    env = call('inheritance_deadlines', {'intake': {'상속개시일': '2025-07-01', '상속인': SPOUSE}, 'today': '2025-08-01'})
    with pytest.raises(ValidationError):
        public030.EvidenceEnvelope.model_validate({**env, '기한별_근거': []})
    assert env['결과']['기한별_근거']          # 기한별 시행본은 결과 안에 있다


def test_stdio_inheritance_tools_validate_with_public_030_envelope_model():
    intake = {**EXAMPLE, '상속개시일': '2025-07-01'}

    async def run():
        params = StdioServerParameters(command=sys.executable, args=['-m', 'tax_brain_mcp.server'], env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                out = {}
                for tool in ('inheritance_review', 'inheritance_deadlines', 'inheritance_split_plans'):
                    r = await session.call_tool(tool, {'intake': intake, 'today': '2025-08-01'})
                    assert not r.isError
                    out[tool] = r.structuredContent or json.loads(r.content[0].text)
                return out
    for tool, env in asyncio.run(run()).items():
        public030.EvidenceEnvelope.model_validate(env)
        assert set(env) == {'결과', '근거', '기준일', '미확인', '미반영', '적용범위', '안내'}, tool
