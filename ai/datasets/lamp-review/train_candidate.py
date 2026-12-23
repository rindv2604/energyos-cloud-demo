"""Offline candidate only. Sequence ranges identify three runs in the frozen CSV."""
import csv,json,joblib,numpy as np
from pathlib import Path
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import OneClassSVM
root=Path(__file__).resolve().parent
with (root/'cloud.csv').open(encoding='utf-8-sig') as f:
 rows={int(r['sequence_no']):r for r in csv.DictReader(f) if r['boot_session']=='run1' and r['device_id']=='esp32-meter-02' and r['relay_on']=='1' and r['is_backfill']=='0'}
features=['power_w','current_a','pf','power_delta_w']
def sample(i):
 r=rows[i]
 return [float(r[k]) for k in features[:3]]+[round(float(r['power_w'])-float(rows[i-1]['power_w']),6)]
groups={'train':[*range(237,249),*range(260,267)],'holdout':list(range(270,279)),'unverified_low':list(range(9,113))}
X={k:np.array([sample(i) for i in ids]) for k,ids in groups.items()}
scale=StandardScaler().fit(X['train'])
scale.scale_=np.maximum(scale.scale_,[.4,.01,.04,5])
pipe=make_pipeline(scale,OneClassSVM(gamma=.12,nu=.03).fit(scale.transform(X['train'])))
path=root/'lamp18_candidate.joblib'
joblib.dump(dict(pipeline=pipe,features=features),path)
saved=joblib.load(path)['pipeline']
report=dict(model_name='One-Class SVM',status='UNVERIFIED - offline only',score_threshold=-.10,threshold_status="exploratory after inspecting groups, requires independent validation",features=features,train_samples=19,holdout_samples=9)
with (root/'scores.csv').open('w',newline='') as f:
 w=csv.writer(f);w.writerow(['group','sequence_no',*features,'score'])
 for k,x in X.items():
  scores=saved.decision_function(x)
  np.testing.assert_allclose(scores,pipe.decision_function(x))
  report[k]=dict(n=len(x),flags=int(sum(scores<report['score_threshold'])),minimum=float(scores.min()),maximum=float(scores.max()))
  for i,v,s in zip(groups[k],x,scores): w.writerow([k,i,*v,s])
print(report)
path.with_suffix('.metadata.json').write_text(json.dumps(report,indent=2))
# Compare thresholds descriptively only. No independent accuracy claim.
for threshold in [0,-.10,-.35]:
 print(threshold,{k:int(sum(saved.decision_function(x)<threshold)) for k,x in X.items()})
print('lower bound',-saved.named_steps['oneclasssvm'].offset_[0])
