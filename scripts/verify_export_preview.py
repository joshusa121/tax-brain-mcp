"""Export to a new temporary directory; compare blobs with read-only public HEAD.

No public remote write, existing clone mutation, push or merge is performed.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def captured(command):
    result = subprocess.run(command,cwd=ROOT,capture_output=True)
    if result.returncode:
        # Export's stderr is deliberately sanitized. Other commands can expose paths.
        if 'scripts/export_public.py' in command:
            print(result.stderr.decode('utf-8',errors='replace'))
            print(result.stdout.decode('utf-8',errors='replace'))
        raise RuntimeError('Preview command failed; inspect locally without disclosing command details')
    return result.stdout.decode('utf-8')


def run():
    # Public API calls are read only; pin one commit before inspecting its tree.
    public = 'repos/joshusa121/tax-brain-mcp'
    base = json.loads(captured(['gh','api',public+'/commits/main']))['sha']
    tree = json.loads(captured(['gh','api',public+'/git/trees/'+base+'?recursive=1']))
    if tree.get('truncated'):
        raise RuntimeError('Public tree is truncated')
    before = {n['path']:n['sha'] for n in tree['tree'] if n['type'] == 'blob'}
    with tempfile.TemporaryDirectory(prefix='tax-brain-v03-export-') as temp:
        output = Path(temp)/'preview'
        result = json.loads(captured([sys.executable,'scripts/export_public.py','--out',str(output),
            '--author-name','tax-brain-mcp','--author-email','joshusa121@users.noreply.github.com',
            '--message','tax-brain-mcp preview']))
        raw = captured(['git','-C',str(output),'ls-tree','-r','-z','HEAD'])
        after = {line.split('\t',1)[1]:line.split('\t',1)[0].split()[2] for line in raw.split('\0') if line}
        changes = {'added':sorted(after.keys()-before.keys()),'deleted':sorted(before.keys()-after.keys()),
                   'modified':sorted(p for p in before.keys() & after.keys() if before[p] != after[p])}
    report = {'source_commit':result['source_commit'],'public_base_commit':base,
              'mode':'--out: new temporary directory only; public HEAD read only; no push/merge',
              'checks':result['checks'],'broken_readme_links':result['broken_readme_links'],
              'broken_markdown_links':result['broken_markdown_links'], 'files':result['files'],
              'export_remotes':result['remotes'], 'export_commit_count':result['commit_count'],
              'public_changes':changes,'change_counts':{k:len(v) for k,v in changes.items()},
              'excluded_count':result['excluded_count']}
    target = ROOT/(sys.argv[1] if len(sys.argv) > 1 else 'docs/verify/v0.3-public-export.json')
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k != 'public_changes'},ensure_ascii=False,indent=2))


if __name__ == '__main__':
    try:
        run()
    except RuntimeError as exc:
        print(str(exc),file=sys.stderr)
        raise SystemExit(1) from None
