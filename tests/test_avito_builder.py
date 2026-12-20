from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import avito_builder as b

NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)


def sample():
    items = dict(board="X99-F8", cpu="e5-2680v4", ram="rdimm-64-2666",
                 gpu="3090-24", psu="RM1000x", cooler="NH-U14S", case="Define 7", ssd="kc3000-1")
    return [dict(id=k, category=k, target=v, tier="strict", price=12000, condition="working",
                 last_seen=NOW.isoformat(), detail_at=NOW.isoformat(), rating=4.7,
                 url="https://www.avito.ru/x", region="spb", status="в выдаче") for k,v in items.items()]


class BuilderTests(unittest.TestCase):
    def test_extra_sku(self):
        from avito_price_audit import compare
        record = dict(sample()[4], title="Corsair RM850x", query="psu-850", target="psu-850",
                      matched=False, pending=False, last_price=9000,
                      offer_type=dict(source="detail", kind="product"),
                      offer_facts=dict(condition="working", composition="product"))
        resolved = b.identify_extra(record)
        self.assertEqual(resolved["target"], "Corsair RM850x")
        self.assertFalse(b.identify_extra(dict(record, title="850 W"))["matched"])
        fresh = compare([resolved], NOW.isoformat(), extra_patterns=b.EXTRA_PATTERNS)
        self.assertEqual(fresh["groups"][0]["sources"][0]["decision"], "candidate")
        resolved["price_changed_at"] = "2026-12-20T00:01:00+00:00"
        stale = compare([resolved], NOW.isoformat(), extra_patterns=b.EXTRA_PATTERNS)
        self.assertEqual(stale["groups"][0]["sources"][0]["decision"], "stale_detail")

    def test_exact_cover(self):
        rows = sample()
        report = b.build_report(rows, NOW)
        self.assertEqual(report["tier1"][0]["total_rub"], 96000)
        self.assertFalse(report["tier2"])
        rows.extend([dict(rows[2], id="memory"), dict(rows[3], id="second")])
        goal = b.build_report(rows, NOW)["tier2"][0]
        self.assertEqual(goal["ram_gb"], 128)
        self.assertEqual(len(set(p["id"] for p in goal["purchases"])), 10)

    def test_kit(self):
        rows = sample()
        kit = dict(rows[0], id="lot", tier="lot", lot=dict(lot_price=12000, price_basis="lot",
                   price_issue="resolved", parts=[dict(name="Плата", model="X99-F8"),
                   dict(name="Процессор", model="E5-2680 v4")]))
        self.assertEqual(b.build_report(rows+[kit], NOW)["tier1"][0]["total_rub"], 84000)
        kit["lot"]["price_issue"] = "quantity"
        self.assertEqual(b.build_report(rows+[kit], NOW)["tier1"][0]["total_rub"], 96000)

    def test_exclusions(self):
        for patch in (dict(condition="parts"), dict(detail_at="2020-02-01T00:00:00+00:00"),
                      dict(rating=4.69), dict(region="rf"), dict(id="gpu"), dict(price=150001),
                      dict(url="https://avito.ru.example/"), dict(card_price_conflict=True)):
            rows = sample()
            rows[0].update(patch)
            self.assertFalse(b.build_report(rows, NOW)["tier1"])

    def test_extra_accessories_and_multiple_products(self):
        r = dict(sample()[4], query="psu-1000", target="psu-1000", matched=False, pending=False,
                 last_price=9000, offer_type=dict(source="detail", kind="product"),
                 offer_facts=dict(condition="working", composition="product"))
        for title in ("Кабели для Deepcool PQ1000G", "Монтажная панель DeepCool CK560",
                      "Deepcool PQ1000G Corsair HX1200", "DeepCool CK560 Ryzen 5 5600"):
            self.assertFalse(b.identify_extra(dict(r, title=title))["matched"])
        self.assertEqual(b.identify_extra(dict(r, title="DeepCool PQ1000G"))["target"],
                         "DeepCool PQ1000G")

    def test_memory_packs(self):
        rows = sample()
        ram = rows.pop(2)
        lot = dict(lot_price=12000, price_basis="lot", price_issue="resolved",
                   parts=[dict(name="Память", model="DDR4 RDIMM 16 ГБ за модуль", quantity=2)])
        packs = [dict(ram, tier="lot", lot=lot, id=str(i)) for i in range(4)]
        self.assertFalse(b.build_report(rows + packs[:1], NOW)["tier1"])
        first = b.build_report(rows + packs[:2], NOW)["tier1"][0]
        self.assertEqual(first["parts"]["ram"], "DDR4 RDIMM 4x16GB")
        self.assertEqual(first["total_rub"], 9 * 12000)
        second = b.build_report(rows + packs + [dict(rows[2], id="gpu2")], NOW)["tier2"][0]
        self.assertEqual(second["ram_gb"], 128)
        self.assertEqual(second["total_rub"], 12 * 12000)
        self.assertEqual(len(set(r["id"] for r in second["purchases"])), 12)
        self.assertFalse(b.build_report(rows + [packs[0], packs[0]], NOW)["tier1"])

    def test_coverage_does_not_relax_filters(self):
        rows = sample()
        rows[2]["target"] = "rdimm-32-2666"
        rows.append(dict(rows[2], id="ram2", target="rdimm-32-2933"))
        rows[4].update(tier="reread", pending=True)
        data = b.build_report(rows, NOW)
        self.assertEqual(data["coverage"]["psu"], dict(active=1, reread=1, admitted=0))
        self.assertEqual(data["coverage"]["ram"]["admitted"], 2)
        self.assertEqual(data["missing_tier1"], ["ram", "psu"])
        self.assertNotIn("offers", data)

    def test_budget_search_keeps_larger_gpus(self):
        rows = sample()
        rows.append(dict(rows[3], target="3060-12", price=10000, id="cheap"))
        rows.extend(dict(rows[7], id=f"case{i}", target=f"case{i}") for i in range(12))
        cheapest = b.build_report(rows, NOW)["tier1"]
        self.assertEqual(len(cheapest), 10)
        self.assertTrue(all(x["parts"]["gpu"] == "RTX 3060 12GB" for x in cheapest))
        all_models = b.build_report(rows, NOW, include_offers=True)["tier1"]
        self.assertEqual(len(all_models), 11)
        self.assertEqual(all_models[-1]["parts"]["gpu"], "RTX 3090")
