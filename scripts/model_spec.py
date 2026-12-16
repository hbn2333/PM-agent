"""Data-only contract for COMSOL construction. All distances in mm, physics in SI."""
import math

PHYSICS=('heat','diffusion','electric','darcy','duct')
KINDS=('box','ball','cylinder')
CONDITIONS=('value','flux','exchange')
OPERATIONS=('add','subtract')
FIELDS=('dimension','physics','coefficient','source','advection','mesh_mm','cores','shapes','boundaries','regions')
GEOMETRY=('op','kind','x','y','z','dx','dy','dz','r')
BOUNDARY=('kind','value','transfer','box')
REGION=('coefficient','source','box')
LIMITS={'shapes':32,'boundaries':48,'regions':24}


def example(physics='heat',dimension=2):
    depth=10 if dimension==3 else 0
    return dict(dimension=dimension,physics=physics,coefficient=1.,source=1. if physics=='duct' else 0.,
                advection=[0,0,0],mesh_mm=2.,cores=0,
                shapes=[dict(op='add',kind='box',x=0,y=0,z=0,dx=40,dy=20,dz=depth,r=0)],
                boundaries=([dict(kind='value',value=0,transfer=0,box=[0,40,0,20,0,0])]
                            if physics=='duct' else
                            [dict(kind='value',value=1,transfer=0,box=[0,0,0,20,0,depth]),
                             dict(kind='value',value=0,transfer=0,box=[40,40,0,20,0,depth])]),
                regions=[])


def _object(value,fields,name):
    if type(value) is not dict or value.keys()!=set(fields):
        raise ValueError(f'{name}字段不完整或包含未知字段，仅接受 {", ".join(fields)}。')


def _number(value,name,positive=False):
    if (type(value) not in (int,float) or abs(value)>1e30 or not math.isfinite(value)
            or (positive and value<=0)):
        raise ValueError(name+('须为有限正数。' if positive else '须为有限数值。'))


def _material(item):
    _number(item['coefficient'],'输运系数',True)
    _number(item['source'],'源项')


def _box(g,dim):
    box=[]
    for axis in 'xyz'[:dim]:
        base=g[axis]
        if g['kind']=='box' or axis=='z' and g['kind']=='cylinder':
            box.extend([base,base+g['d'+axis]])
        else:
            box.extend([base-g['r'],base+g['r']])
    return box if dim==3 else box+[0,0]


def bounds(p):
    parts=[_box(g,p['dimension']) for g in p['shapes'] if g['op']=='add']
    return [(max if i%2 else min)(values) for i,values in enumerate(zip(*parts))]


def _shape(g,dim):
    _object(g,GEOMETRY,'几何体')
    if g['op'] not in OPERATIONS or g['kind'] not in KINDS or (dim==2 and g['kind']=='cylinder'):
        raise ValueError('请用 add 或 subtract 组合 box、ball 或三维 cylinder。')
    axes='xyz'[:dim]
    used={'box':['d'+a for a in axes],'ball':['r'],'cylinder':['r','dz']}[g['kind']]
    for k in GEOMETRY[2:]:
        _number(g[k],k)
        if abs(g[k])>1e9 or k in used and g[k]<1e-6:
            raise ValueError('几何尺寸需在 10⁻⁶ 至 10⁹ mm 内，坐标绝对值不能超过 10⁹ mm。')
        if k not in axes and k not in used and g[k]!=0:
            raise ValueError(f"{g['kind']} 未使用的几何字段 {k} 须为 0。")


def _selection(box,dim,extent,domain):
    if type(box) is not list or len(box)!=6:
        raise ValueError('选区须为 [xmin,xmax,ymin,ymax,zmin,zmax]，单位 mm。')
    for n in box:
        _number(n,'选区坐标')
    if dim==2 and box[4:]!=[0,0]:
        raise ValueError('二维选区最后两项须为 0。')
    flat=0
    for i in range(0,dim*2,2):
        lo,hi=box[i:i+2]
        if hi<lo or hi<extent[i]-1e-9 or lo>extent[i+1]+1e-9:
            raise ValueError('选区上下界倒置或超出建模范围。')
        flat+=int(lo==hi)
    if flat>int(not domain):
        raise ValueError('材料选区需要覆盖整个域，边界选区至少需要覆盖完整的边或面。')


def validate(inputs):
    _object(inputs,FIELDS,'模型')
    p=inputs
    dim=p['dimension']
    if type(dim) is not int or dim not in (2,3) or p['physics'] not in PHYSICS:
        raise ValueError('请指定二维或三维及已接入的物理场。')
    if p['physics']=='duct' and dim!=2:
        raise ValueError('充分发展速度仅在二维管道横截面求解。')
    if type(p['cores']) is not int or not 0<=p['cores']<=2**31-1:
        raise ValueError('核数须为非负整数，0 表示自动。')
    _number(p['mesh_mm'],'最大网格尺寸',True)
    if p['mesh_mm']<1e-9 or p['mesh_mm']>1e9:
        raise ValueError('请检查最大单元尺寸的毫米单位。')
    _material(p)
    adv=p['advection']
    if type(adv) is not list or len(adv)!=3:
        raise ValueError('平流项须为三分量向量。')
    for a in adv:
        _number(a,'平流项')
    if (dim==2 and adv[2]!=0) or (p['physics'] not in ('heat','diffusion') and any(adv)):
        raise ValueError('平流项只适用于热量或组分输运，二维时 z 分量须为 0。')
    for key,limit in LIMITS.items():
        if type(p[key]) is not list or len(p[key])>limit:
            raise ValueError(f'{key} 须为数组，最多 {limit} 项。')
    if not p['shapes']:
        raise ValueError('请从一个实体开始建模。')
    solids=[]
    for g in p['shapes']:
        _shape(g,dim)
        box=_box(g,dim)
        if g['op']=='add':
            solids.append(box)
        elif not any(all(box[i]<s[i+1] and box[i+1]>s[i] for i in range(0,2*dim,2)) for s in solids):
            raise ValueError('差集几何体需要和前面的实体有重叠部分。')
    extent=bounds(p)
    for key,fields in [('regions',REGION),('boundaries',BOUNDARY)]:
        seen=set()
        for item in p[key]:
            _object(item,fields,key)
            box=item['box']
            _selection(box,dim,extent,key=='regions')
            if tuple(box) in seen:
                raise ValueError('相同选区存在重复定义。')
            seen.add(tuple(box))
            if key=='regions':
                _material(item)
            else:
                kind=item['kind']
                if kind not in CONDITIONS:
                    raise ValueError('未知边界类型。')
                _number(item['value'],'边界值')
                _number(item['transfer'],'交换系数',kind=='exchange')
                if kind!='exchange' and item['transfer']!=0:
                    raise ValueError('非交换边界的 transfer 须为 0。')
    if not any(b['kind'] in ('value','exchange') for b in p['boundaries']):
        raise ValueError('稳态模型至少要有一处定值或交换边界，纯通量条件缺少唯一解。')
    return p


def render(p,code):
    """Only finite numeric literals and positional enum indexes cross into Java."""
    validate(p)
    def si(box):
        return [v/1000 for v in box]
    def row(values):
        return ','.join(str(float(n)) for n in values)
    def matrix(rows):
        return ','.join('{'+row(v)+'}' for v in rows)
    replacements={
        'PARAMS':row([p['dimension'],PHYSICS.index(p['physics']),p['coefficient'],p['source'],
                      *p['advection'],p['mesh_mm']/1000,*si(bounds(p))]),
        'GEOMETRY':matrix([OPERATIONS.index(g['op']),KINDS.index(g['kind']),
                          *si(g[k] for k in GEOMETRY[2:])] for g in p['shapes']),
        'BOUNDARIES':matrix([CONDITIONS.index(b['kind']),b['value'],b['transfer'],*si(b['box'])]
                            for b in p['boundaries']),
        'REGIONS':matrix([r['coefficient'],r['source'],*si(r['box'])] for r in p['regions']),
    }
    for key,value in replacements.items():
        marker='/*PM_'+key+'*/'
        if code.count(marker)!=1:
            raise ValueError('COMSOL 建模程序中缺少必要的参数位置。')
        code=code.replace(marker,value)
    return code
