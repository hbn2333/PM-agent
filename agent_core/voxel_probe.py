"""Geometry-only, paired voxel sampling of Kelvin struts."""
from itertools import product

from scripts import pore_study


SIZE = 64


def _phase(edges, ratios, offset, axis):
    """Nearest segment distance in half-voxel units, evaluated once for both masks."""
    import numpy as np

    n = SIZE
    radius = n * max(ratios)
    centres = np.arange(1, 2*n, 2)
    # User-facing shifts are XYZ, array axes are ZYX. Each shift is 0 or 1
    # half-voxel, including the periodic image at coordinate 2*n.
    coords = [centres + int(2*d) for d in reversed(offset)]
    nearest = np.full((n, n, n), np.inf)
    for start, direction in edges:
        mid = [(2*s+d)*(n//4) for s, d in zip(start, direction)]
        v = [(x-m+n) % (2*n) - n for x, m in zip(coords, mid)]
        # Crop to the segment bounding box expanded by the larger radius.
        # Use wrapped displacements to keep struts spanning periodic faces.
        indices = [np.flatnonzero(abs(x) <= abs(d)*(n//4)+radius) for x, d in zip(v, direction)]
        grid = np.ix_(*indices)
        local = np.ix_(*(x[i] for x, i in zip(v, indices)))
        dot = sum(x*d for x, d in zip(local, direction))
        t = np.clip(dot/2, -n/4, n/4)
        distance2 = sum(x*x for x in local) - 2*t*dot + 2*t*t
        nearest[grid] = np.minimum(nearest[grid], distance2)

    transverse = tuple(i for i, a in enumerate('zyx') if a != axis)
    row = dict(offset=list(offset), porosity=[], min_open=[])
    for ratio in ratios:
        solid = nearest <= (ratio*n)**2
        if not any(offset):
            from scripts import kelvin
            if solid.astype(np.uint8).tobytes() != kelvin.mask(n, ratio).tobytes():
                raise ValueError('零偏移体素与原 Kelvin 掩膜不一致，暂停几何对照。')
        row['porosity'].append(1 - float(solid.mean()))
        row['min_open'].append(1 - float(solid.mean(axis=transverse).max()))
    return row


def run(cell_a, cell_b):
    """Compare porosity and narrowest normal cross-section, never flow or sample data."""
    for cell in (cell_a, cell_b):
        if type(cell) is not dict or cell.keys() != {'pitch_mm', 'axis', 'ratio'}:
            raise ValueError('几何对照仅接受周期边长、流向和杆径比。')
        pore_study.validate(cell)
    if (cell_a['axis'] != cell_b['axis'] or cell_a['pitch_mm'] != cell_b['pitch_mm']
            or cell_a['ratio'] == cell_b['ratio']):
        raise ValueError('请在同一流向、同一周期边长下选取两个不同的杆径比。')

    from scripts import kelvin
    edges = kelvin._edges()
    axis = cell_a['axis']
    ratios = sorted((cell_a['ratio'], cell_b['ratio']))
    rows = [_phase(edges, ratios, shift, axis) for shift in product((0, .5), repeat=3)]
    gaps = [a-b for a, b in (r['porosity'] for r in rows)]
    envelopes = [[min(values), max(values)] for values in zip(*(r['porosity'] for r in rows))]
    overlap = max(lo for lo, _ in envelopes) <= min(hi for _, hi in envelopes)
    return dict(size=SIZE, phases=len(rows), ratios=ratios, axis=axis, pitch_mm=cell_a['pitch_mm'],
                rows=rows, min_gap=min(gaps), max_gap=max(gaps), overlap=overlap, stable=min(gaps)>0,
                spans=[hi-lo for lo, hi in envelopes], origin_verified=True, sample_eligible=False,
                scope='仅比较 8 个采样原点下的体素孔隙率和最窄开孔截面比例。不能推断渗透率排序或替代实物证据。')
