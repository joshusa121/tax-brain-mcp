"""MCP와 독립적인 입력·출력 조립. 세액은 계산하지 않는다."""
from datetime import date

from ..inheritance.input_validation import validate
from ..inheritance.service import response_day
from . import deadlines as dl
from . import engine, mapping
from .evidence import CALC_UNSUPPORTED_2027, FIRST_UNSUPPORTED, RETURN_EXTENSION_NOTICE, envelop, rule_citations
from .schema import DeadlineGift, ExternalCalc, Gift, ReviewGift

LAW = '상속세 및 증여세법'


def q(id_, text, why, rule):
    return engine.question(id_, text, why, rule)


def intake_result(gift: dict | None = None) -> dict:
    g = validate(Gift, {} if gift is None else gift, prefix=('gift',))
    missing, questions = [], []
    if g.증여일 is None:
        missing.append('증여일')
        questions.append(q('Q-증여일-01', '증여받은 날짜(증여일)는 언제인가요? YYYY-MM-DD로 적습니다.', '신고기한·적용 시행본·10년 합산의 기준', 'G12'))
    if g.증여자.관계 is None:
        missing.append('증여자.관계')
        questions.append(q('Q-증여자-01', '증여자는 수증자에게 배우자·직계존속·직계비속·기타친족 중 무엇인가요?', '법53 공제 구분과 법47② 합산 판단', 'G03'))
    elif g.증여자.관계 == '직계존속' and g.증여자.세부관계 is None:
        questions.append(q('Q-증여자-02', '직계존속이 부·모·계부·계모·조부·조모·외조부·외조모 중 누구인가요?', '법47② 부·모 합산, 법57 세대생략 할증', 'G02'))
    if not g.재산:
        missing.append('재산')
        questions.append(q('Q-재산-01', '받은 재산의 종류(현금·예금·상장주식·토지·건물·아파트 등)와 가액 자료는 무엇인가요?', '시가 평가 방법(법60)', 'G01'))
    if g.수증자.거주자 is None:
        questions.append(q('Q-거주자-01', '수증자가 거주자인가요?', '비거주자 수증은 범위 밖(법4의2)', 'G13'))
    if g.거래형태 == '미확인':
        questions.append(q('Q-거래-01', '재산을 어떤 방식으로 받았나요(무상·부담부·저가양수·취득자금·명의신탁 등)?', '쟁점 경로 분기', 'G01'))
    if g.과거증여 is None:
        questions.append(q('Q-합산-01', '증여일 전 10년 이내에 같은 증여자(직계존속이면 그 배우자 포함)에게서 받은 증여가 있나요? 없으면 과거증여를 빈 목록으로 보내세요.', '법47② 동일인 합산, 법53 10년 한도', 'G02'))
    if g.수증자.생년월일 is None:
        questions.append(q('Q-수증자-01', '수증자의 생년월일은 언제인가요?', '증여일 기준 미성년 여부(법53 2호 공제한도, 법57 할증)', 'G03'))
    if g.증여자.관계 == '직계존속' and not (g.수증자.혼인신고일 or g.수증자.혼인예정일 or g.수증자.자녀출생일 or g.수증자.입양신고일):
        questions.append(q('Q-혼인출산-01', '수증자의 혼인신고일(또는 예정일), 자녀 출생일·입양신고일이 있나요?', '법53조의2 혼인·출산 증여재산공제', 'G09'))
    if g.거래형태 in ('저가양수', '고가양도') and (g.시가 is None or g.특수관계 is None):
        questions.append(q('Q-저가-01', '재산의 시가, 대가, 거래 상대방이 특수관계인인지 알려 주세요.', '법35①② 갈래 분기(계산하지 않음)', 'G05'))
    result = {'입력스키마': ReviewGift.model_json_schema(), '누락필수': missing, '질문': questions,
              '입력기준': {'증여일': g.증여일.isoformat() if g.증여일 else None, '설명': '증여일 기준으로 시행본·기한을 점검한다.',
                         '근거': [list(c) for c in engine.RULE['G12']['근거'][:1]]}}
    if g.증여일 and g.증여일 >= FIRST_UNSUPPORTED:
        result['주의'] = CALC_UNSUPPORTED_2027 + ': 질문·분기·일정은 제공하지만 세액 계산 도구를 호출할 수 없다'
    return envelop(result, fact=g.증여일, today=date.today(),
                   note_2027=bool(g.증여일 and g.증여일 >= FIRST_UNSUPPORTED))


def review_result(gift: dict, today: str | None = None, external: list[dict] | None = None) -> dict:
    g = validate(ReviewGift, gift, prefix=('gift',))
    calcs = [validate(ExternalCalc, c, prefix=('외부계산',)) for c in external or []] if external is not None else []
    day = response_day(today)
    result, ctx = engine.review(g, day)
    unknown = []
    if ctx is None:
        return envelop(result, fact=g.증여일, today=day, unknown=['범위 밖 사례: 분기·증빙·기한을 판정하지 않음'])
    unsupported = g.증여일 >= FIRST_UNSUPPORTED
    result['외부도구'] = mapping.build(g, ctx)
    rows, notes = mapping.compare(g, ctx, calcs, result['경로'])
    result['외부계산_대조'] = rows
    unknown += notes
    unknown.append(f'Upstage 매핑 기준 버전 {mapping.UPSTAGE_VERSION}(태그 v0.77.0 함수 서명 대조): 호출하는 환경의 도구 버전이 다르면 필드 차이 미확인')
    unknown.append('시가 평가·세액·공제액은 Upstage 도구 결과를 받아야 알 수 있음: 이 응답에는 없음')
    if any(p['규칙'] == 'G02' and p['상태'] == '판단필요' and '경계' in p['이유'] for p in result['경로']):
        unknown.append('10년 합산·혼인출산 2년의 경계일 포함 여부는 법 원문(10년·2년 이내)만으로 확정하지 않음')
    if unsupported:
        result['오류'] = '범위 밖: ' + CALC_UNSUPPORTED_2027
        result['범위밖_사유'] = [CALC_UNSUPPORTED_2027 + ': 분기·증빙·질문·일정은 제공하지만 세액 계산 도구를 호출할 수 없다']
        result['부분결과'] = True
        unknown.append(CALC_UNSUPPORTED_2027)
    result['일정'] = dl.timeline(g, day)  # 같은 증여일 기준 기한(신고·반환·혼인공제)
    unknown += dl.holiday_notes(result['일정'])
    unknown += [f'{p["규칙"]}: {p["이유"]}' for p in result['경로'] if p.get('미확인')]
    return envelop(result, fact=g.증여일, today=day, unknown=unknown, note_2027=unsupported, notice_extra=return_notice(result))


def deadlines_result(gift: dict, today: str | None = None) -> dict:
    g = validate(DeadlineGift, gift, prefix=('gift',))
    day = response_day(today)
    items = dl.timeline(g, day)
    rate = dl.report_credit_rate(g.증여일)
    credit = (f'신고세액공제({rate}%, 증여일 시점 법69②)는 기한 내 신고 시 적용(금액은 Upstage가 계산)' if rate
              else '신고세액공제율은 증여일 시점 법69②를 확인하지 못함(금액은 Upstage가 계산)')
    result = {'기준일': day.isoformat(), '증여일': g.증여일.isoformat(), '일정': items,
              '안내': ('신고·납부 기한은 증여일이 속한 달의 말일부터 3개월이며 토·일·공휴일이면 다음 평일로 옮겼다(상속 기한과 같은 세법 기한용 달력). '
                     + credit + '. 반환 기한(법4④ 후단, 법53조의2⑤)은 국세기본법 제5조 휴일 연장을 적용할 수 있는지 확인하지 못해 법정 말일과 연장 시 날짜를 함께 낸다. '
                     '명의신탁 기한·제척기간은 nominee_gift_tax가 계산하므로 만들지 않는다.')}
    unsupported = g.증여일 >= FIRST_UNSUPPORTED
    if unsupported:
        result['주의'] = CALC_UNSUPPORTED_2027 + ': 일정은 계속 제공하지만 세액 계산은 하지 않는다'
    unknown = dl.holiday_notes(items) + [f'{x["id"]}: {x["설명"]}' for x in items if x.get('미확인')]
    return envelop(result, fact=g.증여일, today=day, unknown=list(dict.fromkeys(unknown)), note_2027=unsupported, notice_extra=return_notice(result))


def return_notice(result):
    """반환 기한의 휴일 연장 미확인이 이 응답에 나타나면(D3·D5의 연장 시 날짜, G11의 연장 구간) 안내에도 표시한다."""
    items = result.get('일정') or []
    paths = result.get('경로') or []
    if any('휴일연장_시_날짜' in x for x in items) or any('기한후_3개월_연장시' in p for p in paths if p.get('규칙') == 'G11'):
        return RETURN_EXTENSION_NOTICE
    return ''


def all_citations():
    return rule_citations()
