"""PR #9 독립 검증 보고서(docs/verify/v0.3.1-independent-review.md)의 F1~F3 회귀.

기대값 출처: korean-tax law_article 직접 조회(2026-12-05).
- 「관공서의 공휴일에 관한 규정」 제2조: as_of=20250501에는 노동절이 없고(1·2·3·4·6·7·8·9·10호), as_of=20260501부터 제6호 노동절.
- 같은 규정 제3조①1호·③(as_of=20270503, 2026-05-11 시행본): 노동절이 토·일요일과 겹치면 다음 첫 비공휴일이 대체공휴일.
- 민법 제161조(as_of=20250501): 기간 말일이 토요일 또는 공휴일이면 익일 만료.
- 국세기본법 제5조①(as_of=20250501): 「근로자의 날 제정에 관한 법률」의 근로자의 날(2025-11-11 시행본부터 노동절)도 기한 특례 → 세법 기한은 해마다 5/1을 쉰다.
"""
from datetime import date

import pytest
from pydantic import ValidationError

from tax_brain_mcp.inheritance.holidays import is_civil_holiday, is_holiday, next_business_day, next_civil_business_day
from tax_brain_mcp.inheritance.schema import Intake
from tax_brain_mcp.server import inheritance_deadlines, inheritance_review
from tests.test_rules_report import base_intake

D = date.fromisoformat
KID = {'배우자': False, '자녀수': 1}


def renounce(d0):
    rows = {x['id']: x for x in inheritance_deadlines({'상속개시일': d0, '상속인': KID}, '2025-01-01')['결과']['항목']}
    return rows['renounce']


# 독립 검증 보고서 부록 A의 20건(제품 날짜 함수를 쓰지 않고 손으로 계산한 기대일)
@pytest.mark.parametrize('d0,expected', [
    ('2025-11-08', '2026-02-09'), ('2025-12-14', '2026-03-16'), ('2025-11-14', '2026-02-19'),
    ('2025-11-16', '2026-02-19'), ('2025-11-18', '2026-02-19'), ('2025-12-01', '2026-03-03'),
    ('2025-12-02', '2026-03-03'), ('2025-12-03', '2026-03-03'), ('2025-10-01', '2026-01-02'),
    ('2025-10-31', '2026-02-02'), ('2025-07-03', '2025-10-10'), ('2026-06-24', '2026-09-28'),
    ('2023-11-30', '2024-02-29'), ('2024-11-30', '2025-02-28'), ('2025-11-12', '2026-02-12'),
    ('2024-02-01', '2024-05-01'),   # 노동절 공휴일화 이전: 수요일 그대로
    ('2025-02-01', '2025-05-01'),   # 목요일 그대로
    ('2026-02-01', '2026-05-04'),   # 노동절(금) → 토·일 → 월
    ('2027-02-01', '2027-05-04'),   # 노동절 토 → 일 → 5/3 대체공휴일 → 화
    ('2027-02-03', '2027-05-04'),
])
def test_renounce_boundary_table_from_independent_review(d0, expected):
    assert renounce(d0)['날짜'] == expected


@pytest.mark.parametrize('d0', ['2024-02-01', '2025-02-01'])
def test_renounce_not_extended_by_labor_day_before_it_was_public_holiday(d0):
    row = renounce(d0)
    assert '제161조' not in row['비고'] and ['민법', '제161조', ''] not in row['근거']


def test_renounce_extension_cites_civil_code_and_holiday_regulation():
    row = renounce('2026-02-01')   # 2026-05-01은 공휴일 규정상 노동절
    assert ['민법', '제161조', ''] in row['근거'] and any(b[:3] == ['관공서의 공휴일에 관한 규정', '제2조', ''] for b in row['근거'])
    assert '2026-05-01' in row['비고']


def test_civil_and_tax_calendars_split_on_labor_day():
    # 세법 기한: 근로자의 날(노동절)은 해마다 휴일(국세기본법 제5조①3호) — 기존 결과 유지
    assert is_holiday(D('2025-05-01')) and next_business_day(D('2025-05-01')) == D('2025-05-02')
    assert is_holiday(D('2024-05-01'))
    # 민법 기간: 2026-05-01 시행본부터 공휴일
    assert not is_civil_holiday(D('2025-05-01')) and not is_civil_holiday(D('2024-05-01'))
    assert is_civil_holiday(D('2026-05-01')) and next_civil_business_day(D('2025-05-01')) == D('2025-05-01')


def test_tax_deadline_on_labor_day_still_rolls_over():
    # 상속세 신고기한이 5/1에 걸릴 수는 없지만 취득세·분할기한 계산은 같은 함수를 쓴다: 2025-05-01(목) → 5/2
    assert next_business_day(D('2025-05-01')) == D('2025-05-02')


# ---- F2: 2027-05-03 노동절 대체공휴일 + 다른 대체공휴일 누락 점검 ----
@pytest.mark.parametrize('day', ['2027-05-03'])
def test_labor_day_substitute_holiday_2027(day):
    assert D('2027-05-01').weekday() == 5 and D('2027-05-02').weekday() == 6
    assert is_holiday(D(day)) and is_civil_holiday(D(day))
    assert next_business_day(D('2027-05-01')) == D('2027-05-04')


@pytest.mark.parametrize('day', [
    '2024-02-12', '2024-05-06', '2025-03-03', '2025-05-06', '2025-10-08',
    '2026-03-02', '2026-05-25', '2026-08-17', '2026-10-05',
    '2027-02-09', '2027-05-03', '2027-08-16', '2027-10-04', '2027-10-11', '2027-12-27',
])
def test_substitute_holidays_present_per_regulation_article_3(day):
    # 규정 제3조①: 국경일·부처님오신날·노동절·어린이날·성탄절이 토·일과, 설·추석이 일요일과, 또는 다른 공휴일과 겹치면 다음 첫 비공휴일
    assert is_holiday(D(day))


def test_no_extra_substitute_for_holidays_outside_article_3():
    # 현충일 2027-06-06(일)·2026-06-06(토)은 제3조 대상(제2조 2~7·9·10호)이 아니다 → 대체공휴일 없음
    assert not is_holiday(D('2027-06-07')) and not is_holiday(D('2026-06-08'))
    # 설·추석은 토요일과 겹쳐도 대체하지 않는다(2026 추석 9/26 토 → 9/28 평일)
    assert not is_holiday(D('2026-09-28'))


# ---- F3: 숫자 Literal 칸도 엄격 ----
@pytest.mark.parametrize('bad', [True, 1.0, '1'])
def test_one_or_two_fields_reject_bool_float_string(bad):
    with pytest.raises(Exception):
        Intake.model_validate({**base_intake().model_dump(mode='json'),
                               '추정상속': [{'kind': '처분', 'window': bad, 'amount': 300_000_000, 'unexplained': 0}]})
    with pytest.raises(Exception):
        Intake.model_validate({**base_intake().model_dump(mode='json'),
                               '부동산': [{'가액': 100, '평가기준': '감정가', '감정기관수': bad}]})


@pytest.mark.parametrize('ok', [1, 2])
def test_one_or_two_fields_accept_ints(ok):
    d = base_intake().model_dump(mode='json')
    Intake.model_validate({**d, '추정상속': [{'kind': '처분', 'window': ok, 'amount': 300_000_000, 'unexplained': 0}]})
    Intake.model_validate({**d, '부동산': [{'가액': 100, '평가기준': '감정가', '감정기관수': ok}]})


def test_one_or_two_rejected_with_domain_message():
    d = {**base_intake().model_dump(mode='json'), '추정상속': [{'kind': '처분', 'window': True, 'amount': 300_000_000, 'unexplained': 0}]}
    with pytest.raises(ValidationError, match='추정상속.0.window'):
        inheritance_review(d, '2026-01-01', False)
    d['추정상속'][0]['window'] = 3
    with pytest.raises(ValidationError, match='2 이하'):
        inheritance_review(d, '2026-01-01', False)


def test_renounce_basis_names_holiday_regulation_version_by_deadline_date():
    def basis(d0):
        env = inheritance_deadlines({'상속개시일': d0, '상속인': KID}, '2025-01-01')
        return [b for b in env['결과'].get('기한별_근거', []) if b['법령'] == '관공서의 공휴일에 관한 규정']
    b = basis('2026-02-01')                       # 말일 2026-05-01 → 노동절 포함 시행본
    assert len(b) == 1 and b[0]['시행본'] == '2026-05-01' and b[0]['원문확인일'] == '2026-12-05'
    b = basis('2025-11-08')                       # 말일 2026-02-08(일): 2026-05-01 이전이라 노동절 없는 2023-05-04 시행본
    assert b and b[0]['시행본'] == '2023-05-04'
