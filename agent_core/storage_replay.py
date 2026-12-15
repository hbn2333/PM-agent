"""Check a measured storage component against its original station duty cycle."""
from fractions import Fraction
from math import fsum, isclose, isfinite

import design


_NEEDED = {'capacity_kwh', 'available_kwh', 'available_charge_kw', 'available_discharge_kw'}


def _q(value):
    return Fraction(str(value))


def _dispatch(station, capacity, charge, discharge):
    # Clip the two ports separately before using the station's backwards
    # scheduler. Restore spill and unmet load against the *original* periods.
    eta = station['efficiency']
    periods = []
    for p in station['periods']:
        hours = float(p['hours'])
        net = float(p['supply']) - float(p['demand'])
        if (net and net*hours == 0) or (not net and p['supply'] != p['demand']):
            raise ValueError('供需差额超出计算精度，请核对单位。')
        periods.append((hours, net))
    bounded = [(h, min(charge, max(-discharge, net))) for h, net in periods]
    plan, _, _, _ = design._dispatch(bounded, eta, max(charge, discharge), capacity)
    rows = []
    stock = 0
    for (hours, net), (i, _, _, absorbed, draw, end, _, _) in zip(periods, plan):
        surplus = max(0, net) * hours
        load = max(0, -net) * hours
        spill = design._remaining(surplus, absorbed)
        gap = design._remaining(load, draw)
        row = [i, hours, net, absorbed, draw, end, spill, gap]
        if (not all(map(isfinite, row)) or not 0 <= absorbed <= min(surplus, charge*hours)
                or not 0 <= draw <= min(load, discharge*hours, stock) or not 0 <= end <= capacity
                or not isclose(stock + eta*absorbed, end + draw, rel_tol=1e-12)
                or not isclose(absorbed + spill, surplus, rel_tol=1e-12)
                or not isclose(draw + gap, load, rel_tol=1e-12)):
            raise ValueError('原供需逐段收支或端口上限未通过核对。')
        rows.append(row)
        stock = end
    if len(rows) != len(periods) or stock:
        raise ValueError('时段数量或期末库存与空仓周期不符。')
    return rows, fsum(row[-1] for row in rows)


def _review(parent, data):
    station = parent['spec']
    original = design.plan(station)
    targets = original['storage_targets']
    saved = parent['result']['storage_targets']
    if any(type(saved[k]) not in (int, float) or saved[k] != v for k, v in targets.items()):
        raise ValueError('上游储热指标与本版供需重算值不一致。')
    eta = station['efficiency']
    peak = targets['charge_kw']
    planned = data.get('charge_basis') == 'plan' and data.get('charge_kw') == peak
    capacity = min(data['available_kwh'], station.get('capacity', data['available_kwh']))
    charge = min(data['available_charge_kw'], station.get('limit', data['available_charge_kw']))
    discharge = min(data['available_discharge_kw'], station.get('limit', data['available_discharge_kw']))

    target = data['capacity_kwh']
    metrics = {'计划充热峰值':f'{peak:.8g} kW', '可用容量下限':f'{target:.8g} kWh'}
    failed = ['可用容量下限'] if _q(capacity) < _q(target) else []
    for stem, name, limit, efficiency in [('charge', '充热', charge, eta),
                                           ('discharge', '放热', discharge, 1)]:
        hours = data.get(stem+'_h')
        power = None if planned and stem == 'charge' else data.get(stem+'_kw')
        floor = _q(power or 0)
        if hours:
            floor = max(floor, _q(target)/_q(hours)/_q(efficiency))
        if power is not None or hours:
            metrics[name+'功率下限'] = f'{float(floor):.8g} kW'
        if limit == 0 and target > 0:
            failed.append(name+'功率须大于零')
        elif _q(limit) < floor:
            failed.append(name+'功率下限')

    rows, missing = _dispatch(station, capacity, charge, discharge)
    metrics.update({'可用容量上限':f'{capacity:.8g} kWh', '充热功率上限':f'{charge:.8g} kW',
                    '放热功率上限':f'{discharge:.8g} kW', '未满足热量':f'{missing:.8g} kWh',
                    '期末库存':f'{rows[-1][5]:.8g} kWh'})
    status = 'infeasible' if failed or missing else 'feasible'
    summary = f'按整件实测能力回放原供需，缺热 {missing:.8g} kWh，期末库存为零。'
    if missing:
        first = next(row[0] for row in rows if row[-1])
        summary += f'第 {first} 段首次出现缺口。'
    if failed:
        summary += '未满足' + '、'.join(failed) + '。'
    elif not missing:
        summary += '整件满足本周期要求。'
    replay = dict(status=status, summary=summary, missing_kwh=missing, end_kwh=rows[-1][5],
                  headers=original['table']['headers'], rows=rows, efficiency=eta,
                  planned_charge_kw=peak, charge_basis='plan' if planned else 'required',
                  capacity_kwh=capacity, charge_kw=charge, discharge_kw=discharge, failed=failed)
    return replay, metrics


def evaluate(parent, spec, result):
    """Return the topic result unchanged unless there is a matched whole-unit test."""
    if (not isinstance(parent, dict) or not isinstance(parent.get('spec'), dict)
            or parent['spec'].get('kind') != 'storage' or type(parent.get('revision')) is not int
            or spec.get('kind') != 'research' or spec.get('topic') not in ('general-storage', 'foam-storage')
            or spec.get('origin') != dict(id=parent.get('id'), revision=parent.get('revision'))):
        return result
    data = spec['inputs']
    if data.get('measured_match') != 'yes' or not _NEEDED <= data.keys():
        return result

    methods = []
    try:
        replay, metrics = _review(parent, data)
        if replay['charge_basis'] == 'plan':
            strategy = '允许调整充热时段，原计划峰值仅供参考。'
        elif data.get('charge_basis') == 'plan' and 'charge_kw' in data:
            strategy = '充热功率与原计划峰值不同，按指定下限核对。'
        else:
            strategy = '按部件指定的功率下限核对。'
        strategy += (f"初始为空，充入时按 {100*replay['efficiency']:.8g}% 的总效率扣损，充满时限按该效率折算。"
                     '容量及双向持续功率取整件实测与系统上限中的较小值，逐段核对供需和库存。')
        if replay['missing_kwh']:
            action = '先核对首个缺热时段和此前的可充热量，再调整部件或供需。'
        elif replay['failed']:
            action = '核对未满足的部件要求，调整部件后重新回放。'
        else:
            action = '保留整件记录和本版供需回放结果。'
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        reason = str(exc) if isinstance(exc, ValueError) else '上游数据缺失或数值超出计算范围。'
        replay = dict(status='insufficient', summary='储热站回放未完成。'+reason,
                      missing_kwh=None, end_kwh=None, headers=[], rows=[])
        metrics = {'回放依据':f"上游储热站 v{parent['revision']}"}
        strategy = '先核对上游版本、原始供需和整件参数，再判断能否覆盖本周期。'
        action = '请复核上游供需、单位和引用版本。'
        methods = [dict(id='edit', label='核对条件', reason=action)]

    status, summary = replay['status'], replay['summary']
    replay.update(origin=spec['origin'].copy(), next=action, sample_eligible=status == 'feasible')
    steps = [dict(name='研究问题', state='ok', detail=spec['question'].strip()),
             dict(name='判据与适用范围', state='ok', detail=strategy),
             dict(name='储热站回放', state='ok' if status == 'feasible' else 'warn', detail=summary),
             dict(name='下一步', state='warn' if status == 'insufficient' else 'ok', detail=action)]
    return dict(result, decision='replayed', status=status, summary=summary, next=action,
                strategy=strategy, steps=steps, methods=methods, replay=replay,
                requirements=[dict(name=k, value=v) for k,v in metrics.items()])
