"""Constant-property, depth-averaged plate with insulated edges and one uniform heat sink.

The unknown is the cell temperature rise over a fixed coolant temperature.
cv*d*dT/dt = k*d*Laplacian(T) - h*T + q. All dimensions and coefficients
are SI. The thin-plate assumption omits temperature gradients through depth.
"""
from math import isfinite
import numpy as np


def _times(pulse):
    # All materials and meshes use the same instants, including the switch.
    before = [pulse*i/12 for i in range(12)]
    after = [0., .002, .005, .01, .02, .03, .05, .075, .1, .15, .2, .25, .3, .4, .5,
             .6, .75, 1., 1.25, 1.5, 2., 2.5, 3., 3.5, 4., 4.5, 5., 6., 7., 8., 9., 10.,
             12., 14., 16., 18., 20., 24., 28., 32., 36., 40., 50., 60., 80., 120., 180., 240.]
    return before + [pulse+t for t in after]


def _residual(temp, storage, source, h, coupling):
    """L1 imbalance per unit area, assembled from each interior face only once."""
    residual = storage + h*temp - source
    flux = coupling*np.diff(temp, axis=0)
    residual[:-1,:] -= flux
    residual[1:,:] += flux
    flux = coupling*np.diff(temp, axis=1)
    residual[:,:-1] -= flux
    residual[:,1:] += flux
    return float(np.abs(residual).mean())


def _response(k, cv, side, thickness, h, inlet, power, fraction, pulse, n):
    # The two midplanes are insulated by symmetry. Solve a quadrant from its
    # outer corner to the centre, retaining the original full-plate spacing.
    m = n//2
    dx = side/n
    capacity = cv*thickness
    coupling = k*thickness/dx**2
    tau = capacity/h
    mean_flux = power/side**2
    i = np.arange(m)
    cover = np.clip(i+1 - m*(1-fraction), 0., 1.)
    source = (mean_flux/fraction**2)*np.outer(cover, cover)

    # The orthonormal cosine basis diagonalizes the cell-centred no-flux
    # finite-volume stencil. Each mode has a closed-form step response.
    angles = np.pi*i/m
    basis = np.sqrt(2./m)*np.cos(np.outer(i+.5, angles))
    basis[:,0] = 1./np.sqrt(m)
    loss = 4*coupling*np.sin(angles/2)**2
    conductance = h + np.add.outer(loss, loss)
    rate = conductance/capacity
    projection = basis.T @ cover
    if fraction == 1:
        projection[1:] = 0.
    forcing = mean_flux/fraction**2 * np.outer(projection, projection)
    steady = forcing/conductance
    peak = steady * -np.expm1(-rate*pulse)

    # Audit in physical space so a modal normalization, sign or edge error
    # cannot cancel in a whole-plate energy sum. The off phase has zero input.
    def field(coefficients):
        return basis @ coefficients @ basis.T
    steady_field, peak_field = field(steady), field(peak)
    cooling = peak*np.exp(-rate*tau)
    balance = max(
        abs(float(source.mean())-mean_flux),
        _residual(steady_field, 0., source, h, coupling),
        _residual(peak_field, field(forcing*np.exp(-rate*pulse)), source, h, coupling),
        _residual(field(cooling), field(-conductance*cooling), 0., h, coupling),
    )/mean_flux

    # A symmetric central source reaches its maximum at the four central
    # cells. Propagate the pulse directly after shutoff to avoid cancellation.
    weights = np.outer(basis[-1], basis[-1])
    a, b = steady*weights, peak*weights
    steady_rise, peak_rise = float(a.sum()), float(b.sum())
    rows = []
    for t in _times(pulse):
        step = peak_rise if t == pulse else float((a * -np.expm1(-rate*t)).sum())
        transient = step if t <= pulse else float((b*np.exp(-rate*(t-pulse))).sum())
        rows.append(dict(t_s=t, step_c=inlet+step, pulse_c=inlet+transient))
    end = rows[-1]['t_s']
    tail = max(abs(float((a*np.exp(-rate*end)).sum()))/steady_rise,
               abs(float((b*np.exp(-rate*(end-pulse))).sum()))/peak_rise)
    return dict(n=n, steady_c=inlet+steady_rise, pulse_c=inlet+peak_rise, tau_s=tau,
                steady_mean_c=inlet+float(steady_field.mean()), pulse_mean_c=inlet+float(peak_field.mean()),
                series=rows, balance=balance, tail_error=tail)


def solve(*, k, cv, side, thickness, h, inlet, power, fraction, pulse, n):
    """Square heater side = fraction*side. Initial plate temperature = inlet (°C).

    steady_c and pulse_c are central-cell temperatures at equilibrium and
    shutoff. balance is the largest summed absolute local energy residual
    divided by power. tail_error compares the residual step deficit and
    cooling rise with their respective steady and peak temperature rises.
    """
    if type(n) is not int or n < 4 or n % 4:
        raise ValueError('每边网格数须为 4 的正整数倍。')
    values = (k, cv, side, thickness, h, inlet, power, fraction, pulse)
    if (not all(type(x) in (float, int) and isfinite(x) for x in values)
            or min(k, cv, side, thickness, h, power, pulse) <= 0 or fraction not in (.25,.5,.75,1)):
        raise ValueError('请核对板材、功率、尺寸、换热系数、加热区域与脉冲时长。')
    try:
        with np.errstate(over='raise', invalid='raise', divide='raise', under='ignore'):
            return _response(k, cv, side, thickness, h, inlet, power, fraction, pulse, n)
    except ArithmeticError:
        raise ValueError('输入量级超出薄板温升模型的计算范围。') from None
