"""v0.3.1: 회귀 시험이 찾은 결함 D1·D2·D3의 수정 확인.

기대값 출처: korean-tax law_article 직접 조회(2026-12-05) — 민법 제161조(기간의 말일이 토요일 또는 공휴일이면 익일 만료),
국고금 관리법 제47조(법령명 띄어쓰기). 일요일은 「관공서의 공휴일에 관한 규정」상 공휴일이다.
"""
import asyncio
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import pytest

from tax_brain_mcp.server import inheritance_deadlines, payroll_withholding_tax
from tests.test_error_evidence import assert_error

KID = {'배우자': False, '자녀수': 1}


def renounce(d0):
    rows = {x['id']: x for x in inheritance_deadlines({'상속개시일': d0, '상속인': KID}, '2025-01-01')['결과']['항목']}
    return rows['renounce']


@pytest.mark.parametrize('d0,legal,expected', [
    ('2025-11-08', '2026-02-08', '2026-02-09'),   # 일요일
    ('2025-12-14', '2026-03-14', '2026-03-16'),   # 토요일
    ('2025-11-16', '2026-02-16', '2026-02-19'),   # 설 연휴 3일 + 이어지는 평일
    ('2025-12-01', '2026-03-01', '2026-03-03'),   # 3·1절(일) → 대체공휴일 3/2 → 3/3
    ('2025-10-01', '2026-01-01', '2026-01-02'),   # 신정
])
def test_renounce_deadline_rolls_to_next_business_day(d0, legal, expected):
    row = renounce(d0)
    assert row['날짜'] == expected
    assert legal in row['비고'] and '민법 제161조' in row['비고']
    assert ['민법', '제161조', ''] in row['근거']


def test_renounce_deadline_on_business_day_is_unchanged():
    row = renounce('2025-11-12')   # 2026-02-12(목)
    assert row['날짜'] == '2026-02-12'
    assert '제161조' not in row['비고'] and ['민법', '제161조', ''] not in row['근거']


def test_payroll_basis_uses_official_law_name():
    env = payroll_withholding_tax({'월급여액': 3_500_000, '공제대상가족수': 1, '지급연월': '2026-03'})
    names = {b['법령'] for b in env['근거']}
    assert '국고금 관리법' in names and not any('국고금관리법' in n for n in names)


def test_no_unspaced_law_name_in_evidence_data():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for rel in ('tax_brain_mcp/payroll/evidence.py', 'tax_brain_mcp/insurance/sources.json', 'tax_brain_mcp/inheritance/report.py', 'README.md'):
        assert '국고금관리법' not in (root / rel).read_text(encoding='utf-8'), rel


# D2: 숫자 칸의 문자열·실수·불리언, 불리언 칸의 문자열·숫자는 세 도메인 모두 출처·기준일 붙은 입력 오류
BAD = [
    ('inheritance_review', 'intake', {'상속개시일': '2025-10-01', '상속인': KID, '기타재산': '1'}, '2025-10-01'),
    ('inheritance_review', 'intake', {'상속개시일': '2025-10-01', '상속인': KID, '기타재산': 1.0}, '2025-10-01'),
    ('inheritance_review', 'intake', {'상속개시일': '2025-10-01', '상속인': KID, '기타재산': True}, '2025-10-01'),
    ('inheritance_review', 'intake', {'상속개시일': '2025-10-01', '상속인': {'배우자': 'yes', '자녀수': 1}}, '2025-10-01'),
    ('inheritance_review', 'intake', {'상속개시일': '2025-10-01', '상속인': {'배우자': 1, '자녀수': 1}}, '2025-10-01'),
    ('inheritance_deadlines', 'intake', {'상속개시일': '2025-10-01', '상속인': {'배우자': False, '자녀수': '1'}}, '2025-10-01'),
    ('inheritance_review', 'intake', {'상속개시일': '2025-10-01', '상속인': KID, '거주자': 'true'}, '2025-10-01'),
    ('payroll_withholding_tax', 'payroll', {'월급여액': '3500000', '공제대상가족수': 1, '지급연월': '2026-07'}, '2026-07-01'),
    ('payroll_withholding_tax', 'payroll', {'월급여액': 3500000, '공제대상가족수': True, '지급연월': '2026-07'}, '2026-07-01'),
    ('employee_insurance_estimate', 'insurance', {'보험월': '2026-07', '연금기준소득월액': '1060000'}, '2026-07-01'),
    ('employee_insurance_estimate', 'insurance', {'보험월': '2026-07', '건강보수월액': 3_000_000.0}, '2026-07-01'),
    ('employee_insurance_estimate', 'insurance', {'보험월': '2026-07', '고지액': {'국민연금': '50000'}}, '2026-07-01'),
]


def test_string_amounts_and_loose_booleans_return_evidence_errors():
    async def run():
        params = StdioServerParameters(command=sys.executable, args=['-m', 'tax_brain_mcp.server'],
                                       env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                for tool, key, payload, fact in BAD:
                    response = await session.call_tool(tool, {key: payload})
                    assert_error(response, fact)
                    assert response.structuredContent['결과']['상세'], (tool, payload)
    asyncio.run(run())
