import unittest
from scripts.station_compat import check_station


class StationCompatibility(unittest.TestCase):
    def check(self, **overrides):
        parts = dict(board="X99-F8", cpu="E5-2680 v4", gpu="RTX 3090",
                     ram="DDR4 4x16GB", psu="850 W")
        return check_station({**parts, **overrides})

    def test_reference_only(self):
        r = self.check()
        self.assertEqual((r["status"], r["ram_gib"], r["cpu_gpu_nominal_w"]),
                         ("unknown", 64, 470))
        self.assertIn("S152", r["source_ids"])
        self.assertFalse(r["purchase_ready"])

    def test_catalog_units(self):
        result = self.check(gpu="RTX 3090 24GB", ram="DDR4 RDIMM 4x32GB 2666")
        self.assertEqual((result["ram_gib"], result["cpu_gpu_nominal_w"]), (128, 470))

    def test_blocks(self):
        errors = self.check(cpu="EPYC 7452", ram="DDR4 16×32GB")["errors"]
        for issue in ("socket_mismatch", "dimm_slots_exceeded", "ram_capacity_exceeded"):
            self.assertIn(issue, errors)
        self.assertIn("cpu_gpu_nominal_no_psu_headroom",
                      self.check(gpu2="RTX 3090", psu="750 Вт")["errors"])

    def test_no_guessing(self):
        r = self.check(gpu="RTX 3060", board="X99-F8D", ram="DDR4 64GB")
        self.assertIsNone(r["cpu_gpu_nominal_w"])
        self.assertIn("unrecognized_board", r["unknowns"])
        self.assertIsNone(r["ram_gib"])

class Engineering(unittest.TestCase):
    def screen(self, **values):
        from scripts.station_compat import engineering
        parts = dict(board="X99-F8", cpu="E5-2680 v4", gpu="RTX 3090",
                     gpu2="RTX 3060 12GB", ram="4x16GB", psu="850W")
        return engineering(parts, {k: dict(source="fixture", confidence="observed", value=v)
                                   for k, v in values.items()})

    def test_dimensions(self):
        r = self.screen(gpu_slot=1, gpu_span=3, gpu2_slot=3, gpu2_span=2,
                        gpu_length_mm=350, gpu_available_length_mm=340,
                        ssd_boot_supported=False)
        for error in ("gpu_slot_overlap", "gpu_length_mm_exceeded", "ssd_boot_supported_failed"):
            self.assertIn(error, r["errors"])
        self.assertIn("board_revision", r["unknowns"])

    def test_power(self):
        from scripts.station_compat import engineering
        parts = dict(board="X99-F8", cpu="E5-2680 v4", gpu="RTX 3090", psu="650W")
        fact = dict(value=100, confidence="observed")
        self.assertNotIn("scenario", engineering(parts, {"other_dc_w": fact}))
        fact["source"] = "fixture"
        r = engineering(parts, {"other_dc_w": fact})
        self.assertEqual(r["scenario"]["target_w"], 684)
        self.assertIn("below_scenario_target", r["unknowns"])
        self.assertFalse(r["purchase_ready"])

    def test_inventory(self):
        from scripts.station_compat import report
        self.assertTrue(all(b["source_ids"] for b in report()["boards"]))
        self.assertEqual(report()["X10SRL-F"]["physical_x16"][0]["electrical"], 8)


class BoardProfiles(unittest.TestCase):
    def inspect(self, board, cpu="E5-2680 v4", ram="DDR4 RDIMM 4x16GB", **values):
        from scripts.station_compat import engineering
        parts = dict(board=board, cpu=cpu, gpu="RTX 3060 12GB", ram=ram, psu="Corsair RM850x")
        return engineering(parts, {k: dict(value=v, source="fixture", confidence="observed")
                                   for k, v in values.items()})

    def test_source_coverage(self):
        from scripts.station_compat import report
        data = report()
        self.assertGreaterEqual(len(data["boards"]), 17)
        for b in data["boards"] + data["components"]:
            with self.subTest(name=b["name"]):
                self.assertTrue(b["source_ids"])
                for source in b["source_ids"]:
                    self.assertTrue(data["source_urls"][source].startswith("https://"))
                if "socket" in b and not b.get("role"):
                    self.assertIsNone(b["verified_revision"])
                    r = check_station({"board": b["name"]})
                    self.assertEqual(r["hardware_ids"]["board"], b["id"])
                    self.assertFalse(r["purchase_ready"])

    def test_variant_not_inferred(self):
        for name in ("X99", "X99-F8 GAMING", "X99-F8D PLUS", "X99-F8D PLUS V1.1",
                     "H11SSL", "H12SSL", "X99-F8 V6.0", "X99-QD4 PRO"):
            self.assertIn("unrecognized_board", self.inspect(name)["unknowns"])
        name = "X99-F8 GAMING V6.0"
        self.assertIn("revision_mismatch", self.inspect(name, board_revision="V5.0")["errors"])
        self.assertNotIn("revision_mismatch", self.inspect(name, board_revision="6.0")["errors"])
        self.assertIn("single_socket_policy", self.inspect("Huananzhi X99-F8D")["errors"])
        self.assertIn("board_eps_shortfall", self.inspect("X99-F8D PLUS V1.2", eps_available=1)["errors"])

    def test_x99_memory_and_slots(self):
        self.assertIn("dimm_slots_exceeded", self.inspect("X99-TF", ram="DDR4 8x16GB")["errors"])
        self.assertIn("ddr_generation_mismatch", self.inspect("X99-T8")["errors"])
        self.assertIn("mixed_ddr_generations", self.inspect("X99-TF", ram="DDR4 + DDR3")["errors"])
        self.assertIn("ddr3_cpu_support", self.inspect("X99-T8", ram="DDR3 4x16GB")["unknowns"])
        self.assertIn("gpu_slots_exceeded", check_station(dict(board="X99-QD4", gpu="RTX 3090",
                                                               gpu2="RTX 3090"))["errors"])
        r = self.inspect("X99-QD4", chipset="C612", active_channels=5)
        self.assertIn("chipset_conflicts_with_reference", r["unknowns"])
        self.assertIn("channel_count_exceeded", r["errors"])

    def test_x10(self):
        r = self.inspect("X10SRL-F", bios="1.9", gpu_min_lanes=16, ram="DDR4 RDIMM 4x64GB")
        for issue in ("bios_too_old", "gpu_min_lanes_above_board_limit", "unsupported_dimm_size"):
            self.assertIn(issue, r["errors"])
        r = self.inspect("X10SRi-F", bios="2.0a", dimm_slots_used=["A1", "C1", "B1", "D1"])
        self.assertNotIn("minimum_bios", r["unknowns"])
        self.assertNotIn("outside_recommended_dimm_population", r["unknowns"])
        r = self.inspect("X10SRL-F", dimm_slots_used=["A1", "B1", "C1", "A2"])
        self.assertIn("outside_recommended_dimm_population", r["unknowns"])
        r = self.inspect("X10SRL-F", cpu="E5-2680 v3", bios="1.0", ram="DDR4 LRDIMM 4x64GB")
        self.assertNotIn("bios_too_old", r["errors"])
        self.assertNotIn("unsupported_dimm_size", r["errors"])

    def test_epyc(self):
        self.assertIn("requires_pcb_2x", self.inspect("H11SSL-i", "7302p")["unknowns"])
        self.assertIn("requires_pcb_2x", self.inspect("H11SSL-i", "7F52", board_revision="1.01")["errors"])
        r = self.inspect("H11SSL-i", "EPYC 7452", board_revision="Rev. 2.00")
        self.assertFalse(r["errors"])
        self.assertFalse(r["purchase_ready"])
        self.assertIn("cpu_generation_unsupported", self.inspect("H11SSL-i", "7413")["errors"])
        self.assertIn("bios_too_old", self.inspect("H12SSL-i", "7413", bios="1.1")["errors"])
        self.assertIn("slot2_oculink_conflict", self.inspect("ROMED8-2T", "7413",
                      slot2_mode="x16", oculink_count=1)["errors"])

    def test_exact_gpu_and_psu(self):
        r = self.inspect("X99-F8", other_dc_w=100)
        self.assertEqual(r["cpu_gpu_nominal_w"], 290)
        self.assertEqual(r["scenario"]["margin_w"], 382)
        self.assertIn("S108", r["source_ids"])
        self.assertIn("PSU-RM850", r["source_ids"])
        self.assertIn("cooler_socket_mismatch", check_station(dict(
            board="H11SSL-i", cooler="DeepCool AK620"))["errors"])
        self.assertIn("cooler_socket_mismatch", check_station(dict(
            board="X99-F8", cooler="Noctua NH-U14S TR4-SP3"))["errors"])
        self.assertIn("cpu_gpu_nominal_no_psu_headroom", check_station(dict(
            board="H12SSL-i", cpu="EPYC 7452", gpu="3090-24", gpu2="RTX 3090",
            psu="DeepCool PX850G"))["errors"])

    def test_additional_skus(self):
        parts = dict(board="X99-F8", cpu="E5-2673 v4", ram="DDR4 RDIMM 4x16GB 2133",
                     gpu="RTX 3060 12GB", psu="DeepCool PQ1000G", cooler="Snowman MT6-V3",
                     case="Montech Air 903 Max")
        r = check_station(parts)
        self.assertEqual(r["psu_rated_w"], 1000)
        self.assertIn("cooler_height", r["unknowns"])
        self.assertIn("cooler_socket_support", r["unknowns"])
        self.assertIn("CASE-AIR", r["source_ids"])
        self.assertIn("bios_too_old", self.inspect("H12SSL-i", "EPYC 7773X", bios="2.2")["errors"])
        self.assertNotIn("bios_too_old", self.inspect("H12SSL-i", "7373X", bios="2.3")["errors"])
        self.assertIn("cpu_generation_unsupported", self.inspect("H11SSL-i", "7473X")["errors"])

    def test_invalid_evidence(self):
        from scripts.station_compat import engineering
        r = engineering(dict(board="H11SSL-i", cpu="EPYC 7452"), {
            "board_revision": {"value": "2.00", "source": [], "confidence": "observed"},
            "active_channels": None, "bios": "2", "vrm_phases": True})
        self.assertIn("requires_pcb_2x", r["unknowns"])
        self.assertEqual(r["evidence"], {})
