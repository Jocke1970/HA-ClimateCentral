import importlib.util
import math
from pathlib import Path
import unittest
P=Path(__file__).resolve().parents[1]/'legacy/custom_components/climatecentral_performance/engine.py'
spec=importlib.util.spec_from_file_location('engine',P); engine=importlib.util.module_from_spec(spec);spec.loader.exec_module(engine)

class Performance(unittest.TestCase):
    def setUp(self):
        self.s=dict(ts=100,mode='heat',fan='low',model='reference',watts=800,inlet=15,outlet=35,room=20,outdoor=0,source_fresh=True,config_ready=True,fault='off',boot=False)
        self.c=dict(heat_supply={'low':0,'high':0},heat_exhaust={'low':100,'high':150},cool_supply={'low':200,'high':350},cool_exhaust={'low':110,'high':160},hose='single_hose',cool_threshold=350,rh={})
    def calc(self,**changes): return engine.calculate(dict(self.s,**changes),self.c)
    def test_reference_heat(self):
        r=self.calc();self.assertAlmostEqual(r['gross_sensible_w'],1273);self.assertAlmostEqual(r['net_sensible_w'],603);self.assertAlmostEqual(r['gross_sensible_ratio'],1273/800);self.assertFalse(r['measured'])
    def test_signed_net(self):
        r=self.calc(outdoor=-30);self.assertLess(r['net_sensible_w'],0)
    def test_measured_requires_both(self):
        self.c['heat_supply']['low']=220
        self.assertIsNone(self.calc(model='measured')['gross_sensible_ratio']);self.c['heat_supply']['high']=340
        self.assertTrue(self.calc(model='measured')['measured'])
    def test_cooling_is_separate(self):
        r=self.calc(mode='cool',inlet=26,outlet=16,room=26,outdoor=32)
        self.assertAlmostEqual(r['gross_sensible_w'],670);self.assertAlmostEqual(r['net_sensible_w'],670-.335*110*6);self.assertIsNone(r['gross_total_ratio']);self.assertTrue(r['measured'])
        self.c['cool_supply']['high']=0
        self.assertEqual(self.calc(mode='cool',inlet=26,outlet=16)['reason'],'awaiting_calibration')
    def test_total_cooling(self):
        self.c['rh']=dict(inlet=65,outlet=90,room=65,outdoor=70)
        r=self.calc(mode='cool',inlet=26,outlet=16,room=26,outdoor=32)
        self.assertGreater(r['gross_total_w'],r['gross_sensible_w']);self.assertGreater(r['latent_w'],0);self.assertLess(r['net_total_w'],r['gross_total_w'])
        self.c['rh']['outdoor']=None
        self.assertIsNone(self.calc(mode='cool',inlet=26,outlet=16)['net_total_w'])
        self.c['rh']['inlet']=10
        self.assertEqual(self.calc(mode='cool',inlet=26,outlet=16)['total_reason'],'inconsistent_humidity')
    def test_dual_hose(self):
        self.c['hose']='dual_hose';self.c['heat_exhaust']={}
        r=self.calc(outdoor=None);self.assertEqual(r['net_sensible_w'],r['gross_sensible_w'])
    def test_blocks_invalid_or_idle(self):
        for change in (dict(boot=True),dict(fault='on'),dict(fault='unknown'),dict(source_fresh=False),dict(defrost='suspected'),dict(watts=8),dict(action='idle'),dict(fan='medium'),dict(inlet=None),dict(outlet=10),dict(mode='dry'),dict(mode='off'),dict(mode='fan_only')):
            with self.subTest(change=change): self.assertIsNone(self.calc(**change)['gross_sensible_ratio'])
    def test_cool_threshold(self):
        self.assertEqual(self.calc(mode='cool',watts=320)['reason'],'inactive')
    def test_missing_exhaust_only_affects_net(self):
        self.c['heat_exhaust']['high']=0
        r=self.calc();self.assertIsNotNone(r['gross_sensible_w']);self.assertIsNone(r['net_sensible_w'])
    def test_physical_bounds(self):
        self.assertIsNone(engine.moist_air(20,101));self.assertIsNone(engine.moist_air(float('nan'),60));self.assertIsNone(engine.flow(float('inf')))
        x,h,d=engine.moist_air(20,50);self.assertAlmostEqual(x,.00726,places=4);self.assertAlmostEqual(h,38.55,places=1);self.assertTrue(1.17<d<1.22)

if __name__=='__main__':unittest.main()
