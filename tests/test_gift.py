"""증여 사례 검토(v0.4): 경계 16항목, 범위·문구 고정, 근거·매핑 대조, 오류 봉투. 세액은 어디에도 나오지 않는다."""
import asyncio
from copy import deepcopy
from datetime import date
import json
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import pytest

from tax_brain_mcp.envelope import EvidenceEnvelope
from tax_brain_mcp.error_boundary import ErrorEnvelope
from tax_brain_mcp.gift import mapping
from tax_brain_mcp.gift.evidence import (CALC_UNSUPPORTED_2027, LOW_PRICE_SCOPE, UPSTAGE_VERSION, basis_for,
                                         rule_citations, rules, sources)
from tax_brain_mcp.gift.service import deadlines_result, intake_result, review_result

TODAY = '2026-12-05'
ROOT = Path(__file__).resolve().parents[1]


def case(**patch):
    base = {'증여일': '2026-12-05', '증여자': {'관계': '직계존속', '세부관계': '부'},
            '수증자': {'거주자': True, '생년월일': '1995-01-01', '혼인출산_사실없음': True},
            '재산': [{'종류': '현금', '가액': 50_000_000}], '거래형태': '무상', '과거증여': [], '신고여부': '기한내신고'}
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            base[key] = {**base[key], **value}
        else:
            base[key] = value
    return base


def review(**patch):
    return review_result(case(**patch), TODAY)


def path(result, rule):
    return next(p for p in result['결과']['경로'] if p['규칙'] == rule)


def prior(date_, who='부', amount=10_000_000, **extra):
    return {'증여일': date_, '증여자': who, '가액': amount, **extra}


def tool(result, name):
    return next(t for t in result['결과']['외부도구'] if t['도구'].endswith(name))


# ---- 설계 문서 5장 경계 시험 16개 ---------------------------------------------------

def test_01_ten_year_boundary():
    inside = review(과거증여=[prior('2016-12-06')])
    edge = review(과거증여=[prior('2016-12-05')])
    outside = review(과거증여=[prior('2016-12-04')])
    assert path(inside, 'G02')['상태'] == '해당'
    assert path(edge, 'G02')['상태'] == '판단필요' and '경계' in path(edge, 'G02')['이유']
    assert path(outside, 'G02')['상태'] == '해당없음'
    assert any('경계일 포함 여부' in x for x in edge['미확인'])


def test_02_aggregate_threshold():
    below = review(과거증여=[prior('2024-01-01', amount=9_999_999)])
    exact = review(과거증여=[prior('2024-01-01', amount=10_000_000)])
    assert path(below, 'G02')['상태'] == '해당없음'
    assert path(exact, 'G02')['상태'] == '해당'
    assert exact['결과']['합산그룹'][0]['합계'] == 10_000_000


def test_03_parents_aggregate_grandparent_does_not():
    both = review(과거증여=[prior('2024-01-01', '모', 5_000_000), prior('2024-02-01', '부', 5_000_000)])
    assert path(both, 'G02')['상태'] == '해당'
    assert [g['그룹'] for g in both['결과']['합산그룹']] == ['부·모']
    grand = review(과거증여=[prior('2024-01-01', '조부', 20_000_000, 공제구분='직계존속', 공제액=20_000_000)])
    assert path(grand, 'G02')['상태'] == '해당없음'
    assert {g['그룹'] for g in grand['결과']['합산그룹']} == {'조부·조모'}
    # 법53 한도는 증여자가 달라도 같은 구분이면 합쳐 본다
    assert grand['결과']['공제그룹'][0]['10년_기사용'] == 20_000_000


def test_04_step_parent_marriage_and_de_facto():
    ok = review(증여자={'관계': '직계존속', '세부관계': '계부', '수증자_부모와의_혼인': '혼인중'})
    assert path(ok, 'G03')['상태'] == '해당'
    for status in ('사실혼', '미확인'):
        r = review(증여자={'관계': '직계존속', '세부관계': '계모', '수증자_부모와의_혼인': status})
        assert path(r, 'G03')['상태'] == '판단필요'
    r = review(증여자={'관계': '직계존속', '세부관계': '사실혼'})
    assert path(r, 'G03')['상태'] == '판단필요' and '사실혼' in path(r, 'G03')['이유']


def test_05_minor_flag_for_gift_tax_input():
    day_before = review(수증자={'생년월일': '2007-12-06'})
    birthday = review(수증자={'생년월일': '2007-12-05'})
    assert tool(day_before, 'gift_tax')['입력초안']['recipient_minor'] is True
    assert tool(birthday, 'gift_tax')['입력초안']['recipient_minor'] is False
    assert day_before['결과']['공제그룹'][0]['한도'] == 20_000_000
    assert birthday['결과']['공제그룹'][0]['한도'] == 50_000_000


@pytest.mark.parametrize('marriage,expected', [
    ('2028-12-04', '해당'), ('2028-12-05', '판단필요'), ('2028-12-06', '해당없음'),
    ('2024-12-06', '해당'), ('2024-12-05', '판단필요'), ('2024-12-04', '해당없음')])
def test_06_marriage_window(marriage, expected):
    assert path(review(수증자={'혼인신고일': marriage}), 'G09')['상태'] == expected


@pytest.mark.parametrize('birth,expected', [('2024-12-06', '해당'), ('2024-12-05', '판단필요'), ('2024-12-04', '해당없음'),
                                            ('2026-12-05', '해당'), ('2026-12-06', '해당없음')])
def test_06_birth_window(birth, expected):
    assert path(review(수증자={'자녀출생일': [birth]}), 'G09')['상태'] == expected


def test_07_marriage_birth_limit_exceeded():
    r = review(수증자={'혼인신고일': '2026-06-01'}, 과거증여=[
        prior('2024-01-01', amount=100_000_000, 공제구분='혼인출산', 공제액=80_000_000),
        prior('2025-01-01', amount=100_000_000, 공제구분='혼인출산', 공제액=50_000_000)])
    g09 = path(r, 'G09')
    assert g09['상태'] == '판단필요' and '초과' in g09['이유'] and g09['잔여한도_입력기준'] == 0


@pytest.mark.parametrize('day,kin,expected', [
    ('2025-03-13', ('혈족', 5), '해당'), ('2025-03-14', ('혈족', 5), '해당없음'),
    ('2025-03-13', ('인척', 4), '해당'), ('2025-03-14', ('인척', 4), '해당없음'),
    ('2025-03-14', ('혈족', 4), '해당'), ('2025-03-13', ('혈족', 7), '해당없음')])
def test_08_other_kin_scope_by_date(day, kin, expected):
    r = review(증여일=day, 증여자={'관계': '기타친족', '세부관계': '삼촌', '기타친족': {'구분': kin[0], '촌수': kin[1]}})
    entry = path(r, 'G03a')
    assert entry['상태'] == expected
    assert entry['근거'][0][2] == ('제4호@20250314' if day >= '2025-03-14' else '제4호@20250313')
    assert any('부칙 제4조 원문 미확인' in x for x in r['미확인'])


@pytest.mark.parametrize('market,pay,related,expected', [
    (1_000_000_000, 700_000_000, True, '해당가능'), (1_000_000_000, 700_000_001, True, '해당없음'),
    (2_000_000_000, 1_700_000_000, True, '해당가능'), (2_000_000_000, 1_700_000_001, True, '해당없음'),
    (500_000_000, 350_000_000, True, '해당가능'), (500_000_000, 350_000_001, True, '해당없음'),
    (1_000_000_000, 700_000_000, False, '해당가능'), (1_000_000_000, 700_000_001, False, '해당없음'),
    (2_000_000_000, 1_400_000_000, False, '해당가능'), (2_000_000_000, 1_400_000_001, False, '해당없음'),
    (1_000_000_000, 700_000_000, None, '판단필요')])
def test_09_low_price_branch_only(market, pay, related, expected):
    r = review(거래형태='저가양수', 시가=market, 대가={'지급액': pay}, 특수관계=related)
    entry = path(r, 'G05')
    assert entry['상태'] == expected
    assert LOW_PRICE_SCOPE in entry['이유'] and entry['범위'] == LOW_PRICE_SCOPE
    assert not any(key in json.dumps(entry, ensure_ascii=False) for key in ('증여재산가액":', '차액":'))


def tool_note(result):
    return ' '.join(t['주의'] if isinstance(t['주의'], str) else ' '.join(t['주의']) for t in result['결과']['외부도구'])


def test_09_low_price_scope_wording_everywhere():
    r = review(거래형태='저가양수', 시가=1_000_000_000, 대가={'지급액': 700_000_000}, 특수관계=True)
    assert LOW_PRICE_SCOPE in r['적용범위']
    assert LOW_PRICE_SCOPE in tool_note(r)
    assert any(t['도구'] == '(없음)' for t in r['결과']['외부도구'])
    assert path(r, 'G05')['구분'].startswith('양도소득세 부당행위계산')
    assert not any(t['도구'].endswith(('unfair_transaction', 'capital_gains_unfair_transaction')) for t in r['결과']['외부도구'])


@pytest.mark.parametrize('proved,expected', [(800_000_000, '해당'), (800_000_001, '해당없음'), (1_000_000_000, '해당없음')])
def test_10_fund_source_threshold(proved, expected):
    r = review(거래형태='취득자금', 자금출처={'취득_또는_상환액': 1_000_000_000, '입증액': proved})
    assert path(r, 'G07')['상태'] == expected
    assert '공제가 아니라' in path(r, 'G07')['이유']


def test_10_fund_source_twenty_percent_branch():
    assert path(review(거래형태='채무상환', 자금출처={'취득_또는_상환액': 500_000_000, '입증액': 400_000_000}), 'G07')['상태'] == '해당'
    assert path(review(거래형태='채무상환', 자금출처={'취득_또는_상환액': 500_000_000, '입증액': 400_000_001}), 'G07')['상태'] == '해당없음'


@pytest.mark.parametrize('gift_date,expected', [
    ('2026-02-10', '2026-06-01'),   # 법정 말일 5/31(일) → 다음 평일
    ('2026-01-31', '2026-04-30'),
    ('2023-11-30', '2024-02-29'),   # 윤년
    ('2026-12-05', '2027-03-31')])
def test_11_filing_deadline(gift_date, expected):
    r = deadlines_result({'증여일': gift_date}, TODAY)
    d1 = next(x for x in r['결과']['일정'] if x['id'] == 'D1')
    assert d1['날짜'] == expected
    if gift_date == '2026-02-10':
        assert '휴일' in d1['비고'] and any(c[0] == '국세기본법' for c in d1['근거'])


@pytest.mark.parametrize('returned,money,expected', [
    ('2027-03-31', False, '해당'), ('2027-04-01', False, '해당'), ('2027-06-30', False, '해당'),
    ('2027-07-01', False, '해당없음'), ('2027-03-31', True, '판단필요')])
def test_12_return_windows(returned, money, expected):
    r = review(재산=[{'종류': '현금' if money else '아파트', '가액': 100_000_000}], 반환={'반환일': returned, '반환전_결정받음': False})
    entry = path(r, 'G11')
    assert entry['상태'] == expected
    assert entry['신고기한'] == '2027-03-31' and entry['기한후_3개월'] == '2027-06-30'
    if expected == '해당':
        assert ('처음부터' in entry['이유']) == (returned == '2027-03-31')
    if money:
        assert '금전 제외' in entry['이유']


def test_13_year_2027_partial_support():
    r = review(증여일='2027-01-01')
    assert r['결과']['오류'] == '범위 밖: ' + CALC_UNSUPPORTED_2027
    assert path(r, 'G13')['상태'] == '해당' and CALC_UNSUPPORTED_2027 in path(r, 'G13')['이유']
    assert r['결과']['부분결과'] is True and r['결과']['일정']
    assert CALC_UNSUPPORTED_2027 in r['적용범위']
    assert any(CALC_UNSUPPORTED_2027 in x for x in r['미반영'])
    assert any(CALC_UNSUPPORTED_2027 in x for x in r['미확인'])
    gift_tax = tool(r, 'gift_tax')
    assert gift_tax['호출가능'] is False and CALC_UNSUPPORTED_2027 in gift_tax['주의'][0]
    assert r['기준일']['사실기준일'] == '2027-01-01'
    due = deadlines_result({'증여일': '2027-01-01'}, TODAY)
    assert due['결과']['일정'] and CALC_UNSUPPORTED_2027 in due['결과']['주의']
    assert CALC_UNSUPPORTED_2027 in due['적용범위']
    assert CALC_UNSUPPORTED_2027 in intake_result({'증여일': '2027-01-01'})['적용범위']
    last = review(증여일='2026-12-31')
    assert '오류' not in last['결과'] and tool(last, 'gift_tax')['호출가능'] is True


def test_13_2027_uses_rechecked_versions_only_where_checked():
    r = review(증여일='2027-01-01')
    assert any('2027-01-01 기준 재조회 안 함' in x for x in r['미확인'])
    checked = {c[1] for c in rule_citations() if basis_for(c, date(2027, 1, 1))[1] is None and not c[1].startswith(('통칙', '집행'))}
    assert {'제47조', '제53조', '제53조의2', '제68조'} <= checked


def test_14_invalid_dates_are_errors_with_evidence():
    async def run():
        params = StdioServerParameters(command=sys.executable, args=['-m', 'tax_brain_mcp.server'],
                                       env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                inputs = [('gift_case_review', {'gift': {'증여일': '2026-02-30', '증여자': {'관계': '배우자'}, '재산': [{'종류': '현금'}]}}, None),
                          ('gift_case_review', {'gift': {'증여자': {'관계': '배우자'}, '재산': [{'종류': '현금'}]}}, None),
                          ('gift_case_review', {'gift': {'증여일': '26-12-05'}}, None),
                          ('gift_case_intake', {'gift': {'증여일': '2026-13-01'}}, None),
                          ('gift_case_intake', {'gift': {'없는칸': 1}}, None),
                          ('gift_case_deadlines', {'gift': {'증여일': 'x'}}, None),
                          ('gift_case_deadlines', {}, None),
                          ('gift_case_review', {'gift': {'증여일': '2026-12-05', '없는칸': 1}}, '2026-12-05'),
                          ('gift_case_deadlines', {'gift': {'증여일': '2026-12-05'}, 'today': 'invalid'}, '2026-12-05')]
                for name, arguments, fact in inputs:
                    response = await session.call_tool(name, arguments)
                    assert response.isError is True
                    envelope = response.structuredContent
                    assert json.loads(response.content[0].text) == envelope
                    ErrorEnvelope.model_validate(envelope)
                    assert set(envelope) == {'결과', '근거', '기준일', '미확인', '미반영', '적용범위', '안내'}
                    assert envelope['결과']['계산결과제공'] is False and envelope['결과']['도구'] == name
                    assert envelope['근거'] and all(b['출처'] for b in envelope['근거'])
                    assert all(b['링크'] for b in envelope['근거'] if b['종류'] != '집행기준')
                    assert envelope['기준일']['사실기준일'] == fact
                    assert envelope['기준일']['법령시행본'] and '확정하지 않음' in envelope['기준일']['법령시행본설명']  # 날짜를 채우고 사유를 적는다
                    assert envelope['기준일']['원문확인일'] == '2026-12-05'
                    assert envelope['기준일']['응답일'] == date.today().isoformat()
                    assert envelope['미확인']
                    assert ('확인할 수 없음' in envelope['기준일']['사실기준일설명']) == (fact is None)
    asyncio.run(run())


def test_15_external_calc_comparison_never_changes_values():
    external = [{'도구': 'korean-tax-calc.gift_tax', '도구버전': '0.51.0', '호출일': '2026-12-05',
                 '입력': {'gift_date': '2026-12-04', 'relation': '직계존속', 'prior_gifts_same_donor': 0},
                 '결과요약': {'납부할세액': 123}}]
    before = deepcopy(external)
    r = review_result(case(과거증여=[prior('2024-01-01', amount=30_000_000)]), TODAY, external)
    assert external == before
    assert any('0.51.0' in x and '매핑 기준 버전(0.77.0)과 다름' in x for x in r['미확인'])
    rows = {row['항목']: row for row in r['결과']['외부계산_대조']}
    assert rows['prior_gifts_same_donor'] == {'도구': 'gift_tax', '항목': 'prior_gifts_same_donor', '사례값': 30_000_000, '외부입력값': 0, '판정': '불일치'}
    assert rows['gift_date']['판정'] == '불일치' and rows['relation']['판정'] == '일치'
    assert any('입력 gift_date(2026-12-04)' in x for x in r['미확인'])
    assert '납부할세액' not in json.dumps(r['결과'], ensure_ascii=False)
    same = review_result(case(), TODAY, [{**external[0], '도구버전': UPSTAGE_VERSION, '입력': {'gift_date': '2026-12-05'}}])
    assert not any('매핑 기준 버전(0.77.0)과 다름' in x for x in same['미확인'])


def test_16_nominee_land_is_not_deemed():
    r = review(거래형태='명의신탁', 재산=[{'종류': '토지', '명의': '타인', '가액': 500_000_000}])
    entry = path(r, 'G08')
    assert entry['상태'] == '해당없음' and '토지·건물은 법45조의2①에서 제외' in entry['이유'] and '부동산 실권리자명의' in entry['이유']
    assert not any(t['도구'].endswith('nominee_gift_tax') for t in r['결과']['외부도구'])
    stock = review(거래형태='명의신탁', 재산=[{'종류': '상장주식', '명의': '타인', '가액': 500_000_000}],
                   명의신탁={'등기일': '2026-12-05'})
    assert path(stock, 'G08')['상태'] == '해당가능' and '조세회피목적(법45조의2①1호)은 사실판단' in stock['결과']['판단필요'][0]
    assert tool(stock, 'nominee_gift_tax')['입력초안'] == {'asset_value': 500_000_000, 'trust_type': '타인명의', 'deemed_gift_date': '2026-12-05', 'filed': True}


# ---- 범위·문구·세액 없음 -------------------------------------------------------------

FORBIDDEN_KEYS = ('세액', '과세표준', '과세가액', '증여재산가액', '납부할', '산출')


def keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from keys(v)


SCENARIOS = [
    case(), case(재산=[{'종류': '아파트', '가액': 1_500_000_000, '가액_자료': '매매'}], 거래형태='부담부',
         증여자={'관계': '배우자'}, 인수채무=[{'종류': '금융기관', '증빙': '없음', '금액': 500_000_000}]),
    case(증여자={'관계': '직계존속', '세부관계': '조부'}, 수증자={'생년월일': '2015-01-01'}),
    case(거래형태='저가양수', 시가=1_000_000_000, 대가={'지급액': 700_000_000}, 특수관계=True),
    case(거래형태='양도(배우자등)', 증여자={'관계': '배우자'}, 대가={'지급액': 1, '지급증빙': '현금'}),
    case(거래형태='취득자금', 자금출처={'취득_또는_상환액': 1_500_000_000, '입증액': 100_000_000}),
    case(거래형태='명의신탁', 재산=[{'종류': '상장주식', '명의': '타인', '가액': 100_000_000}]),
    case(수증자={'혼인예정일': '2027-02-01'}), case(증여일='2027-03-01'),
    case(증여자={'관계': '기타친족', '기타친족': {'구분': '혈족', '촌수': 3}}),
]


@pytest.mark.parametrize('scenario', SCENARIOS)
def test_no_tax_amounts_and_valid_envelope(scenario):
    r = review_result(scenario, TODAY)
    EvidenceEnvelope.model_validate(r)
    assert not [k for k in keys(r['결과']) if any(word in k for word in FORBIDDEN_KEYS)]
    assert set(r) == {'결과', '근거', '기준일', '미확인', '미반영', '적용범위', '안내'}
    assert any('세액' in x and 'Upstage' in x for x in r['미반영'])
    assert r['기준일']['원문확인일'] == '2026-12-05' and r['기준일']['법령시행본'] == '2026-01-02'
    assert all(b['시행본'] and b['원문확인일'] for b in r['근거'] if b['종류'] == '조문' and b['법령'] != '공휴일에 관한 법률')  # 달력 근거는 기한별_근거로 낸다


@pytest.mark.parametrize('scenario', SCENARIOS)
def test_upstage_drafts_use_only_pinned_field_names(scenario):
    snap = mapping.snapshot()
    assert snap['버전'] == UPSTAGE_VERSION == '0.77.0'
    for draft in review_result(scenario, TODAY)['결과']['외부도구']:
        if not draft['도구'].startswith('korean-tax-calc.'):
            continue
        spec = snap['도구'][draft['도구'].removeprefix('korean-tax-calc.')]
        assert draft['도구버전'] == '0.77.0'
        assert set(draft['입력초안']) <= set(spec['필드'])
        assert set(spec['필수']) <= set(draft['입력초안']) | set(draft['채우지못한필드'])
        assert not set(draft['입력초안']) & set(draft['채우지못한필드'])


def test_valuation_and_marriage_mapping_values():
    r = review(재산=[{'종류': '아파트', '가액': 800_000_000, '가액_자료': '매매'}], 거래형태='부담부',
               인수채무=[{'종류': '금융기관', '증빙': '있음', '금액': 300_000_000, '채권최고액': 360_000_000},
                    {'종류': '임대보증금', '증빙': '있음', '금액': 100_000_000}],
               수증자={'혼인신고일': '2026-06-01'},
               과거증여=[prior('2021-05-10', '모', 30_000_000, 공제구분='직계존속', 공제액=30_000_000),
                       prior('2024-01-01', '부', 100_000_000, 공제구분='혼인출산', 공제액=70_000_000)])
    tax = tool(r, 'gift_tax')
    assert tax['입력초안']['prior_gifts_same_donor'] == 130_000_000
    assert tax['입력초안']['marriage_birth'] is True and tax['입력초안']['marriage_birth_used'] == 70_000_000
    assert tax['입력초안']['assumed_debt'] == 400_000_000 and 'gift_value' in tax['채우지못한필드']  # 부동산은 평가 호출 결과로만
    assert {'prior_gift_tax_paid', 'prior_tax_base_same_donor'} <= set(tax['채우지못한필드'])
    valuation = tool(r, 'inheritance_gift_valuation')
    assert valuation['입력초안']['kind'] == '증여' and valuation['재산번호'] == 1
    assert valuation['입력초안']['secured_debt'] == [{'채권최고액': 360_000_000, '채무액': 300_000_000}]
    assert valuation['입력초안']['lease'] == {'임대보증금': 100_000_000}  # 임대보증금은 lease에만(이중 합산 방지)
    assert valuation['채우지못한필드'] == ['supplementary_value', 'market_values[].날짜', 'lease.연간임대료'] and valuation['호출가능'] is False
    assert path(r, 'G04')['양도소득세'].startswith('부담부증여 중 채무 인수분은 양도로 보아')
    assert any(e['id'] == 'E-부담-90' for e in r['결과']['증빙'])


def test_debt_presumption_between_family():
    r = review(증여자={'관계': '배우자'}, 거래형태='부담부', 인수채무=[{'종류': '개인', '증빙': '없음'}])
    assert '법47③' in path(r, 'G04')['채무별'][0]['추정']
    other = review(증여자={'관계': '기타친족', '기타친족': {'구분': '혈족', '촌수': 3}}, 거래형태='부담부',
                   인수채무=[{'종류': '개인', '증빙': '없음'}])
    assert '추정 대상이 아님' in path(other, 'G04')['채무별'][0]['추정']


def test_generation_skip_and_out_of_scope():
    skip = review(증여자={'관계': '직계존속', '세부관계': '조부', '수증자의_부모_생존': True})
    assert path(skip, 'G10')['상태'] == '해당가능' and tool(skip, 'gift_tax')['입력초안']['generation_skip'] is True
    dead = review(증여자={'관계': '직계존속', '세부관계': '조모', '수증자의_부모_생존': False})
    assert path(dead, 'G10')['상태'] == '판단필요' and 'generation_skip' in tool(dead, 'gift_tax')['채우지못한필드']
    assert path(review(), 'G10')['상태'] == '해당없음'
    for patch, word in (({'수증자': {'거주자': False}}, '비거주자'), ({'특수유형': ['보험금']}, '보험금'), ({'증여일': '2015-12-31'}, '2016')):
        r = review(**patch)
        assert r['결과']['오류'] == '범위 밖' and word in r['결과']['범위밖_사유'][0]
        assert r['결과']['경로'][0]['규칙'] == 'G13' and r['근거'] and r['기준일']['사실기준일']


def test_intake_asks_only_questions():
    empty = intake_result()
    assert empty['결과']['누락필수'] == ['증여일', '증여자.관계', '재산']
    assert {q['id'] for q in empty['결과']['질문']} >= {'Q-증여일-01', 'Q-증여자-01', 'Q-재산-01', 'Q-합산-01'}
    assert all(q['근거'] for q in empty['결과']['질문']) and '경로' not in empty['결과']
    full = intake_result(case(과거증여=[], 거래형태='무상'))
    assert full['결과']['누락필수'] == [] and 'Q-합산-01' not in {q['id'] for q in full['결과']['질문']}
    assert full['기준일']['사실기준일'] == '2026-12-05'


def test_deadline_items():
    r = deadlines_result({'증여일': '2026-10-10', '수증자': {'혼인무효판결확정일': '2026-11-20'},
                          '반환': {'사유발생일': '2026-11-15'}, '재산': [{'종류': '현금', '가액': 1}]}, TODAY)
    items = {x['id']: x for x in r['결과']['일정']}
    assert set(items) == {'D1', 'D3', 'D4', 'D5', 'D6'}  # 금전만이면 D2 없음
    assert items['D1']['날짜'] == '2027-02-01'  # 법정 말일 1/31(일) → 다음 평일
    assert items['D6']['날짜'] == '2027-03-02'  # 신고 기한: 2/28(일)·3/1(삼일절) 휴일 → 3/2
    d5 = items['D5']  # 반환 기한: 휴일 연장 적용은 미확인이라 법정 말일과 연장 시 날짜를 함께 낸다
    assert d5['날짜'] == '2027-02-28' and d5['법정_말일'] == '2027-02-28' and d5['휴일연장_시_날짜'] == '2027-03-02' and d5['날짜확정'] is False
    assert items['D4']['날짜'] > '2029-01-30'
    assert items['D1']['상태'] == '임박'  # 60일 이내
    far = deadlines_result({'증여일': '2026-12-05'}, TODAY)['결과']['일정']
    assert next(x for x in far if x['id'] == 'D1')['상태'] == '남음'
    assert next(x for x in deadlines_result({'증여일': '2026-01-05'}, TODAY)['결과']['일정'] if x['id'] == 'D1')['상태'] == '지남'
    assert items['D1']['남은일'] == (date.fromisoformat(items['D1']['날짜']) - date(2026, 12, 5)).days
    land = deadlines_result({'증여일': '2026-10-10', '재산': [{'종류': '토지'}]}, TODAY)
    assert 'D2' in {x['id'] for x in land['결과']['일정']}
    married = deadlines_result({'증여일': '2026-10-10', '수증자': {'혼인신고일': '2026-12-01'}}, TODAY)
    assert 'D4' not in {x['id'] for x in married['결과']['일정']}


# ---- 규칙표·근거 일관성 --------------------------------------------------------------

def test_every_rule_citation_has_recorded_basis():
    table = sources()['근거']
    assert [r['규칙'] for r in rules()] == ['G01', 'G02', 'G03', 'G03a', 'G04', 'G05', 'G06', 'G07', 'G08', 'G09', 'G10', 'G11', 'G12', 'G13']
    for rule in rules():
        assert rule['근거'], rule['규칙']
    for citation in rule_citations():
        basis, _ = basis_for(citation, date(2026, 12, 5))
        if basis.종류 == '집행기준':
            assert basis.원문확인일 is None and basis.시행본 is None and '미확인' in basis.확인방법
            continue
        assert basis.원문확인일 == date(2026, 12, 5) and basis.링크 and basis.출처 and basis.인용문
        if basis.종류 == '조문':
            assert basis.시행본 is not None
    audit = json.loads((ROOT / 'docs/verify/v0.4-law-articles.json').read_text(encoding='utf-8'))
    assert audit['확인일'] == '2026-12-05' and audit['미확인']
    assert len(table) == len(audit['기록']) + 1  # 조회 기록마다 근거 1건 + 집행기준(본문 미확인) 1건


def test_rule_ids_in_results_come_from_rule_table():
    names = {r['규칙']: r['이름'] for r in rules()}
    result = review()
    for entry in result['결과']['경로']:
        assert names[entry['규칙']] == entry['이름']
    assert {p['규칙'] for p in result['결과']['경로']} == set(names) - {'G03a'}


def test_tool_argument_names_are_api_safe():
    """실제 Claude 호출에서 `외부계산` 같은 한국어 인자명이 API 도구 스키마 규칙에 걸려 도구가 제외됐다. 인자명은 ASCII만 쓴다."""
    import re
    from tax_brain_mcp.server import mcp
    tools = asyncio.run(mcp.list_tools())
    names = {t.name for t in tools}
    assert {'gift_case_intake', 'gift_case_review', 'gift_case_deadlines'} <= names
    for t in tools:
        for prop in t.inputSchema.get('properties', {}):
            assert re.fullmatch(r'[a-zA-Z0-9_.-]{1,64}', prop), (t.name, prop)
