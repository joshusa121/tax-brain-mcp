"""v0.1과 같은 입력 오류 경계. 계산 가능 기간은 vendor가 판정한다."""

from datetime import date
import re

from pydantic import Field, StrictInt, field_validator, model_validator

from ..inheritance.input_validation import InputModel


class PayrollInput(InputModel):
    월급여액: StrictInt = Field(ge=0, description="비과세 제외, 보험료·기타공제 차감 전 월급여액(원)")
    공제대상가족수: StrictInt = Field(ge=1, description="본인을 포함한 공제 적격 가족 수")
    자녀수: StrictInt = Field(default=0, ge=0, description="가족 수에 포함된 8세 이상 20세 이하 공제 적격 자녀")
    징수비율: StrictInt = Field(default=100, description="80·100·120 중 하나")
    지급연월: str

    @field_validator("징수비율")
    @classmethod
    def ratio(cls, value):
        if value not in (80, 100, 120):
            raise ValueError("징수비율은 80·100·120 중 하나여야 합니다")
        return value

    @field_validator("지급연월")
    @classmethod
    def month(cls, value):
        if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", value):
            raise ValueError("지급연월을 YYYY-MM 형식으로 입력하세요")
        try:
            date.fromisoformat(value + "-01")
        except ValueError:
            raise ValueError("지급연월을 유효한 YYYY-MM 형식으로 입력하세요") from None
        return value

    @model_validator(mode="after")
    def children(self):
        if self.자녀수 >= self.공제대상가족수:
            raise ValueError("자녀수는 본인을 제외한 공제대상가족수 이하여야 합니다")
        return self
