"""Install the built wheel in a fresh temporary environment and call real stdio MCP."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


async def smoke(python):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    params = StdioServerParameters(command=str(python), args=['-I','-m','tax_brain_mcp.server'],
                                   env={**os.environ,'PYTHONIOENCODING':'utf-8'})
    with open(os.devnull,'w') as errlog:
        async with stdio_client(params,errlog=errlog) as (read,write):
            async with ClientSession(read,write) as session:
                await session.initialize()
                names = sorted(t.name for t in (await session.list_tools()).tools)
                assert len(names) == 7
                rules = await session.call_tool('employee_insurance_rules',{'insurance':{'보험월':'2026-07'}})
                assert not rules.isError
                estimate = await session.call_tool('employee_insurance_estimate',{'insurance':{
                    '보험월':'2026-01','가입부과':{'국민연금':'가입'},
                    '연금기준소득월액':1060000,'연금적용월':'2026-01'}})
                assert not estimate.isError
                envelope = estimate.structuredContent or json.loads(estimate.content[0].text)
                assert envelope['결과']['보험별']['국민연금']['참고액'] == 50350
                return {'버전':'0.3.1','환경':'새 임시 venv, wheel 설치, python -I (작업 트리 import 차단)',
                        '도구목록':names,'규칙호출':'통과','공식연금예제':50350,'판정':'통과'}


def run():
    wheel = ROOT/'dist/tax_brain_mcp-0.3.1-py3-none-any.whl'
    with tempfile.TemporaryDirectory(prefix='insurance-install-') as temp:
        venv = Path(temp)/'venv'
        python = venv/('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        for command in (['uv','venv',str(venv),'--python',sys.executable],
                        ['uv','pip','install','--python',str(python),str(wheel)]):
            result = subprocess.run(command,capture_output=True)
            if result.returncode:
                raise RuntimeError('Isolated installation failed; local command output withheld')
        report = asyncio.run(smoke(python))
    (ROOT/'docs/verify/v0.3-install.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))


if __name__ == '__main__':
    run()
