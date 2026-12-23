from __future__ import annotations

import argparse
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from .app.ai import FEATURES


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap=argparse.ArgumentParser(); ap.add_argument('--csv'); ap.add_argument('--out',default='ai/legacy_models/isolation_forest.joblib'); args=ap.parse_args()
    if args.csv:
        frame=pd.read_csv(args.csv); missing=[x for x in FEATURES if x not in frame]
        if missing: raise SystemExit(f"CSV thiếu cột: {missing}")
        x=frame[FEATURES].astype(float).dropna().to_numpy()
    else:
        rng=np.random.default_rng(42); power=rng.normal(245,12,500); current=power/(230*.97); pf=rng.normal(.97,.012,500); delta=np.r_[0,np.diff(power)]
        x=np.c_[power,current,pf,delta]
    Path(args.out).parent.mkdir(parents=True,exist_ok=True)
    model=IsolationForest(n_estimators=200,contamination=0.03,random_state=42).fit(x); joblib.dump(model,args.out)
    print(f"Đã huấn luyện Isolation Forest từ {len(x)} mẫu -> {args.out}")


if __name__=='__main__': main()

