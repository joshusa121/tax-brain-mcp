"""해야 할 일 일정표(분쟁 예방 E). 상속개시일 하나로 기한을 날짜로 계산한다. 조문은 2025-12-31 기준 law_article로 확인(2026-11-08).

- 사망신고: 사망 사실을 안 날부터 1개월(가족관계의 등록 등에 관한 법률 제84조①). 안 날을 모르므로 사망일 기준으로 적는다.
- 상속포기·한정승인: 상속개시 있음을 안 날부터 3개월(민법 제1019조①). 역시 사망일 기준 참고 날짜. 말일이 토·일·공휴일이면 다음날(민법 제161조).
- 상속세 신고·납부: 상속개시일이 속한 달의 말일부터 6개월, 외국 주소면 9개월(법 제67조①·④), 토·일·공휴일이면 다음날(국세기본법 제5조①). rules.filing_due_date 그대로.
- 연부연납 신청: 신고서와 함께 제출(법 제71조①, 영 제67조①). 납부세액 2천만원 초과일 때.
- 취득세(부동산): 상속개시일이 속한 달의 말일부터 6개월, 외국 주소 상속인이 있으면 9개월(지방세법 제20조①). 토·일·공휴일이면 다음날(지방세기본법 제24조①).
- 배우자 몫 분할·등기: 신고기한 다음날부터 9개월(법 제19조②). rules.spouse_split_deadline 그대로.
- 사전증여재산 조회 신청: 국세청 안내(신고기한 14일 전까지 신청, 7일 뒤 홈택스 조회). 법 조문이 아니라 안내라서 근거에 '국세청 안내'로 적는다.
- 안심상속 원스톱 서비스: 정부24 안내(사망일이 속한 달의 말일부터 1년 이내). 자료마다 6개월·1년이 엇갈려 '확인 필요' 표시.
- 상속재산분할협의서·상속등기: 기한 없음(민법 제1013조①). 취득세 기한은 따로 있다.
"""

from __future__ import annotations

from datetime import date, timedelta

from .holidays import FIRST_EFFECTIVE, Roll, dated, roll_civil, roll_tax
from .rules import add_months, filing_deadline
from .schema import Intake
from .verification import address_caveats, SPOUSE_DEADLINE_UNVERIFIED, FILING_CREDIT_GUIDANCE, ADDRESS_RULING

LAW = "상속세 및 증여세법"
NTBA = "국세기본법"
LOCAL_BASIC = "지방세기본법"
HOLIDAY_ACT = "공휴일에 관한 법률"
HOLIDAY_REG = "관공서의 공휴일에 관한 규정"


def _tax_calendar_basis(first: list, roll: Roll, legal: date) -> list:
    """세법 기한을 옮긴 날의 근거: 기한 특례 조문 + 공휴일 정의(+ 대체공휴일을 밟았으면 법 제3조; 지정 기준은 규정 제3조).
    4번째 값은 이 기한의 법정 말일이며 근거의 시행본은 그 날짜에 시행 중인 것이다."""
    out = [dated(first, legal), dated([HOLIDAY_ACT, "제2조", ""], legal)]
    if roll.substitute_used:
        out.append(dated([HOLIDAY_ACT, "제3조", ""], legal))
    return [list(x) for x in out]


def _shifted(roll: Roll, legal: date) -> bool:
    return roll.date is not None and roll.date != legal


def _unconfirmed(roll: Roll, legal: date) -> str:
    if roll.unavailable:
        return (f"확인 필요: 법정 말일 {legal.isoformat()}이 보유한 공휴일 규정 시행본({FIRST_EFFECTIVE.isoformat()}~) 이전이라 공휴일 여부를 판단하지 못해 날짜를 확정하지 않았다. "
                "그때 시행 중이던 공휴일 규정으로 법정 말일을 직접 확인한다")
    if roll.confirmed:
        return ""
    years = "·".join(f"{y}년" for y in roll.unconfirmed_years)
    return (f"확인 필요: {years} 공휴일 표(설·추석·임시공휴일 날짜)가 없어 확정하지 못했다. 이 날짜는 현행 규정에서 토·일·고정 공휴일·계산 가능한 대체공휴일만 반영한 "
            "가장 이른 가능 날짜이며 더 늦어질 수 있다. 그 해 월력요항(인사혁신처)으로 말일을 확인한다")


FILING_BASIS = [[LAW, "제67조", "①"], [LAW, "제69조", "①"], [LAW, "제71조", "①"], [LAW, "제71조", "②1호나목"]]


def _status(d: date | None, today: date) -> tuple[str, int | None]:
    if d is None:
        return "기한없음", None
    left = (d - today).days
    if left < 0:
        return "지남", left
    if left <= 60:
        return "임박", left
    return "예정", left


def timeline(intake: Intake, today: date | None = None) -> dict:
    """[{id, 제목, 기준, 날짜, 상태, 남은일, 설명, 근거[(법령, 조, 항)], 비고}] 날짜순. 법정 말일이 휴일이라 옮긴 날은 비고에 적는다."""
    today = today or date.today()
    d0 = intake.상속개시일
    foreign = intake.신고_외국주소
    legal_filing = filing_deadline(d0, 외국주소=foreign)
    filing_roll = roll_tax(legal_filing)
    filing = filing_roll.date
    acq_foreign = intake.상속인.외국주소_있음 is True
    acq_legal = filing_deadline(d0, 외국주소=acq_foreign)
    acq_roll = roll_tax(acq_legal)
    acq = acq_roll.date
    split_legal = add_months(legal_filing + timedelta(days=1), 9) - timedelta(days=1)  # 법 제19조② 신고기한 다음날부터 9개월
    split_roll = roll_tax(split_legal)
    renounce_legal = add_months(d0, 3)
    renounce_roll = roll_civil(renounce_legal)  # 민법 제161조·공휴일 규정(시점별). 세법 기한 달력과 다르다
    renounce = renounce_roll.date
    items = [
        {"id": "death_report", "제목": "사망신고", "기준": "사망 사실을 안 날부터 1개월", "날짜": add_months(d0, 1), "설명": "주민센터(읍·면·동)에 진단서나 검안서를 붙여 신고한다. 안심상속 원스톱 서비스는 이때 같이 신청하는 것이 편하다.",
         "근거": [["가족관계의 등록 등에 관한 법률", "제84조", "①"]], "비고": "안 날을 모르면 사망일로 계산했다"},
        {"id": "renounce", "제목": "상속포기·한정승인 결정", "기준": "상속개시 있음을 안 날부터 3개월", "날짜": renounce, "설명": "빚이 재산보다 많으면 이 안에 가정법원에 포기나 한정승인을 신청한다. 포기하면 유류분 청구권도 없어진다. 다른 상속인이 생전에 많이 받았다면 포기 전에 유류분 행사 여부부터 정한다.",
         "근거": [["민법", "제1019조", "①"]] + ([["민법", "제161조", ""], list(dated([HOLIDAY_REG, "제2조", ""], renounce_legal))] + ([list(dated([HOLIDAY_REG, "제3조", ""], renounce_legal))] if renounce_roll.substitute_used else []) if _shifted(renounce_roll, renounce_legal) else []),
         "비고": "안 날을 모르면 사망일로 계산했다. 기간 연장은 가정법원 청구" + (f". 법정 말일 {renounce_legal.isoformat()}이 휴일이라 다음 평일로 옮김(민법 제161조)" if _shifted(renounce_roll, renounce_legal) else "")},
        {"id": "gift_lookup", "제목": "사전증여재산 조회 신청(홈택스)", "기준": "상속세 신고기한 14일 전까지", "날짜": filing - timedelta(days=14) if filing else None, "설명": "돌아가신 분이 신고한 증여를 상속인이 신청해 볼 수 있다. 신청 7일 뒤 홈택스 조회. '누가 몰래 받았나'를 서류로 확인하는 길이고, 조회되지 않은 증여도 합산 신고 의무는 그대로다.",
         "근거": [["국세청 안내", "상속재산 및 사전증여재산 확인 신청", ""]], "비고": "법 조문이 아니라 국세청 안내 기준"},
        {"id": "filing", "제목": "상속세 신고·납부", "기준": "상속개시일이 속한 달의 말일부터 " + ("9개월(외국 주소)" if foreign else "6개월"), "날짜": filing, "설명": FILING_CREDIT_GUIDANCE + " 납부세액이 2천만원을 넘으면 연부연납(그 밖의 상속재산은 허가일부터 최대 10년, 담보 필요)을 신고서와 함께 신청할 수 있다.",
         "근거": FILING_BASIS + ([[LAW, "제67조", "④"], list(ADDRESS_RULING)] if foreign or intake.주소_미확인 else []) + (_tax_calendar_basis([NTBA, "제5조", "①"], filing_roll, legal_filing) if _shifted(filing_roll, legal_filing) else []),
         "비고": f"법정 말일 {legal_filing.isoformat()}이 휴일이라 다음 평일로 옮김" if _shifted(filing_roll, legal_filing) else ""},
        {"id": "acq_tax", "제목": "취득세 신고·납부(부동산)", "기준": "상속개시일이 속한 달의 말일부터 " + ("9개월(외국 주소 상속인)" if acq_foreign else "6개월"), "날짜": acq, "설명": "집·땅을 상속받으면 상속세와 별도로 시·군·구에 취득세를 신고·납부한다. 상속등기 자체는 기한이 없지만 취득세 기한은 있다.",
         "근거": [["지방세법", "제20조", "①"]] + (_tax_calendar_basis([LOCAL_BASIC, "제24조", "①"], acq_roll, acq_legal) if _shifted(acq_roll, acq_legal) else []), "비고": f"법정 말일 {acq_legal.isoformat()}이 휴일이라 다음 평일로 옮김" if _shifted(acq_roll, acq_legal) else ""},
        {"id": "onestop", "제목": "안심상속 원스톱 서비스 신청(정부24)", "기준": "사망일이 속한 달의 말일부터 1년", "날짜": add_months(date(d0.year, d0.month, 1), 13) - timedelta(days=1), "설명": "금융·부동산·연금·세금·자동차를 한 번에 조회한다. 가능하면 사망신고 때 같이 신청한다.",
         "근거": [["정부24 안내", "안심상속 원스톱 서비스", ""]], "비고": "확인 필요: 안내 자료마다 6개월·1년이 엇갈린다. 정부24 원문 기준 1년"},
        {"id": "spouse_split", "제목": "배우자 몫 분할·등기 완료", "기준": "신고기한 다음날부터 9개월", "날짜": split_roll.date, "설명": "배우자상속공제를 5억원 넘게 받으려면 이 날까지 배우자 몫을 실제로 나누고 등기·명의 변경까지 마친 뒤 신고해야 한다.",
         "근거": [[LAW, "제19조", "②"]] + (_tax_calendar_basis([NTBA, "제5조", "①"], split_roll, split_legal) if _shifted(split_roll, split_legal) else []),
         "비고": SPOUSE_DEADLINE_UNVERIFIED} if intake.상속인.배우자 else None,
        {"id": "agreement", "제목": "상속재산분할협의서 작성 · 상속등기", "기준": "기한 없음", "날짜": None, "설명": "상속인 전원이 협의해 분할하고(민법 제1013조①) 전원 인감으로 서명한다. 등기 기한은 없지만 취득세와 배우자 분할 기한은 위에 있다.",
         "근거": [["민법", "제1013조", "①"], ["민법", "제921조", ""]], "비고": "미성년 상속인과 친권자 등의 이해상반행위에 해당하면 특별대리인 선임 청구(민법 제921조)"},
    ]
    items = [x for x in items if x]
    rolls = {"renounce": (renounce_roll, renounce_legal), "filing": (filing_roll, legal_filing), "acq_tax": (acq_roll, acq_legal),
             "spouse_split": (split_roll, split_legal), "gift_lookup": (filing_roll, legal_filing)}   # 사전증여 조회일은 신고기한에서 파생된다
    out = []
    for x in items:
        st, left = _status(x["날짜"], today)
        pair = rolls.get(x["id"])
        if pair is not None and not pair[0].confirmed:
            roll, legal = pair
            note = _unconfirmed(roll, legal)
            if x["id"] == "gift_lookup":
                note = note.replace("확인 필요: ", "확인 필요: 신고기한이 확정되지 않아 ", 1)
            x = {**x, "비고": (x["비고"] + ". " if x["비고"] else "") + note, "날짜확정": False}
            if roll.unavailable:
                if x["id"] != "gift_lookup":
                    x["법정_말일"] = legal.isoformat()
                st, left = "확인필요", None
            elif st == "지남":
                st = "확인필요"   # 가장 이른 가능 날짜가 지났어도 실제 기한은 더 늦어질 수 있다
        out.append({**x, "날짜": x["날짜"].isoformat() if x["날짜"] else None, "상태": st, "남은일": left})
    out.sort(key=lambda x: (x["날짜"] is None, x["날짜"] or ""))
    return {"기준일": today.isoformat(), "상속개시일": d0.isoformat(), "항목": out,
            "미확인": address_caveats(intake) + ([SPOUSE_DEADLINE_UNVERIFIED] if intake.상속인.배우자 else []),
            "안내": "세금 기한(상속세·취득세)과 상속포기·한정승인 기한은 법정 말일이 토·일·공휴일이면 다음 평일로 옮겼다(국세기본법 제5조①, 지방세기본법 제24조①, 민법 제161조). 세금 기한은 근로자의 날·노동절(5/1)을 해마다 쉬는 날로, 상속포기 기한은 「관공서의 공휴일에 관한 규정」의 그 날짜 시행본에 따라 노동절을 2026-05-01부터, 제헌절을 2026-05-11부터 공휴일로 본다. 공휴일 표가 없는 해는 가장 이른 가능 날짜만 내고 확인 필요로 표시한다. 사망신고·상속포기 기한은 '안 날' 기준이라 사망일로 적은 참고 날짜다."}
