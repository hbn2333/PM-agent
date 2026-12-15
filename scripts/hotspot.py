"""Bounded paired Kelvin conduction + transient sheet experiment. No fluid dynamics."""
from math import isfinite

# Explicit priors for a screening experiment, not sample measurements.
PRIORS = dict(side=.10,face=.001,h=20000.,k_s=390.,k_f=.60,cv_s=3.45e6,cv_f=4.18e6)
LABELS = dict(uniform='均布加热',spot='集中加热',capacity='仅改变热容',conductivity='仅改变导热')
SOURCE = '理想 Kelvin 骨架 · 固定换热边界与共同铜底板的模型对照'


def validate(args):
    if type(args) is not dict or args.keys()!={'power','inlet','thickness','axis','ratios','fraction','pulse'}:
        raise ValueError('仅接受已登记的冷板热对照条件。')
    ratios=args['ratios']
    if (not isinstance(ratios,list) or len(ratios)!=2 or
            not all(type(r) is float and r in (.06,.08,.10) for r in ratios) or ratios[0]>=ratios[1]
            or args['axis'] not in ('x','y','z')
            or not all(type(args[k]) in (int,float) and isfinite(args[k])
                       for k in ('power','inlet','thickness','pulse','fraction'))
            or not 0<args['power']<=1e5 or not 0<=args['inlet']<=100
            or not .001<=args['thickness']<=.03 or args['fraction'] not in (.25,.5,.75)
            or args['pulse'] not in (.25,.5,1.,2.)):
        raise ValueError('冷板热对照条件超出受支持的取值范围。')
    return args


def _media(args,size):
    from .kelvin_heat import solve
    p=PRIORS
    rows=[]
    for r in args['ratios']:
        m=solve(size,r,args['axis'],p['k_s'],p['k_f'])
        eps=m['porosity']
        m['cv']=(1-eps)*p['cv_s']+eps*p['cv_f']
        rows.append(m)
    return rows


def _cases(args,media,h,n,full=False):
    from .thermal_plate import solve
    p=PRIORS
    d,b=args['thickness'],p['face']
    cache={}

    def response(ki,ci,f):
        index=(ki,ci,f)
        if index not in cache:
            # Use exact areal conductance and heat capacity of the two parallel layers.
            k=(d*media[ki]['k_w_mk']+b*p['k_s'])/(d+b)
            cv=(d*media[ci]['cv']+b*p['cv_s'])/(d+b)
            data=solve(k=k,cv=cv,side=p['side'],thickness=d+b,h=h,inlet=args['inlet'],
                       power=args['power'],fraction=f,pulse=args['pulse'],n=n)
            if not full:
                del data['series']
            cache[index]=dict(data,k=k,cv=cv,fraction=f)
        return cache[index]

    cases=[]
    for name,label in LABELS.items():
        fraction=1 if name=='uniform' else args['fraction']
        # Only B is changed in each one-factor counterfactual. A stays fixed.
        cases.append(dict(id=name,label=label,a=response(0,0,fraction),
                          b=response(int(name!='capacity'),int(name!='conductivity'),fraction)))
    return cases


def run(args,*,run_id):
    args=validate(args)
    fine=_media(args,64)
    coarse=_media(args,48)
    h=PRIORS['h']
    cases=_cases(args,fine,h,256,True)
    checks=[dict(size=size,n=n,h=boundary,
                 cases=_cases(args,fine if size==64 else coarse,boundary,n))
            for size,n,boundary in ((64,128,h),(48,256,h),(64,256,h/2),(64,256,2*h))]
    return dict(ok=True,status='comparison',source=SOURCE,conditions=PRIORS.copy(),
                detail='已完成四组热对照、两档骨架、两档板网格和换热边界敏感性试算。判据与假设修订见研究记录。',
                media=fine,coarse=coarse,cases=cases,checks=checks,sample_eligible=False,
                warnings=['恒物性、深度平均、等效换热边界。未模拟实际流动或接触热阻，不能用作冷板验收。'],
                headers=['工况序号','A 脉冲峰温 °C','B 脉冲峰温 °C','A 稳态 °C','B 稳态 °C'],
                rows=[[i,c['a']['pulse_c'],c['b']['pulse_c'],c['a']['steady_c'],c['b']['steady_c']]
                      for i,c in enumerate(cases,1)],
                findings=['工况顺序为均布加热、集中加热、仅改变热容、仅改变导热。'])
