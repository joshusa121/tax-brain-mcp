"""2단계 모델 한계 2건(2026-11-05): 세대생략 할증 세액 반영(법 §27), 상속인별 증여세액공제 안분·납부세액(영 §3①, 법 §28② 후단, §3조의2①).

실무서(2026 포인트 상속증여세실무) 예제는 입력값·기대값·쪽수만 적는다. 본문 문구는 저장소에 넣지 않는다.
조문 원문: law_article 2026-11-05(기준일 2025-12-31, 2025-10-01 시행본) — 법 §27, §28②, §3조의2, 영 §3①, 영 §20조의4, 기본통칙 27-0…1.
"""

from datetime import date
from fractions import Fraction

import pytest

from tax_brain_mcp.vendor.upstage_calc.calc import _allocate, _상속인별_안분, _상속인별_마무리
from tax_brain_mcp.vendor.upstage_calc.exact import floor_won
from tax_brain_mcp.inheritance.report import build_report, render_markdown
from tax_brain_mcp.inheritance.schema import Heirs, HeirShare, Intake, MinorSkip, PriorGifts, RealEstate
from tests.test_rules_report import base_intake, M


def _r(rep, rid):
    return next(f for f in rep["점검"] if f["id"] == rid)


# ====================== 세대생략 할증(법 §27, 통칙 27-0…1) ======================
def test_generation_skip_surcharge_is_in_tax():
    """산출세액 × (손자녀 몫 ÷ 총상속재산가액) × 30%. 총상속재산가액 = 과세가액(상속인 외 사전증여 없음). 신고세액공제는 할증 포함 금액의 3%."""
    rep = build_report(base_intake(상속인=Heirs(배우자=True, 자녀수=2, 세대생략_상속액=500 * M)), today=date(2025, 11, 4))
    s, c = rep["세액"], rep["계산내역"]
    assert s["과세가액"] == 1_995 * M and c["세대생략할증_기준가액"] == 1_995 * M
    expected = floor_won(s["산출세액"], 500 * M, 0.3, div=1_995 * M)
    assert s["세대생략할증"] == expected > 0
    assert s["신고세액공제"] == floor_won(s["산출세액"] + expected, 0.03)
    assert s["납부할세액"] == s["산출세액"] + expected - s["신고세액공제"]
    assert ["상속세 및 증여세법", "제27조", ""] in rep["근거"] and ["민법", "제1001조", ""] in rep["근거"]
    assert "세대생략" not in " ".join(rep["미반영"])
    r09 = _r(rep, "R09")
    assert f"{expected:,}원을 가산" in r09["내용"] and "대습상속" in r09["내용"] and "반영하지 않았다" not in r09["내용"]
    assert "| 세대생략할증 |" in render_markdown(rep)


def test_minor_over_two_billion_gets_40_percent_only_for_that_share():
    heirs = Heirs(배우자=True, 자녀수=1, 세대생략_상속액=3_000 * M, 세대생략_미성년=[MinorSkip(상속유증액=2_500 * M)])
    rep = build_report(base_intake(상속인=heirs, 부동산=[RealEstate(종류="토지", 가액=6_000 * M, 평가기준="감정가")], 배우자_실제상속액=2_000 * M), today=date(2025, 11, 4))
    내역 = rep["계산내역"]["세대생략할증_내역"]
    assert [(d["금액"], d["미성년"], d["할증율"]) for d in 내역] == [(2_500 * M, True, 0.4), (500 * M, False, 0.3)]
    기준 = rep["계산내역"]["세대생략할증_기준가액"]
    산출 = rep["세액"]["산출세액"]
    assert rep["세액"]["세대생략할증"] == floor_won(산출, 2_500 * M, 0.4, div=기준) + floor_won(산출, 500 * M, 0.3, div=기준)
    assert "40%" in _r(rep, "R09")["내용"] and "(미성년, 20억 판정액" in _r(rep, "R09")["내용"]


def test_minor_at_or_below_two_billion_stays_30_percent():
    heirs = Heirs(배우자=True, 자녀수=1, 세대생략_상속액=2_000 * M, 세대생략_미성년=[MinorSkip(상속유증액=2_000 * M)])
    rep = build_report(base_intake(상속인=heirs, 부동산=[RealEstate(종류="토지", 가액=6_000 * M, 평가기준="감정가")], 배우자_실제상속액=2_000 * M), today=date(2025, 11, 4))
    assert [d["할증율"] for d in rep["계산내역"]["세대생략할증_내역"]] == [0.3]


def test_gifts_to_non_heirs_are_excluded_from_surcharge_base():
    """제27조 괄호: 가산한 증여재산 중 상속인·수유자가 받은 것만 총상속재산가액에 든다."""
    gifts = PriorGifts(그외에게_5년=300 * M, 증여당시_산출세액=40 * M, 증여_과세표준_합계=250 * M, 증여재산공제_합계=50 * M)
    rep = build_report(base_intake(상속인=Heirs(배우자=True, 자녀수=2, 세대생략_상속액=500 * M), 사전증여=gifts), today=date(2025, 11, 4))
    assert rep["세액"]["과세가액"] == 2_295 * M and rep["계산내역"]["세대생략할증_기준가액"] == 1_995 * M


def test_minor_amounts_cannot_exceed_total():
    with pytest.raises(ValueError):
        Heirs(배우자=True, 자녀수=1, 세대생략_상속액=100 * M, 세대생략_미성년=[MinorSkip(상속유증액=60 * M), MinorSkip(상속유증액=50 * M)])


# ====================== 상속인별 안분: 실무서 예제 정답지 (p.91~92, 국세청 2000.10.25 업무처리지침 사례의 공개 수치) ======================
BOOK_HEIRS = [
    {"구분": "배우자", "취득액": 1_200 * M, "증여과세가액": 0, "증여과세표준": 0, "증여산출세액": 0},
    {"구분": "자녀", "취득액": 200 * M, "증여과세가액": 1_300 * M, "증여과세표준": 1_250 * M, "증여산출세액": 340 * M},
    {"구분": "자녀", "취득액": 400 * M, "증여과세가액": 0, "증여과세표준": 0, "증여산출세액": 0},
]


def test_book_case_heir_allocation_matches_published_schedule():
    """산출세액 8억, 과세표준 24억, 가산 증여 과세표준 전체 19.5억(상속인 12.5억 + 상속인 외 7억), 상속인 외 증여세 산출세액 1.5억."""
    a = _상속인별_안분(800 * M, 0, 2_400 * M, 1_950 * M, 490 * M, BOOK_HEIRS, credit=True)
    assert a["간접배부대상"] == 450 * M
    assert [h["과세표준상당액"] for h in a["상속인"]] == [300 * M, 1_300 * M, 100 * M]
    assert a["상속인외_공제한도"] == 233_333_333 and a["상속인외_증여세액공제"] == 150 * M
    assert a["배분대상_산출세액"] == 650 * M
    assert [h["배분산출세액"] for h in a["상속인"]] == [114_705_882, 497_058_824, 38_235_294]
    assert a["상속인"][1]["공제한도"] == 477_941_176 and a["상속인"][1]["증여세액공제"] == 340 * M
    assert [h["차가감세액"] for h in a["상속인"]] == [114_705_882, 157_058_824, 38_235_294]
    assert a["증여세액공제_합계"] == 490 * M and a["배분기준_과세표준"] == 1_700 * M
    _상속인별_마무리(a, 9_300_000, 0)
    assert [h["신고세액공제"] for h in a["상속인"]] == [3_441_176, 4_711_765, 1_147_059]
    assert [h["납부할세액"] for h in a["상속인"]] == [111_264_706, 152_347_059, 37_088_235]
    assert sum(h["납부할세액"] for h in a["상속인"]) == 300_700_000


def test_allocate_sums_exactly():
    out = _allocate(100, [1, 1, 1])
    assert sum(out) == 100 and sorted(out) == [33, 33, 34]
    assert _allocate(0, [1, 2]) == [0, 0] and _allocate(10, [0, 0]) == [0, 0]


# ====================== 상속인별 입력 → 보고서 ======================
GIFTS = PriorGifts(상속인에게_10년=300 * M, 증여당시_산출세액=40 * M, 증여_과세표준_합계=250 * M, 증여재산공제_합계=50 * M)
SHARES = [
    HeirShare(구분="배우자", 상속재산_취득액=1_000 * M),
    HeirShare(구분="자녀", 상속재산_취득액=500 * M, 사전증여_과세가액=300 * M, 사전증여_과세표준=250 * M, 증여당시_산출세액=40 * M),
    HeirShare(구분="자녀", 상속재산_취득액=495 * M),
]


def test_heir_shares_drive_per_heir_cap_and_payable():
    rep = build_report(base_intake(사전증여=GIFTS, 상속인별=SHARES), today=date(2025, 11, 4))
    s, c = rep["세액"], rep["계산내역"]
    a = c["상속인별"]
    assert not a["취득액_불일치"] and a["취득액합계_기준"] == 1_995 * M  # 과세가액 22.95억 − 사전증여 3억
    assert sum(h["납부할세액"] for h in a["상속인"]) == s["납부할세액"]
    assert sum(h["배분산출세액"] for h in a["상속인"]) == s["산출세액"]
    assert a["상속인"][1]["증여세액공제"] == s["증여세액공제"] == min(40 * M, a["상속인"][1]["공제한도"])
    assert a["상속인"][0]["증여세액공제"] == 0 and a["상속인"][1]["공제한도"] > 0
    for b in (["상속세 및 증여세법", "제3조의2", "①"], ["상속세 및 증여세법", "제3조의2", "③"],
              ["상속세 및 증여세법 시행령", "제3조", "①"], ["상속세 및 증여세법 시행령", "제20조의4", ""]):
        assert b in rep["근거"]
    assert _r(rep, "R14")["수준"] == "정보" and "유형별 한도를 적용한 금액을 더한 것" in _r(rep, "R14")["내용"]
    r16 = _r(rep, "R16")
    assert "연대납세의무" in r16["내용"] and f"{a['상속인'][0]['납부할세액']:,}원" in r16["내용"]
    md = render_markdown(rep)
    assert "### 상속인별 세액(안분)" in md and "| 배우자 | 1,000,000,000원 |" in md


def test_heir_shares_without_input_keep_check_level():
    rep = build_report(base_intake(사전증여=GIFTS), today=date(2025, 11, 4))
    r14 = _r(rep, "R14")
    assert r14["수준"] == "확인" and "'상속인별'에 적으면" in r14["내용"]
    assert rep["계산내역"]["상속인별"] is None and not any(f["id"] == "R16" for f in rep["점검"])


def test_heir_shares_validation_and_spouse_autofill():
    it = base_intake(사전증여=GIFTS, 상속인별=SHARES, 배우자_실제상속액=None)
    assert it.배우자_실제상속액 == 1_000 * M  # 배우자 취득액으로 채움
    it2 = base_intake(사전증여=GIFTS, 상속인별=SHARES, 배우자_실제상속액=900 * M)  # 명세가 달라 다를 수 있다(4차 감수 5): 허용
    assert it2.배우자_실제상속액 == 900 * M
    with pytest.raises(ValueError):  # 상속인 증여 합계가 사전증여 합계와 다름
        base_intake(사전증여=GIFTS, 상속인별=[HeirShare(구분="배우자", 상속재산_취득액=1_000 * M), HeirShare(구분="자녀", 상속재산_취득액=995 * M)])
    with pytest.raises(ValueError):  # 증여 과세표준 합계 없음
        base_intake(사전증여=PriorGifts(상속인에게_10년=300 * M, 증여당시_산출세액=40 * M), 상속인별=SHARES)


def test_scenario_rows_mark_when_allocation_is_dropped():
    rep = build_report(base_intake(사전증여=GIFTS, 상속인별=SHARES), today=date(2025, 11, 4))
    rows = rep["분할시나리오"]
    own = next(r for r in rows if r["배우자_실제상속액"] == 1_000 * M)
    assert "새 분할안" not in own["비고"] and own["납부할세액"] == rep["세액"]["납부할세액"]
    assert all("개인별 납부액은 새 분할안 확인 필요" in r["비고"] for r in rows if r["배우자_실제상속액"] != 1_000 * M)


# ====================== 실무서 법정상속분 예제(p.21, 민법 §1009) ======================
def test_book_legal_share_table():
    def share(**h):
        return Intake(상속개시일=date(2025, 1, 1), 상속인=Heirs(**h)).배우자_법정상속분()
    assert share(배우자=True, 자녀수=0) == Fraction(1)             # 배우자 단독
    assert share(배우자=True, 자녀수=2) == Fraction(3, 7)          # 1.5 : 1 : 1
    assert share(배우자=True, 자녀수=0, 직계존속수=2) == Fraction(3, 7)  # 배우자·부·모
    assert share(배우자=True, 자녀수=1) == Fraction(3, 5)
    assert share(배우자=False, 자녀수=2) is None


# ====================== 상속인 외 유증(법 §24 1호, §19①) ======================
def test_bequest_to_non_heirs_cuts_limits_and_requires_input_for_legatee():
    base = build_report(base_intake(), today=date(2025, 11, 4))
    rep = build_report(base_intake(상속인외_유증액=300 * M, 상속인=Heirs(배우자=True, 자녀수=2, 세대생략_상속액=300 * M)), today=date(2025, 11, 4))
    c0, c1 = base["계산내역"], rep["계산내역"]
    assert c1["공제적용한도"] == c0["공제적용한도"] - 300 * M          # §24 1호
    assert c1["배우자공제_한도"] < c0["배우자공제_한도"]                # §19① 한도 산식에서 차감
    assert rep["계산입력"]["bequest_to_non_heirs"] == 300 * M
    r17 = _r(rep, "R17")
    assert "300,000,000원" in r17["내용"] and ["상속세 및 증여세법", "제24조", ""] in rep["근거"]
    assert all(r["배우자_실제상속액"] <= 1_700 * M for r in rep["분할시나리오"])  # 분할 가능 순재산 20억 − 유증 3억
    with pytest.raises(ValueError):  # 수유자 행이 있으면 유증액 필요
        base_intake(상속인별=[HeirShare(구분="배우자", 상속재산_취득액=1_000 * M), HeirShare(구분="수유자", 상속재산_취득액=300 * M)])


def test_heir_shares_total_mismatch_is_flagged():
    shares = [HeirShare(구분="배우자", 상속재산_취득액=1_000 * M),
              HeirShare(구분="자녀", 상속재산_취득액=500 * M, 사전증여_과세가액=300 * M, 사전증여_과세표준=250 * M, 증여당시_산출세액=40 * M),
              HeirShare(구분="자녀", 상속재산_취득액=400 * M)]  # 합계 19억 ≠ 19.95억
    rep = build_report(base_intake(사전증여=GIFTS, 상속인별=shares), today=date(2025, 11, 4))
    a = rep["계산내역"]["상속인별"]
    assert a["취득액_불일치"] and a["취득액합계_기준"] == 1_995 * M and "95,000,000원 다르다" in a["안분_보류"]
    r16 = _r(rep, "R16")
    assert r16["수준"] == "확인" and "보류" in r16["제목"] and "나목" in r16["내용"]
    assert any("안분 보류" in f["내용"] for f in rep["점검"] if f["id"].startswith("C"))
    assert all(h["납부할세액"] is None for h in a["상속인"])  # 법정 분모를 입력 합계로 바꾸지 않는다
    assert a["상속인"][1]["증여세액공제"] == rep["세액"]["증여세액공제"] > 0  # 개인별 공제는 취득액 없이 정해진다
    assert "안분 보류" in render_markdown(rep)
