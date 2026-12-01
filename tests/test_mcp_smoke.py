import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from tax_brain_mcp.envelope import EvidenceEnvelope

EXPECTED = ['inheritance_deadlines', 'inheritance_intake', 'inheritance_review', 'inheritance_split_plans']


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
    asyncio.run(run())
