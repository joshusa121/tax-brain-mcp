"""공개 전 조건: 증여 도구 3개의 모든 응답(정상·오류)과 README에 필수 표시가 빠짐없이 보이는지 고정한다.

필수 표시: (1) 추정이며 세무 자문이 아님, (2) 세액 미계산, (3) 2027년 증여 계산 미지원(2027 이후 증여일일 때, 적용범위에는 항상),
(4) 반환 기한 휴일 연장 미확인(응답에 반환 기한의 연장 시 날짜가 나올 때).
"""
import asyncio
from copy import deepcopy
from datetime import date
import json
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import pytest

from tax_brain_mcp.gift.evidence import CALC_UNSUPPORTED_2027, RETURN_EXTENSION_NOTICE
from tests.test_gift_final import RESPONSES, TODAY

ROOT = Path(__file__).resolve().parents[1]
DISCLAIMER = '추정이며 세무 자문이 아님'
NO_TAX = '세액 미계산'

# 반환 기한 휴일 연장이 나타나는 사례(법정 말일이 휴일): N25 D3(5/1 토), D5(5/31 일), G11 연장 구간
EXTENSION_GIFT = {'증여일': '2026-10-05', '재산': [{'종류': '아파트', '가액': 100_000_000}], '증여자': {'관계': '직계존속', '세부관계': '부'},
                  '수증자': {'거주자': True, '생년월일': '1990-01-01', '혼인출산_사실없음': True}, '거래형태': '무상', '과거증여': [],
                  '신고여부': '기한내신고', '반환': {'반환일': '2027-05-04', '반환전_결정받음': False}}


def disclosure_problems(response, is_error):
    """응답 한 건에서 빠진 필수 표시를 모은다."""
    problems = []
    notice = response['안내']
    if DISCLAIMER not in notice:
        problems.append('추정·세무 자문 아님 표시 없음')
    if NO_TAX not in notice:
        problems.append('세액 미계산 표시 없음')
    if not any('세액' in x and '계산' in x and 'Upstage' in x for x in response['미반영']):
        problems.append('미반영에 세액 미계산 없음')
    if CALC_UNSUPPORTED_2027 not in response['적용범위']:
        problems.append('적용범위에 2027 계산 미지원 없음')
    fact = response['기준일']['사실기준일']
    if fact and date.fromisoformat(fact) >= date(2027, 1, 1):
        if not any(CALC_UNSUPPORTED_2027 in x for x in response['미반영']):
            problems.append('2027 증여인데 미반영에 계산 미지원 없음')
        if not any(CALC_UNSUPPORTED_2027 in x for x in response['미확인']):
            problems.append('2027 증여인데 미확인에 계산 미지원 없음')
    result = response['결과']
    items = result.get('일정') or []
    paths = result.get('경로') or []
    extension = [x for x in items if '휴일연장_시_날짜' in x]
    if extension or any('기한후_3개월_연장시' in p for p in paths if p.get('규칙') == 'G11'):
        if RETURN_EXTENSION_NOTICE not in notice:
            problems.append('안내에 반환 기한 휴일 연장 미확인 없음')
        if not any('법적 미확인' in x or '휴일 연장' in x for x in response['미확인']):
            problems.append('미확인에 반환 기한 휴일 연장 없음')
        for x in extension:
            if x['날짜확정'] is not False or '법적 미확인' not in x['비고'] or not x['법정_말일']:
                problems.append(f'{x["id"]} 항목에 미확인·법정 말일 표시 없음')
    return problems


def test_every_gift_response_has_the_required_disclosures():
    assert len(RESPONSES) >= 100
    bad = {key: disclosure_problems(response, is_error) for key, _, response, is_error in RESPONSES}
    assert not {k: v for k, v in bad.items() if v}, {k: v for k, v in bad.items() if v}


def test_year_2027_marks_appear_on_normal_and_error_responses_of_all_three_tools():
    from tax_brain_mcp.gift.service import deadlines_result, intake_result, review_result
    base = deepcopy(EXTENSION_GIFT)
    base['증여일'] = '2027-05-04'
    base.pop('반환')
    responses = [intake_result({'증여일': '2027-05-04'}), review_result(base, TODAY), deadlines_result({'증여일': '2027-05-04'}, TODAY)]
    for r in responses:
        assert not disclosure_problems(r, False), disclosure_problems(r, False)
    assert CALC_UNSUPPORTED_2027 in responses[0]['결과']['주의'] and CALC_UNSUPPORTED_2027 in responses[1]['결과']['오류']
    assert CALC_UNSUPPORTED_2027 in responses[2]['결과']['주의']
    # 증여일은 유효하지만 다른 입력이 틀려 오류가 된 응답에도 2027 표시가 붙는다.
    errors = [r for key, tool, r, is_error in RESPONSES if is_error]
    assert errors
    from tests.test_gift_final import call
    for tool, args in (('gift_case_review', {'gift': {'증여일': '2027-05-04', '없는칸': 1}}),
                       ('gift_case_deadlines', {'gift': {'증여일': '2027-05-04'}, 'today': 'invalid'}),
                       ('gift_case_intake', {'gift': {'증여일': '2027-05-04', '없는칸': 1}})):
        response, is_error = call(tool, args)
        assert is_error and not disclosure_problems(response, True), (tool, disclosure_problems(response, True))
        assert response['기준일']['사실기준일'] == '2027-05-04'


def test_return_extension_unconfirmed_appears_in_every_response_that_shows_extension_dates():
    from tax_brain_mcp.gift.service import deadlines_result, review_result
    review = review_result(EXTENSION_GIFT, TODAY)
    d3 = {x['id']: x for x in review['결과']['일정']}['D3']
    g11 = next(p for p in review['결과']['경로'] if p['규칙'] == 'G11')
    assert d3['휴일연장_시_날짜'] == '2027-05-04' and g11['상태'] == '판단필요' and g11['미확인'] is True
    assert RETURN_EXTENSION_NOTICE in review['안내'] and not disclosure_problems(review, False)
    only = deadlines_result({'증여일': '2026-02-10', '반환': {'사유발생일': '2026-02-05'}, '재산': [{'종류': '아파트'}]}, TODAY)
    assert RETURN_EXTENSION_NOTICE in only['안내'] and not disclosure_problems(only, False)
    # 연장이 필요 없는 응답에는 이 문구를 붙이지 않는다(해당 시에만).
    plain = deadlines_result({'증여일': '2026-12-05'}, TODAY)
    assert RETURN_EXTENSION_NOTICE not in plain['안내'] and not disclosure_problems(plain, False)


def test_disclosures_hold_over_the_real_mcp_boundary_including_errors():
    async def run():
        params = StdioServerParameters(command=sys.executable, args=['-m', 'tax_brain_mcp.server'], env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        gift = EXTENSION_GIFT
        calls = [('gift_case_intake', {}), ('gift_case_intake', {'gift': {'증여일': '2027-01-01'}}), ('gift_case_review', {'gift': gift, 'today': TODAY}),
                 ('gift_case_review', {'gift': {**gift, '증여일': '2027-01-01', '반환': None}, 'today': TODAY}),
                 ('gift_case_deadlines', {'gift': {'증여일': '2026-10-05'}, 'today': TODAY}),
                 ('gift_case_deadlines', {'gift': {'증여일': '2027-02-10'}, 'today': TODAY}),
                 ('gift_case_review', {'gift': {'증여일': '2026-02-30'}}), ('gift_case_deadlines', {}), ('gift_case_intake', {'gift': {'없는칸': 1}}),
                 ('gift_case_review', {'gift': {'증여일': '2027-03-03', '없는칸': 1}})]
        seen = {'error': 0, 'ok': 0}
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                for tool, arguments in calls:
                    response = await session.call_tool(tool, arguments)
                    body = response.structuredContent or json.loads(response.content[0].text)
                    seen['error' if response.isError else 'ok'] += 1
                    assert not disclosure_problems(body, response.isError), (tool, arguments, disclosure_problems(body, response.isError))
        assert seen['error'] >= 4 and seen['ok'] >= 5
    asyncio.run(run())


def test_readme_states_every_required_disclosure():
    text = (ROOT / 'README.md').read_text(encoding='utf-8')
    for phrase in (DISCLAIMER, NO_TAX, CALC_UNSUPPORTED_2027, '휴일 연장', '미확인', '분기·증빙 목록만, 계산 안 함', 'tests/test_gift_disclosures.py'):
        assert phrase in text, phrase
    section = text[text.index('## v0.4 증여 사례 검토'):]
    for phrase in (DISCLAIMER, NO_TAX, CALC_UNSUPPORTED_2027, '반환 기한', '(해당 시)' if False else '국세기본법 제5조 휴일 연장'):
        assert phrase in section, phrase
