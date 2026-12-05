"""증여 기한은 상속 기한과 같은 세법 기한용 달력(PR #9: 공휴일 규정 시행본 데이터)을 쓴다. 재검증 보고서의 달력 전후 차이 사례를 고정한다.

옛 달력(PR #9 전)은 2026-07-17(제헌절)·2027-05-03(노동절 대체)·2027-07-19(제헌절 대체)를 평일로 보았다.
"""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path

import pytest

from tax_brain_mcp.gift import deadlines as dl
from tax_brain_mcp.gift.service import deadlines_result, review_result

ARGS = json.loads((Path(__file__).parent / 'fixtures/gift-independent/reverify-args.json').read_text(encoding='utf-8'))
TODAY = '2026-12-05'


def schedule(r):
    return {x['id']: x for x in r['결과']['일정']}


@pytest.mark.parametrize('legal,expected', [
    (date(2026, 7, 17), date(2026, 7, 20)),   # 제헌절: 2026-05-11 시행본부터 공휴일 → 금요일이라도 월요일로
    (date(2027, 5, 3), date(2027, 5, 4)),     # 5/1(토) 노동절의 대체공휴일
    (date(2027, 7, 19), date(2027, 7, 20)),   # 7/17(토) 제헌절의 대체공휴일
    (date(2026, 5, 31), date(2026, 6, 1))])
def test_calendar_before_after_cases_use_pr9_calendar(legal, expected):
    assert dl.roll_tax(legal).date == expected
    assert dl.roll_tax(legal).confirmed is True


def test_n25_d3_is_unconfirmed_return_period_with_both_dates():
    g = deepcopy(ARGS['N25']['args']['gift'])
    r = deadlines_result(g, TODAY)
    d1, d3 = schedule(r)['D1'], schedule(r)['D3']
    assert g['증여일'] == '2026-10-05' and d1['날짜'] == '2027-02-01'  # 신고기한: 법정 말일 1/31(일) → 2/1
    # 반환 기한 D3: D1 + 3개월 = 5/1(토 노동절). 연장 시 5/3 대체공휴일 → 5/4(옛 달력은 5/3). 반환 기간에 국기법5를 적용할 수 있는지는 미확인.
    assert d3['날짜'] == '2027-05-01' and d3['법정_말일'] == '2027-05-01' and d3['휴일연장_시_날짜'] == '2027-05-04' and d3['날짜확정'] is False
    assert '법적 미확인' in d3['비고'] and any(m.startswith('D3:') and '법적 미확인' in m for m in r['미확인'])
    review = review_result(g, TODAY)
    assert schedule(review)['D3']['휴일연장_시_날짜'] == '2027-05-04'


def test_per_deadline_basis_lives_inside_result_with_seven_top_level_keys():
    r = deadlines_result(deepcopy(ARGS['N25']['args']['gift']), TODAY)
    assert set(r) == {'결과', '근거', '기준일', '미확인', '미반영', '적용범위', '안내'}
    d1 = schedule(r)['D1']
    assert all(len(c) == 3 for c in d1['근거'])  # 근거 배열은 [법령, 조, 항] 세 값
    rows = {(x['법령'], x['조항']): x for x in d1['기한별_근거']}
    assert rows[('국세기본법', '제5조 제1항')]['적용말일'] == '2027-01-31' and rows[('국세기본법', '제5조 제1항')]['시행본'] == '2026-10-02'
    assert rows[('공휴일에 관한 법률', '제2조')]['시행본'] == '2026-05-11'
    top = {(x['법령'], x['조항'], x['적용말일']): x for x in r['결과']['기한별_근거']}
    assert all(k in top for k in ((x['법령'], x['조항'], x['적용말일']) for x in d1['기한별_근거']))
    assert all(x['시행본'] and x['원문확인일'] and x['적용말일'] for x in top.values())
    assert not any('공휴일에 관한 법률' in m and '시행본·원문 확인 미확인' in m for m in r['미확인'])
    # 휴일로 밀리지 않은 기한에는 기한별 근거가 붙지 않는다. 반환 기한은 연장 적용이 미확인이라 기한별 근거로 확정하지 않는다.
    plain = deadlines_result({'증여일': '2026-12-05'}, TODAY)
    assert '기한별_근거' not in schedule(plain)['D1'] and '기한별_근거' not in schedule(r)['D3']


def test_deadlines_before_first_rule_version_are_not_confirmed():
    r = deadlines_result({'증여일': '2023-01-10'}, TODAY)
    d1 = schedule(r)['D1']
    assert d1['날짜'] is None and d1['상태'] == '확인필요' and d1['법정_말일'] == '2023-04-30' and d1['날짜확정'] is False
    assert '시행본(2023-05-04~) 이전' in d1['비고']
    assert any(m.startswith('D1:') and '2023-05-04' in m for m in r['미확인'])
    # 첫 시행본 이후라도 공휴일 표가 없는 해(2023)는 가장 이른 가능 날짜로만 낸다. 표가 있는 해(2024~2027)는 확정된다.
    after = schedule(deadlines_result({'증여일': '2023-02-10'}, TODAY))['D1']
    assert after['날짜'] == '2023-05-31' and after['날짜확정'] is False and '2023년 공휴일 표' in after['비고']
    assert '날짜확정' not in schedule(deadlines_result({'증여일': '2024-02-10'}, TODAY))['D1']


def test_deadlines_in_years_without_a_holiday_table_are_earliest_possible_dates():
    r = deadlines_result({'증여일': '2028-01-10'}, TODAY)
    d1 = schedule(r)['D1']
    assert d1['날짜'] == '2028-05-02' and d1['날짜확정'] is False and '2028년 공휴일 표' in d1['비고'] and '가장 이른 가능 날짜' in d1['비고']
    assert any('2028년 공휴일 표' in m for m in r['미확인'])
    assert d1['상태'] in ('남음', '임박', '확인필요')


def test_return_judgement_follows_calendar_availability():
    base = {'증여자': {'관계': '직계존속', '세부관계': '부'}, '수증자': {'거주자': True, '생년월일': '1990-01-01', '혼인출산_사실없음': True},
            '재산': [{'종류': '아파트', '가액': 100_000_000}], '거래형태': '무상', '과거증여': [], '신고여부': '기한내신고'}
    old = review_result({**base, '증여일': '2023-01-10', '반환': {'반환일': '2023-05-01', '반환전_결정받음': False}}, TODAY)
    g11 = [c for c in old['결과']['경로'] if c['규칙'] == 'G11'][0]
    assert g11['상태'] == '판단필요' and g11['신고기한'] is None and '휴일 연장 결과를 확정하지 못해' in g11['이유']
    inside = review_result({**base, '증여일': '2028-01-10', '반환': {'반환일': '2028-04-20', '반환전_결정받음': False}}, TODAY)
    assert [c for c in inside['결과']['경로'] if c['규칙'] == 'G11'][0]['상태'] == '해당'  # 가장 이른 가능 날짜 안
    late = review_result({**base, '증여일': '2028-01-10', '반환': {'반환일': '2028-05-03', '반환전_결정받음': False}}, TODAY)
    assert [c for c in late['결과']['경로'] if c['규칙'] == 'G11'][0]['상태'] == '판단필요'  # 실제 기한이 더 늦을 수 있다
    g12 = [c for c in old['결과']['경로'] if c['규칙'] == 'G12'][0]
    assert '법정 말일 2023-04-30' in g12['이유'] and '확정하지 않음' in g12['이유']


def test_review_and_deadline_tools_agree_on_every_date():
    g = deepcopy(ARGS['N25']['args']['gift'])
    g['수증자'] = {**g['수증자'], '혼인무효판결확정일': '2026-02-05'}
    a = {x['id']: (x['날짜'], x['상태']) for x in review_result(g, TODAY)['결과']['일정']}
    b = {x['id']: (x['날짜'], x['상태']) for x in deadlines_result(g, TODAY)['결과']['일정']}
    assert a == b and a['D6'][0] == '2026-06-01'
