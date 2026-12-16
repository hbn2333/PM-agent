"""Periodic pressure-equivalent plane channel, paired with the analytic solution."""
import csv
import math
from pathlib import Path

from scripts import local_compute, rbc

SOURCE = Path(__file__).with_name('poiseuille_mpi.cpp')
OUTPUT = SOURCE.resolve().parents[1]/'.runtime'/'poiseuille-mpi'
MONITOR = ['step','max_speed','mean_speed','flow_rate','profile_error','mass_error','residual']


def toolchain():
    return rbc.toolchain(SOURCE)


def _check_physics(nu,umax):
    if type(nu) not in (int,float) or not .02 <= nu <= .3:
        raise ValueError('格子运动黏度 ν 须在 0.02 至 0.3 之间。')
    if type(umax) not in (int,float) or not .001 <= umax <= .08:
        raise ValueError('解析中心格子速度须在 0.001 至 0.08 之间。')


def validate(inputs):
    if not isinstance(inputs,dict) or inputs.keys() != {'width','height','processes','max_steps','nu','umax'}:
        raise ValueError('请确认通道网格、进程数、步数、运动黏度和中心速度。')
    _check_physics(inputs['nu'],inputs['umax'])
    return rbc.validate_common(inputs)


def plan(spec,height,processes,width=None,nu=.1,umax=.03):
    if spec.get('kind')!='research' or spec.get('topic')!='flow':
        raise ValueError('请先打开流动研究。')
    _check_physics(nu,umax)
    nx,ny=rbc.grid(height,width)
    info=local_compute.plan(nx,ny,processes)
    # Re uses the mean velocity of the continuous parabola and the plate gap.
    info.update(nx=nx,ny=ny,nu=nu,umax=umax,force=8*nu*umax/ny**2,
                re=2*umax*ny/(3*nu),ready=False,detail='')
    try:
        toolchain()
        info['ready']=True
    except ValueError as exc:
        info['detail']=str(exc)
    return info


def read_field(path,nx,ny,umax):
    """Read in gather order. Recompute monitors independently, retaining a small preview."""
    stride_x=max(1,math.ceil(nx/128))
    stride_y=max(1,math.ceil(ny/128))
    profile_stride=max(1,math.ceil(ny/1024))
    speed,profile=[],[]
    err2=ref2=mass=total=maximum=0.
    with path.open(encoding='ascii',newline='') as f:
        data=csv.reader(f)
        if next(data,None)!=['x','y','ux','uy','rho']:
            raise ValueError('末帧表头与求解器不匹配。')
        for y in range(ny):
            s=(y+.5)/ny
            exact=4*umax*s*(1-s)
            row_sum=0.
            for x in range(nx):
                row=next(data,None)
                if not row or len(row)!=5 or (int(row[0]),int(row[1]))!=(x,y):
                    raise ValueError('MPI 末帧坐标缺失、重复或顺序错误。')
                u,v,rho=map(float,row[2:])
                if not all(map(math.isfinite,(u,v,rho))) or rho<=0 or u*u+v*v>.03:
                    raise ValueError('末帧包含无效速度或密度。')
                err2+=(u-exact)**2
                mass+=rho-1
                maximum=max(maximum,u)
                row_sum+=u
                if x%stride_x==0 and y%stride_y==0:
                    speed.append(round(math.hypot(u,v),10))
            total+=row_sum
            ref2+=nx*exact**2
            if y%profile_stride==0 or y==ny-1:
                profile.append(dict(y=y+.5,u=row_sum/nx,exact=exact))
        if next(data,None) is not None:
            raise ValueError('MPI 末帧存在多余网格。')
    return (dict(width=math.ceil(nx/stride_x),height=math.ceil(ny/stride_y),speed=speed),
            profile,dict(profile_error=math.sqrt(err2/ref2),mass_error=abs(mass/(nx*ny)),
                         mean_speed=total/(nx*ny),max_speed=maximum,flow_rate=total/nx))


def _finish(folder,result):
    rows=result['history']
    last=rows[-1]
    field,profile,checks=read_field(folder/'field.csv',result['nx'],result['ny'],result['umax'])
    if not all(math.isclose(last[k],v,rel_tol=1e-7,abs_tol=1e-12) for k,v in checks.items()):
        raise ValueError('末帧与监测结果不一致，请检查求解日志。')
    mass=max(r['mass_error'] for r in rows)
    if mass>1e-5:
        raise ValueError('质量漂移超过试算范围，请核对工况。')
    verified=last['profile_error']<.001 and mass<1e-8 and last['residual']<1e-8
    result.update(last)
    result.update(field=field,profile=profile,max_mass_error=mass,verified=verified,
                  peak_mach=math.sqrt(3)*max(r['max_speed'] for r in rows))
    note=('满足本次平板通道基准判据，网格无关性仍需另行核对。' if verified else
          '尚未同时满足剖面、质量和稳态判据。请结合监测曲线复核计算时长及参数。')
    detail=(f"轴向速度相对 L2 误差 {100*last['profile_error']:.4g}%，"
            f"最大质量相对漂移 {mass:.3g}，末两次采样速度相对变化 {last['residual']:.3g}。"
            +note)
    result.update(status='poiseuille_result',ok=True,detail=detail)


def run(args,*,progress,stopped,run_id):
    return rbc.run_mpi(args,progress=progress,stopped=stopped,run_id=run_id,
                       source=SOURCE,output=OUTPUT,model='poiseuille',label='平板泊肃叶流',
                       parameters=('nu','umax'),extras=('force','re'),columns=MONITOR,finish=_finish)
