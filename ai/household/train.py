"""Run python ai/household/train.py <download-dir> from the repository root."""
from pathlib import Path
import sys, json, hashlib
from urllib.parse import quote
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import confusion_matrix
from sklearn.model_selection import LeaveOneGroupOut

HERE=Path(__file__).resolve().parent
DATA=Path(sys.argv[1])
KINDS={'Charger-Smartphone':'phone_charger','PC-Laptop':'laptop','PC-Desktop':'desktop',
       'WaterKettle':'kettle','Refrigerator':'fridge','ENERTALK':'rice_cooker'}
labels=list(KINDS.values())


def read_file(p):
    if p.suffix=='.csv':
        df=pd.read_csv(p,sep=';',header=None,usecols=[0,1],names=['ts','p'])
        sec=pd.to_datetime(df.ts,format='%d/%m/%Y %H:%M:%S',errors='coerce').astype('datetime64[s]').astype('int64')
    else:
        import fastparquet
        df=fastparquet.ParquetFile(str(p)).to_pandas(columns=["timestamp","active_power"]).rename(columns={"timestamp":"ts","active_power":"p"})
        sec=df.ts//1000
    # Last available instantaneous sample in each 5 s interval, allow one missing bucket for sparse tracebase only.
    df['t']=sec//5
    series=df.loc[(sec>0)&df.p.between(0,3500)].groupby('t').p.last()
    if p.suffix==".csv" and len(series) and series.index[-1]-series.index[0]<40000:
        series=series.reindex(range(series.index[0],series.index[-1]+1)).ffill(limit=1)
    t=series.index.to_numpy()
    if len(t)<5:return np.empty((0,5))
    w=np.lib.stride_tricks.sliding_window_view(series.to_numpy(),5)
    return w[(t[4:]-t[:-4]==4)&(w.min(axis=1)>=1)]


def prepare():
    parts=[]
    manifest=[]
    for p in sorted(DATA.glob('*__*.csv'))+sorted(DATA.glob('*rice-cooker.parquet.gzip')):
        family=p.name.split('__')[0] if p.suffix=='.csv' else 'ENERTALK'
        group=p.name.split('__')[1].split('_')[1] if family!='ENERTALK' else 'house'+p.name[:2]
        digest=hashlib.sha256(p.read_bytes()).hexdigest()
        cache=DATA/(digest+'.rf1.npy')
        if not cache.exists(): np.save(cache,read_file(p))
        w=np.floor(np.load(cache)+.5)
        if family == 'ENERTALK':
            src=json.loads((DATA/(p.name[:2]+'.json')).read_text('utf8'))
            source=dict(url=src['files'][0]['download_url'],doi=src['doi'],member=p.name.replace('_','/',2))
        else:
            source=dict(url='https://raw.githubusercontent.com/areinhardt/tracebase/master/complete/'+quote(p.name.replace('__','/',1)))
        manifest.append(dict(name=p.name,group=group,sha256=digest,windows=len(w),**source))
        if len(w):
            frame=pd.DataFrame(w)
            frame['group']=group
            frame['kind']=KINDS[family]
            parts.append(frame)
    d=pd.concat(parts,ignore_index=True)
    return d,manifest


def fit(x,y,groups):
    weights=np.zeros(len(y))
    for c in np.unique(y):
        gs=np.unique(groups[y==c])
        for g in gs:
            mask=(groups==g)&(y==c)
            active=x[:,0]>= [1,8,30,300,35,200][c]
            for mode in (active,~active):
                part=mask & mode
                if part.any():
                    weights[part]=1/(len(gs)*part.sum()*(2 if active[mask].any() and not active[mask].all() else 1))
    return RandomForestClassifier(n_estimators=7,max_depth=7,min_samples_leaf=6,
        max_features=4,random_state=42,n_jobs=1).fit(x,y,sample_weight=weights)


def export(model):
    trees=[]
    for estimator in model.estimators_:
        t=estimator.tree_
        nodes=[]
        for i,left in enumerate(t.children_left):
            if left<0:
                v=t.value[i,0]
                nodes.append([int(z) for z in np.rint(100*v/v.sum())])
            else:
                nodes.append([int(t.feature[i]),round(float(t.threshold[i]),5),int(left),int(t.children_right[i])])
        trees.append(nodes)
    return trees


def packed(tree):
    import struct
    return b''.join(struct.pack('<BfBB',*n) if len(n)==4 else bytes([255]+n) for n in tree)


def main():
    d,manifest=prepare()
    print(d.groupby('kind').agg({'group':['nunique','size'],0:['min','median','max']}))
    # Bound each meter's contribution and reduce overlap.
    d=pd.concat([g.iloc[::5].sample(n=min(400,len(g.iloc[::5])),random_state=42)
                 for _,g in d.groupby(['kind','group'])])
    w=d[list(range(5))].to_numpy()
    avg=w.mean(1)
    span=np.ptp(w,axis=1)
    delta=np.abs(np.diff(w,axis=1)).mean(1)
    x=np.column_stack([avg,w.min(1),w.max(1),span,delta,w[:,4]-w[:,0],span/avg,delta/avg])
    y=np.array([labels.index(k) for k in d.kind])
    groups=d.group.to_numpy()
    pred=np.zeros((len(y),6))
    active=avg>=np.array([1,8,30,300,35,200])[y]
    def predict(trees,row):
        score=np.zeros(6)
        for tree in trees:
            node=tree[0]
            while len(node)==4:
                i,v,l,r=node
                node=tree[l if row[i]<=v else r]
            score+=node
        return score/(100*len(trees))
    for train,test in LeaveOneGroupOut().split(x,y,groups):

        assert len(set(y[train]))==6
        forest=export(fit(x[train],y[train],groups[train]))
        pred[test]=[predict(forest,x[i]) for i in test]
    model=fit(x,y,groups)
    trees=export(model)
    report=dict(labels=labels,training=len(y),groups=len(set(groups)))
    for key,mask in [('all',y>=0),('active',active)]:
        keep=mask & (pred.max(1)>=.80)
        guess=pred.argmax(1)
        report[key]=dict(n=int(mask.sum()),accepted=int(keep.sum()),
            accuracy=float(np.mean(guess[mask]==y[mask])),
            coverage=float(keep.sum()/mask.sum()),precision=float(np.mean(guess[keep]==y[keep])),
            accepted_matrix=confusion_matrix(y[keep],guess[keep],labels=range(6)).tolist())
        print(key,report[key])
    reference=tuple(int(np.ceil(np.percentile(avg[active & (y==i)],95))) for i in range(6))
    report['reference_w']=reference
    print(reference)
    for name,obj in [('manifest',manifest),('report',report)]:
        (HERE/(name+'.json')).write_text(json.dumps(obj,indent=2)+'\n',encoding='utf8')
    p=HERE.parents[1]/'firmware/micropython/main.py'
    s=p.read_text('utf8')
    marker='# BEGIN HOUSEHOLD RF'
    end='# END HOUSEHOLD RF'
    block=marker+'\nRF_LABELS = '+repr(tuple(labels))+'\nRF_REFERENCE = '+repr(reference)+"\nRF_FILE = 'rf1.bin'\n"+end
    (p.parent/'rf1.bin').write_bytes(b''.join(bytes([len(t)])+packed(t) for t in trees))
    if marker in s:
        s=s[:s.index(marker)]+block+s[s.index(end)+len(end):]
    else:
        s=s.replace('profile_file = ',block+'\nprofile_file = ',1)
    p.write_text(s,'utf8')


if __name__=='__main__':
    main()
