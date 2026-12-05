"""독립 검증 보고서(v0.4-independent) F01~F14와 추가 표시 결함의 재현 사례를 회귀 시험으로 고정한다.

재현 입력은 보고서의 `args` 그대로이며 tests/fixtures/gift-independent/args.json에 있다.
세 원칙: (1) 규칙은 증여일 시점 시행본으로만 적용하고 없으면 미확인, (2) 미확인 값을 Upstage 기본값으로 채우지 않는다,
(3) 기한은 국기법5 휴일 연장을 모든 세법 기한에 같은 함수로 적용한다.
"""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import re

import pytest
from pydantic import ValidationError

from tax_brain_mcp.gift import deadlines as dl
from tax_brain_mcp.gift.service import deadlines_result, intake_result, review_result

ARGS = json.loads((Path(__file__).parent / 'fixtures/gift-independent/args.json').read_text(encoding='utf-8'))
TODAY = '2026-12-05'


def args(key):
    a = deepcopy(ARGS[key]['args'])
    ret = a.get('gift', {}).get('반환')
    if ret and '결정_전' in ret:  # 보고서 당시 필드: False는 '반환 전 결정을 받았음'이었다
        ret['반환전_결정받음'] = not ret.pop('결정_전')
    return a


def run(key, **patch):
    a = args(key)
    gift = a['gift']
    for k, v in patch.items():
        gift[k] = {**gift.get(k, {}), **v} if isinstance(v, dict) and isinstance(gift.get(k), dict) else v
    return review_result(gift, a.get('today'), a.get('external_calcs'))


def path(r, rule):
    return next(p for p in r['결과']['경로'] if p['규칙'] == rule)


def drafts(r, name):
    return [t for t in r['결과']['외부도구'] if t['도구'].endswith(name)]


def schedule(r):
    return {x['id']: x for x in r['결과']['일정']}


def invariant(r):
    """호출가능=true인 초안에는 빈 칸·차단사유가 없고, 빈 칸이 있으면 호출가능=false다."""
    for t in r['결과']['외부도구']:
        assert t['호출가능'] is (not t['채우지못한필드'] and not t['차단사유'] and t['호출가능'] is True) or t['호출가능'] is False
        if t['채우지못한필드'] or t['차단사유']:
            assert t['호출가능'] is False


# F01 ------------------------------------------------------------------------------

def test_f01_2016_gift_does_not_get_2024_marriage_deduction_or_current_credit_rate():
    r = run('X12')
    assert path(r, 'G09')['상태'] == '해당없음' and '2024-01-01 신설' in path(r, 'G09')['이유']
    assert path(r, 'G09')['근거'] == [['상속세 및 증여세법', '제53조의2', '부존재@20231231']]
    assert '신고세액공제 10%' in path(r, 'G12')['이유'] and '3%' not in path(r, 'G12')['이유']
    tax = drafts(r, 'gift_tax')[0]
    assert 'marriage_birth' not in tax['입력초안'] and 'marriage_birth' not in tax['채우지못한필드']
    cited = {(b['조항'], b['시행본']) for b in r['근거'] if b['법령'] == '상속세 및 증여세법' and b['조항'].startswith('제69조')}
    assert ('제69조 제2항', '2016-09-01') in cited  # 증여일 시점 시행본 인용


@pytest.mark.parametrize('day,rate', [('2016-12-31', 10), ('2017-01-01', 7), ('2017-12-31', 7), ('2018-01-01', 3), ('2026-12-05', 3)])
def test_f01_report_credit_rate_follows_gift_date(day, rate):
    r = review_result({'증여일': day, '증여자': {'관계': '배우자'}, '재산': [{'종류': '현금', '가액': 1}], '과거증여': []}, TODAY)
    assert f'신고세액공제 {rate}%' in path(r, 'G12')['이유']
    shown = [b for b in r['근거'] if b['조항'] == '제69조 제2항'][0]
    assert f'100분의 {rate}' in shown['인용문'] or rate == 3


def test_f01_before_2016_09_01_everything_is_unconfirmed():
    r = review_result({'증여일': '2016-03-01', '증여자': {'관계': '직계존속', '세부관계': '부'}, '수증자': {'생년월일': '1990-01-01'},
                       '재산': [{'종류': '현금', '가액': 1}], '거래형태': '무상', '과거증여': []}, TODAY)
    for p in r['결과']['경로']:
        if p['규칙'] != 'G13':
            assert p['상태'] == '판단필요' and p.get('미확인') is True, p['규칙']
    assert all(t['호출가능'] is False for t in r['결과']['외부도구'])
    assert any('G12' in x for x in r['미확인'])


@pytest.mark.parametrize('rule,day,patch', [
    ('G08', '2019-12-31', {'거래형태': '명의신탁', '재산': [{'종류': '상장주식', '명의': '타인', '가액': 1}], '명의신탁': {'등기일': '2019-12-31'}}),
    ('G11', '2020-01-01', {'재산': [{'종류': '아파트', '가액': 1}], '반환': {'반환일': '2020-02-01'}})])
def test_f01_rule_specific_start_dates(rule, day, patch):
    gift = {'증여일': day, '증여자': {'관계': '직계존속', '세부관계': '부'}, '수증자': {'생년월일': '1990-01-01'},
            '재산': [{'종류': '현금', '가액': 1}], '거래형태': '무상', '과거증여': [], **patch}
    r = review_result(gift, TODAY)
    assert path(r, rule)['상태'] == '판단필요' and path(r, rule).get('미확인') is True


def test_f01_deadlines_before_rule_start_have_no_dates():
    r = deadlines_result({'증여일': '2019-06-01'}, TODAY)
    items = {x['id']: x for x in r['결과']['일정']}
    assert items['D2']['날짜'] is None and items['D3']['날짜'] is None and items['D3']['상태'] == '미확인'
    assert 'D4' not in items
    # 보유한 공휴일 규정 시행본(2023-05-04) 이전 법정 말일은 휴일 연장 후 날짜를 확정하지 않는다(상속 기한과 같은 처리).
    assert items['D1']['날짜'] is None and items['D1']['상태'] == '확인필요' and items['D1']['법정_말일'] == '2019-09-30'
    assert items['D1']['날짜확정'] is False and '시행본(2023-05-04~) 이전' in items['D1']['비고']
    early = deadlines_result({'증여일': '2016-03-01'}, TODAY)['결과']['일정']
    assert early[0]['날짜'] is None and early[0]['상태'] == '미확인'


def test_f01_aggregate_exemption_list_is_only_known_from_2022():
    base = {'거래형태': '취득자금', '자금출처': {'취득_또는_상환액': 1_000_000_000, '입증액': 1}, '과거증여': [
        {'증여일': '2020-01-01', '증여자': '부', '가액': 50_000_000, '공제구분': '직계존속', '공제액': 50_000_000}]}
    old = review_result({'증여일': '2021-06-01', '증여자': {'관계': '직계존속', '세부관계': '부'}, '재산': [{'종류': '현금', '가액': 1}], **base}, TODAY)
    new = review_result({'증여일': '2022-06-01', '증여자': {'관계': '직계존속', '세부관계': '부'}, '재산': [{'종류': '현금', '가액': 1}], **base}, TODAY)
    assert path(old, 'G02')['상태'] == '판단필요' and path(new, 'G02')['상태'] == '해당없음'


# F02 ------------------------------------------------------------------------------

@pytest.mark.parametrize('key', ['X03', 'X16'])
def test_f02_marriage_deduction_is_not_applied_to_excluded_assets(key):
    r = run(key)
    g09 = path(r, 'G09')
    assert g09['상태'] == '해당없음' and '법53조의2④' in g09['이유'] and '잔여한도_입력기준' not in g09
    assert not any('marriage_birth' in t['입력초안'] for t in r['결과']['외부도구'])
    assert not any(q['id'] == 'Q-혼인출산-02' for q in r['결과']['질문'])


def test_f02_question_text_matches_the_statute():
    r = run('X12', 거래형태='무상')
    r = review_result({**args('X12')['gift'], '증여일': '2026-12-05', '수증자': {'혼인신고일': '2026-06-01', '거주자': True, '생년월일': '1990-01-01'}}, TODAY)
    text = next(q['질문'] for q in r['결과']['질문'] if q['id'] == 'Q-혼인출산-02')
    assert '공익법인' not in text and '법4①4·5호' in text and '법4②' in text


# F03 ------------------------------------------------------------------------------

def test_f03_known_kin_values_are_passed_even_when_out_of_range():
    r = run('E23b')
    assert path(r, 'G03a')['상태'] == '해당없음'
    tax = drafts(r, 'gift_tax')[0]
    assert tax['입력초안']['kin_type'] == '혈족' and tax['입력초안']['kin_degree'] == 5
    inside = run('E23a')
    assert drafts(inside, 'gift_tax')[0]['입력초안']['kin_degree'] == 5


# F04 ------------------------------------------------------------------------------

def test_f04_d4_uses_first_marriage_deduction_gift_date():
    a = args('X02')
    r = deadlines_result(a['gift'], a['today'])
    d4 = schedule(r)['D4']
    assert d4['날짜'] == '2027-04-30'
    assert '2025-01-05' in d4['비고'] and '혼인출산' in d4['비고']
    # 구분이 '혼인'으로 확정되면 확인 문구가 사라지고, '출산'만 있으면 혼인 전 공제가 아니므로 이번 증여가 기준이다.
    a['gift']['과거증여'][0]['공제구분'] = '혼인'
    assert '확인 필요' not in schedule(deadlines_result(a['gift'], a['today']))['D4']['비고']
    a['gift']['과거증여'][0]['공제구분'] = '출산'
    assert schedule(deadlines_result(a['gift'], a['today']))['D4']['날짜'] == '2029-04-02'
    assert schedule(review_result(args('X02')['gift'], TODAY))['D4']['날짜'] == '2027-04-30'


# F05 ------------------------------------------------------------------------------

def test_f05_all_tax_deadlines_use_the_same_holiday_function():
    r = run('X01')
    assert schedule(r)['D6']['날짜'] == '2026-06-01' and '휴일' in schedule(r)['D6']['비고']
    assert any(c[0] == '국세기본법' for c in schedule(r)['D6']['근거'])
    # 신고 기한(D1·D4·D6)은 모두 같은 roll_tax(국기법5①)를 거친다: 어느 날짜도 토·일·공휴일이 아니다.
    wide = deadlines_result({'증여일': '2026-02-10', '수증자': {'혼인무효판결확정일': '2026-02-05'}, '반환': {'사유발생일': '2026-02-05'},
                             '재산': [{'종류': '아파트'}]}, TODAY)
    for x in wide['결과']['일정']:
        if x['id'] in ('D1', 'D4', 'D6'):
            assert dl.roll_tax(date.fromisoformat(x['날짜'])).date == date.fromisoformat(x['날짜']), x
    # 반환 기한(D5)은 휴일 연장 적용이 미확인이라 법정 말일을 날짜로, 연장 시 날짜를 따로 낸다.
    d5 = {x['id']: x for x in wide['결과']['일정']}['D5']
    assert d5['날짜'] == '2026-05-31' and d5['휴일연장_시_날짜'] == '2026-06-01' and d5['날짜확정'] is False
    assert dl.roll_tax(date(2026, 5, 31)).date == date(2026, 6, 1)


# F06 ------------------------------------------------------------------------------

def test_f06_unknown_priors_are_not_filled_with_zero():
    r = run('X05')
    tax = drafts(r, 'gift_tax')[0]
    assert tax['호출가능'] is False
    assert 'marriage_birth_used' in tax['채우지못한필드'] and 'prior_gifts_same_donor' in tax['채우지못한필드']
    assert 'prior_deduction_used' in tax['채우지못한필드'] and 'marriage_birth_used' not in tax['입력초안']
    assert path(r, 'G09')['입력_사용액'] == '미확인' and path(r, 'G09')['잔여한도_입력기준'] == '미확인'
    assert any('과거증여 미확인' in x for x in tax['차단사유'])
    assert any(q['id'] == 'Q-합산-01' for q in r['결과']['질문'])


@pytest.mark.parametrize('key', ['E02', 'E06'])
def test_f06_boundary_cases_are_not_confirmed(key):
    r = run(key)
    tax = drafts(r, 'gift_tax')[0]
    assert tax['호출가능'] is False and tax['차단사유']
    if key == 'E02':
        assert 'prior_gifts_same_donor' in tax['채우지못한필드']
    else:
        assert 'marriage_birth' in tax['채우지못한필드'] and 'marriage_birth' not in tax['입력초안']


def test_f06_every_callable_draft_is_complete():
    r = run('E04')
    invariant(r)
    ok = review_result({'증여일': '2026-12-05', '증여자': {'관계': '직계존속', '세부관계': '부'}, '수증자': {'거주자': True, '생년월일': '1990-01-01', '혼인출산_사실없음': True},
                        '재산': [{'종류': '현금', '가액': 50_000_000}], '거래형태': '무상', '과거증여': [], '신고여부': '기한내신고'}, TODAY)
    tax = drafts(ok, 'gift_tax')[0]
    assert tax['호출가능'] is True and tax['채우지못한필드'] == [] and tax['차단사유'] == []
    assert tax['입력초안'] == {'gift_date': '2026-12-05', 'relation': '직계존속', 'gift_value': 50_000_000, 'recipient_minor': False,
                           'prior_deduction_used': 0, 'filed': True}


# F07 ------------------------------------------------------------------------------

def test_f07_valuation_is_split_per_asset():
    r = run('X18')
    vals = drafts(r, 'inheritance_gift_valuation')
    assert [v['재산번호'] for v in vals] == [1, 2]
    assert [v['입력초안']['supplementary_value'] for v in vals] == [100_000_000, 200_000_000]
    assert all(v['호출가능'] is True for v in vals)
    tax = drafts(r, 'gift_tax')[0]
    assert 'gift_value' in tax['채우지못한필드'] and 'gift_value' not in tax['입력초안']


def test_f07_debts_need_an_owning_asset_when_several_assets():
    assets = [{'종류': '아파트', '가액_자료': '기준시가', '가액': 100_000_000}, {'종류': '토지', '가액_자료': '기준시가', '가액': 200_000_000}]
    r = run('X18', 재산=assets, 인수채무=[{'종류': '금융기관', '증빙': '있음', '금액': 50_000_000}])
    vals = drafts(r, 'inheritance_gift_valuation')
    assert all(v['호출가능'] is False and 'secured_debt' in v['채우지못한필드'] for v in vals)
    ok = run('X18', 재산=assets, 인수채무=[{'종류': '금융기관', '증빙': '있음', '금액': 50_000_000, '채권최고액': 60_000_000, '재산번호': 2}])
    first, second = drafts(ok, 'inheritance_gift_valuation')
    assert 'secured_debt' not in first['입력초안'] and second['입력초안']['secured_debt'] == [{'채권최고액': 60_000_000, '채무액': 50_000_000}]
    with pytest.raises(ValidationError):
        run('X18', 재산=assets, 인수채무=[{'종류': '금융기관', '재산번호': 3}])


# F08 ------------------------------------------------------------------------------

def test_f08_unmarried_step_parent_is_not_sent_as_lineal():
    r = run('X10')
    assert path(r, 'G03')['상태'] == '판단필요'
    tax = drafts(r, 'gift_tax')[0]
    assert 'relation' in tax['채우지못한필드'] and 'relation' not in tax['입력초안'] and tax['호출가능'] is False
    married = run('X10', 증여자={'수증자_부모와의_혼인': '혼인중'})
    assert drafts(married, 'gift_tax')[0]['입력초안']['relation'] == '직계존속'


# F09 ------------------------------------------------------------------------------

def test_f09_edge_gifts_do_not_confirm_aggregate_or_deduction_values():
    r = run('X13')
    tax = drafts(r, 'gift_tax')[0]
    for field in ('prior_gifts_same_donor', 'prior_deduction_used'):
        assert field in tax['채우지못한필드'] and field not in tax['입력초안']
    assert tax['호출가능'] is False and any('정확히 10년 전' in x for x in tax['차단사유'])
    assert r['결과']['공제그룹'][0]['10년_기사용'] == '미확인'
    assert any(q['id'] == 'Q-경계-01' for q in r['결과']['질문'])


# F10 ------------------------------------------------------------------------------

def test_f10_second_return_rule_applies_even_after_a_decision():
    a = args('X09')
    gift = a['gift']
    gift['반환'] = {'반환일': '2027-04-01', '반환전_결정받음': True}
    r = review_result(gift, a['today'])
    g11 = path(r, 'G11')
    assert g11['상태'] == '해당' and '반환·재증여에는 증여세를 부과하지 않음' in g11['이유'] and '별개로 적용' in g11['이유']
    inside = deepcopy(gift)
    inside['반환'] = {'반환일': '2027-03-31', '반환전_결정받음': True}
    after_decision = path(review_result(inside, a['today']), 'G11')
    assert after_decision['상태'] == '해당없음' and '첫째 규정' in after_decision['이유']
    unknown = deepcopy(gift)
    unknown['반환'] = {'반환일': '2027-03-31'}
    assert path(review_result(unknown, a['today']), 'G11')['상태'] == '해당가능'


# F11 ------------------------------------------------------------------------------

@pytest.mark.parametrize('key', ['X04', 'X15'])
def test_f11_negative_amounts_are_rejected(key):
    with pytest.raises(ValueError, match='0 이상'):
        run(key)


@pytest.mark.parametrize('patch', [
    {'재산': [{'종류': '현금', '가액': -1}]}, {'시가': -1}, {'대가': {'지급액': -1}},
    {'과거증여': [{'증여일': '2020-01-01', '증여자': '부', '가액': -1}]},
    {'과거증여': [{'증여일': '2020-01-01', '증여자': '부', '공제액': -1}]},
    {'자금출처': {'취득_또는_상환액': -1}}])
def test_f11_all_money_fields_reject_negatives(patch):
    with pytest.raises(ValueError):
        run('X12', **patch)


# F12 ------------------------------------------------------------------------------

def test_f12_callable_flag_matches_missing_fields():
    for key in ('E23a', 'E23b', 'E27', 'X09', 'X13', 'X18', 'X05', 'X10', 'E02', 'E06', 'X14', 'X06', 'X12'):
        invariant(run(key))


def test_f12_kinship_and_incomplete_valuation_are_not_callable():
    r = run('E23b')
    kin = drafts(r, 'kinship_check')[0]
    assert kin['호출가능'] is False and set(kin['채우지못한필드']) == {'a', 'b', 'family'}
    val = drafts(run('E27'), 'inheritance_gift_valuation')[0]
    assert val['호출가능'] is False and 'supplementary_value' in val['채우지못한필드']
    assert all(t['호출가능'] is False for t in run('E23b')['결과']['외부도구'] if t['도구'] in ('(없음)', '(별도 도구)'))


# F13 ------------------------------------------------------------------------------

def test_f13_cash_is_not_an_object_of_nominee_deemed_gift():
    r = run('X14')
    assert path(r, 'G08')['상태'] == '해당없음' and '등기등이 필요한 재산이 아니라' in path(r, 'G08')['이유']
    assert not drafts(r, 'nominee_gift_tax')
    other = run('X14', 재산=[{'종류': '기타', '명의': '타인', '가액': 1}])
    assert path(other, 'G08')['상태'] == '판단필요' and any(q['id'] == 'Q-명의-02' for q in other['결과']['질문'])
    stock = run('X06')
    assert path(stock, 'G08')['상태'] == '해당가능'


@pytest.mark.parametrize('nominee,message', [
    ({'등기일': '2026-12-04'}, '증여일(의제일)과 같아야'),
    ({'등기일': '2026-12-05', '명의개서해태': True, '소유권취득일': '2024-05-01'}, '함께 입력할 수 없'),
    ({'명의개서해태': True}, '소유권취득일이 필요'),
    ({'소유권취득일': '2024-05-01'}, '명의개서해태일 때만'),
    ({'명의개서해태': True, '소유권취득일': '2024-05-01'}, '증여일과 달라요')])
def test_f13_contradictory_nominee_facts_are_rejected(nominee, message):
    gift = args('X06')['gift']
    gift['명의신탁'] = nominee
    with pytest.raises(ValueError, match=re.escape(message)):
        review_result(gift, TODAY)


def test_f13_consistent_default_nominee_facts_are_accepted():
    gift = args('X06')['gift']
    gift['증여일'], gift['명의신탁'] = '2026-01-01', {'명의개서해태': True, '소유권취득일': '2024-05-01'}
    assert path(review_result(gift, TODAY), 'G08')['의제일_후보'] == '2026-01-01'


# F14 ------------------------------------------------------------------------------

def test_f14_external_comparison_is_per_tool():
    r = run('X19')
    rows = r['결과']['외부계산_대조']
    assert not any(row.get('항목') in ('gift_date', 'relation') for row in rows)
    gift = {**args('X06')['gift'], '재산': [{'종류': '상장주식', '명의': '타인', '가액': 100_000_000}]}
    external = [{'도구': 'korean-tax-calc.nominee_gift_tax', '도구버전': '0.77.0', '입력': {'asset_value': 100_000_000, 'deemed_gift_date': '2026-12-04'}}]
    rows = review_result(gift, TODAY, external)['결과']['외부계산_대조']
    by = {row['항목']: row for row in rows}
    assert by['deemed_gift_date']['판정'] == '불일치' and by['asset_value']['판정'] == '일치' and all(row['도구'] == 'nominee_gift_tax' for row in rows)
    valuation = [{'도구': 'korean-tax-calc.inheritance_gift_valuation', '입력': {'kind': '상속', 'valuation_date': '2026-12-05'}}]
    rows = review_result(args('X18')['gift'], TODAY, valuation)['결과']['외부계산_대조']
    assert {row['항목']: row['판정'] for row in rows} == {'kind': '불일치', 'valuation_date': '일치'}
    unknown = review_result(args('X18')['gift'], TODAY, [{'도구': 'korean-tax-calc.income_tax', '입력': {}}])['결과']['외부계산_대조']
    assert unknown[0]['판정'] == '대조 미지원 도구'


# 추가 표시 결함 --------------------------------------------------------------------

def test_review_also_notes_missing_holiday_tables():
    r = review_result({'증여일': '2026-12-05', '증여자': {'관계': '직계존속', '세부관계': '부'}, '수증자': {'생년월일': '1990-01-01'},
                       '재산': [{'종류': '현금', '가액': 1}], '과거증여': []}, TODAY)
    assert schedule(r)['D4']['날짜'] == '2029-04-02'
    assert any('2029년 공휴일 표' in x and '가장 이른 가능 날짜' in x for x in r['미확인'])
    assert any('2029년 공휴일 표' in x for x in deadlines_result({'증여일': '2026-12-05'}, TODAY)['미확인'])


def test_wording_does_not_claim_no_deduction_amounts_at_all():
    r = run('E04')
    assert any('실제 공제액' in x or '공제 적용 결과' in x for x in r['미반영'])
    assert not any(x == '증여세액·과세표준·공제액·평가액 계산(Upstage korean-tax-calc 도구로 계산)' for x in r['미반영'])


def test_reported_cases_still_validate_or_error_cleanly():
    # 보고서의 모든 재현 입력은 응답 봉투가 만들어지거나(정상) 입력 검증 오류(ValueError)로 끝난다.
    for key, item in ARGS.items():
        if not re.match(r'^[XE]\d', key):
            continue
        a = args(key)
        if item['tool'] == 'gift_case_deadlines':
            deadlines_result(a['gift'], a.get('today'))
            continue
        gift = a['gift']
        try:
            review_result(gift, a.get('today'), a.get('external_calcs'))
        except ValueError:
            assert key in ('X04', 'X15')
