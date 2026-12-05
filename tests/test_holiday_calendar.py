"""공휴일 달력 시험. 생성된 공휴일 목록을 「관공서의 공휴일에 관한 규정」 시행본 원문과 대조하고, 재검증 보고서의 경계 사례를 고정한다.

기대 목록은 코드 출력이 아니라 규정 원문(korean-tax law_article(as_of) 직접 조회, 2026-12-05)을 손으로 적용해 적었다.
- 2023-05-04 시행본 제2조: 일요일, 국경일(3·1절·광복절·개천절·한글날), 1/1, 설 전날·설날·다음 날, 부처님 오신 날, 어린이날, 현충일,
  추석 전날·추석·다음 날, 성탄절, 임기만료 선거일, 임시공휴일. 제3조: 국경일·부처님·어린이날·성탄절이 토·일과, 설·추석이 일요일과, 이들이 평일에 다른 공휴일과 겹치면
  다음 첫 비공휴일이 대체공휴일(토요일이면 다음 비공휴일).
- 2026-05-01 시행본: 제2조 제6호 노동절(5/1) 신설, 제3조에 노동절 포함.
- 2026-05-11 시행본: 제2조 제2호가 「국경일에 관한 법률」의 모든 국경일 → 제헌절 7/17 공휴일. 제3조 그대로.
- 세법 기한(국세기본법 제5조①·지방세기본법 제24조①): 위 공휴일·대체공휴일 + 해마다 5/1(근로자의 날·노동절).
"""
from datetime import date

import pytest

from tax_brain_mcp.inheritance.holidays import (
    has_table, is_civil_holiday, is_holiday, next_business_day, next_civil_business_day, roll_civil, roll_tax, rule_version_on, version_on,
)
from tax_brain_mcp.server import inheritance_deadlines

D = date.fromisoformat
KID = {'배우자': False, '자녀수': 1}


def md(*pairs):
    return set(pairs)


# 연도별 공휴일(일요일 단독 제외) 기대 목록: (월, 일). 대체공휴일·선거일·임시공휴일 포함.
EXPECTED_CIVIL = {
    2024: md((1, 1), (2, 9), (2, 10), (2, 11), (2, 12), (3, 1), (4, 10), (5, 5), (5, 6), (5, 15), (6, 6), (8, 15), (9, 16), (9, 17), (9, 18),
             (10, 1), (10, 3), (10, 9), (12, 25)),     # 노동절·제헌절 없음, 2/10 토 설날 → 2/11 일요일 설 연휴 → 2/12 대체
    2025: md((1, 1), (1, 27), (1, 28), (1, 29), (1, 30), (3, 1), (3, 3), (5, 5), (5, 6), (6, 3), (6, 6), (8, 15), (10, 3), (10, 5), (10, 6),
             (10, 7), (10, 8), (10, 9), (12, 25)),     # 5/5 어린이날=부처님 → 5/6, 10/5 일요일 추석 전날 → 10/8
    2026: md((1, 1), (2, 16), (2, 17), (2, 18), (3, 1), (3, 2), (5, 1), (5, 5), (5, 24), (5, 25), (6, 3), (6, 6), (7, 17), (8, 15), (8, 17),
             (9, 24), (9, 25), (9, 26), (10, 3), (10, 5), (10, 9), (12, 25)),   # 5/1 노동절, 7/17 제헌절(금), 9/26 토 추석 연휴는 대체 없음
    2027: md((1, 1), (2, 6), (2, 7), (2, 8), (2, 9), (3, 1), (5, 1), (5, 3), (5, 5), (5, 13), (6, 6), (7, 17), (7, 19), (8, 15), (8, 16),
             (9, 14), (9, 15), (9, 16), (10, 3), (10, 4), (10, 9), (10, 11), (12, 25), (12, 27)),   # 5/1 토 → 5/3, 7/17 토 → 7/19, 6/6 일 현충일은 대체 없음
}


@pytest.mark.parametrize('year', sorted(EXPECTED_CIVIL))
def test_civil_calendar_matches_regulation_text(year):
    got = {(d.month, d.day) for d in (date.fromordinal(date(year, 1, 1).toordinal() + i) for i in range(366)) if d.year == year and is_civil_holiday(d) and d.weekday() < 5}
    assert got == {x for x in EXPECTED_CIVIL[year] if date(year, *x).weekday() < 5}
    # 주말에 걸린 공휴일도 목록에 있다(대체공휴일 계산의 기준)
    assert all(is_civil_holiday(date(year, *x)) for x in EXPECTED_CIVIL[year])


@pytest.mark.parametrize('year', sorted(EXPECTED_CIVIL))
def test_tax_calendar_is_civil_plus_labor_day_every_year(year):
    weekdays = [d for d in (date.fromordinal(date(year, 1, 1).toordinal() + i) for i in range(366)) if d.year == year and d.weekday() < 5]
    tax = {(d.month, d.day) for d in weekdays if is_holiday(d)}
    civil = {(d.month, d.day) for d in weekdays if is_civil_holiday(d)}
    assert tax == civil | ({(5, 1)} if date(year, 5, 1).weekday() < 5 else set())


def test_each_date_uses_the_regulation_version_in_force_that_day():
    assert rule_version_on(D('2026-04-30')).effective == D('2023-05-04')
    assert rule_version_on(D('2026-05-01')).effective == D('2026-05-01')
    assert rule_version_on(D('2026-05-10')).effective == D('2026-05-01')
    assert rule_version_on(D('2026-05-11')).effective == D('2026-05-11')
    # 노동절: 2026-05-01 시행본부터. 제헌절: 2026-05-11 시행본부터(2025·2026-05-10 이전 7/17은 해당 없음 → 7/17은 2026부터)
    assert not is_civil_holiday(D('2025-05-01')) and is_civil_holiday(D('2026-05-01'))
    assert not is_civil_holiday(D('2025-07-17')) and is_civil_holiday(D('2026-07-17'))
    assert is_civil_holiday(D('2027-07-19')) and not is_civil_holiday(D('2027-07-20'))
    assert not is_civil_holiday(D('2024-07-17'))


def test_unconfirmed_years_flagged_with_earliest_possible_date():
    r = roll_civil(D('2029-02-10'))      # 토요일
    assert r.date == D('2029-02-12') and not r.confirmed and r.unconfirmed_years == (2029,)
    assert roll_tax(D('2027-05-01')).confirmed and roll_tax(D('2027-05-01')).date == D('2027-05-04')
    # 표가 있는 해의 마지막 날(금요일)은 그대로이고 확정, 표 없는 해로 넘어가는 이월은 확정하지 못한다
    assert roll_tax(D('2027-12-31')) .date == D('2027-12-31') and roll_tax(D('2027-12-31')).confirmed
    assert not roll_tax(D('2028-01-01')).confirmed and roll_tax(D('2028-01-01')).date == D('2028-01-03')
    assert has_table(2026) and not has_table(2028)


# ---- 재검증 보고서 경계 사례: 상속개시일 → 상속포기 기한 ----
def renounce(d0):
    rows = {x['id']: x for x in inheritance_deadlines({'상속개시일': d0, '상속인': KID}, '2025-01-01')['결과']['항목']}
    return rows['renounce']


@pytest.mark.parametrize('d0,expected', [
    ('2025-04-17', '2025-07-17'),    # 제헌절 복원 전: 평일 그대로
    ('2026-04-17', '2026-07-20'),    # 7/17 금요일 제헌절 → 토·일 → 월
    ('2027-04-17', '2027-07-20'),    # 7/17 토 제헌절 → 일 → 7/19 대체공휴일 → 화
    ('2027-04-18', '2027-07-20'),    # 7/18 일
    ('2027-04-19', '2027-07-20'),    # 7/19 대체공휴일
    ('2026-04-16', '2026-07-16'),    # 직전 평일
    ('2026-02-01', '2026-05-04'), ('2027-02-01', '2027-05-04'), ('2027-02-03', '2027-05-04'),
    ('2024-02-01', '2024-05-01'), ('2025-02-01', '2025-05-01'),
])
def test_renounce_report_boundary_cases(d0, expected):
    assert renounce(d0)['날짜'] == expected


def test_renounce_in_unlisted_year_gives_earliest_date_with_warning():
    row = renounce('2028-11-10')     # 법정 말일 2029-02-10(토): 2029년 표 없음
    assert row['날짜'] == '2029-02-12' and row['날짜확정'] is False
    assert '확인 필요' in row['비고'] and '2029년' in row['비고'] and '가장 이른 가능 날짜' in row['비고']
    env = inheritance_deadlines({'상속개시일': '2028-11-10', '상속인': KID}, '2025-01-01')
    assert any('공휴일 표' in x and '2029년' in x for x in env['미확인'])


def test_past_earliest_date_in_unlisted_year_is_not_called_overdue():
    env = inheritance_deadlines({'상속개시일': '2023-02-27', '상속인': KID}, '2030-01-01')
    rows = {x['id']: x for x in env['결과']['항목']}
    assert rows['renounce']['날짜확정'] is False and rows['renounce']['상태'] == '확인필요'
    assert all(rows[i]['상태'] == '확인필요' for i in ('filing', 'acq_tax'))


def test_listed_years_have_no_unconfirmed_flag():
    rows = {x['id']: x for x in inheritance_deadlines({'상속개시일': '2026-02-01', '상속인': {'배우자': True, '자녀수': 1}}, '2026-03-01')['결과']['항목']}
    assert not any('날짜확정' in r for r in rows.values())


# ---- 근거 시행본: 법정 말일에 시행 중인 시행본 ----
def basis(env, law):
    return {b['조항']: b for b in env['결과'].get('기한별_근거', []) if b['법령'] == law}


def test_basis_versions_follow_deadline_date():
    for d0, end, ver in [('2025-11-08', '2026-02-08', '2023-05-04'), ('2026-02-01', '2026-05-01', '2026-05-01'),
                         ('2026-02-09', '2026-05-09', '2026-05-01'), ('2026-04-17', '2026-07-17', '2026-05-11'), ('2027-04-17', '2027-07-17', '2026-05-11')]:
        env = inheritance_deadlines({'상속개시일': d0, '상속인': KID}, '2025-01-01')
        b = basis(env, '관공서의 공휴일에 관한 규정')
        assert b['제2조']['시행본'] == ver, (d0, end)
    env = inheritance_deadlines({'상속개시일': '2027-04-17', '상속인': KID}, '2025-01-01')
    assert '제3조' in basis(env, '관공서의 공휴일에 관한 규정')      # 7/19 대체공휴일을 밟음
    assert '제3조' not in basis(inheritance_deadlines({'상속개시일': '2025-11-08', '상속인': KID}, '2025-01-01'), '관공서의 공휴일에 관한 규정')


def test_tax_deadline_basis_points_to_version_on_legal_end_date():
    # 2025-08-20 사망 → 법정 말일 2026-02-28(토): 국세기본법 제5조 2026-01-02 시행본(2026-02-28 시행 중), 공휴일에 관한 법률 2022-01-01 시행본
    env = inheritance_deadlines({'상속개시일': '2025-08-20', '상속인': KID}, '2025-09-01')
    assert basis(env, '국세기본법')['제5조 ①']['시행본'] == '2026-01-02'
    assert basis(env, '공휴일에 관한 법률')['제2조']['시행본'] == '2022-01-01'
    assert version_on('국세기본법', '제5조', D('2025-11-10')) == D('2025-10-01')     # 근로자의 날 → 노동절 개정은 2025-11-11 시행본
    assert version_on('국세기본법', '제5조', D('2025-11-11')) == D('2025-11-11')


# ---- 세법 기한 계산 함수: 5/1 해마다, 제헌절·대체공휴일 반영 ----
@pytest.mark.parametrize('day,expected', [
    ('2024-05-01', '2024-05-02'), ('2025-05-01', '2025-05-02'), ('2026-05-01', '2026-05-04'), ('2027-05-01', '2027-05-04'),
    ('2027-05-03', '2027-05-04'), ('2026-07-17', '2026-07-20'), ('2027-07-17', '2027-07-20'), ('2027-07-19', '2027-07-20'),
    ('2025-07-17', '2025-07-17'),
])
def test_tax_next_business_day(day, expected):
    assert next_business_day(D(day)) == D(expected)


@pytest.mark.parametrize('day,expected', [
    ('2025-05-01', '2025-05-01'), ('2026-07-17', '2026-07-20'), ('2027-07-17', '2027-07-20'), ('2027-05-01', '2027-05-04'),
])
def test_civil_next_business_day(day, expected):
    assert next_civil_business_day(D(day)) == D(expected)
