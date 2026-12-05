"""증여 기한. 상속 기한과 같은 세법 기한용 달력(inheritance.holidays.roll_tax: 공휴일 규정 시행본 데이터)을 쓰고 새 달력 엔진을 만들지 않는다.

모든 세법 기한(D1~D6)은 `roll_tax` 하나로 국세기본법 제5조①(토·일·공휴일·대체공휴일·노동절이면 그 다음날)을 적용한다.
표 없는 해와 보유한 첫 시행본(2023-05-04) 이전 날짜의 처리, 기한별 근거(`기한별_근거`)는 상속 기한(PR #9)과 같은 방식이다.
시점별 규칙이 없으면(검증시작일 이전) 날짜를 만들지 않고 상태를 '미확인'으로 둔다.
"""
from datetime import date, timedelta
import calendar

from ..inheritance.holidays import Roll, roll_tax
from ..inheritance.schedule import _shifted, _tax_calendar_basis, _unconfirmed
from .evidence import rule_start

LAW = '상속세 및 증여세법'
NTBA = '국세기본법'
FLOOR = date(2016, 9, 1)
NTBA5 = [NTBA, '제5조', '제1항']


def end_of_month(year, month):
    return date(year, month, calendar.monthrange(year, month)[1])


def month_end_after(base: date, months: int) -> date:
    """base가 속한 달의 말일부터 months개월 → months개월 뒤 달의 말일."""
    y, m = divmod(base.month - 1 + months, 12)
    return end_of_month(base.year + y, m + 1)


def years_after(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return date(d.year + years, 2, 28)


def plus_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def report_credit_rate(d):
    """법69② 신고세액공제율(%): 증여일 시점 시행본(2016-09-01~2016-12-31 10%, 2017년 7%, 2018-01-01 이후 3%). 그 전은 None."""
    if d < FLOOR:
        return None
    return 10 if d < date(2017, 1, 1) else 7 if d < date(2018, 1, 1) else 3


def filing_legal(gift_date: date) -> date:
    return month_end_after(gift_date, 3)


def filing_roll(gift_date: date) -> tuple[date, Roll]:
    """D1 법정 말일과 휴일 연장 결과. 모든 신고·반환 기한은 같은 roll_tax(국기법5①)를 쓴다."""
    legal = filing_legal(gift_date)
    return legal, roll_tax(legal)


def after_filing_roll(d1: date | None):
    """법4④ 신고기한이 지난 후 3개월(D3)의 법정 말일과 휴일 연장 결과. D1을 모르면 None."""
    if d1 is None:
        return None
    legal = plus_months(d1, 3)
    return legal, roll_tax(legal)


def status(day, today):
    left = (day - today).days
    return ('지남' if left < 0 else '임박' if left <= 60 else '남음'), left


def unknown_item(id_, title, why, cites):
    return {'id': id_, '제목': title, '기준': '증여일 시점 시행본 미확인', '날짜': None, '상태': '미확인', '남은일': None,
            '설명': why, '근거': cites, '비고': '날짜를 만들지 않음', '미확인': True}


RETURN_EXTENSION_UNCONFIRMED = ('확인 필요(법적 미확인): 이 기한은 재산 반환 행위의 기간이라 국세기본법 제5조①의 휴일 연장(신고·납부 등 세법 기한)을 적용할 수 있는지 '
                                '확인하지 못했다. 안전하게 법정 말일까지 반환하는 것으로 보고, 연장이 적용되면 아래 연장 시 날짜까지다')


def item(id_, title, basis, legal, desc, cites, note, today, return_period=False):
    roll = roll_tax(legal)
    if return_period and roll.date is not None and roll.date != legal:
        # 반환 기한(법4④ 후단, 법53조의2⑤): 휴일 연장 적용은 미확인. 법정 말일과 연장 시 날짜를 함께 내고 어느 쪽도 확정하지 않는다.
        st, left = status(legal, today)
        out = {'id': id_, '제목': title, '기준': basis, '날짜': legal.isoformat(), '상태': '확인필요' if st == '지남' else st,
               '남은일': left, '설명': desc, '근거': cites + [NTBA5],
               '비고': '; '.join(x for x in (f'법정 말일 {legal.isoformat()}이 휴일이다', note) if x) + '. ' + RETURN_EXTENSION_UNCONFIRMED,
               '날짜확정': False, '법정_말일': legal.isoformat(), '휴일연장_시_날짜': roll.date.isoformat()}
        if not roll.confirmed:
            out['비고'] += '. ' + _unconfirmed(roll, legal)
        return out
    notes = []
    if _shifted(roll, legal):
        notes.append(f'법정 말일 {legal.isoformat()}이 휴일이라 다음 평일로 옮김')
    if note:
        notes.append(note)
    st, left = status(roll.date, today) if roll.date else ('확인필요', None)
    out = {'id': id_, '제목': title, '기준': basis, '날짜': roll.date.isoformat() if roll.date else None, '상태': st, '남은일': left,
           '설명': desc, '근거': cites + (_tax_calendar_basis(NTBA5, roll, legal) if _shifted(roll, legal) else []),
           '비고': '; '.join(notes)}
    if not roll.confirmed:
        out['비고'] += ('. ' if out['비고'] else '') + _unconfirmed(roll, legal)
        out['날짜확정'] = False
        if roll.unavailable:
            out['법정_말일'] = legal.isoformat()
        elif st == '지남':
            out['상태'] = '확인필요'  # 가장 이른 가능 날짜가 지났어도 실제 기한은 더 늦어질 수 있다
    return out


def derived_unknown(id_, title, why, cites, legal=None):
    """앞선 기한을 확정하지 못해 이 기한도 날짜를 만들 수 없을 때."""
    return {'id': id_, '제목': title, '기준': '앞선 기한 확정 후 계산', '날짜': None, '상태': '확인필요', '남은일': None, '설명': why, '근거': cites,
            '비고': '확인 필요: ' + why, '날짜확정': False, **({'법정_말일': legal.isoformat()} if legal else {})}


def first_marriage_deduction_date(gift):
    """법53조의2⑥의 기준은 공제를 적용받은 최초 증여일. 혼인(또는 구분 미상 '혼인출산') 공제 과거 증여가 있으면 그 가운데 가장 이른 날."""
    # 0원 기록은 공제를 적용받은 것이 아니다. 공제액이 미확인인 기록은 후보로 남기되 확인 문구를 붙인다.
    marriage = [p for p in gift.과거증여 or [] if p.공제구분 in ('혼인', '혼인출산') and p.공제액 != 0]
    if marriage:
        first = min(marriage, key=lambda p: p.증여일)
        return first.증여일, first.공제구분 == '혼인출산' or not isinstance(first.공제액, int)
    return gift.증여일, False


def timeline(gift, today: date) -> list[dict]:
    d = gift.증여일
    money = bool(gift.재산) and all(a.종류 in ('현금', '예금') for a in gift.재산)
    items = []
    if d < FLOOR:
        items.append(unknown_item('D1', '증여세 신고·납부', '증여일 2016-09-01 이전 시행본의 신고기한 규칙은 확인하지 않음', [[LAW, '제68조', '제1항']]))
        return items
    items.append(item('D1', '증여세 신고·납부', '증여일이 속한 달의 말일부터 3개월', filing_legal(d),
                      f'기한 내 신고하면 신고세액공제 {report_credit_rate(d)}%를 받는다(증여일 시점 법69②, 금액은 Upstage gift_tax가 계산).',
                      [[LAW, '제68조', '제1항'], [LAW, '제69조', '제2항']], '', today))
    _, d1_roll = filing_roll(d)
    d1 = d1_roll.date
    if d < rule_start('G11'):
        for id_, title in (('D2', '반환 시 처음부터 증여가 없었던 것으로 보는 기한'), ('D3', '기한 후 반환·재증여 시 그 반환분 비과세 기한')):
            items.append(unknown_item(id_, title, '법4④의 증여일 시점 시행본(2020-05-27 이전)을 확인하지 않음', [[LAW, '제4조', '제4항']]))
    else:
        if not money:
            items.append(item('D2', '반환 시 처음부터 증여가 없었던 것으로 보는 기한(금전 제외)', 'D1과 같은 날', filing_legal(d),
                              '이 날까지 합의로 증여자에게 반환하고, 반환 전에 결정받지 않았다면 처음부터 없던 것으로 본다. 반환하는 경우에만 해당한다.',
                              [[LAW, '제4조', '제4항@20200608']], '금전은 이 규정의 대상이 아니다(괄호 제외)', today))
        after = after_filing_roll(d1)
        d3_desc = 'D1이 지난 뒤 3개월 이내에 반환하거나 다시 증여하는 것에는 증여세를 부과하지 않는다. 반환 전 결정 여부와 무관하게 적용된다. 반환하는 경우에만 해당한다.'
        if after is None:
            items.append(derived_unknown('D3', '기한 후 반환·재증여 시 그 반환분 비과세 기한', 'D1(신고기한)을 확정하지 못해 D1 + 3개월도 계산하지 않았다', [[LAW, '제4조', '제4항@20200608']]))
        else:
            items.append(item('D3', '기한 후 반환·재증여 시 그 반환분 비과세 기한', 'D1 + 3개월', after[0], d3_desc, [[LAW, '제4조', '제4항@20200608']],
                              '금전 반환·재증여에 이 3개월 규정이 적용되는지는 법 원문만으로 확정하지 않음: 판단필요' if money else '', today, return_period=True))
    recipient = gift.수증자
    if d >= rule_start('G09'):
        if recipient.혼인신고일 is None:
            base, ambiguous = first_marriage_deduction_date(gift)
            note = '혼인신고일 미입력: 조건부 항목(혼인 전 혼인공제를 받은 경우에만 해당)'
            if base != d:
                note += f'; 기준은 이번 증여가 아니라 과거 공제 증여일 {base.isoformat()}'
            if ambiguous:
                note += '; 과거 공제구분이 "혼인출산"이거나 공제액이 미확인이라 혼인 전 공제를 실제로 받았는지 확인 필요(출산 공제는 해당 없음)'
            items.append(item('D4', '혼인 전 혼인공제를 받은 뒤 2년 내 혼인하지 않은 경우의 수정·기한후신고', '공제를 적용받은 최초 증여일 + 2년이 속한 달의 말일부터 3개월',
                              month_end_after(years_after(base, 2), 3),
                              '혼인 전에 혼인공제(1억원)를 받은 증여가 해당될 때만 의미가 있다. 이 날까지 수정신고 또는 기한 후 신고를 하면 법53조의2⑥에 따라 가산세를 부과하지 않되 이자상당액이 가산된다(면제 범위는 같은 항·영46 확인).',
                              [[LAW, '제53조의2', '제6항']], note, today))
        if gift.반환 and gift.반환.사유발생일:
            items.append(item('D5', '약혼자 사망·약혼해제 등 부득이한 사유로 반환하는 기한', '사유가 발생한 달의 말일부터 3개월', month_end_after(gift.반환.사유발생일, 3),
                              '혼인공제를 받은 뒤 부득이한 사유가 생겨 이 날까지 증여자에게 반환하면 처음부터 증여가 없었던 것으로 본다.',
                              [[LAW, '제53조의2', '제5항'], ['상속세 및 증여세법 시행령', '제46조', '제2항']], '', today, return_period=True))
        if recipient.혼인무효판결확정일:
            items.append(item('D6', '혼인 무효 판결 후 수정·기한후신고', '판결 확정일이 속한 달의 말일부터 3개월', month_end_after(recipient.혼인무효판결확정일, 3),
                              '혼인공제를 받은 거주자가 혼인이 무효가 되면 이 날까지 수정신고 또는 기한 후 신고를 하고 이자상당액이 가산된다.',
                              [[LAW, '제53조의2', '제7항']], '', today))
    return sorted(items, key=lambda x: (x['날짜'] is None, x['날짜'] or '', x['id']))


def holiday_notes(items):
    """날짜를 확정하지 못한 기한의 확인 필요 문구(표 없는 해·첫 시행본 이전)를 미확인 목록용으로 모은다."""
    return list(dict.fromkeys(f'{x["id"]}: {x["비고"]}' for x in items if x.get('날짜확정') is False))
