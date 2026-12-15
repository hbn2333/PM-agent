"""Synthetic periodic Kelvin struts. No fitted material properties or CT data."""
from collections import defaultdict
from hashlib import sha256
from itertools import permutations
from numbers import Real

import numpy as np


SIZES = (24, 32, 48, 64)
RATIOS = (.06, .08, .10)


def _edges():
    """Unique periodic vertices and displacements, in units of a quarter cell."""
    # The Voronoi vertices around the origin are permutations of (0, ±1, ±2).
    # On wrapping, ±2 coincide. Equal endpoints across cells are counted once.
    vertices = sorted(set(permutations((0, 1, 2))) | set(permutations((0, 3, 2))))
    edges = []
    for i, start in enumerate(vertices):
        for end in vertices[i+1:]:
            delta = tuple((b-a+2) % 4 - 2 for a, b in zip(start, end))
            if sum(d*d for d in delta) == 2:
                edges.append((start, delta))
    return edges


def mask(size: int, ratio: float) -> np.ndarray:
    """Voxel centres inside circular struts, in C contiguous ZYX order."""
    if type(size) is not int or size not in SIZES:
        raise ValueError("Kelvin 周期立方体边长须为 24、32、48 或 64 格")
    if not isinstance(ratio, Real) or ratio not in RATIOS:
        raise ValueError("杆直径与周期边长之比须为 0.06、0.08 或 0.10")
    # Integer coordinates in half-voxel units. The box is 2N wide, voxel
    # centres have odd coordinates, and the physical radius is ratio*N.
    n = size
    coords = np.ogrid[1:2*n:2, 1:2*n:2, 1:2*n:2]
    result = np.zeros((n, n, n), dtype=np.uint8)
    for start, direction in _edges():
        # Nearest image of the segment midpoint, then clamp the projection
        # onto the finite segment. End caps merge at four-way junctions.
        mid = [(2*s+d)*(n//4) for s, d in zip(start, direction)]
        offset = [(c-m+n) % (2*n) - n for c, m in zip(coords, mid)]
        dot = sum(x*d for x, d in zip(offset, direction))
        t = np.clip(dot/2, -n/4, n/4)  # squared direction length is two
        distance2 = sum(x*x for x in offset) - 2*t*dot + 2*t*t
        result[distance2 <= (ratio*n)**2] = 1
    return result


def _label(phase):
    """Six-neighbour components without periodic wrapping."""
    nz, ny, nx = phase.shape
    cells = bytearray(np.ascontiguousarray(phase, dtype=np.uint8).tobytes())
    labels = np.zeros(len(cells), dtype=np.int32)
    plane = nx*ny
    count = 0
    for index, present in enumerate(cells):
        if not present:
            continue
        count += 1
        stack = [index]
        cells[index] = 0
        while stack:
            i = stack.pop()
            labels[i] = count
            z, rest = divmod(i, plane)
            y, x = divmod(rest, nx)
            for j, valid in ((i-1, x > 0), (i+1, x+1 < nx),
                             (i-nx, y > 0), (i+nx, y+1 < ny),
                             (i-plane, z > 0), (i+plane, z+1 < nz)):
                if valid and cells[j]:
                    cells[j] = 0
                    stack.append(j)
    return labels.reshape(phase.shape), count


def _wrap(labels, count, axes):
    """Count wrapped components and detect cycles with nonzero image translation."""
    graph = defaultdict(set)
    for axis in axes:
        faces = np.moveaxis(labels, axis, 0)
        for a, b in zip(faces[-1].ravel().tolist(), faces[0].ravel().tolist()):
            if a and b:
                graph[a].add((b, axis, 1))
                graph[b].add((a, axis, -1))
    winding = [False]*3
    image = {}
    for start in graph:
        if start in image:
            continue
        image[start] = [0, 0, 0]
        stack = [start]
        while stack:
            a = stack.pop()
            for b, axis, sign in graph[a]:
                target = image[a].copy()
                target[axis] += sign
                if b not in image:
                    image[b] = target
                    count -= 1
                    stack.append(b)
                else:
                    for k in range(3):
                        if image[b][k] != target[k]:
                            winding[k] = True
    return count, winding


def describe(mask, axis: str) -> dict:
    """Separate open-face connectivity, periodic winding and solid continuity."""
    if not isinstance(axis, str) or axis.lower() not in ("x", "y", "z"):
        raise ValueError("方向须为 x、y 或 z")
    axis = axis.lower()
    target = "zyx".index(axis)
    data = np.asarray(mask)
    if (data.ndim != 3 or not data.size or data.dtype.kind not in "biuf"
            or not np.all((data == 0) | (data == 1))):
        raise ValueError("须提供三维二值掩膜，0 为孔隙，1 为实体")
    data = np.ascontiguousarray(data, dtype=np.uint8)
    pores, n = _label(data == 0)
    faces = np.moveaxis(pores, target, 0)
    inlet, outlet = faces[0], faces[-1]
    connected = bool(np.intersect1d(inlet[inlet > 0], outlet[outlet > 0]).size)
    _, single = _wrap(pores, n, [target])
    _, periodic = _wrap(pores, n, range(3))
    solids, n_solid = _label(data)
    components, solid_winding = _wrap(solids, n_solid, range(3))
    return {
        "axis": axis, "mask_sha256": sha256(data.tobytes()).hexdigest(),
        "porosity": float((data == 0).mean()),
        "inlet_open": float((inlet > 0).mean()), "outlet_open": float((outlet > 0).mean()),
        "seam_open": float(((inlet > 0) & (outlet > 0)).mean()),
        "connected": connected, "periodic_connected": single[target],
        "fully_periodic_connected": periodic[target],
        "solid_components": components, "solid_connected": components == 1,
        "solid_winds_all_axes": all(solid_winding),
    }
