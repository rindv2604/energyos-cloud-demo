from pathlib import Path
import csv,os,json,joblib,datetime
from sklearn.svm import OneClassSVM
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
import numpy as np
rows=list(csv.DictReader(open(Path(__file__).parent/'datasets/lamp-pzem-pilot.csv',encoding='utf-8-sig')))
fields=['power_w','current_a','pf','power_delta_w']
data=[]
for a,b in zip(rows,rows[1:]):
 if a['relay_on']==b['relay_on']=='1' and b['is_backfill']=='0' and b['device_id']=='esp32-meter-02' and a['boot_session']==b['boot_session']:
  data.append([float(b[k]) for k in fields[:3]]+[float(b['power_w'])-float(a['power_w'])])
x=np.array(data)
train=x[:-10]
scale=StandardScaler().fit(train)
scale.scale_=np.maximum(scale.scale_,[.4,.01,.04,5])
model=make_pipeline(scale,OneClassSVM(gamma=.12,nu=.03).fit(scale.transform(train)))
print(len(x),x.min(0),x.max(0),model.decision_function(x).min(),model.decision_function(x[-10:]))
print(model.decision_function([[5,.079,.28,5],[10,.16,.28,0],[0,0,0,0],[5,.078,.27,0]]))
p=Path(__file__).parent/'legacy_models/device_profiles/light.joblib'
p.parent.mkdir(exist_ok=True,parents=True)
joblib.dump({'pipeline':model,'features':fields},p)
p.with_suffix('.metadata.json').write_text(json.dumps(dict(model_name='One-Class SVM',created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),features=fields,train_samples=len(train),holdout_samples=10,score_threshold=-.35)),encoding='utf8')
