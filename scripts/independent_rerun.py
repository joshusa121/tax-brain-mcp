"""실행 전 비공개 원본 프로젝트와 개발 저장소의 과거 Git 이력이 필요하다; 공개본 단일 커밋만으로는 실행할 수 없다.

Independent follow-up audit; preserve every first-round artifact."""
import asyncio
from copy import deepcopy
from datetime import date
import hashlib
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import independent_verify as prior
from scripts.verify_clients import TOOL_NAMES, example
from tax_brain_mcp import server
from tax_brain_mcp.envelope import EvidenceEnvelope
from tax_brain_mcp.inheritance.schema import Intake
from tax_brain_mcp.inheritance.plans import heirs_of
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

OUT=ROOT/'docs/verify/2026-12-01-independent-rerun'
OUT.mkdir(exist_ok=True)
prior.OUT=OUT
dump=prior.dump
BASE={'상속개시일':'2025-10-01','금융재산':2000000000,'상속인':{'배우자':True,'자녀수':2}}

def numbers(x,path=''):
    if isinstance(x,dict):
        return {p:v for k,c in x.items() for p,v in numbers(c,path+'/'+k).items()}
    if isinstance(x,list):
        return {p:v for k,c in enumerate(x) for p,v in numbers(c,path+'/'+str(k)).items()}
    return {path:x} if isinstance(x,(int,float)) and not isinstance(x,bool) else {}

def exact_sum_plans():
    summary=[]
    for idx in [0,1,2]:
        path=sorted((ROOT/'docs/examples').glob('*.입력.json'))[idx]
        data,today,_=example(path)
        obj=Intake.model_validate(data)
        count=len(heirs_of(obj))
        net=obj.분할가능_순재산
        amounts=[net//count]*(count-1)+[net-(net//count)*(count-1)]
        plan=[{'이름':'독립 합계 검증','상속인_몫':amounts}]
        old=prior.original_plans(prior.OriginalIntake.model_validate(data),plan,today=date.fromisoformat(today))
        new=server.inheritance_split_plans(data,plan,today=today)['결과']
        diff=prior.differences(numbers(old),numbers(new))
        dump(f'valid-custom-{idx+1:02}.json',{'input':data,'plans':plan,'original':old,'new':new,'numeric_differences':diff})
        summary.append({'example':idx+1,'expected_sum':net,'actual_sum':sum(amounts),'numeric_differences':diff})
    data,_,_=example(sorted((ROOT/'docs/examples').glob('04*.입력.json'))[0])
    dump('distributable-sums.json',{'example04':Intake.model_validate(data).분할가능_순재산,'simple20':Intake.model_validate(BASE).분할가능_순재산})
    dump('valid-custom-summary.json',summary)

async def extra_errors():
    summary=[]
    requests=[]
    for label,change in [
        ('nested_heirs',{'상속인':{'배우자':True,'자녀수':2,'자녀수수':2}}),
        ('nested_property',{'부동산':[{'가액':1000000,'담보채무액':2}]}),
        ('nested_gift',{'사전증여':{'그외에_5년':1}}),
        ('nested_share',{'상속인별':[{'구분':'배우자','상속재산_취득액':1995000000,'금액':1}]}),
        ('nonresident',{'거주자':False}),
        ('zero_estate',{'금융재산':0}),
    ]:
        for tool in TOOL_NAMES:
            args={'intake':{**BASE,**change}}
            if tool!='inheritance_intake': args['today']='2026-12-01'
            requests.append((label,tool,args))
    for label,p in [('unknown_plan',{'상속인_몫액':[1,1,1]}),('negative_spouse',{'배우자_실제상속액':-1}),
                    ('sum_low',{'상속인_몫':[1,1,1]}),('sum_high',{'상속인_몫':[4000000000,0,0]}),
                    ('wrong_count',{'상속인_몫':[2000000000]})]:
        for resident in [True,False]:
            requests.append((label+('-resident' if resident else '-nonresident'),'inheritance_split_plans',
                             {'intake':{**BASE,'거주자':resident},'plans':[p],'today':'2026-12-01'}))
    params=StdioServerParameters(command=sys.executable,args=['-m','tax_brain_mcp.server'],cwd=str(ROOT),env={'PYTHONIOENCODING':'utf-8'})
    async with stdio_client(params) as (r,w):
      async with ClientSession(r,w) as session:
        await session.initialize()
        for label,tool,args in requests:
            response=await session.call_tool(tool,args)
            envelope=None
            if not response.isError:
                envelope=response.structuredContent or json.loads(response.content[0].text)
                EvidenceEnvelope.model_validate(envelope)
            dump(f'extra-{label}-{tool}.json',{'arguments':args,'response':response.model_dump(mode='json')})
            summary.append({'case':label,'tool':tool,'isError':response.isError,
                            'envelope_error':envelope['결과'].get('오류') if envelope else None,
                            'evidence_count':len(envelope['근거']) if envelope else None,
                            'dates':envelope['기준일'] if envelope else None,
                            'message':response.content[0].text if response.isError else None})
    dump('extra-error-summary.json',summary)

def wording():
    data,_,_=example(sorted((ROOT/'docs/examples').glob('04*.입력.json'))[0])
    summary=[]
    for day in ['2024-04-24','2024-04-25','2025-12-31','2026-01-01','2026-03-16','2026-03-17']:
        case={**data,'상속개시일':day}
        review=server.inheritance_review(case,today=day,markdown=False)
        old_review=prior.original_report(prior.OriginalIntake.model_validate(case),today=date.fromisoformat(day))
        plans=server.inheritance_split_plans({**BASE,'상속개시일':day},today=day)
        intake=server.inheritance_intake({'상속개시일':day})
        checks={x['id']:x['내용'] for x in review['결과']['점검'] if x['id'] in ['R09','R17']}
        old_checks={x['id']:x['내용'] for x in old_review['점검'] if x['id'] in ['R09','R17']}
        claims=[x['내용'] for x in plans['결과']['확인'] if '유류분에 미달' in x['제목']]
        selected=[x for e in [review,plans,intake] for x in e['근거'] if (x['법령'],x['조항']) in [('민법','제1001조'),('민법','제1115조 ①'),('민법','제1008조'),('상속세 및 증여세법','제3조의2 ②')]]
        row={'date':day,'review_wording':checks,'original_review_wording':old_checks,'claims':claims,
             'compensation_locations':{k:('보상 증여 제외 규정은 반영하지 않음' in v) for k,v in [('assumptions',plans['결과']['가정']),('result_excluded',plans['결과']['미반영']),('envelope_excluded',plans['미반영'])]},
             'schema_description':intake['결과']['스키마']['$defs']['Heirs']['properties']['세대생략_상속액']['description'],
             'selected_citations':selected}
        summary.append(row)
        dump(f'wording-{day}.json',{'input':case,'review':review,'plans':plans,'intake':intake})
    dump('wording-summary.json',summary)

def test_audit():
    diff=subprocess.check_output(['git','diff','--unified=0','ed45536..HEAD','--','tests/'],cwd=ROOT).decode('utf-8')
    prior.REDACTOR.write_text(OUT/'tests.diff', diff)
    original=[]
    for p in sorted((prior.UPSTREAM/'tests').glob('*.py')):
        local=ROOT/'tests'/p.name
        if local.exists():
            changed=subprocess.check_output(['git','diff','ed45536..HEAD','--',str(local.relative_to(ROOT))],cwd=ROOT).decode('utf-8')
            original.append({'file':p.name,'changed_since_ed45536':bool(changed),'diff':changed})
    dump('original-test-changes.json',original)
    markers=[]
    for p in (ROOT/'tests').glob('*.py'):
        for n,line in enumerate(p.read_text(encoding='utf-8').splitlines(),1):
            if any(s in line for s in ['pytest.skip','pytest.mark.skip','pytest.mark.xfail','pytest.xfail','unittest.skip']):
                markers.append({'file':p.name,'line':n,'text':line})
    dump('skip-xfail-markers.json',markers)
    law=ROOT/'docs/verify/2026-12-01-law-recheck.md'
    text=law.read_text(encoding='utf-8')
    selected=[line for line in text.splitlines() if line.startswith('| [') and any(s in line for s in ['민법 제1001조 전체','민법 제1008조 전체','민법 제1115조 전체','상증법 제3조의2'])]
    dump('law-recheck-reference.json',{'file':str(law),'sha256':hashlib.sha256(law.read_bytes()).hexdigest(),'table2_rows':selected})

def compare_old_matrix():
    old=json.loads((ROOT/'tests/fixtures/independent/adversarial-summary.json').read_text(encoding='utf-8'))
    new=json.loads((OUT/'adversarial-summary.json').read_text(encoding='utf-8'))
    dump('matrix-comparison.json',[{'case':a['case'],'tool':a['tool'],'old_isError':a['isError'],'new_isError':b['isError'],'old_evidence':a['evidence_count'],'new_evidence':b['evidence_count']} for a,b in zip(old,new)])

if __name__=='__main__':
    prior.upstream_comparison()
    prior.vendor()
    prior.variants()
    asyncio.run(prior.adversarial())
    asyncio.run(extra_errors())
    exact_sum_plans()
    wording()
    test_audit()
    compare_old_matrix()
    print('Independent rerun saved to',OUT)
