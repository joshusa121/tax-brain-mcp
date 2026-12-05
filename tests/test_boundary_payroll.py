"""원천징수(간이세액표) 경계값 회귀.

기대값은 법령 원문에서 가져왔다: korean-tax law_article('소득세법 시행령', '별표 2', as_of=20260226·20260228·20260301·20261101,
2026-12-05 직접 조회)의 근로소득 간이세액표 행과 '10,000천원 초과' 산식. 코드·vendor 출력으로 기대값을 만들지 않았다.
지방소득세 10%는 지방세법 제103조의13①, 소액 부징수 1천원 미만은 소득세법 제86조 1호, 10원 미만 끝수 버림은 국고금 관리법 제47조①.
"""
from fractions import Fraction

import pytest
from pydantic import ValidationError

from tax_brain_mcp.server import payroll_withholding_tax


def call(wage, family=1, children=0, ratio=100, month='2026-03'):
    return payroll_withholding_tax({'월급여액': wage, '공제대상가족수': family, '자녀수': children,
                                    '징수비율': ratio, '지급연월': month})


def exact_table_tax(envelope):
    s = envelope['결과']['단계별 값']
    rem = s['원 미만 잔액'].get('표 세액')
    return Fraction(s['표 세액']) + (Fraction(rem['분자'], rem['분모']) if rem else 0)


# [조문] 별표 2 행(월급여 천원 단위 '이상~미만', 공제대상가족 1~11명 순서). 줄 단위 원문 그대로.
ROWS = {  # 하한(원): 가족 1..11명 세액
    3_480_000: [124770, 99770, 60900, 47770, 37010, 31760, 26510, 21260, 16980, 13610, 10230],
    3_500_000: [127220, 102220, 62460, 49340, 37630, 32380, 27130, 21880, 17390, 14010, 10640],
    3_520_000: [129660, 104660, 64030, 50900, 38260, 33010, 27760, 22510, 17790, 14410, 11040],
    5_020_000: [338270, 309500, 240430, 221680, 202930, 184180, 165430, 146680, 127930, 109180, 90430],
    5_040_000: [341080, 312290, 243010, 224260, 205510, 186760, 168010, 149260, 130510, 111760, 93010],
    6_020_000: [510440, 468880, 398360, 379610, 360860, 342110, 323360, 304610, 285860, 267110, 248360],
    6_040_000: [514980, 471700, 401000, 382250, 363500, 344750, 326000, 307250, 288500, 269750, 251000],
    8_420_000: [1055460, 1005340, 857950, 827950, 797950, 767950, 737950, 707950, 677950, 647950, 617950],
    8_440_000: [1060140, 1010000, 862320, 832320, 802320, 772320, 742320, 712320, 682320, 652320, 622320],
    9_980_000: [1503990, 1428170, 1198650, 1168650, 1138650, 1108650, 1078650, 1048650, 1018650, 988650, 958650],
    10_000_000: [1507400, 1431570, 1200840, 1170840, 1140840, 1110840, 1080840, 1050840, 1020840, 990840, 960840],
}
PREVIOUS = {3_500_000: 3_480_000, 3_520_000: 3_500_000, 5_040_000: 5_020_000, 6_040_000: 6_020_000,
            8_440_000: 8_420_000, 10_000_000: 9_980_000}


@pytest.mark.parametrize('family', range(1, 12))
@pytest.mark.parametrize('lower', sorted(ROWS))
@pytest.mark.parametrize('month', ['2026-03', '2026-11', '2026-12'])
def test_table_rows_at_lower_bound_inclusive(lower, family, month):
    # 구간은 '이상~미만': 하한 원 금액은 그 행, 하한−1원은 아래 행
    expected = ROWS[lower][family - 1]
    r = call(lower, family, month=month)['결과']
    assert r['소득세'] == expected
    assert r['단계별 값']['표 구간 하한'] == lower
    assert r['지방소득세'] == expected // 10 // 10 * 10


@pytest.mark.parametrize('family', [1, 2, 6, 11])
@pytest.mark.parametrize('lower,below', sorted(PREVIOUS.items()))
def test_table_rows_just_below_lower_bound(lower, below, family):
    r = call(lower - 1, family)['결과']
    assert r['소득세'] == ROWS[below][family - 1]
    assert r['단계별 값']['표 구간 상한'] == lower


@pytest.mark.parametrize('month', ['2026-02', '2026-03'])
@pytest.mark.parametrize('lower', [3_480_000, 3_500_000, 3_520_000, 6_020_000, 6_040_000])
def test_rows_identical_in_both_2026_versions(lower, month):
    # 2026-02(20260226 시행본)와 2026-03 이후(20260228 시행본)의 위 행은 같은 값이다
    for family in range(1, 12):
        assert call(lower, family, month=month)['결과']['소득세'] == ROWS[lower][family - 1]


@pytest.mark.parametrize('wage,family,expected', [
    (1_769_999, 1, 14290), (1_770_000, 1, 14500), (1_769_999, 2, 9790), (1_770_000, 2, 10000),
    (1_769_999, 3, 1830), (1_770_000, 3, 2030),
    (2_669_999, 1, 44820), (2_670_000, 1, 45680), (2_669_999, 6, 9790), (2_670_000, 6, 10000),
    (2_669_999, 8, 3040), (2_670_000, 8, 3250),
])
def test_low_rows_and_family_columns(wage, family, expected):
    assert call(wage, family)['결과']['소득세'] == expected


@pytest.mark.parametrize('wage,family', [(1_770_000, 4), (1_770_000, 11), (2_670_000, 9), (2_670_000, 11)])
def test_dash_cells_are_zero_tax(wage, family):
    # 원문 표의 '-' 칸: 징수할 세액 없음
    assert call(wage, family)['결과']['소득세'] == 0


# [조문] 별표 2 '10,000천원 초과' 산식(가족 1명, 비율 100%): 해당 구간 하한 세액에 초과분×98%×세율을 더한다
FORMULA = [
    (10_000_000, Fraction(1_507_400)),                                   # 표의 '10,000천원' 행
    (10_000_001, Fraction(1_507_400) + Fraction(98, 100) * Fraction(35, 100) + 25_000),
    (14_000_000, Fraction(1_507_400 + 25_000) + 4_000_000 * Fraction(98, 100) * Fraction(35, 100)),
    (14_000_001, Fraction(1_507_400 + 1_397_000) + Fraction(98, 100) * Fraction(38, 100)),
    (28_000_000, Fraction(1_507_400 + 1_397_000) + 14_000_000 * Fraction(98, 100) * Fraction(38, 100)),
    (28_000_001, Fraction(1_507_400 + 6_610_600) + Fraction(98, 100) * Fraction(40, 100)),
    (30_000_000, Fraction(1_507_400 + 6_610_600) + 2_000_000 * Fraction(98, 100) * Fraction(40, 100)),
    (30_000_001, Fraction(1_507_400 + 7_394_600) + Fraction(40, 100)),
    (45_000_000, Fraction(1_507_400 + 7_394_600) + 15_000_000 * Fraction(40, 100)),
    (45_000_001, Fraction(1_507_400 + 13_394_600) + Fraction(42, 100)),
    (87_000_000, Fraction(1_507_400 + 13_394_600) + 42_000_000 * Fraction(42, 100)),
    (87_000_001, Fraction(1_507_400 + 31_034_600) + Fraction(45, 100)),
]


@pytest.mark.parametrize('wage,expected', FORMULA)
def test_high_income_formula_boundaries(wage, expected):
    env = call(wage)
    assert exact_table_tax(env) == expected
    income = int(expected) // 10 * 10
    assert env['결과']['소득세'] == income
    assert env['결과']['지방소득세'] == income // 10 // 10 * 10


def test_formula_is_continuous_at_each_bracket_edge():
    # 구간 경계 ±1원에서 세액이 점프하지 않는다(원문 산식의 상수가 이어진다)
    for edge in (14_000_000, 28_000_000, 30_000_000, 45_000_000, 87_000_000):
        below, at, above = (exact_table_tax(call(edge + d)) for d in (-1, 0, 1))
        assert 0 < at - below < 1 and 0 < above - at < 1


def test_just_below_10m_is_table_row_not_formula():
    s = call(9_999_999)['결과']['단계별 값']
    assert s['고액 산식 구간'] is None and call(9_999_999)['결과']['소득세'] == 1_503_990
    assert call(10_000_001)['결과']['단계별 값']['고액 산식 구간'] == {'하한 초과': 10_000_000, '상한 이하': 14_000_000}


# [조문] 소득세법 제86조 1호: 소득세 1천원 미만이면 징수하지 않는다 / 국고금 관리법 제47조①: 10원 미만 끝수는 계산하지 않는다
@pytest.mark.parametrize('ratio,wage,family,income', [(80, 1_730_000, 3, 0), (80, 1_075_000, 1, 1000)])
def test_small_amount_non_collection_edge(ratio, wage, family, income):
    assert call(wage, family, ratio=ratio)['결과']['소득세'] == income


@pytest.mark.parametrize('month', ['2026-01', '2026-12'])
def test_supported_month_edges(month):
    r = call(3_500_000, month=month)
    assert r['결과']['소득세'] == 127_220 and r['기준일']['사실기준일'] == month + '-01'


@pytest.mark.parametrize('month', ['2025-12', '2027-01'])
def test_unsupported_month_edges_have_no_tax(month):
    r = call(3_500_000, month=month)
    assert '소득세' not in r['결과'] and r['결과']['오류'] and r['미확인']


@pytest.mark.parametrize('ratio,expected', [(80, 101_776), (100, 127_220), (120, 152_664)])
def test_collection_ratio_exact(ratio, expected):
    # 징수비율 80/100/120: 표 세액 127,220(별표 2 행) × 비율, 10원 미만 버림(국고금 관리법 제47조①). 비율 자체는 Openhago 요구사항 R1 기록(원문 직접 대조 미실시)
    assert call(3_500_000, ratio=ratio)['결과']['소득세'] == expected // 10 * 10


@pytest.mark.parametrize('patch', [
    {'월급여액': None}, {'월급여액': '3500000'}, {'공제대상가족수': None}, {'공제대상가족수': 1.0}, {'지급연월': None},
    {'지급연월': '2026-03-01'}, {'지급연월': '202603'}, {'지급연월': ''}, {'자녀수': None}, {'징수비율': '100'},
])
def test_abnormal_values_rejected(patch):
    with pytest.raises(ValidationError):
        payroll_withholding_tax({'월급여액': 3_500_000, '공제대상가족수': 1, '지급연월': '2026-03', **patch})


@pytest.mark.parametrize('drop', ['월급여액', '공제대상가족수', '지급연월'])
def test_missing_required_fields_rejected(drop):
    data = {'월급여액': 3_500_000, '공제대상가족수': 1, '지급연월': '2026-03'}
    del data[drop]
    with pytest.raises(ValidationError):
        payroll_withholding_tax(data)
