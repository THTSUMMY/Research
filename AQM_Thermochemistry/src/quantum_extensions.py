"""Spin-resolved CI contractions and molecular statistical mechanics."""
from __future__ import annotations

import math
import numpy as np
from numba import njit
from scipy.special import xlogy
from nuclear_thermochem import (
    AMU_KG as AMU_TO_KG, K_B as KB_SI, N_A as NA, P_STD as P_STD_PA,
    H_PLANCK, HARTREE_TO_CM1, HARTREE_TO_KJMOL, BOHR_ANG as BOHR_TO_ANG,
    R_GAS, _partition_thermo, _require_positive, translational_entropy,
)


def compute_noons_and_entanglement(rdm1_act, n_core_orbitals=0):
    """Natural-orbital occupation numbers and single-orbital entanglement entropy.

    For a pure two-electron singlet in the paired natural basis, p(2)=n/2 and
    p(0)=1-n/2 so S_vN = -sum_i [p_i ln p_i + (1-p_i) ln(1-p_i)] is exact.
    For larger even-electron active spaces it provides the paired 1-RDM
    correlation entropy diagnostic.
    """
    d = np.asarray(rdm1_act, float)
    tr = float(d.trace()) if d.ndim == 2 and d.shape[0] == d.shape[1] else -1.0
    n_elec_round = round(tr)
    if (d.ndim != 2 or d.shape[0] != d.shape[1] or not np.isfinite(d).all()
            or not np.allclose(d, d.T, atol=1e-9, rtol=0)
            or n_elec_round < 2 or n_elec_round % 2 != 0 or abs(tr - n_elec_round) > 1e-7
            or int(n_core_orbitals) != n_core_orbitals
            or n_core_orbitals < 0):
        raise ValueError("Expected a real symmetric even-electron 1-RDM and integer core count")
    n = np.linalg.eigvalsh(d)[::-1]
    if n.min() < -1e-7 or n.max() > 2+1e-7:
        raise ValueError("Unphysical occupation numbers")
    n = np.clip(n, 0, 2)
    p = n/2
    s = -xlogy(p, p) - xlogy(1-p, 1-p)
    ihomo = max(0, n_elec_round // 2 - 1)
    return dict(noons_active=n, noons_full=np.r_[np.full(int(n_core_orbitals), 2.), n],
                orbital_entropies=s, S_vN=float(s.sum()), n_homo=float(n[ihomo]),
                n_lumo=float(n[ihomo + 1]) if len(n) > ihomo + 1 else None)


@njit(cache=True)
def _det_index_2e(a, b, norb):
    if not 0 <= a < b < norb:
        raise ValueError("Invalid orbital pair")
    return a*(2*norb-a-1)//2 + b-a-1


@njit(cache=True)
def _get_first_orbitals(idx, norb):
    for a in range(norb-1):
        if 0 <= idx < norb-a-1:
            return a, a+1+idx
        idx -= norb-a-1
    raise ValueError("Invalid string index")


@njit(cache=True)
def _build_address_single_2e(norb):
    """Signed a†_p a_q transitions, including number operators."""
    src = np.full((norb, norb, norb-1), -1, np.int64)
    dst = src.copy()
    ph = np.zeros(src.shape)
    count = np.zeros((norb, norb), np.int64)
    for r in range(norb*(norb-1)//2):
        a, b = _get_first_orbitals(r, norb)
        for q, other in ((a, b), (b, a)):
            for p in range(norb):
                if p == other:
                    continue
                k = count[p,q]
                src[p,q,k] = r
                dst[p,q,k] = _det_index_2e(min(p,other), max(p,other), norb)
                ph[p,q,k] = 1. if (p < other) == (q < other) else -1.
                count[p,q] += 1
    return src, dst, ph, count


def davidson(action, diag, initial, tol=1e-10, max_iter=120, max_subspace=26):
    """Lowest Ritz pair with diagonal preconditioning and thick restart."""
    if tol <= 0 or not np.isfinite(tol) or max_iter < 1 or max_subspace < 3:
        raise ValueError("Invalid Davidson controls")
    diag = diag.ravel()
    V = np.empty((max_subspace, diag.size))
    W = np.empty_like(V)
    proj = np.empty((max_subspace, max_subspace))
    k = 0
    v = initial.ravel()/np.linalg.norm(initial)
    for it in range(1, max_iter+1):
        V[k] = v
        W[k] = action(v).ravel()
        proj[k,:k+1] = proj[:k+1,k] = V[:k+1] @ W[k]
        k += 1
        es, u = np.linalg.eigh(proj[:k,:k])
        c, sigma = u[:,0] @ V[:k], u[:,0] @ W[:k]
        r = sigma - es[0]*c
        res = np.linalg.norm(r)
        if res < tol:
            return float(es[0]), c, sigma, float(res), it
        if k == max_subspace:
            keep = min(4, k//2)
            V[:keep] = u[:,:keep].T @ V[:k]
            W[:keep] = u[:,:keep].T @ W[:k]
            proj[:keep,:keep] = np.diag(es[:keep])
            k = keep
        v = r / np.maximum(diag-es[0], 1e-5)
        for _ in range(2):
            v -= (V[:k] @ v) @ V[:k]
        norm = np.linalg.norm(v)
        if norm < 1e-16:
            break
        v /= norm
    raise RuntimeError(f"Davidson did not converge in {it} iterations (residual {res:.3e})")


def _pair_operator(h, g, nb):
    """2 alpha + 1 or 2 beta. Expand each like-spin pair antisymmetrically.

    A is the exact two-like-spin Hamiltonian on i<j. A single opposite-spin
    interaction (ik|jl in interleaved indices) acts on the first electron of
    each spin. Antisymmetrizing its output recovers all cross-spin pairs.
    Only O(M^4) storage, including the pair-pair Coulomb contraction.
    """
    n = len(h)
    i,j = np.triu_indices(n,1)
    m = len(i)
    x,y = i[:,None], j[:,None]
    A = (h[x,i]*(y==j) + h[y,j]*(x==i) - h[x,j]*(y==i) - h[y,i]*(x==j)
         + g[x,i,y,j] - g[x,j,y,i])
    B = A if nb == 2 else h
    J = np.einsum('iijj->ij', g)
    cross = J[i]+J[j]
    diag = A.diagonal()[:,None]+B.diagonal()+(cross[:,i]+cross[:,j] if nb==2 else cross)
    G = np.ascontiguousarray(g.transpose(0,2,1,3)).reshape(n*n,n*n)
    idx = np.zeros((n,n),int)
    idx[i,j] = idx[j,i] = np.arange(m)
    sign = np.sign(np.arange(n)[None,:]-np.arange(n)[:,None])

    def expand(c):
        a = c.reshape(diag.shape)[idx]*sign[:,:,None]
        if nb == 2:
            a = a[:,:,idx]*sign
        return a

    def action(v):
        c = v.reshape(diag.shape)
        a = expand(c)
        w = (G @ a.swapaxes(1,2).reshape(n*n,-1)).reshape(a.shape).swapaxes(1,2)
        t = w[i,j]-w[j,i]
        if nb == 2:
            t = t[:,i,j]-t[:,j,i]
        return A @ c + c @ B.T + t

    def density(c):
        a = expand(c)
        d = a.reshape(n,-1)
        b = a.reshape(n*n,-1) if nb == 1 else a.transpose(2,3,0,1).reshape(n,-1)
        return (d @ d.T + .5*(b.T @ b)) if nb == 1 else .5*(d @ d.T + b @ b.T)
    return diag, action, density


def solve_pair_ci(h1, g2, nb, tol=1e-10, max_iter=120, max_subspace=26):
    h, g = np.asarray(h1,float), np.asarray(g2,float)
    if (h.ndim != 2 or len(h)<2 or h.shape != (len(h),)*2 or g.shape != (len(h),)*4
            or nb not in (1,2) or not np.isfinite(h).all() or not np.isfinite(g).all()):
        raise ValueError("Invalid CI integrals or occupations")
    diag, action, density = _pair_operator(h,g,nb)
    start = np.zeros_like(diag)
    start.flat[0] = 1.
    start.flat[diag.argmin()] += 1.
    if nb == 2:
        start = start + start.T
    e,c,s,r,it = davidson(action, diag, start, tol, max_iter, max_subspace)
    return dict(e_elec=e, civec=c, sigma=s, residual=r, n_iter=it,
                converged=True, rdm1=density(c))


def solve_fci_davidson_4e(h1, g2, e_nuc, t_mo, max_iter=120, tol=1e-10, max_subspace=26):
    """Ground state in the spin-flip even sector for a closed-shell reference."""
    if np.shape(t_mo) != np.shape(h1) or not np.isfinite(t_mo).all() or not np.isfinite(e_nuc):
        raise ValueError("Invalid kinetic integrals or nuclear repulsion")
    res = solve_pair_ci(h1,g2,2,tol,max_iter,max_subspace)
    e = res["e_elec"] + e_nuc
    t = float(np.sum(res["rdm1"]*t_mo))
    return dict(res,e_total=e,t_exp=t,v_exp=e-t)


def _spin_statistics(I, homonuclear):
    if not homonuclear:
        return 1,1,1
    if not np.isfinite(I) or I<0 or int(2*I) != 2*I:
        raise ValueError("Spin must be a nonnegative integer or half integer")
    n = int(2*I)+1
    sym, anti = n*(n+1)//2, n*(n-1)//2
    return (anti,sym,n*n) if n%2==0 else (sym,anti,n*n)


def generalized_spin_thermochemistry(levels_by_J, T_grid, mass_A_amu, mass_B_amu,
                                      homonuclear, nuclear_spin_I=0.):
    """Input J -> scalar or sequence of vibrational energies in cm^-1.

    U_int (J/mol) is relative to the common v=J=0 zero. Normal composition
    is fixed, so CV contains only within-sector energy fluctuations.
    """
    T = np.atleast_1d(np.asarray(T_grid,float))
    _require_positive(T=T, mass_A=mass_A_amu, mass_B=mass_B_amu)
    if 0 not in levels_by_J or not T.size or T.ndim!=1:
        raise ValueError("Need J=0 and a nonempty temperature vector")
    levels = []
    for j, energies in levels_by_J.items():
        if j<0 or j!=int(j):
            raise ValueError("Invalid rotational quantum number")
        levels.extend((v,j,e/HARTREE_TO_CM1) for v,e in enumerate(np.atleast_1d(energies)))
    e0 = min(e for v,j,e in levels if j==0)
    ge,go,gt = _spin_statistics(nuclear_spin_I,homonuclear)
    fe,fo = (ge/gt,go/gt) if homonuclear else (None,None)
    temps = np.r_[T,298.15]

    def subset(fn,gn):
        p = _partition_thermo(levels,temps,fn,e0,gn)
        return dict(U_int=1000*p["U_int_kJmol"], CV_int=p["CV_int_JmolK"],
                    S_int_total=p["S_int_total_JmolK"], S_int_prac=p["S_int_practical_JmolK"],
                    Z_prac=p["Z"]/gn)
    eq = subset(lambda j: go if j%2 else ge,gt)
    sectors = dict(eq=eq)
    for parity,g,name in ((0,ge,'even_only'),(1,go,'odd_only')):
        if g and any(j%2==parity for _,j,_ in levels):
            sectors[name] = subset(lambda j: g if j%2==parity else 0,g)
    if homonuclear and go:
        if 'odd_only' not in sectors:
            raise ValueError("Frozen mixture requires odd-J levels")
        norm = {k:fe*sectors['even_only'][k]+fo*sectors['odd_only'][k]
                for k in ('U_int','CV_int','S_int_prac')}
        norm['S_int_total'] = norm['S_int_prac']+R_GAS*math.log(gt)
        sectors['normal'] = norm
    else:
        sectors['normal'] = eq
    mass = mass_A_amu+mass_B_amu
    out = dict(T_grid=T,g_even=ge,g_odd=go,g_tot=gt,f_even=fe,f_odd=fo,mass_mol_amu=mass,
               S_trans_1bar=np.array([translational_entropy(mass,t) for t in T]),
               S_trans_298=translational_entropy(mass,298.15),
               CV_int_298={k:v['CV_int'][-1] for k,v in sectors.items()})
    if 1 in levels_by_J:
        B = .5*(min(e for v,j,e in levels if j==1)-e0)
        if B>0:
            theta = B*HARTREE_TO_KJMOL*1000/R_GAS
            out["S_rot_classical_298"] = R_GAS*(1+math.log(298.15/theta/(2 if homonuclear else 1)))
            rotor = [(0,j,B*j*(j+1)) for j in range(math.ceil(math.sqrt(60*298.15/theta))+1)]
            out["S_rot_quantum_298"] = _partition_thermo(
                rotor,[298.15],lambda j: go if j%2 else ge,0,gt)["S_int_practical_JmolK"][0]
    for name, values in sectors.items():
        out[name] = {k:v[:-1] for k,v in values.items()}
    return out


def thermal_dissociation_equilibrium(T_list,D0_kJmol,Z_int_mol_func,mass_A_amu,mass_B_amu,
                                     homonuclear,g_e_A,g_e_B,g_e_mol=1,P_bar=1.):
    """Ideal-gas dissociation of initially pure molecules. Kp uses 1 bar.

    Z_int excludes electronic and total nuclear multiplicities and uses E00.
    Kp = (4 for identical products else 1) * (P/P°) * alpha²/(1-alpha²).
    """
    _require_positive(P=P_bar,massA=mass_A_amu,massB=mass_B_amu,gA=g_e_A,gB=g_e_B,gM=g_e_mol)
    if not math.isfinite(D0_kJmol) or (homonuclear and (mass_A_amu!=mass_B_amu or g_e_A!=g_e_B)):
        raise ValueError("Invalid energy or inconsistent identical fragments")
    mu = mass_A_amu*mass_B_amu/(mass_A_amu+mass_B_amu)*AMU_TO_KG
    out = []
    for T in T_list:
        _require_positive(T=T)
        z = Z_int_mol_func(T)
        _require_positive(Z=z)
        logK = (1.5*math.log(2*math.pi*mu*KB_SI*T/H_PLANCK**2)
                + math.log(KB_SI*T/P_STD_PA)+math.log(g_e_A*g_e_B/g_e_mol)-math.log(z)
                - 1000*D0_kJmol/(R_GAS*T))
        logratio = math.log((4 if homonuclear else 1)*P_bar)-logK
        out.append(dict(T=T,P_bar=P_bar,Z_int_practical=z,dG_diss_kJmol=-logK*R_GAS*T/1000,
                        log_Kp=logK,Kp=math.exp(logK) if logK<709.78 else math.inf,
                        alpha=math.exp(-.5*np.logaddexp(0.,logratio))))
    return out
