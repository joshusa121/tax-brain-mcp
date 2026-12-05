"""근로자 사회보험 경계·근거 회귀.

기대값 출처(2026-12-05 korean-tax law_article 직접 조회): 국민건강보험법 시행령 제44조①(1만분의 719, as_of 20260301·20261101),
고용보험·산재보험료징수법 시행령 제12조①2호(실업급여 1천분의 18 → 근로자 0.9%), 노인장기요양보험법 시행령 제4조(100만분의 9,448),
국민연금법 제88조③(법정 1천분의 65, 2026년은 법률 제20903호 부칙 제4조 4.75%), 국고금 관리법 제47조①(10원 미만 버림).
국민연금 한도·건강 상하한은 고시(제2025-24호·제2026-31호·제2025-222호)와 국민연금공단 공식 안내.
"""
from datetime import date

import pytest
from pydantic import ValidationError

from tax_brain_mcp.server import employee_insurance_estimate as estimate, employee_insurance_rules as rules
from tests.test_insurance import inputs

ALL = ('국민연금', '건강보험', '장기요양', '고용보험', '산재보험')


def ref(month, name, **over):
    return estimate(inputs(month=month, **over))['결과']['보험별'][name]['참고액']


# ---- 6→7월 연금 한도 전환: 하한 400,000→410,000, 상한 6,370,000→6,590,000 ----
@pytest.mark.parametrize('month,base,expected', [
    ('2026-06', 400_000, 19_000), ('2026-07', 400_000, 19_470),      # 400,000은 6월 하한, 7월엔 하한 미달
    ('2026-06', 410_000, 19_470), ('2026-07', 410_000, 19_470),
    ('2026-06', 6_370_000, 302_570), ('2026-06', 6_380_000, 302_570),
    ('2026-07', 6_370_000, 302_570), ('2026-07', 6_380_000, 303_050), ('2026-07', 6_590_000, 313_020),
])
def test_pension_limit_switch_between_june_and_july(month, base, expected):
    assert estimate(inputs(base, month))['결과']['보험별']['국민연금']['참고액'] == expected


def test_pension_rules_limits_by_month():
    june = rules({'보험월': '2026-06', '선택보험': ['국민연금']})['결과']['보험별']['국민연금']
    july = rules({'보험월': '2026-07', '선택보험': ['국민연금']})['결과']['보험별']['국민연금']
    assert (june['기준액하한'], june['기준액상한'], june['고시']) == (400_000, 6_370_000, '보건복지부고시 제2025-24호')
    assert (july['기준액하한'], july['기준액상한'], july['고시']) == (410_000, 6_590_000, '보건복지부고시 제2026-31호')
    assert june['근로자요율'] == july['근로자요율'] == '4.75%' and june['전체요율'] == '9.5%'


# ---- 10→11월 장기요양 비율 전환 [조문] 노인장기요양보험법 시행령 제4조(9,448/1,000,000) / 법률 제21690호 부칙 제3조 ----
def test_care_ratio_switch_between_october_and_november():
    oct_, nov = (rules({'보험월': m, '선택보험': ['장기요양']})['결과']['보험별']['장기요양'] for m in ('2026-10', '2026-11'))
    assert oct_['건강보험료대비비율'] == '0.9448/7.19' and nov['건강보험료대비비율'] == '0.1314'
    assert oct_['규칙적용기간'] == ['2026-01', '2026-10'] and nov['규칙적용기간'] == ['2026-11', '2026-12']
    assert oct_['법시행일'] is None and nov['법시행일'] == '2026-11-27'


@pytest.mark.parametrize('month,expected', [('2026-10', 9470), ('2026-11', 9460), ('2026-12', 9460), ('2026-09', 9470)])
def test_care_amount_on_72070_health_premium(month, expected):
    assert ref(month, '장기요양') == expected     # 건강 72,070원: 10월까지 72,070×9448/71900, 11월부터 ×0.1314


# ---- 건강보험 상한·하한 ±1 [조문] 고시 제2025-222호: 전체 하한 20,160·상한 9,183,480, 근로자 1/2 ----
@pytest.mark.parametrize('base,expected', [
    (280_388, 10_080), (280_389, 10_080), (280_390, 10_080), (280_391, 10_080),   # 하한 아래도 하한 20,160의 1/2
    (127_725_730, 4_591_730), (127_725_731, 4_591_740), (127_725_732, 4_591_740),
])
def test_health_floor_and_ceiling_pm1(base, expected):
    assert ref('2026-05', '건강보험', base=base) == expected


def test_health_rules_pinned():
    h = rules({'보험월': '2026-05', '선택보험': ['건강보험']})['결과']['보험별']['건강보험']
    assert (h['근로자요율'], h['전체요율'], h['전체보험료하한'], h['전체보험료상한']) == ('3.595%', '7.19%', 20_160, 9_183_480)
    assert rules({'보험월': '2026-05', '선택보험': ['고용보험']})['결과']['보험별']['고용보험']['근로자요율'] == '0.9%'
    assert rules({'보험월': '2026-05', '선택보험': ['산재보험']})['결과']['보험별']['산재보험']['근로자요율'] == '0%'


# ---- 고용보험 0.9% 10원 절사 경계 ----
@pytest.mark.parametrize('pay,expected', [(0, 0), (1_110, 0), (1_111, 0), (1_112, 10), (2_222, 10), (2_223, 20)])
def test_employment_ten_won_truncation_edge(pay, expected):
    assert ref('2026-05', '고용보험', base=pay) == expected


# ---- 연금 천원 절사와 10원 절사 ----
@pytest.mark.parametrize('base,expected', [(999_999, 47_450), (1_000_000, 47_500), (1_000_999, 47_500), (1_001_000, 47_540)])
def test_pension_thousand_won_then_ten_won(base, expected):
    # 기준소득월액 천원 미만 버림 → ×4.75% → 10원 미만 버림: 999,000×4.75%=47,452.5→47,450, 1,001,000×4.75%=47,547.5→47,540
    assert estimate(inputs(base, '2026-05'))['결과']['보험별']['국민연금']['참고액'] == expected


# ---- 입력 이상값: 오류/미확인 구분 ----
@pytest.mark.parametrize('change', [
    {'선택보험': []}, {'지급일': '2026-11-31'}, {'지급일': '20261101'}, {'근로자유형': ''},
    {'고지액': {'국민연금': -1}}, {'고지액': {'없는보험': 1}}, {'연금기준소득월액': None, '건강적용월': '2026-13'},
    {'가입부과': {'국민연금': '가입함'}}, {'가입부과': {'없는보험': '가입'}}, {'예외': '휴직'},
])
def test_abnormal_estimate_inputs_rejected(change):
    with pytest.raises(ValidationError):
        estimate({**inputs(month='2026-11'), **change})


@pytest.mark.parametrize('change', [{'선택보험': []}, {'선택보험': ['없는보험']}, {'보험월': '2026-00'}, {'보험월': None}, {'근로자유형': ''}])
def test_abnormal_rules_inputs_rejected(change):
    with pytest.raises(ValidationError):
        rules({'보험월': '2026-11', **change})


def test_payment_date_month_edges():
    ok = estimate({**inputs(month='2026-11'), '지급일': '2026-11-30'})
    assert ok['결과']['계산지원'] is True
    for day in ('2026-10-31', '2026-12-01'):
        r = estimate({**inputs(month='2026-11'), '지급일': day})
        assert r['결과']['계산지원'] is False and '지급월과 보험월 불일치' in r['결과']['예외']


def test_care_enrolled_without_health_result_is_unknown_not_zero():
    r = estimate({'보험월': '2026-11', '가입부과': {'장기요양': '가입', '건강보험': '미확인'}})
    care = r['결과']['보험별']['장기요양']
    assert care['참고액'] is None and any('장기요양' in s and '미확인' in s for s in r['미확인'])


def test_supported_year_edges_2026_01_and_2026_12_and_outside():
    for month in ('2026-01', '2026-12'):
        assert estimate(inputs(month=month))['결과']['계산지원'] is True
    for month in ('2025-12', '2027-01'):
        assert estimate(inputs(month=month))['결과']['계산지원'] is False


def test_rules_outside_2026_have_no_calculation_rules():
    assert rules({'보험월': '2025-12'})['결과']['계산지원'] is False
    assert rules({'보험월': '2025-12'})['결과']['보험별'] == {}
    r27 = rules({'보험월': '2027-01', '선택보험': ['건강보험', '국민연금']})['결과']['보험별']
    assert r27['건강보험']['전체요율'] == '7.19%' and r27['국민연금']['근로자요율'] == '5%'   # 시행령 제44조① as_of=20270101, 부칙 제4조
