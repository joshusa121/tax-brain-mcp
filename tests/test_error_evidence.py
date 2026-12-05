"""실제 MCP의 입력 오류도 isError·출처·기준일 봉투를 함께 보존한다."""
import asyncio
from datetime import date
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import pytest

from tax_brain_mcp.error_boundary import ErrorEnvelope, fact_date
from tax_brain_mcp.server import employee_insurance_rules

TOOLS = ('inheritance_intake','inheritance_review','inheritance_deadlines','inheritance_split_plans',
         'payroll_withholding_tax','employee_insurance_rules','employee_insurance_estimate')


def input_name(tool):
    return 'insurance' if tool.startswith('employee_insurance_') else 'payroll' if tool.startswith('payroll_') else 'intake'


def assert_error(response, fact=None):
    assert response.isError is True
    assert response.structuredContent is not None
    envelope = response.structuredContent
    assert json.loads(response.content[0].text) == envelope
    ErrorEnvelope.model_validate(envelope)
    assert set(envelope) == {'결과','근거','기준일','미확인','미반영','적용범위','안내'}
    assert envelope['결과']['계산결과제공'] is False
    assert envelope['근거'] and all(b['링크'] and b['출처'] for b in envelope['근거'])
    assert envelope['기준일']['사실기준일'] == fact
    assert envelope['기준일']['응답일'] == date.today().isoformat()
    assert envelope['기준일']['법령시행본'] is None
    assert envelope['기준일']['법령시행본설명']
    assert envelope['미확인']
    if fact is None:
        assert '확인할 수 없음' in envelope['기준일']['사실기준일설명']
    else:
        assert '보존' in envelope['기준일']['사실기준일설명']


def test_all_seven_tools_stdio_error_envelopes():
    async def run():
        params = StdioServerParameters(command=sys.executable,args=['-m','tax_brain_mcp.server'],
                                       env={**os.environ,'PYTHONIOENCODING':'utf-8'})
        async with stdio_client(params) as (read,write):
            async with ClientSession(read,write) as session:
                await session.initialize()
                for tool in TOOLS:
                    key = input_name(tool)
                    field = '보험월' if key == 'insurance' else '지급연월' if key == 'payroll' else '상속개시일'
                    # Invalid date, absent date, and SDK-level non-object validation.
                    for payload in ({field:'2026-13'}, {'없는칸':0}, ['not-an-object']):
                        assert_error(await session.call_tool(tool,{key:payload}))
                    # Correct date survives a separate validation failure.
                    value = '2026-07' if key != 'intake' else '2025-10-01'
                    assert_error(await session.call_tool(tool,{key:{field:value,'없는칸':0}}),
                                 '2026-07-01' if key != 'intake' else value)
                    if tool != 'inheritance_intake':
                        assert_error(await session.call_tool(tool,{}))
                for tool in ('inheritance_review','inheritance_deadlines','inheritance_split_plans'):
                    assert_error(await session.call_tool(tool,{'intake':{'상속개시일':'2025-10-01'},'today':'invalid'}),'2025-10-01')
    asyncio.run(run())


@pytest.mark.parametrize('value', ['2026-1','0000-01',None,True,202607,'2026-02-30'])
def test_no_invented_fact_date(value):
    fact,reason = fact_date('employee_insurance_rules',{'insurance':{'보험월':value}})
    assert fact is None and '확인할 수 없음' in reason


def test_nps_link_opens_premium_tab():
    result = employee_insurance_rules({'보험월':'2026-07'})
    basis = next(b for b in result['근거'] if b['법령'] == '국민연금공단 보험료 안내')
    assert basis['링크'].endswith('&tab=tab2')
