"""4차 감수(2026-11-05) 수정 지적 9건 회귀 테스트. 항목 번호는 원본 감수의 수정 지적 기준.

기대값 출처: 감수 결과의 독립 재계산(사례 04 납부 371,893,868원, 변형 입력 339,267,506원, 명세 생략 시 372,244,979원),
국세기본법 제5조①(토·일·공휴일·대체공휴일·노동절 → 다음날), 법 제27조(2025-10-01 시행본, law_article 2026-11-05).
"""

import json
import pathlib
from datetime import date

import pytest

from tax_brain_mcp.inheritance.holidays import is_holiday, next_business_day
from tax_brain_mcp.inheritance.report import build_report, render_markdown
from tax_brain_mcp.inheritance.rules import filing_deadline, filing_due_date, spouse_split_deadline
from tax_brain_mcp.inheritance.schema import Heirs, HeirShare, Intake, MinorSkip, PriorGifts, RealEstate
from tests.test_rules_report import base_intake, M
from tests.test_stage2 import GIFTS, SHARES

EX04 = pathlib.Path(__file__).resolve().parents[1] / "docs" / "examples" / "04-손자유증-사전증여-상속인별안분.입력.json"


def _r(rep, rid):
    return next(f for f in rep["점검"] if f["id"] == rid)


def ex04(**over) -> Intake:
    data = json.loads(EX04.read_text(encoding="utf-8"))
    data.update(over)
    return Intake(**data)


# ---- 1. 신고·분할기한: 말일이 토·일·공휴일이면 다음날(국세기본법 제5조①) ----
def test_holiday_table_and_shift():
    assert is_holiday(date(2026, 1, 31)) and is_holiday(date(2026, 3, 2)) and is_holiday(date(2026, 5, 1))  # 토요일·3·1절 대체공휴일·노동절
    assert is_holiday(date(2026, 2, 17)) and is_holiday(date(2026, 9, 25)) and not is_holiday(date(2026, 2, 2))
    assert next_business_day(date(2026, 2, 28)) == date(2026, 3, 3)  # 토 → 일(3·1절) → 대체공휴일 → 화
    assert next_business_day(date(2025, 12, 31)) == date(2025, 12, 31)


def test_filing_and_split_deadline_shift_for_case_04():
    assert filing_deadline(date(2025, 7, 20)) == date(2026, 1, 31)  # 법정 말일(토)
    assert filing_due_date(date(2025, 7, 20)) == date(2026, 2, 2)
    assert spouse_split_deadline(date(2026, 1, 31)) == date(2026, 11, 2)  # 2026-10-31(토) → 월
    assert filing_due_date(date(2025, 6, 30)) == date(2025, 12, 31)  # 평일은 그대로
    rep = build_report(ex04(), today=date(2025, 11, 4))
    assert rep["신고기한"] == "2026-02-02" and rep["신고기한_법정말일"] == "2026-01-31"
    r10, r03 = _r(rep, "R10"), _r(rep, "R03")
    assert "2026-02-02" in r10["내용"] and "90일 남음" in r10["내용"] and "토요일" in r10["내용"]
    assert "2026-11-02" in r03["내용"] and any(b[:3] == ["국세기본법", "제5조", "①"] for b in rep["근거"])
    assert "신고기한: 2026-02-02(법정 말일 2026-01-31이 토요일" in render_markdown(rep)
    # 2월 2일 접수는 기한 내 신고
    rep2 = build_report(ex04(신고접수일="2026-02-02"), today=date(2026, 2, 3))
    assert rep2["기한내신고_적용"] and _r(rep2, "R10")["제목"] == "기한 내 신고 완료"


# ---- 2. 증여세액공제 이중 한도 제거: 전단(상속인·수유자 외) + 후단(개인별)의 합, 전체 한도 재적용 없음 ----
def test_case_04_unchanged_and_variant_removes_double_cap():
    rep = build_report(ex04(), today=date(2025, 11, 4))
    s, a = rep["세액"], rep["계산내역"]["상속인별"]
    assert s["납부할세액"] == 371_893_868 and s["세대생략할증"] == 11_195_740 and s["증여세액공제"] == 25 * M
    assert [h["납부할세액"] for h in a["상속인"]] == [164_180_611, 93_620_391, 69_542_216, 44_550_650]
    assert [h["공제한도"] for h in a["상속인"]] == [0, 43_976_569, 0, 14_658_856]
    # 변형: 자녀-1·손자의 증여 당시 산출세액만 6천만·2천만(합계 8천만) → 개인별 한도 합 58,635,425이 공제액
    data = json.loads(EX04.read_text(encoding="utf-8"))
    data["사전증여"]["증여당시_산출세액"] = 80 * M
    data["상속인별"][1]["증여당시_산출세액"] = 60 * M
    data["상속인별"][3]["증여당시_산출세액"] = 20 * M
    rep = build_report(Intake(**data), today=date(2025, 11, 4))
    s, a = rep["세액"], rep["계산내역"]["상속인별"]
    assert s["증여세액공제"] == a["증여세액공제_합계"] == 58_635_425
    assert s["산출세액"] + s["세대생략할증"] - s["증여세액공제"] == 349_760_315
    assert s["신고세액공제"] == 10_492_809 and s["납부할세액"] == 339_267_506
    assert sum(h["납부할세액"] for h in a["상속인"]) == s["납부할세액"]  # 전체 표와 개인 표가 같은 공제를 쓴다
    assert rep["계산내역"]["증여세액공제_한도"] == 57_027_997  # 참고 상한은 남지만 적용하지 않는다
    assert not any("전체 한도" in f["내용"] for f in rep["점검"] if f["id"].startswith("C"))


# ---- 3. 상속인별 명세 생략 시 수유자 사전증여 귀속 ----
def test_legatee_gift_input_is_independent_of_heir_list():
    data = json.loads(EX04.read_text(encoding="utf-8"))
    data["상속인별"] = []
    # 귀속 미확인(null): 상한(수유자분 0)을 적용하고 범위·확인 표시
    data["사전증여"]["수유자에게_5년"] = None
    rep = build_report(Intake(**data), today=date(2025, 11, 4))
    s, c = rep["세액"], rep["계산내역"]
    assert s["세대생략할증"] == 11_557_710 and c["세대생략할증_기준가액"] == 3_093 * M
    assert c["세대생략할증_범위"] == {"최소": 11_195_740, "최대": 11_557_710}
    assert s["납부할세액"] == 372_244_979
    r09 = _r(rep, "R09")
    assert r09["수준"] == "확인" and "수유자에게_5년" in r09["내용"] and "11,195,740원" in r09["내용"]
    assert any("미확정" in f["내용"] for f in rep["점검"] if f["id"].startswith("C"))
    assert "상한 11,557,710원을 넣었다" in render_markdown(rep)
    # 수유자분을 적으면 명세 없이도 확정: 04와 같은 할증
    data["사전증여"]["수유자에게_5년"] = 100 * M
    rep = build_report(Intake(**data), today=date(2025, 11, 4))
    assert rep["세액"]["세대생략할증"] == 11_195_740 and rep["계산내역"]["세대생략할증_범위"] is None
    assert _r(rep, "R09")["수준"] == "주의"
    # 상속인 외 유증이 없으면 수유자가 없으므로 0으로 고정, 양수 입력은 오류
    it = base_intake(사전증여=PriorGifts(그외에게_5년=100 * M, 증여당시_산출세액=5 * M, 증여_과세표준_합계=50 * M, 증여재산공제_합계=50 * M))
    assert it.사전증여.수유자에게_5년 == 0
    with pytest.raises(ValueError):
        base_intake(사전증여=PriorGifts(그외에게_5년=100 * M, 수유자에게_5년=50 * M))
    with pytest.raises(ValueError):  # 상속인별 수유자 행과 다르면 오류
        ex04(사전증여={**json.loads(EX04.read_text(encoding="utf-8"))["사전증여"], "수유자에게_5년": 50 * M})


# ---- 4. 미성년자 20억원 판정: 상속·유증액 + 본인 사전증여, 분자는 상속·유증액만 ----
def test_minor_threshold_includes_own_prior_gift_but_numerator_does_not():
    heirs = Heirs(배우자=True, 자녀수=1, 세대생략_상속액=1_900 * M, 세대생략_미성년=[MinorSkip(상속유증액=1_900 * M, 사전증여_재산가액=200 * M)])
    rep = build_report(base_intake(상속인=heirs, 부동산=[RealEstate(종류="토지", 가액=6_000 * M, 평가기준="감정가")], 배우자_실제상속액=2_000 * M), today=date(2025, 11, 4))
    d = rep["계산내역"]["세대생략할증_내역"]
    assert [(x["금액"], x["판정액"], x["할증율"]) for x in d] == [(1_900 * M, 2_100 * M, 0.4)]
    assert "20억 판정액 2,100,000,000원" in _r(rep, "R09")["내용"]
    # 사전증여 없이 19억이면 30%
    heirs2 = Heirs(배우자=True, 자녀수=1, 세대생략_상속액=1_900 * M, 세대생략_미성년=[MinorSkip(상속유증액=1_900 * M)])
    rep2 = build_report(base_intake(상속인=heirs2, 부동산=[RealEstate(종류="토지", 가액=6_000 * M, 평가기준="감정가")], 배우자_실제상속액=2_000 * M), today=date(2025, 11, 4))
    assert rep2["계산내역"]["세대생략할증_내역"][0]["할증율"] == 0.3


# ---- 5. 배우자 입력과 안분 취득액이 달라도 허용하고 차이를 설명 ----
def test_spouse_amount_may_differ_from_heir_row():
    rep = build_report(base_intake(사전증여=GIFTS, 상속인별=SHARES, 배우자_실제상속액=900 * M), today=date(2025, 11, 4))
    a = rep["계산내역"]["상속인별"]
    assert a["안분_보류"] is None and sum(h["납부할세액"] for h in a["상속인"]) == rep["세액"]["납부할세액"]
    r16 = _r(rep, "R16")
    assert "1,000,000,000원과 배우자공제의 실제 상속액 900,000,000원이 다르다" in r16["내용"] and "장례비 귀속" in r16["내용"]
    assert ["상속세 및 증여세법 시행령", "제3조", "③"] in rep["근거"] and "표의 취득액과는 다른 금액" in r16["내용"]


# ---- 6. 감정가·채무 증빙 ----
def test_appraisal_and_debt_evidence_rules():
    rep = build_report(ex04(), today=date(2025, 11, 4))
    r113 = _r(rep, "R11-3")
    assert "기준시가 10억원 이하" in r113["내용"] and "평가기간" in r113["내용"] and ["상속세 및 증여세법 시행령", "제49조", "⑥"] in rep["근거"]
    r052 = _r(rep, "R05-2")
    assert "같은 대출" in r052["내용"] and "임대보증금 100,000,000원" in r052["내용"]
    assert not any(f["id"] == "R05-1" for f in rep["점검"])  # 금융채무가 있으면 R05-1 대신 R05-2


# ---- 7. 물납 요건 문구 ----
def test_payment_in_kind_requirement_wording():
    r12 = _r(build_report(ex04(), today=date(2025, 11, 4)), "R12")
    assert "영 제73조⑤ 금융재산" in r12["내용"] and "채무 차감 없음" in r12["내용"] and "신청 가능액 한도(영 제73조①2호)" in r12["내용"]
    assert "금융채무를 뺀 금액이고" not in r12["내용"]


# ---- 8. 표현: 자녀-1·자녀-2, 영리법인, 결격, 시나리오 비고 ----
def test_labels_and_wording():
    rep = build_report(ex04(), today=date(2025, 11, 4))
    md = render_markdown(rep)
    assert "| 자녀-1 | 600,000,000원 |" in md and "| 자녀-2 | 593,000,000원 |" in md and "| 수유자 | 300,000,000원 |" in md
    assert "영리법인" in _r(rep, "R17")["내용"] and ["상속세 및 증여세법", "제3조의2", "②"] in rep["근거"]
    assert "결격" in _r(rep, "R09")["내용"]
    rows = {r["시나리오"]: r for r in rep["분할시나리오"]}
    assert "상속인 외 유증" in rows["분할 가능 전액"]["비고"]
    assert all("개인별 납부액은 새 분할안 확인 필요" in r["비고"] for r in rep["분할시나리오"] if r["배우자_실제상속액"] != 1_400 * M)
    assert "전체 한도만" not in md
    assert "상속인도 수유자도 아닌 자에게 한 증여" in md  # 영 제3조①2호 분모 문구


# ---- 9. 적용 범위·증여세액공제 확인 자료 ----
def test_scope_line_and_gift_credit_check():
    rep = build_report(ex04(), today=date(2025, 11, 4))
    md = render_markdown(rep)
    assert "적용 범위: 피상속인이 거주자인 상속만 계산한다. 비거주자 계산" in md
    assert "납부총액이 아니다" in _r(rep, "R14")["조치"]


# ---- 정답지 프롬프트 검토 7(2026-11-05): 상속포기 후순위 취득액을 입력에 연결(법 §24 2호) ----
def test_renounced_to_next_cuts_deduction_limit():
    base = build_report(base_intake(), today=date(2025, 11, 4))
    rep = build_report(base_intake(상속포기_후순위_취득액=200 * M), today=date(2025, 11, 4))
    assert rep["계산입력"]["renounced_to_next"] == 200 * M
    assert rep["계산내역"]["공제적용한도"] == base["계산내역"]["공제적용한도"] - 200 * M
    r18 = _r(rep, "R18")
    assert "200,000,000원" in r18["내용"] and ["상속세 및 증여세법", "제24조", ""] in rep["근거"]
    assert not any(f["id"] == "R18" for f in base["점검"])
