"""Independent research topics, input contracts and evidence-based study plans.

This module only performs algebraic checks. A method is a recommendation, never
permission to run a solver or to reuse a benchmark as project evidence.
"""
from copy import deepcopy
from fractions import Fraction
import math
import re

# Public units for a numeric plugin's fromDesign links. Never parse display labels.
UNITS = {
    'capacity_kwh':'kWh','charge_h':'h','discharge_h':'h','charge_kw':'kW','discharge_kw':'kW',
    'available_kwh':'kWh','available_charge_kw':'kW','available_discharge_kw':'kW',
    'load_kw':'kW','inlet_c':'°C','max_temp_c':'°C','flow_l_min':'L/min','limit_kpa':'kPa','area_cm2':'cm²',
    'resistance_k_w':'K/W','measured_kpa':'kPa','pitch_mm':'mm','ratio':'1','size':'1',
    'length_mm':'mm','velocity_m_s':'m/s','k_m2':'m²','viscosity_mpa_s':'mPa·s','density_kg_m3':'kg/m³',
    'tolerance_pct':'%','delta_k':'K','flux_w_m2':'W/m²','delta_mol_m3':'mol/m³',
    'flux_mol_m2_s':'mol/(m²·s)','onset_c':'°C','end_c':'°C','latent_kj_kg':'kJ/kg',
    'mass_kg':'kg','temperature_c':'°C','axial':'W/(m·K)','transverse':'W/(m·K)','angle':'°',
    'min_conductivity':'W/(m·K)', 'htc_w_m2k':'W/(m²·K)',
}

def _number(key, label, minimum=1e-30, maximum=1e30, *, source=False, **attrs):
    if source:
        attrs['requiresSource'] = True
    return dict(key=key, label=label, type='number', unit=UNITS[key], min=minimum, max=maximum, **attrs)


def _select(key, label, options, default):
    return dict(key=key, label=label, type='select', options=options, default=default)


def _text(key, label):
    return dict(key=key, label=label, type='text')


def _confirm(key, label):
    return _select(key, label, {'unknown':'待核对', 'yes':'是', 'no':'否'}, 'unknown')


def _topic(key, layer, title, level, summary, output, scope, *fields, **extra):
    return dict(id=key, layer=layer, title=title, level=level, summary=summary,
                output=output, scope=scope, fields=list(fields), **extra)


_MATERIAL = _text('material', '材料名称与相态')
_FLUID = _text('fluid', '流体与温度')
_FLOW_RATE = _number('flow_l_min', '目标流量 (L/min)')
_AREA = _number('area_cm2', '垂直流向的总截面积 (cm²)')
_SPEED = _number('velocity_m_s', '表观流速 (m/s)')
_LENGTH = _number('length_mm', '沿输运方向的厚度 (mm)')
_LIMIT = _number('limit_kpa', '本体压降上限 (kPa)', 0)
_DROP = _number('measured_kpa', '实测本体压降 (kPa)', 0, source=True)
_UNIT_DROP = _DROP | dict(label='实测整件压降 (kPa)')
_UNIT_LIMIT = _LIMIT | dict(label='整件压降上限 (kPa)')
_MATCH = _confirm('measured_match', '整件记录与目标工况、安装条件一致？')
_VISCOSITY = _number('viscosity_mpa_s', '动力黏度 (mPa·s)', source=True)
_ROUND_TUBE = dict(key='path_model', value='round')
_K = _number('k_m2', '已有渗透率 K (m²)', source=True)
_DARCY = _confirm('darcy', 'K 适用于该样品和流向，目标流速在线性达西区？')
_DELTA = _number('delta_k', '温差绝对值 (K)')
_FLUX = _number('flux_w_m2', '热流密度绝对值 (W/m²)', source=True)
_STRUCTURE = _select('structure', '孔结构', {'kelvin':'周期 Kelvin 骨架', 'other':'其他代表性结构'}, 'kelvin')
_AXIS = _select('axis', '考察方向', {'x':'X 向', 'y':'Y 向', 'z':'Z 向'}, 'x')
_KELVIN = dict(key='structure', value='kelvin')
_CELL = (
    _number('pitch_mm', '周期边长 (mm，1、2 或 3)', 1, 3, allowed=[1,2,3]),
    _number('ratio', '杆径比 (0.06、0.08 或 0.10)', .06, .10, allowed=[.06,.08,.10]),
)
_KELVIN_CELL = [f | dict(when=_KELVIN) for f in _CELL]
_GOALS = {
    'permeability': dict(summary='比较孔结构沿指定方向的渗透率。',
                         output='渗透率 K (m²)、驱动线性与网格敏感性',
                         scope='周期 Kelvin 骨架可做三档网格对照。模型 K 仅代表理想几何。'),
    'resistance': dict(summary='给定表观流速，估算多孔层的压降。',
                       output='目标流速下的达西压降与适用条件',
                       scope='需要同向 K 和线性区确认。尚未接入通用非线性阻力曲线求解。'),
    'validation': dict(summary='用通道流参考解核对流动模型。',
                       output='速度剖面误差、质量收支与网格影响',
                       scope='可运行固定通道基准。自定义边界和误差要求仅记录在研究中。'),
}
_RESISTANCE = dict(key='goal', value='resistance')
_VALIDATION = dict(key='goal', value='validation')
_STORAGE_FIELDS = (
    _number('capacity_kwh', '所需可用容量 (kWh)', 0),
    _number('charge_h', '充满时限 (h)'), _number('discharge_h', '放完时限 (h)'),
    _number('charge_kw', '目标充热功率 (kW)', 0),
    _select('charge_basis', '充热功率依据', {'required':'指定功率下限', 'plan':'储热站调度计划峰值'}, 'required'),
    _number('discharge_kw', '目标放热功率 (kW)', 0),
    _number('available_kwh', '实测可用容量 (kWh)', 0, source=True),
    _number('available_charge_kw', '实测持续充热功率 (kW)', 0, source=True),
    _number('available_discharge_kw', '实测持续放热功率 (kW)', 0, source=True), _MATCH,
)
_POROUS_FIELDS = (
    _K, _VISCOSITY, _DARCY,
    _select('structure', '已有孔结构', {'unknown':'暂缺', **_STRUCTURE['options']}, 'unknown'), *_KELVIN_CELL,
)


_TOPICS = [
    _topic('storage', 'system', '储热站', 'ready',
           '从逐时供需倒推可用容量和充放热功率。', '容量、峰值功率和缺口时段',
           '核算库存、效率与功率上限，必要时将目标传给部件。'),
    _topic('cooling', 'system', '冷却回路', 'ready',
           '给定热负荷与流量，核对温限和泵压。', '允许的热阻、部件压降和整件选型',
           '按给定流量点核算回路，可引用同工况整件数据。'),
    _topic('general-heat', 'component', '一般传热设计', 'ready',
           '由热负荷和允许温升确定部件的总热阻上限。', '允许热阻、估算温度与温限余量',
           '适用于稳态散热，参考温度可取环境温度或流体入口温度。实测热阻须对应同一测点和参考温度。',
           _number('load_kw', '热负荷 (kW)'), _number('inlet_c', '参考温度 (°C)', -273.15),
           _number('max_temp_c', '目标测点温度上限 (°C)', -273.15),
           _number('flow_l_min', '参考工况流量 (L/min，适用时填写)'),
           _number('resistance_k_w', '实测测点至参考端热阻 (K/W)', 0, source=True), _MATCH,
           _confirm('loop_reference','测点是原回路热点且参考端是入口？') | dict(linkedOnly=True),
           _select('thermal_model','传热模型（可选）',
                   {'unknown':'未指定','surface':'均温表面，给定相对于参考端的总传热系数'},'unknown'),
           _number('area_cm2','有效换热面积 (cm²)',when=dict(key='thermal_model',value='surface')),
           _number('htc_w_m2k','同工况总传热系数 U (W/(m²·K))',source=True,
                   when=dict(key='thermal_model',value='surface'))),
    _topic('general-flow', 'component', '一般流动设计', 'ready',
           '在目标流量下，核对部件压降和所需水力功率。', '压降余量、水力功率与截面平均流速',
           '按单一稳态工况评估，水力功率不含泵效率损失。仅在单根等径光滑直圆管内的牛顿流体已充分发展、可视为不可压缩且可忽略局部损失时，选择直圆管模型。截面积取管内流通面积。',
           _FLUID, _FLOW_RATE, _UNIT_LIMIT, _AREA, _UNIT_DROP, _MATCH,
           _select('path_model', '流道模型（可选）',
                   {'unknown':'不指定','round':'单根直圆管，符合上述假设'}, 'unknown'),
           _number('length_mm', '直管段长度 (mm)', when=_ROUND_TUBE),
           _VISCOSITY | dict(when=_ROUND_TUBE),
           _number('density_kg_m3', '流体密度 (kg/m³)', source=True, when=_ROUND_TUBE)),
    _topic('general-storage', 'component', '一般储热设计', 'ready',
           '根据可用容量和充放热时限，确定储热部件的功率要求。', '可用容量、充热和放热功率下限',
           '适用于不同储热介质。按无损能量平衡初筛，核对同工况实测容量及持续功率。', *_STORAGE_FIELDS),
    _topic('foam-heat', 'component', '泡沫材料传热设计', 'limited',
           '检查指定工况下的热点温度和部件压降。', '热阻上限、估算热点温度和压降余量',
           '用整件热阻和压降初筛，材料参数不能直接代替整件数据。',
           _MATERIAL, _number('load_kw', '热负荷 (kW)'), _number('inlet_c', '入口温度 (°C)', -273.15),
           _number('max_temp_c', '热点温度上限 (°C)', -273.15),
           _FLOW_RATE, _UNIT_LIMIT,
           _number('resistance_k_w', '实测热点至入口热阻 (K/W)', 0, source=True), _UNIT_DROP, _MATCH),
    _topic('foam-flow', 'component', '泡沫材料流动设计', 'limited',
           '评估流体通过泡沫材料时的压降，确定是否需要研究孔结构。', '表观流速、压降余量和渗透率证据缺口',
           '用流量和含骨架的总截面积换算表观流速，或直接给定表观流速。优先采用同工况实测压降，线性区可用达西估算。',
           _MATERIAL, _FLUID, _FLOW_RATE, _AREA, _number('velocity_m_s', '表观流速 (m/s，已给流量和面积时留空)'),
           _LENGTH, _LIMIT, _AXIS, _DROP,
           _confirm('measured_match', '实测对应同一泡沫部件、流体、流向和流动工况？'), *_POROUS_FIELDS,
           _confirm('ideal_darcy', '同意假设理想 Kelvin 结构和线性达西区，用模型 K 回代估算压降？')
           | dict(when=_KELVIN)),
    _topic('foam-storage', 'component', '泡沫材料储热设计', 'limited',
           '给定容量和时间，核对储热部件的充放热能力。', '可用容量和双向热功率下限',
           '按负荷侧可用热量估算最低平均功率，核对整件数据。未模拟瞬态充放热。',
           _MATERIAL, *_STORAGE_FIELDS),
    _topic('geometry', 'component', '泡沫结构生成', 'limited',
           '为流动和传热研究定义可复用的孔结构。', '体素预览、孔隙率和连通性',
           '可预览和导出周期 Kelvin 骨架或正交杆系。其他结构尚不支持导入。',
           _select('structure', '孔结构', {'kelvin':'周期 Kelvin 骨架', 'orthogonal':'正交杆系',
                   'other':'其他代表性结构'}, 'kelvin'), _AXIS, *_CELL,
           _number('size', '每轴网格数 (24、32 或 48)', 24, 48, allowed=[24,32,48], default=32)),
    _topic('pressure', 'component', '多孔滤芯压降', 'ready',
           '目标表观流速下，滤芯本体压降能否满足上限？', '本体压降、限值余量和证据来源',
           '先查同工况实测值，再用适用的 K 做达西估算。仅有结构时提出流动研究建议。',
           _FLUID, _LENGTH, _SPEED, _LIMIT, _AXIS, _DROP,
           _confirm('measured_match', '实测对应同一滤芯、流体、流向和流速？'),
           *_POROUS_FIELDS, entry='example'),
    _topic('flow', 'meso', 'LBM 流动研究', 'limited',
           '研究孔结构的渗透率、流动阻力或模型误差。', '渗透率、压降或通道流误差',
           '按研究目标选择周期骨架对照、达西估算或通道基准。',
           _select('goal', '研究目标', {'permeability':'渗透率','resistance':'流动阻力','validation':'模型验证'},
                   'permeability'),
           *[f | dict(when=dict(key='goal', value='permeability')) for f in (_STRUCTURE, _AXIS)], *_KELVIN_CELL,
           *[f | dict(when=_RESISTANCE) for f in (_FLUID, _LENGTH, _SPEED, _VISCOSITY, _K, _DARCY)],
           _text('reference', '参考解与边界条件') | dict(when=_VALIDATION),
           _number('tolerance_pct', '允许速度误差 (%)', 0, 100, when=_VALIDATION), goals=_GOALS),
    _topic('heat', 'meso', 'LBM 传热研究', 'benchmark',
           '给定温差，考察多孔介质热流和等效导热系数。', '热流收支与等效导热系数',
           '可运行固定导热基准，或由稳态一维热流反算等效导热系数。', _MATERIAL, _LENGTH, _DELTA, _FLUX),
    _topic('convection', 'meso', 'LBM 对流研究', 'benchmark',
           '考察壁面与流体间的换热。', '换热系数、质量与能量收支',
           '可运行固定对流基准，或按同位置壁面热流和壁面至流体温差估算换热系数。',
           _FLUID, _SPEED, _DELTA, _FLUX),
    _topic('mass', 'meso', 'LBM 传质研究', 'benchmark',
           '考察组分通量和有效扩散系数。', '有效扩散系数、组分收支和浓度界限',
           '可运行固定传质基准，或由稳态一维纯扩散数据反算有效扩散系数。',
           _text('species', '组分与介质'), _LENGTH, _number('delta_mol_m3', '浓度差绝对值 (mol/m³)'),
           _number('flux_mol_m2_s', '扩散通量绝对值 (mol/(m²·s))', source=True)),
    _topic('phase', 'meso', 'LBM 相变研究', 'planned',
           '跟踪相变界面与潜热输运。', '完全相变潜热、液相率与焓收支检查计划',
           '可估算完全相变潜热。LBM 相变求解器尚未接入。', _MATERIAL,
           _number('onset_c', '相变区间下限 (°C)', -273.15), _number('end_c', '相变区间上限 (°C)', -273.15),
           _number('latent_kj_kg', '比潜热 (kJ/kg)', source=True), _number('mass_kg', '相变材料质量 (kg)')),
    _topic('material', 'micro', '材料物性', 'limited',
           '按已知材料主轴物性求温度梯度方向的导热率。', '方向投影和适用条件',
           '只适用于横观各向同性材料，需要明确相态、温度和坐标系。',
           _MATERIAL, _number('temperature_c', '适用温度 (°C)', -273.15),
           _number('axial', '轴向导热率 (W/(m·K))', source=True),
           _number('transverse', '横向导热率 (W/(m·K))', source=True),
           _number('angle', '主轴与温度梯度夹角 (°)', 0, 180),
           _number('min_conductivity', '方向导热率下限 (W/(m·K)，选填)', 0)),
    _topic('interface', 'micro', '界面性质', 'limited',
           '由界面两侧温差和热流估算接触热阻。', '单位面积接触热阻与适用条件',
           '需要相同接触状态下的界面温差和法向热流。未接入通用参数辨识。',
           _text('pair', '接触材料对'), _text('contact', '温度、载荷与接触状态'), _DELTA, _FLUX),
    _topic('custom', 'component', '自定义研究问题', 'limited',
           '记录待判断的问题和已有证据。', '目标量、判据与资料缺口',
           '先梳理目标和证据。需要计算时，可另建相应物理场研究。',
           _text('target', '目标量与单位'), _text('known', '已知条件与证据'), _text('criteria', '通过或停止判据')),
]


def catalog():
    """Return detached data so forms cannot modify the validation contract."""
    return deepcopy(_TOPICS)


def _valid_text(value):
    return isinstance(value, str) and len(value) <= 500 and value.strip()


def _validate(spec, source):
    if (not isinstance(spec, dict) or spec.get('kind') != 'research'
            or spec.keys() - {'kind','topic','question','inputs','origin'}
            or not isinstance(spec.get('inputs'), dict)):
        raise ValueError('请核对研究主题和输入字段。')
    if not _valid_text(spec.get('question')):
        raise ValueError('请填写研究问题，最多 500 字。')
    if not isinstance(source, str) or len(source) > 500:
        raise ValueError('数据来源最多 500 字。')
    if 'origin' in spec:
        ref = spec['origin']
        if (not isinstance(ref, dict) or ref.keys() != {'id','revision'}
                or not isinstance(ref['id'], str) or not re.fullmatch('[0-9a-f]{32}', ref['id'])
                or type(ref['revision']) is not int or not 1 <= ref['revision'] < 2**63):
            raise ValueError('请核对上游项目编号与版本。')
    topic = next((t for t in _TOPICS if t['id'] == spec.get('topic')), None)
    if not topic or topic['layer'] == 'system':
        raise ValueError('未知研究主题，系统分析请使用对应的工况表。')
    data = spec['inputs']
    fields = {f['key']:f for f in topic['fields']}
    if data.keys() - fields.keys():
        raise ValueError('研究条件与主题不匹配。')
    for key, value in data.items():
        field = fields[key]
        if field['type'] == 'number':
            valid = (type(value) in (int, float) and field['min'] <= value <= field['max']
                     and ('allowed' not in field or value in field['allowed']))
        elif field['type'] == 'select':
            valid = isinstance(value, str) and value in field['options']
        else:
            valid = _valid_text(value)
        if not valid:
            raise ValueError(f"请核对{field['label']}的取值和单位。")
        if field.get('requiresSource') and not source.strip():
            raise ValueError(f"请注明{field['label']}的数据来源和适用工况。")
    if 'onset_c' in data and 'end_c' in data and data['onset_c'] > data['end_c']:
        raise ValueError('相变区间下限不能高于上限。')
    return topic, data


def _fmt(value):
    return f'{float(value):.8g}'


def _q(value):
    # Keep decimal boundaries exact for inclusive pressure and power limits.
    return Fraction(str(value))


def _method(key, label, reason):
    return dict(id=key, label=label, reason=reason)


_EDIT = _method('edit', '补充条件', '在本研究中补齐缺少的数据和适用条件。')
_MATERIALS = _method('materials', '查阅渗透率', '核对样品、方向、流体、温度和适用流速范围。')
_PREVIEW = _method('geometry-preview', '预览周期骨架', '先核对体素孔隙率与固液两相贯通情况。')


def _result(decision, summary, action, strategy, *methods, status='insufficient', metrics=None, **details):
    return dict(decision=decision, summary=summary, next=action, strategy=strategy,
                methods=deepcopy(list(methods)), status=status,
                requirements=[dict(name=n, value=v) for n,v in (metrics or {}).items()], **details)


def _estimate(quantity, value, unit, operator=None, threshold=None):
    """Compare the model value before formatting. Only explicit targets have a verdict."""
    meets = None
    if threshold is not None:
        meets = value <= threshold if operator == '<=' else value >= threshold
    return dict(evidence='estimate', quantity=quantity, value=float(value), unit=unit,
                operator=operator if threshold is not None else None,
                threshold=float(threshold) if threshold is not None else None, meets=meets)


def _darcy(d):
    if d.get('darcy') != 'yes' or not {'k_m2','viscosity_mpa_s','length_mm','velocity_m_s'} <= d.keys():
        return None
    # mPa·s × mm × m/s ÷ m², then Pa → kPa.
    return (_q(d['viscosity_mpa_s']) * _q(d['length_mm']) * _q(d['velocity_m_s'])
            / _q(d['k_m2']) / 10**9)


def _speed(d):
    # Q [L/min] / A [cm²] → m/s. Use the full face, including the solid fraction.
    return _q(d['flow_l_min']) / (6 * _q(d['area_cm2']))


def _general_flow(d):
    strategy = '按同一流量点核对部件压降。水力功率等于压降乘体积流量，未计入泵与电机损失。'
    if not {'flow_l_min','limit_kpa'} <= d.keys():
        return _result('missing', '尚不能确定流动设计目标。', '补齐目标流量和允许压降。', strategy, _EDIT)
    flow, limit = _q(d['flow_l_min']), _q(d['limit_kpa'])
    metrics = {'目标流量':f'{_fmt(flow)} L/min', '压降上限':f'{_fmt(limit)} kPa',
               '水力功率上限':f'{_fmt(flow*limit/60)} W'}
    if 'area_cm2' in d:
        metrics['平均流速'] = f'{_fmt(_speed(d))} m/s'
    if d.get('measured_match') != 'yes' or 'measured_kpa' not in d:
        return _result('targets', f"目标流量下，部件允许的水力功率损耗为 {metrics['水力功率上限']} 以内。",
                       '补测或核对相同流体、温度和流量下的部件压降。', strategy, _EDIT, metrics=metrics)
    drop = _q(d['measured_kpa'])
    metrics['压降余量'] = f'{_fmt(limit-drop)} kPa'
    metrics['水力功率损耗'] = f'{_fmt(flow*drop/60)} W'
    ok = drop <= limit
    return _result('measured', f"实测压降 {_fmt(drop)} kPa，{'满足' if ok else '超过'} {_fmt(limit)} kPa 上限。",
                   '保留该工况的测试依据。' if ok else '检查局部阻力和流通截面，调整结构后复测。',
                   strategy, status='feasible' if ok else 'infeasible', metrics=metrics)


def _pressure(d, *, foam=False):
    body = '泡沫材料' if foam else '滤芯'
    strategy = f'仅核对{body}本体。先查同工况实测值，缺少时再检查同向渗透率与达西适用性。'
    if foam and {'flow_l_min','area_cm2'} <= d.keys():
        speed = _speed(d)
        if 'velocity_m_s' in d and _fmt(d['velocity_m_s']) != _fmt(speed):
            raise ValueError('表观流速与流量除以总截面积的结果不一致。请核对单位，或清空表观流速。')
        d = dict(d, velocity_m_s=speed)
        strategy += '表观流速按体积流量除以含骨架的总截面积计算。'
    if foam:
        required = {'fluid':'流体与温度', 'limit_kpa':'压降上限'}
        if 'flow_l_min' not in d:
            required['velocity_m_s'] = '表观流速或目标流量'
    else:
        required = {'fluid':'流体与温度', 'length_mm':'厚度', 'velocity_m_s':'表观流速', 'limit_kpa':'压降上限'}
    measured = d.get('measured_match') == 'yes' and 'measured_kpa' in d
    drop = _q(d['measured_kpa']) if measured else _darcy(d)
    missing = [k for k in required if k not in d]
    if missing and (missing != ['limit_kpa'] or measured or drop is None):
        fields = '、'.join(required[k] for k in missing)
        return _result('missing', f'尚不能核对{body}压降。', f'补充{fields}。', strategy, _EDIT)
    limit = _q(d['limit_kpa']) if 'limit_kpa' in d else None
    metrics = {'本体压降上限':f'{_fmt(limit)} kPa'} if limit is not None else {}
    if 'flow_l_min' in d:
        metrics['目标流量'] = f"{_fmt(d['flow_l_min'])} L/min"
    if 'velocity_m_s' in d:
        metrics['表观流速'] = f"{_fmt(d['velocity_m_s'])} m/s"
    if 'measured_kpa' in d and not measured:
        strategy += '实测记录与目标工况未确认匹配，本次未采用该记录。'
    if drop is not None:
        label = '同工况实测' if measured else '达西估算'
        metrics[label + '压降'] = f'{_fmt(drop)} kPa'
        details = dict(pressure_kpa=float(drop))
        if not measured:
            strategy += '按 Δp = μLu/K 换算为 kPa，假定均匀、稳态、线性渗流。'
            details['assessment'] = _estimate('pressure_drop', drop, 'kPa', '<=', limit)
            if limit is None:
                return _result('darcy', f'达西估算压降 {_fmt(drop)} kPa，未指定压降上限。',
                               '补充压降上限，并核对同工况整件压降。', strategy, _EDIT, metrics=metrics, **details)
            action = '仅作模型初筛。整件验收需补测目标流速下的本体压降。'
        else:
            action = '保留测试记录与误差范围，本轮停止。' if drop <= limit else f'调整{body}或流速后，在新工况复测。'
        ok = drop <= limit
        metrics['压降余量'] = f'{_fmt(limit-drop)} kPa'
        return _result('measured' if measured else 'darcy',
                       f"{label}压降 {_fmt(drop)} kPa，{'满足' if ok else '超过'} {_fmt(limit)} kPa 上限。",
                       action, strategy, status='feasible' if ok else 'infeasible', metrics=metrics, **details)
    if d.get('darcy') == 'no':
        return _result('missing', '现有 K 或线性达西假设不适用。',
                       '补测目标工况压降或取得覆盖目标流速的阻力曲线。', strategy, _EDIT, metrics=metrics)
    if foam and not {'length_mm','velocity_m_s'} <= d.keys():
        return _result('missing', '缺少匹配的实测压降，达西估算条件尚未齐全。',
                       '可补测整件压降。采用达西估算时，需给出厚度和表观流速，或由流量与总截面积换算流速。',
                       strategy, _EDIT, metrics=metrics)
    if 'k_m2' in d:
        return _result('missing', '已有 K，达西估算的依据尚不完整。',
                       '核对样品和方向、目标流速的线性区及流体动力黏度。', strategy, _EDIT, metrics=metrics)
    if d.get('structure') in ('kelvin','other'):
        return _result('structure', '已有孔结构，缺少匹配的本体压降或渗透率。',
                       '优先补测。研究结构影响时可关联 LBM 流动研究，先确认代表性、贯通与边界。',
                       strategy, _MATERIALS, _EDIT, metrics=metrics)
    return _result('missing', '没有可直接采用的同工况压降。',
                   '先查整件测试记录，再查同向 K 及适用流速范围。', strategy, _MATERIALS, _EDIT, metrics=metrics)


def _geometry(d, flow=False):
    strategy = '先检查孔隙和骨架贯通性，再比较不同分辨率下的孔隙率。'
    orthogonal = d.get('structure') == 'orthogonal' and not flow
    if d.get('structure') != 'kelvin' and not orthogonal:
        return _result('geometry', '当前结构尚不支持本地预览。',
                       '确认结构代表性与方向。其他几何请提供外部连通性和网格记录。', strategy, _EDIT)
    if not {'axis','pitch_mm','ratio'} <= d.keys():
        return _result('missing', '周期单元定义尚不完整。', '补齐方向、周期边长和杆径比。', strategy, _EDIT)
    metrics = {'周期边长':f"{_fmt(d['pitch_mm'])} mm", '杆径比':_fmt(d['ratio']), '方向':d['axis'].upper()}
    if flow:
        return _result('permeability', '已具备周期骨架对照条件，尚无模型渗透率。',
                       '核对质量收支、K 稳定性、正反与双倍驱动线性和网格变化。', strategy,
                       _PREVIEW, _method('copper-flow','LBM 周期骨架流动', '审批后对照 24³、32³、48³ 三档网格。'),
                       metrics=metrics)
    if orthogonal:
        return _result('preview', '正交杆系参数已记录，尚待检查贯通性。',
                       '可预览并导出几何。当前流动求解器仅支持周期 Kelvin 骨架。', strategy, _PREVIEW,
                       metrics=metrics)
    return _result('preview', '周期骨架参数已记录，尚待检查贯通性。',
                   '预览几何并保留网格版本，再按目标选择输运研究。', strategy, _PREVIEW, metrics=metrics)


def _flow(d):
    goal = d.get('goal')
    if goal == 'permeability':
        return _geometry(d, True)
    if goal == 'validation':
        metrics = {}
        if 'reference' in d:
            metrics['参考解与边界条件'] = d['reference']
        if 'tolerance_pct' in d:
            metrics['允许速度误差'] = f"{_fmt(d['tolerance_pct'])} %"
        return _result('benchmark', '固定通道流基准可用于核对求解程序。',
                       '检查速度剖面误差与质量收支，再按目标误差判断是否需要网格对照。',
                       '核对参考解、驱动和周期边界，固定基准不能替代自定义几何计算。',
                       _method('flow', '通道流基准', '对照解析速度剖面和质量收支。'), metrics=metrics)
    if goal == 'resistance':
        drop = _darcy(d)
        strategy = '单点估算 Δp = μLu/K，超出线性区必须另查阻力曲线。'
        if d.get('darcy') == 'no':
            return _result('missing', '现有 K 或线性达西假设不适用。',
                           '实测目标流速下的压降，或查找覆盖该流速的阻力曲线。', strategy, _EDIT)
        if drop is None:
            methods = [_EDIT] if 'k_m2' in d else [_MATERIALS, _EDIT]
            return _result('missing', '缺少适用的压降数据。',
                           '确认同向 K 和线性区，补齐黏度、流速与厚度，或补测压降。', strategy, *methods)
        return _result('darcy', f'达西估算压降 {_fmt(drop)} kPa。', '复核目标流速附近实测值。',
                       strategy, status='feasible', metrics={'估算压降':f'{_fmt(drop)} kPa'},
                       assessment=_estimate('pressure_drop', drop, 'kPa'))
    return _result('missing', '尚未确定流动目标。', '选择渗透率、阻力或模型验证。',
                   '按目标量选择几何、边界和审查方法。', _EDIT)


def _storage(d):
    planned = d.get('charge_basis') == 'plan'
    strategy = '功率下限取指定的硬下限与可用容量除以时限两者中的较大值。时限按理想无损换算。'
    if planned:
        strategy += '调度计划的充热峰值仅供参考，需按整件实测能力和系统效率回放原始供需。'
    if 'capacity_kwh' not in d:
        return _result('missing', '缺少目标容量。', '给出负荷侧所需可用容量。', strategy, _EDIT)
    capacity = _q(d['capacity_kwh'])
    targets = {'available_kwh':('可用容量下限', capacity, 'kWh')}
    for stem, name in [('charge','充热'), ('discharge','放热')]:
        power, hours = d.get(stem+'_kw'), d.get(stem+'_h')
        if planned and stem == 'charge':
            power = None
        if power is not None or hours is not None:
            value = max(_q(power or 0), capacity/_q(hours) if hours else 0)
            targets['available_'+stem+'_kw'] = (name+'功率下限', value, 'kW')
    metrics = {label:f'{_fmt(v)} {unit}' for label,v,unit in targets.values()}
    if planned and 'charge_kw' in d:
        metrics['计划充热峰值'] = f"{_fmt(d['charge_kw'])} kW"
    if d.get('measured_match') == 'yes':
        idle = [name for key, name in [('available_charge_kw','充热'), ('available_discharge_kw','放热')]
                if d.get(key) == 0]
        if capacity > 0 and idle:
            return _result('measured', '实测持续' + '、'.join(idle) + '功率为 0 kW，无法完成正容量充放热。',
                           '核实双向持续功率或更换储热部件。', strategy, status='infeasible', metrics=metrics)
        failed = [label for key,(label,goal,unit) in targets.items() if key in d and _q(d[key]) < goal]
        if failed:
            return _result('measured', '实测未满足' + '、'.join(failed) + '。',
                           '调整部件尺寸、功率或时限。', strategy, status='infeasible', metrics=metrics)
        if planned and {'available_kwh', 'available_charge_kw', 'available_discharge_kw'} <= d.keys():
            return _result('targets', '已有整件容量和双向持续功率，仍需核对系统时序。',
                           '按整件实测能力重新调度，回放储热站的原始供需。', strategy, metrics=metrics)
        if targets.keys() <= d.keys() and len(targets) == 3:
            return _result('measured', '整件可用容量和双向持续功率满足给定下限。',
                           '核对热损失与实际运行时序。', strategy, status='feasible', metrics=metrics)
    return _result('targets', '已按可用容量和给定时限整理储热目标。',
                   '补齐充放热功率或时限，核对同工况整件容量与持续功率。', strategy, _EDIT, metrics=metrics)


def _general_heat(d):
    strategy = '稳态温升等于热负荷乘总热阻。仅核对指定测点相对参考端的温升。'
    if not {'load_kw','inlet_c','max_temp_c'} <= d.keys():
        return _result('missing', '尚不能确定热阻上限。', '补齐热负荷、参考温度和测点温限。', strategy, _EDIT)
    ref, maximum, watts = _q(d['inlet_c']), _q(d['max_temp_c']), 1000*_q(d['load_kw'])
    if maximum < ref:
        return _result('boundary', '参考温度已高于测点温限。', '复核散热边界或降低参考端温度。',
                       strategy, status='infeasible')
    metrics = {'允许温升':f'{_fmt(maximum-ref)} K', '热阻上限':f'{_fmt((maximum-ref)/watts)} K/W'}
    if d.get('measured_match') != 'yes' or 'resistance_k_w' not in d:
        return _result('targets', f"所需总热阻不超过 {metrics['热阻上限']}。",
                       '补充同工况下测点到参考端的实测热阻，并核对适用性。', strategy, _EDIT, metrics=metrics)
    temp = ref + watts*_q(d['resistance_k_w'])
    metrics['估算温度'] = f'{_fmt(temp)} °C'
    metrics['温限余量'] = f'{_fmt(maximum-temp)} K'
    ok = temp <= maximum
    return _result('measured', f"测点温度估算为 {_fmt(temp)} °C，{'满足' if ok else '超过'}温限。",
                   '保留该工况的测试依据。' if ok else '降低热阻或调整散热边界后复测。',
                   strategy, status='feasible' if ok else 'infeasible', metrics=metrics)


def _heat_design(d):
    strategy = '热阻上限取热点允许温升除以热负荷。整件热阻与压降必须对应相同流量、热源与安装状态。'
    if not {'load_kw','inlet_c','max_temp_c'} <= d.keys():
        return _result('missing', '尚不能确定热阻上限。', '补齐热负荷、入口温度和热点温限。',
                       strategy, _EDIT, gaps=['conditions'])
    inlet, maximum, watts = _q(d['inlet_c']), _q(d['max_temp_c']), 1000*_q(d['load_kw'])
    metrics = {'热阻上限':f'{_fmt((maximum-inlet)/watts)} K/W'}
    if maximum < inlet:
        return _result('boundary', '入口温度已高于热点温限。', '检查入口温度与散热边界。',
                       strategy, status='infeasible', metrics=metrics, gaps=['boundary'])
    conditions = []
    if 'limit_kpa' in d:
        metrics['压降上限'] = f"{_fmt(d['limit_kpa'])} kPa"
    else:
        conditions.append('压降上限')
    if 'flow_l_min' not in d:
        conditions.append('目标流量')
    if d.get('measured_match') != 'yes' and {'resistance_k_w', 'measured_kpa'} & d.keys():
        conditions.append('整件记录与目标工况是否一致')

    observations, failed, gaps = {}, [], []
    hot = drop = None
    if 'flow_l_min' in d and d.get('measured_match') == 'yes':
        if 'resistance_k_w' in d:
            hot = inlet + watts*_q(d['resistance_k_w'])
            observations['hot_c'] = float(hot)
            metrics['估算热点'] = f'{_fmt(hot)} °C'
        if 'measured_kpa' in d:
            drop = _q(d['measured_kpa'])
            observations['pressure_kpa'] = float(drop)
            metrics['实测整件压降'] = f'{_fmt(drop)} kPa'
            if 'limit_kpa' in d:
                metrics['压降余量'] = f"{_fmt(_q(d['limit_kpa'])-drop)} kPa"

    if hot is None or hot > maximum:
        gaps.append('thermal')
        if hot is not None:
            failed.append('热点温度')
    if drop is None or ('limit_kpa' in d and drop > _q(d['limit_kpa'])):
        gaps.append('hydraulic')
        if drop is not None:
            failed.append('整件压降')
    if failed:
        return _result('measured', '、'.join(failed) + '超限。', '按超限项调整结构并重新核对工况。',
                       strategy, status='infeasible', metrics=metrics, gaps=gaps, **observations)
    if conditions:
        return _result('targets', f"所需整件热阻不超过 {metrics['热阻上限']}。",
                       '请核对' + '、'.join(conditions) + '。', strategy, _EDIT,
                       metrics=metrics, gaps=['conditions'], **observations)
    if not gaps:
        return _result('measured', f'估算热点 {_fmt(hot)} °C，整件压降 {_fmt(drop)} kPa，均满足要求。',
                       '保留整件工况和测量误差，本轮停止。', strategy, status='feasible',
                       metrics=metrics, gaps=[], **observations)
    names = {'thermal':'热点至入口的整件热阻', 'hydraulic':'整件压降'}
    if hot is not None:
        summary = f"估算热点 {metrics['估算热点']}，未超过温限。"
    elif drop is not None:
        summary = f"实测整件压降 {metrics['实测整件压降']}，未超过压降上限。"
    else:
        summary = f"所需整件热阻不超过 {metrics['热阻上限']}。"
    return _result('targets', summary,
                   '补测同工况下的' + '、'.join(names[g] for g in gaps) + '。', strategy, _EDIT,
                   metrics=metrics, gaps=gaps, **observations)


def _material(d):
    strategy = '按横观各向同性假设投影材料主轴导热率，结果仅代表指定温度梯度方向。'
    minimum = d.get('min_conductivity')
    metrics = {} if minimum is None else {'方向导热率下限':f'{minimum} W/(m·K)'}
    if not {'axial','transverse','angle'} <= d.keys():
        return _result('missing', '方向投影所需参数不完整。', '核对轴向与横向导热率及主轴夹角。',
                       strategy, _EDIT, metrics=metrics)
    angle = min(d['angle'], 180 - d['angle'])
    # Use exact sin² weights at common angles and preserve the smaller term
    # near either principal direction. The two weights always sum to one.
    exact = {0:0, 30:.25, 45:.5, 60:.75, 90:1}
    if angle in exact:
        weight = _q(exact[angle])
    elif angle < 45:
        weight = _q(math.sin(math.radians(angle))**2)
    else:
        weight = 1 - _q(math.cos(math.radians(angle))**2)
    k = _q(d['axial'])*(1-weight) + _q(d['transverse'])*weight
    assessment = _estimate('conductivity', k, 'W/(m·K)', '>=', _q(minimum) if minimum is not None else None)
    metrics['方向导热率'] = f'{_fmt(k)} W/(m·K)'
    summary = f"材料方向导热率投影估算为 {metrics['方向导热率']}。"
    action = '记录温度、相态和主轴方向。多孔介质等效值还需考虑孔结构。'
    if minimum is None:
        action = '如需判断是否达标，请填写方向导热率下限。' + action
    else:
        verdict = '达到' if assessment['meets'] else '低于'
        summary += f"投影值{verdict}给定下限 {metrics['方向导热率下限']}。"
    return _result('projection', summary, action, strategy,
                   _method('axis-projection','核对方向投影','复查主轴与温度梯度夹角。'),
                   status='infeasible' if assessment['meets'] is False else 'feasible',
                   metrics=metrics, assessment=assessment)


_FIELDS = {
    'heat': ('lbm', '导热', 'effective_conductivity', '检查热流收支、温度稳定性和网格敏感性。',
             '按稳态一维导热估算等效导热系数', 'W/(m·K)', ('flux_w_m2','length_mm','delta_k'),
             lambda flux, length, delta: flux*length/1000/delta),
    'convection': ('convection', '对流', 'heat_transfer_coefficient', '分别检查质量、能量和换热量的稳定性。',
                   '按壁面热流和壁面至流体温差估算换热系数', 'W/(m²·K)', ('flux_w_m2','delta_k'),
                   lambda flux, delta: flux/delta),
    'mass': ('mass', '传质', 'effective_diffusivity', '逐组分检查收支、浓度界限和网格敏感性。',
             '按一维稳态纯扩散估算有效扩散系数', 'm²/s', ('flux_mol_m2_s','length_mm','delta_mol_m3'),
             lambda flux, length, delta: flux*length/1000/delta),
    'phase': (None, '相变', 'latent_heat', '瞬态检查焓收支、液相率界限和界面随时间步的变化。',
              '忽略显热，估算完全相变潜热', 'kJ', ('latent_kj_kg','mass_kg'), lambda latent, mass: latent*mass),
    'interface': (None, '界面', 'contact_resistance', '核对接触状态、测温位置和法向热流，扣除两侧体热阻。',
                  '按稳态温跃估算单位面积接触热阻', 'm²·K/W', ('flux_w_m2','delta_k'),
                  lambda flux, delta: delta/flux),
}


def _transport(topic, d):
    tool, name, quantity, audit, label, unit, keys, calculate = _FIELDS[topic['id']]
    methods = []
    if tool:
        methods.append(_method(tool, name+'基准', '仅验证固定算例，不能代替本项目数据。'))
    if topic['layer'] == 'meso':
        methods.append(_method('monitor', name+'数值审查', audit))
    if set(keys) <= d.keys():
        value = calculate(*(d[k] for k in keys))
        return _result('estimate', f'{label} {_fmt(value)} {unit}。尚未求解空间分布。',
                       audit, topic['scope'], *methods, metrics={'条件估算':f'{_fmt(value)} {unit}'},
                       assessment=_estimate(quantity, value, unit))
    missing = [f['label'] for f in topic['fields'] if f['key'] in keys and f['key'] not in d]
    return _result('benchmark' if tool else 'missing', topic['scope'],
                   '估算还需' + '、'.join(missing) + '。', audit, *methods, _EDIT)


def evaluate(spec, source=''):
    """Build a JSON-ready plan without opening a project, plugin or solver."""
    topic, d = _validate(spec, source)
    key = topic['id']
    planners = {'general-heat':_general_heat, 'general-flow':_general_flow, 'general-storage':_storage,
                'foam-flow':lambda data: _pressure(data, foam=True),
                'flow':_flow, 'geometry':_geometry, 'pressure':_pressure, 'foam-heat':_heat_design,
                'foam-storage':_storage, 'material':_material}
    if key in planners:
        result = planners[key](d)
    elif key in _FIELDS:
        result = _transport(topic, d)
    else:
        metrics = {f['label']:d[f['key']] for f in topic['fields'] if f['key'] in d}
        result = _result('custom', '研究问题已记录，尚无可自动执行的判断规则。',
                         '核对目标量、证据与停止判据，再按物理场选择研究。', topic['scope'], _EDIT,
                         metrics=metrics)
    result['title'] = topic['title']
    result['components'] = [topic['title']]
    if not result['requirements']:
        output = _GOALS[d['goal']]['output'] if key == 'flow' and 'goal' in d else topic['output']
        result['requirements'].append(dict(name='目标', value=output))
    estimate = result.get('assessment', {}).get('evidence') == 'estimate'
    result['steps'] = [
        dict(name='研究问题', state='ok', detail=spec['question'].strip()),
        dict(name='判据与适用范围', state='ok', detail=result['strategy']),
        dict(name='模型估算' if estimate else '现有证据',
             state='ok' if result['status']=='feasible' else 'warn', detail=result['summary']),
        dict(name='下一步', state='warn' if estimate or result['status']=='insufficient' else 'ok',
             detail=result['next']),
    ]
    return result
