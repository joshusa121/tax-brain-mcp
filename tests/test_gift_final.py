"""최종 재검증 보고서(v0.4-final-reverify) B01~B03의 재현을 회귀 시험으로 고정한다.

B01: 증여 응답은 공개 0.3.1 봉투 모델에서 `근거[].종류`만 확장한 모델로 100개가 통과해야 하고(기준일 필드는 null이 아니다),
     기존 7개 도구는 새 근거 종류(통칙·집행기준)를 내지 않는다.
B02: 반환 기한(법4④ 후단, 법53조의2⑤)의 휴일 연장은 법적으로 미확인이라 법정 말일과 연장 시 날짜를 함께 내고 G11은 연장 구간을 확정하지 않는다.
B03: 기한 도구의 전체 안내도 증여일 시점 신고세액공제율을 쓴다.
"""
from copy import deepcopy
from datetime import date
import importlib.util
import json
from pathlib import Path
from typing import Literal

from mcp.server.fastmcp.exceptions import ToolError
from pydantic import BaseModel, Field, ValidationError
import pytest

from tax_brain_mcp.error_boundary import error_envelope
from tax_brain_mcp.gift.service import deadlines_result, intake_result, review_result

HERE = Path(__file__).parent
TODAY = '2026-12-05'
_spec = importlib.util.spec_from_file_location('public_envelope_v031', HERE / 'fixtures' / 'contract_v031' / 'public_envelope_v031.py')
public = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(public)


class ExtendedBasis(public.Basis):
    """공개 0.3.1 Basis에서 근거 종류만 확장(0.4.0 계약 추가)."""
    종류: Literal['조문', '안내', '해석례', '통칙', '집행기준']


class ExtendedEnvelope(public.EvidenceEnvelope):
    근거: list[ExtendedBasis] = Field(min_length=1)


def fixture(name):
    return json.loads((HERE / 'fixtures' / 'gift-independent' / name).read_text(encoding='utf-8'))


def call(tool, args):
    """MCP 경계와 같은 방식: 정상이면 서비스 응답, 입력 오류면 오류 봉투."""
    try:
        if tool == 'gift_case_intake':
            return intake_result(args.get('gift')), False
        if tool == 'gift_case_deadlines':
            return deadlines_result(args['gift'], args.get('today')), False
        return review_result(args['gift'], args.get('today'), args.get('external_calcs')), False
    except Exception as exc:  # noqa: BLE001 - FastMCP가 ToolError로 감싸는 것과 같다
        error = ToolError(str(exc))
        error.__cause__ = exc
        return error_envelope(tool, args, error), True


def gift_responses():
    from tests.test_gift import SCENARIOS
    cases = []
    for name in ('args.json', 'reverify-args.json'):
        for key, item in fixture(name).items():
            if isinstance(item.get('tool'), str) and item['tool'].startswith('gift_case_'):
                cases.append((key, item['tool'], item['args'] or {}))
    for i, scenario in enumerate(SCENARIOS):
        cases.append((f'S{i}', 'gift_case_review', {'gift': scenario, 'today': TODAY}))
        cases.append((f'S{i}d', 'gift_case_deadlines', {'gift': {'증여일': scenario['증여일']}, 'today': TODAY}))
    for i, day in enumerate(('2016-09-01', '2016-12-05', '2018-06-01', '2023-01-10', '2024-12-31', '2026-02-10', '2026-12-31', '2027-01-01', '2028-01-10')):
        cases.append((f'D{i}', 'gift_case_deadlines', {'gift': {'증여일': day}, 'today': TODAY}))
    cases += [('I0', 'gift_case_intake', {}), ('I1', 'gift_case_intake', {'gift': {'증여일': '2027-05-01'}}),
              ('B1', 'gift_case_review', {'gift': {'증여일': '2026-13-01'}}), ('B2', 'gift_case_deadlines', {'gift': {}}),
              ('B3', 'gift_case_review', {'gift': {'증여일': '2026-12-05', '없는칸': 1}})]
    return cases


RESPONSES = [(key, tool, *call(tool, deepcopy(args))) for key, tool, args in gift_responses()]


# B01 (가) -------------------------------------------------------------------------

def test_b01_at_least_one_hundred_gift_responses_pass_the_public_envelope_with_extended_kinds():
    assert len(RESPONSES) >= 100 and sum(error for *_, error in RESPONSES) >= 13
    failures = []
    for key, tool, response, is_error in RESPONSES:
        try:
            ExtendedEnvelope.model_validate(deepcopy(response))
        except ValidationError as exc:
            failures.append((key, tool, is_error, [e['loc'] for e in exc.errors()][:2]))
    assert not failures, failures[:5]


def test_b01_the_extension_is_only_the_basis_kind():
    kinds = set()
    for _, _, response, _ in RESPONSES:
        kinds |= {b['종류'] for b in response['근거']}
    assert {'통칙', '집행기준'} <= kinds  # 새 종류가 실제로 나온다
    strict = [key for key, _, response, _ in RESPONSES if not _passes(public.EvidenceEnvelope, response)]
    assert strict, '공개 0.3.1 모델 그대로는 통과하지 못해야 한다(종류 확장이 필요한 이유)'
    for key, _, response, _ in RESPONSES:
        # 종류를 공개 값으로 바꾸면 공개 모델 그대로 통과한다: 확장은 종류뿐이다.
        plain = deepcopy(response)
        for b in plain['근거']:
            b['종류'] = '안내' if b['종류'] in ('통칙', '집행기준') else b['종류']
        assert _passes(public.EvidenceEnvelope, plain), key


def _passes(model, response):
    try:
        model.model_validate(deepcopy(response))
        return True
    except ValidationError:
        return False


def test_b01_reference_dates_are_never_null_except_the_unknown_fact_date():
    for key, tool, response, is_error in RESPONSES:
        dates = response['기준일']
        assert dates['법령시행본'] and dates['원문확인일'] and dates['응답일'], (key, dates)
        if is_error:
            assert dates['법령시행본설명'] and dates['사실기준일설명']
            assert response['결과']['계산결과제공'] is False
        if dates['사실기준일'] is None:
            assert response['미확인'] and any('증여일' in x for x in response['미확인']), key


def test_b01_error_reference_date_reason_is_stated():
    for key, _, response, is_error in RESPONSES:
        if is_error:
            assert '확정하지 않음' in response['기준일']['법령시행본설명'] and '시행본' in response['기준일']['법령시행본설명']


# B01 (나) -------------------------------------------------------------------------

def existing_tool_responses():
    from tax_brain_mcp.server import (employee_insurance_estimate, employee_insurance_rules, inheritance_deadlines, inheritance_intake,
                                      inheritance_review, inheritance_split_plans, payroll_withholding_tax)
    from tests.test_envelope import EXAMPLES, example
    out = [inheritance_intake()]
    for path in EXAMPLES:
        intake, today, _ = example(path)
        out += [inheritance_intake(intake), inheritance_review(intake, today=today, markdown=False),
                inheritance_deadlines(intake, today=today), inheritance_split_plans(intake, today=today)]
    payroll = {'월급여액': 3510000, '공제대상가족수': 3, '자녀수': 1, '징수비율': 80, '지급연월': '2026-11'}
    out += [payroll_withholding_tax(payroll), payroll_withholding_tax({**payroll, '지급연월': '2027-01'})]
    sample = {'보험월': '2026-10', '가입부과': dict.fromkeys(('국민연금', '건강보험', '장기요양', '고용보험', '산재보험'), '가입'),
              '연금기준소득월액': 2004800, '연금적용월': '2026-07', '건강보수월액': 2004800, '건강적용월': '2026-01', '고용지급보수': 2004800}
    out += [employee_insurance_rules({'보험월': '2026-07'}), employee_insurance_rules({'보험월': '2027-01'}),
            employee_insurance_estimate(sample), employee_insurance_estimate({**sample, '보험월': '2026-11'})]
    return out


def test_b01_existing_seven_tools_never_emit_the_new_basis_kinds():
    responses = existing_tool_responses()
    assert len(responses) >= 20
    for response in responses:
        assert {b['종류'] for b in response['근거']} <= {'조문', '안내', '해석례'}
        assert _passes(public.EvidenceEnvelope, response)  # 공개 0.3.1 모델 그대로 통과


def test_b01_contract_addition_is_documented():
    readme = (HERE.parent / 'README.md').read_text(encoding='utf-8')
    changelog = (HERE.parent / 'CHANGELOG.md').read_text(encoding='utf-8')
    for text in (readme, changelog):
        assert '통칙' in text and '집행기준' in text and '계약 추가' in text and '기존 7개 도구' in text


# B02 ------------------------------------------------------------------------------

BASE = {'증여자': {'관계': '직계존속', '세부관계': '부'}, '수증자': {'거주자': True, '생년월일': '1990-01-01', '혼인출산_사실없음': True},
        '재산': [{'종류': '아파트', '가액': 100_000_000}], '거래형태': '무상', '과거증여': [], '신고여부': '기한내신고'}


def g11(**ret):
    r = review_result({**BASE, '증여일': '2026-10-05', '반환': {'반환전_결정받음': False, **ret}}, TODAY)
    return next(p for p in r['결과']['경로'] if p['규칙'] == 'G11'), r


@pytest.mark.parametrize('returned,status', [
    ('2027-02-01', '해당'),        # 신고기한(휴일 연장된 D1) 이내
    ('2027-05-01', '해당'),        # D3 법정 말일(토): 연장 여부와 무관하게 안
    ('2027-05-03', '판단필요'),    # 법정 말일 이후: 휴일 연장 적용이 미확인
    ('2027-05-04', '판단필요'),    # P09: 연장 시 날짜
    ('2027-05-05', '해당없음')])
def test_b02_p09_return_after_a_holiday_deadline_is_not_confirmed(returned, status):
    entry, r = g11(반환일=returned)
    assert entry['상태'] == status, entry['이유']
    assert entry['기한후_3개월'] == '2027-05-01' and entry['기한후_3개월_연장시'] == '2027-05-04'
    if status == '판단필요':
        assert entry['미확인'] is True and '법적으로 확인하지 못해 확정하지 않음' in entry['이유']
        assert any(m.startswith('G11:') for m in r['미확인'])
    if status == '해당':
        assert '법정 말일 2027-05-01' in entry['이유'] or '신고기한' in entry['이유']


def test_b02_p10_d5_gives_legal_and_extended_dates_and_marks_it_unconfirmed():
    r = deadlines_result({'증여일': '2026-02-10', '반환': {'사유발생일': '2026-02-05'}, '재산': [{'종류': '아파트'}]}, TODAY)
    d5 = next(x for x in r['결과']['일정'] if x['id'] == 'D5')
    assert d5['날짜'] == '2026-05-31' and d5['법정_말일'] == '2026-05-31' and d5['휴일연장_시_날짜'] == '2026-06-01'
    assert d5['날짜확정'] is False and '법적 미확인' in d5['비고'] and '국세기본법 제5조①' in d5['비고']
    assert any(m.startswith('D5:') and '법적 미확인' in m for m in r['미확인'])
    # 휴일이 아닌 법정 말일은 그대로 확정이다.
    plain = deadlines_result({'증여일': '2026-02-10', '반환': {'사유발생일': '2026-03-05'}, '재산': [{'종류': '아파트'}]}, TODAY)
    d5 = next(x for x in plain['결과']['일정'] if x['id'] == 'D5')
    assert d5['날짜'] == '2026-06-30' and '날짜확정' not in d5 and '휴일연장_시_날짜' not in d5


def test_b02_filing_deadlines_still_use_the_holiday_extension():
    r = deadlines_result({'증여일': '2026-02-10', '수증자': {'혼인무효판결확정일': '2026-02-05'}}, TODAY)
    items = {x['id']: x for x in r['결과']['일정']}
    assert items['D1']['날짜'] == '2026-06-01' and items['D6']['날짜'] == '2026-06-01'  # 신고 기한은 국기법5 연장
    assert '날짜확정' not in items['D1'] and '기한별_근거' in items['D1']


# B03 ------------------------------------------------------------------------------

@pytest.mark.parametrize('day,expect,reject', [('2016-12-05', '10%', '3%'), ('2017-06-01', '7%', '10%'), ('2018-06-01', '3%', '10%'),
                                              ('2026-12-05', '3%', '10%')])
def test_b03_deadline_tool_overall_note_uses_the_date_specific_rate(day, expect, reject):
    r = deadlines_result({'증여일': day}, TODAY)
    note = r['결과']['안내']
    assert f'신고세액공제({expect}' in note and f'({reject}' not in note
    d1 = next(x for x in r['결과']['일정'] if x['id'] == 'D1')
    assert f'신고세액공제 {expect}' in d1['설명']  # 같은 응답 안에서 일정 설명과 전체 안내가 같다


def test_b03_unknown_rate_period_does_not_state_a_rate():
    r = deadlines_result({'증여일': '2016-03-01'}, TODAY)
    assert '3%' not in r['결과']['안내'] and '확인하지 못함' in r['결과']['안내']
