import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import pc_monitor  # noqa: E402


class TestPcMonitor(unittest.TestCase):
    def test_format_pc_line_checksum_and_sanitization(self):
        snap = pc_monitor.PcSnapshot(
            cpu_c=58,
            gpu_c=64,
            cpu_load=34,
            gpu_load=72,
            fans=[
                pc_monitor.FanReading("Chassis Fan #1: Front", 1420, 58),
                pc_monitor.FanReading("GPU Fan", 1850, 64),
                pc_monitor.FanReading("Pump", 2400, -1),
                pc_monitor.FanReading("Aux 1", 920, 40),
                pc_monitor.FanReading("Extra5", 700, 30),
            ],
            source="lhm",
        )
        line = pc_monitor.format_pc_line(snap)
        self.assertTrue(line.endswith("\n"))
        body, sum_hex = line.strip().rsplit(" ", 1)
        self.assertTrue(body.startswith("pc "))
        payload = body[3:]  # everything after "pc " (what firmware pcmon_cmd receives before sum)
        expected_sum = f"{sum(payload.encode('ascii')) & 255:02X}"
        self.assertEqual(sum_hex, expected_sum)
        # Capped at 4 fans and sanitized names (no spaces/colons, <= 8 chars)
        parts = payload.split(" ")
        self.assertEqual(parts[0:5], ["58", "64", "34", "72", "4"])
        self.assertEqual(len(parts), 5 + 4)
        self.assertEqual(parts[5], "Chassis1:1420:58")
        self.assertEqual(parts[6], "GPUFan:1850:64")
        self.assertEqual(parts[7], "Pump:2400:-1")
        self.assertEqual(parts[8], "Aux1:920:40")

    def test_sanitize_fan_name_preserves_index_no_collision(self):
        n1 = pc_monitor.sanitize_fan_name("Chassis Fan #1")
        n2 = pc_monitor.sanitize_fan_name("Chassis Fan #2")
        self.assertNotEqual(n1, n2)
        self.assertLessEqual(len(n1), 8)
        self.assertLessEqual(len(n2), 8)

    def test_parse_lhm_tree_ignores_distance_to_tjmax(self):
        tree = {
            "Text": "Computer",
            "Children": [{
                "Text": "Intel Core i7",
                "ImageURL": "images_icon/cpu.png",
                "Children": [{
                    "Text": "Temperatures",
                    "Children": [
                        {"Text": "CPU Package", "Value": "62.0 °C"},
                        {"Text": "CPU Core #1 Distance to TjMax", "Value": "38.0 °C"},
                    ],
                }],
            }],
        }
        snap = pc_monitor.parse_lhm_tree(tree)
        self.assertEqual(snap.cpu_c, 62)

    def test_format_pc_line_missing_sensors(self):
        snap = pc_monitor.PcSnapshot(cpu_c=-1, gpu_c=-1, cpu_load=-1, gpu_load=-1, fans=[], source="none")
        line = pc_monitor.format_pc_line(snap)
        body, sum_hex = line.strip().rsplit(" ", 1)
        self.assertEqual(body, "pc -1 -1 -1 -1 0")
        self.assertEqual(sum_hex, f"{sum(body[3:].encode('ascii')) & 255:02X}")

    def test_parse_lhm_tree(self):
        tree = {
            "Text": "Computer",
            "Children": [
                {
                    "Text": "AMD Ryzen 7 7800X3D",
                    "ImageURL": "images_icon/cpu.png",
                    "Children": [
                        {
                            "Text": "Temperatures",
                            "Children": [{"Text": "Core (Tctl/Tdie)", "Value": "58,4 °C"}],
                        },
                        {
                            "Text": "Load",
                            "Children": [{"Text": "CPU Total", "Value": "34.2 %"}],
                        },
                    ],
                },
                {
                    "Text": "NVIDIA GeForce RTX 4080",
                    "ImageURL": "images_icon/nvidia.png",
                    "Children": [
                        {
                            "Text": "Temperatures",
                            "Children": [{"Text": "GPU Core", "Value": "64.0 °C"}],
                        },
                        {
                            "Text": "Load",
                            "Children": [{"Text": "GPU Core", "Value": "72.0 %"}],
                        },
                        {
                            "Text": "Fans",
                            "Children": [{"Text": "GPU Fan 1", "Value": "1850 RPM"}],
                        },
                        {
                            "Text": "Controls",
                            "Children": [{"Text": "GPU Fan 1", "Value": "64.0 %"}],
                        },
                    ],
                },
                {
                    "Text": "ASUS ROG STRIX",
                    "ImageURL": "images_icon/mainboard.png",
                    "Children": [
                        {
                            "Text": "Fans",
                            "Children": [
                                {"Text": "CPU Fan", "Value": "1420 RPM"},
                                {"Text": "Dead Fan", "Value": "0 RPM"},
                            ],
                        },
                        {
                            "Text": "Controls",
                            "Children": [{"Text": "CPU Fan", "Value": "58.0 %"}],
                        },
                    ],
                },
            ],
        }
        snap = pc_monitor.parse_lhm_tree(tree)
        self.assertEqual(snap.cpu_c, 58)
        self.assertEqual(snap.cpu_load, 34)
        self.assertEqual(snap.gpu_c, 64)
        self.assertEqual(snap.gpu_load, 72)
        self.assertEqual(snap.source, "lhm")
        names_rpms = [(f.name, f.rpm, f.pct) for f in snap.fans]
        self.assertIn(("GPUFan1", 1850, 64), names_rpms)
        self.assertIn(("CPUFan", 1420, 58), names_rpms)
        # 0 RPM disconnected fans are filtered out
        self.assertFalse(any(f.rpm == 0 for f in snap.fans))

    def test_parse_phonebox_json(self):
        payload = {
            "cpuTemp": 52.7,
            "gpuTemp": 61.2,
            "cpuLoad": 28,
            "gpuLoad": 55,
            "fans": [
                {"name": "CPU", "rpm": 1200, "percent": 45},
                {"name": "GPU", "rpm": 1600, "pct": 60},
            ],
        }
        snap = pc_monitor.parse_phonebox_json(payload)
        self.assertEqual(snap.cpu_c, 53)
        self.assertEqual(snap.gpu_c, 61)
        self.assertEqual(snap.cpu_load, 28)
        self.assertEqual(snap.gpu_load, 55)
        self.assertEqual(snap.source, "phonebox")
        self.assertEqual(len(snap.fans), 2)
        self.assertEqual(snap.fans[0], pc_monitor.FanReading("CPU", 1200, 45))
        self.assertEqual(snap.fans[1], pc_monitor.FanReading("GPU", 1600, 60))

    def test_parse_nvidia_smi(self):
        snap = pc_monitor.parse_nvidia_smi("64, 72, 58\n")
        self.assertEqual(snap.gpu_c, 64)
        self.assertEqual(snap.gpu_load, 72)
        self.assertEqual(snap.fans, [pc_monitor.FanReading("GPU", -1, 58)])

        snap_na = pc_monitor.parse_nvidia_smi("51, 12, [N/A]\n")
        self.assertEqual(snap_na.gpu_c, 51)
        self.assertEqual(snap_na.gpu_load, 12)
        self.assertEqual(snap_na.fans, [])

    def test_merge_snapshots_prefers_first_valid(self):
        s1 = pc_monitor.PcSnapshot(cpu_c=55, gpu_c=-1, cpu_load=20, gpu_load=-1, fans=[pc_monitor.FanReading("CPU", 1200, 50)], source="lhm")
        s2 = pc_monitor.PcSnapshot(cpu_c=99, gpu_c=63, cpu_load=99, gpu_load=70, fans=[pc_monitor.FanReading("GPU", -1, 60)], source="nvidia")
        merged = pc_monitor.merge_snapshots([s1, s2])
        self.assertEqual(merged.cpu_c, 55)
        self.assertEqual(merged.gpu_c, 63)
        self.assertEqual(merged.cpu_load, 20)
        self.assertEqual(merged.gpu_load, 70)
        self.assertEqual(len(merged.fans), 2)
        self.assertEqual(merged.source, "lhm+nvidia")


if __name__ == "__main__":
    unittest.main()
