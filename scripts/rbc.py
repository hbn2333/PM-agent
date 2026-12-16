"""Local MPI runtime and periodic Rayleigh–Bénard cell in lattice units."""
import csv
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from scripts import local_compute

SOURCE = Path(__file__).with_name('rbc_mpi.cpp')
OUTPUT = SOURCE.resolve().parents[1]/'.runtime'/'rbc-mpi'
HEADER = SOURCE.with_name('lbm_mpi.hpp')
MONITOR = ['step','nu_bottom','nu_top','max_speed','mass_error']
DRIVEN = ('forced','mixed')
LABELS = dict(conduction='纯导热校验',convection='浮力对流',forced='周期通道强制对流',mixed='周期通道混合对流')
MAX_SECONDS = 900


def toolchain(source=SOURCE):
    """Resolve local tools only. No command or path is supplied by the browser."""
    sdk = Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)'))/'Microsoft SDKs'/'MPI'
    mpi_bin = Path(os.environ.get('MSMPI_BIN') or sdk.parents[1]/'MSMPI'/'Bin')
    compiler = shutil.which('g++.exe')
    mpi = mpi_bin/'mpiexec.exe'
    if not mpi.is_file():
        mpi = Path(shutil.which('mpiexec.exe') or mpi)
    include = Path(os.environ.get('MSMPI_INC') or sdk/'Include')
    lib = Path(os.environ.get('MSMPI_LIB64') or sdk/'Lib'/'x64')
    if os.name != 'nt' or not mpi.is_file():
        raise ValueError('需要 Windows 和 Microsoft MPI 运行时。')
    if not compiler:
        raise ValueError('请将 64 位 MinGW g++ 加入 PATH。')
    if not (include/'mpi.h').is_file() or not (lib/'msmpi.lib').is_file():
        raise ValueError('缺少 Microsoft MPI SDK 的 mpi.h 或 x64 库。')
    if not source.is_file() or not HEADER.is_file():
        raise ValueError('缺少本机 MPI 求解器源码。')
    return dict(compiler=Path(compiler),mpi=mpi,include=include,lib=lib)


def grid(height,width=None):
    if type(height) is not int:
        raise ValueError('网格高度须为整数。')
    return local_compute.validate_grid(2*height if width is None else width,height)


def validate_common(inputs):
    if not isinstance(inputs,dict) or not {'height','width','processes','max_steps'} <= inputs.keys():
        raise ValueError('请确认网格、进程数和步数。')
    local_compute.validate_grid(inputs['width'],inputs['height'])
    steps = inputs['max_steps']
    if type(steps) is not int or not 100 <= steps <= 500000:
        raise ValueError('计算步数须为 100 至 500000 之间的整数。')
    if type(inputs['processes']) is not int or inputs['processes'] < 0:
        raise ValueError('进程数须为非负整数。')
    return dict(inputs)


def validate(inputs):
    if not isinstance(inputs,dict) or inputs.keys()-{'width'} != {'height','processes','mode','max_steps'}:
        raise ValueError('请确认网格、进程数、计算模式和步数。')
    if not isinstance(inputs['mode'],str) or inputs['mode'] not in LABELS:
        raise ValueError('请选择纯导热、浮力、强制或混合对流。')
    if 'width' not in inputs:
        inputs = dict(inputs,width=grid(inputs['height'])[0])
    return validate_common(inputs)


def plan(spec,height,processes,width=None,*,reference=False,mode=None):
    import topics
    if spec.get('kind')!='research' or spec.get('topic')!='convection':
        raise ValueError('请先打开对流研究。')
    b = dict(ra=10000,pr=.71) if reference else topics.evaluate(spec).get('benchmark',{})
    driven = b.get('case') in DRIVEN
    if not driven and not reference and b.get('local_solver')!='rbc-mpi':
        raise ValueError('此求解器仅适用于标准二维瑞利–贝纳德对流。请核对几何和边界条件。')
    allowed=(b['case'],) if driven else ('convection','conduction')
    if mode is None:
        mode=allowed[0]
    if mode not in allowed:
        raise ValueError('所选驱动与本版对流条件不一致，请核对计算模式。')
    nx,ny = grid(height,width)
    info = local_compute.plan(nx,ny,processes)
    ra,pr = b.get('ra',0), b['pr']
    re_target = b['re'] if driven else 0
    # Uniform horizontal force gives Umean = F H²/(12 nu) for a fully developed
    # plane channel without buoyancy. Re sets F, never the measured velocity.
    lattice=topics.rbc_lattice(ra,pr,ny) if ra else dict(alpha=.03,nu=pr*.03,g_beta=0.)
    if driven:
        alpha=min(lattice['alpha'],.04*ny/(re_target*pr))
        nu=pr*alpha
        lattice.update(alpha=alpha,nu=nu,g_beta=ra*nu*alpha/ny**3)
    target_speed=re_target*lattice['nu']/ny
    force=12*lattice['nu']*target_speed/ny**2
    info.update(nx=nx,ny=ny,ra=ra,pr=pr,re=re_target,target_speed=target_speed,force=force,
                mode=mode,ready=False,detail='',**lattice)
    if reference:
        info['reference']=True
    if not ((mode=='forced' or 0 < ra <= 1e6) and .1 <= pr <= 10):
        info['detail']='带浮力模型支持 0 < Ra ≤ 10⁶，各模式支持 0.1 ≤ Pr ≤ 10，请核对研究参数。'
    elif min(info['alpha'],info['nu']) < .002:
        info['detail']='当前网格的格子扩散率或黏度过低，请加密网格。'
    else:
        try:
            toolchain()
            info['ready']=True
        except ValueError as exc:
            info['detail']=str(exc)
    return info


def monitor(path,steps,columns=MONITOR):
    """Consume complete flushed rows only while the writer may still be active."""
    if not path.is_file():
        return []
    text=path.read_text(encoding='ascii')
    lines=text[:text.rfind('\n')+1].splitlines()
    if not lines:
        return []
    if lines[0].split(',')!=list(columns):
        raise ValueError('监测表头与求解器不匹配。')
    history=[]
    for line in lines[1:]:
        raw=line.split(',')
        if len(raw)!=len(columns):
            raise ValueError('监测行不完整。')
        step=int(raw[0])
        values=list(map(float,raw[1:]))
        row=dict(zip(columns,[step,*values],strict=True))
        if (not (0 < step <= steps) or (history and step<=history[-1]['step'])
                or not all(map(math.isfinite,values))
                or any(v<0 for k,v in row.items() if k in ('max_speed','residual') or k.endswith('_error'))):
            raise ValueError('监测值非有限或步号无效。')
        history.append(row)
    return history


def read_field(path,nx,ny):
    """Validate the full gather order and retain a decimated preview for SQLite."""
    stride=max(1,math.ceil(max(nx,ny)/128))
    temperature,speed=[],[]
    deviation=0.
    with path.open(encoding='ascii',newline='') as f:
        data=csv.reader(f)
        if next(data,None)!=['x','y','temperature','ux','uy','rho']:
            raise ValueError('末帧表头与求解器不匹配。')
        count=0
        for row in data:
            x,y=map(int,row[:2])
            if (x,y)!=(count%nx,count//nx) or y>=ny:
                raise ValueError('MPI 末帧坐标缺失、重复或顺序错误。')
            t,u,v,rho=map(float,row[2:])
            if not all(map(math.isfinite,(t,u,v,rho))) or rho<=0:
                raise ValueError('末帧包含无效温度、速度或密度。')
            deviation=max(deviation,abs(t-(1-(y+.5)/ny)))
            if x%stride==0 and y%stride==0:
                temperature.append(round(t,8))
                speed.append(round(math.hypot(u,v),10))
            count+=1
        if count!=nx*ny:
            raise ValueError('MPI 末帧网格不完整。')
    return dict(width=math.ceil(nx/stride),height=math.ceil(ny/stride),
                temperature=temperature,speed=speed),deviation


def _write_json(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf-8')


def _build(folder,tools,env,source=SOURCE,model='rbc'):
    if not (folder/HEADER.name).is_file():
        shutil.copyfile(HEADER,folder/HEADER.name)
    cmd=[tools['compiler'],'-std=c++17','-O3','-m64','-DNOMINMAX',source.name,
         '-o',model+'.exe','-I',tools['include'],'-L',tools['lib'],'-lmsmpi']
    with (folder/'build.log').open('wb') as log:
        p=subprocess.run(cmd,cwd=folder,env=env,stdout=log,stderr=subprocess.STDOUT,
                         timeout=90,creationflags=subprocess.CREATE_NO_WINDOW)
    if p.returncode or not (folder/(model+'.exe')).is_file():
        raise ValueError('MPI 求解器编译失败，请检查 build.log 和 64 位编译环境。')


def _solve(folder,tools,env,result,progress,stopped,model='rbc',
           parameters=('ra','pr','alpha'),columns=MONITOR):
    steps=result['max_steps']
    interval=max(10,min(500,steps//150),math.ceil(steps/500))
    cmd=[str(tools['mpi']),'-n',str(result['processes']),str(folder/(model+'.exe'))]
    cmd+=[str(result[k]) for k in ('nx','ny','max_steps',*parameters)]+[str(interval)]
    result['interval']=interval
    start=time.monotonic()
    requested=None
    timed_out=False
    with (folder/'solver.log').open('wb') as log, subprocess.Popen(
            cmd,cwd=folder,env=env,stdout=log,stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        try:
            while proc.poll() is None:
                now=time.monotonic()
                if requested is None and (stopped() or now-start>=MAX_SECONDS):
                    timed_out=now-start>=MAX_SECONDS
                    requested=now
                    (folder/'STOP').touch()
                if requested is not None and now-requested>8:
                    proc.kill()
                    break
                history=monitor(folder/'monitor.csv',steps,columns)
                if history and history[-1]['step']!=result['step']:
                    result.update(step=history[-1]['step'],history=history)
                    progress(result)
                try:
                    proc.wait(timeout=.35)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if proc.poll() is None:
                (folder/'STOP').touch()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
    result['solve_seconds']=round(time.monotonic()-start,3)
    if timed_out:
        raise ValueError('已到 15 分钟单次计算上限。请降低步数或网格规模。')
    if proc.returncode and not stopped():
        raise ValueError('MPI 计算异常退出，请检查稳定性与 solver.log。')
    history=monitor(folder/'monitor.csv',steps,columns)
    if stopped():
        if history:
            result.update(history=history,step=history[-1]['step'])
        return
    if [row['step'] for row in history]!=[*range(interval,steps,interval),steps]:
        raise ValueError('输出未覆盖预定监测步，不能确认计算完成。')
    result.update(history=history,step=steps)

def _finish(folder,result):
    field,linear_error=read_field(folder/'field.csv',result['nx'],result['ny'])
    rows=result['history']
    last=rows[-1]
    result['field']=field
    result['max_mass_error']=max(r['mass_error'] for r in rows)
    result['peak_mach']=math.sqrt(3)*max(r['max_speed'] for r in rows)
    result['heat_gap']=abs(last['nu_bottom']-last['nu_top'])
    if result['max_mass_error']>1e-5 or result['peak_mach']>.3:
        raise ValueError('质量漂移或马赫数超出试算范围，请复查参数和网格。')
    if result['mode']=='conduction':
        result['linear_error']=linear_error
        if linear_error>1e-6 or max(abs(r[k]-1) for r in rows for k in ('nu_bottom','nu_top'))>1e-5:
            raise ValueError('纯导热线性温度或板面 Nu 检查未通过。')
        detail=f'纯导热线性解保持检查通过。末帧最大温差误差 {linear_error:.3g}，板面 Nu 接近 1。'
    else:
        tail=rows[-min(10,len(rows)):]
        result['nu_window_span']=max(max(r[k] for r in tail)-min(r[k] for r in tail)
                                      for k in ('nu_bottom','nu_top'))
        detail=(f"末步下板 Nu {last['nu_bottom']:.6g}，上板 Nu {last['nu_top']:.6g}。"
                f"最近 {len(tail)} 个采样点的最大 Nu 极差 {result['nu_window_span']:.3g}。"
                '达到设定步数，仍需复核流动发展、时间收敛和网格误差。')
        if result['mode'] in DRIVEN:
            result.update(mean_speed=last['mean_speed'],measured_re=last['measured_re'])
            detail=(f"周期通道层流参考 Re {result['re']:.6g}，末步按实际平均轴向速度计算的 Re "
                    f"{last['measured_re']:.6g}。"+detail)
    result.update(status='rbc_result',ok=True,detail=detail)


def run_mpi(args,*,progress,stopped,run_id,source,output,model,label,parameters,columns,finish,
            extras=(),prepare=None,partition='x'):
    """Execute only the recorded, validated plan in its own directory."""
    if not re.fullmatch('[0-9a-f]{32}',run_id):
        raise ValueError('计算编号无效。')
    p=args['plan']
    folder=output/run_id
    folder.mkdir(parents=True,exist_ok=False)
    result=dict(status='running',ok=False,detail='正在编译本机 MPI 求解器。',step=0,
                max_steps=args['max_steps'],mode=args.get('mode',model),history=[],
                folder=f'.runtime/{model}-mpi/{run_id}',**{k:p[k] for k in
                ('nx','ny','processes',*parameters,*extras)})
    if p.get('reference'):
        result['reference']=True
        label='独立参考 · '+label
    if model=='rbc' and args['mode']=='conduction':
        result.update(ra=0,g_beta=0)
    shape=f"{p['nx']} × {p['ny']}" if 'nz' not in p else f"{p['nx']} × {p['ny']} × {p['nz']}"
    result['source']=f"{label} · {shape} · {p['processes']} 进程"
    env=dict(os.environ,OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1')
    try:
        tools=toolchain(source)
        for path,key in [(source,'source_sha256'),(HEADER,'header_sha256')]:
            code=path.read_bytes()
            result[key]=sha256(code).hexdigest()
            (folder/path.name).write_bytes(code)
        _write_json(folder/'inputs.json',args)
        progress(result)
        if prepare and not stopped():
            prepare(folder,result,stopped)
            progress(result)
        if not stopped():
            _build(folder,tools,env,source,model)
        if not stopped():
            local_compute.validate_grid(p['nx'],p['ny'])
            current=local_compute.plan(p['nx'],p['ny'])
            if p['processes']>current['max_processes']:
                raise ValueError('可用核心已变化，请重新确认进程数。')
            result.update(detail=f"正在运行 {p['processes']} 个 MPI 进程，按 {partition} 方向分区。")
            progress(result)
            _solve(folder,tools,env,result,progress,stopped,model,parameters,columns)
        if stopped():
            result.update(status='stopped',detail='本次计算已停止，保留已记录的监测值。')
        else:
            finish(folder,result)
    except (ValueError, OSError, subprocess.TimeoutExpired, MemoryError) as exc:
        if isinstance(exc,MemoryError):
            exc=ValueError('准备或读取网格时可用内存不足，请释放内存或减小网格。')
        result.update(status='failed',ok=False,detail=str(exc)[:500])
    _write_json(folder/'summary.json',result)
    return result


def run(args,*,progress,stopped,run_id):
    driven=args['mode'] in DRIVEN
    if driven != bool(args['plan']['force']) or (driven and args['plan']['mode']!=args['mode']):
        raise ValueError('计算模式与已记录的水平驱动不一致。')
    columns=MONITOR+['mean_speed','measured_re'] if driven else MONITOR
    return run_mpi(args,progress=progress,stopped=stopped,run_id=run_id,
                   source=SOURCE,output=OUTPUT,model='rbc',
                   label=LABELS[args['mode']],parameters=('ra','pr','alpha','force'),
                   extras=('nu','g_beta','re','target_speed'),columns=columns,finish=_finish)
