#!/usr/bin/env python3
"""Pressure-driven (case1) channel analytics, computed on the box from the copied channel1 fields and mesh.
Reads ../cases/workspace/channel1 (and validation.json written there by the voice run's compare_to_analytical).
References:
  A) imposed-pressure fully developed value: U_mean = H^2*dp/(12*nu*L) = 1.53103/1.2 = 1.275858 (case.yaml analytic)
  B) the computed mean velocity at t = 20 (the run is NOT steady at t = 20; see steadiness.csv)
  C) design point U_mean = 1 (Re 100)
Also compares with the copied case0 fields (/workspace/uploads/case0_run_evidence)."""
import os, json, csv
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
CASE = os.path.join(HERE, '..', 'cases', 'workspace', 'channel1')
C0 = '/workspace/uploads/case0_run_evidence/cases/workspace/channel0'

def load(case):
    import re as _re
    src = open(os.path.join(HERE, 'validate_channel.py')).read()
    src = _re.sub(r"CASE = os\.path\.join\(HERE, '\.\.', 'cases', 'workspace', '[^']*'\)", 'CASE = ' + repr(case), src)
    assert repr(case) in src
    ns = {'__file__': os.path.join(HERE, 'validate_channel.py')}
    import io, contextlib
    with contextlib.redirect_stdout(io.StringIO()):
        exec(src, ns)
    return ns

n1 = load(CASE); n0 = load(C0)
H, L, nu, dp_imp = 1.0, 10.0, 0.01, 1.53103
Um_A = H**2 * dp_imp / (12 * nu * L)
out = {'imposed_dp': dp_imp, 'U_mean_from_imposed_dp_fully_developed': Um_A}

def profile_stats(ns, t, Um):
    C = ns['C']; xs = np.unique(np.round(ns['C'][:, 0], 6))
    U, _ = ns['field'](os.path.join(ns['CASE'], str(t), 'U'), True)
    idx = np.where(np.isclose(C[:, 0], xs[-1]))[0]; idx = idx[np.argsort(C[idx, 1])]
    y = C[idx, 1]; ux = U[idx, 0]
    mean = float(ux.mean())
    an = 1.5 * Um * (1 - (y / 0.5)**2)
    return dict(time=t, y=y.tolist(), Ux=ux.tolist(), Ux_max=float(ux.max()), U_mean=mean,
                ref_U_mean=Um, parabola_peak=1.5 * Um, Ux_max_over_parabola_peak=float(ux.max() / (1.5 * Um)),
                shape_ratio_max_over_mean=float(ux.max() / mean),
                parabola_at_cells=an.tolist(),
                max_abs_err=float(np.abs(ux - an).max()), max_abs_err_pct_of_peak=float(np.abs(ux - an).max() / (1.5 * Um) * 100),
                l2_rel_pct=float(np.sqrt(((ux - an)**2).sum() / (an**2).sum()) * 100))

s_t20 = profile_stats(n1, 20, None or 1.0)
Um_B = s_t20['U_mean']
out['t20_outlet_profile_vs_computed_mean'] = profile_stats(n1, 20, Um_B)
out['t20_outlet_profile_vs_imposed_dp_mean'] = profile_stats(n1, 20, Um_A)
out['t20_outlet_profile_vs_design_1'] = profile_stats(n1, 20, 1.0)
out['Re_H_computed_t20'] = Um_B * H / nu
out['Re_H_imposed'] = Um_A * H / nu

# pressure gradients (column-mean p)
def colmeans(ns, t):
    C = ns['C']; xs = np.unique(np.round(C[:, 0], 6))
    p, _ = ns['field'](os.path.join(ns['CASE'], str(t), 'p'), False)
    return xs, np.array([p[np.where(np.isclose(C[:, 0], x))[0]].mean() for x in xs])
xs, cm = colmeans(n1, 20)
fits = {}
for x0 in (0, 2, 5, 7, 8):
    m = xs >= x0
    s, b = np.polyfit(xs[m], cm[m], 1)
    fits[f'x_ge_{x0}'] = dict(slope=float(s), expected_for_computed_mean=float(-12 * nu * Um_B / H**2),
                              err_vs_computed_mean_pct=float((s - (-12 * nu * Um_B / H**2)) / (-12 * nu * Um_B / H**2) * 100),
                              expected_for_imposed_mean=float(-12 * nu * Um_A / H**2),
                              err_vs_imposed_mean_pct=float((s - (-12 * nu * Um_A / H**2)) / (-12 * nu * Um_A / H**2) * 100),
                              expected_for_design_1=float(-12 * nu * 1.0 / H**2))
out['t20_pressure_gradient_fits'] = fits
# local gradient per column interval
loc = [dict(x_mid=float((xs[i] + xs[i+1]) / 2), dpdx=float((cm[i+1] - cm[i]) / (xs[i+1] - xs[i]))) for i in range(len(xs) - 1)]
out['t20_local_gradient'] = loc
out['t20_column_mean_p'] = [[float(a), float(b)] for a, b in zip(xs, cm)]
out['t20_inlet_patch_p'] = 1.53103
out['t20_first_col_mean_p'] = float(cm[0]); out['t20_last_col_mean_p'] = float(cm[-1])
# inlet patch: fixedValue 1.53103; jump from inlet face to first cell column
out['t20_inlet_face_to_first_col_drop'] = 1.53103 - float(cm[0])

# time history of gradient and mean
hist = []
for t in range(1, 21):
    st = profile_stats(n1, t, 1.0)
    xs_t, cm_t = colmeans(n1, t)
    m = xs_t >= 5
    s5 = float(np.polyfit(xs_t[m], cm_t[m], 1)[0])
    hist.append(dict(time=t, outlet_mean_Ux=st['U_mean'], outlet_max_Ux=st['Ux_max'], shape_ratio=st['shape_ratio_max_over_mean'],
                     slope_x_ge_5=s5, slope_expected_for_current_mean=-12 * nu * st['U_mean'] / H**2,
                     first_col_mean_p=float(cm_t[0])))
out['history'] = hist

# steadiness extrapolation (geometric series of successive 1 s increments, last ratio)
st = list(csv.DictReader(open(os.path.join(HERE, 'steadiness.csv'))))
mm = [float(r['outlet_col_mean_Ux']) for r in st]
inc = [mm[t] - mm[t-1] for t in range(1, 21)]
ratio = inc[19] / inc[18]
out['steadiness_extrapolation'] = dict(note='Rough estimate only: assumes the per-second increment keeps shrinking by the last observed ratio.',
    last_increment_per_s=inc[19], last_ratio=ratio, remaining_increase=inc[19] * ratio / (1 - ratio),
    extrapolated_steady_outlet_mean=mm[20] + inc[19] * ratio / (1 - ratio))

# case0 comparison at t=20
c0 = profile_stats(n0, 20, 1.0)
xs0, cm0 = colmeans(n0, 20)
m = xs0 >= 5
out['case0_t20'] = dict(outlet_mean_Ux=c0['U_mean'], outlet_max_Ux=c0['Ux_max'], shape_ratio=c0['shape_ratio_max_over_mean'],
                        slope_x_ge_5=float(np.polyfit(xs0[m], cm0[m], 1)[0]), first_col_mean_p=float(cm0[0]), last_col_mean_p=float(cm0[-1]))
# profile shape comparison case1 vs case0 (normalised by own mean)
u1 = np.array(out['t20_outlet_profile_vs_computed_mean']['Ux']); u0 = np.array(c0['Ux'])
out['shape_compare_case1_vs_case0'] = dict(max_abs_diff_normalised=float(np.abs(u1 / u1.mean() - u0 / u0.mean()).max()),
                                           case1_norm=(u1 / u1.mean()).tolist(), case0_norm=(u0 / u0.mean()).tolist())
# discrete 10-cell solution shape
disc = np.array([50,130,190,230,250,250,230,190,130,50]) / 170
out['discrete_solution_shape_ratio_peak_over_mean'] = float(disc.max() / disc.mean())
out['discrete_solution_normalised'] = (disc / disc.mean()).tolist()

json.dump(out, open(os.path.join(HERE, 'pressure_driven_analysis.json'), 'w'), indent=2)
with open(os.path.join(HERE, 'outlet_profile_refs.csv'), 'w', newline='') as f:
    w = csv.writer(f); w.writerow(['y_m', 'Ux_case1_t20', 'parabola_computed_mean', 'parabola_imposed_dp_mean', 'parabola_design_1', 'Ux_case0_t20'])
    a = out['t20_outlet_profile_vs_computed_mean']; b = out['t20_outlet_profile_vs_imposed_dp_mean']; c = out['t20_outlet_profile_vs_design_1']
    for i in range(10): w.writerow([a['y'][i], a['Ux'][i], a['parabola_at_cells'][i], b['parabola_at_cells'][i], c['parabola_at_cells'][i], c0['Ux'][i]])
with open(os.path.join(HERE, 'history.csv'), 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(hist[0])); w.writeheader(); [w.writerow(h) for h in hist]

def show(d, keys): return {k: (round(d[k], 6) if isinstance(d[k], float) else d[k]) for k in keys}
K = ['Ux_max', 'U_mean', 'ref_U_mean', 'parabola_peak', 'Ux_max_over_parabola_peak', 'shape_ratio_max_over_mean', 'max_abs_err', 'max_abs_err_pct_of_peak', 'l2_rel_pct']
for k in ['t20_outlet_profile_vs_computed_mean', 't20_outlet_profile_vs_imposed_dp_mean', 't20_outlet_profile_vs_design_1']:
    print(k, show(out[k], K)); print('   Ux', [round(v, 6) for v in out[k]['Ux']]); print('   an', [round(v, 6) for v in out[k]['parabola_at_cells']])
print('Um_A', Um_A, 'Re computed', out['Re_H_computed_t20'])
for k, v in fits.items(): print(k, {kk: round(vv, 6) for kk, vv in v.items()})
print('first col p', cm[0], 'last col p', cm[-1], 'inlet face->first col drop', out['t20_inlet_face_to_first_col_drop'])
print('local grad:', [(round(d['x_mid'], 2), round(d['dpdx'], 5)) for d in loc if d['x_mid'] < 1.5 or d['x_mid'] > 4])
for h in hist: print({k: round(v, 6) for k, v in h.items()})
print(out['steadiness_extrapolation'])
print('case0', out['case0_t20'])
print('shape cmp', out['shape_compare_case1_vs_case0']['max_abs_diff_normalised'], 'disc peak/mean', out['discrete_solution_shape_ratio_peak_over_mean'])
