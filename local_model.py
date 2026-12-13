import json, urllib.request, re

def refine(q,e,cs,r,model):
    # Model selects a testable creative focus, not financial figures.
    ads=[{'id':a['ad_id'],'copy':str(a.get('ad_copy',''))[:180],'cta':a.get('cta')} for a in e['ads'] if a['ad_source']=='campaign']
    prompt='Read the marketing request and ad copy. Choose one relevant creative experiment. Return JSON only: {"ad_id":"ad ID from list","element":"CTA|opening|offer clarity|eligibility clarity","hypothesis":"short proposed change, not a factual claim"}. Never claim to have viewed media. No numbers or performance claims.\n'+json.dumps({'request':q['question'],'ads':ads},ensure_ascii=False)
    payload={'model':model,'prompt':prompt,'stream':False,'format':'json','options':{'temperature':0,'seed':42,'num_predict':100,'num_ctx':4096}}
    trace={'request':payload}; usage=[]
    try:
        req=urllib.request.Request('http://127.0.0.1:11434/api/generate',data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
        with urllib.request.urlopen(req,timeout=180) as f: response=json.load(f)
        trace['response']=response
        usage=[{'promptTokenCount':response.get('prompt_eval_count',0),'candidatesTokenCount':response.get('eval_count',0)}]
        x=json.loads(response['response']); a=next((a for a in ads if a['id']==x.get('ad_id')),None); h=x.get('hypothesis',''); element=x.get('element')
        if a and element in ['CTA','opening','offer clarity','eligibility clarity'] and isinstance(h,str) and 8<=len(h)<=240 and not re.search(r'\d|\b(?:proven|guaranteed|increased|decreased)\b',h,re.I):
            r['creative_recommendations_json'].append({'ad_variant_id':a['id'],'element':element,'proposed_change':'Proposed experiment (unverified hypothesis): '+h,'reference':'Catalog copy: '+a['copy']+'; CTA: '+str(a['cta'])})
            trace['accepted']=True
        else: trace['accepted']=False
    except Exception as exc: trace['error']=str(exc)
    return r,trace,usage
