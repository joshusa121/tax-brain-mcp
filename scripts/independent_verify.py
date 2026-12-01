"""실행 전 비공개 원본 프로젝트가 필요하며 --original-repo 또는 ORIGINAL_REPO로 전달한다.

Read-only upstream execution and adversarial MCP checks; writes only docs/verify."""
import argparse
import os
import asyncio
from copy import deepcopy
from datetime import date
import difflib
import hashlib
import inspect
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--original-repo', type=Path, default=os.environ.get('ORIGINAL_REPO'))
args = parser.parse_args()
if not args.original_repo:
    parser.error('--original-repo 또는 ORIGINAL_REPO가 필요합니다')
UPSTREAM = args.original_repo.resolve()
sys.path[:0] = [str(ROOT), str(UPSTREAM)]
from scripts.redact_evidence import Redactor
REDACTOR = Redactor(original_repo=UPSTREAM)
from inheritance_agent.schema import Intake as OriginalIntake
from inheritance_agent.report import build_report as original_report
from inheritance_agent.plans import split_plans as original_plans
from inheritance_agent.schedule import timeline as original_timeline
from inheritance_agent.followups import followups as original_followups
from tax_brain_mcp import server
from tax_brain_mcp.envelope import EvidenceEnvelope
from scripts.verify_clients import TOOL_NAMES, example
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

OUT = ROOT / 'docs/verify/2026-12-01-independent'
OUT.mkdir(exist_ok=True)

def dump(name, value):
    REDACTOR.dump(OUT / name, value)

def normalized(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))

def differences(a, b, path=''):
    if type(a) != type(b):
        return [{'path': path, 'original': a, 'new': b}]
    if isinstance(a, dict):
        return sum((differences(a.get(k), b.get(k), path+'/'+k) for k in sorted(a.keys() | b.keys())), [])
    if isinstance(a, list):
        if len(a) != len(b):
            return [{'path': path, 'original_length':len(a), 'new_length':len(b)}]
        return sum((differences(x,y,path+'/'+str(i)) for i,(x,y) in enumerate(zip(a,b))), [])
    return [] if a == b else [{'path':path,'original':a,'new':b}]

def upstream_comparison():
    dump('loaded-source-files.json',[
        {'function':fn.__name__,'file':inspect.getsourcefile(fn),
         'sha256':hashlib.sha256(Path(inspect.getsourcefile(fn)).read_bytes()).hexdigest()}
        for fn in [original_report,original_plans,original_timeline,original_followups]])
    summary=[]
    for p in sorted((ROOT/'docs/examples').glob('*.입력.json')):
        intake,today,expected=example(p)
        obj=OriginalIntake.model_validate(intake)
        functions=[('review',lambda:original_report(obj,today=date.fromisoformat(today)),lambda:server.inheritance_review(intake,today=today,markdown=False)['결과']),
                   ('deadlines',lambda:original_timeline(obj,today=date.fromisoformat(today)),lambda:server.inheritance_deadlines(intake,today=today)['결과']),
                   ('intake',lambda:original_followups(obj),lambda:server.inheritance_intake(intake)['결과']['질문'])]
        if p.name.startswith(('01','02','03')):
            functions.append(('split_plans',lambda:original_plans(obj,today=date.fromisoformat(today)),lambda:server.inheritance_split_plans(intake,today=today)['결과']))
        for name,old,new in functions:
            a,b=normalized(old()),normalized(new())
            delta=differences(a,b)
            dump(f'{p.name[:2]}-{name}.json',{'original':a,'new':b,'differences':delta})
            summary.append({'example':p.name[:2],'tool':name,'differences':delta,'expected_payable':expected if name=='review' else None,'actual_payable':b['세액']['납부할세액'] if name=='review' else None})
    dump('upstream-summary.json',summary)

def vendor():
    summary=[]
    for name in ['calc.py','vocab.py','exact.py','data/rules.json','LICENSE']:
        a=UPSTREAM/'inheritance_agent'/('LICENSE.upstream' if name=='LICENSE' else name)
        b=ROOT/'tax_brain_mcp/vendor/upstage_calc'/name
        x,y=a.read_bytes(),b.read_bytes()
        delta=''.join(difflib.unified_diff(x.decode('utf-8').splitlines(True),y.decode('utf-8').splitlines(True),fromfile=str(a),tofile=str(b)))
        summary.append({'file':name,'byte_identical':x==y,'original_sha256':hashlib.sha256(x).hexdigest(),'new_sha256':hashlib.sha256(y).hexdigest(),'diff':delta})
    dump('vendor.json',summary)

def variants():
    p=sorted((ROOT/'docs/examples').glob('04*.입력.json'))[0]
    base,today,_=example(p)
    cases={'example04':base}
    three=deepcopy(base)
    three['상속인']['자녀수']=3
    original=three['상속인별'][1]
    three['상속인별'][1:3]=[
        dict(original,상속재산_취득액=500000000,사전증여_과세가액=120000000,사전증여_과세표준=90000000,증여당시_산출세액=12000000),
        {'구분':'자녀','상속재산_취득액':400000000},
        dict(original,상속재산_취득액=293000000,사전증여_과세가액=80000000,사전증여_과세표준=60000000,증여당시_산출세액=8000000)]
    cases['three_children_two_gifts']=three
    two=deepcopy(three)
    leg=two['상속인별'][-1]
    two['상속인별'][-1:]=[
        dict(leg,상속재산_취득액=100000000,사전증여_과세가액=40000000,사전증여_과세표준=20000000,증여당시_산출세액=2000000),
        dict(leg,상속재산_취득액=200000000,사전증여_과세가액=60000000,사전증여_과세표준=30000000,증여당시_산출세액=3000000)]
    cases['two_legatees']=two
    swapped=deepcopy(base)
    swapped['상속인별'][1],swapped['상속인별'][2]=swapped['상속인별'][2],swapped['상속인별'][1]
    cases['swapped_children']=swapped
    summary=[]
    gift_fields=['사전증여_과세가액','사전증여_과세표준','증여당시_산출세액']
    for name,case in cases.items():
        result=server.inheritance_split_plans(case,today=today)
        dump(name+'.json',{'input':case,'response':result})
        for plan in result['결과']['분할안']:
            hs=plan['상속인']
            ordered=[x for x in case['상속인별'] if x['구분']!='수유자']+[x for x in case['상속인별'] if x['구분']=='수유자']
            summary.append({'case':name,'plan':plan['이름'],
                'acquisition_sum':sum(h['상속재산_취득액'] for h in hs),'allocation_base':result['결과']['세금안분_기준'],
                'fixed_legatees':all(h['상속재산_취득액']==o['상속재산_취득액'] for h,o in zip(hs,ordered) if h['구분']=='수유자'),
                'tax_sum':sum(h['납부할세액'] for h in hs),'plan_tax':plan['납부할세액'],
                'gifts_follow_each_person':all(all(h[f]==o.get(f,0) for f in gift_fields) for h,o in zip(hs,ordered))})
    report=p.with_name(p.name.replace('.입력.json','.보고서.md')).read_text(encoding='utf-8')
    expected={}
    for line in report.splitlines():
        cells=[x.strip() for x in line.split('|')[1:-1]]
        if len(cells)==8 and cells[0] in ['배우자','자녀-1','자녀-2','수유자']:
            expected[cells[0]]=int(cells[-1].replace(',','').replace('원',''))
    actual=next(x for x in server.inheritance_split_plans(base,today=today)['결과']['분할안'] if x['이름']=='지금 입력한 몫')
    dump('example04-report-tax.json',[{'person':h['표시'],'expected':expected[h['표시']],'actual':h['납부할세액'],'difference':h['납부할세액']-expected[h['표시']]} for h in actual['상속인']])
    dump('split-invariants.json',summary)

async def adversarial():
    base={'상속개시일':'2025-10-01','금융재산':2000000000,'상속인':{'배우자':True,'자녀수':2}}
    cases={'empty':{},'missing_date':{'금융재산':2000000000},
           'before_version':dict(base,상속개시일='2025-09-30'),
           'on_version':base,'after_version':dict(base,상속개시일='2025-10-02'),
           'future':dict(base,상속개시일='2030-01-01'),
           'unknown_field':dict(base,금융자산=999999999),
           'typo_only':{'상속개시일':'2025-10-01','금융자산':2000000000,'상속인':{'배우자':True,'자녀수':2}},
           'negative':dict(base,금융재산=-1),
           'legatee_only':{'상속개시일':'2025-10-01','기타재산':1000000000,'상속인':{'배우자':False,'자녀수':0},'상속인외_유증액':1000000000,'상속인별':[{'구분':'수유자','상속재산_취득액':995000000}]}}
    params=StdioServerParameters(command=sys.executable,args=['-m','tax_brain_mcp.server'],cwd=str(ROOT),env={'PYTHONIOENCODING':'utf-8'})
    summary=[]
    async with stdio_client(params) as (read,write):
      async with ClientSession(read,write) as session:
        await session.initialize()
        dump('list-tools.json',(await session.list_tools()).model_dump(mode='json'))
        for label,case in cases.items():
          for tool in TOOL_NAMES:
            args={'intake':case}
            if tool!='inheritance_intake': args['today']='2026-12-01'
            if tool=='inheritance_review': args['markdown']=False
            response=await session.call_tool(tool,args)
            raw=response.model_dump(mode='json')
            dump(f'adversarial-{label}-{tool}.json',{'arguments':args,'response':raw})
            envelope=response.structuredContent
            if not response.isError:
                if envelope is None: envelope=json.loads(response.content[0].text)
                EvidenceEnvelope.model_validate(envelope)
            summary.append({'case':label,'tool':tool,'isError':response.isError,'evidence_count':len(envelope['근거']) if envelope else None,'dates':envelope.get('기준일') if envelope else None,'unknown':envelope.get('미확인') if envelope else None,'error':raw['content'] if response.isError else None})
        for label,amounts in [('zero',[0,0,0]),('too_small',[1,1,1]),('too_large',[4000000000,0,0]),('negative',[-1,1,2000000000]),('wrong_count',[1])]:
            args={'intake':base,'today':'2026-12-01','plans':[{'이름':label,'상속인_몫':amounts}]}
            response=await session.call_tool('inheritance_split_plans',args)
            dump('custom-plan-'+label+'.json',{'arguments':args,'response':response.model_dump(mode='json')})
    dump('adversarial-summary.json',summary)

if __name__=='__main__':
    upstream_comparison()
    vendor()
    variants()
    asyncio.run(adversarial())
    print('Independent verification artifacts written:',OUT)
