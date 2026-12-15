"""Two layers in series. Plate area is constant, conductivity independent of T."""
import json
import sys

p = json.load(sys.stdin)['inputs']
if any(p[k] <= 0 for k in ('ka','kb','area','a','b')):
    print(json.dumps({'error': '厚度、有效热导率和传热面积均须为正数。'}))
else:
    area = 1e-4 * p['area']
    a = p['a'] * 1e-3 / p['ka'] / area
    b = p['b'] * 1e-3 / p['kb'] / area
    print(json.dumps({
        'values': {'ab': a + b + p['contact'], 'ba': b + a + p['contact']},
        'detail': '该假设下总热阻为两层和接触热阻之和，交换层序不改变总热阻。',
        'next': '若局部热源、相变或通流使假设失效，另做部件级比较。不要将该结果当作冷板整件热阻。'
    }, allow_nan=False))
