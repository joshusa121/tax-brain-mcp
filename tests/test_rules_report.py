"""규칙·시나리오·보고서 테스트. 기한 계산은 조문 원문(2026-11-04 확인) 기준."""

from datetime import date

from tax_brain_mcp.inheritance.report import build_report, render_markdown
from tax_brain_mcp.inheritance.rules import filing_deadline, spouse_split_deadline
from tax_brain_mcp.inheritance.schema import Intake, RealEstate, Heirs, CohabitingHouse

M = 1_000_000


def base_intake(**over) -> Intake:
    data = dict(
        상속개시일=date(2025, 6, 30),
        상속인=Heirs(배우자=True, 자녀수=2),
        부동산=[RealEstate(종류="주택", 가액=1_700 * M, 평가기준="공시가격")],
        금융재산=300 * M,
        장례비=5 * M,
        배우자_실제상속액=1_000 * M,
    )
    data.update(over)
    return Intake(**data)


def test_filing_deadline_rule():
    # 법 제67조①: 개시일이 속한 달의 말일부터 6개월 → 2025-06-30 개시면 2025-12-31
    assert filing_deadline(date(2025, 6, 30)) == date(2025, 12, 31)
    assert filing_deadline(date(2025, 3, 10)) == date(2025, 9, 30)
    # ④ 외국 주소면 9개월
    assert filing_deadline(date(2025, 3, 10), 외국주소=True) == date(2025, 12, 31)


def test_spouse_split_deadline_rule():
    # 법 제19조②: 신고기한 다음날부터 9개월이 되는 날
    assert spouse_split_deadline(date(2025, 12, 31)) == date(2026, 9, 30)


def test_report_matches_verified_case():
    rep = build_report(base_intake(), today=date(2025, 11, 4))
    assert rep["세액"]["납부할세액"] == 109_956_428  # test_calc_verified와 같은 사례
    ids = {f["id"] for f in rep["점검"]}
    assert {"R03", "R04", "R05", "R07", "R10", "R11", "R12"} <= ids
    r11 = next(f for f in rep["점검"] if f["id"] == "R11")
    assert r11["수준"] == "주의"  # 공시가격 입력 → 시가 경고
    assert ["상속세 및 증여세법", "제60조", "①"] in rep["근거"]
    md = render_markdown(rep)
    assert "추정" in md and "세무사" in md
    assert "상속세 및 증여세법 제19조 제2항" in md


def test_spouse_undecided_triggers_warning_and_scenarios():
    rep = build_report(base_intake(배우자_실제상속액=None), today=date(2025, 11, 4))
    r03 = next(f for f in rep["점검"] if f["id"] == "R03")
    assert r03["수준"] == "주의" and "2026-09-30" in r03["내용"]
    rows = rep["분할시나리오"]
    assert len(rows) >= 3
    # 후보는 분할 가능 순재산(20억) 안에서만. 과세가액·30억 같은 '실제 몫이 될 수 없는 금액'은 없다
    assert all(r["배우자_실제상속액"] <= 2_000 * M for r in rows)
    assert not any(r["시나리오"].startswith("30억") for r in rows)
    # 배우자 몫이 늘수록 납부세액은 줄거나 같다(한도까지)
    taxes = [r["납부할세액"] for r in rows if "오류" not in r]
    assert taxes == sorted(taxes, reverse=True)
    legal_row = next(r for r in rows if r["시나리오"].startswith("법정상속분"))
    full_row = next(r for r in rows if r["시나리오"] == "분할 가능 전액")
    # 채무가 없으면 순재산 × 3/7 = 한도와 같고, 그 이상 받아도 세액은 더 줄지 않는다
    assert legal_row["배우자_실제상속액"] == 857_142_857
    assert legal_row["납부할세액"] == full_row["납부할세액"] == 109_956_428
    assert "공제 한도액" not in {r["시나리오"] for r in rows}  # 법정상속분과 같은 금액이라 중복 제거


def test_scenarios_use_net_divisible_estate_not_taxable_value():
    """감수 지적 3: 사전증여·추정상속재산이 섞인 과세가액을 실제 몫으로 쓰지 않는다."""
    from tax_brain_mcp.inheritance.schema import PriorGifts, PresumedItem
    it = base_intake(채무=500 * M, 공과금=5 * M, 배우자_실제상속액=None,
                     사전증여=PriorGifts(상속인에게_10년=300 * M, 증여당시_산출세액=40 * M, 증여_과세표준_합계=250 * M),
                     추정상속=[PresumedItem(kind="인출", window=1, amount=300 * M, unexplained=150 * M)])
    rep = build_report(it, today=date(2025, 11, 4))
    순재산 = 2_000 * M - 505 * M
    assert it.분할가능_순재산 == 순재산
    rows = rep["분할시나리오"]
    assert max(r["배우자_실제상속액"] for r in rows) == 순재산
    legal = next(r for r in rows if r["시나리오"].startswith("법정상속분"))
    assert legal["배우자_실제상속액"] == 순재산 * 3 // 7


def test_spouse_amount_above_net_estate_is_flagged():
    rep = build_report(base_intake(채무=500 * M, 배우자_실제상속액=1_800 * M), today=date(2025, 11, 4))
    r = next(f for f in rep["점검"] if f["id"] == "R03-1")
    assert r["수준"] == "확인" and "1,500,000,000원" in r["내용"]


def test_late_filing_removes_credit_but_keeps_lump_sum():
    """감수 지적 1: 기한 후 신고는 신고세액공제(제69조①) 없음. 일괄공제 선택(제21조①)은 유지."""
    rep = build_report(base_intake(상속개시일=date(2025, 3, 10)), today=date(2025, 11, 4))  # 기한 2025-09-30 경과
    assert rep["기한내신고_적용"] is False
    assert rep["세액"]["신고세액공제"] == 0
    assert rep["계산내역"]["일괄공제_적용"] is True
    assert rep["세액"]["납부할세액"] == rep["세액"]["산출세액"] - rep["세액"]["증여세액공제"]
    # 시나리오 표도 같은 조건
    assert all(r["납부할세액"] >= 0 for r in rep["분할시나리오"])
    on = build_report(base_intake(상속개시일=date(2025, 6, 30)), today=date(2025, 11, 4))
    assert on["기한내신고_적용"] is True and on["세액"]["신고세액공제"] > 0


def test_spouse_limit_includes_presumed_assets():
    """감수 지적 2: 배우자공제 한도의 기준금액에 추정상속재산을 넣는다(법 제19조①, 영 제17조①, 국세청 산식)."""
    from tax_brain_mcp.inheritance.schema import PresumedItem
    rep = build_report(base_intake(추정상속=[PresumedItem(kind="인출", window=1, amount=300 * M, unexplained=150 * M)]),
                       today=date(2025, 11, 4))
    assert rep["세액"]["추정상속재산"] == 90 * M
    assert rep["계산내역"]["배우자공제_한도"] == (2_000 * M + 90 * M) * 3 // 7
    assert not any("추정상속재산 제외" in f["내용"] for f in rep["점검"])


def test_gift_tax_credit_definition_and_cap():
    """감수 지적 5: 증여세액공제는 증여 당시 산출세액, 한도는 산출세액 × 증여 과세표준 / 상속세 과세표준(제28조②)."""
    from tax_brain_mcp.inheritance.schema import PriorGifts
    gifts = PriorGifts(그외에게_5년=300 * M, 증여당시_산출세액=48 * M, 증여_과세표준_합계=290 * M, 증여재산공제_합계=10 * M)
    rep = build_report(base_intake(사전증여=gifts), today=date(2025, 11, 4))
    s, c = rep["세액"], rep["계산내역"]
    cap = s["산출세액"] * 290 * M // s["과세표준"]
    assert c["증여세액공제_한도"] == cap and s["증여세액공제"] == min(48 * M, cap)
    assert ["상속세 및 증여세법", "제28조", "②"] in rep["근거"]
    r14 = next(f for f in rep["점검"] if f["id"] == "R14")
    # 2차 감수 3: 수유자 여부는 입력으로 확정할 수 없어 '확인'으로 두고 전제를 적는다(제28조② 후단, 영 제20조의4·제3조①)
    assert r14["수준"] == "확인" and "수유자" in r14["내용"] and "상속인도 수유자도 아닌" in r14["내용"]
    assert ["상속세 및 증여세법 시행령", "제20조의4", ""] in rep["근거"]
    assert ["상속세 및 증여세법 시행령", "제3조", "①"] in rep["근거"]
    # 과세표준을 모르면 한도를 못 걸고 '확인'으로 남긴다
    rep2 = build_report(base_intake(사전증여=PriorGifts(그외에게_5년=300 * M, 증여당시_산출세액=48 * M)), today=date(2025, 11, 4))
    assert rep2["계산내역"]["증여세액공제_한도"] is None
    assert next(f for f in rep2["점검"] if f["id"] == "R14")["수준"] == "확인"
    # 과세가액 5억 이하면 공제 없음(제28조① 단서)
    small = base_intake(부동산=[RealEstate(종류="주택", 가액=300 * M, 평가기준="시가")], 금융재산=50 * M,
                        사전증여=PriorGifts(그외에게_5년=100 * M, 증여당시_산출세액=9 * M, 증여_과세표준_합계=90 * M))
    rep3 = build_report(small, today=date(2025, 11, 4))
    assert rep3["세액"]["과세가액"] <= 500 * M and rep3["세액"]["증여세액공제"] == 0


def test_personal_deduction_breakdown_is_itemised():
    """감수 지적 6: 기초 2억 + 자녀 2명 1억 = 3억과 일괄 5억을 비교한다고 표시."""
    rep = build_report(base_intake(), today=date(2025, 11, 4))
    assert rep["계산내역"]["인적공제_개별합계"] == 300 * M and rep["계산내역"]["그밖의인적공제"] == 100 * M
    r07 = next(f for f in rep["점검"] if f["id"] == "R07")
    assert "300,000,000원" in r07["내용"] and "일괄공제 5억원" in r07["내용"]


def test_report_header_has_dates_and_exclusions():
    rep = build_report(base_intake(), today=date(2025, 11, 4))
    md = render_markdown(rep)
    assert "판정 기준일: 2025-11-04" in md and "법령 확인일: 상속세 및 증여세법 2025-10-01 시행본" in md and "2026-11-05" in md
    assert "넣지 않은 것" in md and "단기재상속" in md and "가산세" in md


def test_unknown_inputs_become_checks():
    rep = build_report(base_intake(unknown=["사전증여", "추정상속", "금융재산"]), today=date(2025, 11, 4))
    levels = {f["id"]: f["수준"] for f in rep["점검"]}
    assert levels["R01"] == "확인" and levels["R02"] == "확인" and levels["R05"] == "확인"
    assert rep["확인필요_입력"] == ["사전증여", "추정상속", "금융재산"]


def test_cohabiting_house_requirements():
    house = CohabitingHouse(가액=600 * M, 동거10년이상=True, 상속인_무주택=None, 일세대일주택=True)
    rep = build_report(base_intake(동거주택=house), today=date(2025, 11, 4))
    r06 = next(f for f in rep["점검"] if f["id"] == "R06")
    assert r06["수준"] == "확인" and rep["계산내역"]["동거주택상속공제"] == 0
    house2 = CohabitingHouse(가액=600 * M, 동거10년이상=True, 상속인_무주택=True, 일세대일주택=True,
                            취득자관계='직계비속', 동거상속인_주택상속=True, 계속동거=True, 미성년기간_제외확인=True)
    rep2 = build_report(base_intake(동거주택=house2), today=date(2025, 11, 4))
    assert rep2["계산내역"]["동거주택상속공제"] == 600 * M  # 한도 6억(법 제23조의2①)


def test_presumed_items_reach_calculator():
    """법 제15조①·영 제11조④: 1년 내 인출 3억(2억 이상) 중 용도불명 1.5억 → 1.5억 − min(3억×20%, 2억) = 9천만 산입."""
    from tax_brain_mcp.inheritance.schema import PresumedItem
    rep = build_report(base_intake(추정상속=[PresumedItem(kind="인출", window=1, amount=300 * M, unexplained=150 * M)]),
                       today=date(2025, 11, 4))
    assert rep["세액"]["추정상속재산"] == 90 * M
    r02 = next(f for f in rep["점검"] if f["id"] == "R02")
    assert r02["수준"] == "주의"
    # 2년 기준(5억)에는 못 미치는 2년 내 인출 3억은 산입되지 않는다
    rep2 = build_report(base_intake(추정상속=[PresumedItem(kind="인출", window=2, amount=300 * M, unexplained=150 * M)]),
                        today=date(2025, 11, 4))
    assert rep2["세액"]["추정상속재산"] == 0


def test_filing_deadline_passed_is_flagged():
    rep = build_report(base_intake(상속개시일=date(2025, 3, 10)), today=date(2025, 11, 4))  # 기한 2025-09-30 경과
    r10 = next(f for f in rep["점검"] if f["id"] == "R10")
    assert r10["수준"] == "주의" and "경과" in r10["제목"] and "35일" in r10["내용"]
    assert ["국세기본법", "제47조의2", "①"] in rep["근거"]


def test_valuation_and_short_term_reinheritance_rules():
    estate = [RealEstate(종류="상가·건물", 가액=2_000 * M, 평가기준="공시가격", 임대보증금=200 * M, 담보채무=300 * M)]
    rep = build_report(base_intake(부동산=estate, 단기재상속_10년내=True), today=date(2025, 11, 4))
    ids = {f["id"] for f in rep["점검"]}
    assert {"R11", "R11-1", "R11-2", "R13"} <= ids
    assert ["상속세 및 증여세법", "제61조", "⑤"] in rep["근거"]
    assert ["상속세 및 증여세법", "제66조", ""] in rep["근거"]
    assert ["상속세 및 증여세법", "제30조", "①"] in rep["근거"]


def test_sole_spouse_heir_no_lump_sum():
    rep = build_report(base_intake(상속인=Heirs(배우자=True, 자녀수=0, 직계존속수=0), 배우자_실제상속액=1_995 * M), today=date(2025, 11, 4))
    r07 = next(f for f in rep["점검"] if f["id"] == "R07")
    assert r07["수준"] == "주의" and rep["계산내역"]["일괄공제_적용"] is False


# ---- 2차 감수(2026-11-05, 계산 검토) 반영 ----
SOLE = dict(상속인=Heirs(배우자=True, 자녀수=0, 직계존속수=0),
            부동산=[RealEstate(종류="상가·건물", 가액=2_500 * M, 평가기준="공시가격", 임대보증금=200 * M, 담보채무=300 * M)],
            금융재산=500 * M, 간주상속재산=100 * M, 채무=500 * M, 공과금=5 * M, 장례비=12 * M, 봉안비=3 * M)


def test_sole_spouse_scenarios_have_no_virtual_coheir_rows():
    """2차 감수 1: 배우자 단독상속(민법 제1003조①)이면 0원·5억원 같은 가상 분할 행을 만들지 않는다."""
    rep = build_report(base_intake(**SOLE, 배우자_실제상속액=2_595 * M), today=date(2025, 11, 4))
    rows = rep["분할시나리오"]
    assert [r["시나리오"] for r in rows] == ["단독상속 전액"]
    assert rows[0]["배우자_실제상속액"] == 2_595 * M
    md = render_markdown(rep)
    assert "다른 상속인에게 간다" not in md and "단독상속" in md
    # 공동상속이면 종전대로 0원·5억원 행이 있다
    rep2 = build_report(base_intake(), today=date(2025, 11, 4))
    assert {"받지 않음", "5억원"} <= {r["시나리오"] for r in rep2["분할시나리오"]}


def test_estate_value_rows_separate_presumed_assets():
    """2차 감수 2: 표의 '상속재산가액'과 한도식의 용어를 통일한다(본래+간주 → 추정 가산 → 총상속재산가액)."""
    from tax_brain_mcp.inheritance.schema import PresumedItem
    rep = build_report(base_intake(**SOLE, 배우자_실제상속액=2_595 * M,
                                   추정상속=[PresumedItem(kind="인출", window=1, amount=300 * M, unexplained=150 * M)]),
                       today=date(2025, 11, 4))
    md = render_markdown(rep)
    assert "| 상속재산가액(본래 재산 + 간주상속재산) | 3,100,000,000원 |" in md
    assert "| 추정상속재산 가산 | 90,000,000원 |" in md
    assert "| 총상속재산가액(추정상속재산 포함) | 3,190,000,000원 |" in md
    r04 = next(f for f in rep["점검"] if f["id"] == "R04")
    assert "총상속재산가액 3,190,000,000원(추정상속재산 90,000,000원 포함)" in r04["내용"]
    assert rep["계산내역"]["배우자공제_한도"] == 2_685 * M
    # 추정상속재산 산입 설명에 20%·2억 차감 근거(영 제11조④)
    r02 = next(f for f in rep["점검"] if f["id"] == "R02")
    assert "60,000,000원" in r02["내용"] and ["상속세 및 증여세법 시행령", "제11조", "④"] in rep["근거"]


def test_late_filing_wording_for_sole_spouse():
    """2차 감수 4: 배우자 단독상속이면 '일괄공제 선택 가능'이라고 쓰지 않는다. 납부지연가산세 근거(국세기본법 제47조의4①) 추가."""
    rep = build_report(base_intake(**SOLE, 상속개시일=date(2025, 3, 10), 배우자_실제상속액=2_595 * M), today=date(2025, 11, 4))
    r10 = next(f for f in rep["점검"] if f["id"] == "R10")
    assert "일괄공제 선택은 가능" not in r10["내용"] and "일괄공제는 적용하지 않았다" in r10["내용"]
    assert ["국세기본법", "제47조의4", "①"] in rep["근거"]
    rep2 = build_report(base_intake(상속개시일=date(2025, 3, 10)), today=date(2025, 11, 4))
    assert "일괄공제는 선택할 수 있다" in next(f for f in rep2["점검"] if f["id"] == "R10")["내용"]


def test_short_term_reinheritance_explains_cap():
    """2차 감수 5: 단기재상속공제는 과세 요건과 한도(제30조③: 산출세액 − 증여세액공제 − 외국납부세액공제)를 밝힌다."""
    from tax_brain_mcp.inheritance.schema import PriorGifts
    gifts = PriorGifts(그외에게_5년=300 * M, 증여당시_산출세액=48 * M, 증여_과세표준_합계=290 * M, 증여재산공제_합계=10 * M)
    rep = build_report(base_intake(**SOLE, 배우자_실제상속액=2_595 * M, 사전증여=gifts, 단기재상속_10년내=True), today=date(2025, 11, 4))
    r13 = next(f for f in rep["점검"] if f["id"] == "R13")
    assert "상속세가 부과된 재산" in r13["내용"] and "현재 입력에서는 0원" in r13["내용"]
    assert ["상속세 및 증여세법", "제30조", "③"] in rep["근거"]


def test_additional_bases_for_amounts():
    """2차 감수 6: 임대료 환산(영 제50조⑦·규칙 제15조의2), 기초·자녀공제(제18조·제20조①), 제24조 제3호 특정."""
    from tax_brain_mcp.inheritance.schema import PriorGifts
    gifts = PriorGifts(그외에게_5년=300 * M, 증여당시_산출세액=48 * M, 증여_과세표준_합계=290 * M, 증여재산공제_합계=10 * M)
    rep = build_report(base_intake(**SOLE, 배우자_실제상속액=2_595 * M, 사전증여=gifts), today=date(2025, 11, 4))
    assert ["상속세 및 증여세법 시행령", "제50조", "⑦"] in rep["근거"]
    assert ["상속세 및 증여세법 시행규칙", "제15조의2", ""] in rep["근거"]
    r08 = next(f for f in rep["점검"] if f["id"] == "R08")
    assert "제24조 제3호" in r08["내용"] and "290,000,000원" in r08["내용"]
    rep2 = build_report(base_intake(), today=date(2025, 11, 4))
    r07 = next(f for f in rep2["점검"] if f["id"] == "R07")
    assert "자녀공제 2명 × 50,000,000원" in r07["내용"]
    assert ["상속세 및 증여세법", "제20조", "①"] in r07["근거"] and ["상속세 및 증여세법", "제18조", ""] in r07["근거"]


def test_secured_debt_without_financial_debt_is_flagged():
    """2차 감수 7: 담보채무가 있는데 금융채무 0원이면 채권자 확인 항목을 낸다(제14조①3호·④, 제22조①)."""
    rep = build_report(base_intake(**SOLE, 배우자_실제상속액=2_595 * M), today=date(2025, 11, 4))
    r = next(f for f in rep["점검"] if f["id"] == "R05-1")
    assert r["수준"] == "확인" and "200,000,000원 → 공제 40,000,000원" in r["내용"]
    assert ["상속세 및 증여세법", "제14조", "④"] in rep["근거"]
    rep2 = build_report(base_intake(**SOLE, 금융채무=300 * M, 배우자_실제상속액=2_595 * M), today=date(2025, 11, 4))
    assert not any(f["id"] == "R05-1" for f in rep2["점검"])


def test_scenario_marks_spouse_limit_reached():
    """2차 감수 8: 배우자공제 한도에 도달한 행을 표시하고, 각주가 '한도 이후엔 줄지 않는다'고 말한다."""
    rep = build_report(base_intake(배우자_실제상속액=None), today=date(2025, 11, 4))
    rows = {r["시나리오"]: r for r in rep["분할시나리오"]}
    assert rows["법정상속분(3/7)"]["한도도달"] is True and "한도 도달" in rows["법정상속분(3/7)"]["비고"]
    assert rows["분할 가능 전액"]["한도도달"] is True
    assert rows["5억원"]["한도도달"] is False
    md = render_markdown(rep)
    assert "한도에 도달한 뒤에는 더 받아도" in md and "많이 받을수록" not in md
    assert ["상속세 및 증여세법", "제19조", "④"] in rep["근거"]


def test_filing_credit_wording_mentions_deductions():
    """2차 감수 9: 신고세액공제는 '산출세액 − 법정 차감액'의 3%(제69조①)."""
    rep = build_report(base_intake(), today=date(2025, 11, 4))
    r10 = next(f for f in rep["점검"] if f["id"] == "R10")
    assert "세대생략 가산액을 포함한 산출세액에서 징수유예액과 법정 공제·감면액을 뺀 금액의 3%" in r10["내용"]
    assert "3,400,714원" in r10["내용"]


def test_payable_amount_truncates_to_ten_won():
    """2차 감수 10: 납부 단계 금액은 10원 미만 끝수 버림(국고금 관리법 제47조①). 원 단위 계산값은 보존."""
    from tax_brain_mcp.inheritance.report import payable_amount
    assert payable_amount(109_956_428) == 109_956_420 and payable_amount(0) == 0
    rep = build_report(base_intake(배우자_실제상속액=None), today=date(2025, 11, 4))
    legal = next(r for r in rep["분할시나리오"] if r["시나리오"].startswith("법정상속분"))
    assert legal["납부할세액"] == 109_956_428 and legal["납부할세액_납부단위"] == 109_956_420
    md = render_markdown(rep)
    assert "| 109,956,428원 |" in md and "109,956,420원" in md and ["국고금 관리법", "제47조", "①"] in rep["근거"]  # 3차 감수 8: 표는 원 단위, 끝수는 각주
    assert rep["납부할세액_납부단위"] == rep["세액"]["납부할세액"] == 213_885_000
