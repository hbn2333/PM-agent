"""Stationary two-phase conduction in ideal voxelized Kelvin foam.

One octant suffices for a mask mirrored across all three midplanes: reflect
the temperature about each isotherm (odd continuation of its deviation) and
evenly across the four insulating faces. This tiles the periodic material
with an imposed mean axial temperature gradient. No flow, interfacial
resistance or heat storage is included. Length cancels for unit voxel pitch.

Residual is ||A T - b||_2 / ||b||_2, measured again after PCG. Balance is
|Q_hot - Q_cold| / max(Q_hot, Q_cold) using the two boundary flux integrals.
Both tests check the discrete solve, not convergence with grid refinement.
"""
from hashlib import sha256
from math import isfinite
from sys import float_info


RESIDUAL_LIMIT = 1e-10
BALANCE_LIMIT = 1e-7


def _system(k):
    import numpy as np
    from scipy.sparse import coo_matrix

    # Cell-centred unit cubes. A boundary face is half a voxel from the centre.
    # The two axial temperatures are 0 and 1. Transverse boundary fluxes vanish.
    diag = np.zeros_like(k)
    diag[0], diag[-1] = 2*k[0], 2*k[-1]
    b = np.zeros_like(k)
    b[-1] = 2*k[-1]
    index = np.arange(k.size, dtype=np.int32).reshape(k.shape)
    rows, cols, values = [index.ravel()], [index.ravel()], [diag.ravel()]
    for axis in range(3):
        conduct, degree, ids = (np.moveaxis(a, axis, 0) for a in (k, diag, index))
        # Add each internal face once to both adjacent energy balances.
        g = 2/(1/conduct[:-1] + 1/conduct[1:])
        degree[:-1] += g
        degree[1:] += g
        i, j = ids[:-1].ravel(), ids[1:].ravel()
        rows.extend((i,j))
        cols.extend((j,i))
        values.extend((-g.ravel(), -g.ravel()))
    matrix = coo_matrix((np.concatenate(values), (np.concatenate(rows), np.concatenate(cols))),
                        shape=(k.size, k.size))
    return matrix.tocsr(), b.ravel(), diag.ravel()


def _dot(a, b):
    import numpy as np
    # Short reductions avoid creating a threaded BLAS team on each iteration.
    return float(np.einsum('i,i->', a, b))


def _pcg(matrix, b, diag, temperature):
    """Diagonally preconditioned conjugate gradients on the positive definite system."""
    scale = _dot(b, b)
    if scale <= 0:
        raise ValueError('定温边界热导量级过小。')
    r = b - matrix @ temperature
    direction = r / diag
    rz = _dot(r, direction)
    for iteration in range(4001):
        if _dot(r, r) <= scale * (RESIDUAL_LIMIT / 10)**2:
            actual = b - matrix @ temperature
            residual = (_dot(actual, actual)/scale)**.5
            if residual <= RESIDUAL_LIMIT:
                return iteration, residual
            break
        if iteration == 4000:
            break
        product = matrix @ direction
        curvature = _dot(direction, product)
        if not (curvature > 0 and rz > 0):
            break
        step = rz / curvature
        temperature += step * direction
        r -= step * product
        z = r / diag
        new_rz = _dot(r, z)
        direction *= new_rz / rz
        direction += z
        rz = new_rz
    raise ValueError('导热方程未达到残差要求，请核对导热系数和离散条件。')


def solve(size, ratio, axis='x', k_s=390.0, k_f=0.60):
    """Return the axial effective conductivity in W/(m K) of a stagnant saturated cell."""
    import numpy as np
    from scripts import kelvin

    if type(axis) is not str or axis not in ('x', 'y', 'z'):
        raise ValueError('导热方向须为 x、y 或 z。')
    if type(ratio) is not float or any(type(x) not in (int, float) or not 0 < x <= float_info.max
                                       for x in (k_s, k_f)):
        raise ValueError('请核对杆径比和两相导热系数，导热系数须为有限正数。')
    mask = kelvin.mask(size, ratio)
    if not all(np.array_equal(mask, np.flip(mask, i)) for i in range(3)):
        raise ValueError('骨架缺少三轴镜面对称性，不能缩至八分之一胞元。')

    n = size//2
    octant = np.moveaxis(mask[:n,:n,:n], 'zyx'.index(axis), 0)
    porosity = 1 - float(mask.mean())
    scale = float(max(k_s, k_f))
    solid, fluid = k_s/scale, k_f/scale
    if min(solid, fluid) < float_info.epsilon:
        raise ValueError('两相导热系数之比超出双精度可分辨范围。')
    k = np.ascontiguousarray(np.where(octant, solid, fluid))
    matrix, b, diag = _system(k)
    temperature = np.broadcast_to((np.arange(n)[:,None,None]+.5)/n, k.shape).copy()
    iterations, residual = _pcg(matrix, b, diag, temperature.ravel())

    cold = float((2*k[0]*temperature[0]).sum())
    hot = float((2*k[-1]*(1-temperature[-1])).sum())
    if not (cold > 0 and hot > 0 and isfinite(cold) and isfinite(hot)):
        raise ValueError('定温面热流无效。')
    balance = abs(hot-cold)/max(hot,cold)
    if balance > BALANCE_LIMIT:
        raise ValueError('冷热两端热流不守恒，暂停采用结果。')
    # k_eff = Q * length / (area * temperature difference).
    effective = (cold+hot)/(2*n)
    lower = 1/((1-porosity)/solid + porosity/fluid)
    upper = (1-porosity)*solid + porosity*fluid
    if not lower*(1-BALANCE_LIMIT) <= effective <= upper*(1+BALANCE_LIMIT):
        raise ValueError('等效导热系数超出两相串并联界限。')
    value = scale if solid == fluid else scale * effective
    if not isfinite(value) or value <= 0:
        raise ValueError('等效导热系数量级超出双精度范围。')
    return dict(size=size, ratio=ratio, axis=axis, porosity=porosity, k_w_mk=value,
                iterations=iterations, residual=residual, balance=balance,
                mask_hash=sha256(mask.tobytes()).hexdigest())
