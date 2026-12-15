"""Compare two independently reviewed Kelvin-flow studies at fixed cooling conditions."""
import json
import re

from scripts import pore_study
from . import flow_cost, ideal_pressure, refinement, routing
from .evidence import digest


_INVALID = (ValueError, KeyError, IndexError, TypeError, AttributeError, ArithmeticError, OSError)
_FIELDS = ('study', 'project', 'revision', 'seq', 'kind', 'spec', 'system', 'investigation',
           'status', 'used', 'budget', 'chain', 'hydraulics', 'match', 'cell', 'route',
           'audit', 'events', 'parent', 'refinement', 'baseline', 'component')


def _require(condition):
    if not condition:
        raise ValueError('研究条件、原始记录或复核结果不一致。')


def _id(value):
    _require(isinstance(value, str) and re.fullmatch('[0-9a-f]{32}', value))
    return value


def _event(s, action):
    event, = [e for e in s['events'] if e['action'] == action]
    _id(event['run'])
    return event


def _flow_run(s):
    route, event = s['route'], _event(s, 'audit')
    run = event['run']
    _require(route['tool'] == event['tool'] == 'copper-flow' and event['ok'] is True)
    origin = route.get('memory', {}).get('exact')
    _require(digest(origin) == digest(event.get('origin')))
    launched = [e for e in s['events'] if e['action'] == 'launch']
    if route['reuse'] is not None:
        _require(event['reused'] is True and not launched and run == route['reuse'] == origin['run'])
    else:
        # A synchronous completion can reach audit before a launch event is saved.
        _require(event['reused'] is False and origin is None and len(launched) <= 1)
        if launched:
            _require(launched[0]['run'] == run and launched[0]['tool'] == 'copper-flow')
    return run


def _metadata(s):
    """Cheap screening only. Never read raw fields or invoke a plugin from find()."""
    cell, match = s['cell'], s['match']
    c, audit = s['component'], s['audit']
    _require(s['kind'] == 'cooling' and s['system']['status'] == 'insufficient'
             and s['investigation'] == 'flow' and s['refinement'] is True
             and s['chain'] is True and s['status'] == 'waiting' and s['readonly'] is False
             and type(s['revision']) is int and s['revision'] > 0 and s['used'] == 2 <= s['budget']
             and cell.keys() == {'pitch_mm', 'axis', 'ratio'}
             and digest(s['route']['inputs']) == digest(refinement.fine_inputs(cell)))
    _require(match['status'] == 'missing' and not match['records'] and not match['ambiguous']
             and match['missing'] == ['k1', 'k2'] and digest(match['target']) == digest(s['hydraulics'])
             and all(s['hydraulics']['layers'][k]['direction'].lower() == cell['axis']
                     for k in ('k1', 'k2')))
    grids, plate = audit['metrics'], c['audit']['metrics']
    _require(audit['ok'] is True and audit['usable'] is True
             and grids['study'] == 'refinement' and grids['sample_eligible'] is False
             and grids['groups'] == 4 and grids['trials'] == 12 and grids['axis'] == cell['axis']
             and [g['size'] for g in grids['grids']] == [24, 32, 48, 64]
             and grids['prior_mesh_delta'] > .05 and 0 <= grids['mesh_delta'] <= .05)
    _require(c['tool'] == 'foam-pressure' and c['audit']['ok'] is True
             and c['audit']['usable'] is True and c['audit']['sample_eligible'] is False
             and plate['sample_eligible'] is False and plate['assumed_layers'] == ['k1', 'k2']
             and plate['axis'] == cell['axis']
             and plate['ideal_k_m2'] == grids['permeability_m2'] == grids['grids'][-1]['k_m2'] > 0)
    anchor, component = _event(s, 'anchor'), _event(s, 'component')
    _require(anchor['run'] == s['baseline']['run'] and anchor['reused'] is True
             and component['run'] == c['run'] and component['tool'] == c['tool'] and component['ok'] is True)
    runs = (anchor['run'], _flow_run(s), component['run'])
    _require(len(set(runs)) == 3)
    protocol = digest([_id(s['project']), s['revision'], s['spec'], cell['axis'], cell['pitch_mm'],
                       s['hydraulics'], match])
    return dict(protocol=protocol, ratio=cell['ratio'], study=_id(s['study']),
                parent=_id(s['parent']), runs=runs)


def _pair(a, b):
    return (a['protocol'] == b['protocol'] and a['ratio'] != b['ratio']
            and a['study'] != b['study'] and a['parent'] != b['parent']
            and set(a['runs']).isdisjoint(b['runs']))


def find(lab, source):
    """Suggest the latest other strut ratio from the same design revision."""
    try:
        target = _metadata(source)
    except _INVALID:
        return None
    with lab.store.connect() as db:
        rows = db.execute("""SELECT study,state FROM studies
            WHERE project=? AND revision=? AND study!=? AND json_valid(state)
              AND json_extract(state,'$.refinement')=1 AND json_extract(state,'$.status')='waiting'
            ORDER BY updated DESC,rowid DESC""", (source['project'], source['revision'], source['study']))
        for row in rows:
            try:
                other = _metadata(json.loads(row['state']))
                if other['study'] == row['study'] and _pair(target, other):
                    return other['study']
            except _INVALID:
                continue
    return None


def _load(lab, study):
    with lab.store.connect() as db:
        row = db.execute('SELECT study,project,revision,seq,state FROM studies WHERE study=?',
                         (_id(study),)).fetchone()
    _require(row is not None)
    saved = json.loads(row['state'])
    _require(all(digest(saved[k]) == digest(row[k]) for k in ('study','project','revision','seq')))
    return saved


def _pin(s):
    # Research.read can add recommendations, links, trend and timing information.
    return digest({k:s[k] for k in _FIELDS if k in s})


def _arm(lab, s, runs):
    parent = _load(lab, s['parent'])
    _require(_flow_run(parent) == runs[0] and parent['chain'] is True
             and digest(parent['route']['inputs']) == digest(pore_study.validate(s['cell'])))
    base, fine, plate = (lab.read(run) for run in runs)
    original = routing.audit(lab, parent, base)
    if 'grids' not in parent['audit']['metrics']:
        # The first mesh reviewer archived aggregate metrics only.
        original['metrics'].pop('grids', None)
    _require(original['ok'] is True and original['usable'] is False
             and digest(original) == digest(parent['audit']))
    # This also binds the parent's immutable snapshot to the approved 64³ plan.
    combined = routing.audit(lab, s, fine)
    _require(digest(combined) == digest(s['audit']))
    checked = ideal_pressure.review(lab, s, combined, plate)
    _require(digest(checked) == digest(s['component']['audit']))

    groups = base['result']['groups'] + fine['result']['groups']
    drives = groups[-1]['trials']
    timing = flow_cost._timing(drives, 240)
    metrics = checked['metrics']
    arm = dict(study=s['study'], cell=s['cell'], base_run=runs[0], fine_run=runs[1], pressure_run=runs[2],
               grids=combined['metrics']['grids'], plate_kpa=metrics['plate'], margin_kpa=metrics['margin'],
               porous_pa=1000*(metrics['dp1']+metrics['dp2']),
               relative_drive_error=max(abs(t['k_m2']/g['trials'][0]['k_m2']-1)
                                        for g in groups for t in g['trials'][1:]),
               mask_hashes=[g['geo']['mask_sha256'] for g in groups],
               drive_k=[t['k_m2'] for t in drives], seconds=timing and timing['seconds'])
    # Lab.read annotates numeric experiments with an optional navigation link.
    snapshot = digest([_pin(s), _pin(parent), base, fine, {k:v for k,v in plate.items() if k!='previous'}])
    return arm, snapshot


def verify(lab, a, b):
    """Pin the actual saved studies, re-audit both archives and recheck current evidence."""
    try:
        _require(_pair(_metadata(a), _metadata(b)))
        saved = [_load(lab, s['study']) for s in (a, b)]
        _require(all(_pin(s) == _pin(given) for s, given in zip(saved, (a,b))))
        saved.sort(key=lambda s: s['cell']['ratio'])
        arms, snapshots = zip(*(_arm(lab, s, _metadata(s)['runs']) for s in saved))
        # Coarse masks can coincide. The finest samples must resolve both geometries.
        _require(arms[0]['mask_hashes'][-1] != arms[1]['mask_hashes'][-1])
        return dict(arms=list(arms), digest=digest([snapshots, arms]))
    except _INVALID:
        raise ValueError('两组须为同版同工况、仅杆径比不同且原始记录与假设压降均通过复核的 64³ 研究。') from None
