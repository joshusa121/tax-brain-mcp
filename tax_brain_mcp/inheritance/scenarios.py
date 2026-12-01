"""배우자 몫 분할 시나리오 비교. 배우자 실제 상속액만 바꿔 같은 계산을 여러 번 돌린다.

후보 금액은 '실제로 나눌 수 있는 재산'(상속재산+간주상속재산−채무−공과금) 안에서만 잡는다.
과세가액에는 사전증여·추정상속재산이 섞여 있어 실제 몫의 기준이 될 수 없다(2026-11-04 세무사 감수 반영).
배우자 단독상속(민법 제1003조①)이면 '덜 받는 몫이 다른 상속인에게 간다'는 전제가 성립하지 않으므로
0원·5억원 같은 가상 분할 행을 만들지 않는다(2026-11-05 2차 감수 반영).
"""

from __future__ import annotations

from fractions import Fraction

from ..vendor.upstage_calc.calc import inheritance_tax
from .schema import Intake


def candidate_amounts(intake: Intake, calc_once: dict) -> list[tuple[str, int, str]]:
    """비교할 배우자 실제 상속액 후보. (이름, 금액, 비고)."""
    share = intake.배우자_법정상속분()
    if share is None:
        return []
    순재산 = intake.분할가능_순재산
    한도 = calc_once["계산"]["배우자공제_한도"]
    if intake.배우자_단독상속():
        cands = [("단독상속 전액", 순재산, "다른 상속인이 없어 배우자가 전부 취득")]
        if intake.배우자_실제상속액 is not None and intake.배우자_실제상속액 != 순재산:
            cands.append(("입력값", intake.배우자_실제상속액,
                          "분할 가능 순재산을 넘음" if intake.배우자_실제상속액 > 순재산 else "순재산보다 적음: 유증·포기 등 취득 원인 확인"))
        return sorted(cands, key=lambda x: x[1])
    cands: list[tuple[str, int, str]] = [("받지 않음", 0, "")]
    if 순재산 > 500_000_000:
        cands.append(("5억원", 500_000_000, "최소 공제액과 같은 금액"))
    법정 = int(Fraction(순재산) * share)
    cands.append((f"법정상속분({share.numerator}/{share.denominator})", 법정, "분할 가능 순재산 × 법정상속분"))
    if 한도 < 순재산 and 한도 != 법정:
        cands.append(("공제 한도액", 한도, "이 금액을 넘겨 받아도 공제는 더 늘지 않음"))
    if 순재산 >= 3_000_000_000:
        cands.append(("30억원(공제 최대)", 3_000_000_000, "법정 최대 공제액"))
    cands.append(("분할 가능 전액", 순재산, "채무·공과금" + ("과 상속인 외 유증" if intake.상속인외_유증액 else "") + "을 뺀 상속재산 전부"))
    if intake.배우자_실제상속액 is not None:
        cands.append(("입력값", intake.배우자_실제상속액, "" if intake.배우자_실제상속액 <= 순재산 else "분할 가능 순재산을 넘음"))
    seen, out = set(), []
    for name, amt, note in cands:
        if amt in seen:
            continue
        seen.add(amt)
        out.append((name, amt, note))
    return sorted(out, key=lambda x: x[1])


def spouse_split_table(intake: Intake, calc_once: dict, 기한내신고: bool | None = None) -> list[dict]:
    rows = []
    for name, amt, note in candidate_amounts(intake, calc_once):
        kw = intake.to_calc_kwargs(배우자_실제상속액=amt, 기한내신고=기한내신고)
        res = inheritance_tax(**kw)
        if "error" in res:
            rows.append({"시나리오": name, "배우자_실제상속액": amt, "비고": note, "오류": res["error"]})
            continue
        공제 = res["계산"]["배우자상속공제"]
        한도 = min(res["계산"]["배우자공제_한도"], 3_000_000_000)
        한도도달 = amt >= 한도 and 공제 == 한도 and amt > 500_000_000
        notes = [n for n in (note, "배우자공제 한도 도달: 더 받아도 이번 세액은 줄지 않음" if 한도도달 else "") if n]
        if intake.상속인별 and any(h["취득액"] is None for h in kw.get("heir_shares") or []):
            notes.append("개인별 납부액은 새 분할안 확인 필요(증여세액공제는 개인별 한도로 계산)")
        rows.append({
            "시나리오": name,
            "배우자_실제상속액": amt,
            "배우자상속공제": 공제,
            "과세표준": res["결과"]["과세표준"],
            "납부할세액": res["결과"]["납부할세액"],
            "한도도달": 한도도달,
            "비고": "; ".join(notes),
        })
    return rows
