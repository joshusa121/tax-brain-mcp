"""리스크 점검 규칙. 항목마다 판정 조건과 근거 조문을 함께 둔다.

근거 조문은 2026-11-04·11-05 law_article(기준일 2025-12-31)로 원문을 확인한 것이다. 숫자(기한·한도·비율)를 바꿀 때는
반드시 조문을 다시 열어 tests/test_rules_report.py의 기대값과 함께 고친다.
호(號)는 인용 구조가 조·항까지라 본문 문장에 적는다.
"""

from __future__ import annotations

from .legal_wording import SHAREHOLDER_APPLIES, shareholder_scope, substitution_reason

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal, NamedTuple

from .holidays import FIRST_EFFECTIVE, Roll, dated, next_business_day, roll_tax
from .schema import Intake
from .verification import FILING_CREDIT_GUIDANCE, PRESUMED_RULINGS

Level = Literal["주의", "확인", "정보"]
Basis = tuple[str, str, str]  # (법령, 조, 항)

LAW = "상속세 및 증여세법"
DECREE = "상속세 및 증여세법 시행령"
RULE = "상속세 및 증여세법 시행규칙"
NTBA = "국세기본법"


@dataclass
class Finding:
    id: str
    제목: str
    수준: Level
    내용: str
    근거: list[Basis] = field(default_factory=list)
    조치: str | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "제목": self.제목,
            "수준": self.수준,
            "내용": self.내용,
            "근거": [list(b) for b in self.근거],
            "조치": self.조치,
        }


# ---- 날짜 도우미 ----
def _end_of_month(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def filing_deadline(상속개시일: date, 외국주소: bool = False) -> date:
    """법 제67조①: 상속개시일이 속하는 달의 말일부터 6개월 이내(④ 외국 주소면 9개월) — 법정 말일.
    말일부터 n개월 → n개월 뒤 달의 말일. 토·일·공휴일이면 실제 기한은 filing_due_date(국세기본법 제5조①)."""
    n = 9 if 외국주소 else 6
    base = _end_of_month(상속개시일.year, 상속개시일.month)
    y, m = divmod(base.month - 1 + n, 12)
    return _end_of_month(base.year + y, m + 1)


def filing_due_date(상속개시일: date, 외국주소: bool = False) -> date:
    """실제 신고·납부기한: 법정 말일이 토·일·공휴일·대체공휴일·노동절이면 그 다음날(국세기본법 제5조①). 4차 감수 1."""
    return next_business_day(filing_deadline(상속개시일, 외국주소))


def spouse_split_deadline(신고기한: date) -> date:
    """법 제19조②: 신고기한(법정 말일)의 다음날부터 9개월이 되는 날. 그 날이 토·일·공휴일이면 다음날(국세기본법 제5조①)."""
    start = 신고기한 + timedelta(days=1)
    return next_business_day(add_months(start, 9) - timedelta(days=1))


class FilingState(NamedTuple):
    """신고기한 판정. roll.confirmed가 False면 기한은 확정값이 아니다: sure_until은 그 날까지 신고하면 기한 내가 확실한 날짜다
    (표 없는 해는 가장 이른 가능 날짜, 보유한 시행본 이전이면 법정 말일). on_time이 None이면 기한 내·후를 판정할 수 없다."""
    legal: date
    roll: Roll
    sure_until: date
    on_time: bool | None


def filing_state(intake: Intake, today: date) -> FilingState:
    legal = filing_deadline(intake.상속개시일, 외국주소=intake.신고_외국주소)
    roll = roll_tax(legal)
    sure = roll.date or legal
    if intake.신고접수일 is not None:
        on = True if intake.신고접수일 <= sure else (False if roll.confirmed else None)
    elif not intake.기한내신고_예정:
        on = False
    elif today <= sure:
        on = True
    else:
        on = False if roll.confirmed else None
    return FilingState(legal, roll, sure, on)


def uncertain_note(roll: Roll, 법정: date) -> str:
    """공휴일을 확정하지 못한 기한 설명(괄호 안 문구)."""
    if roll.unavailable:
        return f", 법정 말일 {법정.isoformat()}은 보유한 공휴일 규정 시행본({FIRST_EFFECTIVE.isoformat()}~) 이전이라 공휴일 여부를 판단하지 못했다(기한 확정 불가)"
    if not roll.confirmed:
        return f", {'·'.join(f'{y}년' for y in roll.unconfirmed_years)} 공휴일 표가 없어 가장 이른 가능 날짜로 표시했고 실제 기한은 더 늦을 수 있다"
    return ""


def deadline_note(법정: date, 실제: date) -> str:
    """기한이 밀렸을 때 괄호 안에 붙이는 설명."""
    if 법정 == 실제:
        return ""
    why = "토요일" if 법정.weekday() == 5 else "일요일" if 법정.weekday() == 6 else "공휴일"
    return f", 법정 말일 {법정.isoformat()}이 {why}이라 국세기본법 제5조①에 따라 다음 평일"


def _won(n: int) -> str:
    return f"{n:,}원"


# ---- 규칙 ----
def run_rules(intake: Intake, calc: dict, today: date | None = None) -> list[Finding]:
    """intake(입력)와 calc(inheritance_tax 결과)를 보고 점검 항목을 만든다."""
    today = today or date.today()
    f: list[Finding] = []
    h = intake.상속인
    r, c, j = calc.get("결과", {}), calc.get("계산", {}), calc.get("판단", {})
    unknown = set(intake.unknown)

    # R00 적용 범위
    if not intake.거주자:
        f.append(Finding("R00", "거주자 전제", "주의",
                         "이 점검은 피상속인이 거주자인 경우를 전제한다. 일괄공제·금융재산공제 등은 거주자 사망에만 적용되므로 비거주자는 공제 구조가 달라 결과를 쓸 수 없다.",
                         [(LAW, "제21조", "①"), (LAW, "제22조", "①")], "세무사 상담"))

    # R01 사전증여 합산
    g = intake.사전증여
    total_gift = g.배우자에게_10년 + g.상속인에게_10년 + g.그외에게_5년
    if "사전증여" in unknown:
        f.append(Finding("R01", "사전증여 합산 여부 미확인", "확인",
                         "상속개시일 전 10년 이내 상속인에게, 5년 이내 그 외의 자에게 증여한 재산은 상속세 과세가액에 더해진다. 증여 내역을 확인하지 못해 세액이 과소일 수 있다.",
                         [(LAW, "제13조", "①")], "증여세 신고서·계좌 이체 내역 확인"))
    elif total_gift > 0:
        who = []
        if g.배우자에게_10년:
            who.append(f"배우자 {_won(g.배우자에게_10년)}(10년 내)")
        if g.상속인에게_10년:
            who.append(f"상속인 {_won(g.상속인에게_10년)}(10년 내)")
        if g.그외에게_5년:
            who.append(f"상속인 외 {_won(g.그외에게_5년)}(5년 내)")
        f.append(Finding("R01", "사전증여 합산", "정보",
                         f"합산된 사전증여 {_won(total_gift)}: {', '.join(who)}. 증여 당시 산출세액 {_won(g.증여당시_산출세액)}을 증여세액공제로 넣었다.",
                         [(LAW, "제13조", "①"), (LAW, "제28조", "①")]))
        # R14 증여세액공제의 정의·한도 (법 제28조②: 전단 전체 한도, 후단 상속인·수유자별 한도 → 영 제20조의4, 영 제3조①1호)
        if g.증여당시_산출세액 > 0:
            cap = c.get("증여세액공제_한도")
            applied = r.get("증여세액공제", 0)
            to_heir = (g.배우자에게_10년 + g.상속인에게_10년) > 0
            action = None
            if r.get("과세가액", 0) <= 500_000_000:
                msg = "상속세 과세가액이 5억원 이하라 증여세액공제를 적용하지 않았다(제28조① 단서)."
                lvl: Level = "정보"
            elif cap is None:
                msg = "공제액은 '낸 세금'이 아니라 합산 증여재산의 증여 당시 산출세액이고, 상속세 산출세액 × (증여 과세표준 ÷ 상속세 과세표준)을 한도로 한다. 증여 과세표준이 없어 한도를 적용하지 못했다."
                lvl = "확인"
                action = "증여세 신고서로 수증자·과세표준·산출세액 확인"
            else:
                # 4차 감수 2·5: 한도는 수증자 유형별로 따로 두고 더한다. 전단 산식을 전체에 다시 씌우지 않는다.
                base_msg = ("공제액은 '낸 세금'이 아니라 합산 증여재산의 증여 당시 산출세액이다(제28조①). 한도는 수증자 유형별로 다르다(제28조②): 상속인·수유자가 아닌 수증자 분은 산출세액 × (그 증여 과세표준 ÷ 상속세 과세표준)(전단), "
                            "상속인·수유자 분은 그 사람이 낼 상속세액 기준의 개인별 한도(후단, 영 제20조의4·제3조①1호). 수유자는 유언(유증)·사인증여로 재산을 받거나 유언대용신탁·수익자연속신탁의 수익권을 받는 사람이다(제2조 5호). ")
                if c.get("상속인별"):
                    a = c["상속인별"]
                    rows = "; ".join(f"{x['표시']} 한도 {_won(x['공제한도'])} → 공제 {_won(x['증여세액공제'])}" for x in a["상속인"] if x["증여산출세액"] > 0)
                    how = ("아래 상속인별 세액 표의 배분 산출세액 × 그 사람 증여 과세표준 ÷ 과세표준 상당액" if not a.get("안분_보류")
                           else "배분대상 세액 × 그 사람 증여 과세표준 ÷ 배분 기준 과세표준으로, 취득액 없이 정해지는 값")
                    msg = base_msg + (f"상속인·수유자 아닌 수증자 공제 {_won(a['상속인외_증여세액공제'])}(한도 {_won(a['상속인외_공제한도'])}) + 상속인·수유자 {rows or '해당 없음'}({how}) → 공제 {_won(applied)}(입력 {_won(g.증여당시_산출세액)}). "
                                      "유형별 한도를 적용한 금액을 더한 것이 공제액이고, 전체를 하나의 한도로 다시 자르지 않는다.")
                    lvl = "정보"
                elif to_heir:
                    msg = base_msg + (f"이 사례는 상속인에게 준 증여가 있는데 상속인별 몫이 없어 개인별 한도를 계산할 수 없다. 참고로 전단 산식을 전체 증여 과세표준 {_won(g.증여_과세표준_합계 or 0)}에 적용한 상한은 {_won(cap)}이고 공제 {_won(applied)}(입력 {_won(g.증여당시_산출세액)})은 그 안이다. "
                                      "이 상한은 법정 한도의 대체값이 아니다. 상속인별 취득 재산과 각자의 증여 과세표준·산출세액을 '상속인별'에 적으면 개인별 한도로 다시 계산한다.")
                    lvl = "확인"
                    action = "상속인별 취득 재산을 정해 개인별 한도 계산"
                else:
                    msg = base_msg + (f"전단 한도 {_won(cap)} = 산출세액 × (증여 과세표준 {_won(g.증여_과세표준_합계 or 0)} ÷ 상속세 과세표준 {_won(r.get('과세표준', 0))}) → 공제 {_won(applied)}(입력 {_won(g.증여당시_산출세액)}). "
                                      "이 계산은 수증자가 상속인도 수유자도 아닌 것으로 보았다. 생전에 재산을 받은 분이 사망으로 별도 재산이나 신탁 수익권도 받는다면 개인별 한도로 다시 계산해야 한다.")
                    lvl = "확인"
                    action = "생전에 증여받은 분이 유언장·사인증여 계약·신탁계약으로도 재산을 받는지 확인"
                # 4차 감수 9: 공제액은 증여 당시 산출세액이라 당시 신고서·결정서와 대조한다(납부총액과 다름)
                check = "증여일과 당시 증여세 신고서 또는 결정서로 수증자·과세표준·산출세액을 대조한다. 공제 대상은 산출세액이고, 신고세액공제·가산세를 반영한 당시 납부총액이 아니다."
                action = f"{action}; {check}" if action else check
            f.append(Finding("R14", "증여세액공제 한도", lvl, msg,
                             [(LAW, "제28조", "①"), (LAW, "제28조", "②"), (DECREE, "제20조의4", ""), (DECREE, "제3조", "①"), (LAW, "제2조", "")],
                             action))

    # R15 간주상속재산의 종류·수령인 (3차 감수 2). 되묻기로 수령인을 답했으면 '정보'(1단계 되묻기, 2026-11-05)
    if intake.간주상속재산 > 0 and intake.간주상속재산_수령인 is not None:
        recv = {"배우자": "배우자", "자녀": "자녀", "기타": "배우자·자녀가 아닌 분"}[intake.간주상속재산_수령인]
        warn = ""
        if intake.간주상속재산_수령인 != "배우자" and intake.상속인.배우자 and intake.배우자_실제상속액:
            warn = f" 받는 사람이 배우자가 아니므로 배우자가 실제 상속받은 금액 {_won(intake.배우자_실제상속액)}에 이 금액이 들어 있지 않은지 확인한다(제19조①)."
        f.append(Finding("R15", "간주상속재산의 수령인", "정보",
                         f"보험금·퇴직금 등 {_won(intake.간주상속재산)}은 {recv}이(가) 받는 것으로 답했다. 보험금·공제금 {_won(intake.간주상속재산_중_금융재산)}은 금융재산공제 대상에 넣었다(영 제19조①).{warn} "
                         "보험금은 보험계약자·보험료 부담자, 퇴직금은 지급명세로 수령인을 확인한다.",
                         [(LAW, "제8조", "①"), (LAW, "제10조", ""), (LAW, "제19조", "①"), (DECREE, "제19조", "①")]))
    elif intake.간주상속재산 > 0:
        who = "배우자가 전부 취득하는 것으로" if intake.배우자_단독상속() else "분할 가능한 재산에 포함해"
        f.append(Finding("R15", "간주상속재산의 종류와 수령인 확인", "확인",
                         f"간주상속재산 {_won(intake.간주상속재산)}을 {who} 계산했다. 보험금(제8조)·신탁재산(제9조)·퇴직금 등(제10조)은 종류마다 상속재산으로 보는 요건과 실제 받는 사람이 다르다. "
                         "보험금이면 보험계약자·보험료 부담자와 수익자, 퇴직금이면 지급명세와 수령인을 확인하고, 금융재산 항목에 이미 들어 있지 않은지 대조한다. 수령인이 배우자가 아니면 배우자가 실제 상속받은 금액(제19조①)에서 빼야 한다. "
                         f"보험금·공제금은 금융재산공제 대상 금융재산에도 들어가므로(영 제19조①) 그 금액을 '간주상속재산_중_금융재산'으로 넣으면 순금융재산이 늘어난다(현재 반영액 {_won(intake.간주상속재산_중_금융재산)}).",
                         [(LAW, "제8조", "①"), (LAW, "제9조", "①"), (LAW, "제10조", ""), (LAW, "제19조", "①"), (DECREE, "제19조", "①")],
                         "보험금 지급명세·퇴직금 지급명세로 종류와 수령인 확인"))

    # R02 추정상속재산
    if "추정상속" in unknown:
        f.append(Finding("R02", "처분·인출·채무 용도 미확인", "확인",
                         "상속개시 전 1년 이내 2억원 이상, 2년 이내 5억원 이상(재산 종류별)의 처분·인출·채무부담 중 용도가 객관적으로 명백하지 않은 금액은 상속받은 것으로 추정해 과세가액에 산입된다(제15조①1호·2호). 용도 불명액에서 처분·인출액의 20%와 2억원 중 작은 금액은 뺀다(영 제11조④).",
                         [(LAW, "제15조", "①"), (DECREE, "제11조", "④")], "2년치 계좌 거래·부동산 처분 내역 점검"))
    elif intake.추정상속:
        # 같은 재산 종류(영 제11조⑤)끼리 1년·2년 묶음으로 판정. 둘 다 해당하면 큰 금액(기획재정부 재산세제과-1554, 2022.12.21)
        parts = []
        for d in c.get("추정상속_내역") or []:
            if d.get("적용"):
                cc = d[d["적용"]]
                both = " 1년·2년 기준에 모두 해당해 각각 계산한 추정액 중 큰 금액을 썼다(기획재정부 재산세제과-1554)." if d.get("양쪽충족") else ""
                parts.append(f"{d['묶음']}: {d['적용']} 이내 합계 {_won(cc['합계'])}({'2억' if d['적용'] == '1년' else '5억'}원 이상), 용도 불명 {_won(cc['불명'])}에서 합계의 20%와 2억원 중 작은 금액 {_won(cc['차감액'])}을 뺀 {_won(cc['추정액'])}.{both}")
            else:
                parts.append(f"{d['묶음']}: {d.get('사유', '요건 미충족')} → 산입 없음.")
        if r.get("추정상속재산", 0) > 0:
            f.append(Finding("R02", "추정상속재산 산입", "주의",
                             f"처분·인출·채무 부담액 중 용도가 객관적으로 명백하지 않은 {_won(r['추정상속재산'])}이 상속재산으로 추정되어 과세가액에 더해졌다(제15조①1호·2호, 영 제11조④1호·2호). "
                             f"판정은 같은 재산 종류(영 제11조⑤)끼리 1년 이내 합계(2억원)와 2년 이내 합계(5억원)로 나눠 했다. {' '.join(parts)} 용도를 소명하면 줄어든다.",
                             [(LAW, "제15조", "①"), (DECREE, "제11조", "④"), (DECREE, "제11조", "⑤")], "사용처 증빙(영수증·계약서) 확보"))
        else:
            f.append(Finding("R02", "추정상속 요건 미달", "정보",
                             f"처분·인출·채무 부담액이 같은 재산 종류별 1년 2억원·2년 5억원 기준에 이르지 않거나 차감액 안이라 추정상속재산은 없다(제15조①, 영 제11조④⑤). {' '.join(parts)}",
                             [(LAW, "제15조", "①"), (DECREE, "제11조", "④"), (DECREE, "제11조", "⑤")]))

    # R03·R04 배우자
    if h.배우자:
        fd = filing_deadline(intake.상속개시일, 외국주소=intake.신고_외국주소)
        sd_법정 = add_months(fd + timedelta(days=1), 9) - timedelta(days=1)
        sd_roll = roll_tax(sd_법정)
        sd = sd_roll.date or sd_법정
        sd_note = (deadline_note(sd_법정, sd) if sd_roll.date else "") + uncertain_note(sd_roll, sd_법정)
        sd_basis = [dated((NTBA, "제5조", "①"), sd_법정), dated(("공휴일에 관한 법률", "제2조", ""), sd_법정)] if sd_roll.date and sd_roll.date != sd_법정 else []
        if intake.배우자_실제상속액 is None:
            # 최소 5억원 공제만으로 과세표준이 0이면 몫을 더 받아도 세액이 줄 게 없으므로 '정보'(2026-11-05 세무사 감수 피드백: 당연한 것을 주의로 띄우지 않는다)
            no_tax = r.get("과세표준", 0) == 0
            f.append(Finding("R03", "배우자 상속재산 분할 기한", "정보" if no_tax else "주의",
                             f"배우자상속공제는 {sd.isoformat()}(신고기한 다음날부터 9개월{sd_note})까지 배우자 몫을 분할·등기하고 신고한 경우에 적용된다. 분할이 안 되면 5억원만 공제된다. 소송·심판청구 같은 부득이한 사유를 그 기한까지 신고하면 사유 종료 후 6개월까지 연장된다(제19조③). 아직 배우자 몫이 정해지지 않았다."
                             + (" 다만 지금 입력으로는 5억원 공제만으로도 과세표준이 0원이라 몫을 정해도 이번 세액은 달라지지 않는다." if no_tax else ""),
                             [(LAW, "제19조", "②"), (LAW, "제19조", "③"), (LAW, "제19조", "④")] + sd_basis,
                             None if no_tax else "분할 시나리오 표를 보고 기한 내 협의"))
        else:
            f.append(Finding("R03", "배우자 상속재산 분할 기한", "정보",
                             f"배우자 몫 {_won(intake.배우자_실제상속액)} 기준. {sd.isoformat()}(신고기한 다음날부터 9개월{sd_note})까지 분할·등기·신고를 마쳐야 공제가 유지된다.",
                             [(LAW, "제19조", "②")] + sd_basis))
        f.append(Finding("R04", "배우자공제 한도 계산 기준", "정보",
                         f"한도 {_won(c.get('배우자공제_한도', 0))} = (총상속재산가액 {_won(r.get('상속재산가액', 0))}(추정상속재산 {_won(r.get('추정상속재산', 0))} 포함) + 상속인 사전증여 − 상속인 외 유증 − 비과세·불산입 − 공과금·채무) × 법정상속분 − 배우자 사전증여 과세표준(제19조①1호, 영 제17조①). 장례비는 빼지 않는다. 적용 공제 {_won(c.get('배우자상속공제', 0))}(30억원 한도, 제19조①2호).",
                         [(LAW, "제19조", "①"), (DECREE, "제17조", "①")]))
        if intake.배우자_실제상속액 is not None and intake.배우자_실제상속액 > intake.분할가능_순재산:
            f.append(Finding("R03-1", "배우자 몫이 분할 가능한 재산을 넘음", "확인",
                             f"입력한 배우자 실제 상속액 {_won(intake.배우자_실제상속액)}이 분할 가능한 순재산 {_won(intake.분할가능_순재산)}(상속재산 − 채무 − 공과금)보다 크다. 실제 상속받은 금액은 배우자가 받은 재산에서 승계한 채무·공과금과 비과세 재산을 뺀 금액이며 사전증여·추정상속재산은 들어가지 않는다. 몫을 다시 확인한다.",
                             [(LAW, "제19조", "①")], "분할협의서 기준으로 배우자 취득 재산과 승계 채무 확인"))

    # R05 금융재산공제
    if "금융재산" in unknown:
        f.append(Finding("R05", "금융재산 미확인", "확인",
                         "순금융재산(금융재산 − 금융채무)이 2천만원 이하면 전액, 초과하면 20%와 2천만원 중 큰 금액을 2억원 한도로 공제한다. 금융재산을 확인하지 못해 공제가 빠져 있다.",
                         [(LAW, "제22조", "①")], "안심상속 원스톱 서비스로 금융재산 조회"))
    else:
        f.append(Finding("R05", "금융재산 상속공제", "정보",
                         f"순금융재산 {_won(intake.순금융재산)} → 공제 {_won(c.get('금융재산상속공제', 0))}. 최대주주 주식과 신고기한까지 신고하지 않은 타인 명의 금융재산은 제외된다.",
                         [(LAW, "제22조", "①"), (LAW, "제22조", "②")]))
        # R05-1 담보채무·임대보증금이 있는데 금융채무 0원 (2026-11-05 2차 감수 반영)
        secured_debt = sum(re.담보채무 for re in intake.부동산)
        deposits = sum(re.임대보증금 for re in intake.부동산)
        bank_known = all(re.담보채무_금융기관 is not None for re in intake.부동산 if re.담보채무 > 0)
        if secured_debt > 0 and bank_known:
            # 1단계 되묻기로 담보대출의 채권자를 답했다: 채권자 구분은 끝났고 채무 총액 구성만 짚는다
            bank = sum(re.담보채무 for re in intake.부동산 if re.담보채무_금융기관)
            priv = secured_debt - bank
            f.append(Finding("R05-2", "담보채무의 채권자 구분", "정보",
                             f"부동산 담보채무 {_won(secured_debt)} 중 금융회사 대출 {_won(bank)}은 금융채무(순금융재산 계산)에 넣고{', 개인 채무 ' + _won(priv) + '은 넣지 않았다' if priv else ''}(영 제19조④). "
                             f"채무 총액 {_won(intake.채무)}에는 이 대출{'과 임대보증금 ' + _won(deposits) if deposits else ''}이 한 번씩 들어가야 한다. 부채증명서·대출 계약서로 상속개시일 잔액을 확인한다(제14조④, 영 제10조①).",
                             [(LAW, "제14조", "①"), (LAW, "제14조", "④"), (LAW, "제22조", "①"), (DECREE, "제19조", "④"), (DECREE, "제10조", "①")]))
        elif secured_debt > 0 and intake.금융채무 == 0:
            from ..vendor.upstage_calc.calc import inheritance_tax
            alt_net = max(intake.금융재산 - secured_debt, 0)
            alt = intake.model_copy(update={"금융채무": secured_debt})
            alt_res = inheritance_tax(**alt.to_calc_kwargs(기한내신고=j.get("기한내신고")))
            alt_ded = inheritance_tax(year=intake.상속개시일.year, estate_value=0, net_financial_assets=alt_net)["계산"]["금융재산상속공제"]
            alt_pay = alt_res.get("결과", {}).get("납부할세액") if "error" not in alt_res else None
            effect = ""
            if alt_pay is not None:
                effect = (f" 그렇게 보아도 이 사례의 납부할세액은 {_won(r.get('납부할세액', 0))}에서 {_won(alt_pay)}으로, 바뀌지 않는다." if alt_pay == r.get("납부할세액", 0)
                          else f" 그렇게 보면 이 사례의 납부할세액은 {_won(r.get('납부할세액', 0))}에서 {_won(alt_pay)}으로 바뀐다.")
            f.append(Finding("R05-1", "담보채무의 채권자 확인", "확인",
                             f"부동산 담보채무 {_won(secured_debt)}이 있는데 금융채무는 0원으로 입력됐다. 피상속인의 채무로서 금융회사 서류로 확인되는 금액이면 금융채무이므로(영 제19조④, 영 제10조①1호) 순금융재산에서 빼야 하고, 그 경우 순금융재산 {_won(alt_net)} → 공제 {_won(alt_ded)}으로 바뀐다.{effect} "
                             f"또 입력한 채무 총액 {_won(intake.채무)}에 담보채무 {_won(secured_debt)}{'·임대보증금 ' + _won(deposits) if deposits else ''}이 포함돼 있는지, 채무는 증명 자료가 있는지 확인한다(제14조①3호·④).",
                             [(LAW, "제22조", "①"), (LAW, "제14조", "①"), (LAW, "제14조", "④"), (DECREE, "제19조", "④"), (DECREE, "제10조", "①")],
                             "상속개시일 현재 부채증명서·대출 계약서로 채권자와 잔액 확인" + ("; 임대차계약서로 보증금 확인" if deposits else "")))
        elif secured_debt > 0 and intake.금융채무 > 0:
            # 4차 감수 6: 담보채무와 금융채무가 같은 대출인지, 채무 총액에 한 번만 들어갔는지 맞춘다
            same = "같은 금액이라 같은 대출일 가능성이 크다" if secured_debt == intake.금융채무 else "금액이 달라 별도 채무가 섞여 있을 수 있다"
            f.append(Finding("R05-2", "담보채무·금융채무·채무 총액 대조", "확인",
                             f"부동산 담보채무 {_won(secured_debt)}과 금융채무 {_won(intake.금융채무)}은 {same}. 같은 대출이면 채무 총액 {_won(intake.채무)}에는 한 번만 넣고{(', 임대보증금 ' + _won(deposits) + '은 별도 채무로 더한다') if deposits else ''}. "
                             f"금융재산공제의 금융채무 차감(제22조①)과 과세가액의 채무 차감(제14조①3호)은 단계가 달라 같은 대출을 두 곳에서 쓰는 것은 맞지만, 채무 총액 안에서 두 번 세면 과세가액이 과소가 된다. "
                             "대출 잔액증명·담보설정 내역·임대차계약서를 맞춰 채무를 증명한다(제14조④, 영 제10조①1호).",
                             [(LAW, "제14조", "①"), (LAW, "제14조", "④"), (LAW, "제22조", "①"), (DECREE, "제10조", "①")],
                             "부채증명서·등기부 을구·임대차계약서로 채무 구성 확인"))

    # R06 동거주택
    if intake.동거주택 is not None:
        d = intake.동거주택
        reqs = intake.동거주택_요건()
        missing = [k for k, v in reqs.items() if v is None]
        failed = [k for k, v in reqs.items() if v is False]
        if missing and not failed:
            f.append(Finding("R06", "동거주택 상속공제 요건 미확인", "확인",
                             f"확인 안 된 요건: {', '.join(missing)}. 요건을 모두 갖추면 주택가액(담보채무 차감)의 100%를 6억원 한도로 공제한다. 현재 계산에는 넣지 않았다.",
                             [(LAW, "제23조의2", "①")], "주민등록 초본·등기부로 동거·보유 이력 확인"))
        elif failed:
            f.append(Finding("R06", "동거주택 상속공제 요건 미충족", "정보",
                             f"미충족 요건: {', '.join(failed)}. 공제를 적용하지 않았다.", [(LAW, "제23조의2", "①")]))
        else:
            f.append(Finding("R06", "동거주택 상속공제 적용", "정보",
                             f"공제 {_won(c.get('동거주택상속공제', 0))}(한도 6억원).", [(LAW, "제23조의2", "①")]))

    # R07 일괄공제
    호 = {"자녀공제": "제20조①1호", "미성년자공제": "제20조①2호", "연로자공제": "제20조①3호", "장애인공제": "제20조①4호"}
    인적내역 = ", ".join(
        f"{d['항목']} {d['인원']}명 × {_won(d['단위'])}" + (f" × {d['연수']}년" if d.get("연수") else "") + f"({호.get(d['항목'], '제20조①')})"
        for d in c.get("그밖의인적공제_내역", [])) or "없음"
    if intake.배우자_단독상속():
        f.append(Finding("R07", "배우자 단독상속: 일괄공제 불가", "주의",
                         f"배우자가 단독으로 상속받는 경우(민법 제1003조①) 일괄공제 5억원 대신 기초공제 {_won(c.get('기초공제', 0))}(제18조)과 그 밖의 인적공제({인적내역})의 합계 {_won(c.get('인적공제_개별합계', 0))}만 공제된다(제21조②).",
                         [(LAW, "제21조", "②"), (LAW, "제18조", ""), (LAW, "제20조", "①"), ("민법", "제1003조", "①")]))
    elif not intake.기한내신고_예정:
        f.append(Finding("R07", "기한 후 신고 예정: 신고세액공제 없음", "주의",
                         f"기한 안에 신고하지 못하면 신고세액공제 3%(제69조①)가 없고, 무신고·납부지연 가산세가 따로 붙는다(이 세액에 미반영). 일괄공제 5억원은 기한 후 신고라도 선택할 수 있어 "
                         f"{'일괄공제 5억원' if c.get('일괄공제_적용') else '기초+인적공제'}을 적용했다(제21조①). 아예 신고하지 않으면 일괄공제만 적용된다.",
                         [(LAW, "제21조", "①"), (LAW, "제69조", "①")], "기한 내 신고"))
    else:
        f.append(Finding("R07", "일괄공제 선택", "정보",
                         f"기초공제 {_won(c.get('기초공제', 0))}(제18조) + 그 밖의 인적공제 {_won(c.get('그밖의인적공제', 0))}({인적내역}) = {_won(c.get('인적공제_개별합계', 0))}과 일괄공제 5억원 중 큰 금액 → {'일괄공제 5억원' if c.get('일괄공제_적용') else '기초+인적공제'} 적용(제21조①).",
                         [(LAW, "제21조", "①"), (LAW, "제18조", ""), (LAW, "제20조", "①")]))

    # R08 공제 적용 한도 — 한도가 과세가액 그대로면(유증·상속포기·사전증여 차감 없음) 공제가 과세가액보다 크다는 당연한 사실이라 '정보'로만,
    #     과세가액이 0이면 아예 내지 않는다(2026-11-05 세무사 감수 피드백). 차감 요소로 한도가 줄어 공제가 깎인 경우만 '주의'.
    if r.get("과세가액", 0) > 0 and c.get("상속공제_한도전", 0) > c.get("공제적용한도", 0):
        reduced = r.get("과세가액", 0) - c["공제적용한도"]
        if reduced > 0:
            why = f" 이 사례에서 뺀 금액 {_won(reduced)}은 합산한 사전증여 재산가액에서 증여재산공제를 뺀 것이다(제24조 제3호)." if total_gift > 0 else ""
            f.append(Finding("R08", "공제 적용 한도에 걸림", "주의",
                             f"공제 합계 {_won(c['상속공제_한도전'])}이 한도 {_won(c['공제적용한도'])}(과세가액 − 상속인 외 유증·상속포기분·사전증여 과세표준)를 넘어 한도까지만 공제됐다.{why}",
                             [(LAW, "제24조", "")]))
        else:
            f.append(Finding("R08", "공제가 과세가액보다 큼", "정보",
                             f"공제 합계 {_won(c['상속공제_한도전'])}이 과세가액 {_won(r.get('과세가액', 0))}보다 커서 공제는 과세가액까지만 적용되고(제24조) 과세표준은 0원, 상속세는 없다. 공제 항목을 더 찾을 필요는 없다.",
                             [(LAW, "제24조", "")]))

    # R09 세대생략 할증(법 제27조) — 세액에 반영
    if h.세대생략_상속액 > 0:
        내역 = c.get("세대생략할증_내역") or []
        parts = [f"{_won(d['금액'])}{'(미성년, 20억 판정액 ' + _won(d['판정액']) + ')' if d['미성년'] else ''} × {int(d['할증율'] * 100)}% → {_won(d['할증세액'])}" for d in 내역]
        범위 = c.get("세대생략할증_범위")
        if 범위:
            lvl, title = "확인", "세대를 건너뛴 상속 할증: 귀속 미확인으로 상한 적용"
            hold = (f" 상속인 외 수증자에게 준 사전증여 {_won(g.그외에게_5년)} 중 수유자가 받은 금액을 모른다. 수유자분은 총상속재산가액에 들어가고 그 외의 자 분은 빠지므로(제27조 괄호) 할증은 {_won(범위['최소'])}(전부 수유자분)~{_won(범위['최대'])}(전부 그 외의 자 분) 사이다. "
                    "세액표에는 상한을 넣었고 납부할세액은 그만큼 미확정이다. '사전증여.수유자에게_5년'을 적으면 확정된다(0원은 수유자의 사전증여가 없다고 확인된 때만).")
            action = "증여세 신고서로 상속인 외 수증자별 증여액을 확인해 수유자분을 적는다"
        else:
            lvl, title, hold = "주의", "세대를 건너뛴 상속 할증", ""
            action = "손자녀 몫이 대습상속이면 세대생략_상속액에서 제외"
        f.append(Finding("R09", title, lvl,
                         f"자녀가 아닌 직계비속(손자녀 등)이 받는 {_won(h.세대생략_상속액)}에 대해 산출세액 {_won(r.get('산출세액', 0))} × (그 금액 ÷ 총상속재산가액 {_won(c.get('세대생략할증_기준가액') or 0)}) × 할증율로 {_won(r.get('세대생략할증', 0))}을 가산했다"
                         f"(제27조, 할증율 30%. 미성년자는 그 사람이 받는 상속·유증액에 본인의 가산 대상 사전증여를 더한 금액이 20억원을 초과하면 그 몫만 40%이고, 비율의 분자에는 상속·유증액만 쓴다). "
                         f"총상속재산가액은 상속세 과세가액에서 상속인도 수유자도 아닌 자가 받은 사전증여를 뺀 금액이고, 손자녀 몫에는 사전증여를 넣지 않는다(기본통칙 27-0…1). "
                         f"내역: {'; '.join(parts) if parts else '없음'}. 자녀가 상속개시 전 {substitution_reason(intake.상속개시일)} 손자녀가 대신 받는 대습상속(민법 제1001조)은 할증 대상이 아니므로 그 금액은 입력에서 뺀다.{hold}",
                         [(LAW, "제27조", ""), ("민법", "제1001조", "")], action))

    # R17 상속인 외 유증(법 제24조 1호, 제19조①, 제3조의2①②) — 4차 감수 8: 영리법인 수유자는 납세의무 구조가 다르다
    if intake.상속인외_유증액 > 0:
        f.append(Finding("R17", "선순위 상속인이 아닌 자에게 한 유증", "정보",
                         f"선순위 상속인이 아닌 자(손자녀 등 수유자)에게 유증·사인증여한 {_won(intake.상속인외_유증액)}은 공제 적용 한도(제24조 1호)와 배우자공제 한도(제19조①)에서 뺐고, 배우자 몫 후보도 그만큼 줄여 잡았다. "
                         f"수유자(영리법인 제외)는 받은 재산을 기준으로 상속세 납부의무가 있다(제3조의2①). 수유자가 영리법인이면 그 법인은 상속세를 내지 않고, 주주 중 {shareholder_scope(intake.상속개시일)}{'가' if intake.상속개시일 >= SHAREHOLDER_APPLIES else '이'} 지분상당액을 납부한다(제3조의2②). 유언장·사인증여 계약서로 수유자와 금액을 확인한다.",
                         [(LAW, "제24조", ""), (LAW, "제19조", "①"), (LAW, "제3조의2", "①"), (LAW, "제3조의2", "②")], "유언장·사인증여 계약서 확인"))

    # R18 상속포기로 후순위 상속인이 받은 재산(법 제24조 2호) — 정답지 프롬프트 검토 7(2026-11-05)로 입력 연결
    if intake.상속포기_후순위_취득액 > 0:
        f.append(Finding("R18", "상속포기에 따른 후순위 상속인의 취득", "정보",
                         f"선순위 상속인의 상속포기로 후순위 상속인이 받은 {_won(intake.상속포기_후순위_취득액)}은 공제 적용 한도에서 뺐다(제24조 2호). "
                         "상속포기 신고서(가정법원 심판)와 후순위 상속인의 취득 재산을 확인한다. 포기한 상속인에게 간 사전증여는 그대로 가산 대상이다(제13조①).",
                         [(LAW, "제24조", ""), (LAW, "제13조", "①")], "상속포기 심판문·분할협의서 확인"))

    # R16 상속인별 납부할 세액(법 제3조의2①, 영 제3조①) — 4차 감수 5: 취득액 합계가 나목과 다르면 안분을 보류한다
    a = c.get("상속인별")
    if a and a.get("안분_보류"):
        f.append(Finding("R16", "상속인별 납부할 세액: 보류", "확인",
                         f"상속인별 납부할 세액은 계산하지 않았다. {a['안분_보류']} 개인별 증여세액공제는 취득액 없이도 정해지므로(배분대상 세액 × 그 사람 증여 과세표준 ÷ 배분 기준 과세표준) 그대로 반영했다.",
                         [(LAW, "제3조의2", "①"), (DECREE, "제3조", "①")], "분할협의서·채무 승계·장례비 부담 내역으로 각자 취득액을 다시 맞춘다"))
    elif a:
        rows = "; ".join(f"{x['표시']} {_won(x['납부할세액'])}" for x in a["상속인"])
        sp_note = ""
        sp_row = next((x for x in a["상속인"] if x["구분"] == "배우자"), None)
        if sp_row is not None and intake.배우자_실제상속액 is not None and intake.배우자_실제상속액 != sp_row["취득액"]:
            sp_note = (f" 배우자의 안분 취득액 {_won(sp_row['취득액'])}과 배우자공제의 실제 상속액 {_won(intake.배우자_실제상속액)}이 다르다. 배우자공제 명세는 배우자가 받은 재산에서 승계 채무·공과금과 비과세재산을 빼고(제19조①), "
                       "안분 명세는 장례비 귀속까지 반영하므로(영 제3조①1호 다목) 차이가 날 수 있다. 차이가 그 이유인지 확인한다.")
        f.append(Finding("R16", "상속인별 납부할 세액", "정보",
                         f"각자가 받았거나 받을 재산 기준의 비율(영 제3조①: 상속인별 과세표준 상당액 ÷ (과세표준 − 상속인도 수유자도 아닌 자에게 한 증여(제13조①2호)의 과세표준))로 산출세액(할증 포함)을 나누고 각자의 증여세액공제·신고세액공제를 뺐다: {rows}. "
                         f"연대납세의무의 한도는 각자 받았거나 받을 재산(제3조의2③)으로, 상속으로 얻은 자산(가산 증여 포함)에서 부채와 그 상속세·증여세를 뺀 가액이라(영 제3조③) 표의 취득액과는 다른 금액이다.{sp_note}",
                         [(LAW, "제3조의2", "①"), (LAW, "제3조의2", "③"), (DECREE, "제3조", "①"), (DECREE, "제3조", "③")]))

    # R10 신고기한·신고세액공제 — 기한은 국세기본법 제5조①(토·일·공휴일이면 다음날)을 적용한 날짜(4차 감수 1)
    fst = filing_state(intake, today)
    fd_법정, fd = fst.legal, fst.sure_until   # 확정이 아니면 fd는 '그 날까지 신고하면 기한 내가 확실한 날짜'
    fd_note = (deadline_note(fd_법정, fd) if fst.roll.date else "") + uncertain_note(fst.roll, fd_법정)
    fd_basis = ([dated((NTBA, "제5조", "①"), fd_법정), dated(("공휴일에 관한 법률", "제2조", ""), fd_법정)]
                if fst.roll.date and fst.roll.date != fd_법정 else [])
    left = (fd - today).days
    months = "9" if intake.신고_외국주소 else "6"
    lump = "다만 배우자 단독상속이므로 일괄공제는 적용하지 않았다(제21조②)." if intake.배우자_단독상속() else "기한 후라도 신고하면 일괄공제는 선택할 수 있다(제21조①)."
    if intake.신고접수일 is not None and intake.신고접수일 <= fd:
        f.append(Finding("R10", "기한 내 신고 완료", "정보",
                         f"신고 접수일 {intake.신고접수일.isoformat()}이 신고기한 {fd.isoformat()}(상속개시일이 속한 달의 말일부터 {months}개월{fd_note}) 안이다. {FILING_CREDIT_GUIDANCE} (제69조①1호·2호, 현재 {_won(r.get('신고세액공제', 0))}).",
                         [(LAW, "제67조", "①"), (LAW, "제69조", "①")] + fd_basis))
    elif intake.신고접수일 is not None and fst.on_time is not None:
        late = (intake.신고접수일 - fd).days
        f.append(Finding("R10", "기한 후 신고 완료", "주의",
                         f"신고 접수일 {intake.신고접수일.isoformat()}이 신고기한 {fd.isoformat()}{('(' + fd_note[2:] + ')') if fd_note else ''}보다 {late}일 늦은 기한 후 신고다(국세기본법 제45조의3①). 신고세액공제 3%는 없다(제69조①은 기한 내 신고만). {lump} 무신고가산세(국세기본법 제47조의2①)와 납부지연가산세(제47조의4①)는 별도이며 이 세액에 들어 있지 않다. 기한 후 1개월 이내 신고면 무신고가산세 50% 감면 등 감면 구간을 확인한다(제48조②).",
                         [(LAW, "제67조", "①"), (LAW, "제69조", "①"), (NTBA, "제45조의3", "①"), (NTBA, "제47조의2", "①"), (NTBA, "제47조의4", "①"), (NTBA, "제48조", "②")] + fd_basis,
                         "접수증으로 접수일 확인, 가산세는 세무사 계산"))
    elif fst.on_time is None:
        # 공휴일 데이터가 없는 기한은 기한 내·후를 확정하지 않는다. 신고세액공제 3%를 넣고 빼는 판정이 이 기한에 달려 있다.
        basis_day = f"신고 접수일 {intake.신고접수일.isoformat()}" if intake.신고접수일 is not None else f"판정 기준일 {today.isoformat()}"
        f.append(Finding("R10", "신고기한 확정 불가: 기한 내 신고 여부 확인", "확인",
                         f"신고기한을 확정할 수 없다({fd_note.lstrip(', ')}). {basis_day}은 기한 안이 확실한 날짜({fd.isoformat()})보다 늦어 기한 내인지 기한 후인지 알 수 없다. "
                         "이 보고서는 기한 후 신고로 보고 신고세액공제 3%를 넣지 않은 금액을 기본으로 내고, 기한 내 신고였다면 납부할 세액을 '조건별_납부세액'에 함께 낸다. "
                         "기한 후 신고라면 무신고가산세·납부지연가산세가 따로 붙는다(국세기본법 제47조의2①, 제47조의4①).",
                         [(LAW, "제67조", "①"), (LAW, "제69조", "①"), (NTBA, "제47조의2", "①"), (NTBA, "제47조의4", "①")] + fd_basis,
                         "접수일(또는 신고 여부)과 그 해 공휴일 기준 신고기한을 확인해 기한 내 신고였는지 알려 주세요"))
    elif left < 0:
        alt = ""
        if intake.주소_미확인 and not intake.신고_외국주소:
            fd9 = filing_due_date(intake.상속개시일, 외국주소=True)
            alt = f" 피상속인이나 상속인 중 외국에 주소를 둔 사람이 있는 경우에는 기한이 9개월({fd9.isoformat()})이라(제67조④) 아직 기한 안일 수 있다."
        f.append(Finding("R10", "신고기한 경과: 신고 여부 확인", "주의",
                         f"신고기한 {fd.isoformat()}(상속개시일이 속한 달의 말일부터 {months}개월{fd_note})이 판정 기준일({today.isoformat()}) 기준 {-left}일 지났다. 입력에 신고 접수일이 없어 기한 후 신고로 보고 신고세액공제 3%를 넣지 않았다. "
                         f"이미 신고했다면 접수증과 접수일을 확인한다(기한 안 접수였으면 3% 공제가 다시 붙는다). 아직 신고하지 않았다면 기한 후 신고를 준비한다(국세기본법 제45조의3①). {lump}{alt} "
                         "무신고가산세(국세기본법 제47조의2①)와 납부지연가산세(제47조의4①)는 별도이며 이 세액에 들어 있지 않다. 기한 후 신고를 빨리 할수록 무신고가산세 감면 폭이 크다(제48조②).",
                         [(LAW, "제67조", "①"), (LAW, "제67조", "④"), (LAW, "제69조", "①"), (NTBA, "제45조의3", "①"), (NTBA, "제47조의2", "①"), (NTBA, "제47조의4", "①"), (NTBA, "제48조", "②")] + fd_basis,
                         "신고 접수증 확인 → 미신고면 즉시 기한 후 신고"))
    else:
        f.append(Finding("R10", "신고기한과 신고세액공제", "주의" if left < 60 else "정보",
                         f"신고기한 {fd.isoformat()}(상속개시일이 속한 달의 말일부터 {months}개월{fd_note}). 오늘 기준 {left}일 남음. {FILING_CREDIT_GUIDANCE} (제69조①1호·2호). 이 사례의 차감액은 {_won(r.get('증여세액공제', 0))}, 신고세액공제는 {_won(r.get('신고세액공제', 0))}.",
                         [(LAW, "제67조", "①"), (LAW, "제67조", "④"), (LAW, "제69조", "①")] + fd_basis))
    if not fst.roll.confirmed:
        title = "공휴일 판단 불가: 기한 재확인" if fst.roll.unavailable else "공휴일 표 없음: 기한 재확인"
        f.append(Finding("R10-1", title, "확인",
                         f"신고기한 판정에 쓴 공휴일 데이터가 없다({fd_note.lstrip(', ')}). 신고기한·분할기한은 확정값이 아니며 설·추석·대체공휴일·임시공휴일이 말일에 걸리면 기한이 더 늦어진다(국세기본법 제5조①).",
                         [dated((NTBA, "제5조", "①"), fd_법정)], "그 해 공휴일(인사혁신처 월력요항)로 말일 확인"))

    # R11 재산 평가 — 되묻기로 최근 시가를 답한 건은 그 값으로 평가했다고 알리고(정보), 나머지만 주의
    priced = [re for re in intake.부동산 if re.최근_시가 is not None]
    if priced:
        f.append(Finding("R11-0", "최근 시가로 평가한 부동산", "정보",
                         "; ".join(f"{re.종류} {_won(re.가액)}({re.평가기준}) → 최근 거래·감정가 {_won(re.최근_시가)}으로 일반 평가, 담보 특례 비교 후 적용액 {_won(re.평가액)}" for re in priced)
                         + ". 상속개시일 전후 6개월 안의 매매·감정·유사 매매사례가액은 시가로 본다(제60조②, 영 제49조①). 그 금액의 날짜와 근거 서류(계약서·감정평가서)를 확인한다.",
                         [(LAW, "제60조", "②"), (DECREE, "제49조", "①")]))
    weak = [re for re in intake.부동산 if re.평가기준 in ("공시가격", "모름") and re.최근_시가 is None]
    if weak:
        kinds = ", ".join(sorted({re.종류 for re in weak}))
        f.append(Finding("R11", "부동산 평가액이 시가가 아닐 수 있음", "주의",
                         f"{kinds} {len(weak)}건이 공시가격 또는 미확인 기준으로 입력됐다. 상속재산은 상속개시일 현재 시가(매매사례·감정가격 등 포함)가 원칙이고, 시가를 산정하기 어려울 때만 보충적 평가를 쓴다. 시가로 평가되면 세액이 크게 달라질 수 있다.",
                         [(LAW, "제60조", "①"), (LAW, "제60조", "②"), (LAW, "제60조", "③"), (LAW, "제61조", "①")],
                         "평가기간 내 유사 매매사례·감정평가 확인"))
    rented = [re for re in intake.부동산 if re.임대보증금 > 0 and re.연임대료 > 0 and re.최근_시가 is None and re.평가기준 in ("공시가격", "모름")]
    for re in rented:
        used = re.임대료환산가액 > re.가액
        f.append(Finding("R11-1", "임대료 환산가액과 비교한 평가", "정보",
                         f"{re.종류}: 1년 임대료 {_won(re.연임대료)} ÷ 12% + 보증금 {_won(re.임대보증금)} = 환산가액 {_won(re.임대료환산가액)}. 입력 가액 {_won(re.가액)}({re.평가기준})과 비교해 "
                         + (f"큰 쪽인 환산가액 {_won(re.임대료환산가액)}으로 평가했다" if used else f"입력 가액이 더 커서 그대로 두었다")
                         + f"(제61조⑤, 영 제50조⑦, 규칙 제15조의2). 감정가는 이 비교 대상이 아니다. 담보 특례 비교 후 적용액은 {_won(re.평가액)}이다.",
                         [(LAW, "제61조", "⑤"), (DECREE, "제50조", "⑦"), (RULE, "제15조의2", "")]))
    leased = [re for re in intake.부동산 if re.임대보증금 > 0 and re.연임대료 == 0 and re.최근_시가 is None and re.평가기준 in ("공시가격", "모름")]  # 감정가·시가는 임대료 환산 비교 대상이 아니다(제61조⑤는 보충적 평가액과 비교)
    if leased:
        f.append(Finding("R11-1", "임대 중인 부동산의 평가", "확인",
                         f"임대보증금이 있는 부동산 {len(leased)}건. 시가가 없으면 보충적 평가액과 임대료 등 환산가액(1년 임대료 ÷ 12% + 임대보증금, 영 제50조⑦·규칙 제15조의2) 중 큰 금액으로 평가한다(제61조⑤). 임대료를 확인해 평가액을 다시 본다.",
                         [(LAW, "제61조", "⑤"), (DECREE, "제50조", "⑦"), (RULE, "제15조의2", "")], "임대차계약서로 연 임대료 확인"))
    appraised = [re for re in intake.부동산 if re.평가기준 == "감정가"]
    answered = [re for re in appraised if re.감정기관수 is not None and re.감정평가_기간내 is not None]
    if answered and len(answered) == len(appraised):
        # 1단계 되묻기로 기관 수·평가 기간을 답했다. 2곳 이상 + 기간 안이면 정보, 아니면 주의
        bad = [re for re in answered if re.감정기관수 == 1 or not re.감정평가_기간내]
        if bad:
            why = "; ".join((f"{re.종류}: " + ("감정기관 1곳(기준시가 10억원 이하가 아니면 2곳 이상 필요, 제60조⑤·영 제49조⑥)" if re.감정기관수 == 1 else "")
                             + (" · " if re.감정기관수 == 1 and not re.감정평가_기간내 else "")
                             + ("평가서가 상속개시일 전후 6개월 밖(영 제49조①2호)" if not re.감정평가_기간내 else "")) for re in bad)
            f.append(Finding("R11-3", "감정가가 시가로 인정되지 않을 수 있음", "주의",
                             f"{why}. 그 경우 감정가 대신 보충적 평가액이나 다른 시가로 평가될 수 있어 세액이 달라진다. 기준시가와 평가서 날짜를 확인한다.",
                             [(LAW, "제60조", "②"), (LAW, "제60조", "⑤"), (DECREE, "제49조", "①"), (DECREE, "제49조", "⑥")],
                             "감정평가서 날짜·기관 수, 기준시가 확인"))
        else:
            f.append(Finding("R11-3", "감정가의 시가 인정 요건 확인됨", "정보",
                             f"감정가로 입력한 부동산 {len(appraised)}건은 2곳 이상 감정의 평균이고 평가서가 상속개시일 전후 6개월 안이라고 답했다(제60조⑤, 영 제49조①). 감정평가수수료는 영수증으로 확인해 과세표준에서 뺀다(영 제20조의3, 현재 입력 {_won(intake.감정평가수수료)}).",
                             [(LAW, "제60조", "②"), (LAW, "제60조", "⑤"), (DECREE, "제49조", "①"), (DECREE, "제20조의3", "")]))
    elif appraised:
        # 4차 감수 6: 감정가액이 시가로 인정되는 요건
        fee = intake.감정평가수수료
        f.append(Finding("R11-3", "감정가액의 시가 인정 요건", "확인",
                         f"감정가로 입력한 부동산 {len(appraised)}건(합계 {_won(sum(re.가액 for re in appraised))}). 감정가액이 시가로 인정되려면 가격산정기준일과 감정평가서 작성일이 평가기간(상속개시일 전후 6개월) 안이어야 하고(영 제49조①2호), "
                         "둘 이상의 감정기관 평균이 원칙이며 기준시가 10억원 이하 부동산만 하나의 감정기관으로 된다(제60조⑤, 영 제49조⑥). 기관 수 요건은 감정가가 아니라 기준시가로 판정하므로 기준시가를 함께 본다. "
                         "감정가액이 보충적 평가액과 시가의 90% 중 적은 금액에 미달하면 과세관청이 다른 감정기관에 다시 의뢰할 수 있다(영 제49조①2호). "
                         f"감정평가수수료는 영수증으로 확인해 과세표준에서 뺀다(영 제20조의3, 현재 입력 {_won(fee)}).",
                         [(LAW, "제60조", "②"), (LAW, "제60조", "⑤"), (DECREE, "제49조", "①"), (DECREE, "제49조", "⑥"), (DECREE, "제20조의3", "")],
                         "감정평가서(기준일·작성일·기관 수)·기준시가·수수료 영수증 확인"))
    secured = [re for re in intake.부동산 if re.담보채무 > 0 or re.임대보증금 > 0]
    if secured:
        f.append(Finding("R11-2", "저당권 설정 재산의 평가 특례", "정보",
                         f"담보·임대보증금이 있는 부동산 {len(secured)}건. 시가·보충적 평가액과 조정한 담보채권액 중 큰 금액을 실제 평가액에 반영한다. 근저당 채권최고액 한도·적격 신용보증기관 보증액 차감·공동담보 안분·동일 임대보증금 중복을 조정한다. "
                         + '; '.join(f"일반 평가액 {_won(re.일반평가액)}, 특례가액 {_won(re.담보특례가액) if re.담보특례가액 is not None else '미확인'}, 적용액 {_won(re.평가액)}" for re in secured),
                         [(LAW, "제66조", ""), (DECREE, "제63조", "①"), (DECREE, "제63조", "②")]))

    # R13 단기재상속 세액공제
    if intake.단기재상속_10년내:
        cap30 = max(r.get("산출세액", 0) - r.get("증여세액공제", 0), 0)  # 외국납부세액공제는 입력 없음(0)
        tail = "한도가 0원이라 지금 입력에서는 공제할 여지가 없다." if cap30 == 0 else "이 사전 점검 세액에는 반영하지 않았다."
        f.append(Finding("R13", "단기재상속 세액공제", "정보",
                         f"앞선 상속(10년 내)에서 상속세가 부과된 재산 중 이번에 다시 상속되는 부분에 대해 앞선 상속세 상당액을 공제한다(제30조①, 공제율은 경과 연수에 따라 100%~10%, 제30조②). 공제 한도는 산출세액에서 증여세액공제·외국납부세액공제를 뺀 금액(제30조③)이고, 현재 입력에서는 {_won(cap30)}이다. {tail}",
                         [(LAW, "제30조", "①"), (LAW, "제30조", "②"), (LAW, "제30조", "③")], "앞선 상속세 신고서 확보 후 세무사 계산"))

    # R12 납부 방법
    pay = r.get("납부할세액", 0)
    if pay > 20_000_000:
        fin = intake.금융재산
        real_sec = sum(re.가액 for re in intake.부동산)
        estate = intake.총상속재산 + intake.간주상속재산
        물납 = real_sec * 2 > estate and pay > fin
        # 4차 감수 7: 요건 3호는 영 제73조⑤ 금융재산(금전·예금·적금·부금·계금·출자금·특정금전신탁·보험금·공제금·어음)의 가액과 납부세액을 그대로 비교한다.
        # 금융회사 채무·처분 가능 상장유가증권 차감은 신청 가능액 한도(영 제73조①2호)에서만 쓴다.
        한도문 = "신청 가능액 한도(영 제73조①2호)는 납부세액에서 (영 제73조⑤ 금융재산 − 금융회사 채무)와 처분 가능한 상장유가증권을 뺀 금액이고, 부동산·유가증권분 세액(1호)과 비교해 작은 쪽이다."
        if 물납:
            물납문 = f"물납 요건(제73조①1~3호: 부동산·유가증권이 상속재산의 1/2 초과, 납부세액 2천만원 초과, 납부세액이 영 제73조⑤ 금융재산 가액 초과)은 입력 기준으로 충족 가능하다. {한도문}"
        else:
            물납문 = (f"물납 요건(제73조①1~3호) 중 3호는 납부세액 {_won(pay)}과 영 제73조⑤ 금융재산(금전·예금·적금·보험금·공제금 등, 채무 차감 없음)의 가액을 비교한다. 입력한 금융재산 {_won(fin)}이 전부 그 금융재산이면 세액이 이를 넘지 않아 미충족이다. "
                     f"상장주식·펀드가 섞여 있으면 그만큼 빼고 다시 비교해야 하므로 구성이 확인되기 전까지는 조건부다. {한도문}" if pay <= fin else
                     f"물납 요건(제73조①1~3호)은 부동산·유가증권이 상속재산의 1/2을 넘지 않아 입력 기준으로는 미충족이다.")
        f.append(Finding("R12", "분납·연부연납·물납", "정보",
                         f"납부세액 {_won(pay)}. 1천만원 초과이므로 납부기한 후 2개월 내 분납 가능, 2천만원 초과이므로 담보 제공 시 연부연납 신청 가능. {물납문}",
                         [(LAW, "제70조", "②"), (LAW, "제71조", "①"), (LAW, "제73조", "①"), (DECREE, "제73조", "①"), (DECREE, "제73조", "⑤")],
                         None if 물납 or pay > fin else "금융재산을 예금·보험·증권별 잔고명세로 구분"))
    elif pay > 10_000_000:
        f.append(Finding("R12", "분납", "정보",
                         f"납부세액 {_won(pay)}. 1천만원 초과이므로 납부기한 후 2개월 내 분납 가능.", [(LAW, "제70조", "②")]))

    # 계산 모듈이 남긴 확인필요
    for i, note in enumerate(j.get("확인필요", []) or [], 1):
        f.append(Finding(f"C{i:02d}", "계산 모듈 확인 필요", "확인", note, []))

    for item in f:
        if item.id == 'R02' and intake.추정상속:
            item.근거.extend(PRESUMED_RULINGS)
        if item.id == 'R11-2' and any(re.담보_미확인 for re in secured):
            item.수준 = '확인'
            item.내용 += ' 담보 평가 확정 보류: 미확인 재산은 일반 평가액만 잠정 사용했다. 세액과 분할안도 미확정이다.'
            item.조치 = '등기부·부채증명서·보증서·공동담보 평가명세·임대차계약서 확인'
    return f
