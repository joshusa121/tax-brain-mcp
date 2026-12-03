"""기대값: Openhago docs/01 9.2·9.3. 실행 결과로 기대값을 만들지 않는다."""

from datetime import date
from fractions import Fraction
import hashlib
import re

import pytest
from pydantic import ValidationError

from tax_brain_mcp.payroll.evidence import PayrollEnvelope
from tax_brain_mcp.payroll.service import DATA
from tax_brain_mcp.server import payroll_withholding_tax

EMPLOYEES = [
    (3500000, 1, 0, 100, 127220, 0, 127220, 127220, 127220, 12722, 12720),
    (3510000, 3, 1, 80, 62460, 20830, 41630, 33304, 33300, 3330, 3330),
    (3519000, 4, 2, 120, 49340, 45830, 3510, 4212, 4210, 421, 420),
]


def call(wage=3500000, family=1, children=0, ratio=100, month="2026-11"):
    return payroll_withholding_tax({"월급여액": wage, "공제대상가족수": family,
                                    "자녀수": children, "징수비율": ratio, "지급연월": month})


@pytest.mark.parametrize("w,n,c,ratio,t,child,after,scaled,income,local_before,local", EMPLOYEES)
def test_doc_9_2(w,n,c,ratio,t,child,after,scaled,income,local_before,local):
    envelope = call(w,n,c,ratio)
    r = envelope["결과"]
    s = r["단계별 값"]
    assert (r["소득세"], r["지방소득세"], r["합계"]) == (income, local, income + local)
    assert (s["표 세액"], s["자녀 차감액"], s["자녀 차감 후"], s["비율 적용 후"]) == (t,child,after,scaled)
    assert (s["10원 미만 버림"], s["지방소득세 절사 전"]) == (income,local_before)
    assert not s["소액 부징수 적용 여부"]
    assert (s["표 구간 하한"], s["표 구간 상한"]) == (3500000,3520000)
    assert s["적용한 판 번호"] == "2026-03"
    assert s["원 미만 잔액"] == {}
    PayrollEnvelope.model_validate(envelope)
    assert envelope["기준일"] == {"사실기준일":"2026-11-01", "법령시행본":"2026-02-27",
                                  "원문확인일":"2026-12-01", "응답일":date.today().isoformat()}
    assert len(envelope["근거"]) == 5
    assert envelope["근거"][0]["조항"] == "별표 2"
    assert not any("상속" in note for note in envelope["미확인"])


@pytest.mark.parametrize("w,n,t", [(3499999,1,124770),(3500000,1,127220),(3520000,1,129660),
                                   (3000000,1,74350),(5000000,3,237850)])
def test_doc_9_3_table(w,n,t):
    assert call(w,n)["결과"]["단계별 값"]["표 세액"] == t


def test_doc_9_3_child_floor_and_version_boundary():
    r = call(3500000,4,3)["결과"]
    assert (r["단계별 값"]["표 세액"], r["단계별 값"]["자녀 차감액"]) == (49340,79160)
    assert (r["소득세"],r["지방소득세"]) == (0,0)
    for month,version,deduction,scaled,income,effective in [
        ("2026-02","2026-01",29160,24216,24210,"2026-01-01"),
        ("2026-03","2026-03",45830,4212,4210,"2026-02-27"),
    ]:
        envelope = call(3519000,4,2,120,month)
        r = envelope["결과"]
        s = r["단계별 값"]
        assert (s["적용한 판 번호"],s["자녀 차감액"],s["비율 적용 후"],r["소득세"]) == (version,deduction,scaled,income)
        assert envelope["기준일"]["법령시행본"] == effective


@pytest.mark.parametrize("w,n,truncated,income,small", [(1730000,3,990,0,True),(1075000,1,1000,1000,False)])
def test_doc_9_3_small_amount(w,n,truncated,income,small):
    r = call(w,n,ratio=80)["결과"]
    assert (r["단계별 값"]["10원 미만 버림"],r["소득세"],r["단계별 값"]["소액 부징수 적용 여부"]) == (truncated,income,small)


@pytest.mark.skip(reason="v0.2는 간이세액표만: 9.3 보험·비과세 분류 네 사례는 범위 밖")
@pytest.mark.parametrize("case,expected", [
    ("연금 6800999 6월/7월", {"상한":(6370000,6590000),"근로자":(302570,313020)}),
    ("건강보험 하한/상한", {"전체":(20160,9183480),"근로자":(10080,4591740)}),
    ("요양 H71900 1~10월/11월", {"절사 전":("9448","9447.66"),"최종":(9440,9440)}),
    ("식대 199999/200000/200001", {"비과세":(199999,200000,200000),"마지막 과세":1}),
])
def test_doc_9_3_out_of_scope(case,expected):
    pass


@pytest.mark.parametrize("patch", [{"없는칸":0},{"월급여액":-1},{"월급여액":True},{"월급여액":3500000.0},
    {"공제대상가족수":0},{"자녀수":1},{"자녀수":-1},{"징수비율":90},{"징수비율":100.0},
    {"지급연월":"2026-2"},{"지급연월":"2026-13"},{"지급연월":"0000-01"}])
def test_input_errors(patch):
    with pytest.raises(ValidationError):
        payroll_withholding_tax({"월급여액":3500000,"공제대상가족수":1,"지급연월":"2026-03",**patch})


@pytest.mark.parametrize("month,wage", [("2024-12",3500000),("2025-12",3500000),("2027-01",3500000),
                                        ("2026-01",0),("2026-03",769999)])
def test_unsupported_is_envelope_without_tax(month,wage):
    envelope = call(wage,month=month)
    PayrollEnvelope.model_validate(envelope)
    assert envelope["결과"]["오류"] and envelope["미확인"]
    assert "소득세" not in envelope["결과"]
    assert envelope["결과"]["적용한 판 번호"] is None
    assert envelope["기준일"]["사실기준일"] == month + "-01"


def test_vendor_hashes():
    manifest = (DATA / "UPSTREAM.md").read_text(encoding="utf-8")
    records = re.findall(r"\| [^|]+ \| ([^| ]+) \| `([0-9a-f]{64})` \|",manifest)
    assert len(records) == 6
    for name,sha in records:
        assert hashlib.sha256((DATA / name).read_bytes()).hexdigest() == sha
    assert hashlib.sha256((DATA / "table.csv").read_bytes()).hexdigest() == "03aeac33ba73f0451ca6df036a47de027d81923d7b5175835d503c4809bc2b26"


def test_fractional_intermediates_preserve_vendor_precision():
    # Openhago tests/test_withholding.py: no intermediate rounding in high formula.
    r = call(14000001,4,2,120,"2026-03")["결과"]
    s = r["단계별 값"]
    remainder = s["원 미만 잔액"]["비율 적용 후"]
    assert s["비율 적용 후"] + Fraction(remainder["분자"], remainder["분모"]) == Fraction("3026412.44688")
    assert (r["소득세"],r["지방소득세"]) == (3026410,302640)
    assert s["고액 산식 구간"] == {"하한 초과":14000000,"상한 이하":28000000}


def test_vendor_failure_is_sanitized(monkeypatch):
    from tax_brain_mcp.payroll import service
    from tax_brain_mcp.vendor.openhago_withholding.withholding import CalculationError
    def fail():
        raise CalculationError("sensitive local diagnostic")
    monkeypatch.setattr(service,"table",fail)
    result = call()
    assert result["결과"]["오류"]
    assert "sensitive" not in str(result)


def test_lowest_row_and_family_extrapolation():
    assert call(770000)["결과"]["소득세"] == 0
    r = call(3700000,16)["결과"]
    assert (r["단계별 값"]["표 세액"],r["소득세"]) == (-2190,0)
