"""근거(법령·조·항·시행본·원문확인일) 고정 시험. 조문 번호·시행본이 바뀌면 깨진다.

기대값은 코드가 아니라 법령 원문에서 가져왔다(korean-tax law_article as_of, 2026-12-05 직접 조회):
- 상증법 제26조·제22조·제20조·제67조·제21조 as_of=20251001 → 적용 시행일 20251001 (v0.2.1 검증서의 15조문 조회와 일치)
- 국민연금법 제88조: as_of 20260701 → 시행 20260617, as_of 20261101 → 20261020
- 국민건강보험법 시행령 제44조: as_of 20260301 → 20260219, as_of 20261101 → 20261001 (1만분의 719)
- 노인장기요양보험법 시행령 제4조: 20260512 / 제9조: as_of 20261001 → 20260526 (11월은 법률 제21690호 부칙 제3조에 따라 11-27 판)
- 고용산재 징수법 시행령 제12조: 20251223 / 국고금 관리법 제47조: 20260102
"""
from datetime import date

import pytest

from tax_brain_mcp.server import (employee_insurance_estimate, employee_insurance_rules, inheritance_deadlines,
                                  inheritance_intake, inheritance_review, inheritance_split_plans, payroll_withholding_tax)
from tests.test_insurance import inputs
from tests.test_rules_report import M, base_intake

LAW = '상속세 및 증여세법'
D = date.fromisoformat


def pairs(env):
    return {(b['법령'], b['조항']) for b in env['근거']}


def intake_dict(death):
    return {'상속개시일': death, '상속인': {'배우자': True, '자녀수': 2}, '금융재산': 300 * M, '기타재산': 1700 * M,
            '배우자_실제상속액': 1000 * M}


# ---------------- 상속: 도구별 근거 고정 ----------------
DEADLINES_PAIRS = {
    ('가족관계의 등록 등에 관한 법률', '제84조 ①'), ('민법', '제1019조 ①'), ('국세청 안내', '상속재산 및 사전증여재산 확인 신청'),
    (LAW, '제67조 ①'), (LAW, '제69조 ①'), (LAW, '제71조 ①'), (LAW, '제71조 ②1호나목'), (LAW, '제67조 ④'),
    ('국세청', '서면-2025-법규재산-0574'), ('지방세법', '제20조 ①'), ('정부24 안내', '안심상속 원스톱 서비스'),
    (LAW, '제19조 ②'), ('민법', '제1013조 ①'), ('민법', '제921조'),
}
INTAKE_PAIRS = {(LAW, '제67조 ④'), ('지방세법', '제20조 ①'), (LAW, '제2조 8호'), ('민법', '제1001조'), (LAW, '제67조 ①')}
REVIEW_CORE = {(LAW, x) for x in ('제26조', '제21조 ①', '제22조 ①', '제22조 ②', '제18조', '제20조 ①', '제19조 ①', '제19조 ②',
                                  '제67조 ①', '제69조 ①', '제24조', '제25조 ①', '제13조 ①', '제14조 ①', '제15조 ①', '제23조의2 ①')}
PLANS_CORE = {(LAW, x) for x in ('제26조', '제21조 ①', '제22조 ①', '제19조 ①', '제3조의2 ①', '제3조의2 ③', '제67조 ①', '제69조 ①')} | {
    (LAW + ' 시행령', '제3조 ①'), (LAW + ' 시행령', '제17조 ①')}


@pytest.mark.parametrize('death', ['2025-09-30', '2025-10-01'])
def test_inheritance_basis_sets_are_pinned(death):
    d = intake_dict(death)
    # 2025-10-01: 상속포기 3개월 말일 2026-01-01(공휴일) → 민법 제161조 이월 근거가 붙는다.
    # 배우자 분할기한 법정 말일 2027-01-31(일)도 옮겨져 국세기본법 제5조①·공휴일에 관한 법률 제2조가 붙는다
    expected = DEADLINES_PAIRS | ({('민법', '제161조'), ('관공서의 공휴일에 관한 규정', '제2조'), ('국세기본법', '제5조 ①'), ('공휴일에 관한 법률', '제2조')}
                                  if death == '2025-10-01' else set())
    assert pairs(inheritance_deadlines(d, '2025-11-01')) == expected
    assert pairs(inheritance_intake(d)) == INTAKE_PAIRS
    assert REVIEW_CORE <= pairs(inheritance_review(d, '2025-11-01', False))
    assert PLANS_CORE <= pairs(inheritance_split_plans(d, None, '2025-11-01'))


@pytest.mark.parametrize('tool', ['review', 'deadlines', 'plans', 'intake'])
def test_inheritance_statute_basis_dates(tool):
    d = intake_dict('2025-10-01')
    env = {'review': lambda: inheritance_review(d, '2025-11-01', False), 'deadlines': lambda: inheritance_deadlines(d, '2025-11-01'),
           'plans': lambda: inheritance_split_plans(d, None, '2025-11-01'), 'intake': lambda: inheritance_intake(d)}[tool]()
    assert env['기준일']['법령시행본'] == '2025-10-01'
    for b in env['근거']:
        if b['법령'] == LAW:     # 상증법 조문은 모두 as_of=20251001 시행본으로 확인했다고 표시
            assert b['시행본'] == '2025-10-01' and b['원문확인일'] is not None and b['링크'].startswith('https://www.law.go.kr/')


@pytest.mark.parametrize('death,note', [
    ('2025-09-30', '상속개시일이 법령시행본(2025-10-01)보다 앞섬'),
    ('2026-03-01', '법령시행본(2025-10-01) 이후 개정 여부'),
])
def test_two_reference_dates_flag_version_gap(death, note):
    env = inheritance_deadlines(intake_dict(death), '2026-03-02')
    assert env['기준일']['사실기준일'] == death
    assert any(note in s for s in env['미확인'])


def test_fact_date_on_law_version_date_has_no_gap_note():
    env = inheritance_deadlines(intake_dict('2025-10-01'), '2025-11-01')
    assert not any('법령시행본(2025-10-01)' in s for s in env['미확인'])


FINDING_BASIS = {  # 점검 항목 id → 반드시 포함해야 하는 근거 (rules.py 항목 정의와 상증법 원문 조문 구조)
    'R03': [(LAW, '제19조', '②')], 'R04': [(LAW, '제19조', '①'), ('상속세 및 증여세법 시행령', '제17조', '①')],
    'R05': [(LAW, '제22조', '①'), (LAW, '제22조', '②')], 'R07': [(LAW, '제21조', '①'), (LAW, '제18조', ''), (LAW, '제20조', '①')],
    'R10': [(LAW, '제67조', '①'), (LAW, '제69조', '①')],
}


def test_finding_level_basis_pins():
    out = inheritance_review(base_intake().model_dump(mode='json'), '2025-11-04', False)['결과']
    got = {f['id']: {tuple(b) for b in f['근거']} for f in out['점검']}
    for fid, expected in FINDING_BASIS.items():
        assert set(expected) <= got[fid], fid


# ---------------- 원천징수 ----------------
PAYROLL_PAIRS = [('소득세법 시행령', '별표 2'), ('소득세법', '제86조'), ('지방세법', '제103조의13'),
                 ('국고금 관리법', '제47조'), ('지방세기본법', '제59조')]


@pytest.mark.parametrize('month', ['2026-02', '2026-03', '2026-12'])
def test_payroll_basis_names_match_official_law_names(month):
    env = payroll_withholding_tax({'월급여액': 3_500_000, '공제대상가족수': 1, '지급연월': month})
    assert [(b['법령'], b['조항']) for b in env['근거']] == PAYROLL_PAIRS


@pytest.mark.parametrize('month', ['2026-02', '2026-03', '2026-12'])
def test_payroll_basis_articles_are_pinned(month):
    env = payroll_withholding_tax({'월급여액': 3_500_000, '공제대상가족수': 1, '지급연월': month})
    assert [(b['법령'].replace(' ', ''), b['조항']) for b in env['근거']] == [(a.replace(' ', ''), b) for a, b in PAYROLL_PAIRS]


def test_payroll_two_dates_switch_table_version_and_keep_municipal_law_version():
    jan = payroll_withholding_tax({'월급여액': 3_519_000, '공제대상가족수': 4, '자녀수': 2, '징수비율': 120, '지급연월': '2026-02'})
    mar = payroll_withholding_tax({'월급여액': 3_519_000, '공제대상가족수': 4, '자녀수': 2, '징수비율': 120, '지급연월': '2026-03'})
    assert jan['결과']['단계별 값']['적용한 판 번호'] == '2026-01' and mar['결과']['단계별 값']['적용한 판 번호'] == '2026-03'
    assert jan['근거'][0]['시행본'] == '2026-01-01' and mar['근거'][0]['시행본'] == '2026-02-27'
    assert jan['기준일']['사실기준일'] == '2026-02-01' and mar['기준일']['사실기준일'] == '2026-03-01'
    assert jan['근거'][2]['시행본'] == mar['근거'][2]['시행본']      # 지방세법 제103조의13은 같은 시행본


# ---------------- 보험 ----------------
ARTICLES_2026 = {
    ('국민연금법', '제88조'), ('국민연금법', '제117조'), ('국민연금법 시행령', '제5조'),
    ('국민건강보험법', '제69조'), ('국민건강보험법', '제73조'), ('국민건강보험법', '제76조'), ('국민건강보험법', '제107조'),
    ('국민건강보험법 시행령', '제32조'), ('국민건강보험법 시행령', '제44조'),
    ('노인장기요양보험법', '제9조'), ('노인장기요양보험법', '제11조'), ('노인장기요양보험법', '제64조'), ('노인장기요양보험법 시행령', '제4조'),
    ('고용보험 및 산업재해보상보험의 보험료징수 등에 관한 법률', '제13조'), ('고용보험 및 산업재해보상보험의 보험료징수 등에 관한 법률', '제16조'),
    ('고용보험 및 산업재해보상보험의 보험료징수 등에 관한 법률', '제16조의3'),
    ('고용보험 및 산업재해보상보험의 보험료징수 등에 관한 법률 시행령', '제12조'), ('고용보험 및 산업재해보상보험의 보험료징수 등에 관한 법률 시행령', '제19조'),
    ('국고금 관리법', '제47조'),
}


def statutes(env):
    return {(b['법령'], b['조항']): b for b in env['근거'] if b['종류'] == '조문'}


@pytest.mark.parametrize('month', [f'2026-{m:02}' for m in range(1, 13)])
def test_insurance_articles_all_months_and_no_future_versions(month):
    env = employee_insurance_estimate(inputs(month=month))
    st = statutes(env)
    # 2026-01만 건강 고시 제2·3조를 조문 근거로 추가 수록한다(다른 달은 '안내' 근거로만 표시)
    extra = {('월별 건강보험료액의 상한과 하한에 관한 고시', '제2조'), ('월별 건강보험료액의 상한과 하한에 관한 고시', '제3조')} if month == '2026-01' else set()
    assert set(st) == ARTICLES_2026 | extra
    end_of_month = date(int(month[:4]) + (month == '2026-12'), 1 if month == '2026-12' else int(month[5:]) + 1, 1)
    for key, b in st.items():
        assert b['시행본'] is not None and D(b['시행본']) < end_of_month, key       # 해당 월보다 늦은 시행본을 근거로 쓰지 않는다
        assert b['원문확인일'] == '2026-12-03' and b['링크']
    assert env['기준일']['사실기준일'] == month + '-01'
    assert env['기준일']['법령시행본'] == max(b['시행본'] for b in st.values())


@pytest.mark.parametrize('month,law,article,version', [
    ('2026-07', '국민연금법', '제88조', '2026-06-17'), ('2026-11', '국민연금법', '제88조', '2026-10-20'),
    ('2026-03', '국민건강보험법 시행령', '제44조', '2026-02-19'), ('2026-10', '국민건강보험법 시행령', '제44조', '2026-10-01'),
    ('2026-11', '국민건강보험법 시행령', '제44조', '2026-10-01'),
    ('2026-10', '노인장기요양보험법', '제9조', '2026-05-26'), ('2026-11', '노인장기요양보험법', '제9조', '2026-11-27'),
    ('2026-11', '노인장기요양보험법 시행령', '제4조', '2026-05-12'),
    ('2026-11', '고용보험 및 산업재해보상보험의 보험료징수 등에 관한 법률 시행령', '제12조', '2025-12-23'),
    ('2026-11', '국고금 관리법', '제47조', '2026-01-02'),
])
def test_insurance_article_versions_follow_law_article_as_of(month, law, article, version):
    assert statutes(employee_insurance_estimate(inputs(month=month)))[(law, article)]['시행본'] == version


@pytest.mark.parametrize('before,after', [('2026-06', '2026-07'), ('2026-10', '2026-11')])
def test_two_dates_change_the_basis_set(before, after):
    def notices(month):
        return {(b['법령'], b['조항']): b['시행본'] for b in employee_insurance_estimate(inputs(month=month))['근거'] if b['종류'] == '안내'}
    a, b = notices(before), notices(after)
    if before == '2026-06':
        assert ('국민연금 기준소득월액 하한액과 상한액', '보건복지부고시 제2025-24호') in a and a[('국민연금 기준소득월액 하한액과 상한액', '보건복지부고시 제2025-24호')] == '2025-07-01'
        assert ('국민연금 기준소득월액 하한액과 상한액', '보건복지부고시 제2026-31호') in b and b[('국민연금 기준소득월액 하한액과 상한액', '보건복지부고시 제2026-31호')] == '2026-07-01'
        assert ('국민연금 기준소득월액 하한액과 상한액', '보건복지부고시 제2025-24호') not in b
    else:
        assert statutes(employee_insurance_estimate(inputs(month=before)))[('노인장기요양보험법', '제9조')]['시행본'] == '2026-05-26'
        assert statutes(employee_insurance_estimate(inputs(month=after)))[('노인장기요양보험법', '제9조')]['시행본'] == '2026-11-27'
        assert ('노인장기요양보험법', '법률 제21690호 부칙 제3조') in b and b[('노인장기요양보험법', '법률 제21690호 부칙 제3조')] == '2026-11-27'


def test_2027_rules_basis_are_announcements_not_verified_versions():
    env = employee_insurance_rules({'보험월': '2027-01'})
    assert env['기준일']['사실기준일'] == '2027-01-01' and env['결과']['계산지원'] is False
    ann = {b['조항'] for b in env['근거'] if b['법령'] == '보건복지부'}
    assert ann == {'2027 건강보험료율 결정 발표(2026-09-08)', '2027 장기요양보험료율 결정 발표(2026-10-30)'}
    assert any('인증하지 않음' in s for s in env['미확인'])
