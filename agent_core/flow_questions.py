"""Bounded, falsifiable questions for two checked single-phase Darcy estimates."""
from . import flow_advisor
from .pressure import _hydraulics, _q


def _pivot(arms, spec, h):
    # Use the audit's exact SI arithmetic. A sum of two displayed layer losses
    # can shift a zero margin across the lower (open) endpoint.
    _, available, costs = _hydraulics(spec, h)
    extra = _q(h['extra']) * 1000
    head = available + extra
    lo, hi = sorted(head - sum(costs.values()) / _q(a['grids'][-1]['k_m2']) for a in arms)
    return dict(lower_pa=float(lo), upper_pa=float(hi), extra_pa=float(extra),
                width_pa=float(max(0, hi - max(0, lo))), switches=lo < extra <= hi)


def _hypotheses(arms, pivot, voxel):
    a, b = arms
    def item(key, label, claim, falsifier, verdict, evidence):
        return dict(id=key, label=label, claim=claim, falsifier=falsifier,
                    verdict=verdict, evidence=evidence)

    same = [f"{g['size']}³" for g, x, y in zip(a['grids'], a['mask_hashes'], b['mask_hashes']) if x == y]
    alias = f"{'、'.join(same)} 的两份掩膜完全相同，无法区分杆径。" if same else ''
    gaps = [x['k_m2'] / y['k_m2'] - 1 for x,y in zip(a['grids'][-2:], b['grids'][-2:])]
    grid = item('grid','网格加密会改变排序','从 48³ 加密至 64³ 会使渗透率排序反转或出现并列。',
                '两档渗透率差均非零且同号。','against' if gaps[0]*gaps[1] > 0 else 'consistent',
                f'{alias}48³、64³ 上 A 相对 B 的渗透率差分别为 {gaps[0]:+.2%}、{gaps[1]:+.2%}。'
                '仅检验两档顺序，不能证明网格无关。')
    da, db = a['drive_k'], b['drive_k']
    separate = min(da) > max(db) or min(db) > max(da)
    drive = item('drive','驱动变化足以混淆排序','64³ 上改变驱动可能使渗透率差消失或反号。',
                 '两组渗透率的最小至最大值区间互不相交。','against' if separate else 'limited',
                 f'A 为 {min(da):.6g} 至 {max(da):.6g} m²，B 为 {min(db):.6g} 至 {max(db):.6g} m²。'
                 '这是数值驱动对照，不能外推至实际流速。')
    phase = item('phase','采样位置能掩盖孔隙率差','两组在八个体素采样原点上的孔隙率范围重叠。',
                 '两组孔隙率包络严格分离。','open','现有流动只覆盖一个采样原点。')
    if voxel:
        phase.update(verdict='consistent' if voxel['overlap'] else 'against',
                     evidence=f"同偏移下 A − B 为 {100*voxel['min_gap']:.3f} 至 {100*voxel['max_gap']:.3f} 个百分点。"
                     + ('两组包络重叠。' if voxel['overlap'] else '两组包络分离。'))
    ordering = item('ordering','采样位置能改变渗透率排序','两组使用相同的新采样原点时，渗透率差可能反号或消失。',
                    '在预先选定的偏移下，三种驱动的范围仍分离且排序与零偏移一致，可排除此偏移的影响。','open',
                    '孔隙率不包含连通通道的全部信息。尚无偏移后的速度场。')
    pump = item('pump','换杆径改变泵压判断','当前共同附加损失下，两组只有一组泵压达标。',
                '两组余量同时非负或同时为负。','consistent' if pivot['switches'] else 'against',
                f"估算余量 A {a['margin_kpa']:+.6g} kPa，B {b['margin_kpa']:+.6g} kPa。"
                '仅针对当前流量和假设附加损失，不含热约束。')
    fixture = item('fixture','两组共用相同附加损失','同一夹具下，实物整板压降差能完全由理想多孔层压降差解释。',
                   '同流量实测差与预测差的偏差超过预先规定的合成不确定度。','open',
                   '尚无空白流道和两块实物板的配对测量。入口、旁通和实际孔形均可能造成偏差。')
    return [grid,drive,phase,ordering,pump,fixture]


def _offset(arms, v):
    if (v.get('origin_verified') is not True or v['size'] != 64 or v['phases'] != 8
            or len(v['rows']) != 8 or v['ratios'] != [a['cell']['ratio'] for a in arms]
            or v['axis'] != arms[0]['cell']['axis'] or v['pitch_mm'] != arms[0]['cell']['pitch_mm']
            or any(v['rows'][0]['offset'])
            or v['rows'][0]['porosity'] != [a['grids'][-1]['porosity'] for a in arms]):
        raise ValueError('几何对照与复核过的零偏移原始几何不匹配。')
    # Pick a challenging origin without seeing any flow response.
    return min(v['rows'][1:], key=lambda row: (
        row['porosity'][0]-row['porosity'][1], row['offset']))['offset']


def _rank(arms, facts, pivot, focus, voxel):
    """Ordinal value of information. Do not convert bench work to fictitious CPU seconds."""
    verdict = {h['id']:h['verdict'] for h in facts}
    conflict = any(verdict[k] != 'against' for k in ('grid','drive'))
    offset = _offset(arms, voxel) if voxel else None
    times = [a.get('seconds') for a in arms]
    cost = '6 次新驱动' + (f'，上次合计 {sum(times):.0f} s，仅供参考' if all(times) else '，耗时未知')
    candidates = []

    def offer(key, label, kind, targets, discriminator, cost, reason, relevance, effort, **extra):
        # A smaller effort rank breaks ties only between tests with comparable information.
        open_ids = [k for k in targets if verdict[k] in ('open','limited')]
        candidates.append(dict(id=key,label=label,kind=kind,targets=targets,cost=cost,
                               discriminator=discriminator,reason=reason,unresolved=open_ids,
                               relevance=relevance,effort=effort,**extra))

    if conflict:
        offer('review','先核查数值分歧','archive',['grid','drive'],
              '对齐掩膜、驱动方向和收敛历史，查明排序变化的来源。','复查现有记录',
              '网格排序不稳定或驱动包络重叠，暂停基于排序的推断。',4,0)
    if not voxel:
        offer('voxel','八组采样原点对照','local',['phase'],
              '逐轴取 0 或半个体素，比较孔隙率包络。预选同偏移下 A − B 最小的非零偏移，平局按 XYZ 字典序。',
              '16 份几何，0 次求解','可直接检验采样假设，同时为流动对照选点。',3,0)
    mechanism = focus == 'mechanism'
    switch = pivot['switches']
    offer('blank','空白流道与两块板配对测压','experiment',['fixture','pump'],
          '分离共同损失，核对额定流量下的实测压降差与估算差。','3 种配置 × 3 档流量，另需重复测量',
          ('当前两组泵压判断相同，优先核对共同损失和模型偏差。' if not switch else '单独测压无法判断热约束。')
          if not mechanism else '能校验实物压降，无法隔离离散误差。',
          3 if not mechanism and not switch else 1,1)
    offer('shift','改变采样原点后复算渗透率','solver',['ordering'],
          '同偏移下比较两套 64³ 三驱动渗透率与原排序。',cost,
          ('直接检验离散采样对输运的影响。' if mechanism else '新增速度场不能替代实物压降。')
          + ('孔隙率包络已重叠，尤其需要检查。' if voxel and voxel['overlap'] else ''),
          3 if mechanism and voxel else 2 if voxel and voxel['overlap'] else 1,1,offset=offset)
    offer('thermal','整板压降与热点联合验证','experiment',['fixture','pump'],
          '在设计负载下同时核查泵压和最高温度。','2 块实物板，需水力与热稳态测量',
          '两组恰好跨过泵压门槛，需核对热约束。' if switch else '联合台架工作量较大，先查明水力差异。',
          3 if switch and not mechanism else 1,2)

    candidates.sort(key=lambda t:(-t['relevance'],-len(t['unresolved']),t['effort']))
    for i,t in enumerate(candidates):
        t['state'] = 'deferred' if i else 'recommended'
    past = [dict(id='archive',label='复核历史流动与压降',kind='archive',targets=['grid','drive','pump'],
                 discriminator='检查掩膜、网格、三驱动包络及泵压分界。',cost='复用 6 份记录，0 次求解',
                 reason='现有档案可以直接检验三项判断。',state='done')]
    if voxel:
        past.append(dict(id='voxel',label='八组采样原点对照',kind='local',targets=['phase'],
                         discriminator='逐轴取 0 或半个体素，比较孔隙率包络。',cost='16 份几何，0 次求解',
                         reason='按最小同偏移孔隙率差选择非零偏移，平局按 XYZ 字典序。',state='done'))
    return past+candidates, candidates[0]


def _protocol(test, arms, spec, h):
    a,b = arms
    flow = spec['flow']
    gap = b['porous_pa'] - a['porous_pa']
    title = '下一步方案 · '+test['label']
    if test['id']=='blank':
        return dict(title=title,
            controls=f"同一夹具、流体、测压口和入口温度 {h['temperature']:g} °C。空白流道及 A、B 板分别在 "
                     f'{flow/2:g}、{flow*.75:g}、{flow:g} L/min 下交替重复，保持几何与接口可比。',
            observable=f'记录稳态整板压降、空白压降及重复性。在 {flow:g} L/min 比较 B − A 与预测 {gap:+.5g} Pa。',
            decision='测前确定差压合成不确定度。偏差超出不确定度则否定联合假设，分别检查附加损失和材料模型。'
                     '否则若无法分辨预测差，保留未决。吻合也不能单独证明损失相同。')
    if test['id']=='shift':
        return dict(title=title,
            controls=f"两组 64³ 同移 XYZ {test['offset']} 个体素。保持周期、流向、驱动、边界和收敛条件不变。",
            observable='各做正向、反向、双倍驱动，复核速度场、守恒与收敛，再比较两组渗透率包络。',
            decision='同向且分离仅排除此偏移下的反转。反向且分离则否定排序稳定。重叠或未收敛均未决。此方案尚未接入求解器。')
    if test['id']=='thermal':
        return dict(title=title,
            controls=f"两板同接口、同热源，入口 {spec['inlet']:g} °C，负载 {spec['load']:g} kW，流量 {flow:g} L/min。",
            observable='记录两块板的稳态压降、泵压余量、热点温度和不确定度。',
            decision=f"余量非负且热点不超过 {spec['max_temp']:g} °C 才通过。测量范围跨过阈值则保留未决。")
    if test['id']=='voxel':
        return dict(title=title, controls=test['discriminator'],
                    observable='在 64³ 上记录两组孔隙率及沿流向最窄开孔截面比例，先核对零偏移掩膜。',
                    decision='孔隙率范围严格分离可排除这八个原点下的几何混淆。无论是否重叠，均保留渗透率问题。')
    return dict(title=title, controls=test['discriminator'],
                observable='检查 48³ 至 64³ 的渗透率差及三驱动包络。',
                decision='若排序反转、并列或三驱动包络重叠，暂停据此选型。')


def analyze(pair, spec, hydraulics, focus='selection', voxel=None):
    if focus not in ('selection','mechanism'):
        raise ValueError('请选择实物选型或输运机制。')
    arms = pair['arms']
    pivot = _pivot(arms,spec,hydraulics)
    facts = _hypotheses(arms,pivot,voxel)
    tests, selected = _rank(arms,facts,pivot,focus,voxel)
    ratios = [a['cell']['ratio'] for a in arms]
    question = f"杆径比从 {ratios[0]:.2f} 增至 {ratios[1]:.2f}，" + (
        f"会改变 {spec['flow']:g} L/min 下的泵压判断吗？" if focus=='selection'
        else '渗透率排序能否经受网格、驱动与采样原点的变化？')
    c = dict(pair,question=question,focus=focus,pivot=pivot,hypotheses=facts,
             tests=tests,selected=selected['id'],protocol=_protocol(selected,arms,spec,hydraulics))
    if voxel:
        c['voxel'] = voxel
    c['context'] = flow_advisor.context(c)
    return c
