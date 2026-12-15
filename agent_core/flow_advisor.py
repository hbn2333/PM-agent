"""Optional, one-turn brainstorming for an audited cold-plate comparison."""
import json
import re
import sys

import codex_bridge
from scripts import pore_study
from .advisor import _line, _unique_keys


_IDS = ('grid', 'drive', 'phase', 'ordering', 'pump', 'fixture')
_VERDICTS = ('against', 'consistent', 'limited', 'open')
_TESTS = ('blank', 'shift', 'thermal', 'other')
_TEXT = ('claim', 'mechanism', 'falsifier')
_PROMPT = (
    '请针对两组泡沫铜冷板的差异提出 1 至 2 条新的竞争解释，作为供研究者审阅的草案。'
    '仅依据表内数据，不执行工具、改变计划或请求操作。focus 为 selection 时优先区分能改变选型的因素，'
    'mechanism 时优先区分物理机制。arms 是同方向、同周期的理想 Kelvin 骨架。'
    'ratio 为杆径与周期边长之比，pitch_mm 单位为 mm。grids 是各网格下的体素孔隙率、渗透率和步数。'
    'drive_k 为最细网格正向、反向、双倍驱动的渗透率，渗透率单位均为 m²。'
    'plate_kpa、margin_kpa 是假设冷板压降及泵压余量，单位 kPa。porous_pa 为多孔层压降，'
    'pivot 为附加损失影响压差判断的区间，单位 Pa。若有 voxel，仅表示原点平移对孔隙率的影响，'
    '不能据此推断渗透率排序。理想周期模型不能作为实物性能证据。'
    'hypotheses 按 grid 网格、drive 驱动、phase 采样相位、ordering 排序、pump 泵压、fixture 夹具列出已有判断。'
    'against 有反证，consistent 相符，limited 依据有限，open 待检验。避免重复这些问题。'
    '每个新解释要说明可区分它与其他解释的可观测差异、控制条件和明确的证伪标准。'
    '不虚构数值、实测结果或引文，不输出代码、命令、标识或路径。'
    '只返回一个 JSON 对象，唯一字段 proposals 为含 1 至 2 个对象的数组，不附加解释或代码围栏。'
    '每项严格包含 claim（假设）、mechanism（机制）、falsifier（证伪条件）、test（建议的检验类别）。'
    '前三项各用 1 至 160 字的单行简体中文。test 仅限 blank（同工况空白件与两结构同流量扫描）、'
    'shift（同一采样平移后补两结构 64³ 速度场）、thermal（整件热点与压降）、other（另需其他试验）。'
)


def _number(x):
    if type(x) not in (float, int) or not abs(x) <= sys.float_info.max:
        raise ValueError
    return x


def _category(x, options):
    if type(x) is not str or x not in options:
        raise ValueError
    return x


def _flag(x):
    if type(x) is not bool:
        raise ValueError
    return x


def _vector(values, length):
    if not isinstance(values, list) or len(values) != length:
        raise ValueError
    return [_number(x) for x in values]


def _arm(arm):
    cell = {k:arm['cell'][k] for k in ('axis', 'ratio', 'pitch_mm')}
    pore_study.validate(cell)
    if not isinstance(arm['grids'], list) or not 1 <= len(arm['grids']) <= 4:
        raise ValueError
    grids = [{k:_number(g[k]) for k in ('size', 'porosity', 'k_m2', 'steps')} for g in arm['grids']]
    return dict(cell=cell, grids=grids, drive_k=_vector(arm['drive_k'], 3),
                plate_kpa=_number(arm['plate_kpa']), margin_kpa=_number(arm['margin_kpa']),
                porous_pa=_number(arm['porous_pa']))


def _project(raw):
    try:
        arms, pivot, items = raw['arms'], raw['pivot'], raw['hypotheses']
        if (not isinstance(arms, list) or len(arms) != 2 or not isinstance(items, list)
                or len(items) > len(_IDS)):
            raise ValueError
        safe = dict(focus=_category(raw['focus'], ('selection', 'mechanism')),
                    arms=[_arm(a) for a in arms],
                    pivot={k:_number(pivot[k]) for k in ('lower_pa','upper_pa','extra_pa','width_pa')},
                    hypotheses=[dict(id=_category(h['id'], _IDS), verdict=_category(h['verdict'], _VERDICTS))
                                for h in items])
        safe['pivot']['switches'] = _flag(pivot['switches'])
        voxel = raw.get('voxel')
        if voxel is not None:
            safe['voxel'] = dict(size=_number(voxel['size']), phases=_number(voxel['phases']),
                                 min_gap=_number(voxel['min_gap']), max_gap=_number(voxel['max_gap']),
                                 spans=_vector(voxel['spans'], 2), overlap=_flag(voxel['overlap']),
                                 stable=_flag(voxel['stable']))
        return safe
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError('两组冷板的数值或分类摘要不完整，无法提出新假设。') from None


def context(comparison):
    """Project fresh copies of scientific values and fixed labels. Never forward prose or IDs."""
    return _project(comparison)


def _draft(item):
    if not isinstance(item, dict) or item.keys() != {*_TEXT, 'test'} or item['test'] not in _TESTS:
        raise ValueError('每条草案只接受假设、机理、证伪条件和规定的检验类别。')
    fields = {k:_line(item[k], 160) for k in _TEXT}
    if any(not re.search(r'[\u3400-\u9fff]', line) for line in fields.values()):
        raise ValueError('假设、机理和证伪条件须用中文说明。')
    return dict(fields, test=item['test'])


def generate(context, ask=None):
    """Rebuild the allowlist even when a caller supplies a precomputed summary."""
    payload = _project(context)
    if ask is None:
        ask = codex_bridge.ask
    try:
        result = ask(_PROMPT, payload)
    except (RuntimeError, ValueError, OSError):
        raise RuntimeError('Codex 未能生成冷板假设草案。') from None
    text = result.get('text') if isinstance(result, dict) else None
    if not isinstance(text, str) or len(text) > 12288:
        raise ValueError('Codex 假设回复缺失或过长。')
    try:
        data = json.loads(text, object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError):
        raise ValueError('Codex 假设回复须为单个 JSON 对象，字段不能重复。') from None
    if (not isinstance(data, dict) or data.keys() != {'proposals'}
            or not isinstance(data['proposals'], list) or not 1 <= len(data['proposals']) <= 2):
        raise ValueError('请仅提供 1 至 2 条冷板假设草案。')
    ideas = [_draft(item) for item in data['proposals']]
    if len({item['claim'] for item in ideas}) != len(ideas):
        raise ValueError('竞争解释不能重复同一假设。')
    return ideas
