"""MCP와 독립적인 입력·출력 조립. 계산은 복사한 원본 모듈에 맡긴다."""

from datetime import date
from pydantic import ValidationError

from ..envelope import envelop
from .followups import followups
from .plans import BASIS as PLAN_BASIS, _with_legacy_assumption, split_plans
from .report import build_report, render_markdown
from .schedule import FILING_BASIS, timeline
from .schema import Intake
from .input_validation import validate
from .plans import validate_user_plans


class PartialIntake(Intake):
    상속개시일: date | None = None


def intake_result(intake: dict | None = None) -> dict:
    obj = validate(PartialIntake, {} if intake is None else intake)
    questions = followups(obj)
    if obj.상속개시일 is None:
        questions.insert(0, {"id": "상속개시일", "질문": "돌아가신 날짜(상속개시일)는 언제인가요?", "종류": "date", "path": "상속개시일",
                             "설명": "상속세 신고기한의 기준이 되는 날짜입니다. YYYY-MM-DD로 적습니다.", "근거": FILING_BASIS[:1]})
    result = {"스키마": Intake.model_json_schema(), "질문": questions,
              "대습상속_입력안내": {"설명": "스키마의 대습상속 사유는 종전·현행을 함께 표시합니다. 상속권 상실은 적용 시기를 부칙으로 확인",
                                  "근거": [("민법", "제1001조", "")]},
              "입력기준": {"상속개시일": obj.상속개시일.isoformat() if obj.상속개시일 else None,
                         "설명": "상속개시일을 기준으로 신고기한을 점검합니다.", "근거": FILING_BASIS[:1]}}
    return envelop(result, fact=obj.상속개시일, today=date.today(), unknown=obj.unknown,
                   citation_dates={("민법", "제1001조", ""): None})  # 스키마의 종전·현행 병기 안내


def review_result(intake: dict, today: str | None, markdown: bool) -> dict:
    obj = validate(Intake, intake)
    day = response_day(today)
    if not obj.거주자:
        return unavailable(obj, day, "비거주자 상속세 계산은 적용범위 밖입니다")
    result = build_report(obj, today=day)
    if "오류" in result:
        raise ValueError("입력 오류: " + "; ".join(result["오류"].get("문제", ["입력 명세를 확인하세요"])))
    if markdown and "오류" not in result:
        result["markdown"] = render_markdown(result)
    return envelop(result, fact=obj.상속개시일, today=day, unknown=obj.unknown, estimates=True)


def deadlines_result(intake: dict, today: str | None) -> dict:
    obj = validate(Intake, intake)
    day = response_day(today)
    return envelop(timeline(obj, today=day), fact=obj.상속개시일, today=day, unknown=obj.unknown)


def plans_result(intake: dict, plans: list[dict] | None, today: str | None) -> dict:
    obj = validate(Intake, intake)
    day = response_day(today)
    validate_user_plans(obj, plans or [])
    if not obj.거주자:
        return unavailable(obj, day, "비거주자 상속세 계산은 적용범위 밖입니다", plans=True)
    try:
        result = split_plans(obj, plans, today=day)
    except ValidationError as exc:
        # 내부 재구성 입력도 schema 검증을 통과해야 한다. 실패를 세액으로 덮지 않는다.
        result = {"분할안": [], "확인": [], "오류": "분할안 생성 중 내부 계산 입력 재구성 실패",
                  "상세": exc.errors(include_url=False, include_context=False), "근거": PLAN_BASIS,
                  "미확인": ["분할안 세액 미산출: 상속인별 취득액·사전증여 입력 명세 확인 필요"]}
        result = _with_legacy_assumption(result, obj)
    return envelop(result, fact=obj.상속개시일, today=day, unknown=obj.unknown, estimates=True)


def response_day(today):
    try:
        return date.fromisoformat(today) if today is not None else date.today()
    except (TypeError, ValueError) as exc:
        raise ValueError('today: 날짜를 YYYY-MM-DD 형식으로 입력하세요') from exc


def unavailable(obj, day, message, plans=False):
    # 계산 근거가 아니라 원본 신고 입력기준/분할 비교의 근거임을 결과에 명시한다.
    result = {'오류': message, '미확인': [message],
              '입력기준': {'설명': '계산을 수행하지 않았습니다. 아래 근거는 신고 입력기준입니다.', '근거': FILING_BASIS[:1]}}
    if plans:
        result.update(분할안=[], 확인=[], 근거=PLAN_BASIS)
        result = _with_legacy_assumption(result, obj)
    return envelop(result, fact=obj.상속개시일, today=day, unknown=obj.unknown, estimates=True)
