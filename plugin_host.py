"""Four research layers and the v1 local numeric plugin interface.

Code execution requires a reviewed digest. Subprocess isolation is *not* an
OS sandbox. Only install scripts trusted with the permissions of this account.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from agent_core.contracts import KEY, number, text as _string, validate, validate_manifest, validate_ports

ROOT = Path(__file__).resolve().parent
LAYERS = {'system': '系统结果', 'component': '部件性能', 'meso': '介观输运', 'micro': '微观物理'}
DESIGN_UNITS = {'cooling.flow':'L/min','cooling.pump':'kPa','cooling.other':'kPa'}
SHIPPED = {
    'round-tube': '3d37f3cc4573cd0f21028c1a55ad56e528ad59b941274a7a3476cd9025b8b628',
    'surface-resistance': '390c9e5e7a619d3523cf64c1d0245e9a2b55cd4ac2810c92f1850bd5711dbb99',
    'foam-pressure': '8f4ccc38e662ef4422ee155d7207f3178559c996402b1de353deeb148f62e360',
    'axis-projection': '3b849829204d66c39c6f3de1bdafd394b9afb92832c384fb6990bd06a99d9c19',
    'series-layers': '0d4c6360905670881e51bf2f3bf30f36bbb424f385158c8f1371837175510caa',
}
DESIGNS = {'storage': ('system', '储热站初步设计', '比较逐时供需，倒推储热容量与充放热功率。'),
           'cooling': ('system', '冷却回路核算', '检查目标流量下的热阻与压降约束。'),
           'carbon': ('component', '储热板朝向', '旋转填充态张量，或判断待补证据。')}
CHECKS = {'COMSOL': 'comsol', '导热': 'lbm', '传质': 'mass', '流动': 'flow', '对流': 'convection'}
EXPERIMENTS = {'flow-debug': ('流动边界与网格对照', '三档网格 × 两种周期同步顺序，核对质量与解析速度。'),
               'robin-slab': ('一维反应扩散解析对照', '比对 18 组铂面浓度与通量，分别检查瞬态越界和稳态误差。'),
               'mass-debug': ('四相负浓度追踪', '追踪碰撞与迁移，单独改变离聚物偶矩松弛率。'),
               'mass-followup': ('气相超调与铂面通量', '分开检查时间步和反应边界，另用纯气相平板做参照。')}
SCRIPTS = {key: ROOT/'scripts'/('verify_lbm.ps1' if key=='lbm' else f'verify_{key}.py')
           for key in CHECKS.values()}
SCRIPTS.update({key:ROOT/'scripts'/name for key,name in {
    'flow-debug':'debug_flow.py','mass-debug':'debug_mass.py','mass-followup':'mass_followup.py',
    'robin-slab':'verify_robin.py'
}.items()})
DEPENDENCIES = {
    'rbc-mpi': ('rbc_mpi.cpp','lbm_mpi.hpp','local_compute.py'),
    'poiseuille-mpi': ('poiseuille_mpi.cpp','lbm_mpi.hpp','rbc.py','local_compute.py'),
    'kelvin-mpi': ('kelvin_mpi.cpp','kelvin.py','pore_flow.cpp','lbm_mpi.hpp','rbc.py','local_compute.py'),
    **{k+'-mpi': ('scalar_mpi.cpp','lbm_mpi.hpp','rbc.py','local_compute.py') for k in ('heat','mass','phase')},
    'flow-pilot': ('channel_case.py','debug_flow.py','verify_flow.py'),
    'robin-slab': ('robin_slab.cpp',),
    'copper-flow': ('kelvin.py','pore_engine.py','pore_flow.cpp'),
    'copper-pcm': ('design.py',),
    'pcm-transient': ('PmPcm.java',),
    'comsol-macro': ('PmMacro.java','verify_comsol.py','pcm_transient.py','local_compute.py'),
    'comsol-model': ('PmBuilder.java','model_spec.py','comsol_macro.py','verify_comsol.py','pcm_transient.py','local_compute.py'),
    'copper-hotspot': ('kelvin.py','kelvin_heat.py','thermal_plate.py'),
    'copper-cht': ('PmConjugate.java','pcm_transient.py','verify_comsol.py','cht_reference.py','thermal_plate.py'),
    'copper-ltne': ('ltne_solver.py','cht_reference.py'),
}


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def _unique(pairs):
    # A repeated JSON key must not silently replace a gate or an output.
    fields=dict(pairs)
    if len(fields)!=len(pairs):
        raise ValueError('插件清单或输出含重复字段')
    return fields


@contextmanager
def plugin_directory(state):
    """Retry release of transient Windows handles without rerunning a calculation."""
    folder=tempfile.TemporaryDirectory(dir=state)
    try:
        yield folder.name
    finally:
        for delay in (0, .05, .15, .4, .8):
            if delay:
                time.sleep(delay)
            try:
                folder.cleanup()
                break
            except OSError as exc:
                if not isinstance(exc, PermissionError) and getattr(exc,'winerror',None) not in (32,145):
                    raise
                if delay==.8:
                    raise


def evaluate_design(spec):
    from design import plan
    from carbon import plan as carbon
    planner = {'storage':plan, 'cooling':plan, 'carbon':carbon}.get(spec['kind'])
    if planner is None:
        raise ValueError('未知设计入口')
    return planner(spec)


def catalog():
    result = {}
    def register(key, layer, mode, name, description, file):
        sources = [file, *(file.with_name(f) for f in DEPENDENCIES.get(key,()))]
        enabled = all(s.is_file() for s in sources)
        result[key] = dict(id=key, api=1, version='1.0.0', layer=layer, name=name,
                           mode=mode, description=description, enabled=enabled,
                           fingerprint=fingerprint(b'\0'.join(s.read_bytes() for s in sources)) if enabled else '',
                           inputs=[], outputs=[], origin='builtin')
    register('copper-pcm','component','screen','泡沫铜相变储热板初筛',
             '沿用储热站容量和端口功率，比较均匀板与分层板，反推可选的层厚比例。',ROOT/'copper.py')
    register('comsol-model','component','pilot','COMSOL · 自主建模',
             '按研究问题组合几何与稳态标量场，计算并复核多轮结果。',ROOT/'scripts'/'comsol_model.py')
    register('comsol-macro','component','pilot','COMSOL · 宏观仿真',
             '本机二维稳态有限元，支持平板导热、平行板流动和通道受热，保存求解后的 MPH 模型与场数据。',ROOT/'scripts'/'comsol_macro.py')
    register('pcm-transient','component','transient','COMSOL · 泡沫铜储热板瞬态充热',
             '从研究计划读取已复核板型与首个充热时段。比较两档网格并核对输入与蓄热量。',ROOT/'scripts'/'pcm_transient.py')
    register('copper-hotspot','component','transient','泡沫铜冷板热点对照',
             '在相同热负荷下比较两种杆径的冷板热点温度。结果仅适用于理想骨架假设。',ROOT/'scripts'/'hotspot.py')
    register('copper-cht','component','transient','COMSOL · 泡沫铜冷板流热耦合',
             '用均布加热拟合等效换热边界，留出集中热源检验，核对稳态与短脉冲。',ROOT/'scripts'/'conjugate.py')
    register('copper-ltne','component','transient','泡沫铜冷板双温复核',
             '分别求解骨架和水温，检查热负荷筛查和杆径排序是否依赖相间换热。',ROOT/'scripts'/'ltne_study.py')
    for key,(layer,title,description) in DESIGNS.items():
        register(key, layer, 'design', title, description, ROOT/('carbon.py' if key=='carbon' else 'design.py'))
    register('copper-flow','meso','pilot','泡沫铜孔尺度流动对照',
             '预览周期骨架，先检查贯通，再用正向、反向和双倍驱动核对网格与流动。',ROOT/'scripts'/'pore_study.py')
    register('rbc-mpi','meso','pilot','平板通道对流 · 本机 MPI',
             '水平周期平板通道，按本机可用核心和网格分配进程。',ROOT/'scripts'/'rbc.py')
    register('poiseuille-mpi','meso','pilot','泊肃叶流 · 本机 MPI',
             '对比平行板通道速度剖面与解析解，记录流量、质量漂移和残差。',ROOT/'scripts'/'poiseuille.py')
    register('kelvin-mpi','meso','pilot','周期 Kelvin 骨架 · 本机 MPI',
             '沿选定轴向施加单组体力，计算三维理想骨架渗透率及截面流量收支。',ROOT/'scripts'/'kelvin_mpi.py')
    for key,label,detail in [('heat','瞬态导热','温度场与两板热流收支'),
                             ('mass','组分扩散','浓度场与扩散通量收支'),
                             ('phase','焓法相变','温度场、液相率与焓收支')]:
        register(key+'-mpi','meso','pilot',label+' · 本机 MPI',
                 '水平周期，下板 1、上板 0。计算'+detail+'。',ROOT/'scripts'/'scalar.py')
    register('monitor', 'meso', 'monitor', 'LBM 收敛诊断', '检查残差、守恒、物理界限与目标量变化。',ROOT/'diagnostics.py')
    register('flow-pilot','meso','pilot','流动半自主排查',
             '根据首步质量、末窗速度和空间误差，逐组选择对照。达到目标即停。',ROOT/'scripts'/'flow_pilot.py')
    for key,(name,info) in EXPERIMENTS.items():
        register(key, 'meso', 'experiment', name, info, SCRIPTS[key])
    for category,key in CHECKS.items():
        register(key, 'component' if key=='comsol' else 'meso', 'check', category+'基准',
                 '运行固定小算例。结果只说明特定工具和算例的表现。', SCRIPTS[key])
    return result


def _design_unit(ref):
    if not ref.startswith('research.'):
        return DESIGN_UNITS.get(ref)
    from topics import catalog as directory
    return next((port['unit'] for t in directory() for port in t['fields']
                 if port['type']=='number' and ref=='research.'+t['id']+'.'+port['key']),None)


def bindings(design,ports):
    """Only prefill raw fields of the referenced topic. Zero is a valid value."""
    if design['kind']=='research':
        prefix='research.'+design['topic']+'.'
        values=design['inputs']
    else:
        prefix=design['kind']+'.'
        values=design
    bound={}
    for p in ports:
        ref=p.get('fromDesign','')
        if ref.startswith(prefix) and ref[len(prefix):] in values:
            bound[p['key']]=values[ref[len(prefix):]]
    return bound


def manifest(data, folder):
    attrs={'api','id','name','version','description','layer','inputs','outputs'}
    if (not isinstance(data,dict) or data.keys()-{'research'}!=attrs
            or type(data['api']) is not int or data['api']!=1):
        raise ValueError('需要 v1 插件清单，请核对必需字段')
    if data['id']!=folder or not KEY.fullmatch(folder):
        raise ValueError('插件标识须与目录一致')
    if not isinstance(data['layer'],str) or data['layer'] not in LAYERS or not re.fullmatch(r'\d+\.\d+\.\d+', _string(data['version'],32)):
        raise ValueError('层级或版本无效')
    _string(data['name'],60)
    _string(data['description'])
    if 'research' in data:
        validate_manifest(data)
    else:
        validate_ports(data)
        for p in data['inputs']:
            if 'fromDesign' in p and _design_unit(p['fromDesign'])!=p['unit']:
                raise ValueError('只能引用已支持且单位一致的设计输入')
    return data


class Host:
    def __init__(self, plugins=ROOT/'plugins', state=ROOT/'.runtime'):
        self.plugins=Path(plugins)
        self.state=Path(state)

    def read(self, path):
        file,program=path/'plugin.json',path/'run.py'
        for f in (path,file,program):
            if f.is_symlink() or f.resolve().parent not in {self.plugins.resolve(),path.resolve()}:
                raise ValueError('不接受链接到外部的插件')
        if file.stat().st_size>32768 or program.stat().st_size>262144:
            raise ValueError('插件文件超长')
        meta,code=file.read_bytes(),program.read_bytes()
        m=manifest(json.loads(meta.decode('utf-8-sig'),object_pairs_hook=_unique),path.name)
        digest=fingerprint(meta+b'\0'+code)
        policy=self.state/'trusted'/(path.name+'.txt')
        default=SHIPPED.get(path.name) if self.plugins.resolve()==(ROOT/'plugins').resolve() else None
        trust=policy.read_text(encoding='ascii').strip() if policy.exists() else default
        return dict(m,mode='numeric',origin='local',enabled=trust==digest,fingerprint=digest,
                    references=path.name=='foam-pressure' and digest==default),code

    def discover(self):
        plugins,errors=catalog(),[]
        for file in sorted(self.plugins.glob('*/plugin.json')):
            path=file.parent
            try:
                if path.name in plugins:
                    raise ValueError('名称与内置插件冲突')
                plugins[path.name]=self.read(path)[0]
            except (ValueError,OSError,TypeError,RecursionError,OverflowError,RuntimeError) as err:
                errors.append({'folder':path.name,'error':str(err)[:256]})
        return plugins, errors

    def lookup(self,key):
        if not isinstance(key,str) or not KEY.fullmatch(key):
            raise ValueError('无效插件标识')
        plugin=self.discover()[0].get(key)
        if not plugin:
            raise ValueError('没有该插件')
        return plugin

    def suggestions(self,design):
        """Optional extensions with complete, in-range bindings. Never execute during discovery."""
        matches=[]
        for p in self.discover()[0].values():
            if p['mode']!='numeric' or not p['enabled'] or 'research' in p:
                continue
            try:
                validate(p['inputs'],bindings(design,p['inputs']))
            except ValueError:
                continue
            matches.append(dict(id=p['id'],label=p['name'],reason=p['description']))
        return matches

    def _policy(self,key,enabled):
        plugin=self.lookup(key)
        if plugin['origin']!='local':
            raise ValueError('只能修改本地扩展的启用状态')
        target=self.state/'trusted'/(key+'.txt')
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(plugin['fingerprint'] if enabled else 'disabled',encoding='ascii')

    def enable(self,key):
        self._policy(key,True)

    def disable(self,key):
        self._policy(key,False)

    def execute(self,key,values,expected=None):
        p=self.lookup(key)
        if not p['enabled'] or p['mode']!='numeric':
            raise ValueError('此扩展未启用或不适用')
        # Only run the exact bytes which passed review, copied into a clean directory.
        p,code=self.read(self.plugins/key)
        if not p['enabled'] or (expected and expected!=p['fingerprint']):
            raise ValueError('扩展已变更，请重新检查版本')
        validate(p['inputs'],values)
        data=json.dumps({'api':1,'inputs':values},allow_nan=False).encode()
        self.state.mkdir(parents=True,exist_ok=True)
        with plugin_directory(self.state) as tmp:
            (Path(tmp)/'run.py').write_bytes(code)
            env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','TMP','TEMP','PATH','LANG'}}
            with (Path(tmp)/'output').open('w+b') as out:
                try:
                    proc=subprocess.run([sys.executable,'-I','-X','utf8','run.py'], input=data,
                        cwd=tmp,env=env,timeout=15,stdout=out,stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                except subprocess.TimeoutExpired:
                    raise RuntimeError('扩展执行超过 15 秒') from None
                if proc.returncode:
                    raise RuntimeError('扩展运行失败，请在本机核对脚本与输入')
                if out.tell()>65536:
                    raise ValueError('扩展输出超过 64 KiB')
                out.seek(0)
                report=json.loads(out.read(),object_pairs_hook=_unique)
        if not isinstance(report,dict):
            raise ValueError('输出需要 JSON 对象')
        if 'error' in report:
            raise ValueError(_string(report['error']))
        validate(p['outputs'],report.get('values'))
        notes=report.get('findings',[])
        if not isinstance(notes,list) or len(notes)>20:
            raise ValueError('说明应为列表')
        return dict(status='estimate',detail=_string(report.get('detail'),2000),
                    values=report['values'], findings=[_string(v) for v in notes],
                    next=_string(report.get('next','请核对输入条件后再采用结果。')),
                    table={'headers':['输出','数值','单位'],'rows':[
                        [o['label'],report['values'][o['key']],o['unit']] for o in p['outputs']]})


if __name__=='__main__':
    args=argparse.ArgumentParser()
    args.add_argument('action',choices=['list','enable','disable'],default='list',nargs='?')
    args.add_argument('id',nargs='?')
    cmd=args.parse_args()
    host=Host()
    if cmd.action!='list':
        if not cmd.id:
            args.error('请给出本地插件 id')
        (host.enable if cmd.action=='enable' else host.disable)(cmd.id)
    entries,errors=host.discover()
    for key,p in entries.items():
        print(key,p['version'],LAYERS[p['layer']],p['name'],'已启用' if p['enabled'] else '未启用',p['fingerprint'][:12])
    for error in errors:
        print(error,file=sys.stderr)
    raise SystemExit(int(bool(errors)))
