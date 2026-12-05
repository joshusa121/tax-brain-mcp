"""v0.1/v0.2와 같은 봉투, 개별 법령의 시행본을 보존한다."""
from datetime import date
from functools import lru_cache
import json
from pathlib import Path

from pydantic import model_validator

from ..envelope import Basis, EvidenceEnvelope, ReferenceDates
from .rules import CHECKED, EXCLUDED


class InsuranceEnvelope(EvidenceEnvelope):
    @model_validator(mode='after')
    def flag_dates(self):
        return self


@lru_cache(maxsize=1)
def sources():
    return json.loads(Path(__file__).with_name('sources.json').read_text(encoding='utf-8'))


def extra(law, article, version, url, note, method='2026-12-03 준비조사 공식 원문 확인 기록; 실행 중 재조회 없음'):
    return Basis(종류='안내', 법령=law, 조항=article, 시행본=version, 원문확인일=CHECKED,
                 확인방법=method, 출처='공식 법령·공단·보건복지부', 링크=url, 인용문=note)


def envelop(result, month, unknown):
    lookup = month if month.startswith('2026-') else '2027-01' if month.startswith('2027-') else '2026-12'
    bases = [Basis(**r) for r in sources()['월별'][lookup]]
    late = month >= '2026-07'
    bases.extend([
        extra('국민연금법', '법률 제20903호 부칙 제4조', '2026-01-01',
              'https://law.go.kr/LSW/lsRvsDocInfoR.do?chrClsCd=010202&lsiSeq=270511',
              '법률 제20903호 부칙 제4조: 근로자 부담률 2026년 4.75%, 2027년 5%', 'korean-tax article_addenda(promulgated=20250402) 직접 재조회'),
        extra('국민연금 기준소득월액 하한액과 상한액', '보건복지부고시 제2026-31호' if late else '보건복지부고시 제2025-24호',
              '2026-07-01' if late else '2025-07-01', 'https://www.law.go.kr/행정규칙/국민연금기준소득월액하한액과상한액',
              '고시 발령번호·부칙 직접 조회; 한도 수치와 기간은 국민연금공단 공식 안내로 보완 확인'),
        extra('국민연금공단 보험료 안내', '한도표·기준소득월액 1,060,000원 예제', None,
              'https://nps.or.kr/pnsinfo/ntpsklg/getOHAF0038M0.do?menuId=MN24001113&tab=tab2',
              '2026년 기준소득월액 1,060,000원 → 근로자 50,350원; 2025-07~2026-06 및 2026-07~2027-06 한도'),
        extra('월별 건강보험료액의 상한과 하한에 관한 고시', '보건복지부고시 제2025-222호 제2·3조·부칙', '2026-01-01',
              'https://www.law.go.kr/행정규칙/월별건강보험료액의상한과하한에관한고시',
              '2026년 보수월액보험료 전체 상한 9,183,480원·하한 20,160원', 'korean-tax law_article(as_of=20260101) 제2·3조 및 부칙 직접 재조회'),
        extra('노인장기요양보험법', '법률 제21690호 부칙 제3조', '2026-11-27',
              'https://law.go.kr/LSW/lsRvsDocInfoR.do?lsiSeq=286217',
              '2026-11-27 시행; 반올림 비율은 시행일이 속한 달인 11월 보험료부터 적용', 'korean-tax article_addenda(promulgated=20260526) 직접 재조회'),
        extra('4대사회보험 정보연계센터', '2026 보험료 모의계산', None,
              'https://www.4insure.or.kr/pbiz/ntcn/inscSmlCalcView.do',
              '조사일 2026-12-03 건강보험료 72,070원 → 요양 9,470원 관찰; 11월 법정 산식 9,460원과 차이 미확인'),
    ])
    if month.startswith('2027-'):
        bases.extend([
            extra('보건복지부', '2027 건강보험료율 결정 발표(2026-09-08)', None,
                  'https://www.mohw.go.kr/gallery.es?act=view&bid=0003&list_no=380402&mid=a10607030000', '2027 건강보험료율 7.19% 동결 공식 발표'),
            extra('보건복지부', '2027 장기요양보험료율 결정 발표(2026-10-30)', None,
                  'https://www.mohw.go.kr/gallery.es?act=view&b_list=12&bid=0003&list_no=380579&mid=a10505000000&nPage=1',
                  '2027 장기요양보험료율 0.9994%, 건강보험료 대비 13.90% 결정 발표; 공포 미확인'),
        ])
    versions = {f'{b.법령} {b.조항}': b.시행본.isoformat() if b.시행본 else None for b in bases}
    result = {**result, '법령별시행본': versions,
              '기준일설명': '사실기준일은 보험월 1일. 봉투의 법령시행본은 해당 월 조문 조회본 중 최후 시행일 표지이며 각 근거의 시행본을 대체하지 않음. 부칙·고시는 별도 적용기간을 따름.'}
    if not month.startswith('2026-'):
        unknown = [*unknown, f'근거는 {lookup} 조회·준비 기록이며 요청 보험월 전체의 적용을 인증하지 않음']
    version = max(b.시행본 for b in bases[:len(sources()['월별'][lookup])] if b.시행본)
    return InsuranceEnvelope(결과=result, 근거=bases,
        기준일=ReferenceDates(사실기준일=month + '-01', 법령시행본=version, 원문확인일=CHECKED, 응답일=date.today()),
        미확인=list(dict.fromkeys(unknown)), 미반영=EXCLUDED,
        적용범위='2026년 국내 일반 상용근로자, 월 1회 정상 급여, 보험월=귀속월=지급월, 신고/결정 기준액과 가입·부과 여부를 확인한 경우',
        안내='보험별 근로자 부담 참고액이며 고지·원천공제 확정액이나 세무 자문이 아니다. 미확인·미반영과 보험월별 근거를 함께 확인한다.'
    ).model_dump(mode='json')
