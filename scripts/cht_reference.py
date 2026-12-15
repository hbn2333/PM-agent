"""Constant-property Darcy/LTE plate, with a prescribed uniform superficial velocity.

Temperature rise over the inlet is the unknown. A centred square at the lower
copper face supplies a constant heat flux until shutoff. The stagnant copper
and moving saturated foam share temperature and normal conductive heat flux.
No pressure solve or empirical heat transfer coefficient is used.
"""
from math import isfinite

import numpy as np
from scipy import sparse as sp
from scipy.sparse.linalg import splu


def _differences(n):
    return sp.diags([-1., 1.], [0, 1], shape=(n-1, n))


def _operator(dy, n, dz, nc, k_cu, k, k_plane, adv):
    """Cell-centred fluxes per unit footprint, ordered with z varying fastest."""
    copper = np.arange(len(dz)) < nc
    normal = np.where(copper, k_cu, k)
    sheet = np.where(copper, k_cu, k_plane)*dz
    half = dz/(2*normal)
    conductance = 1/(half[1:]+half[:-1])
    diff = _differences(len(dz))
    cross = diff.T @ sp.diags(conductance) @ diff

    # Total relative inlet flux is zero (Danckwerts), including diffusion.
    # At the first interior face use a linear ghost cell satisfying k*T'=adv*T
    # at the inlet. A quadratic upwind-biased interior reconstruction avoids
    # the leading dispersive error of the two-point upstream extrapolation.
    # The outlet uses linear upstream extrapolation with zero diffusion.
    beta = adv*dy/(2*k_plane)
    diagonal = np.full(n, 5/6)
    diagonal[0] = 1+beta/(1+beta)
    diagonal[-1] = 1.5
    lower = np.full(n-1,-1/6)
    lower[-1] = -.5
    upper = np.full(n-1,1/3)
    upper[0] = 0.
    faces = sp.diags([diagonal, lower, upper], [0, -1, 1])
    transport = sp.diags([1., -1.], [0, -1], shape=(n,n)) @ faces
    diff = _differences(n)
    along = diff.T @ diff
    # No diffusive face is added at the outlet or at solid external edges.
    matrix = (sp.kron(sp.eye(n), cross, format='csc')
              + sp.kron(along, sp.diags(sheet/dy**2), format='csc')
              + sp.kron(transport, sp.diags(np.where(copper,0.,adv*dz/dy)), format='csc'))
    return matrix, np.tile(sheet,n)


def _modes(n, width, dy):
    # Reflection symmetry removes odd cosine modes. For the remaining modes
    # the product of the central-cell basis value and the discrete projection
    # of a centred top-hat is known exactly. The first mode is the area mean.
    yield 0., width/n
    for j in range(1,n//2):
        if j*width % n:
            angle = np.pi*j/n
            yield 4*(np.sin(angle)/dy)**2, 2*np.sin(angle*width)/(n*np.tan(angle))


def _advance(matrix, capacity, source, pulse, steps, outlet):
    """L-stable second-order SDIRK with a single factorization per mode."""
    dt = pulse/steps
    a = 1-1/np.sqrt(2.)
    r = (1-a)/a
    stage = splu((a*dt)*matrix + sp.diags(capacity,format='csc')).solve
    state = np.zeros_like(source)
    load = (a*dt)*source
    integral = 0.
    for _ in range(steps):
        first = stage(capacity*state + load)
        state = stage(capacity*(state+r*(first-state)) + load)
        if outlet is not None:
            # Same quadrature as the state update, to audit transient energy.
            integral += dt*((1-a)*outlet(first)+a*outlet(state))
    return state, float(integral)


def _solve(side, face, depth, flow, inlet, power, k_cu, cv_cu, cv_f, k, cv, fraction, pulse, n, k_plane):
    dy, nc, nf = side/n, max(1, n//16), n//4
    # The thin thermal boundary layer in the foam needs fine cells next to Cu.
    foam = depth*np.diff(np.expm1(4*np.linspace(0.,1.,nf+1)))/np.expm1(4.)
    dz = np.r_[np.full(nc,face/nc), foam]
    adv = cv_f*flow/(side*depth)
    matrix, sheet = _operator(dy,n,dz,nc,k_cu,k,k_plane,adv)
    capacity = np.tile(dz*np.where(np.arange(len(dz)) < nc,cv_cu,cv), n)
    width = int(fraction*n)
    strip = np.zeros(n)
    strip[(n-width)//2:(n+width)//2] = power/(fraction*side)**2
    source = np.zeros_like(capacity)
    source[::len(dz)] = strip
    # Centre of lowest Cu cell -> face, imposing the specified heat flux.
    correction = strip*dz[0]/(2*k_cu)
    steady, peak, coarse = correction.copy(), correction.copy(), correction.copy()

    def outlet(field):
        # Conservative outflow face extrapolation; only the x mean is needed.
        last = field.reshape(n,-1)[-2:,nc:]
        return float((1.5*last[1]-.5*last[0]) @ foam)/depth

    steps = n
    for eigenvalue, weight in _modes(n,width,dy):
        block = matrix + sp.diags(sheet*eigenvalue, format='csc')
        equilibrium = splu(block).solve(source)
        measure = outlet if eigenvalue == 0 else None
        hot, integral = _advance(block,capacity,source,pulse,steps,measure)
        early, _ = _advance(block,capacity,source,pulse,steps//2,None)
        steady += weight*equilibrium[::len(dz)]
        peak += weight*hot[::len(dz)]
        coarse += weight*early[::len(dz)]
        if eigenvalue == 0:
            mean = weight*(equilibrium[::len(dz)].mean()+correction.mean())
            mean_hot = weight*(hot[::len(dz)].mean()+correction.mean())
            out = weight*outlet(equilibrium)
            out_hot = weight*outlet(hot)
            stored = weight*side*dy*float(capacity @ hot)
            exported = weight*cv_f*flow*integral

    steady_balance = abs(cv_f*flow*out-power)/power
    pulse_balance = abs(stored+exported-power*pulse)/(power*pulse)
    # Energy closure alone cannot exclude dispersive undershoot at very coarse
    # resolution. Do not silently clip the outflow or claim a physical result.
    if min(stored,exported) < -1.e-9*power*pulse or out_hot < -1.e-9*out:
        raise ValueError('脉冲响应出现非物理的负温升或负热量，请加密网格并复查输运离散。')
    return dict(n=n, k_plane=k_plane, steps=steps, steady_c=inlet+float(steady.max()),
                pulse_c=inlet+float(peak.max()), mean_c=inlet+float(mean), outlet_c=inlet+out,
                steady_y_m=(int(steady.argmax())+.5)*dy, pulse_y_m=(int(peak.argmax())+.5)*dy,
                pulse_mean_c=inlet+float(mean_hot), pulse_outlet_c=inlet+out_hot,
                stored_j=stored, exported_j=exported, steady_balance=steady_balance,
                pulse_balance=pulse_balance, balance=max(steady_balance,pulse_balance),
                time_error_c=abs(float(peak.max()-coarse.max())))


def solve(*, side, face, depth, flow, inlet, power, k_cu, cv_cu, cv_f, k, cv,
          fraction, pulse, n, k_plane=None):
    """All quantities are SI except °C. Flow is m³/s, cv is volumetric heat capacity.

    k is the foam conductivity along z. k_plane specifies the two in-plane
    components, defaulting to k. fraction is the heater/plate side ratio.
    n cells resolve each in-plane dimension. The foam has n/4 layers clustered
    exponentially at the copper interface. The copper has max(1, n//16) layers.
    Report the lower surface peak at shutoff (before removing the heat flux)
    and at steady state. balance compares each global imbalance to its input.
    time_error_c compares the shutoff peaks for n versus n/2 time steps.
    """
    if k_plane is None:
        k_plane = k
    positive = (side,face,depth,flow,power,k_cu,cv_cu,cv_f,k,cv,fraction,pulse,k_plane)
    if (type(n) is not int or n < 8 or n % 8
            or any(type(x) not in (float,int) or not isfinite(x) for x in (*positive,inlet))
            or min(positive) <= 0 or fraction not in (.25,.5,.75,1)):
        raise ValueError('请核对几何、功率、流量、材料与加热条件，网格须为 8 的倍数。')
    try:
        with np.errstate(over='raise', invalid='raise', divide='raise'):
            result = _solve(side,face,depth,flow,inlet,power,k_cu,cv_cu,cv_f,k,cv,fraction,pulse,n,k_plane)
    except (ArithmeticError, RuntimeError) as exc:
        raise ValueError('流热对照数值异常。') from exc
    if not all(isfinite(x) for x in result.values()):
        raise ValueError('流热对照出现非有限结果。')
    return result
