"""재검증 보고서(v0.4-reverify) R01·R03~R08의 재현 사례를 회귀 시험으로 고정한다. 입력은 tests/fixtures/gift-independent/reverify-args.json.

R02(공휴일 달력)는 개발 PR #9 병합 뒤 그 달력으로 바꾸고 달력 전후 차이 사례를 시험으로 넣는다. 여기서는 다루지 않는다.
"""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from tax_brain_mcp.gift.evidence import CALC_UNSUPPORTED_2027
from tax_brain_mcp.gift.service import deadlines_result, review_result

ARGS = json.loads((Path(__file__).parent / 'fixtures/gift-independent/reverify-args.json').read_text(encoding='utf-8'))
TODAY = '2026-12-05'


def gift(key, **patch):
    g = deepcopy(ARGS[key]['args']['gift'])
    for k, v in patch.items():
        g[k] = {**g.get(k, {}), **v} if isinstance(v, dict) and isinstance(g.get(k), dict) else v
    return g


def run(key, **patch):
    return review_result(gift(key, **patch), TODAY)


def drafts(r, name):
    return [t for t in r['결과']['외부도구'] if t['도구'].endswith(name)]


def path(r, rule):
    return next(p for p in r['결과']['경로'] if p['규칙'] == rule)


COMPLETE = {'신고여부': '기한내신고', '수증자': {'거주자': True, '혼인출산_사실없음': True}}


def complete(key, **patch):
    return run(key, **{**COMPLETE, **patch})


def assert_blocked(draft, field=None, reason=None):
    assert draft['호출가능'] is False
    if field:
        assert field in draft['채우지못한필드'] or any(field in x for x in draft['채우지못한필드']), draft['채우지못한필드']
    if reason:
        assert any(reason in x for x in draft['차단사유']), draft['차단사유']


# R01 ------------------------------------------------------------------------------

def test_r01_unknown_residency_is_not_sent_as_a_resident_calculation():
    r = run('N01', 신고여부='기한내신고')
    assert_blocked(drafts(r, 'gift_tax')[0], reason='거주자 여부 미확인')
    assert any(q['id'] == 'Q-거주자-01' for q in r['결과']['질문'])


def test_r01_unknown_parent_survival_does_not_confirm_generation_skip():
    r = complete('N03')
    assert path(r, 'G10')['상태'] == '판단필요'
    tax = drafts(r, 'gift_tax')[0]
    assert 'generation_skip' in tax['채우지못한필드'] and 'generation_skip' not in tax['입력초안']
    assert tax['호출가능'] is False
    alive = complete('N03', 증여자={'수증자의_부모_생존': True})
    assert drafts(alive, 'gift_tax')[0]['입력초안']['generation_skip'] is True


def test_r01_burden_gift_without_debts_is_blocked():
    r = complete('N04')
    assert path(r, 'G04')['상태'] == '판단필요'
    assert_blocked(drafts(r, 'gift_tax')[0], reason='G04 판단필요')
    assert any(q['id'] == 'Q-부담-01' for q in r['결과']['질문'])


def test_r01_unknown_deduction_kind_is_not_assumed_general_deduction():
    r = complete('N10', 수증자={'혼인출산_사실없음': False})
    tax = drafts(r, 'gift_tax')[0]
    assert r['결과']['공제그룹'][0]['10년_기사용'] == '미확인'
    assert 'prior_deduction_used' in tax['채우지못한필드'] and 'marriage_birth_used' in tax['채우지못한필드']
    assert 'prior_deduction_used' not in tax['입력초안'] and 'marriage_birth_used' not in tax['입력초안'] and tax['호출가능'] is False
    zero = complete('N10', 과거증여=[{'증여일': '2025-01-01', '증여자': '부', '가액': 5_000_000, '공제구분': '미확인', '공제액': 0}])
    assert zero['결과']['공제그룹'][0]['10년_기사용'] == 0


def test_r01_missing_marriage_birth_facts_are_not_treated_as_none():
    r = run('N02', 신고여부='기한내신고', 수증자={'거주자': True})
    assert path(r, 'G09')['상태'] == '판단필요'
    assert_blocked(drafts(r, 'gift_tax')[0], reason='G09 판단필요')
    assert any(q['id'] == 'Q-혼인출산-01' for q in r['결과']['질문'])
    confirmed = complete('N02')
    assert path(confirmed, 'G09')['상태'] == '해당없음' and drafts(confirmed, 'gift_tax')[0]['호출가능'] is True
    assert path(run('N02', 수증자={'거주자': True}, 증여일='2023-12-31'), 'G09')['상태'] == '해당없음'  # 신설 전은 사실 입력과 무관


@pytest.mark.parametrize('key,tool', [('N08', 'gift_tax'), ('N05', 'nominee_gift_tax')])
def test_r01_filing_status_is_not_defaulted(key, tool):
    patch = {'수증자': {'거주자': True, '혼인출산_사실없음': True}}
    if key == 'N05':
        patch['과거증여'] = []
    r = run(key, **patch)
    draft = drafts(r, tool)[0]
    assert 'filed' in draft['채우지못한필드'] and 'filed' not in draft['입력초안'] and draft['호출가능'] is False
    assert any(q['id'] == 'Q-신고-01' for q in r['결과']['질문'])
    on_time = drafts(run(key, 신고여부='기한내신고', **patch), tool)[0]
    late = drafts(run(key, 신고여부='기한후신고·미신고', **patch), tool)[0]
    assert on_time['입력초안']['filed'] is True and late['입력초안']['filed'] is False
    if key == 'N05':
        assert on_time['호출가능'] is True


def test_r01_valuation_needs_rent_and_collateral_facts():
    r = complete('N06')
    val = drafts(r, 'inheritance_gift_valuation')[0]
    assert 'lease.연간임대료' in val['채우지못한필드'] and val['호출가능'] is False
    asset = [{'종류': '아파트', '가액_자료': '기준시가', '가액': 300_000_000, '연간임대료': 12_000_000}]
    ok = drafts(complete('N06', 재산=asset), 'inheritance_gift_valuation')[0]
    assert ok['입력초안']['lease'] == {'연간임대료': 12_000_000, '임대보증금': 100_000_000} and ok['호출가능'] is True
    assert 'secured_debt' not in ok['입력초안']  # 임대보증금은 lease에만


def test_r01_valuation_does_not_drop_debts_of_unknown_collateral():
    r = complete('N07')
    val = drafts(r, 'inheritance_gift_valuation')[0]
    assert val['호출가능'] is False and any('담보인지 미확인' in x for x in val['차단사유'])
    unsecured = complete('N07', 인수채무=[{'종류': '개인', '담보': '무담보'}])
    assert drafts(unsecured, 'inheritance_gift_valuation')[0]['호출가능'] is True
    secured = complete('N07', 인수채무=[{'종류': '개인', '담보': '담보', '금액': 50_000_000, '채권최고액': 60_000_000}])
    assert drafts(secured, 'inheritance_gift_valuation')[0]['입력초안']['secured_debt'] == [{'채권최고액': 60_000_000, '채무액': 50_000_000}]
    no_max = complete('N07', 인수채무=[{'종류': '금융기관', '금액': 50_000_000}])
    assert drafts(no_max, 'inheritance_gift_valuation')[0]['호출가능'] is False


# R03 ------------------------------------------------------------------------------

def test_r03_2027_valuation_draft_is_not_callable():
    r = complete('N19')
    val = drafts(r, 'inheritance_gift_valuation')[0]
    assert val['호출가능'] is False and CALC_UNSUPPORTED_2027 in val['차단사유'] and CALC_UNSUPPORTED_2027 in ' '.join(val['주의'])
    assert all(t['호출가능'] is False for t in r['결과']['외부도구'])


# R04 ------------------------------------------------------------------------------

@pytest.mark.parametrize('day,rate', [('2016-12-05', 10), ('2017-06-01', 7), ('2018-01-01', 3), ('2026-12-05', 3)])
def test_r04_deadline_tool_uses_the_same_credit_rate_as_review(day, rate):
    d1 = next(x for x in deadlines_result({'증여일': day}, TODAY)['결과']['일정'] if x['id'] == 'D1')
    assert f'신고세액공제 {rate}%' in d1['설명']
    review = review_result({'증여일': day, '증여자': {'관계': '배우자'}, '재산': [{'종류': '현금', '가액': 1}]}, TODAY)
    assert f'신고세액공제 {rate}%' in path(review, 'G12')['이유']
    assert f'신고세액공제 {rate}%' in next(x for x in review['결과']['일정'] if x['id'] == 'D1')['설명']


# R05 ------------------------------------------------------------------------------

def test_r05_low_price_exception_states_requirements_and_asks_the_right_questions():
    r = complete('N26')
    g05 = path(r, 'G05')
    assert '요건' in g05['제외'] and '제52조②' in g05['제외'] and '같은 조 ①이 적용되지 않는' in g05['제외'] and '2022-01-01·2026-01-01 개정' in g05['제외']
    ids = {q['id'] for q in r['결과']['질문']}
    assert {'Q-저가-01', 'Q-저가-02', 'Q-저가-03'} <= ids
    text = {q['id']: q['질문'] for q in r['결과']['질문']}
    assert '대금 청산일' in text['Q-저가-03'] and '정당한 사유' in text['Q-저가-03'] and '법인' in text['Q-저가-02']
    evidence = {e['id'] for e in r['결과']['증빙']}
    assert {'E-저가-04', 'E-저가-05'} <= evidence


# R06 ------------------------------------------------------------------------------

def test_r06_zero_deduction_record_is_not_the_first_marriage_deduction():
    r = deadlines_result(gift('N23'), TODAY)
    d4 = next(x for x in r['결과']['일정'] if x['id'] == 'D4')
    assert d4['날짜'] == '2029-04-02' and '과거 공제 증여일' not in d4['비고']
    real = gift('N23')
    real['과거증여'][0].update({'가액': 30_000_000, '공제액': 30_000_000})
    d4 = next(x for x in deadlines_result(real, TODAY)['결과']['일정'] if x['id'] == 'D4')
    assert d4['날짜'] == '2026-04-30' or d4['날짜'] < '2027-01-01'
    unknown = gift('N23')
    unknown['과거증여'][0]['공제액'] = '미확인'
    d4 = next(x for x in deadlines_result(unknown, TODAY)['결과']['일정'] if x['id'] == 'D4')
    assert '확인 필요' in d4['비고']


# R07 ------------------------------------------------------------------------------

def test_r07_birth_after_gift_is_rejected():
    with pytest.raises(ValueError, match='생년월일은 증여일 이후일 수 없습니다'):
        run('N09')
    assert run('N09', 수증자={'생년월일': '2026-12-05'}, 신고여부='기한내신고')  # 당일 출생은 모순이 아니다


# R08 ------------------------------------------------------------------------------

@pytest.mark.parametrize('day,version', [('2016-09-01', '2016-09-01'), ('2016-12-05', '2016-09-01'), ('2018-06-01', '2018-01-01'),
                                          ('2026-12-05', '2026-01-02'), ('2027-01-01', '2026-01-02')])
def test_r08_top_level_law_version_follows_gift_date(day, version):
    g = {'증여일': day, '증여자': {'관계': '배우자'}, '재산': [{'종류': '현금', '가액': 1}], '과거증여': []}
    assert review_result(g, TODAY)['기준일']['법령시행본'] == version


def test_r08_n26_top_level_version_and_scope_wording():
    r = complete('N26')
    assert r['기준일']['사실기준일'] == '2016-09-01' and r['기준일']['법령시행본'] == '2016-09-01'
    assert '2016-09-01 이후 증여만' in r['적용범위']
