"""Two-temperature foam and a common copper face, with prescribed superficial flow.

Each phase has its own macroscopic conduction and storage per bulk volume.
Only the fluid advects heat. The two phases exchange g*(Ts-Tf) per unit volume.
Both touch the copper plate at one temperature without a contact resistance.
"""
from math import isfinite

import numpy as np
from scipy import sparse as sp
from scipy.sparse.linalg import splu

from . import cht_reference as lte


def _contact(h_cu, h_s, h_f):
    """Eliminate a massless interface node connected by three half-cell conductances."""
    h = np.array([h_cu, h_s, h_f])
    result = -np.outer(h, h)/h.sum()
    np.fill_diagonal(result, 0.)
    np.fill_diagonal(result, -result.sum(axis=1))
    return result


def _operator(n, dy, cu, foam, k_cu, ks, kf, adv, g):
    nc, nf = len(cu), len(foam)
    # Start with three insulated slabs. The fluid alone has a Danckwerts
    # inlet and advective outlet. Reorder from slab-major to y-major layout.
    matrices, sheets = zip(
        lte._operator(dy,n,cu,nc,k_cu,k_cu,k_cu,0.),
        lte._operator(dy,n,foam,0,ks,ks,ks,0.),
        lte._operator(dy,n,foam,0,kf,kf,kf,adv))
    order = np.hstack([np.arange(n*len(row)).reshape(n,-1) + n*offset
                       for row,offset in ((cu,0),(foam,nc),(foam,nc+nf))]).ravel()
    slabs = sp.block_diag(matrices,format='csr')[order,:][:,order]
    sheet = np.concatenate(sheets)[order]

    # Exchange integrated over each pair of co-located foam cells. The solid
    # and fluid balances have exactly opposite terms, including at the wall.
    link = np.zeros((nc+2*nf, nc+2*nf))
    solid = nc+np.arange(nf)
    fluid = solid+nf
    link[solid,solid] = link[fluid,fluid] = g*foam
    link[solid,fluid] = link[fluid,solid] = -g*foam
    nodes = [nc-1, nc, nc+nf]
    link[np.ix_(nodes,nodes)] += _contact(2*k_cu/cu[-1],2*ks/foam[0],2*kf/foam[0])
    return (slabs+sp.kron(sp.eye(n),link,format='csr')).tocsc(), sheet


def _solve(side, face, depth, flow, inlet, power, k_cu, cv_cu, cv_f, k, eps, g, fraction, pulse, n):
    kf = eps*.60
    ks = k-kf
    dy, nc, nf = side/n, max(1,n//16), n//4
    cu = np.full(nc, face/nc)
    foam = depth*np.diff(np.expm1(4*np.linspace(0.,1.,nf+1)))/np.expm1(4.)
    matrix, sheet = _operator(n,dy,cu,foam,k_cu,ks,kf,cv_f*flow/(side*depth),g)
    capacity = np.tile(np.r_[cv_cu*cu,(1-eps)*cv_cu*foam,eps*cv_f*foam],n)
    width = int(n*fraction)
    source = np.zeros((n,nc+2*nf))
    source[(n-width)//2:(n+width)//2,0] = power/(fraction*side)**2

    def outlet(v):
        tail = v.reshape(source.shape)[-2:,-nf:]
        return float((1.5*tail[1]-.5*tail[0]) @ foam)/depth

    # Reconstruct all x columns, from the middle to the outer edge. The
    # reflected half is identical. A phase gap need not peak at the centre.
    indices = [0] + [j for j in range(1,n//2) if j*width % n]
    x = np.arange(n//2)+.5
    fields = np.zeros((3,n//2, n, nc+2*nf))
    for j, (eigenvalue, weight) in zip(indices, lte._modes(n,width,dy)):
        block = matrix + sp.diags(sheet*eigenvalue, format='csc')
        forcing = source.ravel()
        steady = splu(block).solve(forcing)
        hot, integral = lte._advance(block,capacity,forcing,pulse,n,outlet if j==0 else None)
        early, _ = lte._advance(block,capacity,forcing,pulse,n//2,None)
        amplitude = weight*np.cos(2*np.pi*j*x/n)/np.cos(np.pi*j/n)
        for field, mode in zip(fields, (steady,hot,early)):
            field += amplitude[:,None,None]*mode.reshape(source.shape)
        if j == 0:
            out, transient_out = weight*outlet(steady), weight*outlet(hot)
            stored = weight*side*dy*float(capacity @ hot)
            exported = weight*cv_f*flow*integral

    surface = fields[:,:,:,0].copy()
    surface[:,:width//2,:] += source[:,0]*cu[0]/(2*k_cu)
    maxima = surface.max(axis=(1,2))
    means = surface.mean(axis=(1,2))
    gap = fields[:,:,:,nc:nc+nf] - fields[:,:,:,nc+nf:]
    delta = np.abs(gap).max(axis=(1,2,3))
    steady_balance = abs(cv_f*flow*out-power)/power
    pulse_balance = abs(stored+exported-power*pulse)/(power*pulse)
    if min(stored,exported) < -1.e-9*power*pulse or transient_out < -1.e-9*out:
        raise ValueError('脉冲出口温升或累计热量为负，请加密网格并复核流动热输运。')
    return dict(n=n, steps=n, k_s=ks, k_f=kf, steady_c=inlet+float(maxima[0]),
                pulse_c=inlet+float(maxima[1]), mean_c=inlet+float(means[0]),
                pulse_mean_c=inlet+float(means[1]), outlet_c=inlet+out, pulse_outlet_c=inlet+transient_out,
                delta_steady_k=float(delta[0]), delta_pulse_k=float(delta[1]),
                time_error_c=float(abs(maxima[1]-maxima[2])), delta_time_error_k=float(abs(delta[1]-delta[2])),
                steady_balance=steady_balance, pulse_balance=pulse_balance, stored_j=stored, exported_j=exported,
                balance=max(steady_balance,pulse_balance))


def solve(*, side, face, depth, flow, inlet, power, k_cu, cv_cu, cv_f, k, eps, g, fraction, pulse, n):
    """SI units, inlet in °C. k is the sum of solid and fluid conductivities.

    g is the volumetric interphase heat transfer coefficient in W/(m³ K).
    Surface temperatures refer to the heated copper face. delta_* is the
    largest absolute solid-fluid gap at co-located cell centres over the
    full foam. pulse_* values refer to the instant just before shutoff.
    """
    values = (side,face,depth,flow,power,k_cu,cv_cu,cv_f,k,eps,fraction,pulse)
    if (type(n) is not int or n < 8 or n % 8
            or any(type(v) not in (int,float) or not isfinite(v) for v in (*values,inlet,g))
            or min(values) <= 0 or eps >= 1 or g < 0 or k <= eps*.6 or fraction not in (.25,.5,.75,1)):
        raise ValueError('请核对几何、相物性、孔隙率、体积换热系数、流量与热源。网格须为 8 的倍数。')
    try:
        with np.errstate(divide='raise',invalid='raise',over='raise'):
            result = _solve(side,face,depth,flow,inlet,power,k_cu,cv_cu,cv_f,k,eps,g,fraction,pulse,n)
    except (RuntimeError, ArithmeticError) as exc:
        raise ValueError('两温模型数值异常，请核对物性量级和网格。') from exc
    if not all(isfinite(v) for v in result.values()):
        raise ValueError('两温模型出现非有限结果。')
    return result
