"""검증된 vendor 계산을 호출하고 한글 봉투로 옮긴다. 세금 산식 없음."""

import csv
from datetime import date
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

from ..inheritance.input_validation import validate
from ..vendor.openhago_withholding.withholding import CalculationError, WithholdingTable
from .evidence import envelop
from .schema import PayrollInput

DATA = Path(__file__).resolve().parents[1] / "vendor" / "openhago_withholding"


@lru_cache(maxsize=1)
def table():
    return WithholdingTable(DATA)


def withholding_result(payroll: dict) -> dict:
    p = validate(PayrollInput, payroll, prefix=("payroll",))
    fact = date.fromisoformat(p.지급연월 + "-01")
    with (DATA / "versions.csv").open(encoding="utf-8", newline="") as stream:
        versions = list(csv.DictReader(stream))
    metadata = next((v for v in versions if v["원천징수 적용 시작일"] <= fact.isoformat()
                     and (not v["원천징수 적용 종료일"] or fact.isoformat() <= v["원천징수 적용 종료일"])), None)
    unknown = []
    if fact.year != 2026:
        unknown.append("2026년 이외 지급분은 원본 모듈 지원 범위 밖이며 2027년 이후 규칙은 미확인")
    if p.월급여액 < 770_000:
        unknown.append("월급여액 770,000원 미만 처리 근거 미확인: 최저 구간 확장·0원 추정 없음")
    try:
        r = table().calculate(p.월급여액, p.공제대상가족수, p.자녀수, fact, p.징수비율)
    except CalculationError:
        # Do not leak local file paths from vendor loading failures.
        unknown.append("원본 모듈이 계산을 중단함: 지원 기간·표 범위·검증 데이터 확인 필요")
        if fact.year != 2026 or metadata is None:
            metadata = versions[-1]
            unknown.append("적용 판 없음: 기준일의 법령시행본·원문확인일 및 별표 근거는 보유 최신 판의 참고 정보이며 해당 지급분 적용 근거가 아님")
        return envelop({"지급연월": p.지급연월, "적용한 판 번호": None,
                        "오류": "확인된 간이세액표로 계산할 수 없습니다"}, metadata, fact, unknown)
    metadata = next(v for v in versions if v["판 번호"] == r.version)
    exact = {"표 세액": r.table_tax, "자녀 차감 후": r.after_child_deduction,
             "비율 적용 후": r.after_ratio, "지방소득세 절사 전": r.local_before_truncation}
    result = {
        **p.model_dump(), "소득세": r.income_tax, "지방소득세": r.local_income_tax,
        "합계": r.income_tax + r.local_income_tax,
        "단계별 값": {
            "적용한 판 번호": r.version, "표 구간 하한": r.table_interval[0],
            "표 구간 상한": r.table_interval[1], "표 구간 기준": "하한 이상·상한 미만; 고액 산식이면 1천만원 기준 행",
            **{key: int(value) for key, value in exact.items()},
            "자녀 차감액": r.child_deduction, "10원 미만 버림": r.income_after_truncation,
            "소액 부징수 적용 여부": r.small_amount_non_collection,
            "고액 산식 구간": None if r.formula_interval is None else {
                "하한 초과": r.formula_interval[0], "상한 이하": r.formula_interval[1]},
            "고액 산식": r.formula_sentence,
            "원 미만 잔액": {key: {"분자": remainder.numerator, "분모": remainder.denominator}
                           for key, value in exact.items() if (remainder := Fraction(value) - int(value))},
        },
    }
    return envelop(result, metadata, fact, unknown)
