import re

def plan(q,e,cs):
 budget=float(q['budget_usd']); left=budget; alloc=[]; metrics=[]; refs={}; comparisons=[]; creative=[]; objective=q['objective']; question=q['question']; scopes={s['scope_id']:s for s in e['scopes']}; ads={a['ad_id']:a for a in e['ads']}; room={s:float(v['max_spend_usd'] or 0) for s,v in scopes.items()}
 terms={a:float(v) for v,a in re.findall(r'\$(\d+(?:\.\d+)?) per qualifying unit for (ad_\d+)',question)}
 def value(c):
  a=c['ad_variant_id']; return terms.get(a,float(q['outcome_value_usd'] or 0)-float(q['incentive_cost_usd'] or 0))
 def score(c):
  p=c['cost_per_outcome']; return (value(c)/p-1 if objective=='net_value' else 1/p) if p else -1e20
 minimum=re.search(r'at least (\d+) confirmed outcomes',question,re.I); minimum=int(minimum.group(1)) if minimum else 1
 for c in sorted(cs,key=score,reverse=True):
  a=c['ad_variant_id']; s=c['scope']['scope_id']; n=c['qualifying_outcomes']; p=c['cost_per_outcome']; v=p if objective=='cost_per_outcome' else n if objective!='net_value' else (n*value(c)-c['spend_usd'] if n is not None else None)
  metrics.append({'ad_variant_id':a,'scope':c['scope'],'primary':{'name':objective,'value':round(v,4) if v is not None else None,'unit':'USD' if objective in ('cost_per_outcome','net_value') else 'count','status':c['primary_status']},'secondary':c['secondary'],'historical_spend_usd':c['spend_usd'],'qualifying_outcomes':n})
  if c['eligible'] and n is not None and n>=minimum and c['secondary']['meets_limit'] is True and score(c)>0:
   amount=max(0,int(min(left,room[s],c['cap_usd'])*100+1e-7)/100)
   if amount:alloc.append({'ad_variant_id':a,'scope':c['scope'],'allocation_usd':amount});left=round(left-amount,2);room[s]-=amount;creative.append({'ad_variant_id':a,'element':'copy and CTA','proposed_change':'Retain the current full creative for rollout; individual creative effects require an isolated test.','reference':str(ads[a]['ad_copy'] or '')+' CTA: '+str(ads[a]['cta'] or '')})
  refs[a]='Catalog copy and CTA; '+ads[a]['ad_source'];refs[s]='Scope eligibility and spending ceiling'
 for t in ['delivery_report','outcome_reports','secondary_reports','ad_limits','video_segment_metrics']:
  for r in e[t]:
   k=next((r[x] for x in ['report_id','limit_id','segment_report_id','delivery_id'] if x in r),None);refs[k]=t+' record: '+str({x:r[x] for x in r if x not in ('measurement_definition',)})
 from main import latest
 for test in sorted({r['comparison_id'] for r in e['ab_tests']}):
  rows=[r for r in e['ab_tests'] if r['comparison_id']==test]; arms=[]; findings=[]
  for arm in sorted({r['arm_id'] for r in rows}):
   ids={r['delivery_id'] for r in rows if r['arm_id']==arm}; arms.append(arm); ds=[d for d in e['delivery_report'] if d['delivery_id'] in ids]; spend=sum(d['spend_usd'] for d in ds); oo=latest([r for r in e['outcome_reports'] if r['delivery_id'] in ids and r['event']==q['success_event'] and r['stage']=='outcome'],lambda r:r['delivery_id']); ss=latest([r for r in e['secondary_reports'] if r['delivery_id'] in ids and r['metric']==q['secondary_metric']],lambda r:r['delivery_id']); n=sum(r['count'] for r in oo) if len(oo)==len(ids) and all(r['count'] is not None for r in oo) else None; den=sum(r['denominator'] or 0 for r in ss); num=sum(r['numerator'] or 0 for r in ss); rate=100*num/den if den and len(ss)==len(ids) and all(r['numerator'] is not None for r in ss) else None; findings.append(f'{arm}: {sorted(ids)}, spend ${spend}, outcomes {n}, CPA {round(spend/n,3) if n else None}, secondary {num}/{den} = {rate}%; limit {q["secondary_operator"]}{q["secondary_limit_pct"]}%.')
  comparisons.append({'status':'analyzed','comparison_id':test,'arms':arms,'varied':list(dict.fromkeys(r['changed_element'] for r in rows)),'held_fixed':list(dict.fromkeys(r['held_fixed'] for r in rows)),'finding':' '.join(findings)+' Attribute results to the full arms unless a single change was isolated.'});refs[test]='Recorded comparison design and arm membership'
 if re.search(r'\b(test|compare|experiment)\b',question,re.I):
  comparisons.append({'status':'proposed','comparison_id':None,'arms':['current creative','same creative with revised CTA'],'varied':['CTA wording only'],'held_fixed':['audience','placement','offer','delivery window','spend per arm'],'decision_rule':f'Switch only if {objective} improves and {q["secondary_metric"]} {q["secondary_operator"]} {q["secondary_limit_pct"]}% after both arms settle.'})
 return dict(case_id=q['case_id'],allocations_json=alloc,unallocated_budget_usd=round(left,2),decision_metrics_json=metrics,creative_recommendations_json=creative,comparisons_json=comparisons,evidence_refs_json=[{'source_id':k,'detail':v} for k,v in refs.items() if k],rationale=f'Rank eligible placements by historical {objective} efficiency; require confirmed qualifying outcomes (minimum {minimum}) and passing secondary limit. Allocate ${budget-left:.2f} within scope and ad caps; leave ${left:.2f} unsupported or unused. Historical efficiency is not a guaranteed forecast. Visual and request-specific interpretation require further review.')
