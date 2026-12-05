"""분할안 비교(분쟁 예방 A·B·C). 가족이 같은 숫자를 보고 정하도록, 분할안마다 '누가 얼마를 받고 얼마를 내는지'와
배우자가 나중에 돌아가실 때 또 낼 세금(2차 상속)을 한 묶음으로 계산한다. 계산은 모두 build_report(같은 엔진)를 다시 돌린 것이다.

- 받는 재산(몫)은 분할 가능 순재산(상속재산+간주상속재산−채무−공과금−상속인 외 유증)을 나눈 것이다. 상속인별 세금 안분(영 제3조①)의
  취득액은 이 몫을 '과세가액−가산 증여재산'(영 제3조①1호 나목)에 비례해 맞춘 값이라, 장례비·봉안비·추정상속재산은 몫의 비율대로 붙는다.
- 법정상속분은 민법 제1009조(동순위 균분, 배우자는 5할 가산). 유류분은 민법 제1112조(직계비속·배우자 1/2, 직계존속 1/3)·제1113조①
  (상속개시 시 재산 + 증여재산 − 채무). 여기서는 기초재산을 '분할 가능 순재산 + 상속인 외 유증 + 세법상 합산 사전증여'로 두므로
  '미달 가능성'까지만 말하고, 특별수익·기여분·10년 밖 증여는 넣지 않는다(변호사 영역).
- 2차 상속은 배우자가 받은 몫만 자녀에게 다시 상속된다고 보고, 배우자 본인 재산 0, 같은 법·같은 해, 기타재산(금융재산공제 없음)으로 계산한
  '단기재상속 세액공제(법 제30조) 전' 금액이다. 공제율은 재상속까지의 햇수에 따라 100%~10%라 시점을 모르면 넣을 수 없다.
- 연대납세: 상속인·수유자는 각자 받았거나 받을 재산을 한도로 연대하여 납부할 의무가 있다(법 제3조의2③).

세무사 확인 전 기본값: 입력값 안은 입력 명세를 보존한다. 다른 안은 수유자 명세를 고정하고,
세금 안분 기준에서 수유자 취득액을 뺀 금액만 법정 상속인 몫 비율로 배분한다.
"""

from __future__ import annotations

from datetime import date
from fractions import Fraction
from typing import Annotated

from pydantic import Field, StrictInt

from .input_validation import InputModel, validate
from .legal_wording import COMPENSATION_NOT_INCLUDED, RETROACTIVE_APPLIES, reserved_share_claim
from .report import build_report
from .schema import Intake

LAW = "상속세 및 증여세법"
DECREE = "상속세 및 증여세법 시행령"
CIVIL = "민법"
SPECIFIC_LEGACY_ASSUMPTION = "유증은 특정유증으로 보고 수유자 몫을 분할안과 무관하게 고정했다. 포괄유증이면 수유자가 상속인과 같은 권리의무를 가지므로(민법 제1078조) 이 비교가 맞지 않는다."
SPECIFIC_LEGACY_BASIS = [CIVIL, "제1078조", ""]
BASIS = [[CIVIL, "제1009조", "①"], [CIVIL, "제1009조", "②"], [CIVIL, "제1112조", ""], [CIVIL, "제1113조", "①"],
         [LAW, "제3조의2", "③"], [LAW, "제30조", "①"], [LAW, "제30조", "②"], [DECREE, "제3조", "①"]]
ASSUMPTIONS = [
    "받는 재산은 분할 가능 순재산(상속재산+보험금 등−채무−공과금−상속인 외 유증)을 나눈 것이고, 세금 안분의 취득액은 이 몫에 비례해 장례비·추정상속재산을 붙여 맞췄다(영 제3조①1호 나목).",
    "유류분은 '분할 가능 순재산 + 상속인 외 유증 + 세법상 합산 사전증여'에 법정상속분과 유류분 비율(민법 제1112조)을 곱한 참고치다. 특별수익·기여분·10년 밖 증여는 넣지 않았으므로 미달 '가능성'만 본다.",
    "2차 상속세는 배우자가 받은 몫만 자녀에게 다시 상속된다고 보고, 배우자 본인 재산 0·같은 법·금융재산공제 없음으로 계산한 단기재상속 세액공제(법 제30조) 전 금액이다.",
]


class UserPlan(InputModel):
    이름: str | None = None
    배우자_실제상속액: StrictInt | None = None
    상속인_몫: list[Annotated[StrictInt, Field(ge=0)]] | None = None


def validate_user_plans(intake, plans):
    """사용자 몫은 장례비 등 안분 조정 전의 분할 가능 순재산 기준이다."""
    expected = intake.분할가능_순재산
    for i, raw in enumerate(plans):
        plan = validate(UserPlan, raw, ('plans', i))
        if plan.상속인_몫 is not None:
            _amounts(intake, heirs_of(intake), raw)  # 기존 길이·순서 안내
            actual = sum(plan.상속인_몫)
            if actual != expected:
                raise ValueError(f'plans.{i}.상속인_몫: 기대 합계 {expected:,}원, 입력 합계 {actual:,}원, 차이 {actual-expected:+,}원. 법정 상속인 몫 합계를 맞추세요')
        spouse = plan.배우자_실제상속액
        if spouse is not None and not 0 <= spouse <= expected:
            raise ValueError(f'plans.{i}.배우자_실제상속액: 0원 이상, 나눌 금액 {expected:,}원 이하여야 합니다. 입력 {spouse:,}원, 상한과 차이 {spouse-expected:+,}원')


def heirs_of(intake: Intake) -> list[dict]:
    """상속인 목록과 법정상속분(민법 제1009조). [{구분, 표시, 법정상속분(Fraction), 유류분율(Fraction)}]."""
    h = intake.상속인
    out: list[dict] = []
    if h.자녀수 > 0:
        others = [("자녀", i) for i in range(h.자녀수)]
        frac = Fraction(1, 2)  # 직계비속 유류분 = 법정상속분의 1/2(민법 제1112조1호)
    elif h.직계존속수 > 0:
        others = [("직계존속", i) for i in range(h.직계존속수)]
        frac = Fraction(1, 3)
    else:
        others = []
        frac = Fraction(1, 2)
    total = (Fraction(3, 2) if h.배우자 else 0) + len(others)
    if total == 0:
        return out
    if h.배우자:
        out.append({"구분": "배우자", "표시": "배우자", "법정상속분": Fraction(3, 2) / total, "유류분율": Fraction(1, 2)})
    many = len(others) > 1
    for name, i in others:
        out.append({"구분": name, "표시": f"{name}-{i + 1}" if many else name, "법정상속분": Fraction(1) / total, "유류분율": frac})
    return out


def _split(total: int, weights: list[Fraction]) -> list[int]:
    """total을 비율대로 정수로 나누고 끝수는 마지막에 붙인다(합이 정확히 total)."""
    if not weights:
        return []
    s = sum(weights)
    parts = [int(Fraction(total) * w / s) for w in weights[:-1]]
    parts.append(total - sum(parts))
    return parts


def default_plans(intake: Intake, base_rep: dict) -> list[dict]:
    """기본 비교 대상. 배우자가 있으면 법정상속분·입력값·공제 한도액·배우자 전액, 없으면 균등 한 가지.
    plan = {이름, 배우자_실제상속액 | None, 상속인_몫: [int] | None}. 상속인_몫이 없으면 배우자 몫을 뺀 나머지를 균분한다."""
    heirs = heirs_of(intake)
    net = intake.분할가능_순재산
    if not heirs or net <= 0:
        return []
    spouse = intake.상속인.배우자
    if not spouse:
        return [{"이름": "균등 분할", "배우자_실제상속액": None, "상속인_몫": None}]
    if intake.배우자_단독상속():
        return [{"이름": "배우자 단독 상속", "배우자_실제상속액": net, "상속인_몫": None}]
    share = heirs[0]["법정상속분"]
    legal = int(Fraction(net) * share)
    cap = min(base_rep["계산내역"].get("배우자공제_한도", 0), 3_000_000_000)
    plans = [{"이름": "법정상속분대로", "배우자_실제상속액": legal, "상속인_몫": None}]
    if intake.배우자_실제상속액 is not None and (intake.배우자_실제상속액 != legal or intake.상속인별):
        plans.append({"이름": "지금 입력한 몫", "배우자_실제상속액": min(intake.배우자_실제상속액, net), "상속인_몫": None})
    if 0 < cap < net and cap != legal and cap != intake.배우자_실제상속액:
        plans.append({"이름": "배우자 공제 한도까지", "배우자_실제상속액": cap, "상속인_몫": None})
    if net != intake.배우자_실제상속액:
        plans.append({"이름": "배우자가 전부", "배우자_실제상속액": net, "상속인_몫": None})
    return plans


def _amounts(intake: Intake, heirs: list[dict], plan: dict) -> list[int]:
    net = intake.분할가능_순재산
    if plan.get("상속인_몫") is not None:
        amts = [int(a) for a in plan["상속인_몫"]]
        if len(amts) != len(heirs):
            order = ", ".join(h["표시"] for h in heirs)
            raise ValueError(f"상속인_몫은 법정 상속인 순서({order})대로 {len(heirs)}개를 적어야 합니다. 수유자는 배열에 포함하지 않으며 입력 명세의 몫을 고정합니다")
        return amts
    sp = plan.get("배우자_실제상속액")
    if intake.상속인.배우자:
        sp = net if sp is None else max(0, min(int(sp), net))
        rest = net - sp
        others = _split(rest, [Fraction(1)] * (len(heirs) - 1))
        return [sp] + others
    return _split(net, [Fraction(1)] * len(heirs))


def _second_inheritance(intake: Intake, spouse_amount: int, today: date | None) -> dict | None:
    """배우자가 받은 몫이 자녀(또는 직계존속 없이 자녀만)에게 다시 상속될 때의 세액. 자녀가 없으면 계산하지 않는다."""
    if spouse_amount <= 0 or intake.상속인.자녀수 == 0:
        return None
    d2 = Intake(상속개시일=intake.상속개시일, 거주자=True, 상속인={"배우자": False, "자녀수": intake.상속인.자녀수},
                기타재산=spouse_amount, 기한내신고_예정=True)
    rep = build_report(d2, today=today)
    return {'납부할세액': rep['세액']['납부할세액'], '근거': rep['근거'], '세액_근거': rep['세액_근거'], '미확인': rep['미확인'],
            '기한내신고_판정': rep['기한내신고_판정'], '신고기한_확정': rep['신고기한_확정'], '조건별_납부세액': rep['조건별_납부세액']}


def _with_legacy_assumption(result: dict, intake: Intake) -> dict:
    if intake.상속개시일 >= RETROACTIVE_APPLIES:
        result['가정'] = [*result.get('가정', ASSUMPTIONS), COMPENSATION_NOT_INCLUDED]
        result['미반영'] = [*result.get('미반영', []), COMPENSATION_NOT_INCLUDED]
        result['근거'] = [*result['근거'], [CIVIL, '제1008조', '']]
    if intake.상속인외_유증액 or any(h.구분 == "수유자" for h in intake.상속인별):
        result["확인"] = [*result["확인"], {"수준": "확인", "제목": "특정유증 가정(세무사 확인 전 기본값)",
                                         "내용": SPECIFIC_LEGACY_ASSUMPTION,
                                         "근거": [SPECIFIC_LEGACY_BASIS]}]
        result["미확인"] = [*result.get("미확인", []), SPECIFIC_LEGACY_ASSUMPTION]
        result["근거"] = [*result["근거"], SPECIFIC_LEGACY_BASIS]
    return result


def _amount_basis(cond, cond2) -> str | None:
    """신고기한이 미확정인 단계만 기한 후 신고(신고세액공제 없음)를 기본 가정으로 했다고 적는다. 확정된 단계는 그 판정대로 계산했다."""
    if not (cond or cond2):
        return None
    pending = "·".join(name for name, c in (("이번 상속(납부할세액)", cond), ("2차 상속(이차_납부할세액)", cond2)) if c)
    confirmed = "·".join(name for name, c in (("이번 상속(납부할세액)", cond), ("2차 상속(이차_납부할세액)", cond2)) if not c)
    return (f"신고기한 미확정 단계: {pending}은 기한 후 신고(신고세액공제 없음)를 기본 가정으로 계산했다. "
            + (f"{confirmed}은 확정된 판정대로 계산했다. " if confirmed else "")
            + "합계는 이 가정들의 합이며 기한 내 신고라면의 금액은 조건별_납부세액·이차_조건별_납부세액·조건별_합계에 있다")


def split_plans(intake: Intake, plans: list[dict] | None = None, today: date | None = None, extra: list[dict] | None = None) -> dict:
    """분할안 비교표. plans가 없으면 기본안, extra는 그 뒤에 덧붙이는 사용자 안(결과에 추가=True). 반환: {분할안:[...], 확인:[...], 가정:[...], 근거:[...], 상속인:[표시...], 분할가능_순재산}."""
    base_rep = build_report(intake, today=today)
    if '오류' in base_rep:
        raise ValueError('입력 오류: ' + '; '.join(base_rep['오류'].get('문제', ['입력 명세를 확인하세요'])))
    validate_user_plans(intake, [*(plans or []), *(extra or [])])
    heirs = heirs_of(intake)
    net = intake.분할가능_순재산
    plan_list = [dict(p, 추가=False) for p in (list(plans or []) or default_plans(intake, base_rep))] + [dict(p, 추가=True) for p in (extra or [])]
    if not heirs or net <= 0 or not plan_list:
        return _with_legacy_assumption({"분할안": [], "확인": [], "가정": ASSUMPTIONS, "근거": BASIS, "상속인": [h["표시"] for h in heirs], "분할가능_순재산": net,
                "오류": "나눌 재산이 없거나 지원하는 상속인 구성이 없어 분할안을 계산할 수 없습니다",
                "미확인": ["분할안 세액 미산출: 나눌 재산과 지원하는 상속인 구성 확인 필요"],
                "안내": "나눌 재산이 없거나 상속인 구성을 몰라 분할안을 만들지 않았다"}, intake)
    # 구분 dict는 같은 구분의 사람을 덮어쓴다. 수유자를 제외한 입력 순서로 대응한다.
    prior_heirs = [h for h in intake.상속인별 if h.구분 != "수유자"]
    legatees = [h for h in intake.상속인별 if h.구분 == "수유자"]
    if intake.상속인별 and (len(prior_heirs) != len(heirs) or any(old.구분 != h["구분"] for old, h in zip(prior_heirs, heirs))):
        raise ValueError("상속인별 명세는 수유자를 제외한 입력 순서가 법정 상속인 순서(" + ", ".join(h["표시"] for h in heirs) + ")와 같아야 합니다")
    if intake.상속인외_유증액 and not legatees:
        raise ValueError("수유자 몫을 고정하려면 상속인별에 수유자의 취득액과 사전증여 명세를 입력해야 합니다")
    prior_heirs = prior_heirs or [None] * len(heirs)
    # 세금 안분 기준(영 제3조①1호 나목) = 과세가액 − 가산 증여재산
    g = intake.사전증여
    alloc_base = base_rep["세액"]["과세가액"] - (g.배우자에게_10년 + g.상속인에게_10년 + g.그외에게_5년)
    # 유류분 기초재산(참고치)
    reserve_base = net + intake.상속인외_유증액 + g.배우자에게_10년 + g.상속인에게_10년 + g.그외에게_5년
    rows: list[dict] = []
    calculation_basis = list(base_rep['근거'])
    unverified = list(base_rep.get('미확인', []))
    for p in plan_list:
        amts = _amounts(intake, heirs, p)
        heir_alloc_base = alloc_base - sum(h.상속재산_취득액 for h in legatees)
        if heir_alloc_base < 0:
            raise ValueError("수유자 취득액 합계가 세금 안분 기준을 초과합니다. 상속인별 취득액 명세를 확인하세요")
        alloc = _split(heir_alloc_base, [Fraction(a) for a in amts]) if heir_alloc_base > 0 and sum(amts) > 0 else [0] * len(amts)
        sp_amt = amts[0] if intake.상속인.배우자 else None
        data = intake.model_dump(mode="json")
        data["배우자_실제상속액"] = sp_amt
        preserve_input = not plans and not p["추가"] and p["이름"] == "지금 입력한 몫" and bool(intake.상속인별)
        if not preserve_input:
            data["상속인별"] = [{**(old.model_dump(mode="json") if old else {"구분": h["구분"]}), "상속재산_취득액": a}
                                for h, old, a in zip(heirs, prior_heirs, alloc)] + [h.model_dump(mode="json") for h in legatees]
        d = Intake.model_validate(data)
        rep = build_report(d, today=today)
        s = rep["세액"]
        per = (rep["계산내역"].get("상속인별") or {})
        per_rows = {x["표시"]: x for x in per.get("상속인", [])} if per and not per.get("안분_보류") else {}
        second_rep = _second_inheritance(intake, sp_amt or 0, today) if intake.상속인.배우자 else None
        second = second_rep['납부할세액'] if second_rep else None
        calculation_basis.extend(rep['근거'])
        unverified.extend(rep.get('미확인', []))
        if second_rep:
            calculation_basis.extend(second_rep['근거'])
            unverified.extend('2차 상속 가정: ' + note for note in second_rep['미확인'])
        heirs_out = []
        for h, old, a in zip(heirs, prior_heirs, amts):
            legal_amt = int(Fraction(net) * h["법정상속분"])
            reserve = int(Fraction(reserve_base) * h["법정상속분"] * h["유류분율"])
            own_gift = old.사전증여_과세가액 if old else 0
            heirs_out.append({"표시": h["표시"], "구분": h["구분"], "받는재산": a, "법정상속분": f"{h['법정상속분'].numerator}/{h['법정상속분'].denominator}",
                              "법정상속분_금액": legal_amt, "법정대비": a - legal_amt, "유류분": reserve, "유류분_미달": (a + own_gift) < reserve,
                              "납부할세액": per_rows.get(h["표시"], {}).get("납부할세액")})
        if intake.상속인별:
            # 입력 취득액은 세금 안분용이다. 분할 가능 재산의 표시액과 구분한다.
            for row, tax_input in zip(heirs_out, [h for h in data["상속인별"] if h["구분"] != "수유자"]):
                row.update({key: tax_input[key] for key in ("상속재산_취득액", "사전증여_과세가액", "사전증여_과세표준", "증여당시_산출세액")})
        for index, legatee in enumerate(legatees):
            label = "수유자" if len(legatees) == 1 else f"수유자-{index + 1}"
            heirs_out.append({**legatee.model_dump(mode="json"), "표시": label, "받는재산": legatee.상속재산_취득액,
                              "법정상속분": None, "법정상속분_금액": None, "법정대비": None,
                              "유류분": None, "유류분_미달": None,
                              "납부할세액": per_rows.get(label, {}).get("납부할세액")})
        # 신고기한을 확정하지 못하면 납부할세액·합계는 기한 후 신고 가정이다. 기한 내 신고였다면의 금액을 조건별로 함께 보존한다.
        cond, cond2 = rep.get('조건별_납부세액'), (second_rep or {}).get('조건별_납부세액')
        cond_total = None
        if cond or cond2:
            second_by = lambda k: (cond2[k] if cond2 else (second or 0))  # noqa: E731
            first_by = lambda k: (cond[k] if cond else s["납부할세액"])  # noqa: E731
            cond_total = {k: first_by(k) + second_by(k) for k in ("기한 내 신고라면", "기한 후 신고라면")}
        rows.append({"이름": p.get("이름") or "직접 만든 안", "추가": bool(p.get("추가")), "배우자_실제상속액": sp_amt, "상속인": heirs_out,
                     "근거": rep['근거'], "세액_근거": rep['세액_근거'], "이차_계산": second_rep,
                     "미확인": rep.get('미확인', []),
                     "기한내신고_판정": rep['기한내신고_판정'], "신고기한_확정": rep['신고기한_확정'], "조건별_납부세액": cond,
                     "이차_조건별_납부세액": cond2, "조건별_합계": cond_total,
                     "금액_기준": _amount_basis(cond, cond2),
                     "납부할세액": s["납부할세액"], "상속공제_합계": s["상속공제_합계"], "배우자상속공제": rep["계산내역"].get("배우자상속공제", 0),
                     "이차_납부할세액": second, "합계": s["납부할세액"] + (second or 0), "안분_보류": per.get("안분_보류") if per else None,
                     "배지": [], "유류분_미달자": [x["표시"] for x in heirs_out if x["유류분_미달"]]})
    # 배지
    ok = [r for r in rows if r["납부할세액"] is not None]
    if ok:
        min1 = min(r["납부할세액"] for r in ok)
        for r in ok:
            if r["납부할세액"] == min1:
                r["배지"].append("이번 세금 최소")
        if any(r["이차_납부할세액"] is not None for r in ok):
            min2 = min(r["합계"] for r in ok)
            for r in ok:
                if r["합계"] == min2:
                    r["배지"].append("두 번 합쳐 최소")
    for r in rows:
        if intake.배우자_실제상속액 is not None and r["배우자_실제상속액"] == intake.배우자_실제상속액:
            r["배지"].append("지금 입력")
        if r["유류분_미달자"]:
            r["배지"].append("유류분 미달 가능")
    # 확인 항목
    checks: list[dict] = []
    for r in rows:
        if r["유류분_미달자"]:
            who = ", ".join(r["유류분_미달자"])
            amt = "; ".join(f"{x['표시']} 유류분 {x['유류분']:,}원 > 받는 재산 {x['받는재산']:,}원" for x in r["상속인"] if x["유류분_미달"])
            checks.append({"수준": "확인", "제목": f"'{r['이름']}': {who}의 유류분에 미달할 수 있다",
                           "내용": f"{amt}. 유류분은 법정상속분의 2분의 1(직계비속·배우자, 직계존속은 3분의 1)이고(민법 제1112조), 상속개시 시 재산에 증여재산을 더하고 채무를 뺀 금액으로 산정한다(민법 제1113조①). 여기 금액은 분할 가능 순재산·상속인 외 유증·세법상 합산 사전증여만 넣은 참고치라 특별수익·기여분이 있으면 달라진다. 본인이 동의한 분할이라도 그 동의로 유류분 청구가 막히는지는 변호사 확인이 필요하고, 미달한 상속인은 나중에 {reserved_share_claim(intake.상속개시일)}.",
                           "조치": "이 안으로 가려면 미달하는 상속인의 동의를 협의서에 남기고 변호사와 상의", "근거": [[CIVIL, "제1112조", ""], [CIVIL, "제1113조", "①"], [CIVIL, "제1115조", "①"]]})
    if len(heirs) >= 2:
        checks.append({"수준": "정보", "제목": "상속세는 상속인이 함께 책임진다",
                       "내용": "상속인·수유자는 각자 받았거나 받을 재산을 기준으로 계산한 상속세를 내지만(법 제3조의2①, 영 제3조①), 한 사람이 내지 못하면 다른 상속인이 각자 받은 재산을 한도로 연대하여 납부할 의무가 있다(법 제3조의2③). 위 표의 '각자 내는 몫'을 협의서에 적어 두면 분담을 둘러싼 다툼을 줄일 수 있다.",
                       "조치": "각자 낼 몫과 납부 방법(연부연납 여부)을 협의서에 적는다", "근거": [[LAW, "제3조의2", "①"], [LAW, "제3조의2", "③"], [DECREE, "제3조", "①"]]})
    if ok and any(r["이차_납부할세액"] is not None for r in ok):
        min1 = min(r["납부할세액"] for r in ok)
        ties = [r for r in ok if r["납부할세액"] == min1]  # 이번 세금이 가장 적은 안(배우자공제 한도에 닿으면 여럿이 같다)
        best2 = min(ok, key=lambda r: r["합계"])
        worst_tie = max(ties, key=lambda r: r["합계"])
        tail = " 배우자가 받은 재산은 배우자가 돌아가실 때 다시 상속세가 붙는다. 10년 안에 다시 상속되면 단기재상속 세액공제(법 제30조①, 공제율은 햇수에 따라 100%~10%, 제30조②)로 일부 줄어들며 위 2차 금액은 그 공제 전이다."
        fmt = lambda r: f"'{r['이름']}'은 이번 {r['납부할세액']:,}원 + 2차 {r['이차_납부할세액'] or 0:,}원 = {r['합계']:,}원"  # noqa: E731
        if best2 not in ties:
            checks.append({"수준": "정보", "제목": f"이번 세금이 가장 적은 '{worst_tie['이름']}'은 두 번 합치면 '{best2['이름']}'보다 많다",
                           "내용": f"{fmt(worst_tie)}, {fmt(best2)}.{tail}", "조치": "배우자 연령·건강·본인 재산을 감안해 두 번 합친 금액으로 비교", "근거": [[LAW, "제30조", "①"], [LAW, "제30조", "②"]]})
        elif len(ties) > 1 and worst_tie["합계"] != best2["합계"]:
            checks.append({"수준": "정보", "제목": f"이번 세금은 같지만 두 번 합치면 '{best2['이름']}'이 '{worst_tie['이름']}'보다 {worst_tie['합계'] - best2['합계']:,}원 적다",
                           "내용": f"배우자공제 한도에 닿으면 배우자가 더 받아도 이번 세금은 줄지 않는다. {fmt(best2)}, {fmt(worst_tie)}.{tail}", "조치": "이번 세금이 같다면 두 번 합친 금액과 가족의 뜻으로 고른다", "근거": [[LAW, "제30조", "①"], [LAW, "제30조", "②"], [LAW, "제19조", "①"]]})
    if any(r["금액_기준"] for r in rows):
        checks.insert(0, {"수준": "확인", "제목": "신고기한 미확정: 납부세액은 기한 후 신고 가정, 기한 내 신고라면은 조건별 금액",
                          "내용": "공휴일 데이터가 없는 기한이라 기한 내·후를 확정하지 못했다. 안별 납부할세액·합계·최소 배지는 기한 후 신고(신고세액공제 없음)로 계산했고, "
                                  "기한 내 신고라면의 안별·2차 금액은 각 안의 '조건별_납부세액'·'이차_조건별_납부세액'·'조건별_합계'에 있다. 접수일과 신고기한을 확인해 알려 달라.",
                          "조치": "접수일(또는 신고 여부)과 그 해 공휴일 기준 신고기한 확인", "근거": [[LAW, "제69조", "①"], [LAW, "제67조", "①"]]})
    return _with_legacy_assumption({"분할안": rows, "확인": checks, "가정": ASSUMPTIONS,
            "기한내신고_판정": base_rep["기한내신고_판정"], "신고기한_확정": base_rep["신고기한_확정"], "조건별_납부세액": base_rep["조건별_납부세액"],
            "근거": [list(b) for b in dict.fromkeys(tuple(b) for b in [*BASIS, *calculation_basis])],
            "미확인": list(dict.fromkeys(unverified)),
            "상속인": [h["표시"] for h in rows[0]["상속인"]], "분할가능_순재산": net,
            "세금안분_기준": alloc_base, "유류분_기초재산": reserve_base}, intake)
