"""PR #9 공휴일 달력 독립 재검증(v0.3.1-calendar-audit-review.md) F1~F4 회귀.

공휴일 데이터가 없는 기간(표 없는 해, 보유한 첫 시행본 2023-05-04 이전)의 기한은 어떤 판정에도 확정값으로 쓰지 않는다.
기대 날짜 출처: korean-tax law_article(as_of) 직접 조회(2026-12-05) — 2023-10-02는 인사혁신처가 지정한 임시공휴일,
2022-12-25 성탄절 대체공휴일은 2022-01-01 시행본에 없음(대체공휴일은 2023-05-04 시행본에서 성탄절 포함).
"""
import json
from datetime import date
from pathlib import Path

import pytest

from tax_brain_mcp.inheritance.holidays import roll_civil, roll_tax
from tax_brain_mcp.server import inheritance_deadlines, inheritance_review, inheritance_split_plans

D = date.fromisoformat
KID = {'배우자': False, '자녀수': 1}
SPOUSE = {'배우자': True, '자녀수': 1}
EXAMPLE = json.loads(next(Path('docs/examples').glob('01-*.입력.json')).read_text(encoding='utf-8'))


def intake(d0, receipt=None, **kw):
    return {**EXAMPLE, '상속개시일': d0, **({'신고접수일': receipt} if receipt else {}), **kw}


def rows(d0, today, heirs=KID):
    env = inheritance_deadlines({'상속개시일': d0, '상속인': heirs}, today)
    return env, {x['id']: x for x in env['결과']['항목']}


# ---- F1: 미지원 연도의 잠정 기한으로 기한 후 신고·공제 배제를 확정하지 않는다 ----
def test_unlisted_year_late_filing_is_not_confirmed_in_review():
    # 2023-03-20 사망 → 법정 말일 2023-09-30(토) → 10/1(일) → 10/2(임시공휴일) → 10/3(개천절) → 10/4(수). 도구는 임시공휴일을 모른다
    env = inheritance_review(intake('2023-03-20', '2023-10-04'), '2023-10-04', True)
    res = env['결과']
    assert res['신고기한_확정'] is False and res['기한내신고_판정'] == '미확인'
    cond = res['조건별_납부세액']
    assert cond['차이(신고세액공제)'] == 6_615_000 and cond['기한 내 신고라면'] == cond['기한 후 신고라면'] - 6_615_000
    r10 = [f for f in res['점검'] if f['id'] == 'R10']
    assert len(r10) == 1 and r10[0]['수준'] == '확인' and '확정 불가' in r10[0]['제목']
    assert any('신고기한 미확인' in m for m in env['미확인'])
    assert '기한 후 신고 완료' not in json.dumps(res['점검'], ensure_ascii=False)
    assert '확인 필요' in res['markdown'] and '미확정' in res['markdown']


def test_unlisted_year_plans_forward_the_filing_warning():
    env = inheritance_split_plans(intake('2023-03-20', '2023-10-04'), None, '2023-10-04')
    assert any('신고기한 미확인' in m for m in env['미확인'])


def test_receipt_on_or_before_earliest_possible_date_is_on_time_even_without_table():
    env = inheritance_review(intake('2023-03-20', '2023-10-02'), '2023-10-04', False)
    assert env['결과']['기한내신고_적용'] is True and env['결과']['기한내신고_판정'] == '확정' and env['결과']['조건별_납부세액'] is None
    assert any(f['id'] == 'R10-1' for f in env['결과']['점검'])      # 표 없음은 계속 알린다


def test_unlisted_year_without_receipt_past_earliest_date_is_unconfirmed_not_late():
    res = inheritance_review(intake('2023-03-20'), '2023-12-01', False)['결과']
    assert res['기한내신고_판정'] == '미확인' and res['조건별_납부세액']
    assert '기한 후 신고로 보고' in next(f['내용'] for f in res['점검'] if f['id'] == 'R10')


def test_listed_year_keeps_definite_late_filing():
    res = inheritance_review(intake('2025-06-30', '2026-02-01'), '2026-02-01', False)['결과']   # 법정 말일 2025-12-31(수)
    assert res['신고기한_확정'] is True and res['기한내신고_판정'] == '확정' and res['기한내신고_적용'] is False and res['조건별_납부세액'] is None


def test_before_first_regulation_version_receipt_after_legal_end_is_unconfirmed():
    env = inheritance_review(intake('2022-03-20', '2022-10-04'), '2022-10-04', False)     # 법정 말일 2022-09-30(금)
    res = env['결과']
    assert res['신고기한_확정'] is False and res['기한내신고_판정'] == '미확인'
    assert inheritance_review(intake('2022-03-20', '2022-09-30'), '2022-10-04', False)['결과']['기한내신고_적용'] is True


# ---- F2: 첫 시행본 이전에는 소급하지 않고 '가장 이른 가능 날짜'도 주장하지 않는다 ----
def test_before_first_version_no_retroactive_rules_or_earliest_claim():
    assert roll_civil(D('2022-12-25')).date is None and roll_civil(D('2022-12-25')).unavailable
    assert roll_tax(D('2022-12-25')).date is None
    env, r = rows('2022-09-25', '2022-12-26')
    ren = r['renounce']
    assert ren['날짜'] is None and ren['날짜확정'] is False and ren['상태'] == '확인필요' and ren['남은일'] is None
    assert ren['법정_말일'] == '2022-12-25'
    assert '가장 이른' not in ren['비고'] and '2023-05-04' in ren['비고']
    assert ['민법', '제161조', ''] not in ren['근거']      # 이월했다고 주장하지 않는다
    for i in ('filing', 'acq_tax', 'gift_lookup'):
        assert r[i]['날짜'] is None and r[i]['상태'] == '확인필요'


def test_first_version_day_itself_is_supported():
    r = roll_civil(D('2023-05-04'))
    assert r.date == D('2023-05-04') and not r.unavailable and not r.confirmed   # 2023년 표는 없다


# ---- F3: 기한마다 그 법정 말일에 시행 중인 시행본 ----
def basis_rows(env, law, article):
    return sorted((b['적용말일'], b['시행본']) for b in env['결과'].get('기한별_근거', []) if b['법령'] == law and b['조항'].startswith(article))


def test_each_deadline_names_its_own_regulation_version():
    env, _ = rows('2025-07-01', '2025-08-01', SPOUSE)
    # 신고기한 법정 말일 2026-01-31(토), 분할기한 법정 말일 2026-10-31(토)
    assert basis_rows(env, '국세기본법', '제5조') == [('2026-01-31', '2026-01-02'), ('2026-10-31', '2026-10-02')]
    assert basis_rows(env, '공휴일에 관한 법률', '제2조') == [('2026-01-31', '2022-01-01'), ('2026-10-31', '2026-05-11')]
    row = {x['id']: x for x in env['결과']['항목']}
    # 행의 근거 배열은 0.3.0과 같은 3개 값이고, 기한별 시행본은 같은 행의 별도 필드로 낸다
    assert ['국세기본법', '제5조', '①'] in row['filing']['근거'] and all(len(b) == 3 for b in row['filing']['근거'])
    assert {'법령': '국세기본법', '조항': '제5조 ①', '적용말일': '2026-01-31', '시행본': '2026-01-02'} in row['filing']['기한별_근거']
    assert {'법령': '국세기본법', '조항': '제5조 ①', '적용말일': '2026-10-31', '시행본': '2026-10-02'} in row['spouse_split']['기한별_근거']


def test_review_basis_also_carries_deadline_and_version():
    env = inheritance_review(intake('2025-07-01'), '2025-08-01', False)
    assert ('2026-01-31', '2026-01-02') in basis_rows(env, '국세기본법', '제5조')
    assert ('2026-10-31', '2026-10-02') in basis_rows(env, '국세기본법', '제5조')


# ---- F4: 파생 날짜와 주석 ----
def test_gift_lookup_inherits_unconfirmed_filing_date():
    env, r = rows('2028-11-10', '2030-01-01', SPOUSE)
    g = r['gift_lookup']
    assert g['날짜확정'] is False and g['상태'] == '확인필요' and '신고기한이 확정되지 않아' in g['비고']
    assert r['filing']['상태'] == '확인필요'


def test_listed_year_gift_lookup_has_no_unconfirmed_flag():
    _, r = rows('2026-02-01', '2026-03-01', SPOUSE)
    assert '날짜확정' not in r['gift_lookup'] and r['gift_lookup']['상태'] in ('예정', '임박', '지남')


def test_labor_day_rename_comment_matches_law_history():
    text = Path('tests/test_review_pr9_findings.py').read_text(encoding='utf-8')
    assert '2025-11-11 시행본부터 노동절' in text and '2026-10-02 시행본부터' not in text


# ---- 4차 재검증 F1: split_plans도 조건별 금액과 판정 필드를 보존한다 ----
def test_split_plans_keep_conditional_amounts_per_plan_and_second_inheritance():
    env = inheritance_split_plans(intake('2023-03-20', '2023-10-04'), None, '2023-10-04')
    res = env['결과']
    assert res['기한내신고_판정'] == '미확인' and res['신고기한_확정'] is False
    assert res['조건별_납부세액'] == {'기한 내 신고라면': 213_885_000, '기한 후 신고라면': 220_500_000, '차이(신고세액공제)': 6_615_000}
    assert res['확인'][0]['수준'] == '확인' and '신고기한 미확정' in res['확인'][0]['제목']
    plans = {p['이름']: p for p in res['분할안']}
    for p in plans.values():
        assert p['기한내신고_판정'] == '미확인' and p['신고기한_확정'] is False and p['금액_기준']
        assert p['납부할세액'] == 113_357_142       # 기한 후 신고 가정(신고세액공제 없음)
        assert p['조건별_납부세액']['기한 후 신고라면'] == 113_357_142 and p['조건별_납부세액']['기한 내 신고라면'] == 109_956_428
        assert p['이차_계산']['기한내신고_판정'] == '미확인' and p['이차_조건별_납부세액']
        assert p['합계'] == p['납부할세액'] + p['이차_납부할세액']
        assert p['조건별_합계'] == {k: p['조건별_납부세액'][k] + p['이차_조건별_납부세액'][k] for k in ('기한 내 신고라면', '기한 후 신고라면')}
    assert plans['법정상속분대로']['조건별_합계']['기한 내 신고라면'] == 168_572_142


def test_split_plans_confirmed_deadline_has_no_conditional_amounts():
    env = inheritance_split_plans(intake('2025-06-30', '2026-02-01'), None, '2026-02-01')
    res = env['결과']
    assert res['기한내신고_판정'] == '확정' and res['조건별_납부세액'] is None
    for p in res['분할안']:
        assert p['조건별_납부세액'] is None and p['조건별_합계'] is None and p['금액_기준'] is None


def test_mixed_confirmation_amount_basis_names_only_pending_stage():
    res = inheritance_split_plans(intake('2023-03-20', '2023-10-02'), None, '2023-10-04')['결과']
    p = res['분할안'][0]
    assert p['기한내신고_판정'] == '미확인' or p['조건별_납부세액'] is None     # 이번 상속(접수일이 기한 안이 확실한 날짜 이내)은 확정
    assert p['조건별_납부세액'] is None and p['이차_조건별_납부세액']
    assert '2차 상속(이차_납부할세액)은 기한 후 신고' in p['금액_기준'] and '이번 상속(납부할세액)은 확정된 판정대로' in p['금액_기준']
    assert p['납부할세액'] == 109_956_428       # 이번 상속은 기한 내 신고(신고세액공제 반영)
    both = inheritance_split_plans(intake('2023-03-20', '2023-10-04'), None, '2023-10-04')['결과']['분할안'][0]['금액_기준']
    assert '이번 상속(납부할세액)·2차 상속(이차_납부할세액)은 기한 후 신고' in both
