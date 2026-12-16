"""Project-scoped, immutable experiment snapshots. Checks never approve a design."""
import json
import re
from datetime import datetime
from fractions import Fraction
import threading
import uuid

from diagnostics import diagnose
from evidence import Evidence, applicability
from plugin_host import Host, SHIPPED, bindings, evaluate_design, number
from scripts import flow_pilot, pore_study, rbc, poiseuille, scalar, kelvin_mpi, comsol_macro
from scripts import comsol_model
from agent_core import computation
from workbench import BUSY, dump, run_solver

MPI_MODELS = {'rbc-mpi':rbc, 'poiseuille-mpi':poiseuille, 'kelvin-mpi':kelvin_mpi,
              **{kind+'-mpi':scalar.Scalar(kind) for kind in ('heat','mass','phase')}}
LOCAL_MODELS = {**MPI_MODELS, computation.COMSOL:comsol_macro, computation.BUILDER:comsol_model}
PILOTS = {'flow-pilot':flow_pilot, 'copper-flow':pore_study, **LOCAL_MODELS}


def _compute_plan(row, plugin, values):
    """Look up the physics and the permitted reference case from the pinned design."""
    import topics
    spec=json.loads(row['spec'])
    if spec.get('kind')!='research':
        raise ValueError('请先打开匹配的研究。')
    cap=computation.bind(spec,topics.evaluate(spec,row['source'])).get('compute')
    if not cap or cap['plugin']!=plugin:
        raise ValueError('求解器与当前研究的物理场不符。')
    if values.get('reference',False) is not cap['reference']:
        raise ValueError('该算例的适用范围不同。请从项目打开并核对独立对照条件。')
    args={k:v for k,v in values.items() if k not in ('max_steps','reference')}
    if plugin=='rbc-mpi':
        args['reference']=cap['reference']
    if plugin==computation.COMSOL:
        if args.get('model',cap['defaults']['model'])!=cap['defaults']['model']:
            raise ValueError('COMSOL 模型与研究版本不符，请核对当前求解模型。')
        args=cap['defaults']|args
    plan=LOCAL_MODELS[plugin].plan(spec,**args)
    plan['reference']=cap['reference']
    return plan

def _time():
    return datetime.now().isoformat(timespec='seconds')


def _transient_solver(key):
    if key=='copper-ltne':
        from scripts import ltne_study
        return ltne_study
    if key=='copper-cht':
        from scripts import conjugate
        return conjugate
    if key=='pcm-transient':
        from scripts import pcm_transient
        return pcm_transient
    if key=='copper-hotspot':
        from scripts import hotspot
        return hotspot
    raise ValueError('未知瞬态插件')


class Lab:
    def __init__(self, store):
        self.store = store
        self.host = Host()
        self.evidence = Evidence(store)
        self.gate = threading.Lock()
        self._stops = {}
        self._stop_lock = threading.Lock()
        with store.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS experiments(
                run TEXT PRIMARY KEY, project TEXT NOT NULL, revision INTEGER NOT NULL,
                started TEXT NOT NULL, ended TEXT, state TEXT NOT NULL,
                plugin TEXT NOT NULL, inputs TEXT NOT NULL, result TEXT NOT NULL)""")
            db.execute("""CREATE INDEX IF NOT EXISTS by_version ON experiments(project,revision)""")

    def recover(self):
        # Only the single service process which owns the listening socket calls this.
        with self.store.connect() as db:
            db.execute("""UPDATE experiments SET state='interrupted',ended=?,result=?
                WHERE state='running'""", (_time(), dump({'detail':'服务重启，未确认运行完成。请核对本地日志。'})))

    def list(self, project, revision):
        with self.store.connect() as db:
            rows = db.execute("""SELECT run,started,ended,state,
                json_extract(plugin,'$.name') name,json_extract(plugin,'$.layer') layer,
                json_extract(plugin,'$.id') plugin,
                CASE WHEN json_extract(plugin,'$.mode') IN ('numeric','pilot','screen')
                       OR json_extract(plugin,'$.id') IN ('copper-hotspot','copper-cht','copper-ltne')
                     THEN json_extract(result,'$.source')
                     ELSE json_extract(inputs,'$.source') END AS source,
                json_extract(result,'$.status') status,
                json_extract(result,'$.verified') verified,
                json_array_length(result,'$.warnings') warnings FROM experiments
                WHERE project=? AND revision=? ORDER BY rowid DESC""",(project,revision))
            return [dict(r) for r in rows]

    def read(self, run):
        with self.store.connect() as db:
            row = db.execute('SELECT * FROM experiments WHERE run=?',(run,)).fetchone()
            if not row:
                raise ValueError('找不到实验记录')
            record = {k:json.loads(row[k]) if k in ('inputs','result','plugin') else row[k]
                      for k in row.keys()}
            if record['plugin']['mode']=='numeric' and record['state']=='finished':
                previous = db.execute("""SELECT run FROM experiments
                    WHERE project=? AND revision=? AND state='finished'
                      AND rowid < (SELECT rowid FROM experiments WHERE run=?)
                      AND json_extract(plugin,'$.id')=?
                      AND json_extract(plugin,'$.fingerprint')=?
                    ORDER BY rowid DESC LIMIT 1""",
                    (row['project'], row['revision'], run, record['plugin']['id'],
                     record['plugin']['fingerprint'])).fetchone()
                if previous:
                    record['previous']=previous['run']
            return record

    def match(self, request):
        if not isinstance(request,dict) or request.keys()!={'flow','area','references'}:
            raise ValueError('请核对流量、截面积和引用条件')
        refs=request['references']
        if not isinstance(refs,dict) or refs.keys()!={'fluid','temperature','layers'}:
            raise ValueError('需要流体、温度和分层引用')
        layers=refs['layers']
        if not isinstance(layers,dict) or not layers or layers.keys()-{'k1','k2'}:
            raise ValueError('仅支持第一、二层渗透率')
        if not isinstance(refs['fluid'],str) or not refs['fluid'].strip():
            raise ValueError('请填写目标流体')
        area,flow=number(request['area']),number(request['flow'])
        if area<=0 or flow<=0:
            raise ValueError('流量和总迎流面积必须大于零')
        # Mirror the pressure plugin's conversion from decimal L/min and cm².
        speed=float(Fraction(str(flow))/(6*Fraction(str(area))))
        if speed<=0:
            raise ValueError('表观速度过小，请复核输入单位')
        records={}
        for key,target in layers.items():
            if not isinstance(target,dict) or target.keys()!={'id','sample','direction'}:
                raise ValueError('引用须包含记录号、目标样品与流向')
            row=self.evidence.read(target['id'])
            errors=applicability(row, sample=target['sample'],direction=target['direction'],
                                 fluid=refs['fluid'],temperature=refs['temperature'],speed=speed)
            if errors:
                raise ValueError(f'第 {key[-1]} 层　'+''.join(errors))
            records[key]=row
        return dict(speed=speed, references=refs,records=records)

    def compute_plan(self, key, revision, plugin, **values):
        with self.store.connect() as db:
            row = self.store._current(db,key,revision)
            return _compute_plan(row,plugin,values)

    def rbc_plan(self, key, revision, height, processes):
        return self.compute_plan(key,revision,'rbc-mpi',height=height,processes=processes)

    def comsol_file(self,run,name):
        if name not in ('result.mph','field.csv','model.json') or not re.fullmatch('[a-f0-9]{32}',run):
            raise ValueError('无效的 COMSOL 文件请求。')
        record=self.read(run)
        result=record['result']
        plugin=record['plugin']['id']
        if (plugin not in (computation.COMSOL,computation.BUILDER) or record['state']!='finished'
                or name=='model.json' and plugin!=computation.BUILDER
                or result.get('ok') is not True or result.get('run_id')!=run):
            raise ValueError('没有通过完整性检查的 COMSOL 结果。')
        root=LOCAL_MODELS[plugin].OUTPUT.resolve()
        path=root/run/name
        if path.resolve()!=path or not path.is_file():
            raise ValueError('本机实验文件已移动或不存在。')
        return path

    def stop(self,run):
        with self._stop_lock:
            control=self._stops.get(run)
            if control is None:
                raise ValueError('该排查已结束或未运行')
            control.set()
        return {'run':run,'requested':True}

    def _pilot(self,run,spec,args):
        with self._stop_lock:
            event=self._stops[run]
        def update(data):
            with self.store.connect() as db:
                db.execute("UPDATE experiments SET result=? WHERE run=? AND state='running'",
                           (dump(data),run))
        if not BUSY.acquire(blocking=False):
            raise RuntimeError('本机正在运行基准检查。')
        try:
            options = {}
            if spec['id']=='copper-flow' and args['reuse']:
                with self.store.connect() as db:
                    rows = db.execute("""SELECT result FROM experiments
                        WHERE project=(SELECT project FROM experiments WHERE run=?)
                        AND state='finished' AND json_extract(plugin,'$.id')=?
                        AND json_extract(plugin,'$.fingerprint')=?
                        AND json_extract(inputs,'$.max_steps')=?
                        AND json_extract(inputs,'$.pitch_mm')=?
                        AND json_extract(inputs,'$.axis')=?
                        ORDER BY rowid DESC LIMIT 24""",
                        (run,spec['id'],spec['fingerprint'],args['max_steps'],args['pitch_mm'],args['axis']))
                    options['prior']=[json.loads(row[0]) for row in rows]
            return PILOTS[spec['id']].run(args,progress=update,stopped=event.is_set,run_id=run,**options)
        finally:
            BUSY.release()

    def start(self, request, *, from_study=False, chat_run=None):
        spec = self.host.lookup(request['plugin'])
        if not spec['enabled']:
            raise ValueError('插件未启用或文件已改变')
        if request.get('fingerprint',spec['fingerprint'])!=spec['fingerprint']:
            raise ValueError('插件已更新，请重新打开插件面板')
        key, rev, args = request['id'], request['revision'], request.get('inputs',{})
        mode = spec['mode']
        context = {}
        if mode=='transient':
            if not from_study:
                if spec['id']=='copper-ltne':
                    raise ValueError('请从已审查的流热复核登记双温试验。')
                if spec['id']=='copper-cht':
                    raise ValueError('请从已审查的热点研究登记流热对照。')
                if spec['id']=='copper-hotspot':
                    raise ValueError('请从冷板研究计划的“比较两种杆径”进入热点对照。')
                raise ValueError('请从研究计划确认瞬态充热复核。')
            args=_transient_solver(spec['id']).validate(args)
        if mode=='numeric':
            source=request.get('source','')
            if not isinstance(source,str) or len(source)>200:
                raise ValueError('请使用 200 字以内的参数来源')
            context['source']=source.strip()
        if not isinstance(args,dict) or len(dump(args))>190000:
            raise ValueError('输入须为对象，最多 190000 字符')
        if mode not in ('monitor','numeric','pilot','screen','transient') and args:
            raise ValueError('此插件不能接收额外参数')
        if mode=='pilot':
            if spec['id']==computation.COMSOL and not comsol_macro.DEFAULTS.keys()<=args.keys():
                raise ValueError('请在 COMSOL 设置中确认完整参数。')
            if spec['id'] in LOCAL_MODELS and 'reference' in args:
                if args['reference'] is not True:
                    raise ValueError('请明确确认独立对照条件。')
                args=LOCAL_MODELS[spec['id']].validate({k:v for k,v in args.items() if k!='reference'})
                args['reference']=True
            else:
                args=PILOTS[spec['id']].validate(args)
            if spec['id']=='copper-flow' and args['size']==64 and not from_study:
                raise ValueError('64³ 加密只允许从数值诊断计划确认。')
        if 'references' in request:
            if spec['id']!='foam-pressure' or spec['fingerprint']!=SHIPPED['foam-pressure']:
                raise ValueError('仅随附的冷板压降插件可使用渗透率引用')
            matched=self.match(dict(flow=args.get('flow'),area=args.get('area'),
                                    references=request['references']))
            for field,row in matched['records'].items():
                if number(args.get(field))!=row['permeability']:
                    raise ValueError(f'第 {field[-1]} 层渗透率与引用不符，请重新核对或改为手动输入。')
            context['evidence']=matched
        if mode=='monitor':
            if args.keys()-{'csv','mode','rtol','balance_tol','lower_bound','upper_bound','source','field'}:
                raise ValueError('只允许监测列、来源和阈值')
            if not isinstance(args.get('source',''),str) or len(args.get('source',''))>200:
                raise ValueError('请使用 200 字以内的工况说明')
        run = chat_run or uuid.uuid4().hex
        background = mode in ('experiment','check','numeric','pilot','transient')
        if background and not self.gate.acquire(blocking=False):
            raise ValueError('本机仍在运行其他插件，请稍后重试。')
        try:
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                current = self.store._current(db,key,rev)
                if spec['id'] in LOCAL_MODELS:
                    # Recompute from the pinned project. Never accept a client-supplied
                    # executable, resource budget or free-form solver arguments.
                    args['plan']=_compute_plan(current,spec['id'],args)
                    if not args['plan']['ready']:
                        raise ValueError(args['plan']['detail'])
                if mode=='screen':
                    import copper
                    context = copper.evaluate(json.loads(current['spec']),args)
                    context['design_source'] = current['source']
                if mode=='numeric':
                    design=json.loads(current['spec'])
                    context['design_values']=bindings(design,spec['inputs'])
                if mode=='design':
                    inputs = json.loads(current['spec'])
                    if inputs['kind']!=spec['id']:
                        raise ValueError('当前任务类型不匹配，请先创建相应设计。')
                    args = {'spec':inputs,'source':current['source']}
                db.execute("""INSERT INTO experiments(run,project,revision,started,state,plugin,inputs,result)
                        VALUES(?,?,?,?,'running',?,?,'{}')""",
                        (run,key,rev,_time(),dump(spec),dump(args)))
        except Exception:
            if background:
                self.gate.release()
            raise
        if mode in ('experiment','check','pilot','transient'):
            if mode=='pilot':
                with self._stop_lock:
                    self._stops[run]=threading.Event()
            try:
                threading.Thread(target=self._finish,args=(run,spec,args,True),daemon=True).start()
            except RuntimeError:
                with self._stop_lock:
                    self._stops.pop(run,None)
                self.gate.release()
                with self.store.connect() as db:
                    db.execute("UPDATE experiments SET state='failed',ended=?,result=? WHERE run=?",
                               (_time(),dump({'detail':'未能启动后台任务'}),run))
                raise
        else:
            self._finish(run,spec,args,background,context)
        return self.read(run)

    def _finish(self, run, spec, args, release, context=None):
        try:
            state = 'finished'
            try:
                mode = spec['mode']
                if mode=='design':
                    result = evaluate_design(args['spec'])
                    result.update(detail=result['summary'], findings=result['checks'])
                elif mode=='screen':
                    result = context
                    context = None
                elif mode=='monitor':
                    result = diagnose(args)
                elif mode=='numeric':
                    result = self.host.execute(spec['id'],args,spec['fingerprint'])
                elif mode=='transient':
                    if not BUSY.acquire(blocking=False):
                        raise RuntimeError('本机仍在运行其他求解器。')
                    try:
                        result=_transient_solver(spec['id']).run(args,run_id=run)
                        if not result['ok']:
                            state='failed'
                        elif result.get('headers') and result.get('rows'):
                            result['table']=dict(headers=result['headers'],rows=result['rows'])
                    finally:
                        BUSY.release()
                elif mode=='pilot':
                    result=self._pilot(run,spec,args)
                    if (spec['id']=='copper-flow' or spec['id'] in LOCAL_MODELS) and result.get('status')=='stopped':
                        state='interrupted'
                    elif not result['ok']:
                        state='failed'
                else:
                    result = run_solver(spec['id'])
                data = dump(dict(result, **(context or {})))
            except Exception as exc:
                state = 'failed'
                data = dump(dict(context or {},detail=str(exc)[:1000] or '插件未完成，请检查输出。'))
            with self.store.connect() as db:
                db.execute('UPDATE experiments SET state=?,ended=?,result=? WHERE run=?',
                           (state,_time(),data,run))
        finally:
            if spec['mode']=='pilot':
                with self._stop_lock:
                    self._stops.pop(run,None)
            if release:
                self.gate.release()
