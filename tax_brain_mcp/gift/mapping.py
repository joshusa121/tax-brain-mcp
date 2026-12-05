"""Upstage korean-tax-calc 입력 초안. 계산하지 않고 값을 옮기거나 빈 칸으로 남긴다. 호출은 호출 AI가 한다.

원칙: 미확인·판단필요 값은 Upstage 기본값(0, false, 직계존속 등)으로 채우지 않는다. 그 값이 결과를 바꾸면
`채우지못한필드`/`차단사유`에 올리고 `호출가능=false`로 둔다. 친족 구분·촌수처럼 아는 값은 범위 안팎과 관계없이 그대로 넘긴다.
"""
from functools import lru_cache
import json
from pathlib import Path

from . import engine
from .evidence import CALC_UNSUPPORTED_2027, FIRST_UNSUPPORTED, LOW_PRICE_SCOPE, UPSTAGE_VERSION

TOOL_PREFIX = 'korean-tax-calc.'
VALUATION_KIND = {'매매': '매매', '감정': '감정', '수용': '수용', '경매': '경매', '공매': '공매'}


@lru_cache(maxsize=1)
def snapshot():
    return json.loads((Path(__file__).with_name('upstage_0.77.0_fields.json')).read_text(encoding='utf-8'))


def draft(tool, values, missing, caution, callable_=True, blockers=(), **extra):
    names = snapshot()['도구'][tool]
    absent = [f for f in names['필수'] if f not in values and f not in missing]
    miss = list(dict.fromkeys([*missing, *absent]))
    reasons = [b['사유'] if isinstance(b, dict) else b for b in blockers]
    return {'도구': TOOL_PREFIX + tool, '도구버전': UPSTAGE_VERSION, '입력초안': values, '채우지못한필드': miss,
            '차단사유': reasons, '주의': caution, '호출가능': bool(callable_ and not miss and not reasons), **extra}


def note_only(name, caution):
    return {'도구': name, '도구버전': UPSTAGE_VERSION, '입력초안': {}, '채우지못한필드': ['도구 선택'], '차단사유': [], '주의': caution, '호출가능': False}


def in_window_same(g, group_key):
    """합산하는 같은 증여자 그룹의 10년 이내 과거 증여(경계일 제외)."""
    return [p for p in g.과거증여 or [] if engine.donor_group(p.증여자) == group_key and engine.window(g.증여일, p.증여일) == 'in']


def build(g, ctx):
    unsupported = g.증여일 >= FIRST_UNSUPPORTED
    caution = [CALC_UNSUPPORTED_2027 + ': 이 입력 초안으로 gift_tax·nominee_gift_tax를 호출할 수 없음'] if unsupported else []
    drafts = []
    deal = g.거래형태
    if deal in ('무상', '부담부'):
        drafts.append(gift_tax(g, ctx, caution, unsupported))
    if deal in ('무상', '부담부'):
        drafts.extend(valuations(g, unsupported))
    for a in g.재산:
        if a.종류 in ('상장주식', '비상장주식'):
            drafts.append(note_only('(별도 도구)', f'{a.종류} 평가는 find_tool("{a.종류} 평가")로 평가 도구를 찾아 호출 AI가 입력을 구성'))
            break
    if ctx['kin'] is not None and ctx['kin']['상태'] in ('해당', '해당없음'):
        drafts.append(draft('kinship_check', {'on': g.증여일.isoformat()}, ['a', 'b', 'family'],
                            ['당사자 이름과 family 관계는 사용자가 알려 준 내용만 넣는다. 친족 범위(촌수) 판정은 Upstage 도구가 한다.']))
    if ctx['g08'] == '해당가능':
        drafts.append(nominee(g, caution, unsupported))
    if deal in ('저가양수', '고가양도'):
        drafts.append(note_only('(없음)',
                                '상증법 제35조 전용 계산 도구가 없다. unfair_transaction·capital_gains_unfair_transaction은 양도소득·법인 부당행위 도구라 대신 쓰지 않는다. '
                                f'후보 탐색은 find_tool("저가양수 증여 이익")를 호출 AI가 한다. 이 도구는 {LOW_PRICE_SCOPE}.'))
    return drafts


def gift_tax(g, ctx, caution, unsupported):
    values, missing = {'gift_date': g.증여일.isoformat()}, []
    rel = g.증여자.관계
    # 관계: 사실혼·혼인 여부 미확인이면 '직계존속'을 확정해 넘기지 않는다(법53 2호는 사실혼 제외).
    if ctx['g03'] == '판단필요':
        missing.append('relation')
        caution = [*caution, 'relation: 증여자와의 관계(법53 2호 직계존속·혼인 중 배우자 여부)가 미확정이라 넘기지 않음']
    else:
        values['relation'] = rel
    amounts = [a.가액 for a in g.재산]
    if all(a.종류 in ('현금', '예금') for a in g.재산) and all(isinstance(x, int) for x in amounts):
        values['gift_value'] = sum(amounts)
    else:
        missing.append('gift_value')
        caution = [*caution, 'gift_value는 평가액이다: 부동산·주식 등은 평가 호출(inheritance_gift_valuation 등) 결과의 재산별 평가액 합계를 넣는다']
    minor = ctx['minor']
    relevant = rel == '직계존속' or ctx['g10'] != '해당없음'
    if minor is not None:
        values['recipient_minor'] = minor
    elif relevant:
        missing.append('recipient_minor')
    status = ctx['g02']
    key = engine.donor_group(engine.donor_label(g))
    priors_known = g.과거증여 is not None and not ctx['edge'] and status != '판단필요'
    if not priors_known:
        missing += ['prior_gifts_same_donor', 'prior_deduction_used']
        if ctx['edge']:
            caution = [*caution, '정확히 10년 전 같은 날 증여가 있어 합산·공제 귀속을 확정하지 않음(법 원문만으로 경계 포함 여부 미확정)']
    else:
        if status == '해당':
            same = ctx['same']
            values['prior_gifts_same_donor'] = same['합계']
            deductions = [engine.num(p.공제액) for p in in_window_same(g, key)]
            if all(x is not None for x in deductions):
                values['prior_deduction_same_donor'] = sum(deductions)
            else:
                missing.append('prior_deduction_same_donor')
            missing += ['prior_gift_tax_paid', 'prior_tax_base_same_donor']
        dgroup = ctx['dgroups'][0] if ctx['dgroups'] else None
        if dgroup and dgroup['10년_기사용'] != '미확인':
            same_part = values.get('prior_deduction_same_donor', 0) if status == '해당' else 0
            values['prior_deduction_used'] = max(dgroup['10년_기사용'] - same_part, 0)
        elif dgroup:
            missing.append('prior_deduction_used')
    g09 = ctx['g09']['상태']
    if g09 == '해당':
        values['marriage_birth'] = True
        if ctx['marriage'] and not ctx['marriage']['unknown']:
            values['marriage_birth_used'] = ctx['marriage']['used']
        else:
            missing.append('marriage_birth_used')
    elif g09 == '판단필요':
        missing.append('marriage_birth')
    if ctx['g10'] == '해당가능':
        values['generation_skip'] = True
    elif ctx['g10'] == '판단필요':
        missing.append('generation_skip')
    kin = g.증여자.기타친족
    if rel == '기타친족':
        if kin is not None:
            values['kin_type'], values['kin_degree'] = kin.구분, kin.촌수  # 범위 안팎 모두 아는 값은 그대로 넘긴다
        else:
            missing += ['kin_type', 'kin_degree']
    debts = ctx['debts']
    if debts:
        known = [engine.num(d.금액) for d in debts]
        if all(x is not None for x in known) and not (ctx['presumption'] and any(d.증빙 != '있음' for d in debts)):
            values['assumed_debt'] = sum(known)
        else:
            missing.append('assumed_debt')
    filed_value(g, values, missing)
    return draft('gift_tax', values, missing, caution, not unsupported, ctx['blockers'])


def filed_value(g, values, missing):
    """Upstage filed 기본값(true)을 미확인에 쓰지 않는다: 신고여부를 입력해야 넘긴다."""
    if g.신고여부 == '기한내신고':
        values['filed'] = True
    elif g.신고여부 == '기한후신고·미신고':
        values['filed'] = False
    else:
        missing.append('filed')


def valuations(g, unsupported=False):
    """재산별 평가 호출로 나눈다. 한 호출에 여러 재산을 합치거나 마지막 값으로 덮어쓰지 않는다."""
    out = []
    real = [(i, a) for i, a in enumerate(g.재산, 1) if a.종류 in engine.REAL]
    for i, a in real:
        values = {'kind': '증여', 'valuation_date': g.증여일.isoformat()}
        missing, caution, blockers = [], [f'재산 {i}번({a.종류}) 평가 호출: 재산마다 따로 호출하고 평가액을 합산한 값을 gift_tax의 gift_value에 넣는다'], []
        if unsupported:
            caution.append(CALC_UNSUPPORTED_2027 + ': 평가 도구도 증여일 2026-12-31까지만 받으므로 호출할 수 없음')
            blockers.append(CALC_UNSUPPORTED_2027)
        if a.가액_자료 == '기준시가' and isinstance(a.가액, int):
            values['supplementary_value'] = a.가액
        elif a.가액_자료 in VALUATION_KIND and isinstance(a.가액, int):
            values['market_values'] = [{'대상': '해당재산', '종류': VALUATION_KIND[a.가액_자료], '가액': a.가액}]
            missing += ['supplementary_value', 'market_values[].날짜']
        elif a.가액_자료 == '유사매매' and isinstance(a.가액, int):
            values['market_values'] = [{'대상': '유사재산', '종류': '매매', '가액': a.가액}]
            missing += ['supplementary_value', 'market_values[].날짜']
        else:
            missing.append('supplementary_value')
        secured, deposit, undetermined = [], None, False
        for d in g.인수채무:
            if d.재산번호 is not None:
                mine = d.재산번호 == i
            else:
                mine = len(g.재산) == 1
                undetermined = undetermined or not mine
            if not mine:
                continue
            if d.종류 == '임대보증금':
                if isinstance(d.금액, int):
                    deposit = (deposit or 0) + d.금액
                else:
                    missing.append('lease.임대보증금')
                continue
            if d.종류 in ('개인', '국가지자체') and d.담보 != '담보':
                if d.담보 == '미확인':
                    missing.append('secured_debt(담보 여부)')
                    blockers.append(f'{d.종류} 채무가 이 재산의 담보인지 미확인: 담보 특례 평가를 생략하지 않음(인수채무[].담보)')
                continue  # 무담보
            if isinstance(d.금액, int) and isinstance(d.채권최고액, int):
                secured.append({'채권최고액': d.채권최고액, '채무액': d.금액})
            else:
                missing.append('secured_debt[].채권최고액·채무액')
        if secured:
            values['secured_debt'] = secured
        if deposit is not None or isinstance(a.연간임대료, int):
            lease = {}
            if isinstance(a.연간임대료, int):
                lease['연간임대료'] = a.연간임대료
            else:
                missing.append('lease.연간임대료')
            if deposit is not None:
                lease['임대보증금'] = deposit  # 임대보증금은 lease에만 넣어 담보채권액에 이중 합산하지 않는다
            values['lease'] = lease
        if undetermined:
            missing.append('secured_debt')
            blockers.append('재산이 여럿이라 인수채무가 어느 재산의 담보·임대보증금인지 알 수 없음(인수채무[].재산번호 필요)')
        out.append(draft('inheritance_gift_valuation', values, missing, caution, blockers=blockers, 재산번호=i))
    return out


def nominee(g, caution, unsupported):
    scope = [a for a in g.재산 if a.명의 == '타인' and a.종류 in engine.REGISTERED] or [a for a in g.재산 if a.종류 in engine.REGISTERED]
    values, missing = {}, []
    amounts = [a.가액 for a in scope]
    if amounts and all(isinstance(x, int) for x in amounts):
        values['asset_value'] = sum(amounts)
    else:
        missing.append('asset_value')
    n = g.명의신탁
    if n and n.명의개서해태 and n.소유권취득일:
        values['trust_type'], values['acquisition_date'] = '명의개서해태', n.소유권취득일.isoformat()
    elif n and n.등기일:
        values['trust_type'], values['deemed_gift_date'] = '타인명의', n.등기일.isoformat()
    else:
        missing += ['trust_type', 'deemed_gift_date 또는 acquisition_date']
    filed_value(g, values, missing)
    return draft('nominee_gift_tax', values, missing, [*caution, 'nominee_kind는 입력하지 않음(Upstage 기본값 개인: 수증자가 개인일 때만 해당)'], not unsupported)


def tool_name(calc):
    return calc.도구.removeprefix(TOOL_PREFIX)


def compare(g, ctx, calcs, paths=()):
    """외부계산 입력과 이번 사례만 대조한다. 도구별 입력 스키마에 맞춰 대조하며 값을 다시 계산하거나 고치지 않는다."""
    rows, unknown = [], []
    pivot = next((p.get('의제일_후보') for p in paths if p['규칙'] == 'G08'), None)
    for calc in calcs:
        name = tool_name(calc)
        if calc.도구버전 != UPSTAGE_VERSION:
            unknown.append(f'외부계산 {calc.도구}: 도구버전 {calc.도구버전 or "미입력"}은 매핑 기준 버전({UPSTAGE_VERSION})과 다름; 필드 의미 차이 미확인')
        inp = calc.입력
        expected = {}
        if name == 'gift_tax':
            expected['gift_date'] = g.증여일.isoformat()
            if ctx['g03'] != '판단필요':
                expected['relation'] = g.증여자.관계
            if ctx['minor'] is not None:
                expected['recipient_minor'] = ctx['minor']
            if ctx['g02'] == '해당' and not ctx['edge']:
                expected['prior_gifts_same_donor'] = ctx['same']['합계']
            elif ctx['g02'] == '해당없음' and g.과거증여 is not None:
                expected['prior_gifts_same_donor'] = 0
            if ctx['g09']['상태'] == '해당':
                expected['marriage_birth'] = True
            elif ctx['g09']['상태'] == '해당없음':
                expected['marriage_birth'] = False
            if ctx['g10'] == '해당가능':
                expected['generation_skip'] = True
            elif ctx['g10'] == '해당없음':
                expected['generation_skip'] = False
            gd = inp.get('gift_date')
        elif name == 'nominee_gift_tax':
            if pivot:
                expected['deemed_gift_date'] = pivot if inp.get('trust_type', '타인명의') == '타인명의' else None
            scope = [a.가액 for a in g.재산 if a.종류 in engine.REGISTERED]
            if scope and all(isinstance(x, int) for x in scope):
                expected['asset_value'] = sum(scope)
            expected = {k: v for k, v in expected.items() if v is not None}
            gd = inp.get('deemed_gift_date')
        elif name == 'inheritance_gift_valuation':
            expected['kind'] = '증여'
            expected['valuation_date'] = g.증여일.isoformat()
            gd = inp.get('valuation_date')
        else:
            rows.append({'항목': name, '사례값': None, '외부입력값': None, '판정': '대조 미지원 도구'})
            continue
        for field, case_value in expected.items():
            if field not in inp:
                rows.append({'도구': name, '항목': field, '사례값': case_value, '외부입력값': None, '판정': '외부입력에 없음'})
            else:
                rows.append({'도구': name, '항목': field, '사례값': case_value, '외부입력값': inp[field],
                             '판정': '일치' if inp[field] == case_value else '불일치'})
        if calc.호출일 and gd and name != 'nominee_gift_tax' and gd != g.증여일.isoformat():
            unknown.append(f'외부계산 {calc.도구}: 입력 {"gift_date" if name == "gift_tax" else "valuation_date"}({gd})가 사례 증여일({g.증여일.isoformat()})과 다름')
    return rows, unknown
