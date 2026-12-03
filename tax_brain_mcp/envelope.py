"""도구 결과를 출처·기준일과 함께 검증한다. 네트워크 조회는 하지 않는다."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .inheritance.constants import CITATION_VERSIONS, LAW_CHECKED_DATE, LAW_VERSION, PATCH_RECHECKED
from .inheritance.legal_wording import RECHECK_METHOD, rechecked_version
from .inheritance.report import DISCLAIMER, NOT_INCLUDED, SCOPE
from .inheritance.verification import RULINGS

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Basis(BaseModel):
    종류: Literal["조문", "안내", "해석례"]
    법령: Text
    조항: Text
    시행본: date | None
    원문확인일: date | None
    확인방법: Text
    출처: Text
    링크: str | None
    인용문: Text
    회신일: date | None = None
    확인범위: str | None = None


class ReferenceDates(BaseModel):
    사실기준일: date | None
    법령시행본: date
    원문확인일: date
    응답일: date


class EvidenceEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    결과: dict
    근거: list[Basis] = Field(min_length=1)
    기준일: ReferenceDates
    미확인: list[str]
    미반영: list[str]
    적용범위: Text
    안내: Text

    @model_validator(mode="after")
    def flag_dates(self):
        fact = self.기준일.사실기준일
        if fact is None:
            note = "상속개시일 미입력"
        elif fact > self.기준일.법령시행본:
            note = f"법령시행본({self.기준일.법령시행본.isoformat()}) 이후 개정 여부"
        elif fact < self.기준일.법령시행본:
            note = f"상속개시일이 법령시행본({self.기준일.법령시행본.isoformat()})보다 앞섬: 점검 문구와 당시 시행 조문의 차이 미확인"
        else:
            return self
        if note not in self.미확인:
            self.미확인.append(note)
        return self


def collect_citations(value) -> list[tuple[str, str, str]]:
    """원본 결과의 근거 목록만 읽는다. 자유 문장에서 조문을 추측하지 않는다."""
    found = []

    def visit(node):
        if isinstance(node, dict):
            for key, child in node.items():
                if key == "근거" and isinstance(child, (list, tuple)):
                    for item in child:
                        if isinstance(item, (list, tuple)) and len(item) >= 3 and all(isinstance(x, str) for x in item[:3]):
                            found.append(tuple(item[:3]))
                elif isinstance(child, (dict, list, tuple)):
                    visit(child)
        elif isinstance(node, (list, tuple)):
            for child in node:
                visit(child)

    visit(value)
    return list(dict.fromkeys(found))


def make_basis(citation: tuple[str, str, str], fact: date | None = None) -> Basis:
    law, article, paragraph = citation
    if citation in RULINGS:
        ruling_id, scope = RULINGS[citation]
        return Basis(종류='해석례', 법령=law, 조항=article, 시행본=None, 원문확인일='2026-12-03',
                     회신일=paragraph, 확인범위=scope, 확인방법='korean-tax get_tax_ruling 재조회; 실행 중 재확인 없음',
                     출처='국세청 국세법령정보시스템', 링크=f'https://taxlaw.nts.go.kr/qt/USEQTA002P.do?ntstDcmId={ruling_id}',
                     인용문=f'{law} {article} ({paragraph}): {scope}')
    provision = f"{article} {paragraph}".strip()
    guidance = law.endswith("안내")
    # 원본 LAW_CHECKED는 상증법을 명시한다. 다른 법령까지 대조했다고 주장하지 않는다.
    checked = law == "상속세 및 증여세법"
    version, checked_date = CITATION_VERSIONS.get(citation, (LAW_VERSION, LAW_CHECKED_DATE) if checked else (None, None))
    method = ("법제처 원문 대조(사용자 제공 확인 기록, 실행 중 재확인 없음)" if citation in CITATION_VERSIONS else
              "법제처 원문 대조(원본 보고서 기록, 실행 중 재확인 없음)" if checked else "원본 인용 수록; 개별 시행본·원문 확인 미확인")
    if rechecked := rechecked_version(citation, fact):
        version, checked_date, method = rechecked, "2026-12-01", RECHECK_METHOD
    if citation in PATCH_RECHECKED:
        version, checked_date = '2025-10-01', '2026-12-03'
        method = 'korean-tax law_article(as_of=20251001) 원문 재조회; 실행 중 재확인 없음'
    return Basis(
        종류="안내" if guidance else "조문", 법령=law, 조항=provision,
        시행본=version, 원문확인일=checked_date, 확인방법=method,
        출처=law if guidance else "법제처 국가법령정보센터",
        링크=None if guidance else f"https://www.law.go.kr/법령/{law.replace(' ', '')}/{article}",
        인용문=(f"{law} {article}{paragraph} · {version} 시행본 · {checked_date} 원문 확인"
             if checked_date else f"{law} {article}{paragraph} · 개별 시행본·원문 확인 미확인"),
    )


def envelop(result: dict, *, fact: date | None, today: date, unknown=(), estimates=False, citation_dates=None) -> dict:
    bases = [make_basis(c, (citation_dates or {}).get(c, fact)) for c in collect_citations(result)]
    missing = list(unknown)
    missing.extend(result.get("미확인", []))
    missing.extend(result.get("확인필요_입력", []))
    missing.extend(result.get("판단", {}).get("확인필요", []))
    missing.extend(f"{x['제목']}: {x['내용']}" for x in result.get("점검", []) if x.get("수준") in {"주의", "확인"})
    missing.extend(f"{x['제목']}: {x['비고']}" for x in result.get("항목", []) if "확인 필요" in x.get("비고", ""))
    for basis in bases:
        if basis.원문확인일 is None:
            missing.append(f"{basis.법령}: 개별 시행본·원문 확인 미확인")
        if basis.법령 == "민법":
            missing.append("유류분 관련 민법 개정 상태 미확인")
    excluded = list(dict.fromkeys([*(NOT_INCLUDED if estimates else []), *result.get("미반영", [])]))
    if estimates:
        result = {**result, "안내": DISCLAIMER, "미반영": excluded, "적용범위": SCOPE}
    envelope = EvidenceEnvelope(
        결과=result, 근거=bases,
        기준일=ReferenceDates(사실기준일=fact, 법령시행본=LAW_VERSION, 원문확인일=LAW_CHECKED_DATE, 응답일=today),
        미확인=list(dict.fromkeys(missing)), 미반영=excluded,
        적용범위=SCOPE, 안내=DISCLAIMER,
    )
    return envelope.model_dump(mode="json")
