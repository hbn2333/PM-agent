"""Run validated, data-only COMSOL models in isolated per-experiment directories."""
import csv
from hashlib import sha256
import json
from math import ceil, isclose, isfinite, prod
import os
from pathlib import Path
import re
import subprocess
from time import monotonic
from zipfile import BadZipFile, ZipFile

from scripts import local_compute
from scripts.comsol_macro import BASE, COMPILER, JAVA, MAX_SECONDS, Stopped, _execute
from scripts.model_spec import PHYSICS, bounds, render, validate

SOURCE=Path(__file__).with_name('PmBuilder.java')
OUTPUT=SOURCE.resolve().parents[1]/'.runtime'/'comsol-model'
LABELS={'heat':'温度','diffusion':'浓度','electric':'电势','darcy':'压力','duct':'轴向速度'}
UNITS={'heat':'°C','diffusion':'mol/m³','electric':'V','darcy':'Pa','duct':'m/s'}


def available():
    return (all(p.is_file() for p in (COMPILER,JAVA,SOURCE))
            and all((BASE/d).is_dir() for d in ('plugins','lib/win64')))


def plan(spec,**values):
    """Approximate free-mesh demand in the bounding box before COMSOL starts."""
    p=validate(values)
    cpu=local_compute.cpu_info()
    limit=cpu['usable']
    if p['cores']>limit:
        raise ValueError(f'本机可用核心数为 {limit}，请调低核心数或设为 0 自动分配。')
    three=p['dimension']==3
    mesh=p['mesh_mm']
    box=bounds(p)
    cells=[max(1,ceil((box[i+1]-box[i])/mesh)) for i in range(0,p['dimension']*2,2)]
    # Triangular/tetrahedral filling and direct-solver memory are heuristics.
    # Small geometric features can introduce many more elements locally.
    count=prod(cells)*(10 if three else 3)
    memory=(768<<20)+count*(max(32768,ceil(1024*count**(1/3))) if three else 16384)
    free=local_compute.available_memory()
    suggested=max(1,min(limit-1,count//(2048 if three else 4096)))
    cores=p['cores'] or suggested
    reason=('手动指定' if p['cores'] else '自动选择')+f' {cores} 核。单元数按包围盒估算，实际网格由 COMSOL 生成。'
    detail=''
    if not available():
        detail='未找到 COMSOL 编译器、运行时或建模程序。请检查安装及 PM_COMSOL_HOME。'
    elif count>2**31-1:
        detail='预计单元数已超出 32 位索引范围，请增大最大单元尺寸或检查几何单位。'
    elif free is None or memory>free:
        if free is None:
            detail='无法确认可用物理内存，请检查本机资源后重新预检。'
        else:
            detail=(f'网格预估需要 {memory/2**30:.2f} GiB，当前可用 {free/2**30:.2f} GiB。'
                    '请增大最大单元尺寸或释放内存。')
    return dict(ready=not detail,detail=detail,reason=reason,cpu=cpu,cores=cores,recommended=suggested,
                max_cores=limit,estimated_bytes=memory,elements=count,mesh_mm=mesh,bounds_mm=box,
                spec_sha256=sha256(json.dumps(p,sort_keys=True,allow_nan=False).encode()).hexdigest())


def _samples(path,nx,ny,box,z):
    """Blank values denote exterior points. Preserve holes in both CSV and UI."""
    left,right,bottom,top=box[:4]
    values=[]
    low=high=None
    with path.open(encoding='ascii',newline='') as stream:
        rows=csv.reader(stream)
        if next(rows,None)!=['x_m','y_m','z_m','value']:
            raise ValueError('场数据表头不符。')
        for row in rows:
            i=len(values)
            if i>=nx*ny or len(row)!=4:
                raise ValueError('场数据形状不符。')
            x,y,plane=map(float,row[:3])
            if not (isclose(x,(left+(right-left)*(i%nx)/(nx-1))/1000,abs_tol=1e-13)
                    and isclose(y,(bottom+(top-bottom)*(i//nx)/(ny-1))/1000,abs_tol=1e-13)
                    and isclose(plane,z,abs_tol=1e-13)):
                raise ValueError('场数据坐标与切片设置不符。')
            if row[3]=='':
                values.append(None)
                continue
            value=float(row[3])
            if not isfinite(value):
                raise ValueError('场数据包含非有限数值。')
            values.append(value)
            if low is None or value<low[0]:
                low=(value,[x*1000,y*1000,z*1000])
            if high is None or value>high[0]:
                high=(value,[x*1000,y*1000,z*1000])
    if len(values)!=nx*ny or low is None:
        raise ValueError('切片没有有效数据或采样不完整。')
    field=dict(nx=nx,ny=ny,values=values,bounds_mm=box,z_mm=z*1000)
    return field,dict(min=low[1],max=high[1])


def _audit(p,folder,cores):
    with ZipFile(folder/'result.mph') as archive:
        required={'model.xml','mesh1.mphbin','solution1.mphbin'}
        if (not required<=set(archive.namelist()) or any(archive.getinfo(k).file_size==0 for k in required)
                or archive.testzip() is not None):
            raise ValueError('COMSOL 模型缺少网格或求解结果。')
    lines=(folder/'console.log').read_text(encoding='utf8',errors='replace').splitlines()
    records=[s.split() for s in lines if s.startswith(('PMBUILDER','PM_THREADS'))]
    if (len(records)!=3 or records[0]!=['PM_THREADS',str(cores)] or len(records[1])!=16
            or records[1][0]!='PMBUILDER' or records[2]!=['PMBUILDER_END']):
        raise ValueError('COMSOL 结果标记不完整或核数不符。')
    row=records[1]
    dim,code,elements,domains,nx,ny=map(int,row[1:7])
    if ((dim,code)!=(p['dimension'],PHYSICS.index(p['physics'])) or not 0<domains<=elements
            or (nx,ny)!=(129,97)):
        raise ValueError('求解维度、物理场、单元或采样数量异常。')
    results=list(map(float,row[7:]))
    z,low,high,mean,measure,integral,source,flux,scale=results
    box=bounds(p)
    volume=prod((box[i+1]-box[i])/1000 for i in range(0,dim*2,2))
    if (not all(map(isfinite,results)) or not 0<measure<=volume*1.001 or high<low
            or not box[4]-1e-9<=z*1000<=box[5]+1e-9 or scale<0
            or not isclose(mean*measure,integral,rel_tol=1e-7,abs_tol=1e-12)):
        raise ValueError('求解极值、积分或几何量异常。')
    field,extrema=_samples(folder/'field.csv',nx,ny,box,z)
    # The Java model folds all valid samples into the reported extrema. Reject
    # even finite field values inconsistent with that independently saved row.
    if any(value is not None and not low<=value<=high for value in field['values']):
        raise ValueError('场采样与模型极值不一致。')
    if not p['regions'] and not isclose(p['source']*measure,source,rel_tol=1e-7,abs_tol=1e-20):
        raise ValueError('均匀源项与积分不一致。')
    metrics=dict(min=low,max=high,mean=mean,measure=measure,integral=integral,
                 source_total=source,boundary_flux_out=flux)
    warnings=[]
    span=max(abs(high),abs(low),1e-15)
    if mean<low-span*1e-5 or mean>high+span*1e-5:
        warnings.append('域平均值超出报告的极值范围，建议加密网格后复核。')
    if p['physics']=='diffusion' and low < -span*1e-5:
        warnings.append('浓度存在负值，请检查源项、边界和数值振荡。')
    if p['physics']=='heat' and low < -273.15:
        warnings.append('温度低于绝对零度，请检查单位及边界条件。')
    # Compare the gradient-based normal flux integral with the volume source.
    # The advection term is not part of the reported normal flux.
    coeff=max([p['coefficient']]+[r['coefficient'] for r in p['regions']])
    if not any(p['advection']) and scale>1e-9*coeff*span*(measure**((dim-2)/dim)):
        metrics['balance_error']=abs(flux-source)/scale
        if metrics['balance_error']>.05:
            warnings.append('边界梯度通量与域源项的归一化偏差超过 5%，请检查边界并加密网格。')
    if not all(map(isfinite,metrics.values())):
        raise ValueError('后处理结果非有限。')
    physics=p['physics']
    detail=(f'{dim}D · {domains} 个域，{elements} 个单元。'
            f'{LABELS[physics]}范围 {low:.6g} 至 {high:.6g} {UNITS[physics]}，域平均 {mean:.6g} {UNITS[physics]}。')
    if any(p['advection']):
        detail+='边界梯度通量不包含平流贡献。'
    elif 'balance_error' in metrics:
        detail+=f"梯度通量收支偏差 {metrics['balance_error']:.3g}。"
    detail+=''.join(warnings)+'单次求解不能证明网格无关性。'
    return dict(elements=elements,domains=domains,metrics=metrics,field=field,extrema_mm=extrema,
                warnings=warnings,verified=not warnings,detail=detail)


_ERRORS={
    'geometry':'几何构造失败，请核对布尔操作顺序、相交关系和尺寸。',
    'region':'材料域选择失败，请检查选框是否包含完整且未重复指定的域。',
    'boundary':'边界选择失败，请核对选框是否覆盖完整外边界，避免重叠，并为每个连通区域指定定值或交换条件。',
    'mesh':'网格生成失败，请检查狭缝、微小特征和最大单元尺寸。',
    'solve':'稳态求解失败，请检查各连通区域是否有定值或交换边界，核对系数及网格。',
    'sample':'结果采样失败，请检查几何、切片位置及网格。',
    'save':'保存模型失败，请检查本机剩余磁盘空间。',
    'license':'COMSOL 许可证不可用，请检查许可证及可用席位。',
    'compile':'建模程序编译失败，请核对 COMSOL 安装和版本。',
    'runtime':'COMSOL 未能完成计算，请核对本机环境与内存。',
    'integrity':'未通过模型、求解结果与采样场完整性核查，请检查实验记录。',
    'memory':'求解内存不足，请增大最大单元尺寸或简化几何。',
}


def _failure(folder,stage):
    """Only known diagnostic categories reach the model, never raw subprocess output."""
    path=folder/('compile.log' if stage==1 else 'console.log')
    try:
        log=path.read_text(encoding='utf8',errors='ignore')
    except OSError:
        log=''
    if re.search('license|licence|许可证',log,re.I):
        return 'license',_ERRORS['license']
    if re.search('OutOfMemoryError|out of memory|内存不足',log,re.I):
        return 'memory',_ERRORS['memory']
    found=re.search(r'^PMBUILD_ERROR ([a-z]+)(?: ([0-9]{1,3}))?\s*$',log,re.M)
    if found and found[1] in _ERRORS:
        index=f'第 {found[2]} 项' if found[2] else ''
        return found[1],index+_ERRORS[found[1]]
    kind={1:'compile',2:'runtime',3:'integrity'}.get(stage,'runtime')
    return kind,_ERRORS[kind]


def _write(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf8')


def run(args,*,progress,stopped,run_id):
    if not isinstance(run_id,str) or not re.fullmatch('[a-f0-9]{32}',run_id):
        raise ValueError('实验编号无效。')
    p=validate({k:v for k,v in args.items() if k!='plan'})
    info=plan({},**p)
    if not info['ready']:
        raise ValueError(info['detail'])
    pinned=args.get('plan',info)
    if (not isinstance(pinned,dict) or not pinned.get('ready')
            or any(pinned.get(k)!=info[k] for k in ('cores','spec_sha256'))):
        raise ValueError('模型或计算资源发生变化，请重新预检。')
    folder=OUTPUT/run_id
    try:
        folder.mkdir(parents=True,exist_ok=False)
    except FileExistsError:
        raise ValueError('该实验编号已存在。') from None
    except OSError:
        raise ValueError('无法创建实验目录，请检查本机存储空间。') from None
    cores=info['cores']
    physics=p['physics']
    result=dict(ok=False,run_id=run_id,status='running',step=0,physics=physics,dimension=p['dimension'],
                unit=UNITS[physics],cores=cores,solve_seconds=0,
                source=f"COMSOL · {p['dimension']}D {LABELS[physics]}场 · {p['mesh_mm']:g} mm · {cores} 核")

    def update(step,stage,detail):
        if stopped():
            raise Stopped
        result.update(step=step,stage=stage,detail=detail)
        progress(result.copy())

    try:
        _write(folder/'inputs.json',dict(p,plan=pinned))
        _write(folder/'model.json',p)
        update(1,'编译','正在生成并编译本机 COMSOL 建模程序。')
        java=render(p,SOURCE.read_text(encoding='utf8')).encode('utf8')
        (folder/SOURCE.name).write_bytes(java)
        result['model_sha256']=sha256(java).hexdigest()
        _execute(folder,[COMPILER,SOURCE.name],'compile.log',90,stopped,cores)
        if not (folder/'PmBuilder.class').is_file():
            raise ValueError('COMSOL 建模程序未编译完成。')
        update(2,'建模求解','正在构造几何、设置物理场、划分网格并求解。')
        (folder/'tmp').mkdir()
        cmd=[JAVA,f'-XX:ActiveProcessorCount={cores}','-Xmx2g',f'-Djava.io.tmpdir={folder/"tmp"}',
             '-cp','.'+os.pathsep+str(BASE/'plugins'/'*'),'PmBuilder']
        start=monotonic()
        try:
            _execute(folder,cmd,'console.log',MAX_SECONDS,stopped,cores)
        finally:
            result['solve_seconds']=round(monotonic()-start,3)
        update(3,'复核','正在核对已求解模型、积分和采样场。')
        record=_audit(p,folder,cores)
        if stopped():
            raise Stopped
        result.update(record,ok=True,status='estimate',step=4,stage='完成')
    except Stopped:
        result.update(status='stopped',stage='已停止',error_kind='stopped',detail='本次 COMSOL 计算已停止，未采用部分结果。')
    except subprocess.TimeoutExpired as exc:
        result.update(status='failed',stage='超时',error_kind='timeout',detail=f'COMSOL 超过 {exc.timeout} 秒，未采用部分结果。')
    except (ArithmeticError,ValueError,OSError,BadZipFile,MemoryError,csv.Error):
        kind,detail=_failure(folder,result['step'])
        result.update(status='failed',stage='中断',error_kind=kind,detail=detail)
    try:
        _write(folder/'summary.json',result)
    except OSError:
        raise ValueError(_ERRORS['save']) from None
    return result
