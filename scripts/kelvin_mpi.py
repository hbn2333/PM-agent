"""A single-drive D3Q19 MPI run for a synthetic periodic Kelvin cell."""
from hashlib import sha256
import importlib.util
import math
from pathlib import Path

from scripts import local_compute, rbc

SOURCE = Path(__file__).with_name('kelvin_mpi.cpp')
KERNEL = SOURCE.with_name('pore_flow.cpp')
OUTPUT = SOURCE.resolve().parents[1]/'.runtime'/'kelvin-mpi'
DEFAULTS = dict(axis='x',pitch_mm=2,ratio=.08)
MONITOR = ['step','mean_velocity','mass_error','density_error','drift','max_speed','flux_spread','k_m2']


def _volume(size):
    if type(size) is not int or size<4:
        raise ValueError('周期单元每边格数须为至少 4 的整数。')
    if size>(2**31-1)//3//size//size:
        raise ValueError('三维速度场超过 MPI 32 位收集索引范围，请减小网格。')
    n=size**3
    # Includes two D3Q19 states with one ghost plane on each side, pull links,
    # monitor snapshots, gathered velocities, topology labels, and work buffers.
    needed=640*n
    free=local_compute.available_memory()
    if free is not None and free<needed:
        raise ValueError(f'网格预计需 {needed/2**20:.1f} MiB，当前仅有 {free/2**20:.1f} MiB 可用。请释放内存或减小网格。')
    return n


def validate(inputs):
    if not isinstance(inputs,dict) or inputs.keys()!={'size','processes','max_steps'}:
        raise ValueError('请给出周期单元每边格数、进程数和步数。')
    n=inputs['size']
    _volume(n)
    rbc.validate_common(dict(inputs,width=n,height=n))
    return dict(inputs)


def plan(spec,size,processes):
    d=spec.get('inputs',{})
    if (spec.get('kind')!='research' or spec.get('topic')!='flow'
            or d.get('goal')!='permeability' or d.get('structure','kelvin')!='kelvin'):
        raise ValueError('仅适用于指定 Kelvin 周期骨架的流动渗透率项目。')
    _volume(size)
    axis,pitch,ratio=(d.get(k,DEFAULTS[k]) for k in ('axis','pitch_mm','ratio'))
    if (axis not in ('x','y','z') or type(pitch) not in (int,float)
            or not 0<pitch<=1e30 or type(ratio) not in (int,float) or not 0<ratio<1):
        raise ValueError('请核对周期边长、杆径比和流向。')
    if size*ratio<1:
        raise ValueError(f'杆径不足一个格点。每边至少需 {math.ceil(1/ratio)} 格，还需检查骨架连通性。')
    info=local_compute.plan(size,size*size,processes)
    # Each rank addresses 19 populations including both halo planes using int.
    planes=math.ceil(size/info['processes'])+2
    if 19*size**2*planes>2**31-1:
        raise ValueError('单进程格子分布索引超出 32 位范围。请增加进程数或减小网格。')
    info.update(nx=size,ny=size,nz=size,size=size,axis=axis,axis_index='xyz'.index(axis),
                nu=.2,force=1e-6,pitch_mm=pitch,spacing_um=pitch*1000/size,
                ratio=ratio,assumed=[k for k in ('structure',*DEFAULTS) if k not in d],ready=False,detail='')
    try:
        rbc.toolchain(SOURCE)
        if not KERNEL.is_file() or not SOURCE.with_name('kelvin.py').is_file():
            raise ValueError('本地 Kelvin 体素生成或孔尺度求解源码缺失。')
        if not importlib.util.find_spec('numpy'):
            raise ValueError('Kelvin 体素生成和结果复核需要 NumPy。')
        info['ready']=True
    except ValueError as exc:
        info['detail']=str(exc)
    return info


def mask(size,ratio,stopped=lambda:False):
    """Rasterize the same periodic struts as kelvin.mask without rounding N/4.

    Coordinates use units of 1/(8*N), so the midpoint of every edge lands
    exactly on an integer for odd grid sizes too. Array axes are Z,Y,X.
    """
    import numpy as np
    from scripts import kelvin
    n=size
    coords=np.ogrid[4:8*n:8,4:8*n:8,4:8*n:8]
    solid=np.zeros((n,n,n),dtype=np.uint8)
    for start,direction in kelvin._edges():
        mid=[(2*s+d)*n for s,d in zip(start,direction)]
        displacement=[(c-m+4*n)%(8*n)-4*n for c,m in zip(coords,mid)]
        for i in range(0,n,16):
            if stopped():
                return None
            offset=[displacement[0][i:i+16],*displacement[1:]]
            dot=sum(x*d for x,d in zip(offset,direction))
            t=np.clip(dot/2,-n,n)
            dist2=sum(x*x for x in offset)-2*t*dot+2*t*t
            solid[i:i+16][dist2<=(4*ratio*n)**2]=1
    return solid


def _prepare(folder,result,stopped):
    from scripts import kelvin
    _volume(result['size'])
    code=KERNEL.read_bytes()
    result['kernel_sha256']=sha256(code).hexdigest()
    (folder/KERNEL.name).write_bytes(code)
    raw=mask(result['size'],result['ratio'],stopped)
    if raw is None:
        return
    geo=kelvin.describe(raw,result['axis'])
    result.update(geo)
    raw.tofile(folder/'mask.raw')
    if not 0<geo['porosity']<1 or not all(geo[k] for k in
            ('connected','periodic_connected','fully_periodic_connected')):
        raise ValueError('当前分辨率未通过孔隙贯通检查，请加密网格。')
    if not geo['solid_connected'] or not geo['solid_winds_all_axes']:
        raise ValueError('网格未解析出三轴连续的 Kelvin 骨架，请加密网格。')


def _finish(folder,result):
    import numpy as np
    n=result['size']
    path=folder/'velocity.raw'
    if path.stat().st_size!=n**3*3*8:
        raise ValueError('MPI 汇总的三维速度场长度不符。')
    u=np.memmap(path,dtype=np.float64,shape=(n,n,n,3),mode='r')
    solid=np.memmap(folder/'mask.raw',dtype=np.uint8,shape=(n,n,n),mode='r')
    if sha256(solid).hexdigest()!=result['mask_sha256']:
        raise ValueError('运行期间几何掩膜发生变化。')
    if not np.isfinite(u).all() or (u[solid!=0]!=0).any():
        raise ValueError('速度场含非有限值或固体节点出现非零速度。')
    last=result['history'][-1]
    mean=float(u[...,result['axis_index']].mean())
    permeability=result['nu']*mean/result['force']*(result['spacing_um']*1e-6)**2
    if (mean<=0 or not math.isclose(mean,last['mean_velocity'],rel_tol=1e-7)
            or not math.isclose(permeability,last['k_m2'],rel_tol=1e-7)):
        raise ValueError('速度场与监测流量或渗透率不一致。')
    stride=math.ceil(n/128)
    speed=np.linalg.norm(u[n//2,::stride,::stride],axis=-1)
    result['field']=dict(width=speed.shape[1],height=speed.shape[0],speed=speed.round(12).ravel().tolist())
    rows=result['history']
    result.update(last)
    result['max_mass_error']=max(r['mass_error'] for r in rows)
    result['max_density_error']=max(r['density_error'] for r in rows)
    result['peak_speed']=max(r['max_speed'] for r in rows)
    if result['max_mass_error']>1e-5 or result['peak_speed']>math.sqrt(.03):
        raise ValueError('质量漂移或速度超出试算范围，请复查工况。')
    stable=(len(rows)>=2 and all(frame['drift']<1e-6 for frame in rows[-2:])
            and result['max_mass_error']<=1e-8 and result['max_density_error']<=1e-3
            and result['peak_speed']<=.05 and last['flux_spread']<=1e-3)
    state=('本次驱动通过稳态与收支检查。' if stable else '尚未通过稳态或收支检查，请核对监测曲线和计算时长。')
    detail=(f"单组驱动估算渗透率 {permeability:.5g} m²，孔隙率 {result['porosity']:.3%}。"
            +state+'仍需正反向、双倍驱动和网格对照，不可直接当作实测材料参数。')
    result.update(ok=True,status='kelvin_result',converged=stable,detail=detail)


def run(args,*,progress,stopped,run_id):
    return rbc.run_mpi(args,progress=progress,stopped=stopped,run_id=run_id,
                       source=SOURCE,output=OUTPUT,model='kelvin',label='Kelvin 单组渗透率',
                       parameters=('axis_index','force','pitch_mm'),
                       extras=('size','nz','axis','ratio','nu','spacing_um','assumed'),
                       columns=MONITOR,finish=_finish,prepare=_prepare,partition='z')
