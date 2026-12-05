"""인테이크 입력 스키마. 대화(스킬)가 모은 답을 이 모양으로 넘기면 계산·판정이 돈다.

원칙
- 실명·주민등록번호를 받지 않는다. 금액·인원·날짜만.
- 모르는 값은 None으로 두고 unknown에 이름을 적는다. 보고서는 그 항목을 "확인 필요"로 남긴다.
- 계산 도구 입력(calc.inheritance_tax)으로 바꾸는 규칙은 to_calc_kwargs 한 곳에만 둔다.
"""

from __future__ import annotations

from datetime import date
from fractions import Fraction
from typing import Annotated, Literal

from pydantic import Field, StrictBool, StrictInt, model_validator

from .input_validation import InputModel

ValuationBasis = Literal["시가", "감정가", "공시가격", "모름"]
# 1 또는 2만 받는 정수 칸. Literal[1, 2]는 true·1.0도 1로 받아들이므로 StrictInt 범위로 쓴다
OneOrTwo = Annotated[StrictInt, Field(ge=1, le=2, json_schema_extra={'enum': [1, 2]})]   # JSON 스키마의 enum [1, 2]는 0.3.0과 같게 유지


class RealEstate(InputModel):
    """부동산 한 건. 되묻기(followups)로 채워지는 칸은 None이 '아직 안 물음'이다."""

    종류: Literal["주택", "토지", "상가·건물", "기타"] = "주택"
    가액: StrictInt = Field(ge=0, description="원")
    평가기준: ValuationBasis = "모름"
    임대보증금: StrictInt = Field(0, ge=0)
    담보채무: StrictInt = Field(0, ge=0, description="평가기준일 현재 실제 담보된 채권액(근저당은 채권최고액이 아님)")
    최근_시가: StrictInt | None = Field(None, ge=0, description="상속개시일 전후 6개월 안의 매매가·감정가·유사 매매사례가액(법 제60조②, 영 제49조①). 있으면 가액 대신 이 값으로 평가. 0은 None으로 본다")
    연임대료: StrictInt = Field(0, ge=0, description="1년 임대료(월세 × 12). 시가가 없고 보충적 평가일 때 임대료 환산가액(연임대료 ÷ 12% + 보증금, 법 제61조⑤·규칙 제15조의2)과 비교해 큰 금액으로 평가")
    감정기관수: OneOrTwo | None = Field(None, description="감정가일 때 감정기관 수(2는 둘 이상). 기준시가 10억원 이하만 1곳으로 된다(법 제60조⑤, 영 제49조⑥)")
    감정평가_기간내: StrictBool | None = Field(None, description="감정평가서 작성일(가격산정기준일)이 상속개시일 전후 6개월 안인지(영 제49조①2호)")
    담보채무_금융기관: StrictBool | None = Field(None, description="담보채무가 은행 등 금융회사 채무인지. 금융재산공제의 금융채무 판단용(영 제19조④)")
    담보유형: Literal["저당권", "근저당권", "질권", "양도담보", "담보신탁", "복합담보"] | None = Field(None, description="조건이 다른 여러 채권·서로 다른 담보는 복합담보로 입력하여 평가 확정 보류")
    채권최고액: StrictInt | None = Field(None, ge=0, description="근저당권의 채권최고액. 실제 채권액보다 적으면 이 금액을 사용")
    신용보증기관_보증액: StrictInt | None = Field(None, ge=0, description="영 제63조②의 적격 신용보증기관 보증액. 없음을 확인하면 0")
    공동담보: StrictBool | None = None
    공동담보_전체가액: StrictInt | None = Field(None, gt=0, description="공동담보 전체 재산의 평가기준일 현재 일반 평가액 합계. 이 재산의 일반 평가액 비율로 안분")
    담보채권_임대보증금중복액: StrictInt | None = Field(None, ge=0, description="최고액·보증·공동담보 안분 조정 후 해당 재산에 중복 계산된 동일 임대보증금 채권액. 조정 담보액까지만 중복 제거. 없음을 확인하면 0")

    @model_validator(mode="after")
    def _norm(self):
        if self.최근_시가 == 0:
            self.최근_시가 = None
        if self.담보채권_임대보증금중복액 is not None and self.담보채권_임대보증금중복액 > min(self.담보채무, self.임대보증금):
            raise ValueError("담보채권_임대보증금중복액은 담보채무·임대보증금 각각을 넘을 수 없습니다")
        if self.공동담보 and self.공동담보_전체가액 is not None and self.공동담보_전체가액 < self.일반평가액:
            raise ValueError("공동담보_전체가액은 해당 재산의 일반 평가액 이상이어야 합니다")
        return self

    @property
    def 임대료환산가액(self) -> int:
        """영 제50조⑦: 임대료가 0원인 경우에도 임대보증금을 더한다."""
        return self.연임대료 * 100 // 12 + self.임대보증금

    @property
    def 일반평가액(self) -> int:
        """실제로 상속재산가액에 넣는 금액: 최근 시가가 있으면 그 값(법 제60조①②), 시가 없이 보충적 평가면 임대료 환산가액과 비교해 큰 금액(법 제61조⑤)."""
        if self.최근_시가 is not None:
            return self.최근_시가
        if self.평가기준 in ("공시가격", "모름") and self.임대료환산가액 > self.가액:
            return self.임대료환산가액
        return self.가액

    @property
    def 담보_미확인(self) -> list[str]:
        if not self.담보채무:
            return []
        if self.담보유형 == '복합담보' or (self.공동담보 and self.담보유형 not in (None, '저당권', '근저당권')):
            return ['담보유형']  # 채권별 조정 명세를 이 단일 행 모델로 확정하지 않는다.
        required = ['담보유형', '공동담보', '신용보증기관_보증액']
        if self.담보유형 == '근저당권':
            required.append('채권최고액')
        if self.공동담보:
            required.append('공동담보_전체가액')
        if self.임대보증금:
            required.append('담보채권_임대보증금중복액')
        return [name for name in required if getattr(self, name) is None]

    @property
    def 담보특례가액(self) -> int | None:
        """법 제66조·영 제63조. 복수 채권은 동일 조건의 합계만 입력한다."""
        if self.담보_미확인:
            return None
        if not self.담보채무:
            return self.임대보증금
        debt = self.담보채무
        if self.담보유형 == '근저당권' and self.채권최고액 is not None:
            debt = min(debt, self.채권최고액)
        if self.담보유형 in ('저당권', '근저당권', '질권'):
            debt = max(debt - (self.신용보증기관_보증액 or 0), 0)
        if self.공동담보:
            debt = debt * self.일반평가액 // self.공동담보_전체가액
        return debt + self.임대보증금 - min(debt, self.담보채권_임대보증금중복액 or 0)

    @property
    def 평가액(self) -> int:
        # 특례 정보 부족이면 일반 평가액을 잠정 사용하고 보고서에서 평가 확정을 보류한다.
        return max(self.일반평가액, self.담보특례가액 or 0)

    @property
    def 평가기준_적용(self) -> str:
        if (self.담보특례가액 or 0) > self.일반평가액:
            return "담보특례"
        if self.최근_시가 is not None:
            return "시가"
        if self.평가기준 in ("공시가격", "모름") and self.임대료환산가액 > self.가액:
            return "임대료환산"
        return self.평가기준


PresumedKind = Literal["현금예금유가증권", "부동산", "기타"]


class PresumedItem(InputModel):
    """상속개시 전 처분·인출·채무부담 중 용도가 불분명한 것(법 제15조①). 같은 재산 종류(영 제11조⑤)끼리 1년·2년 묶음으로 합산해
    2억·5억 기준을 보고, 둘 다 해당하면 각각 영 제11조④로 계산한 추정액 중 큰 금액을 쓴다(기획재정부 재산세제과-1554, 2022.12.21)."""

    kind: Literal["처분", "인출", "채무"]
    window: OneOrTwo = Field(description="상속개시 전 1년 이내면 1, 1년 초과 2년 이내면 2. 같은 거래를 양쪽에 넣지 않는다")
    amount: StrictInt = Field(ge=0)
    unexplained: StrictInt = Field(ge=0, description="용도를 입증하지 못한 금액")
    종류: PresumedKind | None = Field(None, description="처분·인출의 재산 종류(영 제11조⑤): 현금예금유가증권 / 부동산 / 기타. 같은 종류는 1년·2년에 걸쳐 합산한다. "
                                                  "채무(kind=채무)는 종류 없이 전부 합산. 비우면 건별로만 판정하고 보고서가 확인 표시")

    @model_validator(mode="after")
    def _check(self):
        if self.unexplained > self.amount:
            raise ValueError("추정상속 unexplained는 amount를 넘을 수 없다")
        if self.kind == "채무" and self.종류 is not None:
            raise ValueError("채무는 재산 종류를 적지 않는다(법 제15조①2호는 종류 구분 없이 합산)")
        return self


class CohabitingHouse(InputModel):
    """동거주택 상속공제 후보(법 제23조의2)."""

    가액: StrictInt = Field(ge=0)
    담보채무: StrictInt = Field(0, ge=0)
    동거10년이상: StrictBool | None = None
    상속인_무주택: StrictBool | None = None
    일세대일주택: StrictBool | None = None
    취득자관계: Literal["직계비속", "대습상속한 직계비속의 배우자", "배우자", "기타"] | None = None
    동거상속인_주택상속: StrictBool | None = None
    계속동거: StrictBool | None = Field(None, description="상속개시일부터 소급해 계속 동거. 제23조의2② 인정 사유는 계속성만 인정하고 부동거 기간은 제외")
    미성년기간_제외확인: StrictBool | None = Field(None, description="동거10년이상 판정에서 미성년 기간과 제23조의2② 부동거 기간을 제외했는지")

    def 요건(self) -> dict[str, bool | None]:
        return {'10년 이상 동거': self.동거10년이상, '10년 이상 1세대 1주택': self.일세대일주택,
                '상속인 무주택(또는 공동 1세대 1주택)': self.상속인_무주택,
                '대상 상속인 관계': None if self.취득자관계 is None else self.취득자관계 in ('직계비속', '대습상속한 직계비속의 배우자'),
                '동거한 상속인이 주택 상속': self.동거상속인_주택상속, '계속 동거': self.계속동거,
                '미성년·부동거 기간 제외': self.미성년기간_제외확인}

    @model_validator(mode="after")
    def _check_debt(self):
        if self.담보채무 > self.가액:
            raise ValueError("동거주택.담보채무는 가액을 넘을 수 없습니다")
        return self


class MinorSkip(InputModel):
    """미성년 손자녀 한 사람(법 제27조 괄호). 40% 판정은 상속·유증액에 본인의 가산 대상 사전증여를 더한 금액이 20억원을 초과하는지로 하고,
    할증 비율의 분자에는 상속·유증액만 쓴다(4차 감수 1부 1·4)."""

    상속유증액: StrictInt = Field(ge=0, description="그 미성년자가 상속·유증으로 받는 상속재산가액(사전증여 제외)")
    사전증여_재산가액: StrictInt | None = Field(None, ge=0, description="그 미성년자가 받아 상속재산에 가산된 증여재산가액(법 제13조①). 없음을 확인하면 0, 모르면 None. 과세표준이 아니라 재산가액")


class Heirs(InputModel):
    외국주소_있음: StrictBool | None = Field(None, description="상속인 중 한 명이라도 외국에 주소가 있는지. 국적·거주자 여부와 별도")
    배우자: StrictBool = True
    자녀수: StrictInt = Field(0, ge=0)
    미성년자녀_나이: list[Annotated[StrictInt, Field(ge=0)]] = Field(default_factory=list, description="만 나이(19세 미만)")
    연로자수: StrictInt = Field(0, ge=0, description="배우자·자녀 외 65세 이상 동거가족")
    장애인_기대여명: list[Annotated[StrictInt, Field(ge=0)]] = Field(default_factory=list, description="장애인별 기대여명 연수")
    직계존속수: StrictInt = Field(0, ge=0, description="자녀가 없을 때 공동상속인이 되는 부모 수")
    세대생략_상속액: StrictInt = Field(0, ge=0, description="자녀가 아닌 직계비속(손자녀 등)이 상속·유증으로 받는 상속재산가액 합계. 사전증여는 넣지 않고, 대습상속분(종전 사망·결격 / 현행 사망·제1004조 결격·제1004조의2 상속권 상실, 민법 제1001조; 상속권 상실은 적용 시기를 부칙으로 확인)은 뺀다(법 제27조)")
    세대생략_미성년: list[MinorSkip] = Field(default_factory=list, description="위 금액 중 미성년 손자녀 각자의 몫. 상속·유증액 + 본인 사전증여가 20억원 초과면 그 몫은 40% 할증(법 제27조)")

    @model_validator(mode="after")
    def _check_skip(self):
        if sum(m.상속유증액 for m in self.세대생략_미성년) > self.세대생략_상속액:
            raise ValueError("세대생략_미성년의 상속유증액 합계는 세대생략_상속액을 넘을 수 없다")
        return self


class PriorGifts(InputModel):
    """상속개시 전 사전증여(법 제13조). 증여세액공제는 '낸 세금'이 아니라 증여 당시 산출세액이다(법 제28조①)."""

    배우자에게_10년: StrictInt = Field(0, ge=0)
    상속인에게_10년: StrictInt = Field(0, ge=0, description="배우자 제외")
    그외에게_5년: StrictInt = Field(0, ge=0)
    수유자에게_5년: StrictInt | None = Field(None, ge=0, description="그외에게_5년 중 상속인이 아닌 수유자(유증·사인증여를 받는 사람)가 받은 금액. 세대생략 할증의 총상속재산가액에 들어간다(법 제27조 괄호). "
                                                   "모르면 None → 할증은 상한으로 두고 확인 표시. 0은 수유자의 사전증여가 없다고 확인된 때만")
    증여당시_산출세액: StrictInt = Field(0, ge=0, description="합산 대상 증여재산에 대한 증여 당시 증여세 산출세액 합계")
    증여_과세표준_합계: StrictInt | None = Field(None, ge=0, description="합산 대상 증여재산의 증여세 과세표준 합계. 공제 한도(법 제28조②) 계산용. 모르면 None")
    증여재산공제_합계: StrictInt = Field(0, ge=0)

    @model_validator(mode="after")
    def _check_legatee(self):
        if self.증여재산공제_합계 > self.배우자에게_10년 + self.상속인에게_10년 + self.그외에게_5년:
            raise ValueError("사전증여.증여재산공제_합계는 사전증여재산가액 합계 이하여야 합니다")
        if self.수유자에게_5년 is not None and self.수유자에게_5년 > self.그외에게_5년:
            raise ValueError("수유자에게_5년은 그외에게_5년을 넘을 수 없다")
        return self


class HeirShare(InputModel):
    """상속인·수유자 한 사람의 몫. 상속인별 과세표준 상당액(영 제3조①1호), 증여세액공제 개인별 한도(법 제28조② 후단, 영 제20조의4),
    각자 납부할 세액(법 제3조의2①) 계산용. 적지 않으면 증여세액공제는 전체 한도만 계산한다."""

    구분: Literal["배우자", "자녀", "직계존속", "기타상속인", "수유자"]
    상속재산_취득액: StrictInt = Field(ge=0, description="그 사람이 받는 상속재산가액에서 떠안는 채무·공과금·장례비를 뺀 금액(영 제3조①1호 다목). 사전증여는 넣지 않는다")
    사전증여_과세가액: StrictInt = Field(0, ge=0, description="그 사람이 받아 상속재산에 가산된 증여재산가액(법 제13조①)")
    사전증여_과세표준: StrictInt = Field(0, ge=0, description="그 증여재산의 증여세 과세표준 합계")
    증여당시_산출세액: StrictInt = Field(0, ge=0, description="그 증여재산의 증여 당시 증여세 산출세액 합계(법 제28조①)")


class Intake(InputModel):
    상속개시일: date
    거주자: StrictBool = True
    피상속인_외국주소: StrictBool | None = Field(None, description="피상속인의 외국 주소 여부. 거주자 판정(국내 주소 또는 183일 이상 거소)과 별도")
    상속인: Heirs = Field(default_factory=Heirs)
    부동산: list[RealEstate] = Field(default_factory=list)
    금융재산: StrictInt = Field(0, ge=0, description="예금·주식·펀드 등 합계")
    금융채무: StrictInt = Field(0, ge=0, description="금융기관 채무. 순금융재산 계산용")
    간주상속재산: StrictInt = Field(0, ge=0, description="보험금·퇴직금·신탁")
    기타재산: StrictInt = Field(0, ge=0)
    비과세_불산입: StrictInt = Field(0, ge=0)
    채무: StrictInt = Field(0, ge=0, description="금융채무 포함 전체 채무")
    공과금: StrictInt = Field(0, ge=0)
    장례비: StrictInt = Field(0, ge=0)
    봉안비: StrictInt = Field(0, ge=0)
    사전증여: PriorGifts = Field(default_factory=PriorGifts)
    추정상속: list[PresumedItem] = Field(default_factory=list)
    배우자_실제상속액: StrictInt | None = Field(None, ge=0, description="미정이면 None → 시나리오 비교")
    동거주택: CohabitingHouse | None = None
    감정평가수수료: StrictInt = Field(0, ge=0)
    간주상속재산_중_금융재산: StrictInt = Field(0, ge=0, description="간주상속재산 중 금융회사등이 취급하는 보험금·공제금 등 금융재산공제 대상 금액(영 제19조①). 순금융재산에 더한다")
    간주상속재산_수령인: Literal["배우자", "자녀", "기타"] | None = Field(None, description="보험금·퇴직금을 실제로 받는 사람. 배우자가 아니면 배우자가 실제 상속받은 금액(제19조①)에 넣지 않는다. 되묻기로 채운다")
    기한내신고_예정: StrictBool = Field(True, description="신고기한 안에 신고할 계획인지. 기한이 이미 지났고 접수일도 없으면 보고서가 기한 후 신고로 처리한다")
    신고접수일: date | None = Field(None, description="이미 상속세 신고를 했으면 접수증의 접수일. 있으면 이 날짜로 기한 내/후를 판정한다(법 제67조①, 제69조①)")
    단기재상속_10년내: StrictBool = Field(False, description="이번 상속재산 중 피상속인이 10년 안에 다른 상속으로 받은 재산이 있는지(법 제30조)")
    상속인별: list[HeirShare] = Field(default_factory=list, description="상속인·수유자별 몫. 적으면 증여세액공제 개인별 한도와 각자 납부할 세액을 안분한다")
    상속인외_유증액: StrictInt = Field(0, ge=0, description="선순위 상속인이 아닌 자(손자녀 등 수유자)에게 유증·사인증여한 재산가액. 공제 적용 한도(법 제24조 1호)와 배우자공제 한도(제19조①)에서 뺀다. "
                                           "영리법인이 받은 유증도 포함하되 그 납세의무는 주주 지분상당액 구조다(제3조의2②)")
    상속포기_후순위_취득액: StrictInt = Field(0, ge=0, description="선순위 상속인의 상속포기로 후순위 상속인이 받은 재산가액. 공제 적용 한도(법 제24조 2호)에서 뺀다")
    unknown: list[str] = Field(default_factory=list, description="사용자가 '모름'이라 답한 항목 이름")

    @model_validator(mode="after")
    def _check(self):
        if self.채무 < self.금융채무:
            raise ValueError("채무는 금융채무를 포함한 전체 금액이어야 합니다")
        return self

    # ---- 파생값 ----
    @property
    def 신고_외국주소(self) -> bool:
        return self.피상속인_외국주소 is True or self.상속인.외국주소_있음 is True

    @property
    def 주소_미확인(self) -> list[str]:
        fields = []
        if self.피상속인_외국주소 is None:
            fields.append('피상속인_외국주소')
        if self.상속인.외국주소_있음 is None:
            fields.append('상속인.외국주소_있음')
        return fields

    def 동거주택_요건(self) -> dict[str, bool | None]:
        if self.동거주택 is None:
            return {}
        reqs = self.동거주택.요건()
        if self.배우자_단독상속():
            reqs['대상 상속인 관계'] = False
        return reqs

    @property
    def 총상속재산(self) -> int:
        """부동산은 평가액(최근 시가 우선, 보충적 평가면 임대료 환산가액과 비교)으로 더한다."""
        return sum(r.평가액 for r in self.부동산) + self.금융재산 + self.기타재산

    @model_validator(mode="after")
    def _check_deemed_financial(self):
        if self.간주상속재산_중_금융재산 > self.간주상속재산:
            raise ValueError("간주상속재산_중_금융재산은 간주상속재산을 넘을 수 없다")
        return self

    @model_validator(mode="after")
    def _check_legatee_gifts(self):
        """수유자 사전증여(법 제27조 괄호의 총상속재산가액용, 4차 감수 3). 수유자는 상속인 외 유증이 있을 때만 존재한다."""
        g = self.사전증여
        if self.상속인외_유증액 == 0:
            if g.수유자에게_5년:
                raise ValueError("상속인외_유증액이 0이면 수유자가 없으므로 사전증여.수유자에게_5년도 0이어야 한다")
            g.수유자에게_5년 = 0
        legatee_rows = [h for h in self.상속인별 if h.구분 == "수유자"]
        if legatee_rows:
            s = sum(h.사전증여_과세가액 for h in legatee_rows)
            if g.수유자에게_5년 is None:
                g.수유자에게_5년 = s
            elif g.수유자에게_5년 != s:
                raise ValueError("사전증여.수유자에게_5년은 상속인별 수유자 행의 사전증여_과세가액 합계와 같아야 한다")
        return self

    @model_validator(mode="after")
    def _check_heir_shares(self):
        hs = self.상속인별
        if not hs:
            return self
        g = self.사전증여
        spouses = [h for h in hs if h.구분 == "배우자"]
        if len(spouses) > 1:
            raise ValueError("상속인별에 배우자는 한 명만 적는다")
        if spouses and not self.상속인.배우자:
            raise ValueError("상속인.배우자가 False인데 상속인별에 배우자가 있다")
        if spouses and self.배우자_실제상속액 is None:
            # 배우자공제의 실제 상속액과 안분 취득액은 명세가 달라(채무·공과금·비과세 vs 장례비 귀속) 다를 수 있다(4차 감수 5). 비어 있을 때만 채운다.
            self.배우자_실제상속액 = spouses[0].상속재산_취득액
        heir_gifts = sum(h.사전증여_과세가액 for h in hs if h.구분 != "수유자")
        if heir_gifts != g.배우자에게_10년 + g.상속인에게_10년:
            raise ValueError("상속인별 사전증여_과세가액 합계(수유자 제외)는 사전증여.배우자에게_10년 + 상속인에게_10년과 같아야 한다")
        if sum(h.사전증여_과세가액 for h in hs if h.구분 == "수유자") > g.그외에게_5년:
            raise ValueError("수유자의 사전증여_과세가액 합계는 사전증여.그외에게_5년을 넘을 수 없다")
        if sum(h.증여당시_산출세액 for h in hs) > g.증여당시_산출세액:
            raise ValueError("상속인별 증여당시_산출세액 합계는 사전증여.증여당시_산출세액을 넘을 수 없다")
        total_gift = g.배우자에게_10년 + g.상속인에게_10년 + g.그외에게_5년
        if total_gift > 0 and g.증여_과세표준_합계 is None:
            raise ValueError("상속인별을 적으면 사전증여.증여_과세표준_합계도 적어야 한다(개인별 한도 계산)")
        if g.증여_과세표준_합계 is not None and sum(h.사전증여_과세표준 for h in hs) > g.증여_과세표준_합계:
            raise ValueError("상속인별 사전증여_과세표준 합계는 사전증여.증여_과세표준_합계를 넘을 수 없다")
        if sum(h.상속재산_취득액 for h in hs) <= 0:
            raise ValueError("상속인별 상속재산_취득액 합계는 0보다 커야 한다")
        if any(h.구분 == "수유자" for h in hs) and self.상속인외_유증액 <= 0:
            raise ValueError("상속인이 아닌 수유자가 있으면 상속인외_유증액(유증·사인증여 재산가액)을 적어야 한다")
        return self

    @property
    def 순금융재산(self) -> int:
        """금융재산공제 기준(법 제22조①): 금융재산 + 간주상속재산 중 보험금 등 금융재산(영 제19조①) − 금융채무."""
        return max(self.금융재산 + self.간주상속재산_중_금융재산 - self.금융채무, 0)

    @property
    def 분할가능_순재산(self) -> int:
        """상속인이 실제로 나눌 수 있는 재산: 상속재산(간주 포함) − 채무 − 공과금 − 상속인 외 유증. 사전증여·추정상속재산은 들어가지 않는다."""
        return max(self.총상속재산 + self.간주상속재산 - self.채무 - self.공과금 - self.상속인외_유증액, 0)

    def 배우자_법정상속분(self) -> Fraction | None:
        """민법 제1009조: 배우자는 직계비속(또는 직계존속)과 공동상속 시 그 상속분의 5할 가산."""
        h = self.상속인
        if not h.배우자:
            return None
        if h.자녀수 > 0:
            return Fraction(3, 3 + 2 * h.자녀수)
        if h.직계존속수 > 0:
            return Fraction(3, 3 + 2 * h.직계존속수)
        return Fraction(1)

    def 배우자_단독상속(self) -> bool:
        h = self.상속인
        return h.배우자 and h.자녀수 == 0 and h.직계존속수 == 0

    def _generation_skip_items(self) -> list[dict] | None:
        """법 제27조 할증 대상: 미성년 손자녀 각자 몫(40% 판정액 = 상속·유증액 + 본인 사전증여) + 나머지(성년) 한 묶음."""
        h = self.상속인
        if h.세대생략_상속액 <= 0:
            return None
        items = [{"amount": m.상속유증액, "minor": True, "threshold_base": m.상속유증액 + (m.사전증여_재산가액 or 0)}
                 for m in h.세대생략_미성년 if m.상속유증액 > 0]
        rest = h.세대생략_상속액 - sum(m.상속유증액 for m in h.세대생략_미성년)
        if rest > 0:
            items.append({"amount": rest, "minor": False})
        return items

    def _heir_shares_for(self, 배우자_실제상속액: int | None) -> list[dict] | None:
        """상속인별 입력을 계산 입력으로. 시나리오 비교로 배우자 몫이 입력과 달라진 행에는 취득액을 비워 넘긴다:
        개인별 증여세액공제는 취득액 없이 정해지지만(4차 감수 2부 9) 각자 납부할 세액은 새 분할안이 있어야 한다."""
        if not self.상속인별:
            return None
        known = 배우자_실제상속액 is None or 배우자_실제상속액 == self.배우자_실제상속액
        return [{"구분": h.구분, "취득액": h.상속재산_취득액 if known else None, "증여과세가액": h.사전증여_과세가액,
                 "증여과세표준": h.사전증여_과세표준, "증여산출세액": h.증여당시_산출세액} for h in self.상속인별]

    def to_calc_kwargs(self, 배우자_실제상속액: int | None = None, 기한내신고: bool | None = None) -> dict:
        """calc.inheritance_tax 입력으로 변환.
        배우자 실제 상속액은 시나리오 비교를 위해, 기한내신고는 보고서가 기준일로 판정한 값을 덮어쓸 수 있다."""
        h = self.상속인
        actual = 배우자_실제상속액 if 배우자_실제상속액 is not None else self.배우자_실제상속액
        on_time = self.기한내신고_예정 if 기한내신고 is None else 기한내신고
        spouse = None
        if h.배우자:
            share = self.배우자_법정상속분()
            spouse = {
                "actual": actual if actual is not None else 0,
                "legal_share": f"{share.numerator}/{share.denominator}",
            }
        cohab = None
        if self.동거주택 is not None and all(v is True for v in self.동거주택_요건().values()):
            cohab = {"value": self.동거주택.가액, "secured_debt": self.동거주택.담보채무}
        minors = [max(19 - a, 0) for a in h.미성년자녀_나이]
        return dict(
            year=self.상속개시일.year,
            estate_value=self.총상속재산,
            deemed_estate=self.간주상속재산,
            # 계산 모듈은 window를 "1년"/"2년" 문자열로 읽는다("1년"이 아니면 모두 2년 기준 5억을 적용)
            presumed_items=[{**p.model_dump(), "window": f"{p.window}년"} for p in self.추정상속] or None,
            nontaxable=self.비과세_불산입,
            public_charges=self.공과금,
            funeral_cost=self.장례비,
            enshrinement_cost=self.봉안비,
            debts=self.채무,
            prior_gifts_heirs=self.사전증여.배우자에게_10년 + self.사전증여.상속인에게_10년,
            prior_gifts_others=self.사전증여.그외에게_5년,
            prior_gift_deductions=self.사전증여.증여재산공제_합계,
            prior_gift_taxable_base=self.사전증여.증여_과세표준_합계,
            bequest_to_non_heirs=self.상속인외_유증액,
            renounced_to_next=self.상속포기_후순위_취득액,
            spouse=spouse,
            sole_spouse_heir=self.배우자_단독상속(),
            children=h.자녀수,
            minors=minors or None,
            seniors=h.연로자수,
            disabled=list(h.장애인_기대여명) or None,
            net_financial_assets=self.순금융재산,
            cohabiting_house=cohab,
            appraisal_fee=self.감정평가수수료,
            generation_skip_items=self._generation_skip_items(),  # 법 제27조 할증은 calc가 계산한다
            heir_shares=self._heir_shares_for(actual),
            prior_gifts_legatees=self.사전증여.수유자에게_5년,  # None이면 귀속 미확인 → 할증 상한·확인 표시
            gift_tax_credit=self.사전증여.증여당시_산출세액,
            # filed=신고 자체(일괄공제 선택권, 법 제21조①), filed_on_time=기한 내 신고(신고세액공제, 법 제69조①)
            filed=True,
            filed_on_time=on_time,
        )
