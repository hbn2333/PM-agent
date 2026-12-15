"""Steady isothermal surface. U and area refer to the same side."""
import json
import sys

p = json.load(sys.stdin)['inputs']
resistance = 1e4 / (p['u'] * p['area'])
power = 1000 * p['load']
flux = power / (p['area'] * 1e-4)
rise = flux / p['u']
print(json.dumps(dict(
    detail='均温表面稳态估算，按总热导的倒数计算热阻。',
    next='核实总传热系数包含全部热阻，检查测点与参考温度。',
    values=dict(r=resistance, from_flux=rise / power, rise=rise)
), ensure_ascii=False, allow_nan=False))
