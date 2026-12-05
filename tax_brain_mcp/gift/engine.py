"""쟁점 분기. 세액·과세표준·공제액·평가액은 계산하지 않는다. 사실판단(조세회피목적·정당한 사유)은 판단필요로만 둔다."""
from datetime import date, timedelta

from . import deadlines as dl
from .evidence import CALC_UNSUPPORTED_2027, FIRST_SUPPORTED, FIRST_UNSUPPORTED, LOW_PRICE_SCOPE, rule_start, rules

S = '상속세 및 증여세법'
REAL = ('토지', '건물', '아파트')
REGISTERED = ('상장주식', '비상장주식')  # 권리의 이전·행사에 등기등(명의개서 포함)이 필요한 재산으로 이 도구가 확정하는 종류
FLOOR = date(2016, 9, 1)  # 보유 시행본(2016-09-01 시행) 이전 증여는 모든 규칙이 미확인
EXCLUDED_FROM_MARRIAGE_BIRTH = ('저가양수', '고가양도', '양도(배우자등)', '취득자금', '채무상환', '명의신탁')
MONEY = ('현금', '예금')
PARENT_GROUP = {'부': '부·모', '모': '부·모', '계부': '부·모', '계모': '부·모',
                '조부': '조부·조모', '조모': '조부·조모', '외조부': '외조부·외조모', '외조모': '외조부·외조모'}
LINEAL_UP = {'부', '모', '계부', '계모', '조부', '조모', '외조부', '외조모'}
GRAND = {'조부', '조모', '외조부', '외조모'}
LIMITS = {'배우자': 600_000_000, '직계존속': 50_000_000, '직계비속': 50_000_000, '기타친족': 10_000_000}
MARRIAGE_BIRTH_LIMIT = 100_000_000
KIN_RANGE = {True: {'혈족': 4, '인척': 3}, False: {'혈족': 6, '인척': 4}}  # key: 증여일이 2025-03-14 이후인가
KIN_CHANGE = date(2025, 3, 14)
RULE = {r['규칙']: r for r in rules()}


def cites(rule, only=None):
    return [list(c) for c in RULE[rule]['근거'] if only is None or only(c)]


def entry(rule, status, reason, **extra):
    return {'규칙': rule, '이름': RULE[rule]['이름'], '상태': status, '이유': reason, '근거': cites(rule), **extra}


def question(id_, text, why, rule):
    return {'id': id_, '질문': text, '왜': why, '근거': cites(rule)}


def evidence(id_, item, why, rule, state='필요'):
    return {'id': id_, '자료': item, '왜': why, '상태': state, '근거': cites(rule)}


def num(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def donor_label(g):
    return g.증여자.세부관계 or g.증여자.관계


def donor_group(label):
    return PARENT_GROUP.get(label, label)


def deduction_class(label):
    if label in LINEAL_UP:
        return '직계존속'
    if label == '배우자':
        return '배우자'
    return None


def adult_date(birth):
    return dl.years_after(birth, 19)


def is_minor(g):
    birth = g.수증자.생년월일
    return None if birth is None else g.증여일 < adult_date(birth)


def window(gift_date, prior_date):
    """10년 이내 판정: 'in' | 'edge'(정확히 10년 전 같은 날) | 'out'. 경계일 포함 여부는 법 원문만으로 확정하지 않는다."""
    edge = dl.years_after(gift_date, -10)
    return 'in' if prior_date > edge else 'edge' if prior_date == edge else 'out'


def two_year(gift_date, anchor, both_sides):
    """혼인: 전후 2년, 출생·입양: 부터 2년. 기준일에서 정확히 2년 떨어진 날은 경계(판단필요)."""
    after = dl.years_after(anchor, 2)
    before = dl.years_after(anchor, -2) if both_sides else anchor
    if both_sides:
        if before < gift_date < after:
            return 'in'
        return 'edge' if gift_date in (before, after) else 'out'
    if anchor <= gift_date < after:
        return 'in'
    return 'edge' if gift_date == after else 'out'


# ---- 합산(G02)·공제(G03) -------------------------------------------------

def aggregate(g):
    current = donor_group(donor_label(g))
    exempt = g.거래형태 in ('취득자금', '채무상환', '명의신탁')
    priors = g.과거증여
    groups, unknown_amount = {}, False
    for p in priors or []:
        key = donor_group(p.증여자)
        row = groups.setdefault(key, {'그룹': key, '이번증여와_동일인': key == current, '포함증여': [], '경계증여': [],
                                      '합계': 0, '합계_경계포함': 0, '가액미확인': False})
        w = window(g.증여일, p.증여일)
        if w == 'out':
            continue
        label = f'{p.증여일.isoformat()} {p.증여자}'
        amount = num(p.가액)
        if amount is None:
            row['가액미확인'] = True
        row['경계증여' if w == 'edge' else '포함증여'].append(label)
        if w == 'in':
            row['합계'] += amount or 0
        row['합계_경계포함'] += amount or 0
    for row in groups.values():
        row['기준'] = '법47② 동일인(직계존속이면 그 배우자 포함), 증여일 전 10년 이내'
    same = groups.get(current)
    if priors is None:
        status, reason = '판단필요', '과거 증여 입력 없음: 10년 이내 같은 증여자 증여 여부를 확인해야 함'
    elif exempt and g.증여일 < date(2022, 1, 1):
        status, reason = '판단필요', '이번 증여재산이 법47①의 합산배제증여재산인지는 증여일 시점 법47① 목록(법45·법45조의2 포함은 2019-01-01·2022-01-01 개정)이 미확인: 2022-01-01 이후 시행본만 확인함'
    elif exempt:
        status, reason = '해당없음', '이번 증여재산은 법47①의 합산배제증여재산(법45·법45조의2)이라 합산하지 않음'
    elif same is None or not (same['포함증여'] or same['경계증여']):
        status, reason = '해당없음', '10년 이내 같은 증여자 증여 없음'
    elif same['가액미확인']:
        status, reason = '판단필요', '같은 증여자의 10년 이내 증여 중 가액 미확인이 있음'
    elif same['합계'] >= 10_000_000:
        status, reason = '해당', '10년 이내 같은 증여자 증여 합계가 1천만원 이상'
    elif same['합계_경계포함'] >= 10_000_000:
        status, reason = '판단필요', '정확히 10년 전 같은 날 증여를 포함해야 1천만원 이상이 됨: 경계일 포함 여부는 법 원문만으로 확정하지 않음'
    else:
        status, reason = '해당없음', '10년 이내 같은 증여자 증여 합계가 1천만원 미만'
    return groups, same, status, reason


def deduction_groups(g, aggregate_groups):
    cls = {'배우자': '배우자', '직계존속': '직계존속', '직계비속': '직계비속', '기타친족': '기타친족'}.get(g.증여자.관계)
    if cls is None:
        return [], None
    used, unknown, listed = 0, g.과거증여 is None, []
    for p in g.과거증여 or []:
        pclass = p.공제구분
        w = window(g.증여일, p.증여일)
        if w == 'out' or pclass in ('혼인출산', '혼인', '출산'):
            continue
        if pclass in (None, '미확인'):
            # 공제 구분을 모르는 공제는 일반 공제로 추정하지 않는다(0원이면 영향 없음).
            if num(p.공제액) != 0:
                unknown = True
            continue
        if pclass != cls:
            continue
        listed.append(f'{p.증여일.isoformat()} {p.증여자}' + (' (경계)' if w == 'edge' else ''))
        amount = num(p.공제액)
        if amount is None or w == 'edge':
            unknown = True  # 경계일 증여의 공제 귀속은 확정하지 않는다
        else:
            used += amount
    minor = is_minor(g)
    limit = LIMITS.get(cls)
    if cls == '직계존속' and minor is True:
        limit = 20_000_000
    row = {'그룹': cls, '10년_기사용': '미확인' if unknown else used, '포함증여': listed,
           '한도': limit if not (cls == '직계존속' and minor is None) else {'성년': 50_000_000, '미성년': 20_000_000},
           '기준': '법53 본문(수증자가 10년 이내 공제받은 금액, 법53조의2 공제 제외). 법47② 합산그룹과 별도'}
    return [row], unknown


# ---- 규칙별 ---------------------------------------------------------------

def review(g, today):
    paths, qs, evs, judge, mapping_ctx = [], [], [], [], {}
    d = g.증여일
    rel = g.증여자.관계
    label = donor_label(g)
    kinds = {a.종류 for a in g.재산}
    after_2027 = d >= FIRST_UNSUPPORTED
    reasons = []
    if g.수증자.거주자 is False:
        reasons.append('비거주자 수증: 이 도구는 거주자 수증자만 다룸(법4의2①2호)')
    if g.특수유형:
        reasons.append('자본거래·신탁이익·보험금·법인 관련 의제 유형: ' + ', '.join(g.특수유형))
    if d < FIRST_SUPPORTED:
        reasons.append('증여일이 2016-01-01 이전')
    if reasons:
        out = entry('G13', '해당', '범위 밖: ' + '; '.join(reasons))
        return {'오류': '범위 밖', '범위밖_사유': reasons, '경로': [out],
                '연결후보': ['korean-tax law_article / find_article로 해당 조문을 직접 확인(법33·34·38~41의5·45의3~5, 법4의2)',
                           'korean-tax-calc find_tool로 해당 유형의 계산 도구 탐색'],
                '질문': [], '증빙': [], '판단필요': []}, None
    if g.수증자.거주자 is None:
        qs.append(question('Q-거주자-01', '수증자가 거주자인가요?', '비거주자 수증은 이 도구의 범위 밖(법4의2)', 'G13'))
    # G13
    if after_2027:
        paths.append(entry('G13', '해당', '범위 밖(부분 지원): ' + CALC_UNSUPPORTED_2027 + '. 아래 분기·증빙·일정은 제공하지만 세액 계산 도구를 호출할 수 없음'))
    else:
        paths.append(entry('G13', '해당없음', '거주자 수증자, 증여일 2016-01-01~2026-12-31, 본 도구 대상 유형'))
    # G01
    deal = g.거래형태
    if deal == '무상':
        paths.append(entry('G01', '해당', '무상 이전: 증여재산가액은 증여일 현재 시가(평가는 Upstage inheritance_gift_valuation)'))
    elif deal == '부담부':
        paths.append(entry('G01', '해당', '부담부증여의 증여 부분: 시가 평가 필요(G04 참조)'))
    elif deal == '미확인':
        paths.append(entry('G01', '판단필요', '거래형태 미확인'))
        qs.append(question('Q-거래-01', '재산을 어떤 방식으로 받았나요(무상·부담부·저가양수·취득자금 등)?', '쟁점 경로 분기', 'G01'))
    else:
        paths.append(entry('G01', '해당없음', f'거래형태={deal}: 일반 무상 증여 경로가 아님'))
    if deal in ('무상', '부담부'):
        evs.append(evidence('E-시가-01', '시가 확정 자료(매매·감정·수용·경매·공매 가액 또는 유사재산 매매가, 평가기간 증여일 전 6개월~후 3개월)',
                            '법60① 평가기준일 현재 시가', 'G01'))
        qs.append(question('Q-시가-01', '평가기간(증여일 전 6개월~후 3개월) 안의 매매·감정·경매·공매 가액이 있나요?', '법60① 시가 우선', 'G01'))
    # G02·G03
    groups, same, status, reason = aggregate(g)
    paths.append(entry('G02', status, reason))
    if g.과거증여 is None:
        qs.append(question('Q-합산-01', '증여일 전 10년 이내에 같은 사람(직계존속이면 그 배우자 포함)에게서 받은 증여가 있나요? 없으면 과거증여를 빈 목록으로 보내세요.',
                           '법47② 동일인 합산', 'G02'))
    if status in ('해당', '판단필요') and g.과거증여:
        evs.append(evidence('E-합산-01', '과거 증여세 신고서·결정서(당시 과세가액·과세표준·산출세액·납부세액)', '법47② 합산과 법58 납부세액공제 입력에 필요', 'G02'))
        qs.append(question('Q-합산-02', '합산할 과거 증여의 당시 신고서(과세표준·산출세액)를 확보할 수 있나요?', 'Upstage gift_tax prior_gift_tax_paid·prior_tax_base_same_donor 입력', 'G02'))
    dgroups, dunknown = deduction_groups(g, groups)
    paths.append(entry('G03', '해당' if dgroups else '해당없음',
                       f'공제 구분 {dgroups[0]["그룹"]}별 10년 한도(법53)' if dgroups else '관계가 기타(공제 구분 없음)'))
    if dunknown:
        qs.append(question('Q-공제-01', '10년 이내에 같은 공제 구분(직계존속·배우자 등)으로 이미 받은 증여재산공제액은 얼마인가요?', '법53 본문 10년 한도(증여자가 달라도 같은 구분이면 합산)', 'G03'))
    # 사실혼·계부계모
    if rel == '직계존속' and label in ('계부', '계모'):
        mar = g.증여자.수증자_부모와의_혼인
        if mar == '혼인중':
            paths[-1]['이유'] += '; 계부·계모는 수증자 직계존속과 혼인 중인 배우자로 직계존속 공제 구분'
        else:
            paths[-1]['상태'] = '판단필요'
            paths[-1]['이유'] += ('; 계부·계모가 수증자 부모와 사실혼이면 법53 2호의 직계존속(혼인 중 배우자, 사실혼 제외)에 해당하지 않음'
                                  if mar == '사실혼' else '; 계부·계모가 수증자 부모와 혼인 중인지 미확인(법53 2호는 사실혼 제외)')
            qs.append(question('Q-계부모-01', '계부·계모가 수증자의 부모와 법적으로 혼인 중인가요(사실혼 제외)?', '법53 2호 직계존속 범위', 'G03'))
    if rel == '직계존속' and label == '사실혼':
        paths[-1]['상태'] = '판단필요'
        paths[-1]['이유'] += '; 사실혼 배우자는 법53 2호 직계존속에 포함되지 않음'
    # G03a
    kin_entry = None
    if rel == '기타친족':
        kin = g.증여자.기타친족
        new_rule = d >= KIN_CHANGE
        tag = '제4호@20250314' if new_rule else '제4호@20250313'
        c = [S, '제53조', tag]
        if kin is None:
            kin_entry = {**entry('G03a', '판단필요', '기타친족의 구분·촌수 미입력'), '근거': [c]}
            qs.append(question('Q-기타친족-01', '증여자가 수증자의 혈족인가요 인척인가요, 몇 촌인가요?', '법53 4호 범위(증여일 2025-03-14 전후로 다름)', 'G03a'))
        else:
            limit = KIN_RANGE[new_rule][kin.구분]
            inside = kin.촌수 <= limit
            kin_entry = {**entry('G03a', '해당' if inside else '해당없음',
                                 f'증여일 {"2025-03-14 이후" if new_rule else "2025-03-14 전"}: {kin.구분} {limit}촌 이내만 법53 4호 공제 구분 '
                                 f'({kin.구분} {kin.촌수}촌: {"범위 안" if inside else "범위 밖이라 공제 구분 없음"})'),
                         '근거': [c]}
        paths.append(kin_entry)
    # G04
    debts = g.인수채무
    presumption = rel in ('배우자', '직계존속', '직계비속')
    if deal == '부담부' or debts:
        rows = []
        for i, debt in enumerate(debts, 1):
            proved = debt.증빙 == '있음'
            if debt.종류 == '금융기관':
                doc, why = '금융기관 부채증명서(채무잔액·채무자 확인)', '영36②→영10①1호'
            elif debt.종류 == '국가지자체':
                doc, why = '국가·지방자치단체에 대한 채무임을 확인할 수 있는 서류', '영36②→영10①1호'
            elif debt.종류 == '임대보증금':
                doc, why = '임대차계약서·임대보증금 수령 및 반환 의무 입증자료', '영36①(증여자가 임대한 경우의 임대보증금), 영36②→영10①'
            else:
                doc, why = '채무부담계약서·채권자확인서·담보설정 및 이자지급 증빙', '영36②→영10①2호'
            evs.append(evidence(f'E-부담-{i:02}', doc, why, 'G04', '제출됨' if proved else '필요'))
            if presumption and not proved:
                note = '배우자·직계존비속 간 부담부증여: 채무 인수가 인정되지 않은 것으로 추정(법47③), 영10① 증명서류가 필요'
            elif presumption:
                note = '증빙 있음 입력: 법47③ 단서의 객관적 인정(영36②→영10①) 해당 여부는 서류 확인 후 판단'
            else:
                note = '배우자·직계존비속 간이 아님: 법47③ 추정 대상이 아님'
            rows.append({'채무': debt.종류, '증빙': debt.증빙, '추정': note})
        paths.append(entry('G04', '해당' if debts else '판단필요',
                           '인수채무 입력 있음' if debts else '거래형태는 부담부이나 인수채무 입력 없음',
                           채무별=rows, 양도소득세='부담부증여 중 채무 인수분은 양도로 보아 양도소득세를 별도 검토해야 함(이 도구는 계산 안 함, 미반영)'))
        evs.append(evidence('E-부담-90', '양도소득세 검토 자료(취득 당시 계약서·취득가액·보유기간 증빙)',
                            '부담부증여의 양도 부분 양도소득세·취득세는 이 도구가 계산하지 않음: 별도 검토', 'G04'))
        if not debts:
            qs.append(question('Q-부담-01', '수증자가 떠안는 채무(금융기관 대출·임대보증금 등)의 종류와 금액은?', '법47①③ 인수채무', 'G04'))
    else:
        paths.append(entry('G04', '해당없음', '인수채무 없음'))
    # G05
    paths.append(g05(g, qs, evs))
    # G06
    if deal == '양도(배우자등)' or g.재양도_3년내:
        spouse_kin = rel in ('배우자', '직계존속', '직계비속')
        status = '해당' if deal == '양도(배우자등)' and spouse_kin else '해당가능'
        paths.append(entry('G06', status, '배우자·직계존비속에게 양도한 재산은 증여로 추정(법44①)' if status == '해당' else
                           '특수관계인 경유 3년 내 재양도(법44②) 또는 양도 상대방이 배우자·직계존비속인지 미확인'))
        evs.append(evidence('E-양도-01', '대가를 지급한 사실이 입증되는 자료(계좌이체 내역, 소득 신고·상속·수증 신고 자료, 소유재산 처분대금)',
                            '영33③: 대가 지급이 입증되면 증여추정 제외', 'G06'))
        qs.append(question('Q-양도-01', '경매·공매·증권시장 거래 등 법44③ 제외 사유에 해당하나요? 대가는 계좌로 지급했나요?', '법44③·영33', 'G06'))
        if g.대가 and g.대가.지급증빙 in ('없음', '현금'):
            paths[-1]['이유'] += f'; 대가 지급증빙={g.대가.지급증빙}(영33③ 입증이 어려울 수 있음)'
    else:
        paths.append(entry('G06', '해당없음', '배우자등 양도 거래 아님'))
    # G07
    paths.append(g07(g, qs, evs))
    # G08
    paths.append(g08(g, qs, evs, judge))
    # G09
    g09, marriage_ctx = g09_rule(g, qs, evs)
    paths.append(g09)
    # G10
    paths.append(g10(g, qs, judge))
    # G11
    paths.append(g11(g, qs))
    # G12
    legal, due_roll = dl.filing_roll(d)
    rate = report_credit_rate(d)
    due_text = (f'증여세 신고·납부 기한 {due_roll.date.isoformat()}(증여일이 속한 달의 말일 {legal.isoformat()}부터 3개월, 휴일이면 다음 평일)'
                + ('' if due_roll.confirmed else '; 공휴일 표가 없는 해를 지나 가장 이른 가능 날짜이며 더 늦어질 수 있음') if due_roll.date
                else f'증여세 신고·납부 법정 말일 {legal.isoformat()}(보유한 공휴일 규정 시행본 이전이라 휴일 연장 후 기한은 확정하지 않음)')
    paths.append(entry('G12', '해당', due_text + '; '
                       + (f'기한 내 신고하면 신고세액공제 {rate}% 적용(증여일 시점 법69②, 금액은 Upstage가 계산)' if rate
                          else '신고세액공제율은 증여일 시점 법69② 미확인')))
    paths = [gate(p, d) for p in paths]
    ctx = {'groups': groups, 'same': same, 'g02': status_of(paths, 'G02'), 'dgroups': dgroups, 'kin': kin_entry and next(p for p in paths if p['규칙'] == 'G03a'),
           'g03': status_of(paths, 'G03'), 'g04': status_of(paths, 'G04'), 'g09': next(p for p in paths if p['규칙'] == 'G09'), 'marriage': marriage_ctx,
           'g10': status_of(paths, 'G10'), 'g08': status_of(paths, 'G08'), 'minor': is_minor(g),
           'debts': debts, 'presumption': presumption, 'edge': has_edge(groups, g), 'rate': rate}
    ctx['blockers'] = blockers(g, ctx)
    for item in ctx['blockers']:
        if item['질문'] and item['질문'] not in {x['id'] for x in qs}:
            qs.append(question(item['질문'], item['질문문'], '미확인 값은 Upstage 입력에 기본값으로 채우지 않는다', 'G02'))
    result = {'경로': paths, '합산그룹': [group_view(r) for r in groups.values()], '공제그룹': dgroups, '증빙': evs,
              '질문': qs, '판단필요': judge}
    return result, ctx


report_credit_rate = dl.report_credit_rate


def gate(path, d):
    """규칙의 검증시작일 이전 증여일이면 적극 판정하지 않고 미확인으로 바꾼다. G13(범위)은 제외."""
    start = rule_start(path['규칙'])
    if path['규칙'] == 'G13' or d >= start:
        return path
    if path['규칙'] == 'G09' and d >= FLOOR:
        return path
    return {**{k: v for k, v in path.items() if k in ('규칙', '이름', '근거')}, '상태': '판단필요', '미확인': True,
            '이유': f'증여일({d.isoformat()}) 시점 시행본의 이 규칙은 미확인: 보유 규칙은 {start.isoformat()} 이후 시행본만 확인함. 적극 판정하지 않음'}


def has_edge(groups, g):
    return any(row['경계증여'] for row in groups.values())


def blockers(g, ctx):
    """Upstage gift_tax를 호출하면 기본값(0·false·직계존속)이 결과를 바꾸는 미확인 값. 있으면 호출가능=false."""
    out = []

    def add(reason, qid=None, text=None):
        out.append({'사유': reason, '질문': qid, '질문문': text})
    if g.신고여부 == '미확인':
        add('신고여부 미확인: Upstage filed 기본값(true)을 대신 채우지 않음', 'Q-신고-01', '법정신고기한 내에 신고했나요(또는 신고할 예정인가요)? 신고여부를 기한내신고 또는 기한후신고·미신고로 보내세요.')
    if g.수증자.거주자 is not True:
        add('수증자 거주자 여부 미확인: 거주자 공제를 적용하는 계산으로 연결하지 않음', 'Q-거주자-01', '수증자가 거주자인가요?')
    if ctx['g04'] == '판단필요':
        add('G04 판단필요: 부담부증여의 인수채무가 확인되지 않아 assumed_debt를 0으로 둘 수 없음', 'Q-부담-01', '수증자가 떠안는 채무(금융기관 대출·임대보증금 등)의 종류와 금액은? 채무가 없으면 거래형태를 무상으로 보내세요.')
    if g.과거증여 is None:
        add('과거증여 미확인(합산·공제 사용액·혼인출산 사용액을 0으로 채울 수 없음)', 'Q-합산-01',
            '증여일 전 10년 이내에 같은 사람(직계존속이면 그 배우자 포함)에게서 받은 증여가 있나요? 없으면 과거증여를 빈 목록으로 보내세요.')
    for rule, key in (('G02', 'g02'), ('G09', None), ('G10', 'g10'), ('G03', 'g03')):
        status = ctx['g09']['상태'] if rule == 'G09' else ctx[key]
        if status == '판단필요':
            add(f'{rule} 판단필요: 결과를 바꾸는 값이라 확정해 넘기지 않음')
    if ctx['kin'] is not None and ctx['kin']['상태'] == '판단필요':
        add('G03a 판단필요')
    if ctx['dgroups'] and ctx['dgroups'][0]['10년_기사용'] == '미확인':
        add('같은 공제 구분의 10년 이내 기사용 공제액 미확인', 'Q-공제-01', '10년 이내에 같은 공제 구분으로 이미 받은 증여재산공제액은 얼마인가요?')
    if ctx['edge']:
        add('정확히 10년 전 같은 날의 증여가 있어 합산·공제 귀속을 확정하지 않음', 'Q-경계-01',
            '정확히 10년 전 같은 날 받은 증여를 합산 대상에 포함해야 하는지 세무사 확인이 필요합니다. 포함 여부를 정했나요?')
    if ctx['minor'] is None and g.증여자.관계 in ('직계존속',):
        add('수증자 생년월일 미입력: 미성년 여부(공제한도·할증)를 false로 채울 수 없음', 'Q-수증자-01', '수증자의 생년월일은 언제인가요?')
    if ctx['presumption'] and any(x.증빙 != '있음' for x in ctx['debts']):
        add('배우자·직계존비속 간 인수채무에 증빙이 없어 법47③ 추정 여부가 미확정: assumed_debt를 확정하지 않음', 'Q-부담-02',
            '인수채무의 영10① 증명서류(부채증명서·계약서 등)를 확보했나요?')
    if any(x.금액 in (None, '미확인') for x in ctx['debts']):
        add('인수채무 금액 미확인', 'Q-부담-01', '수증자가 떠안는 채무의 종류와 금액은?')
    return out


def status_of(paths, rule):
    return next(p['상태'] for p in paths if p['규칙'] == rule)


def group_view(row):
    out = {k: v for k, v in row.items() if k not in ('가액미확인',)}
    if row['가액미확인']:
        out['합계'] = '미확인'
    return out


def g05(g, qs, evs):
    deal = g.거래형태
    if deal not in ('저가양수', '고가양도'):
        return entry('G05', '해당없음', '저가양수·고가양도 거래 아님', 범위=LOW_PRICE_SCOPE)
    market, pay = num(g.시가), num(g.대가.지급액) if g.대가 else None
    related = g.특수관계
    base = dict(범위=LOW_PRICE_SCOPE,
                특수관계_갈래='특수관계인 간(법35①, 영26②): 기준금액은 시가 30%와 3억원 중 적은 금액',
                비특수관계_갈래='특수관계인 아님(법35②, 영26③④): 거래 관행상 정당한 사유가 없고 차액이 시가 30% 이상일 때만 대상(3억원 차감)',
                제외='법35③: 대가가 법인세법상 시가에 해당하는 등 법35③의 요건을 충족하면 법35①②를 적용하지 않음(거짓·부정한 방법은 제외 불가). 요건 문구는 증여일 시점 본으로 확인해야 하며 2016 시행본은 개인과 법인 간 거래로서 법인세법 제52조② 시가에 해당하고 그 법인 거래에 같은 조 ①이 적용되지 않는 경우, 현행은 법인세법 제52조①·소득세법 제101조①이 적용되지 않는 경우(2022-01-01·2026-01-01 개정)',
                구분='양도소득세 부당행위계산(소득세법 제101조)과는 다른 규칙')
    evs += [evidence('E-저가-01', '시가 자료(감정평가서·매매사례·기준시가)', '법35 기준금액 비교의 기초', 'G05'),
            evidence('E-저가-02', '특수관계 여부 확인 자료(가족관계증명서 등)', '특수관계 여부로 법35① 또는 ② 갈래가 갈림', 'G05'),
            evidence('E-저가-03', '대가 지급 증빙(계약서, 계좌이체 내역)', '대가와 시가의 차액 확인', 'G05'),
            evidence('E-저가-04', '양수일·양도일 판단 자료(대금 청산일, 소유권 이전 등기·인도일)', '법35④·영26: 증여일(양수·양도일) 판단', 'G05'),
            evidence('E-저가-05', '거래 관행상 정당한 사유를 뒷받침하는 자료(거래 경위, 가격 결정 근거)', '비특수관계 거래(법35②)는 정당한 사유 없는 경우에만 대상', 'G05')]
    qs.append(question('Q-저가-01', '시가와 대가는 얼마이고 거래 상대방이 특수관계인인가요?', '법35①② 갈래 분기(계산하지 않음)', 'G05'))
    qs.append(question('Q-저가-02', '거래 상대방이 법인이고 그 법인 거래에 법인세법상 시가(제52조) 규정이 적용되는 거래라서 법35③으로 제외되는지, 증여일 시점 법35③ 요건과 함께 확인했나요?', '법35③ 요건(시점별 문구가 다름)', 'G05'))
    qs.append(question('Q-저가-03', '대금 청산일과 소유권 이전 등기·인도일은 언제인가요? 비특수관계라면 가격 차이에 거래 관행상 정당한 사유가 있나요?', '법35④·영26 양수일 판단, 법35② 정당한 사유', 'G05'))
    if market is None or pay is None:
        return entry('G05', '판단필요', f'시가 또는 대가 미입력: 기준금액 비교를 하지 않음 ({LOW_PRICE_SCOPE})', **base)
    diff = abs(market - pay)
    wrong_way = (pay > market) if deal == '저가양수' else (pay < market)
    if wrong_way or diff == 0:
        return entry('G05', '해당없음', f'{deal}에 해당하는 방향의 차액이 없음 ({LOW_PRICE_SCOPE})', **base)
    # 특수관계 기준금액 = min(시가 30%, 3억). 차액이 기준금액 이상인지만 비교한다(증여재산가액은 계산하지 않음).
    special_ok = diff >= 300_000_000 if market * 30 > 300_000_000 * 100 else diff * 100 >= market * 30
    plain_ok = diff * 100 >= market * 30
    if related is True:
        status, why = ('해당가능', '특수관계인 간: 차액이 기준금액(시가 30%와 3억원 중 적은 금액) 이상') if special_ok else ('해당없음', '특수관계인 간: 차액이 기준금액 미만')
    elif related is False:
        status, why = ('해당가능', '비특수관계: 차액이 시가 30% 이상(정당한 사유 없는 경우만 대상 — 판단필요)') if plain_ok else ('해당없음', '비특수관계: 차액이 시가 30% 미만')
    else:
        status, why = (('판단필요', '특수관계 여부 미확인: 특수관계면 기준금액 이상 ' + ('충족' if special_ok else '미충족') + ', 아니면 시가 30% 이상 '
                       + ('충족' if plain_ok else '미충족')) if (special_ok or plain_ok) else ('해당없음', '특수관계 여부와 무관하게 차액이 기준금액 미만'))
    return entry('G05', status, f'{why} ({LOW_PRICE_SCOPE})', **base)


def g07(g, qs, evs):
    deal = g.거래형태
    if deal not in ('취득자금', '채무상환'):
        return entry('G07', '해당없음', '재산 취득자금·채무상환 거래 아님')
    evs.append(evidence('E-자금-01', '자금출처 입증자료(신고한 소득금액, 신고한 상속·수증재산, 재산 처분대가, 차입금과 이자 지급 내역)',
                        '영34①1~3호', 'G07'))
    qs.append(question('Q-자금-01', '취득 또는 상환 금액과 위 입증자료로 설명되는 금액은 각각 얼마인가요?', '영34① 미입증액 판정', 'G07'))
    qs.append(question('Q-자금-02', '10년 이내 취득·상환자금 합계가 5천만원 이상인가요(영34②의 국세청장 기준 적용 여부, 기준 자체는 미확인)?', '법45③·영34②', 'G07'))
    fund = g.자금출처
    note = '미입증 기준(취득·상환액 20%와 2억원 중 적은 금액 미만이면 추정 제외)은 공제가 아니라 추정 제외 요건'
    if fund is None or fund.입증액 is None:
        return entry('G07', '해당가능', '취득·상환액 또는 입증액 미입력; ' + note)
    unproved = fund.취득_또는_상환액 - fund.입증액
    if unproved <= 0:
        return entry('G07', '해당없음', '입증액이 취득·상환액 이상: 추정 대상 아님; ' + note)
    below = unproved * 5 < fund.취득_또는_상환액 and unproved < 200_000_000
    if below:
        return entry('G07', '해당없음', '미입증액이 취득·상환액 20%와 2억원 중 적은 금액 미만이라 추정에서 제외(영34① 단서); ' + note)
    return entry('G07', '해당', '미입증액이 취득·상환액 20%와 2억원 중 적은 금액 이상: 증여추정 대상(법45①②, 영34①); ' + note)


def g08(g, qs, evs, judge):
    trustee = [a for a in g.재산 if a.명의 == '타인']
    if g.거래형태 != '명의신탁' and not trustee:
        return entry('G08', '해당없음', '명의신탁 의심 재산 없음')
    scope = trustee or g.재산
    movable = [a for a in scope if a.종류 in REGISTERED]
    other = [a for a in scope if a.종류 not in REGISTERED + REAL + MONEY]
    notice = '부동산(토지·건물)은 법45조의2 대상이 아니며 「부동산 실권리자명의 등기에 관한 법률」 별도 검토 필요(원문 미조회)'
    if not movable and not other:
        if any(a.종류 in MONEY for a in scope) and not any(a.종류 in REAL for a in scope):
            return entry('G08', '해당없음', '현금·예금은 권리의 이전·행사에 등기등이 필요한 재산이 아니라 법45조의2①의 대상이 아님(예금 명의 문제는 법45④ 등 별도 검토, 미확인)')
        return entry('G08', '해당없음', '토지·건물은 법45조의2①에서 제외; ' + notice)
    if not movable:
        qs.append(question('Q-명의-02', '명의신탁한 재산이 권리의 이전·행사에 등기등(명의개서 포함)이 필요한 재산인가요?', '법45조의2① 대상 재산', 'G08'))
        return entry('G08', '판단필요', '재산 종류가 "기타"라 등기등이 필요한 재산인지 확인할 수 없음')
    judge.append('조세회피목적(법45조의2①1호)은 사실판단: 도구가 정하지 않음')
    nominee = g.명의신탁
    pivot = None
    if nominee and nominee.명의개서해태 and nominee.소유권취득일:
        pivot = date(nominee.소유권취득일.year + 2, 1, 1)
        day = f'의제일 후보 {pivot.isoformat()}(소유권취득일이 속하는 해의 다음 해 말일의 다음 날)'
    elif nominee and nominee.등기일:
        pivot = nominee.등기일
        day = f'의제일 후보 {pivot.isoformat()}(명의자 명의로 등기등을 한 날)'
    else:
        day = '의제일 후보 계산에 등기일 또는 소유권취득일이 필요함'
    qs.append(question('Q-명의-01', '조세회피 목적 없이 명의를 빌린 사정, 신탁재산 등기, 비거주자 법정대리인 명의 등 예외(법45조의2①1·3·4호)가 있나요?', '법45조의2① 단서', 'G08'))
    evs.append(evidence('E-명의-01', '실제 소유자의 자금 흐름, 명의자 등기·명의개서 내역', '명의신탁 사실과 의제일 확인', 'G08'))
    return entry('G08', '해당가능', f'등기등이 필요한 재산의 명의가 실제소유자와 다름; {day}; ' + notice + ('; 토지·건물 부분은 제외' if len(movable) != len(scope) else ''),
                 의제일_후보=pivot.isoformat() if pivot else None)


def g09_rule(g, qs, evs):
    if g.증여자.관계 != '직계존속':
        return entry('G09', '해당없음', '직계존속의 증여가 아님(법53조의2는 직계존속 증여만)'), None
    if g.증여일 < rule_start('G09'):
        if g.증여일 < FLOOR:
            return entry('G09', '판단필요', '증여일 시점 시행본 미확인(2016-09-01 이전)'), None
        return {**entry('G09', '해당없음', '증여일 시점에는 법53조의2(혼인·출산 증여재산공제)가 없었음: 2024-01-01 신설(2016-12-05·2023-12-31 시행본에 조문 없음)'),
                '근거': [['상속세 및 증여세법', '제53조의2', '부존재@20231231']]}, None
    if g.거래형태 in EXCLUDED_FROM_MARRIAGE_BIRTH:
        return entry('G09', '해당없음', '법53조의2④: 법4①4·5호(법33~42조의3, 법44·45)와 법4②(법45조의2~45조의5)에 해당하는 증여재산(저가양수·배우자등 양도·취득자금·채무상환·명의신탁 의제 등)에는 혼인·출산 공제를 적용하지 않음'), None
    r, d = g.수증자, g.증여일
    hits, labels = [], []
    marriage = r.혼인신고일 or r.혼인예정일
    if marriage:
        hits.append(two_year(d, marriage, True))
        labels.append(('혼인신고일' if r.혼인신고일 else '혼인예정일') + f' {marriage.isoformat()} 전후 2년')
    for day in r.자녀출생일:
        hits.append(two_year(d, day, False))
        labels.append(f'자녀 출생일 {day.isoformat()}부터 2년')
    for day in r.입양신고일:
        hits.append(two_year(d, day, False))
        labels.append(f'입양신고일 {day.isoformat()}부터 2년')
    used, unknown = 0, g.과거증여 is None
    for p in g.과거증여 or []:
        if p.공제구분 in (None, '미확인') and num(p.공제액) != 0:
            unknown = True  # 구분 미상 공제가 혼인·출산 공제일 수 있어 사용액을 0으로 확정하지 않는다
        if p.공제구분 in ('혼인출산', '혼인', '출산'):
            if num(p.공제액) is None:
                unknown = True
            else:
                used += p.공제액
    ctx = {'used': used, 'unknown': unknown}
    if not hits:
        if r.혼인출산_사실없음 is True:
            return entry('G09', '해당없음', '혼인·출산·입양 사실이 없다고 확인함(혼인출산_사실없음)'), ctx
        qs.append(question('Q-혼인출산-01', '수증자의 혼인신고일(또는 예정일), 자녀 출생일·입양신고일이 있나요? 해당 사실이 없으면 수증자.혼인출산_사실없음=true로 보내세요.', '법53조의2 혼인·출산 증여재산공제(1억원) 적용 가능성', 'G09'))
        return entry('G09', '판단필요', '혼인·출산 날짜가 입력되지 않았고 해당 사실이 없다는 확인도 없어 공제 적용 여부를 정할 수 없음'), ctx
    status = '해당' if 'in' in hits else '판단필요' if 'edge' in hits else '해당없음'
    reason = '; '.join(labels) + {'해당': ' 이내', '판단필요': ': 정확히 2년이 되는 날은 포함 여부를 법 원문(2년 이내)만으로 확정하지 않음', '해당없음': ' 밖'}[status]
    extra = {}
    if status != '해당없음':
        remaining = max(0, MARRIAGE_BIRTH_LIMIT - used)
        extra = dict(한도='혼인·출산 합계 1억원(법53조의2③), 법53 공제와 별개 한도', 입력_사용액=used if not unknown else '미확인',
                     잔여한도_입력기준=remaining if not unknown else '미확인')
        if used > MARRIAGE_BIRTH_LIMIT:
            status = '판단필요'
            reason += f'; 입력한 혼인·출산 공제 사용액 합계({used:,}원)가 법정 한도 1억원을 초과함: 입력 확인 필요'
        qs.append(question('Q-혼인출산-02', '이미 받은 혼인·출산 증여재산공제 금액은 얼마인가요? 증여받은 재산이 저가양수·배우자등 양도·취득자금 증여추정·명의신탁 의제처럼 법4①4·5호 또는 법4②에 해당하는 재산인가요?', '법53조의2③④ 합계 한도·적용 제외', 'G09'))
        evs.append(evidence('E-혼인-01', '혼인관계증명서(신고일) 또는 가족관계증명서·출생·입양 신고 자료', '법53조의2 기준일(혼인관계증명서상 신고일, 출생신고서상 출생일)', 'G09'))
    return entry('G09', status, reason, **extra), ctx


def g10(g, qs, judge):
    label = donor_label(g)
    if g.증여자.관계 != '직계존속':
        return entry('G10', '해당없음', '직계존속 증여가 아님')
    if label in ('부', '모', '계부', '계모'):
        return entry('G10', '해당없음', '증여자의 자녀가 수증자이므로 세대생략 아님')
    if label not in GRAND:
        qs.append(question('Q-세대-01', '증여자는 수증자의 부모인가요 조부모(또는 그 윗대)인가요?', '법57① 자녀 아닌 직계비속 할증', 'G10'))
        return entry('G10', '판단필요', '증여자의 세부관계 미입력')
    alive = g.증여자.수증자의_부모_생존
    qs.append(question('Q-세대-02', '수증자의 부모(증여자의 최근친 직계비속)가 사망했나요?', '법57① 단서(최근친 직계비속 사망 시 할증 제외)', 'G10'))
    if alive is not True:
        if alive is None:
            return entry('G10', '판단필요', '조부모 등 증여이나 수증자의 부모 생존 여부가 미확인이라 법57① 단서(최근친 사망) 여부를 정할 수 없음',
                         할증_후보='30%(미성년이면서 증여재산가액 20억원 초과면 40%) — 적용·금액은 계산하지 않음')
        judge.append('수증자의 부모 사망: 법57① 단서(최근친 사망) 해당 여부 확인 필요')
        return entry('G10', '판단필요', '조부모 등 증여이나 수증자의 부모가 사망해 법57① 단서에 해당할 수 있음',
                     할증_후보='30%(미성년이면서 증여재산가액 20억원 초과면 40%) — 적용·금액은 계산하지 않음')
    return entry('G10', '해당가능', '자녀가 아닌 직계비속 수증: 할증 대상 가능',
                 할증_후보='30%(미성년이면서 증여재산가액 20억원 초과면 40%) — 적용·금액은 계산하지 않음')


def g11(g, qs):
    ret = g.반환
    if ret is None or ret.반환일 is None:
        return entry('G11', '해당없음', '반환 입력 없음' if ret is None else '반환일 미입력')
    legal, due_roll = dl.filing_roll(g.증여일)
    due = due_roll.date
    after_roll = dl.after_filing_roll(due)
    legal3 = after_roll[0] if after_roll else None
    ext3 = after_roll[1].date if after_roll else None
    money = ret.금전 if ret.금전 is not None else all(a.종류 in MONEY for a in g.재산)
    qs.append(question('Q-반환-01', '반환 전에 세무서의 과세표준·세액 결정을 받았나요?', '법4④ 첫째 규정 괄호(결정 후 반환은 제외). 신고기한 후 3개월 이내 반환분 비과세와는 별개 규정', 'G11'))
    # 기한후_3개월은 법정 말일이다. 휴일 연장(국기법5)을 반환 기간에 적용할 수 있는지는 미확인이라 연장 시 날짜를 따로 낸다.
    dates = {'신고기한': due.isoformat() if due else None, '기한후_3개월': legal3.isoformat() if legal3 else None}
    if ext3 and legal3 and ext3 != legal3:
        dates['기한후_3개월_연장시'] = ext3.isoformat()
    undecidable = f'신고기한(법정 말일 {legal.isoformat()})의 휴일 연장 결과를 확정하지 못해 반환일이 기한 안인지 정할 수 없음(공휴일 규정 시행본 이전이거나 공휴일 표가 없는 해를 지난 기한). 달력은 상속 기한과 같은 세법 기한용 달력'
    if due is None or after_roll is None:
        return entry('G11', '판단필요', undecidable, 신고기한_법정말일=legal.isoformat(), **dates)
    if not due_roll.confirmed and ret.반환일 > due:
        return entry('G11', '판단필요', undecidable, 신고기한_법정말일=legal.isoformat(), **dates)
    if money:
        return entry('G11', '판단필요', '금전 반환: 법4④의 "처음부터 증여가 없었던 것" 규정은 금전 제외(괄호). 기한 후 3개월 규정의 금전 적용은 법 원문만으로 확정하지 않음', **dates)
    if ret.반환일 <= due:
        if ret.반환전_결정받음 is True:
            return entry('G11', '해당없음', '신고기한 이내 반환이지만 반환 전에 결정받아 법4④ 첫째 규정(처음부터 없던 것)에서 제외됨. 기한 후 3개월 규정은 기한이 지난 뒤 반환에만 해당', **dates)
        status = '해당' if ret.반환전_결정받음 is False else '해당가능'
        why = ('신고기한 이내 반환: 처음부터 증여가 없었던 것으로 봄' if status == '해당'
               else '신고기한 이내 반환: 반환 전 결정을 받았는지 미확인(받았으면 첫째 규정에서 제외)')
        return entry('G11', status, why, **dates)
    if ret.반환일 <= legal3:
        extra = '; 반환 전 결정을 받았더라도 이 규정(기한 후 3개월 이내 반환·재증여)은 별개로 적용' if ret.반환전_결정받음 else ''
        return entry('G11', '해당', f'신고기한 후 3개월(법정 말일 {legal3.isoformat()}) 이내 반환·재증여: 그 반환·재증여에는 증여세를 부과하지 않음' + extra, **dates)
    if ext3 and ext3 > legal3 and ret.반환일 <= ext3:
        return entry('G11', '판단필요', f'법정 말일({legal3.isoformat()})은 지났지만 휴일 연장 시 날짜({ext3.isoformat()}) 안이다. 반환 기간에 국세기본법 제5조의 휴일 연장을 적용할 수 있는지 법적으로 확인하지 못해 확정하지 않음',
                     미확인=True, **dates)
    if not after_roll[1].confirmed:
        return entry('G11', '판단필요', undecidable, 신고기한_법정말일=legal.isoformat(), **dates)
    return entry('G11', '해당없음', f'반환일이 신고기한 후 3개월({(ext3 if ext3 and ext3 > legal3 else legal3).isoformat()})을 지남', **dates)
