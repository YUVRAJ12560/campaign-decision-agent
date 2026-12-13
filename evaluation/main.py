"""Review saved scored traces and summarize actual evaluation verdicts."""
import json,pathlib,collections
p=pathlib.Path(__file__).parent/'scored_traces'
rows=[json.loads(f.read_text()) for f in p.glob('*.json')]
print('Cases:',len(rows));print(collections.Counter(r['evaluation'].get('verdict','UNKNOWN') for r in rows))
for r in rows:
 if r['evaluation'].get('verdict')!='PASS':print(r['case_id'],r['evaluation'])
