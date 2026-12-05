"""분쟁 예방 묶음: 분할안 비교(plans), 일정표(schedule), 협의서 초안(agreement). 네트워크 없이 검사한다."""

import json
import pathlib
from datetime import date
from fractions import Fraction

from tax_brain_mcp.inheritance.plans import heirs_of, split_plans
from tax_brain_mcp.inheritance.schedule import timeline
from tax_brain_mcp.inheritance.schema import Intake

EX = pathlib.Path(__file__).resolve().parents[1] / "docs" / "examples"


def _ex(n):
    return Intake(**json.loads(next(EX.glob(f"{n}-*.입력.json")).read_text(encoding="utf-8")))


def test_legal_shares_follow_civil_code_1009():
    h = heirs_of(_ex("01"))  # 배우자 + 자녀 2 → 1.5 : 1 : 1
    assert [x["표시"] for x in h] == ["배우자", "자녀-1", "자녀-2"]
    assert [x["법정상속분"] for x in h] == [Fraction(3, 7), Fraction(2, 7), Fraction(2, 7)]
    assert all(x["유류분율"] == Fraction(1, 2) for x in h)  # 직계비속·배우자 1/2(민법 제1112조)
    only = heirs_of(Intake(상속개시일=date(2025, 6, 30), 상속인={"배우자": False, "자녀수": 3}))
    assert [x["법정상속분"] for x in only] == [Fraction(1, 3)] * 3
    asc = heirs_of(Intake(상속개시일=date(2025, 6, 30), 상속인={"배우자": True, "자녀수": 0, "직계존속수": 2}))
    assert asc[0]["법정상속분"] == Fraction(3, 7) and asc[1]["유류분율"] == Fraction(1, 3)


def test_split_plans_numbers_match_engine_and_mockup():
    r = split_plans(_ex("01"), today=date(2025, 11, 4))
    names = [p["이름"] for p in r["분할안"]]
    assert names[0] == "법정상속분대로" and "배우자가 전부" in names
    legal = r["분할안"][0]
    assert [x["받는재산"] for x in legal["상속인"]] == [857_142_857, 571_428_571, 571_428_572] and sum(x["받는재산"] for x in legal["상속인"]) == r["분할가능_순재산"] == 2_000_000_000
    assert legal["납부할세액"] == 109_956_428 and legal["이차_납부할세액"] is not None and legal["합계"] == legal["납부할세액"] + legal["이차_납부할세액"]
    assert legal["안분_보류"] is None and all(x["납부할세액"] is not None for x in legal["상속인"])
    assert abs(sum(x["납부할세액"] for x in legal["상속인"]) - legal["납부할세액"]) <= len(legal["상속인"])  # 안분 합 = 총세액(끝수 범위)
    full = next(p for p in r["분할안"] if p["이름"] == "배우자가 전부")
    assert full["상속인"][1]["받는재산"] == 0 and full["상속인"][1]["유류분_미달"] and full["유류분_미달자"] == ["자녀-1", "자녀-2"]
    assert full["상속인"][1]["유류분"] == int(Fraction(2_000_000_000) * Fraction(2, 7) / 2)  # 기초재산 × 법정상속분 × 1/2
    assert "유류분 미달 가능" in full["배지"] and "이번 세금 최소" in full["배지"]
    assert "두 번 합쳐 최소" in legal["배지"] and full["합계"] > legal["합계"]
    titles = [c["제목"] for c in r["확인"]]
    assert any("유류분에 미달할 수 있다" in t for t in titles) and any("함께 책임진다" in t for t in titles) and any("두 번 합치면" in t for t in titles)
    assert [["민법", "제1112조", ""], ["민법", "제1113조", "①"], ["민법", "제1115조", "①"]] == r["확인"][0]["근거"]


def test_custom_plan_and_edge_cases():
    r = split_plans(_ex("01"), plans=[{"이름": "배우자 5억", "배우자_실제상속액": 500_000_000}], today=date(2025, 11, 4))
    p = r["분할안"][0]
    assert [x["받는재산"] for x in p["상속인"]] == [500_000_000, 750_000_000, 750_000_000] and p["납부할세액"] == 213_885_000 and p["이차_납부할세액"] == 0
    r2 = split_plans(_ex("01"), plans=[{"이름": "직접", "상속인_몫": [1_000_000_000, 600_000_000, 400_000_000]}], today=date(2025, 11, 4))
    assert [x["받는재산"] for x in r2["분할안"][0]["상속인"]] == [1_000_000_000, 600_000_000, 400_000_000]
    sole = split_plans(_ex("02"), today=date(2025, 11, 4))  # 배우자 단독상속: 한 가지 안, 2차 없음
    assert len(sole["분할안"]) == 1 and sole["분할안"][0]["이차_납부할세액"] is None
    kids = split_plans(Intake(상속개시일=date(2025, 6, 30), 상속인={"배우자": False, "자녀수": 2}, 금융재산=1_000_000_000), today=date(2025, 11, 4))
    assert len(kids["분할안"]) == 1 and [x["받는재산"] for x in kids["분할안"][0]["상속인"]] == [500_000_000, 500_000_000]


def test_timeline_dates_and_basis():
    t = timeline(_ex("01"), today=date(2025, 11, 4))  # 상속개시 2025-06-30
    by = {x["id"]: x for x in t["항목"]}
    assert by["death_report"]["날짜"] == "2025-07-30" and by["renounce"]["날짜"] == "2025-09-30" and by["renounce"]["상태"] == "지남"
    assert by["filing"]["날짜"] == "2025-12-31" and by["filing"]["상태"] == "임박" and by["filing"]["남은일"] == 57
    assert by["gift_lookup"]["날짜"] == "2025-12-17" and by["acq_tax"]["날짜"] == "2025-12-31" and by["onestop"]["날짜"] == "2026-06-30"
    assert by["spouse_split"]["날짜"] == "2026-09-30" and by["agreement"]["날짜"] is None and by["agreement"]["상태"] == "기한없음"
    assert ["지방세법", "제20조", "①"] in by["acq_tax"]["근거"] and ["민법", "제1019조", "①"] in by["renounce"]["근거"]
    # 휴일 이동: 2025-02-28 사망 → 법정 말일 2025-08-31(일) → 9/1, 취득세도 같은 날로 옮기고 지방세기본법 제24조①을 단다
    t2 = timeline(Intake(상속개시일=date(2025, 2, 28), 상속인={"배우자": True, "자녀수": 1}), today=date(2025, 3, 1))
    b2 = {x["id"]: x for x in t2["항목"]}
    assert b2["filing"]["날짜"] == "2025-09-01" and any(b[:3] == ["국세기본법", "제5조", "①"] for b in b2["filing"]["근거"])
    assert b2["acq_tax"]["날짜"] == "2025-09-01" and any(b[:3] == ["지방세기본법", "제24조", "①"] for b in b2["acq_tax"]["근거"])
    assert [x["id"] for x in t2["항목"]][:2] == ["death_report", "renounce"] and t2["항목"][-1]["id"] == "agreement"
