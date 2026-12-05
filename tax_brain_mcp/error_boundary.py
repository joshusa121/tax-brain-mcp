"""모든 등록 도구의 MCP 오류를 출처·기준일과 함께 반환한다.

도메인 함수는 기존처럼 예외를 발생시킨다. SDK의 함수 인자 검증 오류까지
MCP 경계에서 isError를 유지하며 구조화한 오류 봉투로 만든다. 계산은 하지 않는다.
"""
import csv
from datetime import date
import json
import re

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import CallToolResult, TextContent
from pydantic import ValidationError, model_validator

from .envelope import EvidenceEnvelope, ReferenceDates, envelop as inheritance_envelop
from .inheritance.plans import BASIS as PLAN_BASIS
from .inheritance.schedule import FILING_BASIS
from .gift.evidence import envelop as gift_envelop, rule_citations as gift_citations
from .insurance.evidence import envelop as insurance_envelop
from .payroll.evidence import envelop as payroll_envelop
from .payroll.service import DATA


class ErrorDates(ReferenceDates):
    법령시행본: date | None
    사실기준일설명: str
    법령시행본설명: str


class ErrorEnvelope(EvidenceEnvelope):
    기준일: ErrorDates

    @model_validator(mode='after')
    def flag_dates(self):
        return self


def fact_date(name, arguments):
    argument, field, monthly = ('insurance', '보험월', True) if name.startswith('employee_insurance_') else (
        ('payroll', '지급연월', True) if name == 'payroll_withholding_tax' else
        ('gift', '증여일', False) if name.startswith('gift_case_') else ('intake', '상속개시일', False))
    payload = arguments.get(argument)
    value = payload.get(field) if isinstance(payload, dict) else None
    if value is None:
        return None, f'{argument}.{field} 미입력 또는 입력 객체 형식 오류로 사실기준일을 확인할 수 없음'
    pattern = r'[0-9]{4}-(0[1-9]|1[0-2])' if monthly else r'[0-9]{4}-[0-9]{2}-[0-9]{2}'
    try:
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            raise ValueError
        fact = date.fromisoformat(value + '-01' if monthly else value)
    except ValueError:
        return None, f'{argument}.{field} 날짜 형식·유효성 오류로 사실기준일을 확인할 수 없음'
    return fact, f'{argument}.{field}의 유효한 날짜만 보존; 나머지 입력 검증 실패로 계산·적용 판단 없음'


def error_envelope(name, arguments, error):
    fact, reason = fact_date(name, arguments)
    # Provenance builders only: never run a calculator on substitute inputs.
    if name.startswith('employee_insurance_'):
        month = fact.strftime('%Y-%m') if fact and fact.year in (2026,2027) else '2026-12'
        base = insurance_envelop({}, month, [])
    elif name.startswith('gift_case_'):
        base = gift_envelop({'근거': gift_citations()}, fact=fact, today=date.today())
    elif name == 'payroll_withholding_tax':
        with (DATA/'versions.csv').open(encoding='utf-8',newline='') as stream:
            versions = list(csv.DictReader(stream))
        metadata = next((v for v in versions if fact and fact.year == 2026
                         and v['원천징수 적용 시작일'] <= fact.isoformat()
                         and (not v['원천징수 적용 종료일'] or fact.isoformat() <= v['원천징수 적용 종료일'])), versions[-1])
        base = payroll_envelop({},metadata,fact,[])
    else:
        base = inheritance_envelop({'근거':[*FILING_BASIS,*PLAN_BASIS]},fact=fact,today=date.today())
    cause = error.__cause__ or error
    if isinstance(cause, ValidationError):
        details = [{'위치':'.'.join(map(str,e['loc'])), '설명':e['msg']}
                   for e in cause.errors(include_url=False,include_context=False,include_input=False)]
    elif isinstance(cause, ValueError):
        details = [{'설명':str(cause)}]
    else:
        # Internal failures must not expose stack traces, file paths or input data.
        details = [{'설명':'도구 실행을 완료하지 못했습니다. 도구 이름·입력 형식과 설치 상태를 확인하세요.'}]
    base['결과'] = {'오류':'입력 검증 또는 도구 실행 실패', '도구':name, '계산결과제공':False, '상세':details}
    if name.startswith('gift_case_'):
        # 증여 응답의 기준일 필드는 null이 아니다(사실기준일은 증여일을 모를 때만 null: 공개 봉투 모델도 허용). 법령시행본은 보유 규칙의 조회 시행본을
        # 채우고, 이 입력에 적용되는 시행본이 아니라는 사유를 함께 적는다.
        version = {'법령시행본':base['기준일']['법령시행본'],
                   '법령시행본설명':'입력 오류로 이 입력에 적용되는 시행본을 확정하지 않음; 표시한 날짜는 보유 규칙의 근거 조회 시행본이며 이 입력의 적용 판단이 아님'}
    else:
        version = {'법령시행본':None,
                   '법령시행본설명':'입력 오류로 적용 시행본을 확정하지 않음; 근거의 개별 시행본·원문확인일은 보유 규칙의 출처이며 이 입력의 계산 결과가 아님'}
    base['기준일'] = {**base['기준일'], '사실기준일':fact, **version, '사실기준일설명':reason}
    base['미확인'] = list(dict.fromkeys([reason,'입력 오류로 세액·보험료·기한·적용 규칙 미판정',*base['미확인']]))
    base['안내'] = '입력을 수정한 후 다시 호출하세요. 아래 출처는 도구가 사용하는 규칙의 근거이며 계산·적용 판단을 제공한 것이 아닙니다. ' + base['안내']
    return ErrorEnvelope.model_validate(base).model_dump(mode='json')


class EvidenceFastMCP(FastMCP):
    async def call_tool(self, name, arguments):
        try:
            return await super().call_tool(name, arguments)
        except ToolError as error:
            envelope = error_envelope(name, arguments, error)
            return CallToolResult(isError=True, structuredContent=envelope,
                                  content=[TextContent(type='text',text=json.dumps(envelope,ensure_ascii=False))])
