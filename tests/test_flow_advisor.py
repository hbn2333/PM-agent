"""Read-only flow hypothesis generation, using simulated Codex answers only."""
from copy import deepcopy
import json
import unittest
from unittest.mock import Mock, patch

from agent_core import flow_advisor


SECRET = 'PRIVATE 无关文本与本地路径'
IDEA = dict(claim='入口集流会使两种冷板的压降差随流量改变。',
            mechanism='局部惯性损失可能使实测压差偏离线性预测。',
            falsifier='扣除空白件后，两结构的压差之差在误差范围内始终与流量成正比。',
            test='blank')
OTHER = dict(claim='局部流量分配恶化会增大热点温升。',
             mechanism='骨架附近的滞流区可能限制局部换热。',
             falsifier='固定热负荷和流量，两种冷板的最高壁温在测量误差范围内一致。',
             test='thermal')


def comparison():
    def arm(ratio):
        return dict(study=SECRET, base_run=SECRET, fine_run=SECRET, pressure_run=SECRET,
                    cell=dict(axis='y', ratio=ratio, pitch_mm=2, name=SECRET),
                    plate_kpa=3.4, margin_kpa=-.1, porous_pa=400, mask_hashes=[SECRET], seconds=300,
                    grids=[dict(size=n, porosity=.964, k_m2=1e-8, steps=5000, path=SECRET)
                           for n in (24, 32, 48, 64)], drive_k=[1e-8]*3)
    return dict(arms=[arm(.08),arm(.1)], focus='selection', note=SECRET, digest=SECRET,
                hypotheses=[dict(id='grid', verdict='against', label=SECRET, claim=SECRET,
                                 falsifier=SECRET, evidence=SECRET)],
                pivot=dict(lower_pa=6, upper_pa=7, extra_pa=5, width_pa=1, switches=False, path=SECRET))


def reply(*items):
    return {'text': json.dumps({'proposals':items}, ensure_ascii=False), 'thread_id':SECRET}


class FlowAdvisorTests(unittest.TestCase):
    def test_context_is_a_numeric_copy_with_closed_categories(self):
        raw = comparison()
        old = deepcopy(raw)
        safe = flow_advisor.context(raw)
        self.assertEqual(raw, old)
        self.assertEqual(set(safe), {'arms','focus','pivot','hypotheses'})
        self.assertEqual(set(safe['arms'][0]), {'cell','grids','drive_k','plate_kpa','margin_kpa','porous_pa'})
        self.assertEqual(safe['hypotheses'], [dict(id='grid',verdict='against')])
        self.assertIs(safe['pivot']['switches'], False)
        self.assertNotIn('PRIVATE', json.dumps(safe))
        raw['arms'][0]['drive_k'][0] = SECRET
        self.assertEqual(safe['arms'][0]['drive_k'][0], 1e-8)

    def test_voxel_summary_only_and_fresh_one_turn(self):
        raw = comparison()
        raw['focus'] = 'mechanism'
        raw['voxel'] = dict(size=64, phases=8, spans=[.01,.03], min_gap=.012, max_gap=.04,
                            stable=True, overlap=False, rows=[{'path':SECRET}], scope=SECRET)
        raw['hypotheses'] = [dict(id=k, verdict=v, evidence=SECRET) for k,v in zip(
            ('grid','drive','phase','ordering','pump','fixture'),
            ('against','limited','consistent','open','limited','open'))]
        safe = flow_advisor.context(raw)
        self.assertEqual(safe['voxel']['spans'], [.01,.03])
        self.assertNotIn('rows', safe['voxel'])
        with patch('codex_bridge.ask', return_value=reply(IDEA, OTHER)) as ask:
            self.assertEqual(flow_advisor.generate(safe | {'path':SECRET}), [IDEA, OTHER])
        ask.assert_called_once()
        prompt, payload = ask.call_args.args
        self.assertFalse(ask.call_args.kwargs)
        self.assertEqual(payload, safe)
        self.assertNotIn('PRIVATE', str(ask.call_args))
        for word in ('blank', 'shift', 'thermal', 'other', 'proposals', 'falsifier', '机制', 'Pa', 'kPa'):
            self.assertIn(word, prompt)

    def test_invalid_numbers_and_unrecognized_categories_never_reach_the_model(self):
        ask = Mock()
        for path, value in [(('focus',),SECRET), (('arms',),[]), (('arms',0,'cell','axis'),SECRET),
                            (('arms',1,'cell','ratio'),True), (('arms',0,'drive_k'),[1,2,SECRET]),
                            (('arms',0,'drive_k'),[1,2,3,4]), (('arms',0,'grids',0,'steps'),SECRET),
                            (('arms',1,'grids',1,'porosity'),float('nan')),
                            (('arms',1,'plate_kpa'),float('inf')), (('pivot','extra_pa'),10**500),
                            (('pivot','switches'),1), (('hypotheses',0,'id'),SECRET),
                            (('hypotheses',0,'verdict'),SECRET), (('voxel',),{'spans':[1,SECRET]})]:
            raw = comparison()
            dest = raw
            for k in path[:-1]:
                dest = dest[k]
            dest[path[-1]] = value
            with self.subTest(field=path), self.assertRaises(ValueError):
                flow_advisor.generate(raw, ask)
        ask.assert_not_called()

    def test_only_one_or_two_distinct_chinese_drafts_and_fixed_test_codes(self):
        safe = flow_advisor.context(comparison())
        for name in ('blank','shift','thermal','other'):
            item = IDEA | dict(test=name)
            ask = Mock(return_value=reply(item))
            self.assertEqual(flow_advisor.generate(safe, ask), [item])
            ask.assert_called_once()
        for item in [None, {}, IDEA | dict(command='run'), IDEA | dict(test='launch'),
                     IDEA | dict(test=[]), IDEA | dict(mechanism=1), IDEA | dict(claim=' '),
                     IDEA | dict(claim='foo'), IDEA | dict(falsifier='判据\n换行'),
                     IDEA | dict(claim='中文\u202e'), IDEA | dict(claim='文'*161)]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                flow_advisor.generate(safe, Mock(return_value=reply(OTHER,item)))

    def test_no_partial_response_duplicate_keys_or_bridge_error_leaks(self):
        safe = flow_advisor.context(comparison())
        text = reply(IDEA)['text']
        for bad in (None, {}, reply(), reply(IDEA, IDEA), reply(IDEA, OTHER, IDEA),
                    {'text':'```json\n'+text+'\n```'}, {'text':text+text},
                    {'text':text.replace('"claim":','"claim":"重复","claim":')},
                    {'text':'{"metadata":1,'+text[1:]}, {'text':' '*13000+text}):
            with self.assertRaises(ValueError):
                flow_advisor.generate(safe, Mock(return_value=bad))
        for exc in (ValueError, RuntimeError, OSError):
            ask = Mock(side_effect=exc(SECRET))
            with self.assertRaises(RuntimeError) as caught:
                flow_advisor.generate(safe, ask)
            ask.assert_called_once()
            self.assertNotIn(SECRET, str(caught.exception))
