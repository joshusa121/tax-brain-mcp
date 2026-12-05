import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from tax_brain_mcp.envelope import EvidenceEnvelope

EXPECTED = ['employee_insurance_estimate', 'employee_insurance_rules', 'gift_case_deadlines', 'gift_case_intake', 'gift_case_review', 'inheritance_deadlines', 'inheritance_intake', 'inheritance_review', 'inheritance_split_plans', 'payroll_withholding_tax']


def test_stdio_list_and_call():
    async def run():
        params = StdioServerParameters(command=sys.executable, args=['-m', 'tax_brain_mcp.server'], env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                names = sorted(t.name for t in listed.tools)
                print('list_tools:', json.dumps(names))
                assert names == EXPECTED
                result = await session.call_tool('inheritance_intake', {})
                assert not result.isError
                envelope = result.structuredContent
                if envelope is None:
                    envelope = json.loads(result.content[0].text)
                EvidenceEnvelope.model_validate(envelope)
                assert envelope['기준일']['사실기준일'] is None
                from tests.test_envelope import EXAMPLES, example
                intake, today, _ = example(EXAMPLES[3])
                split = await session.call_tool('inheritance_split_plans', {'intake': intake, 'today': today})
                assert not split.isError
                result = split.structuredContent or json.loads(split.content[0].text)
                EvidenceEnvelope.model_validate(result)
                current = next(p for p in result['결과']['분할안'] if p['이름'] == '지금 입력한 몫')
                assert current['납부할세액'] == 371_893_868
                assert len(current['상속인']) == 4
                from tax_brain_mcp.payroll.evidence import PayrollEnvelope
                payroll = {'월급여액':3510000,'공제대상가족수':3,'자녀수':1,'징수비율':80,'지급연월':'2026-11'}
                called = await session.call_tool('payroll_withholding_tax', {'payroll':payroll})
                assert not called.isError
                envelope = called.structuredContent or json.loads(called.content[0].text)
                PayrollEnvelope.model_validate(envelope)
                assert envelope['결과']['소득세'] == 33300
                for patch in ({'없는칸':0},{'월급여액':-1},{'공제대상가족수':0},{'자녀수':3},
                              {'징수비율':90},{'지급연월':'2026-13'}):
                    invalid = await session.call_tool('payroll_withholding_tax', {'payroll':{**payroll,**patch}})
                    assert invalid.isError
                for patch in ({'월급여액':769999},{'지급연월':'2027-01'},{'지급연월':'2025-12'}):
                    unsupported = await session.call_tool('payroll_withholding_tax', {'payroll':{**payroll,**patch}})
                    assert not unsupported.isError
                    envelope = unsupported.structuredContent or json.loads(unsupported.content[0].text)
                    assert envelope['결과']['오류'] and envelope['미확인']
                from tax_brain_mcp.insurance.evidence import InsuranceEnvelope
                for tool in ('employee_insurance_rules', 'employee_insurance_estimate'):
                    called = await session.call_tool(tool, {'insurance':{'보험월':'2026-11'}})
                    assert not called.isError
                    envelope = called.structuredContent or json.loads(called.content[0].text)
                    InsuranceEnvelope.model_validate(envelope)
                    invalid = await session.call_tool(tool, {'insurance':{'보험월':'2026-13'}})
                    assert invalid.isError
                unsupported = await session.call_tool('employee_insurance_estimate', {'insurance':{'보험월':'2027-01'}})
                assert not unsupported.isError
                envelope = unsupported.structuredContent or json.loads(unsupported.content[0].text)
                assert envelope['결과']['오류'] and '준비상태' in envelope['결과']
    asyncio.run(run())
