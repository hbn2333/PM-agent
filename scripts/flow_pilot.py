"""Budgeted experimental policy for the pinned Poiseuille reference problem."""
import copy
import json
import math
import re
from pathlib import Path
from uuid import uuid4

if __package__:
    from . import channel_case as channel
else:
    import channel_case as channel


OUTPUT = Path(__file__).resolve().parents[1] / '.runtime' / 'flow-pilot'
DEFAULTS = dict(height=12, mode='original', windows=4, budget=5,
                max_height=48, allow_sync=True, confirm=True)
HEADERS = ['高度', '周期同步', '步数', '密度偏差', '速度误差', '末窗变化', '检查']
TITLES = {'pilot_met':'本例达到设定目标', 'pilot_limited':'已到设定边界',
          'pilot_review':'请人工复核', 'pilot_failed':'未取得可靠输出', 'stopped':'已按要求停止'}


def validate(inputs):
    if not isinstance(inputs,dict) or inputs.keys()-DEFAULTS.keys():
        raise ValueError('仅支持给定的平行板排查参数')
    p = DEFAULTS | inputs
    channel.settings(p['height'], p['mode'], p['windows'])
    if type(p['budget']) is not int or not 1 <= p['budget'] <= 6:
        raise ValueError('单次排查限 1 至 6 个算例')
    if type(p['max_height']) is not int or p['max_height'] not in channel.flow.HEIGHTS or p['max_height'] < p['height']:
        raise ValueError('网格上限须为 12、24 或 48，且不能小于起始高度')
    if not all(type(p[key]) is bool for key in ('allow_sync','confirm')):
        raise ValueError('同步和复核开关需要布尔值')
    return p


def _verified(case, requested):
    cfg = channel.settings(**requested)
    for key in ('height','windows','mode','interval','steps'):
        if case[key] != cfg[key]:
            raise ValueError('求解结果与请求的工况不一致')
    for key in ('error','density_error','drift','first_loss','mass_loss','predicted_loss'):
        if type(case[key]) not in (int,float) or not math.isfinite(case[key]):
            raise ValueError(f'{key} 非有限或缺失')
    if min(case['error'],case['density_error'],case['drift']) < 0:
        raise ValueError('误差不能为负')
    if case.get('ok') is False or case['accepted'] is not channel.flow.accept(case,case['drift']):
        raise ValueError('求解状态或物理判据与监测值不符')
    expected = channel.flow.predicted_loss(cfg) if cfg['mode']=='original' else 0.
    if abs(expected-case['predicted_loss']) > 1e-12:
        raise ValueError('边界预测与工况不一致')
    return expected


def _decide(c, expected, p, verified):
    """Return an action and its evidence. Never choose a trial from residuals alone."""
    h, windows = c['height'], c['windows']
    case = dict(height=h, mode=c['mode'], windows=windows)
    first = c['first_loss']
    if abs(first-expected) > 1e-12:
        return 'review', f'首步损失 {first:.4g} 与预测 {expected:.4g} 不符。请查初值和边界。', None
    if c['mode']=='original':
        return 'sync', (f'首步质量损失 {first:.5%} 符合交界缺失分布的预测。'
                        '保持网格和时长，只在反弹后补同步。'), case | {'mode':'sync'}
    if abs(c['mass_loss']) > 1e-6:
        return 'review', '末步总质量偏差超限。请查全域质量收支和外层周期分布。', None
    if verified and not c['accepted']:
        return 'review', '相邻细网格在相同结束时刻未通过判据。先复核两档差异，不能跳过本档。', None
    if c['drift'] >= 1e-5:
        longer = next((n for n in channel.WINDOWS if n>windows), None)
        if longer is None:
            return 'review', '末窗变化仍未低于 1e-5，已运行到 12 窗。请检查完整速度序列。', None
        return 'extend', f"末窗速度变化 {c['drift']:.3g}。固定网格与边界，将总时长延至 {longer} 窗。", case | {'windows':longer}
    if c['accepted']:
        verified.append(h)
        if not p['confirm'] or len(verified)>=2:
            return 'finish', '当前网格通过三项判据，达到本次要求，停止增加算例。', None
        reason = '本档已达标。按要求在相同无量纲时间复核相邻细网格。'
    else:
        reason = '速度已稳定，局部密度或剖面误差仍超限。保持相似条件，加密一档核对。'
    if h == channel.flow.HEIGHTS[-1]:
        return 'ceiling', '已达适配器上限 H = 48。请另行设计独立网格复核。', None
    return 'refine', reason, case | {'height':2*h}


def _row(case):
    return [case['height'], '补同步' if case['mode']=='sync' else '原顺序', case['steps'],
            f"{case['density_error']:.3g}", f"{case['error']:.4%}", f"{case['drift']:.3g}",
            '通过' if case['accepted'] else '未通过']


def run(inputs, *, output=OUTPUT, solve=None, progress=None, stopped=None, run_id=None):
    p = validate(inputs)
    if run_id is not None and not re.fullmatch('[0-9a-f]{32}',run_id):
        raise ValueError('无效排查编号')
    root = Path(output) / (uuid4().hex if run_id is None else run_id)
    root.mkdir(parents=True,exist_ok=False)
    solve = solve or channel.ChannelRunner(root).run
    stopped = stopped or (lambda:False)
    result = dict(ok=False,run_id=root.name,source_sha256=channel.flow.base.SHA256,
                  cases=[],decisions=[],verified_heights=[],findings=[],inputs=p,proposed=None,
                  table=dict(headers=HEADERS,rows=[]))
    verified = result['verified_heights']
    requested = {k:p[k] for k in ('height','mode','windows')}
    channel.flow.write_json(root/'plan.json', p)

    def finish(status, reason):
        n = len(result['cases'])
        cleared = '、'.join(map(str,verified)) if verified else '无'
        result.update(ok=status!='pilot_failed', status=status, title=TITLES[status],
                      detail=f"已完成 {n}/{p['budget']} 组。通过判据的高度为 {cleared}。{reason}",
                      next='结论限于本平行板基准，不能作为真实泡沫的渗透率或网格独立性证明。')
        if status=='pilot_failed':
            result['next']='检查本次子目录中的配置、编译和求解日志，保留已完成的组。'
        elif result['proposed']:
            new = result['proposed']
            mode = '反弹后补同步' if new['mode']=='sync' else '原边界顺序'
            result['next']=f"待复核的下一组为 H = {new['height']}，{mode}，共 {new['windows']} 窗。未自动执行。"
        result.pop('current',None)
        channel.flow.write_json(root/'summary.json', result)
        latest=root/'latest.tmp'
        channel.flow.write_json(latest,result)
        latest.replace(root.parent/'summary.json')
        return result

    for i in range(p['budget']):
        if stopped():
            return finish('stopped','未启动下一组。')
        result['current']=requested
        if progress:
            progress(copy.deepcopy(result))
        try:
            c=solve(requested['height'],requested['mode'],requested['windows'])
            expected=_verified(c,requested)
            json.dumps(c,allow_nan=False)
        except (OSError,ArithmeticError,ValueError,RuntimeError,KeyError,TypeError) as exc:
            return finish('pilot_failed',str(exc)[:600])
        result['cases'].append(c)
        result['table']['rows'].append(_row(c))
        action,reason,proposed=_decide(c,expected,p,verified)
        result['findings'].append(f'第 {i+1} 组　'+reason)
        result['decisions'].append(dict(trial=i+1,action=action,reason=reason,proposal=proposed))
        result['proposed']=proposed
        channel.flow.write_json(root/'decisions.json',result['decisions'])
        if stopped():
            return finish('stopped','本组已保存，不再新增计算。')
        if action=='finish':
            return finish('pilot_met','已结束本例排查。')
        if action=='review':
            return finish('pilot_review',reason)
        if action=='ceiling':
            return finish('pilot_limited',reason)
        if action=='sync' and not p['allow_sync']:
            return finish('pilot_limited','本次未允许试验补同步。')
        if proposed['height']>p['max_height']:
            return finish('pilot_limited','下一档超出网格上限。')
        if i+1==p['budget']:
            return finish('pilot_limited','已用完算例预算。')
        requested=proposed


if __name__=='__main__':
    report=run({})
    print(report['title'],report['detail'])
    raise SystemExit(int(not report['ok']))
