"""Version-bound local MPI capabilities."""
import math
import re


MODELS = {
    'flow': ('poiseuille-mpi','平行板泊肃叶流','二维通道，水平周期、上下半格无滑移，恒定体力驱动。'),
    'convection': ('rbc-mpi','瑞利–贝纳德对流','二维水平周期，上下恒温无滑移，下热上冷。'),
    'heat': ('heat-mpi','瞬态导热','均匀介质的二维热扩散，底板温度 1、顶板 0，水平周期，初始温度 0。'),
    'mass': ('mass-mpi','组分扩散','二维单组分纯扩散，底板浓度 1、顶板 0，水平周期，初始浓度 0。'),
    'phase': ('phase-mpi','焓法相变','二维纯导热熔化，初始固相温度 0，下板 1、上板 0，水平周期，熔点 0.5，显热系数 1。'),
}
NUMBERS = {'nu':(.02,.3),'umax':(.001,.08),'diffusivity':(.005,.3),'latent':(.01,100)}
GRID = re.compile(r'(?<![\d.])(\d{1,9})\s*[×xX*]\s*(\d{1,9})(?![\d.])')


def bind(spec,result):
    """Expose a solver even for pre-4.0 designs. Never treat a reference as project evidence."""
    topic=spec.get('topic')
    if spec.get('kind')!='research' or topic not in MODELS:
        return result
    plugin,model,scope=MODELS[topic]
    d=spec['inputs']
    text=' '.join([spec['question'],*(str(d.get(k,'')) for k in ('reference','material','species'))])
    defaults=dict(width=128,height=64,processes=0,max_steps=20000)
    reference=bool(re.search(r'三维|3d|多孔|泡沫|非均匀|各向异性|圆管|圆柱|球形|孔隙|渗透率|圆形|复杂几何|porous|pipe|cylinder|reactive|旋转|绝热',text,re.I))
    if topic=='flow' and d.get('goal')=='permeability' and d.get('structure','kelvin')=='kelvin':
        plugin,model='kelvin-mpi','三维 Kelvin 骨架渗透率'
        reference=bool(re.search('CT|真实样品|扫描重建|非周期',text,re.I))
        scope='三维周期 Kelvin 骨架，单组体力驱动。渗透率仅作为该理想模型的初步估计，仍需线性和网格对照。'
        defaults=dict(size=32,processes=0,max_steps=6000)
    elif topic=='flow':
        defaults.update(nu=.1,umax=.03,max_steps=100000)
        reference |= (d.get('goal') in ('permeability','resistance') or
                      bool(re.search(r'滑移壁|自由滑移|湍流|绕流|方腔|库埃特|couette|cavity|非牛顿|障碍物|入口|出口',text,re.I)))
    elif topic=='convection':
        b=result.get('benchmark',{})
        case=b.get('case')
        channel=case in ('forced','mixed') and not reference and not (
            {'geometry','thermal_boundary','flow_boundary','velocity_m_s'} & d.keys()
            or re.search('侧壁|进出口|入口|出口|恒热流|非周期|方腔|自由滑移|封闭',text))
        reference=not channel and b.get('local_solver')!=plugin
        defaults.update(width=200,height=100,mode=case if channel else 'convection',max_steps=200000)
        if reference:
            scope+='独立基准使用 Ra = 10000、Pr = 0.71。'
        elif channel:
            model='混合对流通道' if case=='mixed' else '强制对流通道'
            scope+=f"水平体力驱动，目标 Re = {b['re']:g}，Pr = {b['pr']:g}。"
            if case=='mixed':
                scope+=f"Ra = {b['ra']:g}。"
        else:
            scope+=f"本版 Ra = {b['ra']:g}，Pr = {b['pr']:g}。"
    else:
        reference |= bool(d or re.search(r'对流|通流|反应|辐射|多组分|非等温|强制|恒热流|流固耦合',text))
        defaults.update(diffusivity=.1)
        if topic=='phase':
            defaults.update(latent=1.)
    dimensions=GRID.search(spec['question'])
    if dimensions and 'width' in defaults:
        defaults.update(width=int(dimensions[1]),height=int(dimensions[2]))
    for key in defaults.keys() & NUMBERS.keys():
        match=re.search(r'(?<![a-z])'+key+r'\s*[=＝:：]\s*(\d*\.?\d+(?:e[+-]?\d+)?)(?![a-z0-9.^])',text,re.I)
        if match and math.isfinite(float(match[1])):
            defaults[key]=float(match[1])
    if reference:
        scope='独立对照，不能替代项目指定的工况或材料。'+scope
    cap=dict(plugin=plugin,model=model,defaults=defaults,reference=reference,
             scope=scope+'计算采用格子单位。')
    out=dict(result,compute=cap)
    if not reference and (out.get('decision')=='benchmark' or
                          (topic=='phase' and out.get('decision')=='missing')):
        summary=f'{model}可在本机运行。网格可自定义，MPI 进程数可自动分配。'
        action='在对话中要求运行并分析，或点击“本机计算”调整参数。'
        out.update(summary=summary,strategy=cap['scope'],next=action)
        if out.get('plan'):
            out['plan']=dict(out['plan'],reason=summary,next=action)
        if len(out.get('steps',[]))==4:
            out['steps']=[out['steps'][0],dict(out['steps'][1],detail=out['strategy']),
                          dict(out['steps'][2],name='计算模型',detail=summary),dict(out['steps'][3],detail=action)]
    return out
