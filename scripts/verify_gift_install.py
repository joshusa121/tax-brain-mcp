"""wheel을 새 임시 환경에 설치(python -I, 작업 트리 import 차단)하고 실제 stdio MCP로 증여 도구 3개를 호출한다."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = '0.4.0'
GIFT = {'증여일': '2026-12-05', '증여자': {'관계': '직계존속', '세부관계': '부'}, '재산': [{'종류': '현금', '가액': 50000000}],
        '거래형태': '무상', '과거증여': []}


async def smoke(python):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    params = StdioServerParameters(command=str(python), args=['-I', '-m', 'tax_brain_mcp.server'],
                                   env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
    with open(os.devnull, 'w') as errlog:
        async with stdio_client(params, errlog=errlog) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                names = sorted(t.name for t in (await session.list_tools()).tools)
                assert len(names) == 10 and {'gift_case_intake', 'gift_case_review', 'gift_case_deadlines'} <= set(names)
                intake = await session.call_tool('gift_case_intake', {'gift': {'증여일': '2026-12-05'}})
                review = await session.call_tool('gift_case_review', {'gift': GIFT, 'today': '2026-12-05'})
                deadlines = await session.call_tool('gift_case_deadlines', {'gift': {'증여일': '2026-02-10'}, 'today': '2026-12-05'})
                invalid = await session.call_tool('gift_case_review', {'gift': {'증여일': '2026-02-30'}})
                assert not (intake.isError or review.isError or deadlines.isError) and invalid.isError
                r = review.structuredContent or json.loads(review.content[0].text)
                d = deadlines.structuredContent or json.loads(deadlines.content[0].text)
                assert len(r['근거']) > 10 and r['기준일']['원문확인일'] == '2026-12-05'
                assert next(x for x in d['결과']['일정'] if x['id'] == 'D1')['날짜'] == '2026-06-01'
                return {'버전': VERSION, '환경': '새 임시 venv, wheel 설치, python -I (작업 트리 import 차단)', '도구목록': names,
                        '증여_호출': '통과', '근거_수': len(r['근거']), '오류_봉투': '통과', '판정': '통과'}


def run():
    subprocess.run(['uv', 'build', '--wheel'], cwd=ROOT, capture_output=True, check=True)
    wheel = ROOT / f'dist/tax_brain_mcp-{VERSION}-py3-none-any.whl'
    with tempfile.TemporaryDirectory(prefix='gift-install-') as temp:
        venv = Path(temp) / 'venv'
        python = venv / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
        for command in (['uv', 'venv', str(venv), '--python', sys.executable],
                        ['uv', 'pip', 'install', '--python', str(python), str(wheel)]):
            if subprocess.run(command, capture_output=True).returncode:
                raise RuntimeError('Isolated installation failed; local command output withheld')
        report = asyncio.run(smoke(python))
    (ROOT / 'docs/verify/v0.4-install.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    run()
