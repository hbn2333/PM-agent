"""Material-free periodic geometry previews. No arbitrary mask enters the flow solver."""
import base64

from . import pore_study


def preview(data):
    if type(data) is not dict or data.keys()!=set(pore_study.GEO_KEYS)|{'structure'}:
        raise ValueError('几何预览需要结构、网格、方向、周期和杆径比。')
    kind=data['structure']
    params={k:data[k] for k in pore_study.GEO_KEYS}
    if kind not in ('orthogonal','kelvin') or params['size'] not in pore_study.SIZES:
        raise ValueError('当前支持 Kelvin 与正交杆系的 24、32 或 48 格预览。')
    pore_study.validate(params)
    try:
        import numpy as np
        from . import kelvin
    except ImportError as err:
        raise ValueError('请先按安装指南准备 NumPy。') from err

    n=params['size']
    if kind=='orthogonal':
        # The origin is the cell centre. Three circular struts run to opposite faces.
        r2=(params['ratio']/2)**2
        q=((np.arange(n)+.5)/n-.5)**2
        disk=q[:,None]+q[None,:] <= r2
        mask=disk[:,:,None] | disk[None,:,:] | disk[:,None,:]
    else:
        mask=kelvin.mask(n,params['ratio'])
    result=dict(data,**{k:v for k,v in kelvin.describe(mask,params['axis']).items() if k!='axis'})
    ok=all(result[k] for k in ('connected','periodic_connected','fully_periodic_connected',
                               'solid_connected','solid_winds_all_axes'))
    result.update(eligible=ok,flow_enabled=kind=='kelvin' and ok,
                  reason='' if ok else '孔隙或固体未通过贯通检查，请提高分辨率或修改杆径。',
                  spacing_um=1000*params['pitch_mm']/n,
                  bits=base64.b64encode(np.packbits(mask.ravel(),bitorder='little')).decode('ascii'))
    return result
