#!/usr/bin/env python3
"""Check whether channel1 reached steady state by t=20: compare U/p between written times and track the outlet-column mean Ux."""
import re, os, csv
import numpy as np
HERE=os.path.dirname(os.path.abspath(__file__)); CASE=os.path.join(HERE,'..','cases','workspace','channel1')
def internal(path, vec):
    s=open(path).read(); s=s[s.index('// * * *'):]
    m=re.search(r'internalField\s+nonuniform\s+List<\w+>\s*(\d+)\s*\(', s)
    if not m:
        m=re.search(r'internalField\s+uniform\s+(\([^)]*\)|[-\d.eE+]+)', s)
        v=m.group(1)
        if vec: return np.tile(np.array([list(map(float,v.strip('()').split()))]),(1000,1))
        return np.full(1000,float(v))
    n=int(m.group(1)); rest=s[m.end():]
    if vec: return np.array([tuple(map(float,t.split())) for t in re.findall(r'\(([^()]*)\)', rest)[:n]])
    return np.array([float(x) for x in rest[:rest.index(')')].split()][:n])
src=open(os.path.join(HERE,'validate_channel.py')).read()
ns={}
ns['__file__']=os.path.join(HERE,'validate_channel.py'); exec(src.split("U, Ub = field")[0], ns)
C=ns['C']; xs=np.unique(np.round(C[:,0],6))
last=np.where(np.isclose(C[:,0],xs[-1]))[0]
first=np.where(np.isclose(C[:,0],xs[0]))[0]
U={t:internal(os.path.join(CASE,str(t),'U'),True) for t in range(0,21)}
P={t:internal(os.path.join(CASE,str(t),'p'),False) for t in range(0,21)}
rows=[]
for t in range(0,21):
    rows.append(dict(time=t, outlet_col_mean_Ux=float(U[t][last,0].mean()), outlet_col_max_Ux=float(U[t][last,0].max()),
        inlet_col_mean_Ux=float(U[t][first,0].mean()), global_max_Ux=float(U[t][:,0].max()),
        max_abs_dU_vs_prev_written=(float(np.abs(U[t]-U[t-1]).max()) if t>0 else None),
        max_abs_dp_vs_prev_written=(float(np.abs(P[t]-P[t-1]).max()) if t>0 else None)))
with open(os.path.join(HERE,'steadiness.csv'),'w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader(); [w.writerow(r) for r in rows]
for r in rows: print({k:(round(v,7) if isinstance(v,float) else v) for k,v in r.items()})
m=[r['outlet_col_mean_Ux'] for r in rows]
print('increments per 1 s of outlet mean:', [round(m[t]-m[t-1],6) for t in range(1,21)])
