"""Windows와 실행 가능한 Python이 필요한 과거 인자 전달 진단용이다.

Harmless local reproduction of Windows batch multiline argument loss."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

if os.name != 'nt':
    raise SystemExit('Windows-only reproduction')

root=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from scripts.redact_evidence import Redactor
REDACTOR = Redactor()
prompt='Call the tool once.\n{"intake":{"amount":123}}'
with tempfile.TemporaryDirectory(prefix='tax-brain-argv-') as tmp:
    temp=Path(tmp)
    program=temp/'echo_args.py'
    program.write_text('import json,sys; print(json.dumps(sys.argv[1:]))',encoding='utf-8')
    wrapper=temp/'echo_args.cmd'
    wrapper.write_text('@echo off\n"'+sys.executable+'" "'+str(program)+'" %*\n',encoding='utf-8')
    batch=subprocess.run([str(wrapper),prompt],capture_output=True,text=True,encoding='utf-8',errors='replace')
    native=subprocess.run([sys.executable,str(program),prompt],capture_output=True,text=True,encoding='utf-8',errors='replace')
    result={'input':prompt,
            'batch':{'stdout':batch.stdout,'stderr':batch.stderr,'returncode':batch.returncode},
            'direct':{'stdout':native.stdout,'stderr':native.stderr,'returncode':native.returncode}}
    REDACTOR.dump(root/'docs/verify/2026-12-01-independent/windows-argv-reproduction.json', result)
    print(json.dumps(REDACTOR.value(result),indent=2))
