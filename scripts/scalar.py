"""Shared nonadvective heat, single-species diffusion and isothermal melting."""
import csv
import math
from pathlib import Path

from scripts import local_compute, rbc

SOURCE = Path(__file__).with_name('scalar_mpi.cpp')
OUTPUT = SOURCE.resolve().parents[1]/'.runtime'
MONITOR = ['step','mean','lower_flux','upper_flux','balance_error','linear_error','liquid_fraction']
LABELS = {'heat':'瞬态导热','mass':'单组分扩散','phase':'焓法相变'}


def read_field(path,nx,ny,topic):
    """Check all coordinates and the constitutive relation before decimating for display."""
    dx,dy=math.ceil(nx/128),math.ceil(ny/128)
    values,liquid=[],[]
    total=fraction=deviation=0.
    low,high=math.inf,-math.inf
    with path.open(encoding='ascii',newline='') as f:
        rows=csv.reader(f)
        if next(rows,None)!=['x','y','value','liquid']:
            raise ValueError('末帧表头与求解器不匹配。')
        for y in range(ny):
            steady=1-(y+.5)/ny
            for x in range(nx):
                row=next(rows,None)
                if not row or len(row)!=4 or (int(row[0]),int(row[1]))!=(x,y):
                    raise ValueError('MPI 末帧坐标缺失、重复或顺序错误。')
                value,f=map(float,row[2:])
                if not (-.5 < value < 1.5 and 0 <= f <= 1):
                    raise ValueError('末帧含有无效标量或液相率。')
                if topic=='phase':
                    if (value<.5-1e-12 and f!=0) or (value>.5+1e-12 and f!=1):
                        raise ValueError('末帧温度和液相率与等温相变条件不符。')
                elif f!=0:
                    raise ValueError('纯扩散和导热算例不应包含液相。')
                total+=value
                fraction+=f
                low=min(value,low)
                high=max(value,high)
                deviation=max(deviation,abs(value-steady))
                if x%dx==0 and y%dy==0:
                    values.append(round(value,9))
                    if topic=='phase':
                        liquid.append(round(f,9))
        if next(rows,None) is not None:
            raise ValueError('MPI 末帧存在多余网格。')
    field=dict(width=math.ceil(nx/dx),height=math.ceil(ny/dy))
    field['concentration' if topic=='mass' else 'temperature']=values
    if topic=='phase':
        field['liquid']=liquid
    return field,dict(mean=total/(nx*ny),liquid_fraction=fraction/(nx*ny),linear_error=deviation,
                      minimum=low,maximum=high)


class Scalar:
    def __init__(self,topic):
        if topic not in LABELS:
            raise ValueError('不支持的标量求解器。')
        self.topic=topic

    def _check_physics(self,diffusivity,latent):
        if type(diffusivity) not in (int,float) or not .005 <= diffusivity <= .3:
            raise ValueError('格子扩散率须在 0.005 至 0.3 之间。')
        if self.topic=='phase':
            if type(latent) not in (int,float) or not .01 <= latent <= 100:
                raise ValueError('无量纲潜热须在 0.01 至 100 之间。')
        elif latent is not None:
            raise ValueError('只有相变计算可设置潜热。')

    def validate(self,inputs):
        keys={'width','height','processes','max_steps','diffusivity'}
        if self.topic=='phase':
            keys.add('latent')
        if not isinstance(inputs,dict) or inputs.keys()!=keys:
            raise ValueError('请核对网格、进程数、步数和材料参数。')
        self._check_physics(inputs['diffusivity'],inputs.get('latent'))
        return rbc.validate_common(inputs)

    def plan(self,spec,height,processes,width=None,diffusivity=.1,latent=None):
        if spec.get('kind')!='research' or spec.get('topic')!=self.topic:
            raise ValueError('当前项目与标量求解器不匹配。')
        if self.topic=='phase' and latent is None:
            latent=1.
        self._check_physics(diffusivity,latent)
        nx,ny=rbc.grid(height,width)
        info=local_compute.plan(nx,ny,processes)
        info.update(nx=nx,ny=ny,diffusivity=diffusivity,latent=latent or 0,ready=False,detail='')
        try:
            rbc.toolchain(SOURCE)
            info['ready']=True
        except ValueError as exc:
            info['detail']=str(exc)
        return info

    def _finish(self,folder,result):
        field,checks=read_field(folder/'field.csv',result['nx'],result['ny'],self.topic)
        last=result['history'][-1]
        if not all(math.isclose(last[k],checks[k],rel_tol=1e-7,abs_tol=1e-12)
                   for k in ('mean','liquid_fraction','linear_error')):
            raise ValueError('末帧与监测值不一致，请核对求解日志。')
        balance=max(t['balance_error'] for t in result['history'])
        if balance>1e-6:
            raise ValueError('累计净输入与场量变化的相对误差超过 10⁻⁶，请复核收支。')
        quantity='浓度' if self.topic=='mass' else '温度'
        detail=f"末步平均{quantity} {last['mean']:.6g}。"
        if self.topic=='phase':
            detail+=f"平均液相率 {last['liquid_fraction']:.4%}。"
        detail+=(f"监测期最大收支相对误差 {balance:.3g}。"
                 f"与线性稳态分布的最大偏差 {last['linear_error']:.4g}，不能据此判断瞬态精度。")
        low,high=checks['minimum'],checks['maximum']
        if low < -1e-9 or high > 1+1e-9:
            warning=(f"末帧{quantity}范围 [{low:.5g}, {high:.5g}] 超出物理范围 [0, 1]，"
                     "请核查初期振荡与网格分辨率。")
            detail+=warning
            result['warnings']=[warning]
        result.update(last)
        result.update(field=field,max_balance_error=balance,minimum=low,maximum=high,detail=detail,
                      status=self.topic+'_result',ok=True)

    def run(self,args,*,progress,stopped,run_id):
        return rbc.run_mpi(args,progress=progress,stopped=stopped,run_id=run_id,
                           source=SOURCE,output=OUTPUT/(self.topic+'-mpi'),model=self.topic,
                           label=LABELS[self.topic],parameters=('diffusivity','latent'),
                           columns=MONITOR,finish=self._finish)
