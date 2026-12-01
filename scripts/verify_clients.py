"""임시 MCP 설정으로 예제 4 × 도구 4 × 클라이언트 2를 검증한다.

uv run python scripts/verify_clients.py
uv run python scripts/verify_clients.py --client claude --limit 1

AI 최종 문장을 신뢰하지 않고 stdio 중계가 기록한 실제 tools/call 응답을 판정한다.
이 스크립트 실행만 Claude/Codex 서비스에 지어낸 예제를 보낸다. 서버는 네트워크를 쓰지 않는다.
"""

from __future__ import annotations

import argparse
from datetime import date
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.redact_evidence import Redactor

REDACTOR = Redactor(namespace=os.environ.setdefault('EVIDENCE_RUN_NAMESPACE', os.urandom(16).hex()))

from tax_brain_mcp.envelope import EvidenceEnvelope
from tax_brain_mcp import server

TOOL_NAMES = ('inheritance_intake', 'inheritance_review', 'inheritance_deadlines', 'inheritance_split_plans')


def dump(path: Path, value):
    REDACTOR.dump(path, value)


def proxy(trace_path: Path):
    """UTF-8 JSON-RPC를 변경 없이 중계하고, 요청/응답 쌍만 별도 파일에 기록한다."""
    env = {**os.environ, 'PYTHONIOENCODING': 'utf-8'}
    proc = subprocess.Popen([sys.executable, '-m', 'tax_brain_mcp.server'], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=sys.stderr, cwd=ROOT, env=env)
    pending = {}
    lock = threading.Lock()

    def feed():
        try:
            for line in sys.stdin.buffer:
                try:
                    msg = json.loads(line)
                    if 'id' in msg and 'method' in msg:
                        with lock:
                            pending[msg['id']] = msg
                except (ValueError, TypeError):
                    pass
                proc.stdin.write(line)
                proc.stdin.flush()
        except (BrokenPipeError, OSError):
            pass
        finally:
            proc.stdin.close()

    threading.Thread(target=feed, daemon=True).start()
    try:
        with trace_path.open('a', encoding='utf-8') as trace:
            for line in proc.stdout:
                try:
                    msg = json.loads(line)
                    with lock:
                        request = pending.pop(msg.get('id'), None)
                    if request:
                        trace.write(json.dumps(REDACTOR.value({'request': request, 'response': msg}), ensure_ascii=False) + '\n')
                        trace.flush()
                except (ValueError, TypeError):
                    pass
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait()


def example(path: Path):
    intake = json.loads(path.read_text(encoding='utf-8'))
    report = path.with_name(path.name.replace('.입력.json', '.보고서.md')).read_text(encoding='utf-8')
    today = re.search(r'판정 기준일: (\d{4}-\d{2}-\d{2})', report).group(1)
    expected = int(re.search(r'\| 납부할세액 \| ([\d,]+)원', report).group(1).replace(',', ''))
    return intake, today, expected


def tax_values(node, path=''):
    values = {}
    if isinstance(node, dict):
        for key, value in node.items():
            at = f'{path}/{key}'
            if key in {'납부할세액', '이차_납부할세액', '합계'} and isinstance(value, int):
                values[at] = value
            elif isinstance(value, (dict, list)):
                values.update(tax_values(value, at))
    elif isinstance(node, list):
        for i, value in enumerate(node):
            values.update(tax_values(value, f'{path}/{i}'))
    return values


def extract_response(trace: Path, tool: str, arguments: dict):
    if not trace.exists():
        raise ValueError('실제 MCP 호출 기록 없음')
    events = [json.loads(line) for line in trace.read_text(encoding='utf-8').splitlines()]
    calls = [event for event in events if event['request'].get('method') == 'tools/call']
    if len(calls) > 1:
        raise ValueError(f'정확히 한 번 호출 조건 위반: 실제 tools/call {len(calls)}회')
    for event in events:
        request = event['request']
        params = request.get('params', {})
        if request.get('method') != 'tools/call' or params.get('name') != tool:
            continue
        actual = params.get('arguments', {})
        if actual != arguments:
            continue
        response = event['response']
        if 'error' in response:
            raise ValueError(f'MCP 오류: {response["error"]}')
        result = response['result']
        if result.get('isError'):
            raise ValueError(f'도구 오류: {result.get("content")}')
        envelope = result.get('structuredContent')
        if envelope is None:
            envelope = json.loads(next(x['text'] for x in result['content'] if x['type'] == 'text'))
        return envelope
    raise ValueError('지정한 도구·입력과 일치하는 실제 호출 없음')


def client_command(client, config, tool, prompt, final, claude_model='sonnet'):
    executable = shutil.which(client)
    if not executable:
        raise FileNotFoundError(f'{client} CLI 없음')
    if client == 'claude':
        return [executable, '-p', prompt, '--model', claude_model, '--mcp-config', str(config), '--strict-mcp-config',
                '--tools', '', '--allowedTools', f'mcp__tax-brain__{tool}', '--output-format', 'json',
                '--no-session-persistence', '--setting-sources', '']
    settings = json.loads(config.read_text(encoding='utf-8'))['mcpServers']['tax-brain']
    # npm's Windows .cmd shim loses multiline prompt arguments. Use its JS entry
    # directly when installed, and deliver the prompt through UTF-8 stdin.
    entry = Path(executable).parent / 'node_modules/@openai/codex/bin/codex.js'
    prefix = [shutil.which('node'), str(entry)] if os.name == 'nt' and entry.exists() else [executable]
    # Codex 0.172.0: override only the requested tool, retaining read-only sandbox.
    return [*prefix, 'exec', '--strict-config', '--ignore-user-config', '--ephemeral', '--skip-git-repo-check',
            '--sandbox', 'read-only', '--json', '-o', str(final),
            '-c', 'mcp_servers.tax-brain.command=' + json.dumps(settings['command']),
            '-c', 'mcp_servers.tax-brain.args=' + json.dumps(settings['args']),
            '-c', 'mcp_servers.tax-brain.required=true',
            '-c', 'mcp_servers.tax-brain.startup_timeout_sec=60',
            '-c', f'mcp_servers.tax-brain.tools.{tool}.approval_mode="approve"', '-']


def judge(envelope, baseline, tool, intake, today, expected_payable):
    EvidenceEnvelope.model_validate(envelope)
    if envelope['기준일']['사실기준일'] != intake['상속개시일']:
        raise ValueError('사실기준일 불일치')
    for field in ['법령시행본', '원문확인일']:
        if envelope['기준일'][field] != baseline['기준일'][field]:
            raise ValueError(f'{field} 불일치')
    if tool != 'inheritance_intake' and envelope['기준일']['응답일'] != today:
        raise ValueError('응답일 불일치')
    if envelope['결과'].get('오류'):
        return '미산출', '미확인: ' + envelope['결과']['오류']
    expected = tax_values(baseline['결과'])
    actual = tax_values(envelope['결과'])
    if set(expected) != set(actual):
        raise ValueError('세액 필드 누락 또는 추가')
    differences = [actual[k] - expected[k] for k in expected]
    if tool == 'inheritance_review':
        differences.append(envelope['결과']['세액']['납부할세액'] - expected_payable)
    if any(differences):
        raise ValueError(f'세액 차이: {differences}')
    return ('0원' if differences else '해당 없음'), '통과'


def run_process(command, cwd, timeout, input_text=None):
    """Keep timeout output and stop the invocation's process tree, including MCP children."""
    proc = subprocess.Popen(command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding='utf-8', errors='replace',
                            env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
    timed_out = False
    try:
        stdout, stderr = proc.communicate(input=input_text, timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True)
        else:
            proc.kill()
        stdout, stderr = proc.communicate()
    return proc.returncode, stdout, stderr, timed_out


def run(args):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    label = getattr(args, 'label', None) or f'{date.today().isoformat()}-clients'
    if Path(label).name != label or label in {'.', '..'}:
        raise ValueError('label은 경로가 아닌 파일 이름이어야 합니다')
    output = ROOT / 'docs/verify' / label
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    clients = ('claude', 'codex') if args.client == 'both' else (args.client,)
    cases = [(client, path, tool) for client in clients
             for path in sorted((ROOT / 'docs/examples').glob('*.입력.json')) for tool in TOOL_NAMES]
    if args.limit:
        cases = cases[:args.limit]
    with tempfile.TemporaryDirectory(prefix='tax-brain-clients-') as tmp:
        temp = Path(tmp)
        for client, path, tool in cases:
            intake, today, payable = example(path)
            arguments = {'intake': intake}
            if tool != 'inheritance_intake':
                arguments['today'] = today
            if tool == 'inheritance_review':
                arguments['markdown'] = False
            stem = f'{client}-{path.name[:2]}-{tool}'
            if not args.resume:
                # A fresh run cannot inherit old successful JSON or retry traces.
                for artifact in output.glob(f'{stem}.*'):
                    artifact.unlink()
            config = temp / 'mcp.json'
            prompt = ('tax-brain MCP의 ' + tool + ' 도구를 반드시 정확히 한 번 호출하세요. '
                      '아래 JSON을 도구 arguments 그대로 사용하세요. 다른 도구·파일·네트워크는 사용하지 마세요. '
                      '계산하거나 답을 보정하지 말고 마지막 답에는 호출 성공 여부만 적으세요.\n'
                      + json.dumps(arguments, ensure_ascii=False))
            difference, verdict = '미확인', '미실행'
            envelope = None
            attempts = []
            baseline = getattr(server, tool)(**arguments)
            start = 1
            if args.resume:
                prior_attempts = output / f'{stem}.attempts.json'
                if prior_attempts.exists():
                    attempts = json.loads(prior_attempts.read_text(encoding='utf-8'))
                prior = sorted(output.glob(f'{stem}.attempt-*.rpc.jsonl'))
                for prior_trace in prior:
                    number = int(prior_trace.name.split('.attempt-')[1].split('.')[0])
                    start = max(start, number + 1)
                    try:
                        envelope = extract_response(prior_trace, tool, arguments)
                        difference, verdict = judge(envelope, baseline, tool, intake, today, payable)
                        meta = next((a for a in attempts if a['attempt'] == number), {})
                        if meta.get('exit_code') != 0 or meta.get('timeout'):
                            verdict = '실패: 이전 CLI 정상 종료 미확인'
                    except ValueError as exc:
                        envelope = None
                        verdict = '실패: ' + str(exc)
                if verdict == '통과':
                    start = args.retries + 2
            for attempt in range(start, args.retries + 2):
              trace = output / f'{stem}.attempt-{attempt}.rpc.jsonl'
              trace.write_text('', encoding='utf-8')
              config.write_text(json.dumps({'mcpServers': {'tax-brain': {'command': sys.executable,
                   'args': [str(Path(__file__).resolve()), '--proxy', str(trace)]}}}), encoding='utf-8')
              try:
                envelope = None
                final = temp / 'final.txt'
                command = client_command(client, config, tool, prompt, final, args.claude_model)
                dump(output / f'{stem}.attempt-{attempt}.command.json', command)
                code, stdout, stderr, timed_out = run_process(command, temp, args.timeout, prompt if client == 'codex' else None)
                REDACTOR.write_text(output / f'{stem}.attempt-{attempt}.stdout.txt', stdout)
                REDACTOR.write_text(output / f'{stem}.attempt-{attempt}.stderr.txt', stderr)
                attempts.append({'attempt': attempt, 'exit_code': code, 'timeout': timed_out})
                if timed_out:
                    raise ValueError(f'클라이언트 시간 초과 ({args.timeout}초)')
                envelope = extract_response(trace, tool, arguments)
                dump(output / f'{stem}.json', envelope)
                difference, verdict = judge(envelope, baseline, tool, intake, today, payable)
                if code:
                    verdict = f'실패: CLI 종료 코드 {code}; MCP 응답은 검증됨'
                if verdict == '통과':
                    break
              except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                verdict = '실패: ' + str(exc).replace('\n', ' ')[:300]
                dump(output / f'{stem}.attempt-{attempt}.error.json', {'오류': str(exc), '도구': tool, '예제': path.name[:2]})
              print(f'{stem} attempt {attempt}: {verdict}', flush=True)
            dump(output / f'{stem}.attempts.json', attempts)
            dates = json.dumps(envelope['기준일'], ensure_ascii=False) if envelope else '미확인'
            if tool == 'inheritance_review' and envelope:
                actual_payable = envelope['결과'].get('세액', {}).get('납부할세액')
                difference = f'기대 {payable:,}; 실제 {actual_payable:,}; 차이 {actual_payable-payable:,}' if actual_payable is not None else '미산출'
            rows.append((client, path.name[:2], tool, '확인' if envelope else '미확인',
                         str(len(envelope['근거'])) if envelope else '—', dates, difference, verdict))
            print(' | '.join(rows[-1]), flush=True)
            report = ['# 클라이언트 검증', '', '실제 stdio tools/call 요청·응답을 저장해 판정했다. AI 최종 문장은 판정 근거가 아니다.',
                      '검토 세액은 원본 예제 보고서와, 분할안 세액은 동일 입력의 로컬 결과와 대조한다. 미산출은 통과가 아니다.', '',
                      f'실행 대상 {len(cases)} / 전체 32건. 전역 MCP 설정은 변경하지 않았다.', '',
                      '| 클라이언트 | 예제 | 도구 | 실제 호출 확인 | 근거 수 | 기준일 칸 | 세액 대조 | 판정 |', '|---|---|---|---|---|---|---|---|']
            report.extend('| ' + ' | '.join(x.replace('|', '/') for x in row) + ' |' for row in rows)
            REDACTOR.write_text(ROOT / 'docs/verify' / f'{label}.md', '\n'.join(report) + '\n')
    return 0 if all(row[-1] == '통과' for row in rows) else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client', choices=['both', 'claude', 'codex'], default='both')
    parser.add_argument('--label', help='이전 검증을 덮어쓰지 않을 출력 이름')
    parser.add_argument('--limit', type=int, help='일부 호출만 점검할 때 개수')
    parser.add_argument('--timeout', type=int, default=300, help='클라이언트 호출당 제한 초')
    parser.add_argument('--claude-model', default='sonnet')
    parser.add_argument('--retries', type=int, default=2, choices=range(3))
    parser.add_argument('--resume', action='store_true', help='기존 시도 기록을 읽고 총 3회 한도 안에서 미완료 건만 실행')
    parser.add_argument('--proxy', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.proxy:
        proxy(args.proxy)
    else:
        raise SystemExit(run(args))
