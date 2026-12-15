"""One-dimensional Darcy flow in two layers normal to the faces."""
from fractions import Fraction
import json
import sys


def estimate(values):
    # Keep decimal inputs exact when checking a zero pressure margin.
    p = {key: Fraction(str(value)) for key, value in values.items()}
    speed = p['flow'] / (6 * p['area'])  # L/min over cm² to m/s
    r1, r2 = p['l1'] / p['k1'], p['l2'] / p['k2']
    factor = p['mu'] * speed / 10**9  # mPa·s × (m/s) × (mm/m²) to kPa
    dp1, dp2 = factor * r1, factor * r2
    keq = (p['l1'] + p['l2']) / (r1 + r2)
    plate = dp1 + dp2 + p['extra']
    available = p['pump'] - p['other']
    margin = available - plate
    remaining = available - p['extra'] - dp1
    if remaining <= 0:
        limit = '管路、板内附加损失和第一层已用尽压差。单独提高第二层渗透率无法达标。'
    else:
        minimum = factor * p['l2'] / remaining
        limit = f'固定其余各项，第二层渗透率至少约为 {float(minimum):.6g} m² 才能满足压差约束。'
    if margin < 0:
        decision = '压差不足'
        step = '先核对管路损失与各层阻力，再换用已有层材数据。仅在缺失参数可能改变选型时补测或补算。'
    elif margin == 0:
        decision = '恰好用尽压差预算'
        step = '没有压差余量。先核对渗透率误差与局部损失，暂不确定选型。'
    else:
        decision = '估计尚有压差余量'
        step = '先用同流量整件数据复核压降和热点。缺乏整件数据时，再检查惯性损失和部件换热。'
    out = dict(speed=speed, dp1=dp1, dp2=dp2, plate=plate, margin=margin, keq=keq)
    return {
        'values': {key: float(v) for key, v in out.items()},
        'detail': f'{decision}。冷板预算 {float(available):.6g} kPa，估算 {float(plate):.6g} kPa。',
        'findings': [limit, '恒定黏度与附加损失下，交换两层顺序不改变串联压降。模型不能据此选择梯度方向。',
                     '须另行确认目标流量处仍符合线性关系。未计算惯性项、旁通、重力压头或热点温度。'],
        'next': step,
    }


try:
    print(json.dumps(estimate(json.load(sys.stdin)['inputs']), allow_nan=False))
except (OverflowError, ZeroDivisionError, ValueError):
    print(json.dumps({'error': '输入超出有效计算范围，请核对量纲和数值。'}))
