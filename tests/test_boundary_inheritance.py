"""상속 도구 경계값 회귀. 기대값은 법령 원문(korean-tax law_article, as_of=20251001, 2026-12-05 직접 조회)에서 가져왔고
코드 출력으로 만들지 않았다. 시험마다 출처 조문을 적는다. 요일은 시험 안에서 한 번 더 확인한다.
"""
from datetime import date

import pytest
from pydantic import ValidationError

from tax_brain_mcp.inheritance.holidays import has_table, is_holiday
from tax_brain_mcp.inheritance.rules import add_months, filing_deadline, filing_due_date, spouse_split_deadline
from tax_brain_mcp.inheritance.schema import Intake
from tax_brain_mcp.server import inheritance_deadlines, inheritance_intake, inheritance_review, inheritance_split_plans
from tax_brain_mcp.vendor.upstage_calc.calc import inheritance_tax
from tests.test_rules_report import base_intake, M

EOK = 100 * M
D = date.fromisoformat


def tax(taxable, **kw):
    """무배우자·자녀 0 → 일괄공제 5억(제21조①). 장례비는 입력이 없어도 최소 500만원이 과세가액에서 빠진다
    (법 제14조①2호, 영 제9조②1호) → 과세표준 = estate − 500만원 − 5억."""
    return inheritance_tax(year=2025, estate_value=taxable + 5 * EOK + 5 * M, **kw)


# ---- 세율 구간 경계 ±1 [조문] 상증법 제26조 (as_of=20251001) ----
@pytest.mark.parametrize('base', [
    1 * EOK - 1, 1 * EOK, 1 * EOK + 1, 5 * EOK - 1, 5 * EOK, 5 * EOK + 1,
    10 * EOK - 1, 10 * EOK, 10 * EOK + 1, 30 * EOK - 1, 30 * EOK, 30 * EOK + 1,
])
def test_rate_bracket_boundaries(base):
    # 1억 이하 10% / 1~5억 1천만+20% / 5~10억 9천만+30% / 10~30억 2.4억+40% / 30억 초과 10.4억+50% (원 미만 버림)
    got = tax(base)['결과']
    assert got['과세표준'] == base
    if base < 1 * EOK:
        expected = base // 10
    elif base < 5 * EOK:
        expected = 10_000_000 + (base - 1 * EOK) * 20 // 100
    elif base < 10 * EOK:
        expected = 90_000_000 + (base - 5 * EOK) * 30 // 100
    elif base < 30 * EOK:
        expected = 240_000_000 + (base - 10 * EOK) * 40 // 100
    else:
        expected = 1_040_000_000 + (base - 30 * EOK) * 50 // 100
    assert got['산출세액'] == expected


@pytest.mark.parametrize('base,expected', [
    (1 * EOK + 5, 10_000_001), (5 * EOK + 4, 90_000_001), (10 * EOK + 3, 240_000_001), (30 * EOK + 2, 1_040_000_001),
])
def test_rate_bracket_one_won_increments(base, expected):
    # 제26조 각 구간 증분 세율: 20%·30%·40%·50% → 증분 5/4/3/2원이 1원이 되는 지점
    assert tax(base)['결과']['산출세액'] == expected


# ---- 금융재산 상속공제 경계 [조문] 제22조① ----
@pytest.mark.parametrize('net,expected', [
    (0, 0), (20_000_000 - 1, 20_000_000 - 1), (20_000_000, 20_000_000),      # 2천만원 이하: 순금융재산 전액
    (20_000_001, 20_000_000), (100_000_000, 20_000_000),                      # 초과: 20%와 2천만원 중 큰 금액
    (100_000_005, 20_000_001), (999_999_995, 199_999_999),
    (1_000_000_000, 200_000_000), (1_000_000_001, 200_000_000), (3_000_000_000, 200_000_000),  # 2억원 한도
])
def test_financial_deduction_boundaries(net, expected):
    r = inheritance_tax(year=2025, estate_value=50 * EOK, net_financial_assets=net)
    assert r['계산']['금융재산상속공제'] == expected


# ---- 일괄공제 vs 기초+인적공제 [조문] 제18조(2억), 제20조①1호(자녀 1인 5천만), 제21조①(5억과 큰 금액) ----
@pytest.mark.parametrize('children,lump,applied', [
    (1, True, 5 * EOK), (5, True, 5 * EOK),
    (6, True, 5 * EOK),          # 2억+6×5천만=5억: 같은 금액
    (7, False, 5 * EOK + 50 * M),  # 2억+7×5천만=5.5억 > 5억 → 개별
    (8, False, 6 * EOK),
])
def test_lump_sum_vs_itemised_boundary(children, lump, applied):
    r = inheritance_tax(year=2025, estate_value=50 * EOK, children=children)['계산']
    assert r['일괄공제_적용'] is lump
    assert r['인적공제_적용액'] == applied


def test_spouse_alone_gets_no_lump_sum():
    # 제21조②: 배우자 단독 상속이면 기초공제(제18조 2억)+인적공제로만
    it = base_intake(상속인={'배우자': True, '자녀수': 0}, 배우자_실제상속액=None)
    assert it.to_calc_kwargs()['children'] == 0
    out = inheritance_review(it.model_dump(mode='json'), '2025-11-01', False)['결과']
    assert out['계산내역']['일괄공제_적용'] is False


# ---- 배우자상속공제 하한 5억·상한 30억 [조문] 법 제19조④(5억 미만이면 5억), 제19조①2호(한도 30억) ----
@pytest.mark.parametrize('actual,expected', [
    (0, 5 * EOK), (5 * EOK - 1, 5 * EOK), (5 * EOK, 5 * EOK), (5 * EOK + 1, 5 * EOK + 1),
    (30 * EOK - 1, 30 * EOK - 1), (30 * EOK, 30 * EOK), (30 * EOK + 1, 30 * EOK),
])
def test_spouse_deduction_floor_and_cap(actual, expected):
    r = inheritance_tax(year=2025, estate_value=200 * EOK, children=1,
                        spouse={'actual': actual, 'legal_share': '3/5'})
    assert r['계산']['배우자상속공제'] == expected


# ---- 동거주택 상속공제 6억 한도 [조문] 제23조의2① ----
@pytest.mark.parametrize('value,expected', [(6 * EOK - 1, 6 * EOK - 1), (6 * EOK, 6 * EOK), (6 * EOK + 1, 6 * EOK)])
def test_cohabiting_house_cap(value, expected):
    r = inheritance_tax(year=2025, estate_value=50 * EOK, children=2,
                        cohabiting_house={'value': value})
    assert r['계산']['동거주택상속공제'] == expected


def test_cohabiting_house_requirement_edges():
    # 동거 10년 미만·무주택 아님·1세대 1주택 아님은 제외 [조문] 제23조의2①
    from tax_brain_mcp.inheritance.schema import CohabitingHouse
    ok = dict(가액=600 * M, 동거10년이상=True, 상속인_무주택=True, 일세대일주택=True,
              취득자관계='직계비속', 동거상속인_주택상속=True, 계속동거=True, 미성년기간_제외확인=True)
    assert base_intake(동거주택=ok).to_calc_kwargs()['cohabiting_house']['value'] == 600 * M
    for field in ('동거10년이상', '상속인_무주택', '일세대일주택'):
        assert base_intake(동거주택={**ok, field: False}).to_calc_kwargs()['cohabiting_house'] is None


# ---- 신고기한: 말일·6/9개월·휴일 이월 [조문] 제67조①④, 국세기본법 제5조① ----
@pytest.mark.parametrize('death,legal,due,foreign', [
    ('2025-10-01', '2026-04-30', '2026-04-30', False),   # 말일부터 6개월 (목)
    ('2025-10-31', '2026-04-30', '2026-04-30', False),   # 같은 달 말일 ±: 달이 같으면 기한 동일
    ('2025-11-01', '2026-05-31', '2026-06-01', False),   # 다음 달 1일: 기한이 한 달 뒤, 5/31 일요일 → 6/1(월)
    ('2025-07-05', '2026-01-31', '2026-02-02', False),   # 1/31 토 → 2/2(월)
    ('2026-04-10', '2026-10-31', '2026-11-02', False),   # 10/31 토 → 11/2(월)
    ('2025-02-10', '2025-08-31', '2025-09-01', False),   # 8/31 일 → 9/1(월)
    ('2025-08-20', '2026-02-28', '2026-03-03', False),   # 2/28 토 → 3/1 일 → 3/2 대체공휴일 → 3/3(화)
    ('2026-08-10', '2027-02-28', '2027-03-02', False),   # 2/28 일 → 3/1 3·1절(월) → 3/2(화)
    ('2023-08-31', '2024-02-29', '2024-02-29', False),   # 윤년 말일
    ('2025-12-05', '2026-09-30', '2026-09-30', True),    # ④ 외국 주소 9개월
    ('2025-08-05', '2026-05-31', '2026-06-01', True),    # 5/31 일 → 6/1(월)
    ('2025-05-05', '2026-02-28', '2026-03-03', True),
    ('2026-03-12', '2026-12-31', '2026-12-31', True),
])
def test_filing_deadline_month_end_weekend_holiday(death, legal, due, foreign):
    d = D(death)
    assert filing_deadline(d, foreign) == D(legal)
    assert filing_due_date(d, foreign) == D(due)
    # 이월 사유가 토·일·공휴일뿐임을 확인한다(법정 말일이 평일이면 그대로)
    assert (filing_due_date(d, foreign) == D(legal)) == (not is_holiday(D(legal)))


def test_filing_boundary_plus_minus_one_day_around_month_end():
    # 상속개시일 말일과 다음 달 1일의 6개월 기한이 한 달 차이 (제67조① '속하는 달의 말일부터')
    assert filing_deadline(D('2025-10-31')) == D('2026-04-30')
    assert filing_deadline(D('2025-11-01')) == D('2026-05-31')
    assert filing_deadline(D('2025-12-31')) == D('2026-06-30')
    assert filing_deadline(D('2026-01-01')) == D('2026-07-31')


@pytest.mark.parametrize('legal,expected', [
    ('2026-04-30', '2027-02-01'),   # 5/1부터 9개월 → 2027-01-31(일) → 2/1(월)
    ('2026-06-30', '2027-03-31'),
    ('2026-07-31', '2027-04-30'),
    ('2026-02-28', '2026-11-30'),
    ('2026-01-31', '2026-11-02'),   # 2/1부터 9개월 → 10/31(토) → 11/2(월)
    ('2025-08-31', '2026-06-01'),   # 9/1부터 9개월 → 5/31(일) → 6/1(월)
    ('2026-12-31', '2027-09-30'),
])
def test_spouse_split_deadline_boundaries(legal, expected):
    # [조문] 제19조② 신고기한의 다음날부터 9개월이 되는 날(민법 제157·160조 기간계산), 휴일이면 다음날(국세기본법 제5조①)
    assert spouse_split_deadline(D(legal)) == D(expected)


def test_deadlines_tool_acquisition_tax_and_filing_split_by_foreign_address():
    # 지방세법 제20조①: 취득세도 6개월(상속인 외국 주소면 9개월), 토·일·공휴일이면 다음날(지방세기본법 제24조①).
    # 상증법 제67조④: 피상속인이나 상속인이 외국 주소면 상속세 신고도 9개월.
    base = dict(상속개시일='2025-07-05', 상속인={'배우자': False, '자녀수': 1})
    rows = {x['id']: x for x in inheritance_deadlines(base, '2025-11-01')['결과']['항목']}
    assert rows['filing']['날짜'] == '2026-02-02' and rows['acq_tax']['날짜'] == '2026-02-02'
    heirs = {**base, '상속인': {'배우자': False, '자녀수': 1, '외국주소_있음': True}}
    rows = {x['id']: x for x in inheritance_deadlines(heirs, '2025-11-01')['결과']['항목']}
    assert rows['acq_tax']['날짜'] == '2026-04-30' and rows['filing']['날짜'] == '2026-04-30'
    deceased = {**base, '피상속인_외국주소': True}
    rows = {x['id']: x for x in inheritance_deadlines(deceased, '2025-11-01')['결과']['항목']}
    assert rows['filing']['날짜'] == '2026-04-30' and rows['acq_tax']['날짜'] == '2026-02-02'


@pytest.mark.parametrize('d0,expected', [
    ('2025-01-31', '2025-02-28'),    # 가족관계등록법 제84조① 1개월: 말일 보정(민법 제160조③)
    ('2024-01-31', '2024-02-29'),
    ('2025-11-30', '2025-12-30'),
])
def test_death_report_one_month_end_of_month_adjustment(d0, expected):
    rows = {x['id']: x for x in inheritance_deadlines({'상속개시일': d0, '상속인': {'배우자': False, '자녀수': 1}}, '2025-01-01')['결과']['항목']}
    assert rows['death_report']['날짜'] == expected


def test_renounce_three_months_rolls_over_weekend():
    # [조문] 민법 제1019조① 3개월(안 날 기준; 사망일로 참고 계산) + 민법 제161조: 기간 말일이 토요일·공휴일이면 익일 만료.
    # 2025-11-08 + 3개월 = 2026-02-08(일요일) → 2026-02-09(월)
    assert D('2026-02-08').weekday() == 6
    rows = {x['id']: x for x in inheritance_deadlines({'상속개시일': '2025-11-08', '상속인': {'배우자': False, '자녀수': 1}}, '2025-11-09')['결과']['항목']}
    assert rows['renounce']['날짜'] == '2026-02-09'


# ---- 공휴일 표 (관공서의 공휴일에 관한 규정) ----
@pytest.mark.parametrize('day,holiday', [
    ('2026-03-02', True),    # 3·1절(일) 대체공휴일
    ('2026-05-25', True),    # 석가탄신일(일) 대체
    ('2026-08-17', True), ('2026-10-05', True),
    ('2026-09-25', True),    # 추석
    ('2026-05-01', True),    # 근로자의 날(국세기본법 제5조①3호)
    ('2026-06-03', True),    # 전국동시지방선거
    ('2026-03-03', False), ('2026-02-19', False), ('2026-12-24', False),
    ('2027-03-01', True), ('2027-03-02', False),
])
def test_holiday_table_cases(day, holiday):
    assert is_holiday(D(day)) is holiday


def test_unknown_holiday_year_is_flagged_not_silent():
    assert not has_table(2030) and has_table(2026)
    out = inheritance_review({**base_intake().model_dump(mode='json'), '상속개시일': '2029-06-30'}, '2029-07-01', False)
    assert any(f['id'] == 'R10-1' for f in out['결과']['점검'])


# ---- 신고 접수일 경계: 기한 당일 / 다음날 [조문] 제69조① 기한 내 신고만 신고세액공제 ----
def test_receipt_date_on_deadline_vs_one_day_late():
    # 상속개시 2025-06-30 → 법정 말일 2025-12-31(수)
    on = base_intake(신고접수일=D('2025-12-31'))
    late = base_intake(신고접수일=D('2026-01-01'))
    a = inheritance_review(on.model_dump(mode='json'), '2026-02-01', False)['결과']
    b = inheritance_review(late.model_dump(mode='json'), '2026-02-01', False)['결과']
    assert a['세액']['신고세액공제'] == 3_400_714      # 3%
    assert b['세액']['신고세액공제'] == 0
    assert b['세액']['납부할세액'] > a['세액']['납부할세액']


def test_receipt_on_shifted_deadline_counts_as_on_time():
    # 법정 말일 2026-05-31(일) → 실제 기한 6/1(월): 6/1 접수는 기한 내, 6/2는 기한 후
    ok = base_intake(상속개시일=D('2025-11-10'), 신고접수일=D('2026-06-01'))
    late = base_intake(상속개시일=D('2025-11-10'), 신고접수일=D('2026-06-02'))
    assert inheritance_review(ok.model_dump(mode='json'), '2026-07-01', False)['결과']['세액']['신고세액공제'] > 0
    assert inheritance_review(late.model_dump(mode='json'), '2026-07-01', False)['결과']['세액']['신고세액공제'] == 0


# ---- 입력 누락·이상값 오류 ----
@pytest.mark.parametrize('bad', [
    {'상속개시일': '2025-02-30'}, {'상속개시일': '20251001'}, {'상속개시일': ''},
    {'금융재산': -1}, {'채무': -1}, {'장례비': -1},
    {'기타재산': '1'},
    {'상속인': {'자녀수': -1}}, {'상속인': {'자녀수': 1.5}},
    {'상속인': {'배우자': 'yes'}},
    {'상속인': {'없는칸': 1}}, {'없는칸': 1},
])
def test_invalid_intake_values_are_rejected(bad):
    base = {'상속개시일': '2025-10-01', '상속인': {'배우자': False, '자녀수': 1}}
    with pytest.raises(ValidationError):
        inheritance_review({**base, **bad}, '2025-11-01', False)


@pytest.mark.parametrize('today', ['2025-13-01', '2025-02-30', 'tomorrow', '2025/11/01'])
def test_invalid_today_is_rejected(today):
    with pytest.raises(ValueError):
        inheritance_deadlines({'상속개시일': '2025-10-01', '상속인': {'배우자': False, '자녀수': 1}}, today)


def test_intake_without_death_date_asks_first_and_has_no_facts():
    out = inheritance_intake({})
    assert out['결과']['질문'][0]['path'] == '상속개시일'
    assert out['기준일']['사실기준일'] is None


def test_missing_required_death_date_in_review_is_rejected():
    with pytest.raises(ValidationError):
        inheritance_review({'상속인': {'배우자': False, '자녀수': 1}}, '2025-11-01', False)


def test_nonresident_is_scope_error_not_tax():
    out = inheritance_review({'상속개시일': '2025-10-01', '거주자': False, '상속인': {'배우자': False, '자녀수': 1}}, '2025-11-01', False)
    assert out['결과']['오류'] and '세액' not in out['결과']
    plans = inheritance_split_plans({'상속개시일': '2025-10-01', '거주자': False, '상속인': {'배우자': False, '자녀수': 1}}, None, '2025-11-01')
    assert plans['결과']['분할안'] == []
