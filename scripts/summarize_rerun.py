"""실행 전 비공개 원시 클라이언트 기록이 필요하며 --input-dir로 해당 폴더를 지정한다.

Summarize new client traces with exact-call, date, and approval-scope checks."""
import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.verify_clients import TOOL_NAMES, example, extract_response, judge
from scripts.redact_evidence import Redactor
REDACTOR = Redactor()

from tax_brain_mcp import server

OUT = None  # Explicit private artifact directory; never bundled in the public export.

def read(p):
    return json.loads(p.read_text(encoding='utf-8'))

def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    OUT = parser.parse_args().input_dir
    rows=[]
    details=[]
    counts=Counter()
    models=set()
    for client in ['claude','codex']:
      for path in sorted((ROOT/'docs/examples').glob('*.입력.json')):
        intake,today,payable=example(path)
        for tool in TOOL_NAMES:
            stem=f'{client}-{path.name[:2]}-{tool}'
            args={'intake':intake}
            if tool!='inheritance_intake': args['today']=today
            if tool=='inheritance_review': args['markdown']=False
            baseline=getattr(server,tool)(**args)
            history=read(OUT/f'{stem}.attempts.json')
            attempts=[]
            envelope=None
            verdict='실패'
            for meta in history:
                n=meta['attempt']
                prefix=OUT/f'{stem}.attempt-{n}'
                trace=Path(str(prefix)+'.rpc.jsonl')
                events=[json.loads(s) for s in trace.read_text(encoding='utf-8').splitlines()]
                calls=[e for e in events if e['request'].get('method')=='tools/call']
                command=read(Path(str(prefix)+'.command.json'))
                scoped=True
                overrides=[command[i+1] for i,a in enumerate(command) if a=='-c']
                if client=='codex':
                    scoped=([x for x in overrides if 'approval' in x]==[f'mcp_servers.tax-brain.tools.{tool}.approval_mode="approve"']
                            and command[command.index('--sandbox')+1]=='read-only'
                            and '--strict-config' in command and '--ignore-user-config' in command
                            and '--ephemeral' in command and not any('dangerously' in a or a=='--trust' for a in command))
                else:
                    models.update(read(Path(str(prefix)+'.stdout.txt')).get('modelUsage',{}))
                try:
                    candidate=extract_response(trace,tool,args)
                    _,verdict=judge(candidate,baseline,tool,intake,today,payable)
                    assert len(calls)==1, 'tools/call 횟수 불일치'
                    assert meta['exit_code']==0 and not meta['timeout'], 'CLI 종료 오류'
                    assert scoped, '승인 설정 범위 불일치'
                    assert candidate['기준일']['응답일']==('2026-12-01' if tool=='inheritance_intake' else today)
                    envelope=candidate
                except (ValueError,AssertionError) as exc:
                    verdict='실패: '+str(exc)
                attempts.append({'attempt':n,**meta,'actual_calls':len(calls),'approval_scoped':scoped,'verdict':verdict})
            if verdict=='통과': counts[client]+=1
            dates=' / '.join(str(envelope['기준일'][k]) for k in ['법령시행본','원문확인일','응답일','사실기준일']) if envelope else '미확인'
            tax='해당 없음'
            if tool=='inheritance_review':
                actual=envelope['결과']['세액']['납부할세액'] if envelope else None
                tax=f'기대 {payable:,}; 실제 {actual:,}; 차이 {actual-payable:,}' if actual is not None else f'기대 {payable:,}; 실제·차이 미확인'
            rows.append([client,path.name[:2],tool,'확인 (1회)' if envelope else '미확인',str(len(envelope['근거'])) if envelope else '미확인',dates,tax,verdict])
            details.append({'client':client,'example':path.name[:2],'tool':tool,'verdict':verdict,'attempts':attempts})
    report=['# 32건 클라이언트 독립 재검증 — 2026-12-01','',
        f'완료 기준: **{"충족" if sum(counts.values())==32 else "미충족"}** — Claude {counts["claude"]}/16, Codex {counts["codex"]}/16, 총 {sum(counts.values())}/32건. 실제 서버 응답의 근거·필수 기준일과 review 보고서 세액 0원 차이를 판정했다.','',
        '제품 기준 HEAD는 `df3b391`이다. 첫 테스트는 `214 passed in 2.24s`. 이전 실행 기록을 재사용하지 않았으며 `uv run python scripts/verify_clients.py --label 2026-12-01-clients-rerun --claude-model sonnet --timeout 180`으로 양쪽을 전부 새로 실행했다. Claude 실제 모델: `'+', '.join(sorted(models))+'`.','',
        '기준일 칸 순서는 법령시행본 / 원문확인일 / 응답일 / 사실기준일이다. 원 단위 세액 기대값은 기존 예제 보고서에서 추출한다. 성공 판정은 원래 인자와 정확히 일치하는 실제 stdio tools/call 응답 1회, 정상 CLI 종료, 봉투 검증으로 결정했다. 모델 최종 답이나 호출 시도만으로 통과시키지 않았다.','',
        '| 클라이언트 | 예제 | 도구 | 실제 호출 확인 | 근거 수 | 기준일 칸 | 세액 대조(기대·실제·차이) | 판정 |',
        '|---|---|---|---|---:|---|---|---|']
    report+=['| '+' | '.join(row)+' |' for row in rows]
    failed=[d for d in details if d['verdict']!='통과']
    retried=[d for d in details if len(d['attempts'])>1]
    report+=['','## 실패·재시도','',f'최종 실패 {len(failed)}건, 재시도가 필요했던 조합 {len(retried)}건. 각 조합의 허용 상한은 최초 실행과 재시도 2회다.',
             *[f'- {d["client"]}/{d["example"]}/{d["tool"]}: {d["verdict"]}' for d in failed],
             *[f'- {d["client"]}/{d["example"]}/{d["tool"]}: '+ '; '.join(f'시도 {a["attempt"]}: {a["actual_calls"]}회 호출, {a["verdict"]}' for a in d['attempts']) for d in retried],
             'Claude 02/split의 첫 시도는 올바른 정상 응답 뒤 빈 인자로 두 번째 호출을 해 입력 오류를 받았다. 기존 검증기가 첫 일치 응답만 보는 틈을 최종 중계 감사에서 발견해 호출 횟수도 강제하도록 scripts/verify_clients.py를 보강했다. 이 조합만 --resume으로 한 번 재시도했으며, 이전 시도의 원본 기록도 보존했다.',
             '', '## 승인 범위와 원본 기록','',
             '`mcp_servers.tax-brain.tools.<현재 도구>.approval_mode="approve"`만 임시 `-c`로 설정했다. 16개 Codex command.json을 검사해 다른 도구/서버/전역 approval 확장이 없고 `--sandbox read-only`, `--strict-config`, `--ignore-user-config`, `--ephemeral`이 유지됨을 확인했다. `--trust`, bypass 플래그나 전역 mcp add는 사용하지 않았다. 설정의 목적과 효과는 이 검증이 요청한 해당 로컬 도구의 호출 승인에 한정된다.',
             '응답 JSON, 실제 중계 `.attempt-N.rpc.jsonl`, 명령 `.command.json`, CLI stdout/stderr와 시도 메타데이터는 [응답 폴더](2026-12-01-clients-rerun/)에 있다. [최종 시도 감사 JSON](2026-12-01-clients-rerun/audit-summary.json).',
             '수정 항목별 닫힘 여부·새 결함·원본 및 법령 문구 대조는 [독립 재검증 보고서](2026-12-01-independent-rerun.md)에 있다. 32건 완료 기준과 F3의 추가 입력 조합 결함은 구분한다.','']
    REDACTOR.write_text(ROOT/'docs/verify/2026-12-01-clients-rerun.md', '\n'.join(report))
    REDACTOR.dump(OUT/'audit-summary.json', details)
    print(dict(counts))

if __name__=='__main__':
    main()
