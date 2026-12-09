import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "studio"))

import studio  # noqa: E402


class TestStudioPcMon(unittest.TestCase):
    def test_kind_and_fonts_registered(self):
        self.assertEqual(studio.KINDS.get("pcmon"), 72)
        self.assertIn("pcmon", studio.DEFAULTS)
        self.assertIn("pcmon", studio.ROUND_APP_FONTS)
        self.assertIn("pcmon", studio.RECT_APP_FONTS)
        self.assertTrue(any("gl_pc_n44" in line for line in studio.ROUND_APP_FONTS["pcmon"]))
        self.assertTrue(any("gl_pc_n44" in line for line in studio.RECT_APP_FONTS["pcmon"]))

    def test_write_sketch_emits_fn_pcmon_and_font(self):
        proj = studio.halowatch_project()
        proj["board"] = "jc3636"
        proj["screens"].append({
            "id": "pcmon_scr",
            "name": "PC Monitor",
            "layers": [{"id": "pcmon1", "type": "pcmon", "name": "PC Monitor"}],
        })
        with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, "build")) as tmp:
            # Copy minimal template files needed by write_sketch
            os.makedirs(os.path.join(tmp, "assets"), exist_ok=True)
            studio.write_sketch(proj, tmp)
            with open(os.path.join(tmp, "layers.h"), encoding="utf-8") as f:
                layers_h = f.read()
            with open(os.path.join(tmp, "assets/halo.conf"), encoding="utf-8") as f:
                halo_conf = f.read()
            self.assertIn("#define FN_PCMON 1", layers_h)
            self.assertIn("FL_PCMON", layers_h)
            self.assertIn("gl_pc_n44", halo_conf)
            self.assertTrue(os.path.isfile(os.path.join(tmp, "pcmon.h")))

    def test_write_sketch_omits_fn_pcmon_when_unused(self):
        proj = studio.halowatch_project()
        proj["board"] = "jc3636"
        with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, "build")) as tmp:
            os.makedirs(os.path.join(tmp, "assets"), exist_ok=True)
            studio.write_sketch(proj, tmp)
            with open(os.path.join(tmp, "layers.h"), encoding="utf-8") as f:
                layers_h = f.read()
            with open(os.path.join(tmp, "assets/halo.conf"), encoding="utf-8") as f:
                halo_conf = f.read()
            self.assertIn("#define FN_PCMON 0", layers_h)
            self.assertNotIn("gl_pc_n44", halo_conf)

    def test_pcmon_link_webhook_ingest(self):
        link = studio.PcMonitorLink()
        res = link.ingest_webhook({
            "cpuTemp": 61,
            "gpuTemp": 68,
            "cpuLoad": 42,
            "gpuLoad": 80,
            "fans": [{"name": "CPU", "rpm": 1500, "percent": 60}],
        })
        self.assertEqual(res["snapshot"]["cpu_c"], 61)
        self.assertEqual(res["snapshot"]["gpu_c"], 68)
        self.assertEqual(res["source"], "phonebox")
        self.assertTrue(res["line"].startswith("pc 61 68 42 80 1 CPU:1500:60 "))
        self.assertIn("autostart", res)

    def test_project_has_pcmon_helper(self):
        proj = studio.halowatch_project()
        self.assertFalse(studio.project_has_pcmon(proj))
        proj["screens"].append({"id": "pcmon_scr", "name": "PC Monitor", "layers": [{"id": "p1", "type": "pcmon"}]})
        self.assertTrue(studio.project_has_pcmon(proj))

    def test_display_bright_and_rot180_emitted(self):
        proj = studio.halowatch_project()
        proj["board"] = "jc3636"
        proj.setdefault("functions", {})["screen"] = {"on": True, "bright": 120, "rot180": True}
        with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, "build")) as tmp:
            os.makedirs(os.path.join(tmp, "assets"), exist_ok=True)
            studio.write_sketch(proj, tmp)
            with open(os.path.join(tmp, "layers.h"), encoding="utf-8") as f:
                layers_h = f.read()
            self.assertIn("#define FN_BRIGHT 120", layers_h)
            self.assertIn("#define FN_ROT180 1", layers_h)

    def test_timezone_auto_and_manual(self):
        local_tz = studio.detect_local_posix_tz()
        self.assertTrue(len(local_tz) >= 4)
        self.assertEqual(studio.resolve_tz("Auto"), local_tz)
        self.assertEqual(studio.resolve_tz("Berlin"), "CET-1CEST,M3.5.0,M10.5.0/3")
        proj = studio.halowatch_project()
        proj["board"] = "jc3636"
        proj["time"] = {"zone": "Auto", "h24": True}
        with tempfile.TemporaryDirectory(dir=os.path.join(ROOT, "build")) as tmp:
            os.makedirs(os.path.join(tmp, "assets"), exist_ok=True)
            studio.write_sketch(proj, tmp)
            with open(os.path.join(tmp, "config.h"), encoding="utf-8") as f:
                cfg_h = f.read()
            self.assertIn(f'#define TZ "{local_tz}"', cfg_h)
            self.assertIn("#define CLOCK_24H 1", cfg_h)

    def test_geo_auto_parses_provider_and_caches(self):
        orig_fetch = studio.fetch_json
        orig_cache = studio._geo_auto_cache
        try:
            studio._geo_auto_cache = None
            studio.fetch_json = lambda url: {
                "success": True, "city": "Warszawa", "region": "Masovia", "country": "Poland",
                "latitude": 52.2297, "longitude": 21.0122,
            }
            c = studio.geo_auto(force=True)
            self.assertEqual(c["name"], "Warszawa")
            self.assertEqual(c["where"], "Masovia, Poland")
            self.assertAlmostEqual(c["lat"], 52.2297, places=4)
            self.assertAlmostEqual(c["lon"], 21.0122, places=4)
        finally:
            studio.fetch_json = orig_fetch
            studio._geo_auto_cache = orig_cache


if __name__ == "__main__":
    unittest.main()
