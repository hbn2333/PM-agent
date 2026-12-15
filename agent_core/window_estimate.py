"""Cheap conservative 1D predictor for selecting COMSOL charging experiments.

The same linear phase interval as PmPcm.java maps relative temperature u to
melt fraction. Here a cell-centred finite-volume discretization evolves u by
backward Euler. All balances are per square metre until the final conversion.
No output of this screen is an independent validation of the physical model.
"""
from math import fsum, isfinite

from scripts.pcm_transient import validate


def _cells(p, count):
    """Each cell stores latent and sensible J/m² at u=1 and half-cell m² K/W."""
    f = p['fraction']
    if p['eps_a'] == p['eps_b'] and p['k_a'] == p['k_b']:
        f = 1
    n_a = max(1, min(count - 1, round(count*f))) if 0 < f < 1 else int(f*count)
    for material, ratio, n in (('a', f, n_a), ('b', 1-f, count-n_a)):
        if not n:
            continue
        dx = p['thickness'] * .001 * ratio / n
        eps = p['eps_'+material]
        latent = dx * eps * p['density'] * p['latent'] * 1000
        sensible = dx * (eps*p['density']*p['pcm_cp'] + (1-eps)*3450000) * p['delta']
        half_r = dx / (2*p['k_'+material])
        for _ in range(n):
            yield latent, sensible, half_r


def _solve(p, count, steps):
    latent, sensible, half_r = zip(*_cells(p, count))
    dt = p['hours'] * 3600 / steps
    cap = p['charge_kw'] * 1000 / p['area']
    wall = p['delta'] / (1/p['htc'] + half_r[0])

    # Eliminate cells from the insulated end. A suffix accepts flux
    # load * (u - v), where v is the no-inflow temperature at its first
    # centre. Adding the next face in series preserves positivity, including
    # at a discontinuous material interface. Factor this once for all steps.
    memory = [1.] * count
    left = [0.] * count
    tail = 0.
    for i in reversed(range(count)):
        mass = (latent[i]+sensible[i])/dt
        load = mass + tail
        memory[i] = mass/load
        if i:
            face = p['delta'] / (half_r[i-1]+half_r[i])
            left[i] = face / (face+load)
            tail = left[i] * load
    boundary = wall * load / (wall+load)

    u = [0.] * count
    fluxes = []
    for _ in range(steps):
        # Right-to-left substitution gives the no-inflow temperatures v.
        # The left boundary flux is then solved implicitly with the source
        # limit active or inactive. Back substitution recovers all u.
        for i in range(count-2, -1, -1):
            u[i] = u[i+1] + memory[i]*(u[i]-u[i+1])
        flux = min(cap, boundary*(1-u[0]))
        fluxes.append(flux)
        u[0] += flux/load
        for i in range(1,count):
            u[i] += left[i]*(u[i-1]-u[i])

    scale = p['area'] / 3.6e6
    incoming = fsum(fluxes) * dt * scale
    melt = fsum(x*y for x,y in zip(latent,u)) * scale
    heat = fsum(x*y for x,y in zip(sensible,u)) * scale
    if (not all(0 <= x <= 1 for x in u) or not all(0 <= q <= cap for q in fluxes)
            or not all(isfinite(x) and x > 0 for x in (incoming,melt,heat))):
        raise ValueError('充热预估的热量、熔化比例或输入功率越界。')
    balance = abs(incoming-melt-heat) / incoming
    if balance > 1e-7:
        raise ValueError('充热预估未通过能量守恒检查。')
    return dict(input_kwh=incoming, latent_kwh=melt, sensible_kwh=heat,
                usable_kwh=p['utilization']*melt, balance_error=balance)


def estimate(inputs):
    """Return fine-grid energies and dimensionless consistency indicators.

    refinement_error is the largest relative change in input or usable heat
    upon joint space/time refinement, not a certified error bound.
    """
    p = validate(inputs)
    coarse = _solve(p, 24, 192)
    fine = _solve(p, 48, 768)
    fine['refinement_error'] = max(abs(coarse[k]/fine[k]-1) for k in ('input_kwh','usable_kwh'))
    fine['balance_error'] = max(fine['balance_error'], coarse['balance_error'])
    return fine
