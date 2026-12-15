"""Directional thermal conductivity in a transversely isotropic ligament."""
import json
import math
import sys

x = json.load(sys.stdin)['inputs']
if min(x['axial'], x['transverse']) <= 0:
    print(json.dumps({'error': '局部轴向、横向导热率必须大于零。'}))
else:
    c = math.cos(math.radians(x['angle']))
    k = x['axial'] * c**2 + x['transverse'] * (1 - c**2)
    print(json.dumps({
        'detail': '依据给定主轴与温度梯度，在均匀局部材料中计算 nᵀKn。',
        'values': {'k_dir': k},
        'findings': ['韧带轴与优先导热方向的对应仍需表征依据。'],
        'next': '作为局部物性检查。不得直接代替填充后泡沫的等效导热张量。'
    }, allow_nan=False))
