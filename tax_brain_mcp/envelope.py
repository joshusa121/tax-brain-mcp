"""도구 결과를 출처·기준일과 함께 검증한다. 네트워크 조회는 하지 않는다."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .inheritance.constants import CITATION_VERSIONS, LAW_CHECKED_DATE, LAW_VERSION, PATCH_RECHECKED
from .inheritance.legal_wording import RECHECK_METHOD, rechecked_version
from .inheritance.holiday_data import VERSION_CHECKED, VERSION_DATES, VERSION_METHOD
from .inheritance.holidays import version_on
from .inheritance.report import DISCLAIMER, NOT_INCLUDED, SCOPE
from .inheritance.verification import RULINGS

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Basis(BaseModel):
    종류: Literal["조문", "안내", "해석례", "통칙", "집행기준"]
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
    적용말일: date | None = None   # 기한을 옮긴 법정 말일: 시행본은 이 날짜에 시행 중인 것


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


def _is_iso(value) -> bool:
    try:
        date.fromisoformat(value)
        return isinstance(value, str)
    except (TypeError, ValueError):
        return False


def split_dated(node, found: list):
    """내부에서 기한 날짜를 4번째 값으로 붙인 근거 [법령, 조, 항, 법정말일]을 공개 0.3.0과 같은 [법령, 조, 항]으로 되돌린다.
    기한별 적용 시행본은 같은 객체의 `기한별_근거`([{법령, 조항, 적용말일, 시행본}])와 최상위 `기한별_근거`로 따로 낸다."""
    if isinstance(node, dict):
        out = {}
        for key, child in node.items():
            if key == "근거" and isinstance(child, (list, tuple)) and any(isinstance(i, (list, tuple)) and len(i) >= 4 and _is_iso(i[3]) for i in child):
                plain, dated_rows = [], []
                for item in child:
                    if isinstance(item, (list, tuple)) and len(item) >= 4 and _is_iso(item[3]):
                        triple = list(item[:3])
                        if triple not in plain:
                            plain.append(triple)
                        found.append(tuple(item[:4]))
                        end = date.fromisoformat(item[3])
                        v = version_on(item[0], item[1], end) if (item[0], item[1]) in VERSION_DATES else None
                        row = {"법령": item[0], "조항": f"{item[1]} {item[2]}".strip(), "적용말일": item[3], "시행본": v.isoformat() if v else None}
                        if row not in dated_rows:
                            dated_rows.append(row)
                    else:
                        plain.append(item)
                out[key] = plain
                out["기한별_근거"] = dated_rows
            else:
                out[key] = split_dated(child, found)
        return out
    if isinstance(node, list):
        return [split_dated(x, found) for x in node]
    if isinstance(node, tuple):
        return tuple(split_dated(x, found) for x in node)
    return node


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


def make_basis(citation: tuple, fact: date | None = None) -> Basis:
    # 4번째 값은 기한을 옮긴 법정 말일(ISO). 시행본은 그 날짜에 시행 중인 것으로 표시한다.
    deadline_end = date.fromisoformat(citation[3]) if len(citation) >= 4 else None
    citation = tuple(citation[:3])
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
    if (law, article) in VERSION_DATES and deadline_end is not None:
        # 기한을 옮긴 날짜(법정 말일)에 시행 중인 시행본. 시행본 시행일은 법제처 연혁의 시행일이다. 기한을 모르면 시행본도 주장하지 않는다.
        v = version_on(law, article, deadline_end)
        if v is not None:
            version, checked_date, method = v.isoformat(), date.fromisoformat(VERSION_CHECKED), VERSION_METHOD
        else:
            version, checked_date, method = None, None, "보유한 시행본 이전 날짜: 시행본·원문 확인 미확인"
    if citation in PATCH_RECHECKED:
        version, checked_date = '2025-10-01', '2026-12-03'
        method = 'korean-tax law_article(as_of=20251001) 원문 재조회; 실행 중 재확인 없음'
    return Basis(
        종류="안내" if guidance else "조문", 법령=law, 조항=provision,
        시행본=version, 원문확인일=checked_date, 확인방법=method,
        출처=law if guidance else "법제처 국가법령정보센터",
        링크=None if guidance else f"https://www.law.go.kr/법령/{law.replace(' ', '')}/{article}",
        인용문=(f"{law} {article}{paragraph} · {version} 시행본 · {checked_date} 원문 확인"
             if checked_date else f"{law} {article}{paragraph} · 개별 시행본·원문 확인 미확인")
             + (f" · 법정 말일 {deadline_end.isoformat()} 기준" if deadline_end else ""),
        적용말일=deadline_end,
    )


def envelop(result: dict, *, fact: date | None, today: date, unknown=(), estimates=False, citation_dates=None) -> dict:
    dated_found: list = []
    result = split_dated(result, dated_found)
    bases = [make_basis(c, (citation_dates or {}).get(c, fact)) for c in collect_citations(result)]
    dated_bases = [make_basis(c, fact) for c in dict.fromkeys(dated_found)]
    if dated_bases:
        # 기한별 적용 시행본은 봉투의 최상위가 아니라 결과 안에 둔다(공개 0.3.0 봉투는 최상위 7개 키 외 추가 키를 금지한다).
        result = {**result, "기한별_근거": [b.model_dump(mode="json") for b in dated_bases]}
    missing = list(unknown)
    missing.extend(result.get("미확인", []))
    missing.extend(result.get("확인필요_입력", []))
    missing.extend(result.get("판단", {}).get("확인필요", []))
    missing.extend(f"{x['제목']}: {x['내용']}" for x in result.get("점검", []) if x.get("수준") in {"주의", "확인"})
    missing.extend(f"{x['제목']}: {x['비고']}" for x in result.get("항목", []) if "확인 필요" in x.get("비고", ""))
    dated_laws = {(b.법령, b.조항.split()[0]) for b in dated_bases if b.원문확인일 is not None}
    for basis in bases:
        if basis.원문확인일 is None and (basis.법령, basis.조항.split()[0]) not in dated_laws:   # 기한별 시행본을 확인한 조문은 따로 낸다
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
