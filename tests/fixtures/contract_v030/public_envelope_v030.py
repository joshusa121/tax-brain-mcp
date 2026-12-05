"""공개 0.3.0(커밋 7386d842)의 tax_brain_mcp/envelope.py에서 봉투 모델 정의만 그대로 옮겼다. 수정하지 않는다.
EvidenceEnvelope는 extra="forbid"여서 최상위 7개 키 외 추가 키가 있으면 검증에 실패한다."""

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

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
