"""Find a matching solver run. The caller still audits files and reapplies system limits."""
import json
import re

from scripts import pcm_transient, pore_study
from .evidence import digest

# A one-way compatibility exception for the verified 24/32/48 mesh driver.
# A future edit to the solver or geometry requires another explicit review.
FLOW_V1='487c4dbb05c9fed7f7a9df25cb76aaca95702d55c511cb0e7d1f67896710bcbd'
FLOW_V2='b2114b542ae6d44830836a2951129b162ce96451145ade72a503a5ccc3083c2a'
KERNEL_V1='a4bfec5bc7a086840d23e8c4cb48ab155da4e3a373cc6769977ba03754c1ca6b'


def compatible(tool,stored,current,inputs):
    return stored==current or (tool=='copper-flow' and stored==FLOW_V1 and current==FLOW_V2
        and inputs.get('study')=='mesh' and inputs.get('size') in (24,32,48))


_RANK = {'local': 0, 'revision': 1, 'project': 2}
_FIELDS = {
    'area':'迎热面积', 'thickness':'板厚', 'fraction':'层厚占比',
    'eps_a':'A 层孔隙率', 'eps_b':'B 层孔隙率', 'k_a':'A 层导热率', 'k_b':'B 层导热率',
    'density':'PCM 密度', 'latent':'相变潜热', 'utilization':'可用比例', 'delta':'温差',
    'htc':'壁面换热系数', 'pcm_cp':'PCM 比热', 'hours':'充热时长', 'charge_kw':'净供热功率',
    'axis':'流向', 'pitch_mm':'周期边长', 'ratio':'杆径比', 'size':'网格',
    'study':'对照类型', 'max_steps':'最大步数', 'reuse':'驱动记录复用设置',
}
_NO_MATCH = '历史实验的来源、条件或内容已变化，请重新核对。'


def _identifier(value):
    return isinstance(value,str) and re.fullmatch('[a-f0-9]{32}',value) is not None


def _valid_owner(project,revision):
    return _identifier(project) and type(revision) is int and revision>0


def _physical(tool,inputs):
    # Both validators reject bool masquerading as a number. The flow validator
    # supplies defaults for new work, but an archived run must specify every key.
    if tool=='pcm-transient':
        params=pcm_transient.validate(inputs)
        params.pop('source',None)
        return params
    if tool=='copper-flow':
        params=pore_study.validate(inputs)
        if params.keys()!=inputs.keys():
            raise ValueError('历史流动实验需要完整的网格和求解设置。')
        return params
    raise ValueError('仅支持充热窗口与理想骨架流动记录。')


def _scope(project,revision,row):
    if row['project']!=project:
        return 'project'
    return 'local' if row['revision']==revision else 'revision'


def _audited(db,row,tool):
    # Only the owning design can supply the original numerical review. A failed
    # grid criterion is useful too: the audit may be ok while usable is false.
    events=db.execute("""SELECT json_extract(state,'$.events') FROM studies
        WHERE project=? AND revision=? AND json_valid(state)
        AND json_type(state,'$.events')='array' ORDER BY updated DESC,rowid DESC""",
        (row['project'],row['revision']))
    for entry in events:
        for e in reversed(json.loads(entry[0])):
            if (isinstance(e,dict) and e.get('action')=='audit' and e.get('tool')==tool
                    and e.get('run')==row['run']):
                return e.get('ok') is True
    return False


def _different(db,row,expected,scope,tool,fp):
    """Report one blocking category. Never export arbitrary keys or values."""
    try:
        actual=_physical(tool,json.loads(row['inputs']))
    except (ValueError,TypeError,OverflowError):
        return ['inputs'],'输入条件不完整或类型错误，无法确认工况。'
    fields=[key for key in _FIELDS if key in expected and actual[key]!=expected[key]]
    if fields:
        return fields,'、'.join(_FIELDS[key] for key in fields)+'不同。'
    if not compatible(tool,row['fp'],fp,expected):
        return ['fingerprint'],'插件指纹已变化，需重新核对求解模型。'
    if row['state']!='finished' or tool=='copper-flow' and row['outcome']=='stopped':
        return ['state'],'该次求解未完成，没有可复核的完整结果。'
    if scope!='local' and not _audited(db,row,tool):
        return ['audit'],'来源版本缺少通过数值审查的记录。'
    return [],''


def _snapshot(db,project,revision,run):
    # Bind the original snapshot to this destination. Do not bind a ranking:
    # newly completed studies must not invalidate an older selection.
    row=db.execute("""SELECT run,project,revision,started,ended,state,plugin,inputs,result
                      FROM experiments WHERE run=?""",(run,)).fetchone()
    if not row:
        raise ValueError(_NO_MATCH)
    raw=dict(row)
    exact=dict(run=run, project=row['project'], revision=row['revision'],
               scope=_scope(project,revision,row),digest=digest([project,revision,raw]))
    return exact,raw


def lookup(lab,project,revision,tool,fingerprint,inputs):
    """Prefer the same revision, then older revisions, then other local projects."""
    if not _valid_owner(project,revision) or not isinstance(fingerprint,str) or not fingerprint:
        raise ValueError('请核对项目、版本和求解插件指纹。')
    expected=_physical(tool,inputs)
    chosen=None
    near={}
    with lab.store.connect() as db:
        db.execute('BEGIN')
        rows=db.execute("""SELECT run,project,revision,state,inputs,
            CASE WHEN json_valid(result) THEN json_extract(result,'$.status') END outcome,
            json_extract(plugin,'$.fingerprint') fp FROM experiments
            WHERE json_valid(plugin) AND json_extract(plugin,'$.id')=?
              AND NOT EXISTS (SELECT 1 FROM project_flags
                              WHERE id=experiments.project AND deleted_at IS NOT NULL)
              AND (project!=? OR revision<=?) ORDER BY rowid DESC""",(tool,project,revision))
        for row in rows:
            if not _identifier(row['run']) or not _valid_owner(row['project'],row['revision']):
                continue
            scope=_scope(project,revision,row)
            rank=(_RANK[scope],-row['revision'] if scope=='revision' else 0)
            fields,reason=_different(db,row,expected,scope,tool,fingerprint)
            if not fields:
                if chosen is None or rank<chosen[0]:
                    chosen=rank,row['run']
                continue
            # Closest physical matches first. Collapse repeated identical reasons.
            priority=(len(fields),fields[0] in _FIELDS,rank)
            key=tuple(fields)
            if key not in near or priority<near[key][0]:
                item=dict(run=row['run'],project=row['project'],revision=row['revision'],
                          scope=scope,reason=reason,fields=fields)
                near[key]=priority,item
        exact=_snapshot(db,project,revision,chosen[1])[0] if chosen else None
    nearest=sorted(near.values(),key=lambda entry:entry[0])[:3]
    return dict(exact=exact,near=[item for _,item in nearest])


def verify(lab,s,route,record):
    """Recheck the pinned run against storage, not whichever run would win today."""
    try:
        project,revision=s['project'],s['revision']
        tool,fp,run=route['tool'],route['fingerprint'],route['reuse']
        exact=route['memory']['exact']
        if (not _valid_owner(project,revision) or not _identifier(run)
                or not isinstance(fp,str) or not fp or not isinstance(exact,dict)):
            raise ValueError(_NO_MATCH)
        expected=_physical(tool,route['inputs'])
        with lab.store.connect() as db:
            db.execute('BEGIN')
            current,raw=_snapshot(db,project,revision,run)
            if (digest(current)!=digest(exact) or not _valid_owner(raw['project'],raw['revision'])
                    or current['scope']=='revision' and raw['revision']>=revision):
                raise ValueError(_NO_MATCH)
            saved=raw | {k:json.loads(raw[k]) for k in ('plugin','inputs','result')}
            if digest(record)!=digest(saved) or saved['plugin']['id']!=tool:
                raise ValueError(_NO_MATCH)
            result=saved['result']
            row=raw | {'fp':saved['plugin']['fingerprint'],
                       'outcome':result.get('status') if isinstance(result,dict) else None}
            fields,_=_different(db,row,expected,current['scope'],tool,fp)
            if fields:
                raise ValueError(_NO_MATCH)
    except (KeyError,TypeError,OverflowError,ValueError):
        raise ValueError(_NO_MATCH) from None
    return True
