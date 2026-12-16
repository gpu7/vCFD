#!/usr/bin/env python3
"""Validate channel2 (T2 planar laminar channel) against planar Poiseuille analytics.
Reads only the copied case under ../cases/workspace/channel2. Writes validation.json and profile CSV here."""
import re, json, os, csv
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
CASE = os.path.join(HERE, '..', 'cases', 'workspace', 'channel2')
T = '108'

def body(path):
    s = open(path).read()
    s = s[s.index('// * * *'):]
    return s

def read_list(path):
    s = body(path)
    m = re.search(r'\n\s*(\d+)\s*\n\(', s)
    n = int(m.group(1))
    return s[m.end():], n

def points():
    b, n = read_list(os.path.join(CASE, 'constant/polyMesh/points'))
    pts = [tuple(map(float, t.split())) for t in re.findall(r'\(([^()]*)\)', b)[:n]]
    return np.array(pts)

def labellist(name):
    b, n = read_list(os.path.join(CASE, 'constant/polyMesh', name))
    return [int(x) for x in re.findall(r'-?\d+', b)[:n]]

def faces():
    b, n = read_list(os.path.join(CASE, 'constant/polyMesh/faces'))
    out = []
    for k, lst in re.findall(r'(\d+)\(([^()]*)\)', b)[:n]:
        out.append([int(x) for x in lst.split()])
    return out

def boundary():
    s = body(os.path.join(CASE, 'constant/polyMesh/boundary'))
    d = {}
    for name, blk in re.findall(r'(\w+)\s*\{([^}]*)\}', s):
        nf = re.search(r'nFaces\s+(\d+)', blk); sf = re.search(r'startFace\s+(\d+)', blk)
        if nf and sf: d[name] = (int(sf.group(1)), int(nf.group(1)))
    return d

def field(path, vec):
    s = body(path)
    internal = None
    m = re.search(r'internalField\s+nonuniform\s+List<(vector|scalar)>\s*(\d+)\s*\(', s)
    if m:
        n = int(m.group(2)); rest = s[m.end():]
        if vec:
            vals = [tuple(map(float, t.split())) for t in re.findall(r'\(([^()]*)\)', rest)[:n]]
        else:
            end = rest.index(')')
            vals = [float(x) for x in rest[:end].split()][:n]
        internal = np.array(vals)
    else:
        m = re.search(r'internalField\s+uniform\s+(\([^)]*\)|[-\d.eE+]+)', s)
        internal = m.group(1)
    bnd = {}
    bs = s[s.index('boundaryField'):]
    for name, blk in re.findall(r'(\w+)\s*\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}', bs):
        info = {'type': (re.search(r'type\s+(\S+?)\s*;', blk) or [None, None])[1]}
        mv = re.search(r'value\s+nonuniform\s+List<\w+>\s*(\d+)\s*\(', blk)
        if mv:
            nn = int(mv.group(1)); rest = blk[mv.end():]
            if vec:
                info['value'] = np.array([tuple(map(float, t.split())) for t in re.findall(r'\(([^()]*)\)', rest)[:nn]])
            else:
                end = rest.index(')'); info['value'] = np.array([float(x) for x in rest[:end].split()][:nn])
        else:
            mu = re.search(r'value\s+uniform\s+(\([^)]*\)|[-\d.eE+]+)', blk)
            if mu: info['uniform'] = mu.group(1)
        bnd[name] = info
    return internal, bnd

P = points(); F = faces(); own = labellist('owner'); nei = labellist('neighbour'); B = boundary()
nc = max(own) + 1
C = np.zeros((nc, 3))
for fi, f in enumerate(F):
    fc = P[f].mean(axis=0)
    C[own[fi]] += fc
    if fi < len(nei): C[nei[fi]] += fc
C /= 6.0  # hex: 6 faces

U, Ub = field(os.path.join(CASE, T, 'U'), True)
p, pb = field(os.path.join(CASE, T, 'p'), False)

H = 1.0; L = 10.0; nu = 0.01; Umean = 1.0
umax_an = 1.5 * Umean
dp_an = 12 * nu * L * Umean / H**2

def patch_vals(fld, fb, name, vec):
    sf, nf = B[name]
    info = fb.get(name, {})
    if 'value' in info: return np.asarray(info['value']), 'patch value'
    if 'uniform' in info and info['type'] == 'fixedValue':
        v = info['uniform']
        arr = np.array([list(map(float, v.strip('()').split()))] * nf) if vec else np.full(nf, float(v))
        return arr, 'uniform fixedValue'
    # zeroGradient etc: boundary value = owner cell value
    return fld[[own[i] for i in range(sf, sf + nf)]], f"{info.get('type')} -> owner cell value"

def patch_area_avg(vals, name):
    sf, nf = B[name]
    areas = []
    for i in range(sf, sf + nf):
        f = F[i]; pts = P[f]
        # planar quad area
        a = 0.5 * np.linalg.norm(np.cross(pts[2] - pts[0], pts[3] - pts[1]))
        areas.append(a)
    areas = np.array(areas)
    vals = np.asarray(vals)
    return (vals * (areas if vals.ndim == 1 else areas[:, None])).sum(axis=0) / areas.sum()

res = {}
xs = np.unique(np.round(C[:, 0], 6))

# profiles at each x station
stations = []
for x in xs:
    idx = np.where(np.isclose(C[:, 0], x))[0]
    idx = idx[np.argsort(C[idx, 1])]
    y = C[idx, 1]; ux = U[idx, 0]
    an = umax_an * (1 - (y / (H / 2))**2)
    err = np.abs(ux - an) / umax_an
    stations.append(dict(x=float(x), n=len(idx), ux_max=float(ux.max()), umean=float(ux.mean()),
                         max_abs_err_over_umax=float(err.max()), l2_rel=float(np.sqrt(((ux - an)**2).sum() / (an**2).sum()))))

# outlet patch profile
sf, nf = B['outlet']
of = list(range(sf, sf + nf))
oc = np.array([P[F[i]].mean(axis=0) for i in of])
ou, osrc = patch_vals(U, Ub, 'outlet', True)
ordr = np.argsort(oc[:, 1])
yo = oc[ordr, 1]; uxo = ou[ordr, 0]
ano = umax_an * (1 - (yo / (H / 2))**2)

# last interior column (x=9.95)
last = stations[-1]

# pressure
pin, pinsrc = patch_vals(p, pb, 'inlet', False)
pout, poutsrc = patch_vals(p, pb, 'outlet', False)
pin_avg = float(patch_area_avg(pin, 'inlet')); pout_avg = float(patch_area_avg(pout, 'outlet'))
# cell-centre column averages
def col_p(x):
    idx = np.where(np.isclose(C[:, 0], x))[0]; return float(p[idx].mean())
x_first, x_last = xs[0], xs[-1]
pc_first, pc_last = col_p(x_first), col_p(x_last)
# linear fit of column-mean p vs x over developed region x>=5
colmeans = np.array([[x, col_p(x)] for x in xs])
mask = colmeans[:, 0] >= 5
slope, icpt = np.polyfit(colmeans[mask, 0], colmeans[mask, 1], 1)

res['setup'] = dict(nCells=int(nc), x_stations=[float(x) for x in xs[:3]] + ['...'] + [float(xs[-1])],
                    y_centers=sorted(set(np.round(C[:, 1], 6).tolist())))
res['analytical'] = dict(u_max=umax_an, dp_kinematic_full_length=dp_an, dpdx=-dp_an / L,
                         profile='u(y) = 1.5*U*(1-(y/0.5)^2), U=1')
res['outlet_patch'] = dict(source=osrc, y=yo.tolist(), Ux=uxo.tolist(), analytical=ano.tolist(),
                           Ux_max=float(uxo.max()), Ux_max_err_pct=float((uxo.max() - umax_an) / umax_an * 100),
                           Umean=float(uxo.mean()),
                           max_abs_err=float(np.abs(uxo - ano).max()),
                           max_abs_err_pct_of_umax=float(np.abs(uxo - ano).max() / umax_an * 100))
res['last_cell_column'] = last
res['stations'] = stations
res['pressure'] = dict(inlet_patch_avg=pin_avg, inlet_source=pinsrc, outlet_patch_avg=pout_avg, outlet_source=poutsrc,
                       dp_patch=pin_avg - pout_avg, dp_patch_err_pct=(pin_avg - pout_avg - dp_an) / dp_an * 100,
                       first_col_x=float(x_first), first_col_mean_p=pc_first, last_col_x=float(x_last), last_col_mean_p=pc_last,
                       dp_cellcols=pc_first - pc_last, dp_analytic_between_cellcols=dp_an * (x_last - x_first) / L,
                       dp_cellcols_err_pct=((pc_first - pc_last) - dp_an * (x_last - x_first) / L) / (dp_an * (x_last - x_first) / L) * 100,
                       developed_slope_x_ge_5=float(slope), analytic_slope=-dp_an / L,
                       slope_err_pct=float((slope - (-dp_an / L)) / (-dp_an / L) * 100),
                       p_min=float(p.min()), p_max=float(p.max()), Ux_min=float(U[:, 0].min()), Ux_max=float(U[:, 0].max()),
                       Uy_absmax=float(np.abs(U[:, 1]).max()))
res['column_mean_p'] = colmeans.tolist()
json.dump(res, open(os.path.join(HERE, 'validation.json'), 'w'), indent=2)
with open(os.path.join(HERE, 'outlet_profile.csv'), 'w', newline='') as fh:
    w = csv.writer(fh); w.writerow(['y_m', 'Ux_outlet_patch', 'Ux_analytical'])
    for a, b_, c in zip(yo, uxo, ano): w.writerow([a, b_, c])
idx = np.where(np.isclose(C[:, 0], xs[-1]))[0]; idx = idx[np.argsort(C[idx, 1])]
with open(os.path.join(HERE, 'profile_x9.95_cells.csv'), 'w', newline='') as fh:
    w = csv.writer(fh); w.writerow(['y_m', 'Ux_cell', 'Ux_analytical', 'p_cell'])
    for i in idx: w.writerow([C[i, 1], U[i, 0], umax_an * (1 - (C[i, 1] / 0.5)**2), p[i]])
print(json.dumps({k: v for k, v in res.items() if k not in ('column_mean_p',)}, indent=1))
print('colmean p:', [(round(a,2), round(b_,5)) for a, b_ in colmeans.tolist()])
