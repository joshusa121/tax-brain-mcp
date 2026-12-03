"""1단계 되묻기(2026-11-05): 엔진이 더 물을 것을 질문으로 돌려주고, 답이 들어오면 '확인' 항목이 줄며 세액은 그대로다.

완료 기준: 예시 04에서 되묻기를 모두 답하면 보고서 '확인' 항목 2건 → 0건, 납부할세액 371,893,868원 불변.
새 평가 규칙: 최근 시가가 있으면 그 값(법 §60②), 보충적 평가면 임대료 환산가액(연임대료 ÷ 12% + 보증금)과 비교해 큰 금액(법 §61⑤).
"""

import json
import pathlib
from datetime import date

from tax_brain_mcp.inheritance.followups import followups
from tax_brain_mcp.inheritance.report import build_report
from tax_brain_mcp.inheritance.schema import Intake, MinorSkip, RealEstate
from tests.test_rules_report import base_intake, M

EX04 = pathlib.Path(__file__).resolve().parents[1] / "docs" / "examples" / "04-손자유증-사전증여-상속인별안분.입력.json"


def _ids(it):
    return [q["id"] for q in followups(it)]


def _checks(rep):
    return [f["id"] for f in rep["점검"] if f["수준"] == "확인"]


def test_case04_followups_then_zero_checks_and_same_tax():
    it = Intake(**json.loads(EX04.read_text(encoding="utf-8")))
    assert _ids(it) == ['피상속인_외국주소', '상속인.외국주소_있음', '손자미성년',
                        '담보평가[1].담보유형', '담보평가[1].공동담보', '담보평가[1].신용보증기관_보증액',
                        '담보평가[1].담보채권_임대보증금중복액', '감정기관[1]', '감정기간[1]', '담보은행[1]']
    before = build_report(it, today=date(2025, 11, 4))
    assert _checks(before) == ["R05-2", "R11-3", "R11-2"]
    q = {x["id"]: x for x in followups(it)}
    assert q["담보은행[1]"]["종류"] == "yesno" and q["감정기관[1]"]["선택지"][1]["값"] == 2 and q["담보은행[1]"]["path"] == "부동산[1].담보채무_금융기관"
    # 되묻기에 모두 답한다(감정가 상가라 임대료 환산 비교는 하지 않는다)
    d = json.loads(EX04.read_text(encoding="utf-8"))
    d["부동산"][1].update({"감정기관수": 2, "감정평가_기간내": True, "담보채무_금융기관": True,
                         '담보유형': '저당권', '공동담보': False, '신용보증기관_보증액': 0, '담보채권_임대보증금중복액': 0})
    d['피상속인_외국주소'] = False
    d['상속인']['외국주소_있음'] = False
    d["상속인"]["세대생략_미성년"] = [{"상속유증액": 0}]
    it2 = Intake(**d)
    assert _ids(it2) == []
    after = build_report(it2, today=date(2025, 11, 4))
    assert _checks(after) == [] and after["세액"]["납부할세액"] == before["세액"]["납부할세액"] == 371_893_868
    ids = {f["id"]: f for f in after["점검"]}
    assert ids["R11-3"]["수준"] == "정보" and ids["R05-2"]["수준"] == "정보" and "R11-1" not in ids  # 감정가는 임대료 비교 대상 아님


def test_rent_conversion_replaces_official_price_when_larger():
    re = RealEstate(종류="상가·건물", 가액=1_000 * M, 평가기준="공시가격", 임대보증금=100 * M, 연임대료=120 * M)
    assert re.임대료환산가액 == 1_100 * M and re.평가액 == 1_100 * M and re.평가기준_적용 == "임대료환산"
    rep = build_report(base_intake(부동산=[re]), today=date(2025, 11, 4))
    assert rep["세액"]["상속재산가액"] == 1_100 * M + 300 * M
    r = next(f for f in rep["점검"] if f["id"] == "R11-1")
    assert r["수준"] == "정보" and "큰 쪽인 환산가액 1,100,000,000원" in r["내용"]
    # 임대료가 적으면 입력 가액 유지, 질문은 더 안 나온다
    small = RealEstate(종류="상가·건물", 가액=1_000 * M, 평가기준="공시가격", 임대보증금=100 * M, 연임대료=12 * M)
    assert small.평가액 == 1_000 * M and "임대료[0]" not in _ids(base_intake(부동산=[small]))
    assert "임대료[0]" in _ids(base_intake(부동산=[RealEstate(종류="상가·건물", 가액=1_000 * M, 평가기준="공시가격", 임대보증금=100 * M)]))


def test_recent_market_price_overrides_and_clears_warning():
    re = RealEstate(종류="주택", 가액=1_700 * M, 평가기준="공시가격", 최근_시가=2_000 * M)
    assert re.평가액 == 2_000 * M and re.평가기준_적용 == "시가"
    rep = build_report(base_intake(부동산=[re]), today=date(2025, 11, 4))
    ids = {f["id"]: f for f in rep["점검"]}
    assert rep["세액"]["상속재산가액"] == 2_300 * M and "R11" not in ids and ids["R11-0"]["수준"] == "정보"
    assert "시가확인[0]" not in _ids(base_intake(부동산=[re]))
    assert "시가확인[0]" in _ids(base_intake())  # 공시가격이면 묻는다
    assert RealEstate(종류="주택", 가액=1 * M, 평가기준="공시가격", 최근_시가=0).최근_시가 is None  # '없음'은 None


def test_private_lender_and_insurance_recipient_answers():
    re = RealEstate(종류="주택", 가액=1_700 * M, 평가기준="시가", 담보채무=200 * M, 담보채무_금융기관=False)
    rep = build_report(base_intake(부동산=[re], 채무=200 * M, 금융채무=0), today=date(2025, 11, 4))
    r = next(f for f in rep["점검"] if f["id"] == "R05-2")
    assert r["수준"] == "정보" and "개인 채무 200,000,000원" in r["내용"] and not any(f["id"] == "R05-1" for f in rep["점검"])
    rep2 = build_report(base_intake(간주상속재산=100 * M, 간주상속재산_중_금융재산=100 * M, 간주상속재산_수령인="자녀"), today=date(2025, 11, 4))
    r15 = next(f for f in rep2["점검"] if f["id"] == "R15")
    assert r15["수준"] == "정보" and "자녀이(가) 받는" in r15["내용"] and "배우자가 실제 상속받은 금액 1,000,000,000원" in r15["내용"]
    assert "보험수령인" in _ids(base_intake(간주상속재산=100 * M)) and "보험수령인" not in _ids(base_intake(간주상속재산=100 * M, 간주상속재산_수령인="자녀"))


def test_minor_grandchild_and_presumed_kind_prompts():
    it = base_intake(상속인=dict(배우자=True, 자녀수=2, 세대생략_상속액=300 * M))
    assert "손자미성년" in _ids(it)
    it2 = base_intake(상속인=dict(배우자=True, 자녀수=2, 세대생략_상속액=300 * M, 세대생략_미성년=[MinorSkip(상속유증액=0)]))
    assert "손자미성년" not in _ids(it2)
    from tax_brain_mcp.inheritance.schema import PresumedItem
    two = [PresumedItem(kind="인출", window=1, amount=150 * M, unexplained=100 * M), PresumedItem(kind="처분", window=2, amount=150 * M, unexplained=100 * M)]
    assert [q for q in _ids(base_intake(추정상속=two)) if q.startswith("추정종류")] == ["추정종류[0]", "추정종류[1]"]
    assert not [q for q in _ids(base_intake(추정상속=two[:1])) if q.startswith("추정종류")]  # 1건이면 묻지 않는다
