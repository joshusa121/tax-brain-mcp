"""2026-11-05 세무사 감수 웹 시험 피드백: 당연한 사실을 '주의'로 띄우지 않는다.

- 재산 0원인데 "공제 합계가 한도 0원을 넘었다"는 주의 → 과세가액 0이면 R08을 내지 않는다.
- 한도가 과세가액 그대로(유증·상속포기·사전증여 차감 없음)인데 공제가 더 큰 경우 → '정보'로, 과세표준 0·세액 없음만 알린다.
- 유증 등으로 한도가 깎여 공제가 줄어든 경우만 '주의'를 유지한다.
- 배우자 몫 미정이어도 최소 5억원 공제만으로 과세표준이 0이면 R03은 '정보'.
"""

from datetime import date

from tax_brain_mcp.inheritance.report import build_report
from tax_brain_mcp.inheritance.schema import Heirs, Intake
from tests.test_rules_report import base_intake, M


def _f(rep, rid):
    return next((f for f in rep["점검"] if f["id"] == rid), None)


def test_zero_estate_has_no_r08_and_r03_is_info():
    rep = build_report(Intake(상속개시일=date(2025, 7, 20), 상속인=Heirs(배우자=True, 자녀수=2), 금융재산=0, 배우자_실제상속액=None), today=date(2025, 11, 4))
    assert rep["세액"]["납부할세액"] == 0 and _f(rep, "R08") is None
    r03 = _f(rep, "R03")
    assert r03["수준"] == "정보" and "과세표준이 0원" in r03["내용"] and r03["조치"] is None
    assert not any(f["수준"] == "주의" for f in rep["점검"])


def test_small_estate_r08_is_info_not_warning():
    rep = build_report(Intake(상속개시일=date(2025, 7, 20), 상속인=Heirs(배우자=True, 자녀수=2), 금융재산=300 * M, 배우자_실제상속액=None), today=date(2025, 11, 4))
    r08 = _f(rep, "R08")
    assert r08["수준"] == "정보" and "과세가액보다 큼" in r08["제목"] and "상속세는 없다" in r08["내용"]
    assert rep["세액"]["과세표준"] == 0


def test_r08_stays_warning_when_limit_is_cut_by_bequest():
    rep = build_report(base_intake(상속인외_유증액=1_000 * M), today=date(2025, 11, 4))  # 한도 19.95억 − 10억 = 9.95억 < 공제 10.6억
    r08 = _f(rep, "R08")
    assert r08["수준"] == "주의" and "한도까지만 공제됐다" in r08["내용"]
    assert _f(build_report(base_intake(), today=date(2025, 11, 4)), "R08") is None  # 기준 사례는 한도 안
