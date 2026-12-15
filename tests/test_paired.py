from copy import deepcopy
import unittest

from agent_core import paired


P = dict(area=55, thickness=50, fraction=.4, eps_a=.85, eps_b=.97, k_a=15, k_b=5,
         density=800, latent=200, delta=8, utilization=.79, hours=2, charge_kw=50,
         htc=1000, pcm_cp=2000, source='基准')
PAIR = dict(aspect='idea_1', htc='idea_3', ua_w_k=110000)


def campaign(a=79.9, b=78.6):
    def trial(key, x, near):
        return dict(factor=key, observed_kwh=x, discrepancy_kwh=.1,
                    supported=None if near else True, borderline=near,
                    audit=dict(ok=True, metrics=dict(upper_kwh=x)))
    return dict(base=dict(inputs=P.copy()), metric='upper_kwh', tolerance_kwh=.4, selected='idea_1',
                candidates=[dict(factor='idea_3', proposal=dict(factor='htc', value=2000),
                                 inputs=P | dict(htc=2000)),
                            dict(factor='idea_1', proposal=dict(factor='aspect', value=110),
                                 inputs=P | dict(area=110, thickness=25))],
                trials=[trial('idea_3', b, True), trial('idea_1', a, False)])


class PairedTests(unittest.TestCase):
    def test_requires_selected_member_and_equal_film_conductance(self):
        c = campaign()
        self.assertEqual(paired.match(c), PAIR)
        self.assertEqual(paired.match(c | dict(selected='idea_3')), PAIR)
        self.assertIsNone(paired.match(c | dict(selected='idea_2')))
        self.assertIsNone(paired.match(c | dict(candidates=c['candidates'][:1])))
        c['candidates'][0].update(proposal=dict(factor='htc', value=1999), inputs=P | dict(htc=1999))
        self.assertIsNone(paired.match(c))

    def test_rejects_mixed_conditions_or_spoofed_label(self):
        for update in (dict(thickness=25.001), dict(delta=8.1), dict(k_b=6), dict(fraction=.5),
                       dict(hours=3), dict(eps_a=.8), dict(htc=999), dict(charge_kw=51)):
            c = campaign()
            c['candidates'][1]['inputs'].update(update)
            self.assertIsNone(paired.match(c))
        c = campaign()
        c['candidates'][1]['proposal']['value'] = 85
        self.assertIsNone(paired.match(c))

    def test_difference_is_independent_of_individual_decisions_and_order(self):
        c = campaign()
        c['selected'] = None
        before = deepcopy(c)
        result = paired.compare(c, PAIR)
        self.assertEqual(c, before)
        self.assertAlmostEqual(result['gap_kwh'], 1.3)
        self.assertEqual(result['band_kwh'], .8)
        self.assertEqual(result['winner'], 'aspect')
        self.assertIn('临界', result['hint'])
        self.assertEqual(paired.compare(campaign(77, 78), PAIR)['winner'], 'htc')

    def test_unclear_gap_and_large_forecast_error_are_inconclusive(self):
        for a in (77.2, 77.95, 78.4, 78.8):
            self.assertIsNone(paired.compare(campaign(a, 78), PAIR)['winner'])
        c = campaign()
        c['trials'][0]['discrepancy_kwh'] = -.401
        self.assertIsNone(paired.compare(c, PAIR)['winner'])

    def test_rejects_missing_or_unreviewed_values(self):
        for update in (dict(audit=dict(ok=False)), dict(observed_kwh=0), dict(factor='idea_4'),
                       dict(discrepancy_kwh=float('nan'))):
            c = campaign()
            c['trials'][0].update(update)
            self.assertRaises(ValueError, paired.compare, c, PAIR)
