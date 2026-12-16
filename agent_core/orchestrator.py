"""Revision-bound research loop. Every action is authorized, reviewed and checkpointed."""
from datetime import datetime
import json
import re
import threading
import time
from uuid import uuid4

from plugin_host import evaluate_design
from workbench import Conflict, CONSULTING, dump
from . import advisor, planner, routing, exploration, inquiry, hypothesis_advisor, paired, ideal_pressure
from .evidence import Evidence, digest
from .heat_review import downstream
from . import next_test, refinement, flow_cost
from . import decisions, extensions
from . import flow_advisor, flow_pair, flow_questions, voxel_probe
from . import hotspot_trial, coupled, ltne
from .replay import replay
from .reviewer import review_plate

ACTIVE = ('ready','approval','paused','budget')
MAX_BUDGET = 8
THERMAL_STAGES = {
    'thermal_trial': ('copper-hotspot','trial','调用冷板热点插件'),
    'conjugate': ('copper-cht','coupled','调用 COMSOL 流热插件'),
    'ltne': ('copper-ltne','ltne','调用泡沫铜双温插件'),
}


def _now():
    return datetime.now().isoformat(timespec='seconds')


def _id(key):
    if not isinstance(key,str) or not re.fullmatch(r'[0-9a-f]{32}',key):
        raise ValueError('研究或实验编号无效。')
    return key


def _fraction(value):
    return type(value) in (int,float) and 0<value<1


def _event(s,key,label,reason,observation,**extra):
    s['events'].append(dict(action=key,label=label,reason=reason,observation=observation,
                            time=_now(),**extra))


def _selection(s):
    """Only the selected origin and executable conditions need fresh consent."""
    route=s.get('route') or {}
    return ({k:v for k,v in route.items() if k!='memory'},
            route.get('memory',{}).get('exact'),s.get('match'))


class Research:
    """Small synchronous actions. No DB lock is held across a plugin or model call."""
    def __init__(self,lab,*,auto_review=False):
        self.lab=lab
        self.store=lab.store
        self.auto_review=auto_review
        self.evidence=Evidence(lab)
        self._locks=[threading.Lock() for _ in range(32)]
        with self.store.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS studies(
                study TEXT PRIMARY KEY,project TEXT NOT NULL,revision INTEGER NOT NULL,
                seq INTEGER NOT NULL,updated TEXT NOT NULL,state TEXT NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS study_version ON studies(project,revision,updated)")

    def recover(self):
        """The owning server has already marked orphaned experiments interrupted."""
        with self.store.connect() as db:
            jobs=db.execute("""SELECT study,seq FROM studies
                              WHERE json_extract(state,'$.status')='running'""").fetchall()
        for row in jobs:
            try:
                self.advance(dict(study=row['study'],seq=row['seq'],action='collect'))
            except ValueError:
                # Another collector may have finished, or the run binding is invalid.
                continue

    def _watch(self,key,seq,run):
        # No solver submission, retry or model call is allowed during collection.
        while True:
            time.sleep(.6)
            try:
                with self.store.connect() as db:
                    record=db.execute('SELECT state FROM experiments WHERE run=?',(run,)).fetchone()
                if not record:
                    return
                if record['state']!='running':
                    self.advance(dict(study=key,seq=seq,action='collect'))
                    return
            except Conflict:
                current=self.read(key)
                if current['seq']!=seq or current['status']!='running':
                    return
            except ValueError:
                # A missing or mismatched experiment cannot be attributed to this study.
                return

    @staticmethod
    def _pending_record(db,s):
        run=s['pending']
        row=db.execute("""SELECT state,json_extract(plugin,'$.id') tool FROM experiments
                          WHERE run=? AND project=? AND revision=?""",
                       (run,s['project'],s['revision'])).fetchone()
        if not row or not any(e['action']=='launch' and e.get('run')==run and e.get('tool')==row['tool']
                              for e in s['events']):
            raise ValueError('实验与旧版启动记录不匹配，无法归档。')
        return row

    def _archive(self,s):
        """Only close the old launch. No audit, downstream plan or new budget step."""
        run=s['pending']
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=self._pending_record(db,s)
            state=row['state']
            if state=='running':
                return s
            summary={'finished':'旧版实验已结束，结果待复核。','failed':'旧版实验失败，已归档。',
                     'interrupted':'旧版实验已中断，已归档。'}.get(state)
            if not summary:
                raise ValueError('未确认旧版实验已经结束。')
            hint='请查阅原版本的实验记录。未执行后续计算，未将结果用于新版。'
            _event(s,'archive','归档旧版实验',summary,hint,tool=row['tool'],run=run,state=state)
            planner.finish(s,'archived',summary,hint)
            del s['pending']
            old=s['seq']
            s.update(seq=old+1,updated=_now())
            if db.execute("""UPDATE studies SET seq=?,updated=?,state=?
                        WHERE study=? AND project=? AND revision=? AND seq=?
                        AND json_extract(state,'$.status')='running'
                        AND json_extract(state,'$.pending')=?""",
                    (s['seq'],s['updated'],dump(s),s['study'],s['project'],s['revision'],old,run)).rowcount!=1:
                raise Conflict('研究进度已更新，请重新打开。')
        return s

    def index(self,key,revision):
        project=self.store.get(_id(key),revision)
        with self.store.connect() as db:
            rows=db.execute("""SELECT study,updated,json_extract(state,'$.status') status,
                json_extract(state,'$.investigation') investigation,
                json_extract(state,'$.summary') summary,json_extract(state,'$.used') used
                FROM studies WHERE project=? AND revision=? ORDER BY updated DESC,rowid DESC""",
                (key,revision))
            history=[dict(r) for r in rows]
        sources=[]
        if project['spec']['kind']=='storage' and project['result']['status']=='insufficient':
            sources=self.evidence.sources(key,revision)
        with self.store.connect() as db:
            feedback=decisions.feedback_index(db,key,revision)
        result=dict(history=history,sources=sources,feedback=feedback)
        if project['spec']['kind']=='research' and project['revision']==project['latest']:
            result['capabilities']=extensions.candidates(self.lab,key,revision,project['spec'],project['result'])
        if project['spec']['kind']=='research' and project['result']['status']=='insufficient':
            result['extensions']=self.lab.host.suggestions(project['spec'])
        return result

    def read(self,study):
        with self.store.connect() as db:
            row=db.execute('SELECT state FROM studies WHERE study=?',(_id(study),)).fetchone()
            if not row:
                raise ValueError('找不到研究记录。')
            s=json.loads(row['state'])
            current=self.store._current(db,s['project'])
            s['readonly']=current['revision']!=s['revision'] or current['lifecycle']=='deleted'
            kind=s.get('investigation')
            if kind=='conjugate' and s['status']=='tested':
                bundle=s['coupled']
                r=db.execute('SELECT result FROM experiments WHERE run=?',(bundle['run'],)).fetchone()
                bundle['probe']=coupled.probe(bundle['plan']['inputs'],json.loads(r['result']),
                                               bundle['result']['raw_digest']) if r else None
                if bundle['probe']:
                    bundle['pulse_check']=coupled.pulse_check(bundle['plan']['inputs'],bundle['probe'],
                                                              bundle['result']['calibration'])
                    verdict=bundle['result']['revisions'][0]['verdict']
                    pulse='温升偏差在 5% 内' if bundle['pulse_check']['within'] else '温升偏差超过 5%'
                    s['summary']=f'反演换热边界 · 集中稳态{verdict}，脉冲{pulse}'
            if (kind=='comparison' and s.get('rivals')) or kind in ('thermal_trial','conjugate'):
                target,link={'comparison':('thermal_trial','thermal_link'),'thermal_trial':('conjugate','coupled_link'),
                             'conjugate':('ltne','ltne_link')}[kind]
                s.pop(link,None)
                row=db.execute("""SELECT study FROM studies WHERE project=? AND revision=?
                    AND json_extract(state,'$.investigation')=?
                    AND json_extract(state,'$.status') NOT IN ('stopped','blocked')
                    AND json_extract(state,'$.parent')=? ORDER BY updated DESC,rowid DESC LIMIT 1""",
                    (s['project'],s['revision'],target,study)).fetchone()
                if row:
                    s[link]=row['study']
            self._pair_offer(s)
            refinement.archived(self.lab,s)
            if (s.get('replay') and s['status']=='conditional'
                    or s.get('investigation')=='flow' and s.get('diagnosis',{}).get('action')=='refine'
                    or s.get('investigation')=='contrast' and s['status']=='tested'
                    or s.get('investigation')=='heat' and s.get('audit',{}).get('ok')):
                rows=db.execute("""SELECT study,updated,json_extract(state,'$.summary') summary,
                    json_extract(state,'$.status') status FROM studies
                    WHERE project=? AND revision=? AND json_extract(state,'$.parent')=?
                    ORDER BY updated DESC,rowid DESC""",(s['project'],s['revision'],s['study']))
                s['followups']=[dict(r) for r in rows]
            if s.get('refinement'):
                flow_cost.feedback(self.lab,s)
                if s['kind']=='cooling' and s.get('component',{}).get('audit',{}).get('ok'):
                    peer=flow_pair.find(self.lab,s)
                    if peer:
                        s['compare_peer']=peer
                        row=db.execute("""SELECT study FROM studies WHERE project=? AND revision=?
                            AND json_extract(state,'$.investigation')='comparison'
                            AND json_extract(state,'$.status')!='stopped'
                            AND ((json_extract(state,'$.parent')=? AND json_extract(state,'$.compare')=?)
                            OR (json_extract(state,'$.parent')=? AND json_extract(state,'$.compare')=?))
                            ORDER BY updated DESC,rowid DESC LIMIT 1""",
                            (s['project'],s['revision'],study,peer,peer,study)).fetchone()
                        if row:
                            s['comparison_link']=row['study']
            elif s.get('diagnosis',{}).get('action')=='refine' and not s.get('followups'):
                s['diagnosis']['cost']=flow_cost.forecast(self.lab,s,s['diagnosis']['cost'])
            if 'window' in s and s.get('audit',{}).get('ok') and 'impact' not in s:
                s['impact']=downstream(s['spec'],s['window']['index'],s['audit']['metrics']['upper_kwh'])
            return next_test.annotate(s)

    @staticmethod
    def _pair_offer(s):
        if 'inquiry' in s:
            c=s['campaign']
            c.pop('pair_offer',None)
            if (s['status'] in ('solver','ready') and not s['readonly'] and not c['trials']
                    and not c.get('pair') and s['budget']-s['used']>=2):
                match=paired.match(c)
                if match:
                    c['pair_offer']=match

    def _save(self,s):
        self._pair_offer(s)
        next_test.annotate(s)
        s['updated']=_now()
        old=s['seq']
        s['seq']+=1
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                self.store._current(db,s['project'],s['revision'])
            except Conflict:
                # Lab.start pinned and submitted the run while this version was
                # current. A concurrent edit must not orphan that launch.
                if not old or s['status']!='running':
                    raise
                self._pending_record(db,s)
                s['readonly']=True
            if old==0:
                if s.get('investigation') in ('conjugate','ltne') and db.execute("""SELECT 1 FROM studies
                    WHERE project=? AND revision=? AND json_extract(state,'$.parent')=?
                    AND json_extract(state,'$.investigation')=?
                    AND json_extract(state,'$.status') NOT IN ('stopped','blocked')""",
                    (s['project'],s['revision'],s['parent'],s['investigation'])).fetchone():
                    raise Conflict('本次试验已有复核，请打开原记录。')
                db.execute('INSERT INTO studies VALUES(?,?,?,?,?,?)',
                    (s['study'],s['project'],s['revision'],s['seq'],s['updated'],dump(s)))
            elif db.execute("""UPDATE studies SET seq=?,updated=?,state=?
                    WHERE study=? AND seq=?""",(s['seq'],s['updated'],dump(s),s['study'],old)).rowcount!=1:
                raise Conflict('研究进度已更新，请重新打开。')
        return s

    def start(self,request):
        common={'id','revision','budget'}
        if (not isinstance(request,dict) or request.keys()-common-{'seed','lower','hydraulics','cell','chain','parent','thermal','explore','inquiry','refinement','compare','hotspot','conjugate','ltne'}
                or type(request.get('revision')) is not int):
            raise ValueError('研究设置无效。')
        extra=request.keys()-common
        if not (extra<={'seed','lower'} or extra in ({'parent','thermal'},{'parent','explore'},{'parent','inquiry'},{'parent','compare'})
                or extra=={'parent','refinement'} and request['refinement'] is True
                or extra=={'parent','hotspot'} and request['hotspot'] is True
                or extra=={'parent','conjugate'} and request['conjugate'] is True
                or extra=={'parent','ltne'} and request['ltne'] is True
                or extra in ({'hydraulics'},{'hydraulics','cell'},{'hydraulics','cell','chain'})):
            raise ValueError('请分别核对板型、充热边界或冷板引用条件。')
        if 'chain' in request and (type(request['chain']) is not bool or not request['cell']):
            raise ValueError('请为理想骨架明确选择是否串联压降复算。')
        key,rev=_id(request.get('id')),request['revision']
        budget=request.get('budget',1 if extra & {'hotspot','conjugate','ltne'} else 5)
        if type(budget) is not int or not 1<=budget<=MAX_BUDGET:
            raise ValueError('本次预算为 1 至 8 步。')
        with self.store.connect() as db:
            row=self.store._current(db,key,rev)
        spec=json.loads(row['spec'])
        # Recompute targets for projects saved before full precision fields existed.
        if spec['kind']=='research':
            if extra and extra!={'parent','refinement'}:
                raise ValueError('独立研究只接受本版登记的目标和方法。')
            with self.store.connect() as db:
                d=decisions.evaluate(db,spec,row['source'])
                previous=decisions.current_result(db,spec,row['source'],json.loads(row['result']))
            comparable=d if 'plan' in previous else {k:v for k,v in d.items() if k!='plan'}
            if digest(comparable)!=digest(previous):
                raise ValueError('研究方法或物理判据已变化，请保存新版本以确认更新。')
        else:
            d=evaluate_design(spec)
        seed,lower=request.get('seed'),request.get('lower')
        s=dict(study=uuid4().hex,project=key,revision=rev,seq=0,created=_now(),readonly=False,
               kind=spec['kind'],name=row['name'],design_source=row['source'],spec=spec,
               goal='核对系统约束并优先复用整件。缺少储热模块时，检查板型假设能否覆盖原供需。'
                    if spec['kind']=='storage' else '复核已有证据，定位影响选型的缺口。',
               system={k:d[k] for k in ('summary','status','next','requirements')},
               targets=d.get('storage_targets',{}),budget=budget,used=0,seed=seed,lower=lower,
               facts={},events=[],options=[],advice=None)
        if seed is not None:
            if s['kind']!='storage' or d['status']!='insufficient':
                raise ValueError('该工况无需分层板试算。')
            fp=self.evidence.plate()
            r=self.evidence.baseline(key,rev,_id(seed),fp)
            s.update(fingerprint=fp,inputs=r['inputs'],seed_digest=digest([r['inputs'],r['result']]))
            if lower is not None and (not _fraction(lower) or lower>=r['inputs']['utilization']):
                raise ValueError('假设下限须大于 0 且低于原可用比例。')
        elif lower is not None:
            raise ValueError('请先选择一条现有初筛记录。')
        if s['kind']=='research':
            s.update(goal=spec['question'],topic_plan=d,investigation='independent')
            _event(s,'goal','登记研究问题',s['goal'],d['summary'])
            for step in d['steps']:
                _event(s,'check',step['name'],d['strategy'],step['detail'])
            if d.get('replay'):
                s['feedback']=d['replay']
                _event(s,'feedback','回代原始约束','仅核对引用的上游版本，保留上游原判断。',d['replay']['summary'])
            if 'refinement' in request:
                s.update(parent=_id(request['parent']),investigation='flow',refinement=True)
            self._select(s)
            return self._save(s)
        _event(s,'system','核对系统目标','按本版输入复算，先查现有整件能否满足约束。',d['summary'],
               tool=spec['kind'],ok=True)
        if 'ltne' in request:
            if budget!=1 or spec['kind']!='cooling':
                raise ValueError('双温复核只接受一组冷板对照。')
            s.update(parent=_id(request['parent']),investigation='ltne')
            source,plan=self._ltne_anchor(s)
            if source.get('ltne_link'):
                raise ValueError('已有双温复核，请打开原记录。')
            s.update(goal=plan['question'],ltne=dict(plan=plan))
            _event(s,'anchor','重审局部热平衡依据',source['summary'],s['goal'],
                   tool='copper-cht',run=source['coupled']['run'],reused=True)
            _event(s,'register','登记双温试验和变流量工况',plan['controls'],plan['criterion'])
            planner.finish(s,'solver','已登记双温复核。','两档网格、四档相间换热，另查强耦合极限。')
        elif 'conjugate' in request:
            if budget!=1 or spec['kind']!='cooling':
                raise ValueError('单次流热复核仅支持一组冷板对照。')
            s.update(parent=_id(request['parent']),investigation='conjugate')
            source,plan=self._coupled_anchor(s)
            if source.get('coupled_link'):
                raise ValueError('已有流热复核，请打开原记录。')
            s.update(goal=plan['question'],coupled=dict(plan=plan))
            _event(s,'anchor','重审两条热学假设',source['summary'],s['goal'],
                   tool='copper-hotspot',run=source['trial']['run'],reused=True)
            _event(s,'register','预留集中加热作独立检验',plan['controls'],plan['criterion'])
            planner.finish(s,'solver','已登记 COMSOL 流热复核。','两档网格，共八组稳态和四组脉冲，附独立数值复核。')
        elif 'hotspot' in request:
            if budget!=1 or spec['kind']!='cooling':
                raise ValueError('冷板热学对照只接受一组配对计算。')
            s.update(parent=_id(request['parent']),investigation='thermal_trial',
                     goal='区分横向导热与单纯蓄热对热点响应的贡献。')
            self._design_hotspot(s)
        elif 'compare' in request:
            s.update(parent=_id(request['parent']),compare=_id(request['compare']),investigation='comparison',used=1)
            pair=self._verify_comparison(s)
            for tag,arm in zip('AB',pair['arms']):
                _event(s,'compare','复用并重审骨架 '+tag,
                       f"杆径比 {arm['cell']['ratio']:g}，对齐其余几何与回路条件。",
                       f"已复查四档网格、原始速度场及假设压降。多孔层 {arm['porous_pa']:.5g} Pa。",
                       run=arm['fine_run'],reused=True,ok=True,tool='copper-flow')
            self._plan_comparison(s,pair,'selection')
            c=s['comparison']
            _event(s,'forecast','登记竞争假设和判据',c['question'],c['protocol']['controls'])
        elif 'explore' in request or 'inquiry' in request:
            s.update(parent=_id(request['parent']),investigation='contrast')
            if 'inquiry' in request:
                s['inquiry']=request['inquiry']
                inquiry.initialize(self.lab,self.read,s)
            else:
                s['explore']=request['explore']
                parent=self.read(s['parent'])
                original=self.read(parent['parent']) if parent.get('parent') else None
                exploration.initialize(self.lab,s,parent,original)
            c=s['campaign']
            _event(s,'anchor','复核基准与供需',c['bounds']['reason'],
                   f"基准{c['metric_label']} {c['baseline_kwh']:.3f} kWh。",run=c['base']['run'],reused=True)
            _event(s,'forecast','登记问题与判据' if 'inquiry' in s else '提出假设与预筛',
                   s['hint'],s['summary'],alternatives=s['options'])
        elif 'refinement' in request:
            s.update(parent=_id(request['parent']),investigation='flow',refinement=True)
            self._select(s)
        elif 'parent' in request:
            s.update(parent=_id(request['parent']),thermal=request['thermal'],investigation='heat')
            self._select(s)
        elif 'hydraulics' in request and routing.cooling_gap(spec,d):
            s.update(hydraulics=request['hydraulics'],cell=request.get('cell'),investigation='flow',
                     chain=request.get('chain',False))
            self._select(s)
        else:
            planner.plan(s)
        return self._save(s)

    def _thermal_anchor(self,s):
        source=self.read(s['parent'])
        if (source.get('investigation')!='comparison' or source['project']!=s['project']
                or source['revision']!=s['revision'] or source['status']!='waiting'
                or source['readonly'] or digest(source['spec'])!=digest(s['spec'])
                or not source.get('rival_context') or 'voxel' not in source['comparison']):
            raise ValueError('请从同版已完成几何对照并保留两条热学草案的记录进入。')
        pair=self._verify_comparison(source)
        c=source['comparison']
        v=voxel_probe.run(*(a['cell'] for a in pair['arms']))
        check=flow_questions.analyze(pair,s['spec'],source['hydraulics'],c['focus'],v)
        if digest(check)!=digest(c) or check['selected']=='review':
            raise ValueError('原始输入、几何或试验方案需要复核。')
        context=source['rival_context']
        expected=flow_questions.analyze(pair,s['spec'],source['hydraulics'],context['focus'],
                                        v if 'voxel' in context else None)
        if digest(expected['context'])!=digest(context):
            raise ValueError('原始咨询条件不一致。')
        pin=digest([source['study'],pair['digest'],v,source['rivals'],context])
        if 'anchor' in s and s['anchor']!=pin:
            raise ValueError('原假设或依据已变化，请重新设计。')
        s['anchor']=pin
        return source

    def _design_hotspot(self,s):
        plugin=self.lab.host.lookup('copper-hotspot')
        if not plugin['enabled']:
            raise ValueError('冷板热点试验插件未启用。')
        parent=self._thermal_anchor(s)
        if parent.get('thermal_link'):
            raise ValueError('本次比较已有热学试验，请打开原记录。')
        if not CONSULTING.acquire(blocking=False):
            raise Conflict('Codex 正在处理其他咨询。')
        try:
            choice=hotspot_trial.design(parent)
        finally:
            CONSULTING.release()
        parent=self._thermal_anchor(s)
        plan=hotspot_trial.plan(parent,choice)
        s.update(trial=dict(plan=plan,choice=choice),fingerprint=plugin['fingerprint'])
        _event(s,'design','Codex 匹配预测并选择脉宽',s['goal'],plan['rationale'])
        _event(s,'register','登记工况与判据',plan['scope'],plan['controls'])
        planner.finish(s,'solver','已设计四组配对热试验，等待启动。','一组预算包含骨架导热、薄板温度响应与网格、换热边界复核。')

    def _coupled_anchor(self,s):
        parent=self.read(s['parent'])
        if (parent.get('investigation')!='thermal_trial' or parent['status']!='tested'
                or parent['readonly'] or parent['project']!=s['project'] or parent['revision']!=s['revision']
                or digest(parent['spec'])!=digest(s['spec']) or parent['used']!=1):
            raise ValueError('请从同版审查通过的热点研究继续。')
        comparison=self._thermal_anchor(parent)
        trial=parent['trial']
        original=hotspot_trial.plan(comparison,trial['choice'])
        record=self.lab.read(trial['run'])
        if (digest(original)!=digest(trial['plan']) or record['project']!=s['project']
                or record['revision']!=s['revision'] or record['state']!='finished'
                or record['plugin']['id']!='copper-hotspot' or record['plugin']['fingerprint']!=parent['fingerprint']
                or self.lab.host.lookup('copper-hotspot')['fingerprint']!=parent['fingerprint']
                or digest(record['inputs'])!=digest(original['inputs'])
                or not any(e.get('run')==trial['run'] and e['action']=='launch' for e in parent['events'])
                or digest(hotspot_trial.review(comparison,original,record['result']))!=digest(trial['result'])):
            raise ValueError('原始热点研究、插件或温度曲线复核不符。')
        plan=coupled.plan(parent,comparison)
        plugin=self.lab.host.lookup('copper-cht')
        pin=digest([parent['study'],parent['anchor'],trial,plan,plugin['fingerprint']])
        if not plugin['enabled'] or ('coupled' in s and (pin!=s['anchor']
                or s['fingerprint']!=plugin['fingerprint'] or digest(s['coupled']['plan'])!=digest(plan))):
            raise ValueError('流热对照依据或工具变化，需重新登记。')
        s.update(anchor=pin,fingerprint=plugin['fingerprint'])
        return parent,plan

    def _ltne_anchor(self,s):
        parent=self.read(s['parent'])
        if (parent.get('investigation')!='conjugate' or parent['status']!='tested' or parent['readonly']
                or parent['project']!=s['project'] or parent['revision']!=s['revision']
                or digest(parent['spec'])!=digest(s['spec']) or parent['used']!=1):
            raise ValueError('双温试验需要同版已完成的流热复核。')
        thermal,previous=self._coupled_anchor(parent)
        bundle=parent['coupled']
        record=self.lab.read(bundle['run'])
        old=thermal['trial']['result']
        if (record['project']!=s['project'] or record['revision']!=s['revision'] or record['state']!='finished'
                or record['plugin']['id']!='copper-cht' or record['plugin']['fingerprint']!=parent['fingerprint']
                or digest(record['inputs'])!=digest(previous['inputs'])
                or not any(e.get('run')==bundle['run'] and e['action']=='launch' for e in parent['events'])
                or digest(coupled.review(previous,old,record))!=digest(bundle['result'])):
            raise ValueError('原流热计算、审查结论或插件发生变化。')
        plan=ltne.plan(previous,old['media'])
        plugin=self.lab.host.lookup('copper-ltne')
        pin=digest([parent['study'],parent['anchor'],bundle['run'],bundle['result'],plan,plugin['fingerprint']])
        if not plugin['enabled'] or ('ltne' in s and (pin!=s['anchor']
                or s['fingerprint']!=plugin['fingerprint'] or digest(s['ltne']['plan'])!=digest(plan))):
            raise ValueError('双温试验依据或工具变化，需重新登记。')
        s.update(anchor=pin,fingerprint=plugin['fingerprint'])
        return parent,plan

    def _thermal_execution(self,s,action):
        kind=s['investigation']
        tool,key,title=THERMAL_STAGES[kind]
        bundle=s[key]
        def bound():
            if kind=='ltne':
                return self._ltne_anchor(s)
            if kind=='conjugate':
                return self._coupled_anchor(s)
            source=self._thermal_anchor(s)
            check=hotspot_trial.plan(source,s['trial']['choice'])
            spec=self.lab.host.lookup('copper-hotspot')
            if (digest(check)!=digest(s['trial']['plan']) or not spec['enabled']
                    or s['fingerprint']!=spec['fingerprint']):
                raise ValueError('试验条件或工具已变化，请重新设计。')
            return source,check
        status=s['status']
        if status=='solver' and action=='stop':
            planner.finish(s,'stopped','本轮热试验已停止。','未启动求解。')
            return self._save(s)
        if status=='solver' and action=='launch' and s['used']==0 and s['budget']==1:
            _,plan=bound()
            record=self.lab.start(dict(id=s['project'],revision=s['revision'],plugin=tool,
                fingerprint=s['fingerprint'],inputs=plan['inputs']),from_study=True)
            s.update(pending=record['run'],used=1)
            _event(s,'launch',title,
                   plan['controls'],plan.get('criterion','已提交骨架导热与薄板瞬态对照。'),
                   run=s['pending'],tool=tool)
            if record['state']=='running':
                planner.finish(s,'running','正在求解与复核两条热学假设。','完成后自动审查。')
                saved=self._save(s)
                if self.auto_review:
                    threading.Thread(target=self._watch,args=(s['study'],s['seq'],s['pending']),daemon=True).start()
                return saved
        elif status=='running' and action=='collect':
            record=self.lab.read(s['pending'])
            if record['state']=='running':
                return s
        else:
            raise ValueError('本轮只能确认启动一次已登记的热试验或收集结果。')
        try:
            if record['state']!='finished':
                raise ValueError('求解未完成。'+record['result'].get('detail',''))
            source,plan=bound()
            if (record['project']!=s['project'] or record['revision']!=s['revision']
                    or record['plugin']['id']!=tool or record['plugin']['fingerprint']!=s['fingerprint']
                    or record['run']!=s['pending'] or digest(record['inputs'])!=digest(plan['inputs'])
                    or not any(e.get('run')==record['run'] and e['action']=='launch' for e in s['events'])):
                raise ValueError('求解记录与本轮登记条件不一致。')
            if kind=='ltne':
                upstream=self.lab.read(source['coupled']['run'])['result']
                if digest(upstream)!=source['coupled']['result']['raw_digest']:
                    raise ValueError('单温参考解已变化。')
                result=ltne.review(plan,upstream['reference'],record)
            elif kind=='conjugate':
                result=coupled.review(plan,source['trial']['result'],record)
            else:
                result=hotspot_trial.review(source,plan,record['result'])
        except (KeyError,TypeError,IndexError,ValueError,ArithmeticError,RuntimeError,OSError) as exc:
            reason=str(exc) or '未能验证求解记录。'
            result=dict(audit=dict(ok=False,detail=reason),next='保留两条原假设，请核查依据后再设计。')
            _event(s,'audit','停止修订',reason,result['next'],ok=False)
            planner.finish(s,'blocked','审查未通过。',reason)
        else:
            _event(s,'audit','核对物性、守恒与网格',plan['scope'],result['audit']['detail'],ok=True)
            if kind in ('conjugate','ltne'):
                for r in result['revisions']:
                    _event(s,'revise',r['label'],r['reason'],r['verdict'])
                if kind=='ltne':
                    check=result['challenge']
                    _event(s,'transfer',check['label'],check['decision'],check['next'])
                    _event(s,'decide','回到系统热负荷',result['decision'],result['next'])
                    planner.finish(s,'tested',result['decision'],result['next'])
                else:
                    planner.finish(s,'tested','COMSOL 流热复核 · 标量边界'+result['revisions'][0]['verdict'],result['next'])
            else:
                for r in result['revisions']:
                    _event(s,'revise','修订'+('导热' if r['id']=='spread' else '蓄热')+'解释',r['reason'],r['revision'])
                a,b=result['revisions']
                planner.finish(s,'tested',f"横向导热 · {a['verdict']}　纯蓄热 · {b['verdict']}",result['next'])
        bundle.update(result=result,run=s.pop('pending'))
        return self._save(s)

    def _verify_comparison(self,s):
        a,b=(self.read(s[k]) for k in ('parent','compare'))
        if (s['kind']!='cooling' or any(x['project']!=s['project'] or x['revision']!=s['revision']
                or digest(x['spec'])!=digest(s['spec']) for x in (a,b))):
            raise ValueError('只能比较当前设计同一版本下的两份研究。')
        pair=flow_pair.verify(self.lab,a,b)
        old=s.get('comparison')
        if old and (pair['digest']!=old['digest'] or digest(pair['arms'])!=digest(old['arms'])
                    or digest(s['hydraulics'])!=digest(a['hydraulics'])):
            raise ValueError('两组研究的原始依据已变化，请重新比较。')
        s['hydraulics']=a['hydraulics']
        return pair

    @staticmethod
    def _plan_comparison(s,pair,focus,voxel=None):
        c=flow_questions.analyze(pair,s['spec'],s['hydraulics'],focus,voxel)
        s.update(comparison=c,goal=c['question'])
        t=next(t for t in c['tests'] if t['state']=='recommended')
        gap=c['arms'][1]['porous_pa']-c['arms'][0]['porous_pa']
        verdict='不同' if c['pivot']['switches'] else '相同'
        summary=f'多孔层压降差 {gap:+.4g} Pa，当前泵压判断{verdict}。'
        status='waiting'
        hint=t['reason']+' 建议下一步做'+t['label']+'。仅保留方案。'
        if t['id']=='voxel':
            status='ready' if s['used']<s['budget'] else 'budget'
            hint='先检验采样原点对两组孔隙率差的影响，无需启动流动求解。'
            if status=='budget':
                hint='需增加一步预算。'+hint
        elif t['id']=='review':
            summary='两组数值对照存在分歧，暂缓解释泵压差。'
        planner.finish(s,status,summary,hint)

    def _comparison(self,s,action,request):
        c=s['comparison']
        if s['status']=='stopped':
            raise ValueError('本轮比较已结束。')
        if action=='stop':
            _event(s,'stop','结束比较','研究者决定停止。',s['summary'])
            planner.finish(s,'stopped',s['summary'],'已保留判据、已有证据与方案。')
            return self._save(s)
        focus=c['focus']
        if action=='choose' and request.get('choice') in ('selection','mechanism'):
            focus=request['choice']
        elif action=='extend' and s['status']=='budget' and s['budget']==1:
            s['budget']=2
        elif (action in ('step','auto') and 'choice' not in request and s['status']=='ready'
              and s['used']<s['budget'] and c['selected']=='voxel' and 'voxel' not in c):
            pass
        elif action!='generate' or s.get('rivals'):
            raise ValueError('当前比较不支持此操作。新增流动求解和台架试验仅提供方案。')
        pair=self._verify_comparison(s)
        voxel=None
        if 'voxel' in c:
            voxel=voxel_probe.run(*(a['cell'] for a in pair['arms']))
            if digest(voxel)!=digest(c['voxel']):
                raise ValueError('采样对照记录与重算结果不一致，请重新比较。')
        checked=flow_questions.analyze(pair,s['spec'],s['hydraulics'],c['focus'],voxel)
        if digest(checked)!=digest(c):
            raise ValueError('比较依据或判据已变化，请重新建立比较。')
        if action=='generate':
            if not CONSULTING.acquire(blocking=False):
                raise Conflict('Codex 正在处理其他咨询。')
            try:
                ideas=flow_advisor.generate(checked['context'])
            finally:
                CONSULTING.release()
            self._verify_comparison(s)
            # Preserve what the model actually saw even if the focus changes later.
            s.update(rivals=ideas,rival_context=checked['context'])
            _event(s,'generate','Codex 提出补充解释',c['question'],
                   f'收到 {len(ideas)} 条待审阅草案。未更改证据、优先级或执行计划。')
            return self._save(s)
        if action in ('step','auto'):
            voxel=voxel_probe.run(*(a['cell'] for a in pair['arms']))
            s['used']+=1
            _event(s,'voxel','检验八个采样原点',c['protocol']['controls'],
                   f"孔隙率差 {voxel['min_gap']*100:.3f} 至 {voxel['max_gap']*100:.3f} 个百分点。"
                   '仅检验几何，未求解流动。')
        self._plan_comparison(s,pair,focus,voxel)
        _event(s,'plan','更新试验顺序',s['goal'],s['hint'])
        return self._save(s)

    def _select(self,s):
        parent=self.read(s['parent']) if s.get('parent') else None
        routing.select(self.lab,s,parent)
        if s.get('refinement') and not any(e['action']=='anchor' for e in s['events']):
            _event(s,'anchor','复查三档原始网格','保持物理几何、流向和驱动条件。',parent['audit']['reason'],
                   run=s['baseline']['run'],reused=True)
        _event(s,'select','比对可用证据与工具',s['hint'],s['summary'],alternatives=s['options'])

    def _check_anchor(self,s):
        if 'inquiry' in s:
            baseline=inquiry.anchor(self.lab,self.read,s)
            if s['campaign'].get('pair'):
                for t in s['campaign']['trials']:
                    inquiry.audit_trial(self.lab,s,t)
        else:
            parent=self.read(s['parent'])
            baseline=exploration.anchor(self.lab,s,parent,self.read(parent['parent']))
        if digest(baseline)!=digest(s['campaign']['base']):
            raise ValueError('基准已变化，请重新建立对照。')

    def _hypotheses(self,s,action,request):
        self._check_anchor(s)
        c=s['campaign']
        if action=='generate':
            if not CONSULTING.acquire(blocking=False):
                raise Conflict('Codex 正在处理其他咨询。')
            try:
                proposals=hypothesis_advisor.generate(c['context'])
            finally:
                CONSULTING.release()
            self._check_anchor(s)
            author='codex'
        else:
            proposals=[hypothesis_advisor.validate_proposal(request.get('proposal'))]
            match=request.get('match_wall',False)
            if type(match) is not bool:
                raise ValueError('配对选项无效。')
            if match:
                if proposals[0]['factor']!='aspect' or s['budget']<2:
                    raise ValueError('等体积配对需选择等体积改形，预算至少两组。')
                p=c['base']['inputs']
                new_area=proposals[0]['value']
                if not 0<new_area<=1e6:
                    raise ValueError('请核对迎热面积范围。')
                htc=float(format(new_area*p['htc']/p['area'],'.15g'))
                proposals.append(dict(factor='htc',value=htc,hypothesis='单独改变壁面换热能否达到同一检验线？',
                    mechanism='原板型保持不变，使壁面总热导与改形组相同。',
                    falsifier='按已登记的库存检验线与筛查余量判断。'))
            author='researcher'
        inquiry.screen(self.lab,s,proposals,author)
        _event(s,'generate','Codex 提出假设' if author=='codex' else '研究者提出假设',
               s['inquiry']['question'],f"收到 {len(proposals)} 项，保留 {len(c['candidates'])} 项候选。")
        _event(s,'screen','核对材料、历史与数值预估',s['hint'],s['summary'],alternatives=s['options'])
        return self._save(s)

    def _propose_contrast(self,s):
        if not CONSULTING.acquire(blocking=False):
            raise Conflict('Codex 正在处理其他咨询。')
        try:
            c=s['campaign']
            summary=dict(s['targets'],budget_left=s['budget']-s['used'],
                         capacity_estimate=c['baseline_kwh'],trial_target_kwh=c['target_kwh'],
                         conservative_ceiling_kwh=c['bounds']['conservative_ceiling_kwh'])
            advice=advisor.propose(s['options'],summary)
        finally:
            CONSULTING.release()
        if advice['choice'] not in [o['id'] for o in s['options']]:
            raise ValueError('模型建议超出对照范围。')
        s['advice']=advice
        _event(s,'advise','征求 Codex 建议',advice['reason'],advice['hypothesis'],
               choice=advice['choice'],alternatives=s['options'])
        return self._save(s)

    def _investigate(self,s,action,request):
        status=s['status']
        contrast=s['investigation']=='contrast'
        if 'inquiry' in s and status=='draft' and action in ('generate','submit'):
            return self._hypotheses(s,action,request)
        if 'inquiry' in s and action=='pair' and s['campaign'].get('pair_offer'):
            self._check_anchor(s)
            c=s['campaign']
            c['pair']=c.pop('pair_offer')
            s['options']=[o for o in s['options'] if o['id'] in (c['selected'],'pause')]
            s['advice']=None
            reason=f"两组壁面总热导均为 {c['pair']['ua_w_k']:.6g} W/K，固定铜与 PCM 用量。"
            _event(s,'pair','登记配对判据',reason,
                   f"比较两组{c['metric_label']}，差异须超过 {2*c['tolerance_kwh']:.4g} kWh。每组单独确认。")
            return self._save(s)
        if contrast and s['campaign'].get('pair') and action in ('choose','advise'):
            raise ValueError('已登记配对，不能换成其他提案。')
        if contrast and status=='tested' and action=='probe':
            self._check_anchor(s)
            observation=exploration.probe(self.lab,s)
            _event(s,'probe','推演热源条件','固定复核后的板型，分别调整净供热功率或时长。仅用快速模型。',observation)
            return self._save(s)
        if status=='running' and action=='collect':
            record=self.lab.read(s['pending'])
            if record['state']=='running':
                return s
            return self._audit(s,record,False)
        if status not in ('solver','ready','paused') and not (status=='draft' and action=='stop'):
            raise ValueError('当前阶段不可执行该动作。')
        if action=='stop':
            _event(s,'stop','结束本轮','保留研究依据。',s['summary'])
            planner.finish(s,'stopped','研究者已结束本轮。','可在研究记录中查阅。')
            return self._save(s)
        if action=='pause' and status!='paused':
            _event(s,'pause','暂停研究','等待核对假设和证据。',s['summary'])
            planner.finish(s,'paused','已暂停，原进度保留。','恢复时重新核对适用证据。')
            return self._save(s)
        if action=='resume' and status=='paused':
            if contrast:
                self._check_anchor(s)
                exploration.plan(self.lab,s,s['campaign']['selected'])
                _event(s,'resume','恢复对照','重新核对基准与实验记录。',s['summary'])
            else:
                self._select(s)
            return self._save(s)
        if contrast and action=='advise' and status in ('ready','solver'):
            return self._propose_contrast(s)
        if contrast and action=='choose' and status in ('ready','solver'):
            choice=request.get('choice')
            if not isinstance(choice,str):
                raise ValueError('请选择可用对照。')
            self._check_anchor(s)
            exploration.plan(self.lab,s,choice)
            s['advice']=None
            _event(s,'choose','调整对照顺序','只改变下一组选择，求解仍需确认。',s['summary'])
            return self._save(s)
        if not ((action=='launch' and status=='solver') or
                (status=='ready' and action in ('step','auto') and request.get('choice','inspect')=='inspect')):
            raise ValueError('请按当前计划确认计算，不能跳过授权。')
        if s['used']>=s['budget']:
            raise ValueError('已到本轮预算上限。')
        # Re-plan after a delay. A different option must be shown before it can run.
        old=_selection(s)
        if contrast:
            self._check_anchor(s)
            exploration.plan(self.lab,s,s['campaign']['selected'])
        else:
            routing.select(self.lab,s,self.read(s['parent']) if s.get('parent') else None)
        if old!=_selection(s) or status!=s['status']:
            _event(s,'replan','证据或工具已更新','取消原定执行。',s['summary'],alternatives=s['options'])
            return self._save(s)
        route=s['route']
        if route['reuse']:
            s['used']+=1
            return self._audit(s,None,True)
        record=self.lab.start(routing.request(self.lab,s),from_study=True)
        s['used']+=1
        if s['investigation']=='extension' and record['state']!='running':
            # Numeric extensions finish synchronously. An edit during their
            # execution must still leave a recoverable, version-pinned record.
            s['pending']=record['run']
            _event(s,'launch','运行数值扩展',route['reason'],route['label'],tool=route['tool'],run=record['run'])
            planner.finish(s,'running','扩展执行结束，正在审查。','核对本版输入、指纹和数值规则。')
            self._save(s)
            if s['readonly']:
                return self._archive(s)
            try:
                return self._audit(s,record,False)
            except Conflict:
                current=self.read(s['study'])
                if not current['readonly'] or current['status']!='running':
                    raise
                return self._archive(current)
        if record['state']!='running':
            return self._audit(s,record,False)
        s['pending']=record['run']
        _event(s,'launch','启动本机求解',route['reason'],route['label'],tool=route['tool'],
               run=record['run'],alternatives=s['options'])
        planner.finish(s,'running',route['label']+'正在运行。','结果返回后将独立审查。关闭窗口不影响本机计算，重新打开可继续核对。')
        saved=self._save(s)
        if self.auto_review:
            threading.Thread(target=self._watch,args=(s['study'],s['seq'],s['pending']),daemon=True).start()
        return saved

    def _audit(self,s,record,reused):
        route=s['route']
        run=route['reuse'] if reused else record['run']
        contrast=s['investigation']=='contrast'
        try:
            if contrast:
                self._check_anchor(s)
            if reused:
                record=self.lab.read(run)
            check=routing.audit(self.lab,s,record)
        except (RuntimeError,ValueError,KeyError,TypeError,OSError,ArithmeticError) as exc:
            detail=('历史实验记录损坏，无法读取。' if isinstance(exc,json.JSONDecodeError) else
                    str(exc)[:350] if isinstance(exc,ValueError) else '无法复核本次实验。')
            check=dict(ok=False,usable=False,reason=detail,next='检查实验条件与本机求解日志。',metrics={})
        s.pop('pending',None)
        s['audit']=check
        if check['ok'] and s.get('window'):
            s['impact']=downstream(s['spec'],s['window']['index'],check['metrics']['upper_kwh'])
        _event(s,'audit','审查 · '+route['label'],route['reason'],check['reason'],
               ok=check['ok'],tool=route['tool'],run=run,reused=reused,review=check['next'],
               origin=route.get('memory',{}).get('exact') if reused else None)
        if s['investigation']=='extension':
            check['run']=run
            extensions.conclude(self.store,s)
            if s.get('feedback'):
                _event(s,'feedback','按原版本复核系统约束',route['assumptions'],s['feedback']['summary'],run=run)
            _event(s,'decide','核对本层判据',s['summary'],s['hint'])
            return self._save(s)
        if route['tool']=='copper-flow':
            s['diagnosis']=refinement.diagnose(s,check,record)
            if s.get('refinement') and record and record['state'] in ('interrupted','failed'):
                s['chain_skip']='64³ 三次驱动未完成，不传递渗透率。'
                planner.finish(s,'stopped','加密已中断。'+check['reason'],
                               '保留现有实验。请排查原因，返回原研究后可重新制定计划并单独确认。')
                return self._save(s)
            if s.get('refinement'):
                flow_cost.feedback(self.lab,s)
            elif s['diagnosis']['action']=='refine':
                s['diagnosis']['cost']=flow_cost.forecast(self.lab,s,s['diagnosis']['cost'])
            d=s['diagnosis']
            _event(s,'diagnose','判断下一项数值试验',d['reason'],d['next'])
        if route['tool']=='copper-flow' and s.get('chain'):
            if not (check['ok'] and check['usable']):
                s['chain_skip']='骨架结果未通过数值筛查，未向冷板传递渗透率。'
            elif s['used']>=s['budget']:
                s['chain_skip']='本轮预算已用完，未执行压降复算。'
            else:
                request=ideal_pressure.build(self.lab,s,check)
                if request:
                    return self._component(s,request)
                s['chain_skip']='缺失层的方向、证据或插件条件不满足串联要求。'
            _event(s,'skip','停止压降复算',check['reason'],s['chain_skip'])
        if contrast and check['ok']:
            trial=exploration.feedback(s,check,run,reused)
            _event(s,'compare','核对预先登记的预测',trial['hypothesis'],
                   f"预估 {trial['predicted_kwh']:.3f}，COMSOL 复核 {trial['observed_kwh']:.3f} kWh。")
            try:
                exploration.decide(self.lab,s,trial)
            except Conflict:
                raise
            except (ValueError,RuntimeError,OSError,ArithmeticError) as exc:
                s['campaign']['selected']=None
                detail=str(exc)[:350] if isinstance(exc,ValueError) else '请核对其他运行记录和工具状态。'
                planner.finish(s,'review','已保存本组审查结果，后续计划需要复核。',detail)
            _event(s,'decide','根据结果更新计划',s['hint'],s['summary'],alternatives=s['options'])
            return self._save(s)
        if contrast:
            s['campaign']['selected']=None
            s.pop('impact',None)
        status=routing.outcome(route['tool'],check,standalone=s['kind']=='research')
        hint=s['diagnosis']['next'] if status=='tested' else check['next']
        if status=='tested' and s['kind']=='research' and route['tool']=='copper-flow':
            feedback=decisions.flow_feedback(self.store,s,check)
            if feedback:
                s['feedback']=feedback
                _event(s,'feedback','复核上游条件','以本轮审查通过的方向渗透率核对假设，不写入样品库。',
                       feedback['summary'],run=run)
                hint=feedback['summary']+' '+feedback['next']
        planner.finish(s,status,check['reason'],hint)
        return self._save(s)

    def _component(self,s,request):
        """The optional second step is one local arithmetic calculation, never another solver."""
        run=None
        try:
            record=self.lab.start(request,from_study=True)
            run=record['run']
            s['used']+=1
            check=ideal_pressure.review(self.lab,s,s['audit'],record)
        except Conflict:
            raise
        except (RuntimeError,ValueError,KeyError,TypeError,OSError,ArithmeticError) as exc:
            detail=str(exc)[:350] if isinstance(exc,ValueError) else '无法复核理想冷板压降。'
            check=dict(ok=False,usable=False,sample_eligible=False,reason=detail,
                       next='请核对压降插件、引用条件与本机运行状态。',metrics={})
        s['component']=dict(tool='foam-pressure',run=run,audit=check)
        _event(s,'component','假设复算 · 串联冷板压降',request['source'],check['reason'],
               run=run,ok=check['ok'],tool='foam-pressure',review=check['next'])
        planner.finish(s,'waiting' if check['ok'] else 'review',check['reason'],check['next'])
        return self._save(s)

    def advance(self,request):
        if not isinstance(request,dict) or type(request.get('seq')) is not int:
            raise ValueError('缺少研究进度。')
        key=_id(request.get('study'))
        action=request.get('action')
        extra={'approve':{'fraction'},'step':{'choice'},'choose':{'choice'},'submit':{'proposal','match_wall'}}
        if not isinstance(action,str) or request.keys()-{'study','action','seq'}-extra.get(action,set()):
            raise ValueError('不允许传入其他执行条件。')
        lock=self._locks[int(key[:4],16)%len(self._locks)]
        if not lock.acquire(blocking=False):
            raise Conflict('当前研究正在更新，请稍后重新打开。')
        try:
            s=self.read(key)
            if s['seq']!=request['seq']:
                raise Conflict('设计版本或研究进度已变化，请重新打开。')
            if s['readonly']:
                if action=='collect' and s['status']=='running':
                    return self._archive(s)
                raise Conflict('设计版本或研究进度已变化，请重新打开。')
            try:
                return self._advance(s,action,request)
            except Conflict:
                if action!='collect':
                    raise
                # A revision may have committed during review. Drop partial
                # decisions and archive only the original running checkpoint.
                current=self.read(key)
                if (not current['readonly'] or current['status']!='running'
                        or current['seq']!=request['seq']):
                    raise
                return self._archive(current)
        finally:
            lock.release()

    def _advance(self,s,action,request):
        if s.get('investigation') in THERMAL_STAGES:
            return self._thermal_execution(s,action)
        if s.get('investigation')=='comparison':
            return self._comparison(s,action,request)
        if s.get('investigation'):
            return self._investigate(s,action,request)
        status=s['status']
        if status not in ACTIVE:
            raise ValueError('本轮研究已结束，请查阅记录或新建一轮。')
        if action=='stop':
            _event(s,'stop','结束本轮','研究者决定停止。',s['summary'])
            planner.finish(s,'stopped','研究者已结束本轮。','已保留此前的输入、实验和审查记录。')
        elif action=='pause' and status in ('ready','approval'):
            _event(s,'pause','暂停研究','等待核对假设和证据。',s['summary'])
            planner.finish(s,'paused','已暂停，原进度保留。','补充资料后可恢复。若修改设计或依据，请另建一轮。')
        elif action=='resume' and status=='paused':
            planner.plan(s)
            _event(s,'resume','恢复研究','重新检查未解决的问题。',s['summary'])
        elif action=='extend' and status=='budget' and s['budget']<MAX_BUDGET:
            s['budget']=min(s['budget']+2,MAX_BUDGET)
            planner.plan(s)
            _event(s,'extend','调整步数预算','研究者授权继续。',f"总预算 {s['budget']} 步。")
        elif action=='advise' and status in ('ready','approval'):
            if not CONSULTING.acquire(blocking=False):
                raise Conflict('Codex 正在处理其他咨询。')
            try:
                suggestion=advisor.propose(*planner.model_input(s))
            finally:
                CONSULTING.release()
            if suggestion['choice'] not in [o['id'] for o in s['options']]:
                raise ValueError('模型建议超出允许动作。')
            s['advice']=suggestion
            _event(s,'advise','征求 Codex 建议',suggestion['reason'],suggestion['hypothesis'],
                   choice=suggestion['choice'],alternatives=s['options'])
        elif (action in ('step','auto') and status=='ready') or (action=='approve' and status=='approval'):
            chosen=request.get('choice',s['options'][0]['id'])
            option=next((o for o in s['options'] if o['id']==chosen),None)
            if not option or chosen=='pause' or (chosen=='adjust')!=(action=='approve'):
                raise ValueError('当前不允许这个动作。')
            fraction=None
            if action=='approve':
                fraction=request.get('fraction',s['proposed'])
                lo,hi=planner.latest(s)['fraction_range']
                if not _fraction(fraction) or not lo<=fraction<=hi:
                    raise ValueError('请在可选区间内指定 A 层比例。')
                _event(s,'approve','研究者确认改层厚','只对副本试算，保留原板型。',f'试算 A 层占比 {fraction:.6%}。')
            while True:
                self._run(s,option,fraction)
                self._save(s)
                if action=='step' or s['status']!='ready':
                    return s
                option=s['options'][0]
                fraction=None
        else:
            raise ValueError('该操作不适用于当前研究阶段。')
        return self._save(s)

    def _run(self,s,option,fraction):
        if s['used']>=s['budget'] or option['id']=='pause':
            raise ValueError('已到本轮预算上限。')
        key=option['id']
        info=dict(alternatives=s['options'],tool=option['tool'],recommended=bool(
            s['advice'] and s['advice']['choice']==key))
        s['used']+=1
        try:
            if self.evidence.plate()!=s['fingerprint']:
                raise ValueError('插件内容已经变化，请用当前版本重新初筛。')
            if key in ('baseline','challenge','adjust'):
                r,reused=self.evidence.execute(s,key,fraction)
                info.update(run=r['run'],reused=reused)
                review=review_plate(s['targets'],r['inputs'],r['result'])
                if not review['ok']:
                    raise ValueError(review['reason'])
                m=review['metrics']
                # Uniform alternatives were audited alongside the layered plate.
                m['cases']=r['result']['cases']
                s['facts'][key]=m
                note=(f"分层板 {m['capacity_kwh']:.3f} kWh、{m['power_kw']:.3f} kW。"+
                      ('通过初筛。' if m['candidate'] else '未同时满足两项目标。'))
                info.update(review=review['reason'])
            elif key in ('replay','nominal','retime'):
                metrics=planner.current_plate(s,key)
                checked=replay(s['spec'],s['targets'],metrics)
                if not checked['ok']:
                    raise ValueError(checked['reason'])
                checked['name']=metrics['name']
                s[key]=checked
                if key=='retime':
                    s.setdefault('attempts',[]).append(checked)
                    if checked['feasible']:
                        s.update(replay=checked,selected=metrics['name'])
                note=metrics['name']+' · '+checked['reason']
                info.update(review=checked['caution'])
            else:
                raise ValueError('无可用执行器。')
            _event(s,key,option['label'],option['reason'],note,ok=True,**info)
            planner.plan(s)
        except Conflict:
            raise
        except (RuntimeError,ValueError,ArithmeticError,KeyError,TypeError,OSError) as exc:
            msg=str(exc)[:350] if isinstance(exc,(RuntimeError,ValueError)) else '数据无效或计算中断。'
            _event(s,key,option['label'],option['reason'],msg,ok=False,**info)
            planner.finish(s,'review','本步未通过审查，已停止执行。',msg)
