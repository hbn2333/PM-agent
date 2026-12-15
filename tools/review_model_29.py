"""Replay PM-Agent model review cases without submitting experiments or opening live projects."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent_core.orchestrator import Research
from diagnostics import diagnose
from lab import Lab
from plugin_host import evaluate_design
from topics import evaluate
from workbench import Store


def component(topic, question, **inputs):
    return dict(kind='research', topic=topic, question=question, inputs=inputs)


def storage_cases(store, core):
    rows = []
    for segments in (1, 2, 4):
        periods = [dict(hours=4 / segments, supply=100, demand=0) for _ in range(segments)]
        periods.append(dict(hours=4, supply=0, demand=20))
        design = dict(kind='storage', periods=periods, efficiency=.8, evidence='none')
        targets = evaluate_design(design)['storage_targets']
        request = component('general-storage', '现有模块能否覆盖负荷？',
                            capacity_kwh=targets['capacity_kwh'], charge_kw=targets['charge_kw'],
                            discharge_kw=targets['discharge_kw'], available_kwh=80,
                            available_charge_kw=25, available_discharge_kw=25, measured_match='yes')
        screened = evaluate(request, '演示用假设')
        replay = evaluate_design(dict(design, capacity=80, limit=25, evidence='tested'))
        station = store.save(dict(spec=design, name='分段对照'))
        linked = dict(request, origin=dict(id=station['id'],revision=station['revision']),
                      inputs=dict(request['inputs'],charge_basis='plan'))
        part = store.save(dict(spec=linked, name='整件回放', source='演示用假设'))
        state = core.start(dict(id=part['id'],revision=part['revision']))
        rows.append(dict(segments=segments, planned_peak_kw=targets['charge_kw'],
                         explicit_power_minimum=screened['status'], replay=replay['status'],
                         linked_plan=state['status'],missing_kwh=state['feedback']['missing_kwh']))
    return rows


def decisions(store, core):
    def record(spec, source='演示用假设', previous=None):
        key = dict(id=previous['id'], revision=previous['revision']) if previous else {}
        p = store.save(dict(key, spec=spec, name='隔离复现', source=source))
        state = core.start(dict(id=p['id'], revision=p['revision']))
        return p, dict(revision=p['revision'], decision=p['result']['decision'],
                       status=state['status'], summary=state['summary'], next_step=state['hint'])

    spec = component('foam-flow', '能否满足压降预算？', fluid='水', flow_l_min=6,
                     limit_kpa=3, measured_kpa=2.4, measured_match='yes')
    source = '演示假设，仅适用于 6 L/min'
    old, first = record(spec, source)
    updated = dict(spec, inputs=dict(spec['inputs'], flow_l_min=60))
    _, edited = record(updated, source, old)
    _, reset = record(dict(updated, inputs=dict(updated['inputs'], measured_match='unknown')))
    _, darcy = record(component('foam-flow', '压降能否满足预算？', fluid='水',
                                length_mm=10, velocity_m_s=.02, limit_kpa=3,
                                viscosity_mpa_s=1, k_m2=1e-10, darcy='yes'))
    _, projected = record(component('material', '导热率能否达到 25 W/(m·K)？',
                                    axial=30, transverse=10, angle=45))
    _, target = record(component('material', '导热率能否达到 25 W/(m·K)？',
                                 axial=30, transverse=10, angle=45, min_conductivity=25))
    _, idle = record(component('general-storage', '能否完成一次完整充放热？', capacity_kwh=100,
                               charge_kw=0, discharge_kw=0, available_kwh=100,
                               available_charge_kw=0, available_discharge_kw=0, measured_match='yes'))
    return dict(original_6=first, edited_60=edited, reset_60=reset,
                darcy=darcy, material=projected, material_target=target, zero_power=idle)


def convection(missing):
    rows=['step,residual,quantity,balance_error,minimum,maximum,flow_residual,flow_quantity,flow_balance_error']
    for i in range(7):
        value='' if missing and not i else '4'
        rows.append(f'{i},1e-8,10,1e-7,0,1,1e-8,{value},0.4')
    out=diagnose(dict(field='convection', mode='steady', csv='\n'.join(rows), rtol=1e-4, balance_tol=.001))
    return dict(status=out['status'], detail=out['detail'],
                flow_rows=sum('流场' in r[0] for r in out['table']['rows']))


def cooling():
    spec = dict(kind='cooling', load=2, inlet=25, max_temp=65, pump=18, other=12, flow=6,
                candidates=[dict(name='假定冷板', resistance=.018, drop=8)], evidence='tested')
    result=evaluate_design(spec)
    return dict(status=result['status'], summary=result['summary'], candidates=result['table']['rows'])


if __name__ == '__main__':
    with TemporaryDirectory() as tmp:
        store = Store(Path(tmp) / 'review.sqlite')
        lab = Lab(store)
        with patch.object(lab, 'start', side_effect=AssertionError('Unexpected experiment')):
            core = Research(lab)
            result = dict(storage=storage_cases(store, core), studies=decisions(store, core),
                          cooling=cooling(), incomplete=convection(True), paired=convection(False))
        print(json.dumps(result, ensure_ascii=False, indent=2))
