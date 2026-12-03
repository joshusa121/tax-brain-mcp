# 출처: UpstageAI/korean-tax-calc-mcp (MIT) engine/calc_inhgift.py, commit d96bf24, 2026-11-04 포크.
# 이 저장소에서 소유·수정한다. 조문 대조 결과와 수정 내역은 tests/와 docs/에 남긴다. 원 라이선스: LICENSE.upstream
"""상속세·증여세 계산 (2016~2026 상속개시일·증여일 기준) — 손계산·조문 대조. 작성 Mia(윤승미)"""
import math
from datetime import date
from typing import Literal

from . import vocab
from .exact import exact as _x, floor_won as _floor, round_won as _round

M = 1_000_000


def _won(x):
    return int(math.floor(x))


def _parse_legal_share(s):
    """'분자/분모' 또는 0 초과 1 이하 소수 → (분자, 분모)."""
    from fractions import Fraction
    if isinstance(s, str):
        parts = s.split("/")
        if len(parts) != 2:
            raise ValueError("spouse.legal_share는 '3/5' 같은 분수 문자열 또는 0 초과 1 이하 소수")
        num, den = int(parts[0]), int(parts[1])
        if den <= 0 or num <= 0 or num > den:
            raise ValueError("spouse.legal_share는 '3/5' 같은 분수 문자열 또는 0 초과 1 이하 소수")
        return num, den
    # 숫자(소수)
    x = float(s)
    if x <= 0 or x > 1:
        raise ValueError("spouse.legal_share는 '3/5' 같은 분수 문자열 또는 0 초과 1 이하 소수")
    f = Fraction(x).limit_denominator(100)
    return f.numerator, f.denominator


def _rate_table(year):
    """상속세·증여세 공통 세율표(법 제26조 준용)."""
    return [(100 * M, 0.10), (500 * M, 0.20), (1_000 * M, 0.30), (3_000 * M, 0.40), (None, 0.50)]


def _tier(amount, tiers):
    """누진세액 — 세율을 분수로 곱해(10% → 1/10) 부동소수 절사 오차 없이 원 미만 버림."""
    out, prev = _x(0), 0
    for cap, r in tiers:
        if amount > prev:
            if cap is None:
                out += (_x(amount) - prev) * _x(r)
            else:
                out += (min(_x(amount), cap) - prev) * _x(r)
        prev = cap
    return _won(out)


def _calc_tax(amount, year):
    return _tier(amount, _rate_table(year))


def _장례비용(funeral_cost, enshrinement_cost):
    """영 제9조②: clamp(funeral_cost, 500만, 1,000만) + min(enshrinement_cost, 500만)."""
    voc = vocab.rule("상속_장례비용", 2025)  # 연도별 변동 없음
    lower, upper, enshr = voc["하한"], voc["상한"], voc["봉안"]
    return _won(max(lower, min(funeral_cost, upper))) + _won(min(enshrinement_cost, enshr))


def _인적공제(year, children, minors, seniors, disabled, spouse, sole_spouse_heir, filed):
    """기초공제 + 그밖의인적공제 + 일괄공제 선택."""
    voc = vocab.rule("상속세_인적공제", year)
    기초 = voc["기초공제"]  # 2억
    자녀 = voc["자녀공제"]  # 5천만
    미성년 = voc["미성년공제"]  # 1천만
    연로 = voc["연로공제"]  # 5천만
    장애 = voc["장애공제"]  # 1천만
    일괄 = voc["일괄공제"]  # 5억

    연수_끝수 = voc.get("연수_끝수", "올림")

    # 그밖의인적공제 (법 제20조①) — 항목별 내역을 함께 남긴다(보고서 표시용, 2026-11-05 감수 반영)
    내역: list[dict] = []
    other = children * 자녀
    if children:
        내역.append({"항목": "자녀공제", "인원": children, "단위": 자녀, "금액": children * 자녀})
    for m in minors:
        if 연수_끝수 == "버림":
            y = int(m) if m >= 1 else 1  # 1 미만이면 1
        else:
            y = math.ceil(m)
        other += 미성년 * y
        내역.append({"항목": "미성년자공제", "인원": 1, "단위": 미성년, "연수": y, "금액": 미성년 * y})
    other += seniors * 연로
    if seniors:
        내역.append({"항목": "연로자공제", "인원": seniors, "단위": 연로, "금액": seniors * 연로})
    for d in disabled:
        if 연수_끝수 == "버림":
            y = int(d) if d >= 1 else 1
        else:
            y = math.ceil(d)
        other += 장애 * y
        내역.append({"항목": "장애인공제", "인원": 1, "단위": 장애, "연수": y, "금액": 장애 * y})

    인적 = 기초 + other

    # 배우자 단독상속
    if sole_spouse_heir:
        return 인적, False, 인적, 내역  # 일괄공제 적용 안 함

    # 무신고
    if not filed:
        return 일괄, True, 인적, 내역  # 일괄공제 강제

    # 일괄공제 vs 인적공제 중 큰 것
    적용 = max(인적, 일괄)
    return 적용, 적용 == 일괄, 인적, 내역


def _배우자공제(year, estate_value, deemed_estate, nontaxable, public_charges, debts, excluded,
                bequest_to_non_heirs, prior_gifts_heirs, spouse, presumed_total=0):
    """법 제19조①, 영 제17조①. 자산총액에는 법 제15조 추정상속재산을 포함한다(국세청 산식과 동일)."""
    if spouse is None:
        return 0, None

    voc = vocab.rule("배우자상속공제", year)
    최소, 최대 = voc["최소"], voc["최대"]

    A = estate_value + deemed_estate + presumed_total - nontaxable - public_charges - debts - excluded
    num, den = _parse_legal_share(spouse["legal_share"])
    한도 = _won((A - bequest_to_non_heirs + prior_gifts_heirs) * num / den)
    한도 = max(0, 한도)

    actual = spouse["actual"]
    공제 = max(최소, min(actual, 한도, 최대))
    return 공제, 한도


def _금융재산공제(year, net_financial_assets):
    """법 제22조①."""
    voc = vocab.rule("금융재산상속공제", year)
    기준 = voc["전액기준"]  # 2천만
    율 = voc["율"]  # 0.2
    최소 = voc["최소"]  # 2천만
    한도 = voc["한도"]  # 2억
    if net_financial_assets <= 기준:
        return net_financial_assets
    return min(max(_floor(net_financial_assets, 율), 최소), 한도)


def _동거주택공제(year, cohabiting_house):
    """법 제23조의2①."""
    if cohabiting_house is None:
        return 0
    voc = vocab.rule("동거주택상속공제", year)
    율 = voc["율"]
    한도 = voc["한도"]
    차감 = voc.get("담보채무차감", False)
    value = cohabiting_house["value"]
    secured = cohabiting_house.get("secured_debt", 0)
    if 차감:
        base = value - secured
    else:
        base = value
    return min(_floor(base, 율), 한도)


def _감정평가수수료(year, appraisal_fee, share_appraisal_fee, share_appraisal_count):
    """영 제20조의3③."""
    voc = vocab.rule("상증_감정평가수수료", year)
    한도1 = voc["1호"]  # 500만
    한도2 = voc["2호"]  # 1천만
    return _won(min(appraisal_fee, 한도1)) + _won(min(share_appraisal_fee, 한도2 * share_appraisal_count))


def _추정상속재산(year, presumed_items):
    """법 제15조①, 영 제11조①④⑤. 같은 묶음(채무 전체 / 처분·인출은 재산 종류별)끼리 1년 이내 합계와 2년 이내 합계(1년분 포함)를 따로 본다.
    1년 합계 ≥ 2억이면 1년분으로, 2년 합계 ≥ 5억이면 2년분으로 각각 '용도 불명 − min(합계 × 20%, 2억)'을 계산하고,
    둘 다 해당하면 큰 금액을 쓴다(기획재정부 재산세제과-1554, 서면-2021-법규재산-5066). 종류가 없는 처분·인출은 건별 묶음으로 둔다(옛 입력 호환).
    window는 "1년"(1년 이내) / "2년"(1년 초과 2년 이내)."""
    voc = vocab.rule("상속_추정상속재산", year)
    기준1 = voc["1년_기준"]  # 2억
    기준2 = voc["2년_기준"]  # 5억
    율 = voc["율"]  # 0.2
    한도 = voc["한도"]  # 2억

    groups: dict[tuple, list] = {}
    for _pi, item in enumerate(presumed_items):
        for k in ("amount", "unexplained"):
            v = item[k]
            if isinstance(v, bool) or not isinstance(v, int):
                return {"error": "입력 확인 필요 — 계산하지 않음",
                        "문제": [f"presumed_items[{_pi}].{k}: 금액(원)을 넣으세요 — true/false 아님"]}
        if item["kind"] == "채무":
            key = ("채무", "채무")
        elif item.get("종류"):
            key = ("종류", item["종류"])
        else:
            key = ("건별", _pi)
        groups.setdefault(key, []).append(item)

    def _case(items, 기준):
        합계 = sum(it["amount"] for it in items)
        불명 = sum(it["unexplained"] for it in items)
        if 합계 < 기준:
            return {"합계": 합계, "불명": 불명, "요건충족": False, "차감액": 0, "추정액": 0}
        차감 = min(_floor(합계, 율), 한도)
        return {"합계": 합계, "불명": 불명, "요건충족": True, "차감액": 차감, "추정액": max(불명 - 차감, 0)}

    total, details = 0, []
    for (gkind, gname), items in groups.items():
        c1 = _case([it for it in items if it["window"] == "1년"], 기준1)
        c2 = _case(items, 기준2)
        if c1["요건충족"] and c2["요건충족"]:
            적용 = "2년" if c2["추정액"] >= c1["추정액"] else "1년"
        elif c1["요건충족"]:
            적용 = "1년"
        elif c2["요건충족"]:
            적용 = "2년"
        else:
            적용 = None
        chosen = {"1년": c1, "2년": c2}.get(적용) or {"차감액": 0, "추정액": 0}
        label = {"채무": "채무 부담액", "종류": {"현금예금유가증권": "현금·예금·유가증권", "부동산": "부동산", "기타": "기타 재산"}.get(gname, gname)}.get(gkind) \
            or f"{items[0]['kind']} 건별(종류 미입력)"
        d = {"묶음": label, "종류지정": gkind != "건별", "1년": c1, "2년": c2, "적용": 적용, "양쪽충족": c1["요건충족"] and c2["요건충족"],
             "요건충족": 적용 is not None, "차감액": chosen["차감액"], "추정액": chosen["추정액"]}
        if 적용 is None:
            d["사유"] = f"요건 미충족(1년 {c1['합계']:,}원 < 2억, 2년 {c2['합계']:,}원 < 5억)"
        details.append(d)
        total += chosen["추정액"]

    return total, details


def _allocate(total: int, weights: list) -> list[int]:
    """total을 weights 비율로 원 단위 배분. 원 미만은 반올림하고 차액은 가장 큰 몫에 보정해 합계를 정확히 맞춘다.
    (국세청 상속인별 납부세액 계산 명세 사례의 배분 수치와 같은 방식.)"""
    ws = [_x(w) for w in weights]
    s = sum(ws)
    if total == 0 or s == 0:
        return [0] * len(ws)
    out = [_round(total, w, div=s) for w in ws]
    diff = total - sum(out)
    if diff:
        out[max(range(len(out)), key=lambda i: ws[i])] += diff
    return out


def _세대생략할증(산출세액, 과세가액, prior_gifts_non_legatee_others, items):
    """법 제27조·기본통칙 27-0…1. 할증세액 = 산출세액 × (자녀 외 직계비속이 받은 상속·유증 재산가액 ÷ 총상속재산가액) × 30%.
    미성년자는 그 사람의 상속·유증액에 본인의 가산 대상 사전증여를 더한 '상속재산의 가액'(제27조 괄호, 2016.12.20 개정 '이하 이 조에서 같다')이
    20억원을 초과하면 40%이고, 비율의 분자에는 상속·유증액만 쓴다(국세청 서면4팀-1447, 4차 감수 1부 1·3).
    총상속재산가액은 상속세 과세가액 상당액이고, 가산한 증여재산 중 상속인·수유자가 받은 것만 포함하므로(제27조 괄호)
    상속인도 수유자도 아닌 자가 받은 사전증여는 뺀다. 대습상속분은 입력 단계에서 제외한다."""
    기준 = max(과세가액 - prior_gifts_non_legatee_others, 0)
    내역, 합계 = [], 0
    for it in items:
        amt = int(it.get("amount", 0))
        if amt <= 0:
            continue
        판정액 = int(it.get("threshold_base", amt))
        rate = 0.4 if it.get("minor") and 판정액 > 2_000 * M else 0.3
        세액 = _floor(산출세액, min(amt, 기준), rate, div=기준) if 기준 > 0 and 산출세액 > 0 else 0
        내역.append({"금액": amt, "미성년": bool(it.get("minor")), "판정액": 판정액, "할증율": rate, "할증세액": 세액})
        합계 += 세액
    return 합계, 기준, 내역


def _label_heirs(heirs):
    """같은 구분이 둘 이상이면 자녀-1·자녀-2처럼 번호를 붙여 공제 귀속을 추적한다(4차 감수 8)."""
    counts: dict[str, int] = {}
    for h in heirs:
        counts[h["구분"]] = counts.get(h["구분"], 0) + 1
    seen: dict[str, int] = {}
    for h in heirs:
        if counts[h["구분"]] > 1:
            seen[h["구분"]] = seen.get(h["구분"], 0) + 1
            h["표시"] = f"{h['구분']}-{seen[h['구분']]}"
        else:
            h["표시"] = h["구분"]


def _상속인별_안분(산출세액, 할증, 과세표준, 총증여과표, 증여산출_합계, heirs, credit, 취득액_기준=None):
    """영 제3조①1호: 상속인별 과세표준 상당액 = 그 사람의 가산 증여재산 과세표준
       + (상속세 과세표준 − 가산 증여재산 과세표준 전체) × (그 사람의 상속재산 취득액 ÷ 취득액 합계).
    상속인·수유자가 아닌 자의 증여세액공제는 전단 한도(산출세액 × 그 과세표준 ÷ 상속세 과세표준)로 먼저 빼고,
    남은 산출세액(할증 포함)을 과세표준 상당액 비율로 나눈다(법 제3조의2①, 영 제3조①2호:
    분모 = 과세표준 − 상속인도 수유자도 아닌 자에게 한 증여(제13조①2호)의 과세표준).
    각자의 증여세액공제는 배분 산출세액 × 그 사람 증여 과세표준 ÷ 과세표준 상당액을 한도로 한다(법 제28조② 후단, 영 제20조의4).
    공제액은 유형별 한도를 적용한 금액의 합이고 전체를 다른 한도로 다시 자르지 않는다(4차 감수 2).
    취득액이 비어 있거나(배우자 몫이 입력과 다른 시나리오) 합계가 영 제3조①1호 나목과 다르면 안분을 보류하고(4차 감수 5),
    개인별 한도는 배분대상 × 증여 과세표준 ÷ 배분 기준 과세표준으로 구한다(과세표준 상당액이 약분되어 취득액이 필요 없다)."""
    heirs = [dict(h) for h in heirs]
    _label_heirs(heirs)
    상속인_증여과표 = sum(h["증여과세표준"] for h in heirs)
    상속인외_증여과표 = max(총증여과표 - 상속인_증여과표, 0)
    상속인외_증여산출 = max(증여산출_합계 - sum(h["증여산출세액"] for h in heirs), 0)
    간접대상 = max(과세표준 - 총증여과표, 0)
    배분기준 = 상속인_증여과표 + 간접대상  # 영 제3조①2호의 분모
    if credit and 과세표준 > 0:
        상속인외_한도 = _floor(산출세액, 상속인외_증여과표, div=과세표준)
        상속인외_공제 = min(상속인외_증여산출, 상속인외_한도)
    else:
        상속인외_한도, 상속인외_공제 = 0, 0
    배분대상 = max(산출세액 + 할증 - 상속인외_공제, 0)

    취득known = all(h["취득액"] is not None for h in heirs)
    취득합 = sum(h["취득액"] for h in heirs) if 취득known else None
    불일치 = 취득known and 취득액_기준 is not None and 취득합 != 취득액_기준
    보류 = None
    if not 취득known:
        보류 = "배우자 몫이 입력한 분할안과 달라 각자의 취득액을 알 수 없다. 개인별 납부액은 새 분할안을 확인한 뒤 계산한다."
    elif 불일치:
        보류 = (f"상속인별 취득액 합계 {취득합:,}원이 과세가액에서 가산 증여재산을 뺀 금액 {취득액_기준:,}원(영 제3조①1호 나목)과 {abs(취득합 - 취득액_기준):,}원 다르다. "
                "법정 분모를 입력 합계로 바꾸지 않고 안분을 보류한다. 채무·공과금·장례비의 귀속과 비과세재산을 반영해 각자 취득액을 다시 맞춘다.")

    if 보류 is None:
        간접 = _allocate(간접대상, [h["취득액"] for h in heirs]) if 취득합 else [0] * len(heirs)
        for h, g in zip(heirs, 간접):
            h["간접배부"] = g
            h["과세표준상당액"] = h["증여과세표준"] + g
        배분 = _allocate(배분대상, [h["과세표준상당액"] for h in heirs])
        for h, b in zip(heirs, 배분):
            h["배분산출세액"] = b
            h["공제한도"] = _floor(b, h["증여과세표준"], div=h["과세표준상당액"]) if credit and h["과세표준상당액"] > 0 else 0
    else:
        for h in heirs:
            h["간접배부"] = h["과세표준상당액"] = h["배분산출세액"] = None
            h["공제한도"] = _floor(배분대상, h["증여과세표준"], div=배분기준) if credit and 배분기준 > 0 else 0
    합 = 상속인외_공제
    for h in heirs:
        h["증여세액공제"] = min(h["증여산출세액"], h["공제한도"]) if credit else 0
        h["차가감세액"] = (h["배분산출세액"] - h["증여세액공제"]) if 보류 is None else None
        합 += h["증여세액공제"]
    return {"상속인": heirs, "간접배부대상": 간접대상, "취득액합계": 취득합, "취득액합계_기준": 취득액_기준,
            "취득액_불일치": 불일치, "안분_보류": 보류, "배분기준_과세표준": 배분기준,
            "상속인외_증여과세표준": 상속인외_증여과표, "상속인외_증여산출세액": 상속인외_증여산출,
            "상속인외_공제한도": 상속인외_한도, "상속인외_증여세액공제": 상속인외_공제,
            "배분대상_산출세액": 배분대상, "증여세액공제_합계": 합}


def _상속인별_마무리(안분, 신고공제, other_credits):
    """신고세액공제·기타 공제를 차가감세액 비율로 나눠 각자 납부할 세액을 맞춘다(합계 = 전체 납부할세액). 안분 보류면 비운다."""
    heirs = 안분["상속인"]
    if 안분.get("안분_보류"):
        for h in heirs:
            h["신고세액공제"] = h["기타공제"] = h["납부할세액"] = None
        return
    차가감 = [h["차가감세액"] for h in heirs]
    for h, s, o in zip(heirs, _allocate(신고공제, 차가감), _allocate(other_credits, 차가감)):
        h["신고세액공제"] = s
        h["기타공제"] = o
        h["납부할세액"] = max(h["차가감세액"] - s - o, 0)


def 상속세율_산출세액(amount):
    """법 제26조 누진표."""
    return _calc_tax(amount, 2025)


def inheritance_tax(
    year: int,
    estate_value: int,
    deemed_estate: int = 0,
    presumed_items: list = None,
    nontaxable: int = 0,
    excluded: int = 0,
    public_charges: int = 0,
    funeral_cost: int = 0,
    enshrinement_cost: int = 0,
    debts: int = 0,
    prior_gifts_heirs: int = 0,
    prior_gifts_others: int = 0,
    prior_gift_deductions: int = 0,
    bequest_to_non_heirs: int = 0,
    renounced_to_next: int = 0,
    spouse: dict = None,
    sole_spouse_heir: bool = False,
    children: int = 0,
    minors: list = None,
    seniors: int = 0,
    disabled: list = None,
    net_financial_assets: int = 0,
    cohabiting_house: dict = None,
    business_farm_deduction: int = 0,
    appraisal_fee: int = 0,
    share_appraisal_fee: int = 0,
    share_appraisal_count: int = 1,
    generation_skip_surcharge: int = 0,
    generation_skip_items: list = None,
    heir_shares: list = None,
    prior_gifts_legatees: int | None = 0,
    gift_tax_credit: int = 0,
    other_credits: int = 0,
    filed: bool = True,
    filed_on_time: bool = True,
    prior_gift_taxable_base: int = None,
):
    """상속세 과세가액·공제·과세표준·산출세액·납부할세액 계산."""
    if spouse is None and sole_spouse_heir:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["배우자 단독상속인데 spouse 입력 없음"]}

    if spouse is not None:
        try:
            _parse_legal_share(spouse["legal_share"])
        except ValueError as e:
            return {"error": "입력 확인 필요 — 계산하지 않음", "문제": [str(e)]}

    if prior_gift_deductions > prior_gifts_heirs + prior_gifts_others:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["사전증여 공제액이 사전증여재산가액보다 큼"]}

    if cohabiting_house is not None:
        if cohabiting_house.get("secured_debt", 0) > cohabiting_house["value"]:
            return {"error": "입력 확인 필요 — 계산하지 않음",
                    "문제": ["동거주택 담보채무가 주택가액보다 큼"]}

    presumed_items = presumed_items or []
    minors = minors or []
    disabled = disabled or []

    # 1. 추정상속재산
    추정_합계, 추정_내역 = _추정상속재산(year, presumed_items)

    # 2. 상속재산가액 합계
    상속재산가액 = estate_value + deemed_estate + 추정_합계

    # 3. 장례비용
    장례 = _장례비용(funeral_cost, enshrinement_cost)

    # 4. 차감액
    차감 = public_charges + 장례 + debts

    # 5. 과세가액
    과세가액 = max(0, 상속재산가액 - nontaxable - excluded - 차감) + prior_gifts_heirs + prior_gifts_others

    # 6. 인적공제
    인적적용액, 일괄적용, 인적개별합계, 인적내역 = _인적공제(year, children, minors, seniors, disabled, spouse, sole_spouse_heir, filed)

    # 7. 배우자공제
    배우자공제, 배우자한도 = _배우자공제(year, estate_value, deemed_estate, nontaxable,
                                          public_charges, debts, excluded, bequest_to_non_heirs,
                                          prior_gifts_heirs, spouse, 추정_합계)

    # 8. 금융재산공제
    금융공제 = _금융재산공제(year, net_financial_assets)

    # 9. 동거주택공제
    동거주택공제 = _동거주택공제(year, cohabiting_house)

    # 10. 상속공제 한도 전 합계
    공제한도전 = 인적적용액 + 배우자공제 + 금융공제 + 동거주택공제 + business_farm_deduction

    # 11. 공제적용한도
    if 과세가액 > 500 * M:
        제24조3호 = max(0, prior_gifts_heirs + prior_gifts_others - prior_gift_deductions)
    else:
        제24조3호 = 0
    공제적용한도 = max(0, 과세가액 - bequest_to_non_heirs - renounced_to_next - 제24조3호)

    # 12. 상속공제 합계
    상속공제합계 = min(공제한도전, 공제적용한도)

    # 13. 감정평가수수료
    감정수수료 = _감정평가수수료(year, appraisal_fee, share_appraisal_fee, share_appraisal_count)

    # 14. 과세표준
    과세표준 = max(0, 과세가액 - 상속공제합계 - 감정수수료)

    # 15. 과세최저한
    voc = vocab.rule("상증_과세최저한", year)
    최저한 = voc["금액"]  # 50만
    과세최저한 = 과세표준 < 최저한

    if 과세최저한:
        산출세액 = 0
    else:
        산출세액 = _calc_tax(과세표준, year)

    # 15-2. 세대생략 할증(법 제27조): 대상 목록이 있으면 계산, 없으면 넘어온 금액(기본 0).
    #       상속인 외 수증자 증여 중 수유자분(prior_gifts_legatees)이 None이면 귀속 미확인 → 상한(수유자분 0)을 쓰고 범위를 남긴다(4차 감수 3)
    할증범위 = None
    if generation_skip_items:
        if prior_gifts_legatees is None and prior_gifts_others > 0:
            할증, 할증기준, 할증내역 = _세대생략할증(산출세액, 과세가액, prior_gifts_others, generation_skip_items)
            할증_min, _, _ = _세대생략할증(산출세액, 과세가액, 0, generation_skip_items)
            할증범위 = {"최소": 할증_min, "최대": 할증}
        else:
            할증, 할증기준, 할증내역 = _세대생략할증(산출세액, 과세가액, prior_gifts_others - (prior_gifts_legatees or 0), generation_skip_items)
    else:
        할증, 할증기준, 할증내역 = generation_skip_surcharge, None, []

    # 15-3. 증여세액공제(법 제28조): ①단서 과세가액 5억 이하 배제. ② 한도는 수증자 유형별: 상속인·수유자 아닌 자 분은 전단(산출세액 × 그 증여 과세표준 / 상속세 과세표준),
    #       상속인·수유자 분은 후단 개인별 한도(영 제20조의4 → 영 제3조①1호). 상속인별 입력이 있으면 두 금액을 더한 것이 공제액이고 전체 한도를 다시 씌우지 않는다(4차 감수 2).
    #       상속인별 입력이 없으면 전단 산식을 전체에 적용한 상한만 둘 수 있다(참고 상한, R14가 '확인'으로 표시).
    증여세액공제_한도 = None
    상속인별 = None
    if heir_shares:
        상속인별 = _상속인별_안분(산출세액, 할증, 과세표준, prior_gift_taxable_base or 0, gift_tax_credit, heir_shares,
                               credit=bool(gift_tax_credit) and 과세가액 > 500 * M and prior_gift_taxable_base is not None,
                               취득액_기준=과세가액 - prior_gifts_heirs - prior_gifts_others)  # 영 제3조①1호 나목
    if gift_tax_credit and 과세가액 <= 500 * M:
        증여세액공제_한도 = 0
        증여세액공제 = 0
    elif gift_tax_credit and prior_gift_taxable_base is not None and 과세표준 > 0:
        증여세액공제_한도 = _floor(산출세액, prior_gift_taxable_base, div=과세표준)
        증여세액공제 = 상속인별["증여세액공제_합계"] if 상속인별 else min(gift_tax_credit, 증여세액공제_한도)
    else:
        증여세액공제 = gift_tax_credit

    # 16. 신고세액공제(법 제69조①): (산출세액 + 할증 − 증여세액공제 등 차감액) × 3%. 제67조 기한 내 신고만. 기한 후 신고는 일괄공제 선택은 되지만(제21조①) 3% 공제는 없다
    신고율 = vocab.rule_on("상증_신고세액공제율", year * 10000 + 101 if year >= 2016 else 20160101)["율"]
    if filed and filed_on_time:
        신고공제 = _floor(max(0, 산출세액 + 할증 - 증여세액공제 - other_credits), 신고율)
    else:
        신고공제 = 0

    # 17. 납부할세액
    납부할세액 = max(0, 산출세액 + 할증 - 증여세액공제 - other_credits - 신고공제)

    # 17-2. 상속인별 납부할 세액(법 제3조의2①)
    if 상속인별:
        _상속인별_마무리(상속인별, 신고공제, other_credits)

    근거 = [
        ["상속세 및 증여세법", "제13조", "①", "과세가액"],
        ["상속세 및 증여세법", "제14조", "①", "공과금·장례비용·채무 차감"],
        ["상속세 및 증여세법", "제15조", "①", "추정상속재산"],
        next(list(b) for b in vocab.basis("상속세_인적공제") if b[1] == "제18조"),
        ["상속세 및 증여세법", "제20조", "①", "그밖의 인적공제"],
        ["상속세 및 증여세법", "제21조", "①", "일괄공제"],
        ["상속세 및 증여세법", "제19조", "①", "배우자상속공제"],
        ["상속세 및 증여세법", "제22조", "①", "금융재산 상속공제"],
        ["상속세 및 증여세법", "제23조의2", "①", "동거주택 상속공제"],
        ["상속세 및 증여세법", "제24조", "", "공제 적용 한도"],
        ["상속세 및 증여세법", "제25조", "①", "과세표준"],
        ["상속세 및 증여세법", "제26조", "", "세율"],
        ["상속세 및 증여세법", "제69조", "①", "신고세액공제"],
    ]

    if gift_tax_credit:
        근거.append(["상속세 및 증여세법", "제28조", "①", "증여세액공제"])
        근거.append(["상속세 및 증여세법", "제28조", "②", "증여세액공제 한도"])
    if 할증:
        근거.append(["상속세 및 증여세법", "제27조", "", "세대를 건너뛴 상속 할증"])
    if 상속인별:
        근거.append(["상속세 및 증여세법", "제3조의2", "①", "상속인별 납부의무 비율"])
        근거.append(["상속세 및 증여세법 시행령", "제3조", "①", "상속인별 과세표준 상당액"])
        if 증여세액공제:
            근거.append(["상속세 및 증여세법 시행령", "제20조의4", "", "상속인별 증여세액공제 한도"])

    판단 = {
        "과세최저한": 과세최저한,
        "배우자단독상속": sole_spouse_heir,
        "신고여부": filed,
        "기한내신고": bool(filed and filed_on_time),
        "입력값_사용": [],
        "확인필요": [],
    }
    if 일괄적용:
        판단["일괄공제_적용"] = True
    if business_farm_deduction:
        판단["입력값_사용"].append("가업·영농상속공제: 입력값 사용")
    if generation_skip_surcharge and not generation_skip_items:
        판단["입력값_사용"].append("세대생략 할증: 입력값 사용")
    if 상속인별 and 상속인별["취득액_불일치"]:
        판단["확인필요"].append("상속인별 안분 보류: " + 상속인별["안분_보류"])
    건별 = [d for d in 추정_내역 if not d["종류지정"]]
    if len([it for it in presumed_items if it["kind"] != "채무"]) >= 2 and 건별:
        판단["확인필요"].append(f"추정상속 처분·인출 {len(건별)}건에 재산 종류가 없어 건별로만 2억·5억 기준을 판정함. 같은 종류(현금·예금·유가증권 / 부동산 / 기타)는 1년·2년에 걸쳐 합산해야 하므로(영 제11조⑤) 종류를 적으면 다시 계산")
    if 할증범위:
        판단["확인필요"].append(f"세대생략 할증 {할증범위['최소']:,}~{할증범위['최대']:,}원: 상속인 외 수증자 증여 {prior_gifts_others:,}원 중 수유자분이 미확인이라 상한을 적용함. 납부할세액은 그만큼 미확정(법 제27조 괄호)")
    if gift_tax_credit:
        판단["입력값_사용"].append("증여세액공제: 입력값 사용")
    if year == 2016:
        판단["확인필요"].append("2016년 미성년자·장애인 연수: 제20조①2호(버림)와 제20조③(1년 미만 1년) 충돌 — 확인 필요")
    if gift_tax_credit and prior_gift_taxable_base is None and 과세가액 > 500 * M:
        판단["확인필요"].append("증여세액공제 한도(법 제28조②) 미적용: 합산 증여재산의 증여세 과세표준이 없어 입력값 전액을 공제함")
    if 신고율 != 0.03:
        판단["확인필요"].append(f"신고세액공제율 {신고율*100:.0f}%: 2017~2018년 특례 적용 여부 확인")

    계산 = {
        "장례비용": 장례,
        "공과금_장례비용_채무": 차감,
        "기초공제": vocab.rule("상속세_인적공제", year)["기초공제"],
        "그밖의인적공제": 인적개별합계 - vocab.rule("상속세_인적공제", year)["기초공제"],
        "인적공제_개별합계": 인적개별합계,
        "그밖의인적공제_내역": 인적내역,
        "인적공제_적용액": 인적적용액,
        "일괄공제_적용": 일괄적용,
        "배우자상속공제": 배우자공제,
        "배우자공제_한도": 배우자한도,
        "금융재산상속공제": 금융공제,
        "동거주택상속공제": 동거주택공제,
        "가업영농상속공제": business_farm_deduction,
        "상속공제_한도전": 공제한도전,
        "공제적용한도": 공제적용한도,
        "추정상속_내역": 추정_내역,
        "신고세액공제율": 신고율,
        "증여세액공제_입력": gift_tax_credit,
        "증여세액공제_한도": 증여세액공제_한도,
        "세대생략할증_기준가액": 할증기준,
        "세대생략할증_내역": 할증내역,
        "세대생략할증_범위": 할증범위,
        "상속인별": 상속인별,
    }

    결과 = {
        "상속재산가액": 상속재산가액,
        "추정상속재산": 추정_합계,
        "과세가액": 과세가액,
        "상속공제_합계": 상속공제합계,
        "감정평가수수료": 감정수수료,
        "과세표준": 과세표준,
        "산출세액": 산출세액,
        "세대생략할증": 할증,
        "증여세액공제": 증여세액공제,
        "신고세액공제": 신고공제,
        "납부할세액": 납부할세액,
    }

    return {"결과": 결과, "계산": 계산, "판단": 판단, "근거": 근거}


def 증여세_산출세액(amount, year):
    """법 제56조 → 제26조 준용."""
    return _calc_tax(amount, year)


def gift_tax(
    gift_date: str,
    gift_value: int,
    relation: Literal["배우자", "직계존속", "직계비속", "기타친족", "기타"],
    recipient_minor: bool = False,
    prior_gifts_same_donor: int = 0,
    nontaxable: int = 0,
    excluded: int = 0,
    assumed_debt: int = 0,
    prior_deduction_used: int = 0,
    marriage_birth: bool = False,
    marriage_birth_used: int = 0,
    appraisal_fee: int = 0,
    share_appraisal_fee: int = 0,
    share_appraisal_count: int = 1,
    generation_skip: bool = False,
    prior_gift_tax_paid: int = 0,
    other_credits: int = 0,
    filed: bool = True,
    prior_deduction_same_donor: int | None = None,
    prior_tax_base_same_donor: int | None = None,
):
    """증여세 과세가액·증여재산공제·과세표준·산출세액·납부할세액 계산.
    공제 입력 계약(상증법 제47조②·제53조): prior_deduction_used = 10년 안에 '이번에 합산하지 않는' 증여(다른 증여자, 예: 조부모)에서 받은 증여재산공제.
    prior_deduction_same_donor = 합산하는 같은 증여자 사전증여에서 받은 공제 — 합산 과세가액에서 공제를 한 번 다시 계산하므로 빼지 않는다
    (합산하지 않을 때만 사용분으로 뺌). 합산하면서 prior_deduction_used만 들어오면 어느 쪽인지 몰라 계산하지 않는다.
    납부세액공제(제58조): prior_gift_tax_paid = 합산한 사전증여에 대해 납부했거나 납부할 증여세액(그때 증여세산출세액),
    한도(②) = 이번 산출세액 × 가산한 증여재산의 과세표준(prior_tax_base_same_donor, 생략하면 prior_gifts_same_donor − prior_deduction_same_donor)
    ÷ 합친 금액의 과세표준."""
    gift_date_dt = date.fromisoformat(gift_date)
    연도 = gift_date_dt.year
    연도_int = 연도 * 10000 + gift_date_dt.month * 100 + gift_date_dt.day

    # 오류 검사
    if not 2016 <= 연도 <= 2026:
        # 연도표(공제·세율·신고세액공제율, 상증법 제69조②: 2016 10% → 2017 7% → 2018 5% → 2019~ 3%)가 없는 해는 추정 계산하지 않음
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"gift_date={gift_date} — 2016~2026 증여분만 지원(연도표 없는 해는 계산하지 않음)"]}
    if marriage_birth and gift_date < "2024-01-01":
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["혼인·출산 증여재산공제는 2024.1.1 이후 증여분부터(법 제53조의2, 부칙 제19932호 제3조)"]}
    if marriage_birth and relation != "직계존속":
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["혼인·출산 증여재산공제는 직계존속으로부터 받은 증여만"]}
    if assumed_debt > gift_value:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": ["인수채무가 증여재산가액보다 큼"]}

    # 1. 합산 여부
    합산여부 = prior_gifts_same_donor > 0 and (gift_value + prior_gifts_same_donor) >= 10 * M
    if 합산여부 and prior_deduction_used > 0 and prior_deduction_same_donor is None:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"prior_gifts_same_donor {prior_gifts_same_donor:,}원을 합산하는데 prior_deduction_used {prior_deduction_used:,}원도 들어옴 — "
                       "합산하는 같은 증여자 사전증여에서 받은 공제면 prior_deduction_same_donor로 넣고 prior_deduction_used=0(합산 과세가액에서 공제를 한 번만 계산, 다시 빼지 않음), "
                       "합산하지 않는 다른 증여자(예: 조부모) 증여에서 받은 공제면 prior_deduction_same_donor도 함께(없으면 0) 넣으세요"],
                "근거": "상속세 및 증여세법 제47조②·제53조"}
    같은증여자_기공제 = prior_deduction_same_donor or 0
    if prior_gift_tax_paid > 0 and not 합산여부:
        return {"error": "입력 확인 필요 — 계산하지 않음",
                "문제": [f"prior_gift_tax_paid {prior_gift_tax_paid:,}원 — 납부세액공제는 제47조②로 합산(가산)한 같은 증여자 사전증여에 대한 증여세만(제58조①). "
                       "합산할 사전증여(prior_gifts_same_donor)가 없거나 합계 1천만원 미만"],
                "근거": "상속세 및 증여세법 제58조①"}

    # 2. 과세가액
    과세가액 = max(0, gift_value - nontaxable - excluded - assumed_debt)
    if 합산여부:
        과세가액 += prior_gifts_same_donor

    # 3. 증여재산공제
    voc = vocab.rule("증여재산공제", 연도_int)
    if relation == "직계존속" and recipient_minor:
        한도 = voc.get("직계존속_미성년", 0)
    else:
        한도 = voc.get(relation, 0)
    # 합산하는 같은 증여자분의 기공제액은 합산 과세가액에서 공제를 다시 계산하므로 빼지 않음(이중 차감 방지), 합산 안 하면 사용분
    기사용 = prior_deduction_used + (0 if 합산여부 else 같은증여자_기공제)
    증여공제 = min(max(0, 한도 - 기사용), 과세가액)

    # 4. 혼인·출산 공제
    혼인출산공제 = 0
    혼인출산_남은한도 = None
    if marriage_birth and relation == "직계존속":
        voc2 = vocab.rule("혼인출산_증여재산공제", 연도_int)
        혼인출산공제 = min(max(0, voc2["한도"] - marriage_birth_used), 과세가액 - 증여공제)
        혼인출산_남은한도 = voc2["한도"] - marriage_birth_used - 혼인출산공제
        if 혼인출산_남은한도 < 0:
            혼인출산_남은한도 = 0

    # 5. 감정평가수수료
    감정수수료 = _감정평가수수료(연도, appraisal_fee, share_appraisal_fee, share_appraisal_count)

    # 6. 과세표준
    과세표준 = max(0, 과세가액 - 증여공제 - 혼인출산공제 - 감정수수료)

    # 7. 과세최저한
    voc3 = vocab.rule("상증_과세최저한", 연도)
    과세최저한 = 과세표준 < voc3["금액"]
    if 과세최저한:
        산출세액 = 0
    else:
        산출세액 = 증여세_산출세액(과세표준, 연도)

    # 8. 할증세액
    할증율 = 0
    if generation_skip:
        if recipient_minor and (gift_value + (prior_gifts_same_donor if 합산여부 else 0)) > 20 * M:
            할증율 = 0.4
        else:
            할증율 = 0.3
    할증세액 = _floor(산출세액, 할증율) if 할증율 > 0 else 0

    # 8의2. 납부세액공제(제58조) — 한도: 산출세액(제56조) × 가산한 증여재산 과세표준 ÷ 합친 금액의 과세표준(②)
    납부세액공제 = 0
    납부세액공제_한도 = None
    가산분_과세표준 = None
    if prior_gift_tax_paid > 0:
        가산분_과세표준 = (prior_tax_base_same_donor if prior_tax_base_same_donor is not None
                      else max(0, prior_gifts_same_donor - 같은증여자_기공제))
        납부세액공제_한도 = _floor(산출세액, 가산분_과세표준, div=과세표준) if 과세표준 else 0
        납부세액공제 = min(prior_gift_tax_paid, 납부세액공제_한도, 산출세액 + 할증세액)   # 산출세액에서 공제 — 넘는 부분은 없음

    # 9. 신고세액공제
    신고율 = vocab.rule_on("상증_신고세액공제율", 연도_int)["율"]
    if filed:
        신고공제 = _floor(max(0, 산출세액 + 할증세액 - 납부세액공제 - other_credits), 신고율)
    else:
        신고공제 = 0

    # 10. 납부할세액
    납부할세액 = max(0, 산출세액 + 할증세액 - 납부세액공제 - other_credits - 신고공제)

    # 남은 공제한도
    남은한도 = 한도 - 기사용 - 증여공제
    if 남은한도 < 0:
        남은한도 = 0

    voc_relation = vocab.rule("증여재산공제", 연도_int)
    기타친족_범위 = voc_relation.get("기타친족_범위", "")

    판단 = [
        {"항목": "관계", "결론": relation, "근거": "상속세 및 증여세법 제53조"},
        {"항목": "합산여부", "결론": f"{'합산' if 합산여부 else '미합산'}(10년 내 동일 증여자 합계 {'1천만원 이상' if 합산여부 else '1천만원 미만'})", "근거": "상속세 및 증여세법 제47조②"},
    ]
    if relation == "기타":
        판단.append({"항목": "친족 아님", "결론": "기타 — 증여재산공제 없음", "근거": "상속세 및 증여세법 제53조"})
    if not 합산여부:
        판단.append({"항목": "합산미대상", "결론": "10년 내 동일 증여자 증여재산가액 합계 1천만원 미만 — 합산 안 함", "근거": "상속세 및 증여세법 제47조②"})
    if marriage_birth:
        판단.append({"항목": "혼인출산공제", "결론": f"혼인·출산 증여재산공제 {혼인출산공제:,}원 적용", "근거": "상속세 및 증여세법 제53조의2"})
    if generation_skip:
        판단.append({"항목": "할증", "결론": f"세대생략 할증 {할증율*100:.0f}% 적용", "근거": "상속세 및 증여세법 제57조①"})

    근거 = [
        ["상속세 및 증여세법", "제47조", "①②", "과세가액·합산"],
        ["상속세 및 증여세법", "제53조", "", "증여재산공제"],
        ["상속세 및 증여세법", "제53조의2", "①", "혼인·출산 증여재산공제(2024.1.1. 이후)"],
        ["상속세 및 증여세법", "제55조", "①", "과세표준"],
        ["상속세 및 증여세법", "제56조", "", "세율(법 제26조 준용)"],
        ["상속세 및 증여세법", "제57조", "①", "세대생략 할증"],
        ["상속세 및 증여세법", "제69조", "②", "신고세액공제"],
    ]
    if prior_gift_tax_paid > 0:
        근거.insert(-1, ["상속세 및 증여세법", "제58조", "①②", "납부세액공제·한도"])

    결과 = {
        "과세가액": 과세가액,
        "증여재산공제": 증여공제,
        "혼인출산_증여재산공제": 혼인출산공제,
        "감정평가수수료": 감정수수료,
        "과세표준": 과세표준,
        "산출세액": 산출세액,
        "할증세액": 할증세액,
        "기납부세액공제": 납부세액공제,
        "신고세액공제": 신고공제,
        "납부할세액": 납부할세액,
    }

    계산 = {
        "합산_증여재산가액": gift_value + (prior_gifts_same_donor if 합산여부 else 0),
        "인수채무": assumed_debt,
        "할증율": 할증율,
        "신고세액공제율": 신고율,
    }
    if prior_gift_tax_paid > 0:
        계산.update({"납부세액공제_입력": prior_gift_tax_paid, "가산분_과세표준": 가산분_과세표준, "납부세액공제_한도": 납부세액공제_한도})

    판단 = {
        "관계": {"결론": relation, "근거": "상속세 및 증여세법 제53조"},
        "합산여부": 합산여부,
        "증여재산공제_한도": {"결론": f"{한도:,}원", "근거": "상속세 및 증여세법 제53조"},
        "기공제액": {"결론": f"{기사용:,}원" + (f"(합산한 같은 증여자분 기공제 {같은증여자_기공제:,}원은 합산 과세가액에서 공제를 다시 계산하므로 빼지 않음)"
                                              if 합산여부 and 같은증여자_기공제 else ""),
                    "근거": "상속세 및 증여세법 제47조②·제53조(10년 합산)"},
        "남은_공제한도": 남은한도,
        "혼인출산_남은_한도": 혼인출산_남은한도,
        "과세최저한": 과세최저한,
        "기타친족_범위": 기타친족_범위,
    }
    if prior_gift_tax_paid > 0:
        출처 = ("prior_tax_base_same_donor" if prior_tax_base_same_donor is not None else
               f"prior_gifts_same_donor {prior_gifts_same_donor:,} − prior_deduction_same_donor {같은증여자_기공제:,}"
               + ("(같은 증여자분 공제 미입력 — 0으로 봄, 그때 공제를 받았으면 prior_deduction_same_donor 또는 prior_tax_base_same_donor)"
                  if prior_deduction_same_donor is None else ""))
        판단["납부세액공제"] = {
            "결론": f"min(입력 {prior_gift_tax_paid:,}, 한도 {납부세액공제_한도:,}) = {min(prior_gift_tax_paid, 납부세액공제_한도):,}원 — 한도 = 산출세액 {산출세액:,} × 가산분 과세표준 {가산분_과세표준:,}"
                    f"({출처}) ÷ 과세표준 {과세표준:,}" + (" — 한도 적용" if 납부세액공제_한도 < prior_gift_tax_paid else "")
                    + (f", 산출세액에서 공제하므로 {납부세액공제:,}원까지" if 납부세액공제 < min(prior_gift_tax_paid, 납부세액공제_한도) else ""),
            "근거": "상속세 및 증여세법 제58조①(공제)·제58조②(한도 — 산출세액은 제56조, 세대생략 할증 제외)"}

    return {"결과": 결과, "계산": 계산, "판단": 판단, "근거": 근거}
