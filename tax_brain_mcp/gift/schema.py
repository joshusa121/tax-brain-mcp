"""증여 사례 입력 스키마. 불명은 필드 생략 또는 "미확인"이며 0으로 채우지 않는다."""
from datetime import date
from typing import Annotated, Literal

from pydantic import Field, StrictBool, StrictInt, model_validator

from ..inheritance.input_validation import InputModel

Won = Annotated[StrictInt, Field(ge=0)]
Amount = Won | Literal['미확인'] | None
Relation = Literal['배우자', '직계존속', '직계비속', '기타친족', '기타']
PropertyKind = Literal['현금', '예금', '상장주식', '비상장주식', '토지', '건물', '아파트', '기타']
Deal = Literal['무상', '부담부', '저가양수', '고가양도', '양도(배우자등)', '취득자금', '채무상환', '명의신탁', '미확인']
Proof = Literal['있음', '없음', '미확인']
SpecialKind = Literal['신탁이익', '보험금', '합병', '증자', '감자', '현물출자', '전환사채', '특수관계법인거래',
                      '사업기회', '특정법인거래', '기타자본거래']


class Recipient(InputModel):
    거주자: StrictBool | None = None
    생년월일: date | None = None
    혼인신고일: date | None = None
    혼인예정일: date | None = None
    혼인무효판결확정일: date | None = None
    자녀출생일: list[date] = Field(default_factory=list)
    입양신고일: list[date] = Field(default_factory=list)
    혼인출산_사실없음: StrictBool | None = None  # true: 혼인·출산·입양 사실이 없음을 확인함(날짜 미입력과 구별)


class Kin(InputModel):
    구분: Literal['혈족', '인척']
    촌수: Annotated[int, Field(ge=1)]


class Donor(InputModel):
    관계: Relation | None = None
    세부관계: str | None = None
    기타친족: Kin | None = None
    수증자의_부모_생존: StrictBool | None = None
    수증자_부모와의_혼인: Literal['혼인중', '사실혼', '미확인'] | None = None


class Asset(InputModel):
    종류: PropertyKind
    가액_자료: Literal['매매', '감정', '수용', '경매', '공매', '유사매매', '기준시가', '미확인'] = '미확인'
    명의: Literal['수증자', '타인', '미확인'] = '미확인'
    가액: Amount = None
    연간임대료: Amount = None  # 임대 중인 재산의 연간 임대료(평가의 임대료 환산에 필요)


class Consideration(InputModel):
    지급액: Amount = None
    지급증빙: Literal['계좌', '현금', '없음', '미확인'] = '미확인'


class Debt(InputModel):
    종류: Literal['금융기관', '임대보증금', '개인', '국가지자체']
    증빙: Proof = '미확인'
    금액: Amount = None
    채권최고액: Amount = None
    담보: Literal['담보', '무담보', '미확인'] = '미확인'  # 개인·국가지자체 채무가 해당 재산의 담보인지
    재산번호: Annotated[int, Field(ge=1)] | None = None  # 재산 목록의 1부터 시작하는 순번. 재산이 여럿일 때 담보·임대보증금의 소속


class PriorGift(InputModel):
    증여일: date
    증여자: str = Field(min_length=1)
    가액: Amount = None
    신고: Literal['신고', '무신고', '미확인'] = '미확인'
    공제구분: Literal['직계존속', '직계비속', '배우자', '기타친족', '혼인', '출산', '혼인출산', '미확인'] | None = None
    공제액: Amount = None


class Return(InputModel):
    반환일: date | None = None
    사유: str | None = None
    사유발생일: date | None = None
    금전: StrictBool | None = None
    반환전_결정받음: StrictBool | None = None


class FundSource(InputModel):
    취득_또는_상환액: Won
    입증액: Won | None = None


class NomineeFacts(InputModel):
    등기일: date | None = None
    소유권취득일: date | None = None
    명의개서해태: StrictBool | None = None

    @model_validator(mode='after')
    def consistent(self):
        if self.명의개서해태 and self.등기일 is not None:
            raise ValueError('명의개서해태와 명의자 등기일은 함께 입력할 수 없습니다')
        if self.명의개서해태 and self.소유권취득일 is None:
            raise ValueError('명의개서해태에는 소유권취득일이 필요합니다')
        if self.명의개서해태 is not True and self.등기일 is None and self.소유권취득일 is not None:
            raise ValueError('소유권취득일은 명의개서해태일 때만 입력합니다(명의자 명의 등기는 등기일)')
        return self


class Gift(InputModel):
    증여일: date | None = None
    수증자: Recipient = Field(default_factory=Recipient)
    증여자: Donor = Field(default_factory=Donor)
    재산: list[Asset] = Field(default_factory=list)
    거래형태: Deal = '미확인'
    대가: Consideration | None = None
    인수채무: list[Debt] = Field(default_factory=list)
    과거증여: list[PriorGift] | None = None
    반환: Return | None = None
    특수관계: StrictBool | None = None
    시가: Amount = None
    재양도_3년내: StrictBool | None = None
    자금출처: FundSource | None = None
    명의신탁: NomineeFacts | None = None
    특수유형: list[SpecialKind] = Field(default_factory=list)
    신고여부: Literal['기한내신고', '기한후신고·미신고', '미확인'] = '미확인'  # Upstage filed 입력: 기한 내 신고(예정 포함) 여부

    @model_validator(mode='after')
    def checks(self):
        if self.명의신탁 is not None and self.증여일:
            n = self.명의신탁
            if n.등기일 is not None and n.등기일 != self.증여일:
                raise ValueError('명의신탁.등기일은 증여일(의제일)과 같아야 합니다')
            if n.명의개서해태 and n.소유권취득일 and date(n.소유권취득일.year + 2, 1, 1) != self.증여일:
                raise ValueError('명의개서해태의 의제일(소유권취득일이 속하는 해의 다음 해 말일의 다음 날)이 증여일과 달라요')
        for number in (d.재산번호 for d in self.인수채무):
            if number is not None and number > len(self.재산):
                raise ValueError(f'인수채무.재산번호({number})가 재산 개수({len(self.재산)})를 넘습니다')
        if self.증여일 and self.수증자.생년월일 and self.수증자.생년월일 > self.증여일:
            raise ValueError('수증자.생년월일은 증여일 이후일 수 없습니다')
        if self.증여일:
            for prior in self.과거증여 or []:
                if prior.증여일 > self.증여일:
                    raise ValueError(f'과거증여의 증여일({prior.증여일})은 이번 증여일 이후일 수 없습니다')
        return self


class ReviewGift(Gift):
    증여일: date
    재산: list[Asset] = Field(min_length=1)

    @model_validator(mode='after')
    def donor_relation(self):
        if self.증여자.관계 is None:
            raise ValueError('증여자.관계는 필수입니다')
        return self


class ExternalCalc(InputModel):
    도구: str = Field(min_length=1)
    도구버전: str | None = None
    호출일: date | None = None
    입력: dict = Field(default_factory=dict)
    결과요약: dict = Field(default_factory=dict)


class DeadlineGift(Gift):
    """기한 계산은 증여일만 필수이며 사례 전체 입력도 그대로 받는다."""
    증여일: date
