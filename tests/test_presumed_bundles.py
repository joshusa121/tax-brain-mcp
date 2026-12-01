"""추정상속재산의 1년·2년 묶음(법 §15①, 영 §11①④⑤). 마지막 모델 한계였던 '겹치는 추정상속 묶음' 구현(2026-11-05).

같은 재산 종류끼리 1년 이내 합계(2억)와 2년 이내 합계(5억, 1년분 포함)를 따로 판정하고, 둘 다 해당하면 각각 영 §11④로 계산한
추정액 중 큰 금액을 쓴다(기획재정부 재산세제과-1554, 2022.12.21; 서면-2021-법규재산-5066, 2022.12.22). 종류가 없는 옛 입력은 건별 판정(호환).
"""

from datetime import date

import pytest

from tax_brain_mcp.vendor.upstage_calc.calc import _추정상속재산
from tax_brain_mcp.inheritance.report import build_report
from tax_brain_mcp.inheritance.schema import PresumedItem
from tests.test_rules_report import base_intake, M


def _r(rep, rid):
    return next(f for f in rep["점검"] if f["id"] == rid)


def _item(kind, window, amount, unexplained, 종류=None):
    return {"kind": kind, "window": window, "amount": amount, "unexplained": unexplained, "종류": 종류}


def test_same_kind_bundles_across_years_and_takes_larger_estimate():
    # 현금 1년 3억(불명 1.5억) + 1~2년 3억(불명 2억): 1년 묶음 1.5억 − 6천만 = 9천만, 2년 묶음 3.5억 − min(1.2억, 2억) = 2.3억 → 큰 쪽 2.3억
    total, d = _추정상속재산(2025, [_item("인출", "1년", 300 * M, 150 * M, "현금예금유가증권"), _item("인출", "2년", 300 * M, 200 * M, "현금예금유가증권")])
    assert total == 230 * M and len(d) == 1
    g = d[0]
    assert g["양쪽충족"] and g["적용"] == "2년" and g["1년"]["추정액"] == 90 * M and g["2년"]["추정액"] == 230 * M
    assert g["2년"]["합계"] == 600 * M and g["2년"]["차감액"] == 120 * M
    # 1년 쪽이 더 크면 1년 적용: 1년 4억(불명 4억) → 3.2억, 2년 6억(불명 4억) → 2.8억
    total, d = _추정상속재산(2025, [_item("인출", "1년", 400 * M, 400 * M, "현금예금유가증권"), _item("인출", "2년", 200 * M, 0, "현금예금유가증권")])
    assert total == 320 * M and d[0]["적용"] == "1년" and d[0]["양쪽충족"]


def test_only_two_year_threshold_met_uses_whole_bundle():
    # 1년 1억 + 1~2년 4.5억 = 5.5억 ≥ 5억(1년 1억은 2억 미만): 불명 2억 − min(1.1억, 2억) = 9천만
    total, d = _추정상속재산(2025, [_item("처분", "1년", 100 * M, 100 * M, "부동산"), _item("처분", "2년", 450 * M, 100 * M, "부동산")])
    assert total == 90 * M and d[0]["적용"] == "2년" and not d[0]["1년"]["요건충족"]


def test_different_kinds_are_not_combined_and_debts_are_one_bundle():
    # 부동산 1.5억 + 현금 1.5억(모두 1년): 종류별로 2억 미만 → 0
    total, d = _추정상속재산(2025, [_item("처분", "1년", 150 * M, 150 * M, "부동산"), _item("인출", "1년", 150 * M, 150 * M, "현금예금유가증권")])
    assert total == 0 and [x["적용"] for x in d] == [None, None]
    # 채무는 종류 없이 전부 한 묶음: 1년 1.5억 + 1~2년 4억 = 5.5억 → 2년 기준, 불명 3억 − 1.1억 = 1.9억
    total, d = _추정상속재산(2025, [_item("채무", "1년", 150 * M, 150 * M), _item("채무", "2년", 400 * M, 150 * M)])
    assert total == 190 * M and d[0]["묶음"] == "채무 부담액" and d[0]["적용"] == "2년"


def test_legacy_items_without_kind_stay_per_item_and_are_flagged():
    items = [PresumedItem(kind="인출", window=1, amount=300 * M, unexplained=150 * M), PresumedItem(kind="인출", window=2, amount=300 * M, unexplained=200 * M)]
    rep = build_report(base_intake(추정상속=items), today=date(2025, 11, 4))
    assert rep["세액"]["추정상속재산"] == 90 * M  # 건별: 1년 3억 → 9천만, 2년 3억 < 5억 → 0
    assert any("재산 종류가 없어 건별로만" in f["내용"] for f in rep["점검"] if f["id"].startswith("C"))
    # 종류를 적으면 묶여서 2.3억, 확인 표시 없음
    items = [PresumedItem(kind="인출", window=1, amount=300 * M, unexplained=150 * M, 종류="현금예금유가증권"),
             PresumedItem(kind="인출", window=2, amount=300 * M, unexplained=200 * M, 종류="현금예금유가증권")]
    rep = build_report(base_intake(추정상속=items), today=date(2025, 11, 4))
    assert rep["세액"]["추정상속재산"] == 230 * M
    assert not any("건별로만" in f["내용"] for f in rep["점검"] if f["id"].startswith("C"))
    r02 = _r(rep, "R02")
    assert r02["수준"] == "주의" and "재산세제과-1554" in r02["내용"] and "현금·예금·유가증권: 2년 이내 합계 600,000,000원" in r02["내용"]
    assert ["상속세 및 증여세법 시행령", "제11조", "⑤"] in rep["근거"]


def test_below_threshold_gives_info_finding_and_validation():
    rep = build_report(base_intake(추정상속=[PresumedItem(kind="처분", window=1, amount=150 * M, unexplained=150 * M, 종류="부동산")]), today=date(2025, 11, 4))
    assert rep["세액"]["추정상속재산"] == 0
    r02 = _r(rep, "R02")
    assert r02["수준"] == "정보" and "요건 미달" in r02["제목"] and "부동산: 요건 미충족(1년 150,000,000원 < 2억" in r02["내용"]
    with pytest.raises(ValueError):  # 불명액이 금액을 넘을 수 없다
        PresumedItem(kind="인출", window=1, amount=100 * M, unexplained=150 * M)
    with pytest.raises(ValueError):  # 채무에는 종류를 적지 않는다
        PresumedItem(kind="채무", window=1, amount=300 * M, unexplained=100 * M, 종류="기타")
