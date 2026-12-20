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
