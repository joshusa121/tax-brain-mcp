"""실행 전 비공개 원시 클라이언트 기록이 필요하며 --input-dir로 해당 폴더를 지정한다.

Rebuild the dated 32-row verdict from recorded RPC responses, never model prose."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.verify_clients import TOOL_NAMES, example, extract_response, judge
from scripts.redact_evidence import Redactor
REDACTOR = Redactor()

from tax_brain_mcp import server

OUT = None  # Explicit private artifact directory; never bundled in the public export.

def read(path):
    return json.loads(path.read_text(encoding='utf-8'))

def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    OUT = parser.parse_args().input_dir
    rows, diagnostics = [], []
    passed=Counter()
    models=Counter()
    for client in ['claude','codex']:
      for p in sorted((ROOT/'docs/examples').glob('*.입력.json')):
        intake,today,payable=example(p)
        for tool in TOOL_NAMES:
            stem=f'{client}-{p.name[:2]}-{tool}'
            args={'intake':intake}
            if tool!='inheritance_intake': args['today']=today
            if tool=='inheritance_review': args['markdown']=False
            baseline=getattr(server,tool)(**args)
            history=read(OUT/f'{stem}.attempts.json') if (OUT/f'{stem}.attempts.json').exists() else []
            evidence=[]
            response=None
            status='미실행'
            for trace in sorted(OUT.glob(f'{stem}.attempt-*.rpc.jsonl')):
                attempt=int(trace.name.split('.attempt-')[1].split('.')[0])
                events=[json.loads(x) for x in trace.read_text(encoding='utf-8').splitlines()]
                calls=[x for x in events if x['request'].get('method')=='tools/call']
                matching=[x for x in calls if x['request'].get('params',{}).get('name')==tool and x['request']['params'].get('arguments',{})==args]
                stdout_path=OUT/f'{stem}.attempt-{attempt}.stdout.txt'
                stdout=stdout_path.read_text(encoding='utf-8') if stdout_path.exists() else ''
                client_attempts=[]
                for line in stdout.splitlines():
                    try:
                        event=json.loads(line)
                    except ValueError:
                        continue
                    item=event.get('item',{})
                    if event.get('type')=='item.completed' and item.get('type')=='mcp_tool_call':
                        client_attempts.append({'tool':item.get('tool'),
                                                'arguments_match':item.get('arguments')==args,
                                                'error':item.get('error')})
                if client=='claude' and stdout:
                    models.update(read(stdout_path).get('modelUsage',{}).keys())
                classification=''
                if 'MCP tool call requires approval, but approval policy is never' in stdout:
                    classification='승인 정책: MCP tool call requires approval, but approval policy is never'
                elif client=='codex' and p.name.startswith('01') and tool=='inheritance_intake':
                    classification='Windows argv 줄바꿈 뒤 JSON 유실; tools/call 없음'
                meta=next((x for x in history if x['attempt']==attempt),{})
                if meta.get('timeout'): classification='시간 초과'
                try:
                    candidate=extract_response(trace,tool,args)
                    _,verdict=judge(candidate,baseline,tool,intake,today,payable)
                    if len(calls)!=1 or len(matching)!=1:
                        raise ValueError('정확히 한 번의 일치 호출 조건 불충족')
                    if meta.get('exit_code')!=0 or meta.get('timeout'):
                        raise ValueError('CLI 정상 종료 미확인')
                    response=candidate
                    status=verdict
                except ValueError as exc:
                    verdict='실패'
                    status='실패: '+(classification or str(exc))
                evidence.append({'attempt':attempt,'rpc_methods':[e['request']['method'] for e in events],
                                 'actual_tool_calls':len(calls),'exact_matching_calls':len(matching),
                                 'exit_code':meta.get('exit_code'),'timeout':meta.get('timeout'),
                                 'client_side_attempts_only':client_attempts,
                                 'cause':classification,'verdict':verdict})
            if status=='통과': passed[client]+=1
            if response:
                dates=response['기준일']
                date_cell=' / '.join(str(dates[k]) for k in ['법령시행본','원문확인일','응답일','사실기준일'])
                tax=f'기대 {payable:,}; 실제 {response["결과"]["세액"]["납부할세액"]:,}; 차이 {response["결과"]["세액"]["납부할세액"]-payable:,}' if tool=='inheritance_review' else '해당 없음'
            else:
                date_cell='미확인'
                tax=f'기대 {payable:,}; 실제·차이 미확인' if tool=='inheritance_review' else '해당 없음'
            rows.append([client,p.name[:2],tool,'확인 (1회)' if response else '미확인 (0회)',str(len(response['근거'])) if response else '미확인',date_cell,tax,status])
            diagnostics.append({'client':client,'example':p.name[:2],'tool':tool,'status':status,'attempts':evidence})
    report=['# Claude Code·Codex CLI 독립 검증 — 2026-12-01','',
        f'완료 기준 **미충족**. Claude {passed["claude"]}/16, Codex {passed["codex"]}/16, 총 {sum(passed.values())}/32건 통과했다. 실패 건은 실제 도구 응답이 없어 근거·기준일·세액 대조를 미확인으로 남겼다.','',
        '첫 테스트: `uv run pytest -q` → `153 passed in 1.35s`. 제품 대상 커밋 `ed45536`. [원본 직접 대조·분할안 검증·결함·미확인 범위](2026-12-01-independent.md).','',
        'Claude Code 2.1.332는 `--model sonnet`으로 호출했고 실제 모델은 `'+', '.join(models)+'`였다. Codex CLI 0.172.0은 모델을 별도 지정하지 않았다. 전역 MCP 설정은 변경하지 않고 임시 설정/프로세스 인자만 사용했다.','',
        '기준일 칸 순서는 **법령시행본 / 원문확인일 / 응답일 / 사실기준일**이다. 금액은 원 단위다. 검토 세액 기대값은 각 예제의 기존 보고서에서 추출했다. intake 응답일은 실행일이고 나머지 도구는 예제 보고서 판정일을 전달했다.','',
        '| 클라이언트 | 예제 | 도구 | 실제 호출 확인 | 근거 수 | 기준일 칸 | 세액 대조(기대·실제·차이) | 판정 |',
        '|---|---|---|---|---:|---|---|---|']
    report += ['| '+' | '.join(x.replace('|','/') for x in row)+' |' for row in rows]
    report += ['', '## 실패 원인과 시도 기록','',
        '- Codex 01/intake: 초기 시도와 재시도 2회 모두 Windows npm `.cmd`를 통한 multiline argv 전달에서 JSON 본문이 유실됐다. 실제 로그에 JSON이 없다는 응답이 남아 있다. initialize와 tools/list는 성공했지만 tools/call은 0회였다. 스크립트를 npm JS 직접 실행 + UTF-8 stdin으로 고쳤고, 이 건은 총 3회 한도를 소진하여 다시 호출하지 않았다.',
        '- 이후 Codex 건: 실제 로그의 `MCP tool call requires approval, but approval policy is never` 오류로 호출이 서버까지 전달되지 않았다. 인증 오류·중첩 프로세스 실행 금지·한글 필드명 오류로 분류하지 않았다. 각 건별 정확한 시도 수는 아래 진단 JSON에 있다. 승인 정책이나 전역 신뢰 설정을 바꾸지 않았다.',
        '- 이번 검증기 보강 중 실패표 stdout의 em dash가 cp949 인코딩 오류를 일으켰다. UTF-8 stdout 및 `--resume`으로 수정했고 저장된 기록을 그대로 이어 사용했다. 성공 16건은 재호출하지 않았다.','',
        '## 판정 방식과 기록','',
        '중계 프로세스는 실제 로컬 서버의 stdout을 읽고 요청 id로 요청·응답을 묶는다. `tools/call` 도구 이름과 arguments가 원래 입력과 정확히 같은 응답만 검증한다. 모델의 마지막 JSON이나 Codex stdout의 도구 호출 시도 이벤트는 판정 자료가 아니다. 실제로 Codex가 도구 호출을 시도했다고 출력한 건도 중계에 서버 응답이 없어 모두 실패했다.',
        '봉투는 EvidenceEnvelope로 검증하고 필수 날짜·근거 수·세액을 확인했다. 원래 extract_response는 첫 일치 호출만 찾으므로 정확히 1회 여부를 별도로 강제하지 않는다. 최종 표 생성기는 각 통과 건에 tools/call 1회·정확한 인자 일치 1회·CLI 종료 코드 0까지 확인했다. 최종 답만 지어낸 JSON으로 통과시키는 경로는 발견하지 못했다.',
        '[시도별 RPC 메서드·실제/일치 호출 수·종료 코드·실패 원인](2026-12-01-clients/audit-summary.json). 성공 응답은 `<client>-<example>-<tool>.json`, 원본 중계는 `.attempt-N.rpc.jsonl`, CLI 출력은 `.attempt-N.stdout.txt`/`.stderr.txt`, 실패는 `.attempt-N.error.json`에 저장했다. 실패 건에 서버가 반환하지 않은 응답 JSON을 만들지 않았다.',
        '클라이언트별 예제 review 대조는 위 32행 표에 있으며, 원본 직접 실행 대조와 예제 04 개인별 세액 표는 [독립 구현 검증](2026-12-01-independent.md)에 있다.','',
        '총 CLI 실행은 Claude 16회와 Codex 48회다. Codex는 16건 모두 초기 시도+재시도 2회를 기록했다. 인자 전달 수정 이후 45회는 클라이언트의 실패 이벤트에 표시된 arguments가 기대 입력과 정확히 같았다. 모든 CLI 종료 코드는 0이고 타임아웃은 없었지만, 서버 응답이 없는 48회는 실패다. 종료 코드만으로 통과시키지 않았다.',
        '종료 후 검증 관련 프로세스와 `tax-brain-clients-*` 임시 폴더가 남지 않았음을 확인했다. [정리 확인 기록](2026-12-01-independent/cleanup.json).','',
        '표 재생성: `uv run python scripts/summarize_verification.py`. 이 명령은 모델을 호출하지 않고 저장된 기록을 검증한다.','']
    REDACTOR.write_text(ROOT/'docs/verify/2026-12-01-clients.md', '\n'.join(report))
    REDACTOR.dump(OUT/'audit-summary.json', diagnostics)
    print(dict(passed))

if __name__=='__main__':
    main()
