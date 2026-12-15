"""Friction loss in one smooth circular pipe, for fully developed laminar flow."""
import json
import math
import sys


def estimate(p):
    flow = p['flow_l_min'] / 60000   # m³/s
    area = p['area_cm2'] * 1e-4      # m²
    length = p['length_mm'] * 1e-3   # m
    mu = p['viscosity_mpa_s'] * 1e-3  # Pa·s
    rho = p['density_kg_m3']
    diameter = math.sqrt(4 * area / math.pi)
    speed = flow / area
    reynolds = rho * speed * diameter / mu

    # Hagen–Poiseuille in terms of Q and A, then Darcy–Weisbach using
    # the Darcy friction factor 64/Re. Both results are returned in kPa.
    drop = 8 * math.pi * mu * length * flow / area**2 / 1000
    check = (64 / reynolds) * (length / diameter) * (rho * speed**2 / 2) / 1000
    values = dict(diameter_mm=diameter * 1000, speed=speed, re=reynolds, drop=drop, check=check)
    if not all(math.isfinite(x) and x > 0 for x in values.values()):
        raise ValueError

    if reynolds > 2000:
        detail = f'Re = {reynolds:.9g} 超出本模型的层流筛查范围，表中压降仅供诊断。'
        action = '先核对流量、管内面积和物性。超出范围时请查同工况试验或选择适用的阻力模型。'
    else:
        detail = f'直管段沿程压降估算为 {drop:.8g} kPa，Re = {reynolds:.8g}。'
        action = '核对入口发展段和局部损失，再用相同流量下的整件实测压降验证。'
    return dict(values=values, detail=detail, next=action, findings=[
        '两种公式在相同层流假设下等价。数值一致只能检验计算过程。',
        '仅适用于单根等径光滑直圆管内物性恒定、不可压缩的牛顿流体稳态充分发展层流。未计局部损失和重力压头。'])


if __name__ == '__main__':
    try:
        print(json.dumps(estimate(json.load(sys.stdin)['inputs']), allow_nan=False))
    except (ArithmeticError, ValueError):
        print(json.dumps({'error': '数值超出可计算范围，请核对流量、几何尺寸和物性单位。'}))
