"""3차 감수(2026-11-05, 계산 검토) 반영 테스트 + 실무서 계산 예제 정답지.

실무서(2026 포인트 상속증여세실무, 임채문) 예제는 입력값·기대값·쪽수만 적는다. 본문 문구는 저장소에 넣지 않는다.
"""

from datetime import date

from tax_brain_mcp.vendor.upstage_calc.exact import floor_won
from tax_brain_mcp.inheritance.report import build_report, render_markdown
from tax_brain_mcp.inheritance.schema import Heirs, PriorGifts, RealEstate
from tests.test_rules_report import base_intake, SOLE, M

GIFTS = PriorGifts(그외에게_5년=300 * M, 증여당시_산출세액=48 * M, 증여_과세표준_합계=290 * M, 증여재산공제_합계=10 * M)


def _r(rep, rid):
    return next(f for f in rep["점검"] if f["id"] == rid)


# ---- 3차 1: 신고 여부를 모르면 지시하지 않고 확인부터 ----
def test_late_without_receipt_asks_to_check_first():
    rep = build_report(base_intake(**SOLE, 상속개시일=date(2025, 3, 10), 배우자_실제상속액=2_595 * M), today=date(2025, 11, 4))
    r10 = _r(rep, "R10")
    assert r10["제목"] == "신고기한 경과: 신고 여부 확인"
    assert "접수증과 접수일을 확인" in r10["내용"] and "9개월(2025-12-31)" in r10["내용"]
    assert r10["조치"].startswith("신고 접수증 확인")
    assert ["국세기본법", "제45조의3", "①"] in rep["근거"] and ["상속세 및 증여세법", "제67조", "④"] in rep["근거"]
    assert "신고 여부 미확인·기한 경과" in render_markdown(rep)


def test_receipt_date_decides_on_time_or_late():
    on = build_report(base_intake(상속개시일=date(2025, 3, 10), 신고접수일=date(2025, 9, 20)), today=date(2025, 11, 4))
    assert on["기한내신고_적용"] is True and on["세액"]["신고세액공제"] > 0
    assert _r(on, "R10")["제목"] == "기한 내 신고 완료" and "접수일 2025-09-20" in render_markdown(on)
    late = build_report(base_intake(상속개시일=date(2025, 3, 10), 신고접수일=date(2025, 10, 15)), today=date(2025, 11, 4))
    assert late["기한내신고_적용"] is False and late["세액"]["신고세액공제"] == 0
    r10 = _r(late, "R10")
    assert r10["제목"] == "기한 후 신고 완료" and "15일 늦은" in r10["내용"]
    assert ["국세기본법", "제45조의3", "①"] in late["근거"]


# ---- 3차 2: 간주상속재산 종류·수령인 ----
def test_deemed_assets_get_recipient_check():
    rep = build_report(base_intake(**SOLE, 배우자_실제상속액=2_595 * M), today=date(2025, 11, 4))
    r15 = _r(rep, "R15")
    assert r15["수준"] == "확인" and "100,000,000원" in r15["내용"] and "배우자가 전부 취득" in r15["내용"]
    for b in (["상속세 및 증여세법", "제8조", "①"], ["상속세 및 증여세법", "제9조", "①"], ["상속세 및 증여세법", "제10조", ""]):
        assert b in rep["근거"]
    assert not any(f["id"] == "R15" for f in build_report(base_intake(), today=date(2025, 11, 4))["점검"])


# ---- 3차 3: 수유자 정의(제2조 5호) ----
def test_legatee_definition_covers_bequest_gift_and_trust():
    rep = build_report(base_intake(**SOLE, 배우자_실제상속액=2_595 * M, 사전증여=GIFTS), today=date(2025, 11, 4))
    r14 = _r(rep, "R14")
    assert "사인증여" in r14["내용"] and "신탁" in r14["내용"] and "제2조 5호" in r14["내용"]
    assert ["상속세 및 증여세법", "제2조", ""] in rep["근거"]


# ---- 3차 4: 5억원 미만(제19조④), 분할기한 연장(제19조③) ----
def test_spouse_floor_wording_uses_statute_threshold():
    rep = build_report(base_intake(배우자_실제상속액=None), today=date(2025, 11, 4))
    md = render_markdown(rep)
    assert "5억원 미만이면 5억원을 공제" in md and "정확히 5억원이면" in md and "5억원 이하이면" not in md
    assert "제19조③" in _r(rep, "R03")["내용"] and ["상속세 및 증여세법", "제19조", "③"] in rep["근거"]


# ---- 3차 5: 물납 판정은 입력 기준·조건부 ----
def test_payment_in_kind_wording_is_conditional():
    rep = build_report(base_intake(배우자_실제상속액=None), today=date(2025, 11, 4))
    r12 = _r(rep, "R12")
    assert "미충족이다" in r12["내용"] and "상장주식·펀드가 섞여 있으면" in r12["내용"] and "조건부" in r12["내용"]
    assert ["상속세 및 증여세법 시행령", "제73조", "⑤"] in rep["근거"]
    assert r12["조치"] == "금융재산을 예금·보험·증권별 잔고명세로 구분"


# ---- 3차 6: 담보채무 → 금융채무 가정의 세액 영향, 영 §19④·§10① ----
def test_secured_debt_check_states_tax_effect():
    rep = build_report(base_intake(**SOLE, 배우자_실제상속액=2_595 * M, 사전증여=GIFTS), today=date(2025, 11, 4))
    r = _r(rep, "R05-1")
    assert "0원에서 0원으로, 바뀌지 않는다" in r["내용"]
    assert ["상속세 및 증여세법 시행령", "제19조", "④"] in rep["근거"] and ["상속세 및 증여세법 시행령", "제10조", "①"] in rep["근거"]
    assert "임대차계약서" in r["조치"]


# ---- 3차 7: 자녀공제 제20조①1호 ----
def test_child_deduction_cites_subparagraph():
    r07 = _r(build_report(base_intake(), today=date(2025, 11, 4)), "R07")
    assert "자녀공제 2명 × 50,000,000원(제20조①1호)" in r07["내용"]


# ---- 3차 8·9: 끝수는 각주로, 단독상속은 표 대신 문장 ----
def test_tables_keep_won_and_footnote_gives_rounded():
    rep = build_report(base_intake(배우자_실제상속액=None), today=date(2025, 11, 4))
    md = render_markdown(rep)
    assert "| 109,956,428원 |" in md and "109,956,420원" in md and "10원 미만 끝수를 버리" in md
    assert ["상속세 및 증여세법", "제3조의2", "①"] in rep["근거"]


def test_sole_spouse_section_is_prose_not_table():
    rep = build_report(base_intake(**SOLE, 배우자_실제상속액=2_595 * M), today=date(2025, 11, 4))
    md = render_markdown(rep)
    sec = md.split("## 3. 배우자 몫")[1].split("## 근거 조문")[0]
    assert "| 시나리오 |" not in sec and "유일한 상속인" in sec and "2,595,000,000원" in sec
    assert "2차 상속" not in sec  # 공동상속용 각주를 붙이지 않는다


# ---- 3차 10: 미반영 안내 조문도 검증 목록에, 기준일 표기 (세대생략 할증 §27은 2026-11-05 세액 반영으로 미반영 목록에서 빠짐) ----
def test_not_included_articles_are_in_citation_list():
    rep = build_report(base_intake(), today=date(2025, 11, 4))
    for b in (["상속세 및 증여세법", "제29조", ""], ["상속세 및 증여세법", "제30조", "①"]):
        assert b in rep["근거"]
    assert "세대생략" not in " ".join(rep["미반영"])
    assert rep["법령기준일"] == "20251001"
    assert "2025-10-01 시행본" in render_markdown(rep)


# ---- 실무서 예제 정답지 (p.91~92, 국세청 증여세액공제 업무처리지침 2000.10.25 사례의 공개 수치) ----
def test_book_case_gift_credit_cap_and_filing_credit():
    """산출세액 8억, 과세표준 24억, 상속인 외 수증자의 증여 과세표준 7억 → 전체 한도 233,333,333.
    증여세액공제 합계 4.9억(1.5억+3.4억) 후 신고세액공제 = (8억 − 4.9억) × 3% = 9,300,000."""
    assert floor_won(800 * M, 700 * M, div=2_400 * M) == 233_333_333
    assert floor_won(800 * M - 490 * M, 0.03) == 9_300_000


def test_book_case_spouse_limit_components():
    """p.79 배우자공제 한도 산식: 총상속재산(간주·추정 포함) + 상속인 사전증여 − 상속인 외 유증 − 비과세·불산입 − 공과금·채무.
    장례비는 빼지 않고, 상속인 외 사전증여는 더하지 않는다. 02·03 입력으로 2,685,000,000."""
    from tax_brain_mcp.inheritance.schema import PresumedItem
    rep = build_report(base_intake(**SOLE, 배우자_실제상속액=2_595 * M, 사전증여=GIFTS,
                                   추정상속=[PresumedItem(kind="인출", window=1, amount=300 * M, unexplained=150 * M)]),
                       today=date(2025, 11, 4))
    assert rep["계산내역"]["배우자공제_한도"] == (3_100 * M + 90 * M - 500 * M - 5 * M)
    # 금융재산공제 구간표(p.83): 2천만 이하 전액, 1억 이하 2천만, 10억 이하 20%, 10억 초과 2억
    from tax_brain_mcp.vendor.upstage_calc.calc import _금융재산공제
    assert _금융재산공제(2025, 15 * M) == 15 * M
    assert _금융재산공제(2025, 80 * M) == 20 * M
    assert _금융재산공제(2025, 500 * M) == 100 * M
    assert _금융재산공제(2025, 1_500 * M) == 200 * M


# ---- 정답지 프롬프트 검수(2026-11-05) 반영: 보험금은 금융재산공제 대상(영 §19①) ----
def test_deemed_financial_assets_count_for_financial_deduction():
    import pytest
    base = build_report(base_intake(**SOLE, 배우자_실제상속액=2_595 * M), today=date(2025, 11, 4))
    assert base["계산내역"]["금융재산상속공제"] == 100 * M  # 순금융 5억 × 20%
    ins = build_report(base_intake(**SOLE, 간주상속재산_중_금융재산=100 * M, 배우자_실제상속액=2_595 * M), today=date(2025, 11, 4))
    assert ins["계산내역"]["금융재산상속공제"] == 120 * M  # 순금융 6억 × 20%
    assert ["상속세 및 증여세법 시행령", "제19조", "①"] in ins["근거"]
    assert "100,000,000원" in _r(ins, "R15")["내용"]
    with pytest.raises(ValueError):
        base_intake(**SOLE, 간주상속재산_중_금융재산=200 * M)  # 간주상속재산(1억)을 넘을 수 없다
