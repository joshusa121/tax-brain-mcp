"""보고서 조립. 계산·판정·시나리오를 한 구조로 모으고 마크다운으로 그린다.

모든 금액은 '추정'이다. 보고서 머리와 끝에 그 표기와 세무사 상담 안내를 고정한다.
"""

from __future__ import annotations

from datetime import date

from ..vendor.upstage_calc.calc import inheritance_tax
from .holidays import dated
from .rules import deadline_note, filing_state, run_rules, uncertain_note
from .scenarios import spouse_split_table
from .schema import Intake
from .constants import LAW_AS_OF, LAW_CHECKED
from .verification import review_caveats, PRESUMED_RULINGS, SKIP_RULING, ADDRESS_RULING

DISCLAIMER = (
    "이 보고서는 입력한 내용만으로 계산한 사전 점검 추정치입니다. 재산 평가, 사전증여, 분할 방식에 따라 실제 세액은 달라집니다. "
    "신고 전에 세무사와 상담하세요. 판단과 승인은 사람이 합니다."
)
NOT_INCLUDED_BASIS = [("상속세 및 증여세법", "제29조", ""), ("상속세 및 증여세법", "제30조", "①")]
NOT_INCLUDED = ["단기재상속 세액공제(제30조)", "외국납부세액공제(제29조)", "무신고·납부지연 가산세", "가업·영농상속공제"]
SCOPE = "피상속인이 거주자인 상속만 계산한다. 비거주자 계산, 비상장주식·가업재산 평가는 범위 밖이다."  # 4차 감수 9
ROUNDING = ("국고금 관리법", "제47조", "①")  # 납부 단계 10원 미만 끝수 버림


def payable_amount(n: int) -> int:
    """납부 단위 금액: 10원 미만 끝수를 버린다(국고금 관리법 제47조①). 원 단위 계산값은 따로 보존한다."""
    return int(n) // 10 * 10


def filing_status(rep: dict) -> str:
    """신고기한 상태 한 문장. 마크다운 보고서와 질문 답(ask.summarize)이 같은 문장을 쓴다."""
    if rep.get("기한내신고_판정") == "미확인":
        c = rep.get("조건별_납부세액") or {}
        return ("신고기한 미확정(공휴일 데이터 없음) → 기한 내 신고인지 확인 필요. 기본 계산은 기한 후 신고(신고세액공제 없음)"
                + (f", 기한 내 신고라면 납부할세액 {c['기한 내 신고라면']:,}원" if c else ""))
    if rep.get("신고접수일"):
        return f"접수일 {rep['신고접수일']} → " + ("기한 내 신고 완료(신고세액공제 3% 적용)" if rep["기한내신고_적용"] else "기한 후 신고 완료(신고세액공제 없음, 가산세 미반영)")
    if rep["기한내신고_적용"]:
        return "기한 내 신고 예정으로 계산(신고세액공제 3% 적용)"
    return f"신고 여부 미확인·기한 경과(판정 기준일 {rep['판정기준일']} 기준 이미 지남) → 기한 후 신고로 계산(신고세액공제 없음, 가산세 미반영)"


def _filing_unverified(fst, legal) -> str:
    base = "신고기한 미확인: " + ("공휴일 규정 시행본 보유 범위 밖이라" if fst.roll.unavailable else "공휴일 표가 없어") + f" 법정 말일 {legal.isoformat()}의 실제 기한을 확정하지 못했다"
    if fst.on_time is None:
        return base + ". 기한 내 신고 여부에 따라 신고세액공제 3%가 달라지므로 기한 후 신고로 계산한 금액과 기한 내 신고라면의 금액('조건별_납부세액')을 함께 본다. 접수일과 기한을 확인해 알려 달라"
    return base + ("(가장 이른 가능 날짜 " + fst.sure_until.isoformat() + " 이전이라 기한 내 판정은 유지)" if not fst.roll.unavailable else "(법정 말일 이전이라 기한 내 판정은 유지)")


def build_report(intake: Intake, today: date | None = None) -> dict:
    today = today or date.today()
    fst = filing_state(intake, today)
    deadline_법정, deadline = fst.legal, fst.sure_until   # 기한이 확정이 아니면 deadline은 '그 날까지 신고하면 기한 내가 확실한 날짜'
    # 신고 접수일이 있으면 그 날짜로 기한 내/후를 판정한다. 없으면 '기한 내 신고 예정'이라 답했어도 기한이 지났으면
    # 기한 후 신고로 계산한다(법 제69조①은 제67조 기한 내 신고만). 신고 여부 미확인 상태는 R10이 확인 항목으로 낸다.
    # 공휴일 데이터가 없는 기한(표 없는 해·보유한 시행본 이전)은 기한 내·후를 확정하지 않는다(fst.on_time is None).
    # 이때 기본 계산은 기한 후(신고세액공제 없음)로 하고, 기한 내였다면의 금액을 조건별로 함께 낸다.
    on_time = fst.on_time is True
    kwargs = intake.to_calc_kwargs(기한내신고=on_time)
    calc = inheritance_tax(**kwargs)
    if "error" in calc:
        return {"오류": calc, "입력": intake.model_dump(mode="json")}
    conditional = None
    if fst.on_time is None:
        alt = inheritance_tax(**intake.to_calc_kwargs(기한내신고=True))
        if "error" not in alt:
            conditional = {"기한 내 신고라면": alt["결과"]["납부할세액"], "기한 후 신고라면": calc["결과"]["납부할세액"],
                           "차이(신고세액공제)": calc["결과"]["납부할세액"] - alt["결과"]["납부할세액"]}
    findings = run_rules(intake, calc, today=today)
    scenarios = spouse_split_table(intake, calc, 기한내신고=on_time) if intake.상속인.배우자 else []

    citations: list[list[str]] = []
    seen = set()
    for b in calc.get("근거", []):
        key = tuple(b[:3])
        if key not in seen:
            seen.add(key)
            citations.append([b[0], b[1], b[2]])
    extra_basis = (PRESUMED_RULINGS if intake.추정상속 else []) + ([SKIP_RULING] if intake.상속인.세대생략_상속액 else [])
    if intake.신고_외국주소 or intake.주소_미확인:
        extra_basis.append(('상속세 및 증여세법', '제67조', '④'))
        extra_basis.append(ADDRESS_RULING)
    for b in extra_basis:
        if b not in seen:
            seen.add(b)
            citations.append(list(b))
    for fd in findings:
        for b in fd.근거:
            if b not in seen:
                seen.add(b)
                citations.append(list(b))
    if scenarios:
        for b in (("상속세 및 증여세법", "제19조", "①"), ("상속세 및 증여세법", "제19조", "②"), ("상속세 및 증여세법", "제19조", "④")):  # 시나리오 각주(한도 도달·5억 최저)
            if b not in seen:
                seen.add(b)
                citations.append(list(b))
    for b in NOT_INCLUDED_BASIS:  # '넣지 않은 것' 안내에 적는 조문도 검증 목록에 넣는다(3차 감수 10)
        if b not in seen:
            seen.add(b)
            citations.append(list(b))
    for b in (ROUNDING, ("상속세 및 증여세법", "제3조의2", "①")) + ((dated(("국세기본법", "제5조", "①"), deadline_법정), dated(("공휴일에 관한 법률", "제2조", ""), deadline_법정)) if fst.roll.date and fst.roll.date != deadline_법정 else ()):  # 끝수 각주·기한 특례
        if b not in seen:
            seen.add(b)
            citations.append(list(b))

    for row in scenarios:
        if "오류" not in row:
            row["납부할세액_납부단위"] = payable_amount(row["납부할세액"])

    rep = {
        "표기": "사전 점검(추정)",
        "판정기준일": today.isoformat(),
        "법령확인일": LAW_CHECKED,
        "신고기한": deadline.isoformat(),
        "신고기한_확정": fst.roll.confirmed,
        "신고기한_법정말일": deadline_법정.isoformat(),
        "신고접수일": intake.신고접수일.isoformat() if intake.신고접수일 else None,
        "기한내신고_적용": on_time,
        "기한내신고_판정": "확정" if fst.on_time is not None else "미확인",
        "조건별_납부세액": conditional,
        "법령기준일": LAW_AS_OF,
        "입력": intake.model_dump(mode="json"),
        "계산입력": kwargs,
        "세액": calc["결과"],
        "납부할세액_납부단위": payable_amount(calc["결과"]["납부할세액"]),
        "배우자_단독상속": intake.배우자_단독상속(),
        "계산내역": calc["계산"],
        "판단": calc["판단"],
        "점검": [f.to_dict() for f in findings],
        "분할시나리오": scenarios,
        "확인필요_입력": list(intake.unknown),
        "미확인": review_caveats(intake) + ([] if fst.roll.confirmed else [_filing_unverified(fst, deadline_법정)]),
        "미반영": NOT_INCLUDED,
        "적용범위": SCOPE,
        "근거": citations,
        "안내": DISCLAIMER,
    }
    # 웹(web/app)이 그대로 표시하는 보조 필드. 문장과 조문 매핑은 여기 한 곳에서만 만들고 마크다운도 같은 값을 쓴다.
    rep["분할안내"] = split_guidance(rep)
    rep["세액_근거"] = step_basis(rep)
    return rep


def split_guidance(rep: dict) -> str | None:
    """3절(배우자 몫) 아래 설명문. 단독상속이면 비교 표 대신 두 문장, 공동상속이면 5억 최저·한도 도달·분할기한·2차 상속·끝수 안내.
    JSON의 '분할안내'와 마크다운이 같은 문자열을 쓴다."""
    rows = rep.get("분할시나리오") or []
    if not rows:
        return None
    if rep.get("배우자_단독상속"):
        full = next((r for r in rows if r["시나리오"] == "단독상속 전액"), rows[0])
        return (f"배우자가 유일한 상속인(민법 제1003조①)이어서 비교할 분할안은 없다. 배우자가 분할 가능한 순재산 {_won(full['배우자_실제상속액'])}(상속재산 − 채무 − 공과금)을 전부 취득하는 가정은 1절에 반영했다. "
                "유증이나 상속포기로 다른 사람이 재산을 받으면 받는 사람과 금액을 확인해 공제 한도(제24조)와 납세의무를 다시 계산한다.")
    rounded = [f"{r['시나리오']} {_won(r['납부할세액_납부단위'])}" for r in rows if "오류" not in r and r["납부할세액_납부단위"] != r["납부할세액"]]
    note = ""
    if rounded:
        note = " 실제 납부 시에는 납부 단위별로 10원 미만 끝수를 버리므로(국고금 관리법 제47조①) 한 건으로 납부한다고 가정하면 " + ", ".join(rounded) + "이다."
    return ("배우자 몫이 없거나 5억원 미만이면 5억원을 공제하고(제19조④), 정확히 5억원이면 제1항·제2항으로 같은 금액이 된다. 배우자공제 한도(제19조①)에 이를 때까지는 몫이 늘수록 세액이 줄 수 있지만, 한도에 도달한 뒤에는 더 받아도 이번 상속세는 줄지 않는다. "
            "배우자 몫은 분할기한(제19조②)까지 분할·등기해야 공제된다. 배우자 사망 시 2차 상속에서 다시 과세되므로 분쟁 방지와 2차 상속을 함께 보고 정한다." + note)


def step_basis(rep: dict) -> dict[str, list[list[str]]]:
    """1절 세액표 각 단계에 붙는 적용 조문. 보고서 '근거' 목록에 이미 있는 조문만 쓰므로 인용 검증 대상이 늘지 않는다."""
    L, D = "상속세 및 증여세법", "상속세 및 증여세법 시행령"
    s, c = rep["세액"], rep["계산내역"]
    m: dict[str, list[list[str]]] = {
        "상속재산가액": [[L, "제13조", "①"]],
        "추정상속재산": [[L, "제15조", "①"], [D, "제11조", "④"]],
        "과세가액": [[L, "제13조", "①"], [L, "제14조", "①"], [L, "제15조", "①"]],
        "상속공제_합계": [[L, "제18조", ""], [L, "제20조", "①"], [L, "제21조", "①"]]
        + ([[L, "제19조", "①"]] if c.get("배우자상속공제") else [])
        + ([[L, "제22조", "①"]] if c.get("금융재산상속공제") else [])
        + ([[L, "제23조의2", "①"]] if c.get("동거주택상속공제") else [])
        + [[L, "제24조", ""]],
        "과세표준": [[L, "제25조", "①"]],
        "산출세액": [[L, "제26조", ""]],
        "신고세액공제": [[L, "제69조", "①"]],
        "납부할세액": [[L, "제26조", ""]] + ([[L, "제27조", ""]] if s.get("세대생략할증") else [])
        + ([[L, "제28조", "①"]] if s.get("증여세액공제") else []) + [[L, "제69조", "①"], [L, "제3조의2", "①"]],
    }
    if s.get("세대생략할증"):
        m["세대생략할증"] = [[L, "제27조", ""]]
    if s.get("증여세액공제") or c.get("증여세액공제_입력"):
        m["증여세액공제"] = [[L, "제28조", "①"], [L, "제28조", "②"]]
    known = {tuple(b) for b in rep["근거"]}
    return {k: [b for b in v if tuple(b) in known] for k, v in m.items()}


def _won(n) -> str:
    return f"{int(n):,}원" if isinstance(n, (int, float)) else str(n)


def citation_text(c: list[str]) -> str:
    법령, 조, 항 = c[0], c[1], (c[2] or "")
    for i, mark in enumerate("①②③④⑤⑥⑦⑧⑨⑩", 1):
        항 = 항.replace(mark, f"제{i}항")
    return f"{법령} {조}{(' ' + 항) if 항 else ''}".strip()


def render_markdown(rep: dict) -> str:
    if "오류" in rep:
        return f"# 상속세 사전 점검 — 계산 불가\n\n{rep['오류']}\n"
    L: list[str] = []
    s, c = rep["세액"], rep["계산내역"]
    L.append(f"# 상속세 사전 점검 보고서 ({rep['표기']})\n")
    L.append(f"> {rep['안내']}\n")
    L.append(f"- 판정 기준일: {rep['판정기준일']} (기한·남은 일수는 이 날짜 기준)")
    L.append(f"- 법령 확인일: {rep['법령확인일']}")
    status = filing_status(rep)
    shift = deadline_note(date.fromisoformat(rep.get("신고기한_법정말일", rep["신고기한"])), date.fromisoformat(rep["신고기한"]))
    if not rep.get("신고기한_확정", True):
        shift = ", 확정하지 못한 기한: 기한 안이 확실한 날짜"
    L.append(f"- 신고기한: {rep['신고기한']}{('(' + shift[2:] + ')') if shift else ''} → {status}")
    L.append(f"- 적용 범위: {rep.get('적용범위', SCOPE)}\n")
    for note in rep.get('미확인', []):
        L.append(f'- 주의: {note}')
    L.append("## 1. 예상 세액\n")
    L.append("| 단계 | 금액 |\n|---|---|")
    presumed = s.get("추정상속재산", 0)
    L.append(f"| 상속재산가액(본래 재산 + 간주상속재산) | {_won(s.get('상속재산가액', 0) - presumed)} |")
    L.append(f"| 추정상속재산 가산 | {_won(presumed)} |")
    L.append(f"| 총상속재산가액(추정상속재산 포함) | {_won(s.get('상속재산가액', 0))} |")
    rows = ["과세가액", "상속공제_합계", "과세표준", "산출세액"]
    if s.get("세대생략할증"):
        rows.append("세대생략할증")
    if s.get("증여세액공제") or c.get("증여세액공제_입력"):
        rows.append("증여세액공제")
    rows += ["신고세액공제"]
    for k in rows:
        L.append(f"| {k} | {_won(s.get(k, 0))} |")
    L.append(f"| 납부할세액 | {_won(s.get('납부할세액', 0))} |")
    if rep["납부할세액_납부단위"] != s.get("납부할세액", 0):
        L.append(f"\n실제 납부 시에는 납부 단위별로 10원 미만 끝수를 버린다(국고금 관리법 제47조①). 한 건으로 납부한다고 가정하면 {_won(rep['납부할세액_납부단위'])}. 상속인이 여럿이면 각자 받은 재산 비율로 나눠 낸다(제3조의2①).")
    parts = [f"{k} {_won(c.get(k, 0))}" for k in ["인적공제_적용액", "배우자상속공제", "금융재산상속공제", "동거주택상속공제"] if c.get(k, 0)]
    L.append("\n공제 내역(한도 적용 전): " + ", ".join(parts) + f" → 합계 {_won(c.get('상속공제_한도전', 0))}")
    if c.get("상속공제_한도전", 0) > s.get("상속공제_합계", 0):
        L.append(f"공제 적용 한도 {_won(c.get('공제적용한도', 0))}에 걸려 최종 공제는 {_won(s.get('상속공제_합계', 0))}.")
    a = c.get("상속인별")
    if c.get("증여세액공제_입력") and not a and c.get("증여세액공제_한도") is not None and c["증여세액공제_한도"] < c["증여세액공제_입력"]:
        L.append(f"증여세액공제는 입력 {_won(c['증여세액공제_입력'])} 중 상한 {_won(c['증여세액공제_한도'])}까지만 적용(전단 산식을 전체에 적용한 참고 상한. 상속인·수유자 분은 개인별 한도가 따로 있다, 2절 R14).")
    if c.get("세대생략할증_범위"):
        rg = c["세대생략할증_범위"]
        L.append(f"세대생략할증은 상속인 외 수증자 증여 중 수유자분이 미확인이라 상한 {_won(rg['최대'])}을 넣었다(하한 {_won(rg['최소'])}). 납부할세액은 그 차이만큼 미확정이다(2절 R09).")
    if rep["입력"].get("상속인", {}).get("배우자") and rep["입력"].get("배우자_실제상속액") is None:
        L.append("\n배우자 몫이 아직 정해지지 않아 배우자공제를 최소액 5억원으로 두고 계산했다. 몫이 정해지면 3절 표의 해당 줄이 예상 세액이다.")
    L.append("\n이 세액에 넣지 않은 것: " + ", ".join(rep["미반영"]) + ".")
    if a and a.get("안분_보류"):
        L.append("\n### 상속인별 증여세액공제(안분 보류)\n")
        L.append(f"상속인별 납부할 세액은 보류했다. {a['안분_보류']}\n")
        L.append("| 구분 | 사전증여 과세표준 | 증여 당시 산출세액 | 개인별 한도 | 증여세액공제 |\n|---|---|---|---|---|")
        for x in a["상속인"]:
            L.append(f"| {x['표시']} | {_won(x['증여과세표준'])} | {_won(x['증여산출세액'])} | {_won(x['공제한도'])} | {_won(x['증여세액공제'])} |")
        L.append(f"\n개인별 한도 = 배분대상 세액 {_won(a['배분대상_산출세액'])}(산출세액 + 할증 − 상속인·수유자 아닌 수증자 공제) × 그 사람 증여 과세표준 ÷ 배분 기준 과세표준 {_won(a['배분기준_과세표준'])}(과세표준 − 상속인도 수유자도 아닌 자에게 한 증여의 과세표준). "
                 "과세표준 상당액이 약분되어 취득액 없이 정해진다(제28조② 후단, 영 제20조의4·제3조①).")
    elif a:
        L.append("\n### 상속인별 세액(안분)\n")
        L.append("| 구분 | 상속재산 취득액 | 사전증여 과세표준 | 과세표준 상당액 | 배분 산출세액 | 증여세액공제(한도) | 신고세액공제 | 납부할세액 |\n|---|---|---|---|---|---|---|---|")
        for x in a["상속인"]:
            L.append(f"| {x['표시']} | {_won(x['취득액'])} | {_won(x['증여과세표준'])} | {_won(x['과세표준상당액'])} | {_won(x['배분산출세액'])} | {_won(x['증여세액공제'])}({_won(x['공제한도'])}) | {_won(x['신고세액공제'])} | {_won(x['납부할세액'])} |")
        if a["상속인외_증여과세표준"]:
            L.append(f"\n상속인·수유자가 아닌 수증자의 증여세액공제 {_won(a['상속인외_증여세액공제'])}(한도 {_won(a['상속인외_공제한도'])} = 산출세액 × 그 증여 과세표준 {_won(a['상속인외_증여과세표준'])} ÷ 과세표준, 제28조② 전단)은 배분 전에 뺐다.")
        L.append("\n과세표준 상당액 = 그 사람의 사전증여 과세표준 + (과세표준 − 사전증여 과세표준 전체) × 취득액 비율(영 제3조①1호). 배분 산출세액은 산출세액(할증 포함)에서 상속인·수유자 아닌 수증자의 공제를 뺀 금액을 과세표준 상당액 비율로 나눈 것이고(제3조의2①, 영 제3조①2호: 분모 = 과세표준 − 상속인도 수유자도 아닌 자에게 한 증여의 과세표준), "
                 "개인별 증여세액공제 한도는 배분 산출세액 × 그 사람 증여 과세표준 ÷ 과세표준 상당액(제28조② 후단, 영 제20조의4). 전체 증여세액공제는 유형별 한도를 적용한 금액의 합이다. 원 미만은 반올림하고 합계가 전체 세액과 맞도록 가장 큰 몫에서 보정했다. "
                 "연대납세의무의 한도(제3조의2③, 영 제3조③)는 받은 자산에서 부채와 그 상속세·증여세를 뺀 가액이라 표의 취득액과 다르다.")
    L.append("\n## 2. 리스크 점검\n")
    order = {"주의": 0, "확인": 1, "정보": 2}
    for f in sorted(rep["점검"], key=lambda x: order[x["수준"]]):
        basis = "; ".join(citation_text(b) for b in f["근거"]) or "근거 없음(계산 모듈 메모)"
        L.append(f"- **[{f['수준']}] {f['제목']}** — {f['내용']}  \n  근거: {basis}" + (f"  \n  조치: {f['조치']}" if f.get("조치") else ""))
    guidance = rep.get("분할안내") or split_guidance(rep)
    if rep["분할시나리오"] and rep.get("배우자_단독상속"):
        L.append("\n## 3. 배우자 몫\n")
        L.append(guidance)
    elif rep["분할시나리오"]:
        L.append("\n## 3. 배우자 몫에 따른 세액 비교\n")
        bequest = rep["입력"].get("상속인외_유증액", 0)
        L.append(f"금액은 실제로 나눌 수 있는 재산(상속재산 − 채무 − 공과금{' − 상속인 외 유증' if bequest else ''}) 안에서 잡았다. 배우자가 덜 받는 만큼은 다른 상속인에게 간다.\n")
        L.append("| 시나리오 | 배우자 실제 상속액 | 배우자공제 | 과세표준 | 납부할세액 | 비고 |\n|---|---|---|---|---|---|")
        for row in rep["분할시나리오"]:
            if "오류" in row:
                L.append(f"| {row['시나리오']} | {_won(row['배우자_실제상속액'])} | 계산 불가 | | | {row.get('비고', '')} |")
            else:
                L.append(f"| {row['시나리오']} | {_won(row['배우자_실제상속액'])} | {_won(row['배우자상속공제'])} | {_won(row['과세표준'])} | {_won(row['납부할세액'])} | {row.get('비고', '')} |")
        L.append("\n" + guidance)
    if rep["확인필요_입력"]:
        L.append("\n## 4. 확인이 필요한 입력\n")
        for u in rep["확인필요_입력"]:
            L.append(f"- {u}")
    L.append("\n## 근거 조문\n")
    for cit in rep["근거"]:
        L.append(f"- {citation_text(cit)}")
    L.append(f"\n---\n{rep['안내']}")
    return "\n".join(L) + "\n"
