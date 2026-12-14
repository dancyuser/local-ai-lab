import sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/"scripts"))
import lifecycle_optimizer as l
from upgrade_graph import build
class LifecycleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base="MR9D-3060-PALIT-NV3";cls.graph=build(cls.base);cls.rates={k:7000 for k in l.CATEGORIES}
    def test_old_routes(self):
        a=l.reprice_path(self.base,self.graph["goals"]["tier3_allow_migration"],self.rates)
        b=l.reprice_path(self.base,self.graph["goals"]["tier3_via_selected_tier2"],self.rates)
        self.assertEqual(b["gross_rub"][1]-a["gross_rub"][1],116199)
        self.assertEqual(b["net_rub"][1]-a["net_rub"][1],34860)
        self.assertEqual(sum(x["hypothetical_net_receipt_rub"] for x in b["resale_lots"]),b["net_resale_rub"])
        self.assertFalse(any(x["acquired_offer_id"]=="AV-164" for x in b["resale_lots"]))
    def test_bundle(self):
        lots=(l.lot("bundle","platform",20000,("board_cpu","ram")),)
        u=("MR9D",(),64,4,1,"NV3")
        v=("MR9D",(),128,4,1,"NV3")
        e={"action":"replace_ram_128","replaced_component_groups":["ram"],"offer_quantities":{"AV-217":1}}
        market={"AV-217":{"price_rub":72000},"AV-286":{"price_rub":69500}}
        remaining,sales=l.transition(lots,u,v,e,{},market,self.rates)
        self.assertEqual(sales,[])
        self.assertIn(l.lot("bundle","platform",20000,("board_cpu",)),remaining)
        w=("SP3",(),128,8,1,"NV3")
        e={"action":"migrate_sp3","replaced_component_groups":["board_cpu","ram","case","cooler"],"offer_quantities":{"AV-286":1}}
        _,sales=l.transition(remaining,v,w,e,{},market,self.rates)
        self.assertEqual({x["acquired_offer_id"]:x["hypothetical_net_receipt_rub"] for x in sales},{"bundle":14000,"AV-217":50400})
    def test_optimization_and_waypoint(self):
        r=l.optimize(self.base,self.rates,graph=self.graph)
        a=r["goals"]["tier3_allow_migration"];b=r["goals"]["tier3_via_any_tier2"]
        self.assertLessEqual(a["net_capital_range_rub"][1],b["net_capital_range_rub"][1])
        self.assertTrue(b["visited_tier2"])
        old=l.reprice_path(self.base,self.graph["goals"]["tier3_via_selected_tier2"],self.rates)
        self.assertLessEqual(b["net_capital_range_rub"][1],old["net_rub"][1])
        self.assertIsNone(a["full_tco_rub"])
        self.assertFalse(a["purchase_ready"])
    def test_zero_and_power(self):
        r=l.optimize(self.base,{k:0 for k in l.CATEGORIES},graph=self.graph,ac_upper=1000)
        self.assertIsNone(r["goals"]["tier3_allow_migration"])
        self.assertEqual(r["goals"]["tier2_allow_migration"]["hypothetical_net_resale_rub"],0)
    def test_delay(self):
        steps=[{"action":"A","known_parts_cost_range_rub":[70,70],"hypothetical_net_receipt_rub":60},{"action":"B","known_parts_cost_range_rub":[60,60],"hypothetical_net_receipt_rub":0}]
        x=l.schedule(30,steps,100,0,1)
        self.assertEqual(x["months_to_target"],1)
        self.assertEqual(l.schedule(30,steps,100,0,0)["months_to_target"],0)
        self.assertEqual(l.schedule(30,steps,100,0,1,0)["status"],"not_affordable_within_horizon")
        self.assertEqual(l.schedule(101,steps,100,100,1)["status"],"initial_purchase_not_affordable")
