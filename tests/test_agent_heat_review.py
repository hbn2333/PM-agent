import unittest

class HeatAuditTests(unittest.TestCase):
    def test_window_shortfall_can_be_repaired_only_by_sufficient_future_surplus(self):
        from agent_core.heat_review import downstream
        periods=[dict(hours=h,supply=max(0,q),demand=max(0,-q)) for h,q in [(2,50),(2,-30),(1,50),(2,-30)]]
        spec=dict(periods=periods,efficiency=.8)
        r=downstream(spec,1,73.35)
        self.assertEqual(r['first_gap'],4)
        self.assertAlmostEqual(r['missing_kwh'],6.65)
        self.assertAlmostEqual(r['rows'][1]['inventory'],13.35)
        periods[2]['supply']=60
        r=downstream(spec,1,73.35)
        self.assertEqual(r['missing_kwh'],0)
        self.assertIsNone(r['first_gap'])
        periods[1]['demand']=40
        self.assertEqual(downstream(spec,1,73.35)['first_gap'],2)

    def setUp(self):
        from agent_core.heat_review import review_heat
        self.review=review_heat
        self.params=dict(area=50,thickness=50,fraction=.4,eps_a=.85,eps_b=.97,k_a=15,k_b=5,density=800,
                         latent=200,utilization=.79,delta=8,hours=2,charge_kw=50,htc=1000,pcm_cp=2000)
        self.window=dict(required_kwh=80,efficiency=.8)
        self.out=dict(ok=True,inputs=self.params,hours=2,usable_kwh=71.89,latent_kwh=91,sensible_kwh=9,
                      input_kwh=100,balance_error=0,refinement_error=0,coarse_usable_kwh=71.89,
                      rows=[[2*t,50,100*t,91*t,9*t,71.89*t] for t in [(i/16)**2 for i in range(17)]])

    def test_can_reject_feasibility_without_rejecting_calculation(self):
        result=self.review(self.params,self.window,self.out)
        self.assertTrue(result['ok'],result)
        self.assertEqual(result['metrics']['upper_kwh'],80)
        self.assertFalse(result['metrics']['conservative_pass'])
        self.assertAlmostEqual(result['metrics']['gap_kwh'],0)
        self.assertTrue(result['metrics']['possible'])
        result=self.review(self.params,self.window|dict(required_kwh=83),self.out)
        self.assertTrue(result['ok'])
        self.assertFalse(result['metrics']['possible'])
        self.assertEqual(result['metrics']['gap_kwh'],3)

    def test_reject_tampering_even_when_solver_says_ok(self):
        for changes in [dict(inputs={}),dict(input_kwh=101),dict(latent_kwh=92),dict(usable_kwh=79),
                        dict(coarse_usable_kwh=60),dict(refinement_error=.1),dict(balance_error=.2),
                        dict(rows=self.out['rows'][1:]),dict(usable_kwh=float('nan'))]:
            self.assertFalse(self.review(self.params,self.window,self.out|changes)['ok'],changes)
        for col,value in enumerate([1.8,60,80,3,85,77]):
            rows=[list(row) for row in self.out['rows']]
            rows[5][col]=value
            self.assertFalse(self.review(self.params,self.window,self.out|dict(rows=rows))['ok'],col)
