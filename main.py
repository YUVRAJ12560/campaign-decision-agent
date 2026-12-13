import argparse,base64,csv,datetime,getpass,json,os,sqlite3,time,urllib.request,urllib.error,concurrent.futures, pathlib, mimetypes, zipfile, threading
P=pathlib.Path; ROOT=P(__file__).resolve().parent.parent; DATA=ROOT/'dataset'; CODE=P(__file__).resolve().parent
J=lambda x:json.dumps(x,ensure_ascii=False,separators=(',',':'))
def load(t):
 with sqlite3.connect(DATA/(t+'.sqlite')) as c:
  c.row_factory=sqlite3.Row;return [dict(r) for r in c.execute('select * from '+t)]
T={}; lock=threading.Lock()
def evidence(q):
 cutoff=q['as_of']; scopes=[r for r in T['case_scopes'] if r['case_id']==q['case_id']]; ads=[r for r in T['ads'] if r['campaign_id']==q['campaign_id']]; aid={r['ad_id'] for r in ads}; sid={r['scope_id'] for r in scopes}; peer={r['ad_id'] for r in ads if r['ad_source']=='peer'}
 ds=[r for r in T['delivery_report'] if r['delivery_date']<=cutoff and (r['scope_id'] in sid or r['ad_id'] in peer and r['scope_id'] in PEER_SCOPES) and r['ad_id'] in aid]; did={r['delivery_id'] for r in ds}; scopes += [r for r in T['case_scopes'] if r['scope_id'] in {d['scope_id'] for d in ds}-sid]; e={'request':q,'brief':BRIEFS.get(q['campaign_id'],''),'scopes':scopes,'ads':[a for a in ads if a['ad_id'] in {d['ad_id'] for d in ds}], 'delivery_report':ds}
 for t in ['outcome_reports','secondary_reports','ab_tests','video_segment_metrics']:
  e[t]=[r for r in T[t] if r['delivery_id'] in did and r['reported_on']<=cutoff]
 e['ad_limits']=[r for r in T['ad_limits'] if r['scope_id'] in sid and r['reported_on']<=cutoff and r['effective_on']<=cutoff]
 return e

def latest(rows,key):
 out={}
 for r in sorted(rows,key=lambda r:r['reported_on']):out[key(r)]=r
 return list(out.values())
def candidates(e):
 q=e['request']; groups={}; scopes={r['scope_id']:r for r in e['scopes']}; ads={r['ad_id']:r for r in e['ads']}
 for d in e['delivery_report']:
  groups.setdefault((d['ad_id'],d['scope_id']),[]).append(d)
 out=[]
 for (a,s),ds in groups.items():
  ids={d['delivery_id'] for d in ds}; o=latest([r for r in e['outcome_reports'] if r['delivery_id'] in ids and r['event']==q['success_event'] and r['stage']=='outcome'],lambda r:r['delivery_id']); sec=latest([r for r in e['secondary_reports'] if r['delivery_id'] in ids and r['metric']==q['secondary_metric']],lambda r:r['delivery_id']); spend=sum(d['spend_usd'] for d in ds)
  def status(rows,k):return 'pending' if any(r[k] is None and r.get('settles_on') for r in rows) else 'unavailable' if not rows or any(r[k] is None for r in rows) else 'partial_window' if len(rows)<len(ds) else 'confirmed'
  ps=status(o,'count'); ss=status(sec,'numerator'); n=sum(r['count'] or 0 for r in o) if ps=='confirmed' else None; den=sum(r['denominator'] or 0 for r in sec); num=sum(r['numerator'] or 0 for r in sec); rate=100*num/den if ss=='confirmed' and den else None; lim=float(q['secondary_limit_pct']); op=q['secondary_operator']; meets=None if rate is None else rate<=lim if op=='<=' else rate>=lim if op=='>=' else rate<lim if op=='<' else rate>lim
  cpa=spend/n if n else None; cap=scopes[s]['max_spend_usd']; cap=float(cap) if cap is not None else 0; limits=[r for r in e['ad_limits'] if r['scope_id']==s and r['ad_id']==a]; limits=latest(limits,lambda r:r['reason']);
  for r in limits:
   if r['max_spend_usd'] is not None:cap=min(cap,r['max_spend_usd'])
   if r['remaining_capacity'] is not None and cpa is not None:cap=min(cap,r['remaining_capacity']*cpa)
  out.append(dict(ad_variant_id=a,scope={'scope_id':s},eligible=bool(scopes[s]['eligible']) and ads[a]['ad_source']=='campaign',cap_usd=round(cap,2),spend_usd=spend,qualifying_outcomes=n,cost_per_outcome=cpa,primary_status=ps,secondary={'name':q['secondary_metric'],'value':round(rate,4) if rate is not None else None,'unit':'percent','status':ss if rate is not None or ss!='confirmed' else 'unavailable','operator':op,'limit':lim,'meets_limit':meets},secondary_counts=[num,den],delivery_ids=sorted(ids)))
 return out
FIELDS=['case_id','allocations_json','unallocated_budget_usd','decision_metrics_json','creative_recommendations_json','comparisons_json','evidence_refs_json','rationale']
PROMPT='''You are a rigorous marketing decision agent. Return a single JSON object with the exact output fields specified in the guide. JSON fields must be arrays, not strings. Answer every specific question, with calculations and source IDs. Use only supplied cutoff evidence. Candidate summaries are computed from latest reports; inspect raw records for exceptions, alternative windows, pooling and question-specific definitions. Allocate to eligible campaign placements only, with confirmed qualifying outcomes and passing secondary limit, respecting scope total caps, ad limits and capacity. Rank by marginal qualifying outcomes per dollar or net contribution per dollar as appropriate; net value uses request-specific signed effective terms, not generic revenue. Do not spend on pending or unsupported placements. Compare full ads unless isolated change. For completed tests use actual IDs and both arms, counts and metrics. For proposed tests include decision rule, controls, both arms cost plus fees and reporting delay if requested. Use actual attached media for exact timestamp/image claims, do not invent details. Cite specific IDs. Explain counterfactuals, thresholds, forecasts and all requested calculations. Keep output concise but complete. Do not treat peer evidence as eligible. Do not use future reports.''' 
def call(parts,model,key):
 body={'contents':[{'role':'user','parts':parts}],'generationConfig':{'temperature':0.1,'responseMimeType':'application/json','maxOutputTokens':12000}}
 url='https://generativelanguage.googleapis.com/v1beta/models/'+model+':generateContent'; req=urllib.request.Request(url,data=J(body).encode(),headers={'Content-Type':'application/json','x-goog-api-key':key});
 for i in range(6):
  try:
   with urllib.request.urlopen(req,timeout=180) as f:r=json.load(f)
   txt=''.join(p.get('text','') for p in r['candidates'][0]['content']['parts'] if not p.get('thought'));return json.loads(txt),r.get('usageMetadata',{})
  except (urllib.error.HTTPError,urllib.error.URLError,TimeoutError,ValueError,KeyError,IndexError) as ex:
   if isinstance(ex,urllib.error.HTTPError) and ex.code not in (429,500,502,503,504):raise RuntimeError('Gemini HTTP '+str(ex.code)) from None
   if i==5:raise RuntimeError('Gemini request failed after retries: '+type(ex).__name__) from None
   time.sleep(min(60,2**(i+1)))
def validate(q,e,cs,r):
 errors=[]; cmap={(c['ad_variant_id'],c['scope']['scope_id']):c for c in cs}; totals={}; byscope={}; budget=float(q['budget_usd']); total=0
 for f in FIELDS:
  if f not in r:errors.append('missing '+f)
  elif f.endswith('_json') and (not isinstance(r[f],list) or any(not isinstance(x,dict) for x in r[f])):errors.append('invalid '+f)
 if errors:return errors
 if r['case_id']!=q['case_id']:errors.append('case ID mismatch')
 for a in r['allocations_json']:
  try:
   k=(a['ad_variant_id'],a['scope']['scope_id']); c=cmap[k]; v=float(a['allocation_usd']); total+=v; totals[k]=totals.get(k,0)+v; byscope[k[1]]=byscope.get(k[1],0)+v
   if not c['eligible'] or c['secondary']['meets_limit'] is not True or not c['qualifying_outcomes'] or v<=0:errors.append('unsupported allocation '+str(k))
   if totals[k]>c['cap_usd']+.011:errors.append('ad cap '+str(k))
  except (KeyError,TypeError,ValueError):errors.append('invalid allocation')
 for s in e['scopes']:
  if byscope.get(s['scope_id'],0)>(s['max_spend_usd'] or 0)+.011:errors.append('scope cap '+s['scope_id'])
 if total>budget+.011 or abs(float(r['unallocated_budget_usd'])+total-budget)>.011:errors.append('budget reconciliation')
 return errors

def run(q,args,key,folder):
 path=folder/(q['case_id']+'.json');
 if path.exists():return json.loads(path.read_text())
 e=evidence(q); cs=candidates(e)
 from offline import plan
 r=plan(q,e,cs)
 from local_model import refine
 r, model_trace, usage=refine(q,e,cs,r,args.model)
 errs=validate(q,e,cs,r)
 verdict={'verdict':'FAIL' if errs else 'PARTIAL','structural_checks':'FAIL' if errs else 'PASS','reason':errs or ['Budget, eligibility and candidate constraints passed; semantic, visual and request-specific checks not independently verified.']}
 trace={'case_id':q['case_id'],'model':args.model,'evidence':e,'computed_candidates':cs,'attempts':[{'output':r,'errors':errs}],'evaluation':verdict,'usage':usage,'local_model_trace':model_trace,'output':r};path.write_text(J(trace));return trace

def main():
 global T,BRIEFS,GUIDE,PEER_SCOPES
 p=argparse.ArgumentParser();p.add_argument('--model',default=os.getenv('OLLAMA_MODEL','qwen2.5:1.5b'));p.add_argument('--workers',type=int,default=3);p.add_argument('--sample',action='store_true');p.add_argument('--dry-run',action='store_true');p.add_argument('--limit',type=int);p.add_argument('--input-price',type=float);p.add_argument('--output-price',type=float);args=p.parse_args();T={x.stem:load(x.stem) for x in DATA.glob('*.sqlite')};PEER_SCOPES={s['scope_id'] for s in T['case_scopes'] if s['case_id'] is None};BRIEFS={};
 import re
 for f in (DATA/'campaign_briefs').glob('*.md'):
  text=f.read_text();m=re.search(r'campaign_\d+',text); 
  if m:BRIEFS[m.group()]=text
 GUIDE=(DATA/'output_json.md').read_text(); rows=list(csv.DictReader((DATA/('sample_marketing_requests.csv' if args.sample else 'marketing_requests.csv')).open()));rows=rows[:args.limit] if args.limit else rows
 if args.dry_run:
  for q in rows:e=evidence(q);candidates(e);assert e['brief'] and e['scopes'],q['case_id']
  print('Retrieved and computed candidates for',len(rows),'requests');return
 key=None;folder=CODE/'evaluation'/('hybrid_sample_traces' if args.sample else 'hybrid_scored_traces');folder.mkdir(parents=True,exist_ok=True);results={};fail=[]
 with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
  jobs={pool.submit(run,q,args,key,folder):q for q in rows}
  for f in concurrent.futures.as_completed(jobs):
   q=jobs[f]
   try:results[q['case_id']]=f.result();print(len(results),'/',len(rows),q['case_id'],flush=True)
   except Exception as ex:fail.append(q['case_id']);print('FAILED',q['case_id'],str(ex),flush=True)
 if fail:raise SystemExit('Incomplete run. Rerun same command to resume: '+str(fail))
 traces=[results[q['case_id']] for q in rows];dest=ROOT/('sample_generated.csv' if args.sample else 'output.csv');
 with dest.open('w',encoding='utf-8',newline='') as f:
  w=csv.DictWriter(f,fieldnames=FIELDS,lineterminator='\n');w.writeheader()
  for t in traces:w.writerow({k:J(t['output'][k]) if k.endswith('_json') else t['output'][k] for k in FIELDS})
 ev=CODE/'evaluation'; prefix='sample_' if args.sample else '';(ev/(prefix+'evaluation.md')).write_text('# Agent evaluation\n\n'+'\n'.join('- '+t['case_id']+': '+J(t['evaluation']) for t in traces)); us=[u for t in traces for u in t['usage']];inp=sum(u.get('promptTokenCount',0) for u in us);out=sum(u.get('candidatesTokenCount',0)+u.get('thoughtsTokenCount',0) for u in us);cost=0;(ev/(prefix+'usage_report.md')).write_text(f'# Local model usage\nModel: {args.model}\nCalls with returned usage: {len(us)}\nInput tokens: {inp}\nOutput and thinking tokens: {out}\nTotal: {inp+out}\nAverage per request: {(inp+out)/len(rows):.2f}\nEstimated USD: {cost}\nUSD per request: {cost/len(rows) if cost is not None else None}\nRates supplied by operator per million tokens. Failed calls without usage are excluded.\n');print('Generated',dest)
 if not args.sample and not args.limit:
  with zipfile.ZipFile(ROOT/'code.zip','w',zipfile.ZIP_DEFLATED) as z:
   for f in CODE.rglob('*'):
    if f.is_file() and not any(x in f.parts for x in ['__pycache__','hybrid_sample_traces']) and not f.name.startswith('sample_'):z.write(f,f.relative_to(CODE))
if __name__=='__main__':main()
