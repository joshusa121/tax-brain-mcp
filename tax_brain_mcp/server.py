"""상속 사례 검토·근로소득 간이세액표 stdio MCP. 도구는 다섯 개다."""

from mcp.server.fastmcp import FastMCP

from .inheritance.service import deadlines_result, intake_result, plans_result, review_result
from .payroll.service import withholding_result

mcp = FastMCP("tax-brain-mcp", instructions=(
    "상속 사례 사전 점검 서버입니다. inheritance_intake로 입력 스키마와 질문을 확인하고 한 번에 한 가지씩 묻습니다. "
    "모르는 항목은 unknown에 넣고, 모은 입력으로 inheritance_review를 호출합니다. "
    "모든 금액은 추정이며 세무 자문이 아니다. 답에 금액·판단을 쓸 때 근거의 인용문을 그대로 붙인다. "
    "조문 원문·해석례는 korean-tax-mcp 로 확인한다. 기준일·미확인·미반영·적용범위·안내를 생략하지 않습니다."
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


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
