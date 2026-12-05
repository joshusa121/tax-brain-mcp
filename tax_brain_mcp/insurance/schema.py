"""자격을 추정하지 않는 엄격한 입력 경계."""
from datetime import date
import re
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StrictInt, model_validator

from ..inheritance.input_validation import InputModel

INSURANCES = ('국민연금', '건강보험', '장기요양', '고용보험', '산재보험')
Insurance = Literal['국민연금', '건강보험', '장기요양', '고용보험', '산재보험']
Status = Literal['가입', '비가입', '부과제외', '미확인']
Money = Annotated[StrictInt, Field(ge=0)]


def month(value):
    if not re.fullmatch(r'[0-9]{4}-(0[1-9]|1[0-2])', value):
        raise ValueError('보험월·적용월은 YYYY-MM 형식이어야 합니다')
    date.fromisoformat(value + '-01')
    return value


Month = Annotated[str, AfterValidator(month)]


class RulesInput(InputModel):
    보험월: Month
    근로자유형: str = Field(default='일반근로자', min_length=1)
    선택보험: list[Insurance] = Field(default_factory=lambda: list(INSURANCES), min_length=1)


class Enrollment(InputModel):
    국민연금: Status = '미확인'
    건강보험: Status = '미확인'
    장기요양: Status = '미확인'
    고용보험: Status = '미확인'
    산재보험: Status = '미확인'


class EstimateInput(InputModel):
    보험월: Month
    근로자유형: str = Field(default='일반근로자', min_length=1)
    가입부과: Enrollment = Field(default_factory=Enrollment)
    연금기준소득월액: Money | None = None
    연금적용월: Month | None = None
    건강보수월액: Money | None = None
    건강적용월: Month | None = None
    고용지급보수: Money | None = None
    고지액: dict[Insurance, Money] = Field(default_factory=dict, description='보험별 근로자분 고지액, 참고 비교만 수행')
    예외: list[str] = Field(default_factory=list, description='중도입퇴사·휴직·정산·지원·경감·상여·일용 등 해당 사유')
    지급일: date | None = None

    @model_validator(mode='after')
    def consistent(self):
        for name in ('연금적용월', '건강적용월'):
            if (value := getattr(self, name)) and value > self.보험월:
                raise ValueError(f'{name}은 보험월 이후일 수 없습니다')
        if self.가입부과.장기요양 == '가입' and self.가입부과.건강보험 in ('비가입', '부과제외'):
            raise ValueError('장기요양 가입은 건강보험 비가입·부과제외와 함께 계산할 수 없습니다')
        return self
