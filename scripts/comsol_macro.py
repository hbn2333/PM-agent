"""Local COMSOL FEM templates. Only bounded numeric parameters reach Java."""
import csv
from hashlib import sha256
import json
from math import isclose, isfinite, sqrt
import os
from pathlib import Path
import re
import subprocess
from time import monotonic
from zipfile import BadZipFile, ZipFile

from scripts import local_compute
from scripts.pcm_transient import BASE, COMPILER, JAVA

SOURCE=Path(__file__).with_name('PmMacro.java')
OUTPUT=SOURCE.resolve().parents[1]/'.runtime'/'comsol-macro'
MODELS=('heat','flow','channel')
LABELS=dict(heat='平板导热',flow='平行板流动',channel='通道受热')
DEFAULTS=dict(model='heat',nx=60,ny=20,cores=0,length_mm=60.,height_mm=10.,
              k_w_mk=15.,flux_w_m2=1000.,h_w_m2k=100.,inlet_c=20.,fraction=1.,
              dp_pa=.01,mu_mpa_s=1.,capacity_j_m3k=4180000.)
RANGES=dict(length_mm=(.001,1e6),height_mm=(.001,1e6),k_w_mk=(1e-5,1e5),
            flux_w_m2=(1e-6,1e9),h_w_m2k=(1e-5,1e8),inlet_c=(-273.14,1e4),
            fraction=(.001,1),dp_pa=(1e-9,1e8),mu_mpa_s=(1e-5,1e9),capacity_j_m3k=(1,1e9))
MAX_SECONDS=900


def available():
    """File preflight only. A licence is checked out by COMSOL at execution time."""
    return (all(path.is_file() for path in (COMPILER,JAVA,SOURCE))
            and all((BASE/d).is_dir() for d in ('plugins','lib/win64')))


def validate(inputs):
    if not isinstance(inputs,dict) or inputs.keys()-DEFAULTS.keys():
        raise ValueError('COMSOL 仅接受模型、网格、核数及给定物理参数。')
    p=DEFAULTS|inputs
    if p['model'] not in MODELS:
        raise ValueError('请选择平板导热、平行板流动或通道受热。')
    if any(type(p[k]) is not int or p[k]<2 for k in ('nx','ny')):
        raise ValueError('两个方向的单元数均需为不小于 2 的整数。')
    if (2*p['nx']+1)*(2*p['ny']+1)>2**31-1:
        raise ValueError('二次有限元网格超出 32 位索引范围。')
    if type(p['cores']) is not int or p['cores']<0:
        raise ValueError('核数须为非负整数，0 表示自动选择。')
    for k,(low,high) in RANGES.items():
        if type(p[k]) not in (int,float) or not low<=p[k]<=high:
            raise ValueError(f'{k} 须在 {low:g} 至 {high:g} 范围内。')
    if p['model']!='flow' and p['fraction']<1:
        if p['nx']<3:
            raise ValueError('局部加热需在热源和两侧各布置至少一个单元，横向至少 3 个单元。')
        if p['fraction']>.999999:
            raise ValueError('剩余绝热段过窄，请核对热源覆盖率。全宽加热请填写 1。')
    return p


def plan(spec,**values):
    """Estimate local shared-memory resources, reserving one physical core in auto mode."""
    p=validate(values)
    cpu=local_compute.cpu_info()
    limit=cpu['usable']
    if p['cores']>limit:
        raise ValueError(f'本机可用核数为 {limit}，请输入 0 至 {limit}。')
    count=p['nx']*p['ny']
    # Heuristics for a 2-D scalar quadratic FEM solve. Actual memory depends on fill-in.
    recommended=max(1,min(limit-1,count//4096))
    cores=p['cores'] or recommended
    need=(768<<20)+count*16384
    free=local_compute.available_memory()
    reason=('自动选择' if not p['cores'] else '手动指定')+f' {cores} 核，本机共享内存求解。'
    detail=''
    if not available():
        detail='未找到 COMSOL 编译器、Java 运行时、计算库或模型模板。请检查安装及 PM_COMSOL_HOME。'
    elif free is not None and need>free:
        detail=f'网格预计需要 {need/2**30:.2f} GiB，当前可用 {free/2**30:.2f} GiB。请释放内存或减小网格。'
    return dict(ready=not detail,detail=detail,reason=reason,cpu=cpu,cores=cores,max_cores=limit,
                recommended=recommended,nx=p['nx'],ny=p['ny'],elements=count,estimated_bytes=need)


def _render(p):
    p=validate(p)
    numbers=[MODELS.index(p['model']),p['length_mm']/1000,p['height_mm']/1000,p['nx'],p['ny'],
             p['k_w_mk'],p['flux_w_m2'],p['h_w_m2k'],p['inlet_c'],p['fraction'],p['dp_pa'],
             p['mu_mpa_s']/1000,p['capacity_j_m3k']]
    code=SOURCE.read_text(encoding='utf8')
    token='/*PM_INPUTS_SI*/'
    if code.count(token)!=1:
        raise ValueError('COMSOL 模板参数位置无效。')
    return code.replace(token,','.join(str(float(v)) for v in numbers))


class Stopped(Exception):
    """User cancellation; no partial solution may be published."""


def _cap_windows_solver(proc,cores):
    """Restrict only this standalone JVM, including its native numerical libraries."""
    import ctypes as c

    class LogicalCPU(c.Structure):
        _fields_=[('mask',c.c_size_t),('relation',c.c_int),('reserved',c.c_uint64*2)]

    kernel=c.WinDLL('kernel32',use_last_error=True)
    handle=c.c_void_p(int(proc._handle))
    allowed,system=c.c_size_t(),c.c_size_t()
    if not kernel.GetProcessAffinityMask(handle,c.byref(allowed),c.byref(system)):
        raise c.WinError(c.get_last_error())
    size=c.c_uint32()
    query=kernel.GetLogicalProcessorInformation
    query(None,c.byref(size))
    entries=(LogicalCPU*(size.value//c.sizeof(LogicalCPU)))()
    mask=0
    if size.value and query(c.byref(entries),c.byref(size)):
        for item in entries:
            if item.relation==0:  # RelationProcessorCore: pick a single hardware thread.
                bits=item.mask & allowed.value
                mask|=bits & -bits
                if mask.bit_count()==cores:
                    break
    # Topology may be unavailable. Still honour the cap and inherited affinity.
    while mask.bit_count()<cores:
        remaining=allowed.value & ~mask
        if not remaining:
            raise ValueError('COMSOL 可用处理器发生变化，请重新预检。')
        mask|=remaining & -remaining
    if not kernel.SetProcessAffinityMask(handle,c.c_size_t(mask)):
        raise c.WinError(c.get_last_error())
    if (not kernel.GetProcessAffinityMask(handle,c.byref(allowed),c.byref(system))
            or allowed.value!=mask):
        raise ValueError('COMSOL 进程未能应用核数限制。')


def _execute(folder,args,name,timeout,stopped,cores):
    env=dict(os.environ,OMP_NUM_THREADS=str(cores),MKL_NUM_THREADS=str(cores))
    env['PATH']=os.pathsep.join([str(BASE/'lib/win64'),str(BASE/'bin/win64'),env.get('PATH','')])
    deadline=monotonic()+timeout
    with (folder/name).open('wb') as log, subprocess.Popen(
            args,cwd=folder,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
        try:
            if os.name=='nt' and args[0]==JAVA:
                _cap_windows_solver(proc,cores)
            while proc.poll() is None:
                if stopped():
                    raise Stopped
                remaining=deadline-monotonic()
                if remaining<=0:
                    raise subprocess.TimeoutExpired(args,timeout)
                try:
                    proc.wait(timeout=min(.25,remaining))
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if proc.poll() is None:
                proc.kill()
    if stopped():
        raise Stopped
    if proc.returncode:
        text=(folder/name).read_text(encoding='utf8',errors='ignore').lower()
        if 'license' in text or 'licence' in text or '许可证' in text:
            raise ValueError(f'COMSOL 无法获取许可证，请核对本机授权和可用席位，详见 {name}。')
        raise ValueError(f'COMSOL 进程异常退出，请检查 {name}。')


def _read_field(path,sx,sy,length,height):
    data=[]
    with path.open(encoding='ascii',newline='') as stream:
        reader=csv.reader(stream)
        if next(reader,None)!=['x_m','y_m','value']:
            raise ValueError('场数据表头与求解器不符。')
        for row in reader:
            i=len(data)
            x,y,value=map(float,row)
            if (i>=sx*sy or not isfinite(value)
                    or not isclose(x,length*(i%sx)/(sx-1),abs_tol=1e-13)
                    or not isclose(y,height*(i//sx)/(sy-1),abs_tol=1e-13)):
                raise ValueError('场数据坐标、顺序或数值异常。')
            data.append(value)
    if len(data)!=sx*sy:
        raise ValueError('COMSOL 场数据不完整。')
    return dict(nx=sx,ny=sy,values=data)


def _audit(p,folder):
    """Verify the solved archive, boundary integrals and sampled field independently."""
    with ZipFile(folder/'result.mph') as archive:
        required={'model.xml','mesh1.mphbin','solution1.mphbin'}
        if (not required<=set(archive.namelist()) or any(archive.getinfo(k).file_size==0 for k in required)
                or archive.testzip() is not None):
            raise ValueError('COMSOL 模型缺少求解结果或文件校验失败。')
    lines=(folder/'console.log').read_text(encoding='utf8',errors='replace').splitlines()
    output=[line.split() for line in lines if line.startswith('PMMACRO')]
    if len(output)!=2 or len(output[0])!=12 or output[1]!=['PMMACRO_END'] or output[0][0]!='PMMACRO':
        raise ValueError('COMSOL 求解输出未完整写入。')
    code,nx,ny,elements,sx,sy=map(int,output[0][1:7])
    if ((code,nx,ny)!=(MODELS.index(p['model']),p['nx'],p['ny']) or elements!=nx*ny
            or (sx,sy)!=(min(nx,128)+1,min(ny,64)+1)):
        raise ValueError('COMSOL 物理场、单元数或采样数与方案不一致。')
    peak,mean,incoming,outgoing,bulk=map(float,output[0][7:])
    if not all(map(isfinite,(peak,mean,incoming,outgoing,bulk))) or min(incoming,outgoing)<=0:
        raise ValueError('COMSOL 结果非有限或通量方向异常，请复核边界和网格分辨率。')
    length,height=p['length_mm']/1000,p['height_mm']/1000
    field=_read_field(folder/'field.csv',sx,sy,length,height)
    balance=abs(outgoing-incoming)/incoming
    speed=p['dp_pa']*height**2/(8*length*(p['mu_mpa_s']/1000))
    warnings=[]
    if balance>.005:
        warnings.append('边界收支相对偏差超过 0.5%，请检查热源、流量与网格分辨率。')
    if p['model']=='flow':
        ref=speed*height*2/3
        # Compare all samples including both end sections against the exact parabola.
        exact=[4*speed*(i//sx)/(sy-1)*(1-(i//sx)/(sy-1)) for i in range(sx*sy)]
        err=sqrt(sum((a-b)**2 for a,b in zip(field['values'],exact))/sum(v*v for v in exact))
        metrics=dict(peak_m_s=peak,mean_m_s=mean,flow_m2_s=outgoing,reference_peak_m_s=speed,
                     reference_flow_m2_s=ref,flow_error=abs(outgoing-ref)/ref,profile_error=err,
                     balance_error=balance)
        detail=(f"峰值速度 {peak:.6g} m/s，单位宽度流量 {outgoing:.6g} m²/s。"
                f"剖面相对 L2 误差 {err:.3g}，流量相对误差 {metrics['flow_error']:.3g}。")
        if max(err,metrics['flow_error'],abs(peak-speed)/speed,
               abs(mean*height-ref)/ref,abs(bulk*height-ref)/ref)>.005:
            warnings.append('速度或流量与充分发展层流解析解的相对偏差超过 0.5%。')
    else:
        flux=p['flux_w_m2']
        target=flux*length*p['fraction']
        # This check also detects a source patch that the mesh has not resolved.
        load_error=abs(incoming-target)/target
        metrics=dict(min_c=min(field['values']),max_c=peak,mean_c=mean,input_w_m=incoming,
                     output_w_m=outgoing,balance_error=balance,load_error=load_error)
        detail=(f'最高温度 {peak:.6g} °C，单位宽度输入 {incoming:.6g} W/m，'
                f'输出 {outgoing:.6g} W/m，热收支相对偏差 {balance:.3g}。')
        if load_error>.005:
            warnings.append('热源积分与给定热功率的相对偏差超过 0.5%。')
        if (not peak>=mean>=p['inlet_c'] or
                metrics['min_c']<p['inlet_c']-max(1e-5,.005*(peak-p['inlet_c']))):
            warnings.append('温度场存在异常极值，请核对物性并加密网格检查数值振荡。')
        if p['fraction']<1 and nx*p['fraction']<4:
            warnings.append('局部热源附近网格偏粗，建议加密后检查峰温。')
        if p['model']=='heat':
            metrics['top_c']=bulk
            transfer=p['h_w_m2k']*length
            if p['fraction']==1:
                ref=p['inlet_c']+flux*(1/p['h_w_m2k']+height/p['k_w_mk'])
                metrics.update(reference_max_c=ref,abs_error_k=abs(peak-ref))
                if abs(peak-ref)>.005*(ref-p['inlet_c']):
                    warnings.append('最高温升与一维解析解的相对偏差超过 0.5%。')
                detail+=f'与一维解析峰温相差 {abs(peak-ref):.3g} K。'
        else:
            metrics.update(outlet_c=bulk,mean_m_s=speed*2/3)
            transfer=p['capacity_j_m3k']*height*speed*2/3
            detail+=f'出口混合杯温度 {bulk:.6g} °C。'
        if abs((bulk-p['inlet_c'])*transfer-outgoing)>.005*target:
            warnings.append('由平均温升反算的热功率与边界积分不一致，偏差超过给定热功率的 0.5%。')
    if not all(map(isfinite,metrics.values())):
        raise ValueError('COMSOL 后处理结果超出数值范围。')
    if warnings:
        detail+='本次结果未通过数值检查，请复核载荷、物性与网格。'
    detail+='单次计算不能证明网格无关性。'
    return dict(field=field,metrics=metrics,detail=detail,verified=not warnings,
                warnings=warnings,elements=elements)


def _write(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf8')


def run(args,*,progress,stopped,run_id):
    if not isinstance(run_id,str) or not re.fullmatch('[a-f0-9]{32}',run_id):
        raise ValueError('实验编号无效。')
    p=validate({k:v for k,v in args.items() if k not in ('reference','plan')})
    info=plan({},**p)
    if not info['ready']:
        raise ValueError(info['detail'])
    pinned=args.get('plan',info)
    cores=info['cores']
    if not pinned.get('ready') or any(pinned.get(k)!=info[k] for k in ('cores','nx','ny')):
        raise ValueError('COMSOL 计算资源或网格发生变化，请重新预检。')
    folder=OUTPUT/run_id
    try:
        folder.mkdir(parents=True,exist_ok=False)
    except FileExistsError:
        raise ValueError('该 COMSOL 实验已存在。') from None
    label=LABELS[p['model']]
    result=dict(ok=False,run_id=run_id,status='running',model=p['model'],step=0,nx=p['nx'],ny=p['ny'],
                cores=cores,folder=f'.runtime/comsol-macro/{run_id}',solve_seconds=0,
                reference=bool(pinned.get('reference',False)))
    if result['reference']:
        label='独立对照 · '+label
    result['source']=f"COMSOL · {label} · {p['nx']} × {p['ny']} · {cores} 核"

    def update(step,stage,detail):
        if stopped():
            raise Stopped
        result.update(step=step,stage=stage,detail=detail)
        progress(result.copy())

    try:
        _write(folder/'inputs.json',dict(p,plan=pinned))
        update(1,'编译','正在编译本机 COMSOL 模型。')
        source=_render(p).encode('utf8')
        (folder/SOURCE.name).write_bytes(source)
        result['model_sha256']=sha256(source).hexdigest()
        _execute(folder,[COMPILER,SOURCE.name],'compile.log',90,stopped,cores)
        if not (folder/'PmMacro.class').is_file():
            raise ValueError('COMSOL 未生成模型，请检查 compile.log。')
        update(2,'求解',f'正在调用 COMSOL 建模、划分网格并求解{label}。')
        (folder/'tmp').mkdir()
        cmd=[JAVA,f'-XX:ActiveProcessorCount={cores}','-Xmx2g',f'-Djava.io.tmpdir={folder/"tmp"}',
             '-cp','.'+os.pathsep+str(BASE/'plugins'/'*'),'PmMacro']
        start=monotonic()
        try:
            _execute(folder,cmd,'console.log',MAX_SECONDS,stopped,cores)
        finally:
            result['solve_seconds']=round(monotonic()-start,3)
        update(3,'复核','正在检查已求解模型、采样场与边界收支。')
        record=_audit(p,folder)
        threads=[line for line in (folder/'console.log').read_text(encoding='utf8',errors='replace').splitlines()
                 if line.startswith('PM_THREADS ')]
        if threads!=[f'PM_THREADS {cores}']:
            raise ValueError('COMSOL 处理器数与执行计划不符。')
        if stopped():
            raise Stopped
        result.update(record,ok=True,status='estimate',step=4,stage='完成')
    except Stopped:
        result.update(status='stopped',stage='已停止',detail='本次 COMSOL 计算已停止，未采用部分结果。')
    except subprocess.TimeoutExpired as exc:
        result.update(status='failed',stage='超时',detail=f'COMSOL 运行超过 {exc.timeout} 秒，未采用部分结果。')
    except (ArithmeticError,ValueError,OSError,BadZipFile,MemoryError,csv.Error) as exc:
        result.update(status='failed',stage='中断',detail=f'COMSOL 实验中断。{str(exc)[:400]}')
    _write(folder/'summary.json',result)
    return result

