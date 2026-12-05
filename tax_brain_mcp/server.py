"""상속 사례·증여 사례 검토·근로소득 간이세액표·근로자 사회보험 stdio MCP."""

from .error_boundary import EvidenceFastMCP

from .inheritance.service import deadlines_result, intake_result, plans_result, review_result
from .payroll.service import withholding_result
from .insurance.service import estimate_result, rules_result
from .gift.service import deadlines_result as gift_deadlines_result, intake_result as gift_intake_result, review_result as gift_review_result

mcp = EvidenceFastMCP("tax-brain-mcp", instructions=(
    "상속 사례 사전 점검 서버입니다. inheritance_intake로 입력 스키마와 질문을 확인하고 한 번에 한 가지씩 묻습니다. "
    "모르는 항목은 unknown에 넣고, 모은 입력으로 inheritance_review를 호출합니다. "
    "모든 금액은 추정이며 세무 자문이 아니다. 답에 금액·판단을 쓸 때 근거의 인용문을 그대로 붙인다. "
    "조문 원문·해석례는 korean-tax-mcp 로 확인한다. 기준일·미확인·미반영·적용범위·안내를 생략하지 않습니다. "
    "증여 사례는 gift_case_intake로 질문을 받고 gift_case_review로 쟁점 분기·증빙·Upstage 입력 초안을, gift_case_deadlines로 기한을 얻습니다. "
    "증여 도구는 세액을 계산하지 않으며 세액이 필요하면 korean-tax-calc 도구를 외부도구 초안으로 호출합니다."
))


@mcp.tool()
def inheritance_intake(intake: dict | None = None) -> dict:
    """입력 스키마와 지금까지 모은 입력 기준 다음 질문 목록. 입력이 없으면 첫 질문부터 묻습니다.
    한 번에 한 가지씩 묻고 답을 path 칸에 넣습니다. 모르는 항목은 unknown에 남깁니다."""
    return intake_result(intake)


@mcp.tool()
def inheritance_review(intake: dict, today: str | None = None, markdown: bool = True) -> dict:
    """상속세 사전 점검: 단계별 추정 세액·계산내역·쟁점과 근거·미반영·확인필요 입력.
    intake는 입력 스키마 형식, today는 YYYY-MM-DD(기본 오늘). markdown=True면 보고서 본문도 포함합니다."""
    return review_result(intake, today, markdown)


@mcp.tool()
def inheritance_deadlines(intake: dict, today: str | None = None) -> dict:
    """해야 할 일 일정표: 사망신고·상속포기·사전증여 조회·상속세·취득세·안심상속·배우자 분할 기한과 근거.
    세금 기한은 휴일이면 다음 평일. today는 YYYY-MM-DD(기본 오늘)입니다."""
    return deadlines_result(intake, today)


@mcp.tool()
def inheritance_split_plans(intake: dict, plans: list[dict] | None = None, today: str | None = None) -> dict:
    """분할안 비교: 상속인별 재산·법정상속분 대비·유류분 미달 가능성·추정 세금, 배우자 2차 세액(단기재상속 공제 전)과 합계.
    plans를 비우면 기본안을 비교합니다. 항목은 {이름, 배우자_실제상속액} 또는 {이름, 상속인_몫:[법정 상속인 순서대로 금액]}입니다.
    몫 배열에 수유자는 포함하지 않으며 입력 명세의 몫을 고정합니다. 특정유증 가정은 세무사 확인 전 기본값입니다."""
    return plans_result(intake, plans, today)


@mcp.tool()
def payroll_withholding_tax(payroll: dict) -> dict:
    """2026년 정상 월 급여의 간이세액표 소득세·지방소득세와 단계별 값.
    payroll: {월급여액: 비과세 제외 원 정수, 공제대상가족수: 본인 포함,
    자녀수: 8~20세 적격 자녀(기본 0), 징수비율: 80/100/120(기본 100), 지급연월: YYYY-MM}.
    상여·학자금·감면·연말정산은 범위 밖. 지원하지 않는 기간·급여는 추정하지 않습니다."""
    return withholding_result(payroll)


@mcp.tool()
def employee_insurance_rules(insurance: dict) -> dict:
    """보험월·근로자유형·선택보험의 적용 범위, 요율·한도·절사·근거·입력스키마.
    insurance: {보험월: YYYY-MM, 근로자유형: 일반근로자(기본),
    선택보험: [국민연금, 건강보험, 장기요양, 고용보험, 산재보험](생략시 전체)}.
    2026 정상 월만 계산 지원; 2027은 확정/공식발표/미확인 준비 상태만 안내합니다."""
    return rules_result(insurance)


@mcp.tool()
def employee_insurance_estimate(insurance: dict) -> dict:
    """2026 일반 근로자 정상 월 보험별 참고액. 합계·실수령액 확정 없음.
    insurance: {보험월: YYYY-MM, 가입부과: {국민연금/건강보험/장기요양/고용보험/산재보험:
    가입 또는 비가입 또는 부과제외 또는 미확인}, 연금기준소득월액: 원 정수, 연금적용월: YYYY-MM,
    건강보수월액: 원 정수, 건강적용월: YYYY-MM, 고용지급보수: 원 정수,
    고지액: {보험명: 근로자분 원 정수}(선택), 예외: [휴직 등](선택), 지급일: YYYY-MM-DD(선택)}.
    누락된 자격·기준액은 미확인으로 남깁니다. 세금 과세급여와 기준액은 서로 다릅니다.
    고용 끝수·11월 이후 요양 계산기 차이 미확인은 고지액으로 해제하지 않습니다."""
    return estimate_result(insurance)


@mcp.tool()
def gift_case_intake(gift: dict | None = None) -> dict:
    """증여 사례 입력 스키마와 다음에 물어볼 질문. 분기·증빙은 내지 않고 질문만 돌려줍니다.
    gift(전부 선택): {증여일, 수증자:{거주자, 생년월일, 혼인신고일, 자녀출생일[]...}, 증여자:{관계, 세부관계...},
    재산:[{종류, 가액_자료, 명의, 가액}], 거래형태, 대가, 인수채무[], 과거증여[], 반환}. 불명은 생략하거나 "미확인"."""
    return gift_intake_result(gift)


@mcp.tool()
def gift_case_review(gift: dict, today: str | None = None, external_calcs: list[dict] | None = None) -> dict:
    """증여 사례 검토(세액 계산 없음): 쟁점 경로 분기(G01~G13), 합산·공제 그룹, 증빙 목록, 질문, Upstage 입력 초안.
    gift는 gift_case_intake 스키마, 증여일·증여자.관계·재산 필수. 증여일 2016-01-01~2026-12-31만 계산 연결,
    2027 이후는 계산 미지원(Upstage가 2026-12-31까지만 받음)으로 분기·일정만 제공. 저가양수는 분기·증빙 목록만, 계산 안 함.
    external_calcs: [{도구, 도구버전, 호출일, 입력, 결과요약}]은 이번 사례와 대조만 하며 값을 고치지 않습니다."""
    return gift_review_result(gift, today, external_calcs)


@mcp.tool()
def gift_case_deadlines(gift: dict, today: str | None = None) -> dict:
    """증여 기한 일정표: 신고·납부, 반환 기한, 혼인공제 후 미혼인 신고, 약혼해제 반환, 혼인무효 신고와 근거.
    gift.증여일 필수, 휴일이면 다음 평일. today는 YYYY-MM-DD(기본 오늘). 2027 증여도 일정은 제공하되 계산은 미지원입니다."""
    return gift_deadlines_result(gift, today)


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
