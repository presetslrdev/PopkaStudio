"""PC telemetry collector and USB Serial sender for PopkaStudio (FL_PCMON).

Auto-detects and merges hardware sensors from:
  1. PhoneBox local agent (http://127.0.0.1:8765)
  2. LibreHardwareMonitor / OpenHardwareMonitor (http://127.0.0.1:8085/data.json or Windows WMI)
  3. NVIDIA GPU via nvidia-smi (no admin rights required)
  4. Basic OS fallback (Windows WMI / Linux hwmon / psutil)

Can be imported by studio/studio.py or run standalone:
  python tools/pc_monitor.py --port COM5
  python tools/pc_monitor.py --once
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import glob
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

MAX_FANS = 4
_NUM_RE = re.compile(r"-?\d+(?:[.,]\d+)?")


@dataclass
class FanReading:
    name: str
    rpm: int = -1
    pct: int = -1


@dataclass
class PcSnapshot:
    cpu_c: int = -1
    gpu_c: int = -1
    cpu_load: int = -1
    gpu_load: int = -1
    fans: list[FanReading] = field(default_factory=list)
    source: str = "none"

    def to_dict(self) -> dict:
        return {
            "cpu_c": self.cpu_c,
            "gpu_c": self.gpu_c,
            "cpu_load": self.cpu_load,
            "gpu_load": self.gpu_load,
            "fans": [{"name": f.name, "rpm": f.rpm, "pct": f.pct} for f in self.fans[:MAX_FANS]],
            "source": self.source,
        }


def sanitize_fan_name(raw: str) -> str:
    s = str(raw or "")
    cleaned = "".join(ch for ch in s if ch.isascii() and (ch.isalnum() or ch in "_-"))
    if len(cleaned) > 8:
        nums = re.findall(r"\d+", s)
        suffix = nums[-1][:2] if nums else ""
        if suffix and not cleaned[:8].endswith(suffix):
            cleaned = cleaned[: 8 - len(suffix)] + suffix
        else:
            cleaned = cleaned[:8]
    return cleaned or "FAN"


def checksum8(payload: str) -> str:
    return f"{sum(payload.encode('ascii', errors='ignore')) & 0xFF:02X}"


def _clamp_int(val: int, lo: int, hi: int) -> int:
    if val < 0:
        return -1
    return max(lo, min(hi, int(val)))


def format_pc_line(snap: PcSnapshot) -> str:
    fans = snap.fans[:MAX_FANS]
    parts = [
        str(_clamp_int(snap.cpu_c, 0, 150)),
        str(_clamp_int(snap.gpu_c, 0, 150)),
        str(_clamp_int(snap.cpu_load, 0, 100)),
        str(_clamp_int(snap.gpu_load, 0, 100)),
        str(len(fans)),
    ]
    for f in fans:
        name = sanitize_fan_name(f.name)
        rpm = _clamp_int(f.rpm, 0, 30000)
        pct = _clamp_int(f.pct, 0, 100)
        parts.append(f"{name}:{rpm}:{pct}")
    payload = " ".join(parts)
    return f"pc {payload} {checksum8(payload)}\n"


def _parse_float(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    m = _NUM_RE.search(str(value))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", "."))
    except ValueError:
        return None


def _to_int(value) -> int:
    f = _parse_float(value)
    return int(round(f)) if f is not None else -1


def parse_lhm_tree(data: dict) -> PcSnapshot:
    cpu_c, gpu_c, cpu_load, gpu_load = -1, -1, -1, -1
    fan_rpm: dict[str, tuple[str, int]] = {}
    fan_pct: dict[str, int] = {}

    def walk(node: dict, hw_kind: str = "", group: str = ""):
        nonlocal cpu_c, gpu_c, cpu_load, gpu_load
        if not isinstance(node, dict):
            return
        text = str(node.get("Text") or "")
        low = text.lower()
        img = str(node.get("ImageURL") or "").lower()

        next_hw = hw_kind
        if "cpu" in img or "ryzen" in low or "intel core" in low or "processor" in low:
            next_hw = "cpu"
        elif any(k in img for k in ("nvidia", "ati", "amd", "gpu")) or any(
            k in low for k in ("geforce", "radeon", "rtx", "gtx", "arc a", "intel(r) uhd", "gpu")
        ):
            if "mainboard" not in img and "cpu" not in img:
                next_hw = "gpu"
        elif "mainboard" in img:
            next_hw = "mb"

        next_group = group
        if low in ("temperatures", "load", "fans", "controls"):
            next_group = low

        val_raw = node.get("Value")
        if val_raw is not None and not node.get("Children"):
            v = _to_int(val_raw)
            if v >= 0:
                if next_group == "temperatures":
                    if next_hw == "cpu":
                        if "tjmax" in low or "distance" in low:
                            pass
                        elif any(k in low for k in ("package", "tctl", "tdie", "average", "core max", "cpu")) or cpu_c < 0:
                            cpu_c = v
                    elif next_hw == "gpu":
                        if "core" in low or "edge" in low or gpu_c < 0:
                            gpu_c = v
                elif next_group == "load":
                    if next_hw == "cpu" and ("total" in low or cpu_load < 0):
                        cpu_load = v
                    elif next_hw == "gpu" and ("core" in low or "3d" in low or gpu_load < 0):
                        gpu_load = v
                elif next_group == "fans":
                    if v > 0:
                        key = sanitize_fan_name(text).lower()
                        fan_rpm[key] = (sanitize_fan_name(text), v)
                elif next_group == "controls":
                    key = sanitize_fan_name(text).lower()
                    fan_pct[key] = v

        for child in node.get("Children") or ():
            walk(child, next_hw, next_group)

    walk(data)
    fans: list[FanReading] = []
    for key, (name, rpm) in fan_rpm.items():
        fans.append(FanReading(name=name, rpm=rpm, pct=fan_pct.get(key, -1)))
    if not fans and fan_pct:
        for key, pct in list(fan_pct.items())[:MAX_FANS]:
            if pct > 0:
                fans.append(FanReading(name=sanitize_fan_name(key.upper()), rpm=-1, pct=pct))
    return PcSnapshot(
        cpu_c=cpu_c,
        gpu_c=gpu_c,
        cpu_load=cpu_load,
        gpu_load=gpu_load,
        fans=fans[:MAX_FANS],
        source="lhm" if (cpu_c >= 0 or gpu_c >= 0 or fans) else "none",
    )


def parse_phonebox_json(data: dict) -> PcSnapshot:
    if not isinstance(data, dict):
        return PcSnapshot()
    if "Children" in data and "Text" in data:
        snap = parse_lhm_tree(data)
        snap.source = "phonebox" if snap.source != "none" else "none"
        return snap

    def pick(*keys):
        for k in keys:
            cur = data
            for part in k.split("."):
                if isinstance(cur, dict) and part in cur:
                    cur = cur[part]
                else:
                    cur = None
                    break
            if cur is not None:
                v = _to_int(cur)
                if v >= 0:
                    return v
        return -1

    cpu_c = pick("cpuTemp", "cpu_c", "cpu_temp", "cpu.temp", "cpu.temperature", "sensors.cpuTemp")
    gpu_c = pick("gpuTemp", "gpu_c", "gpu_temp", "gpu.temp", "gpu.temperature", "sensors.gpuTemp")
    cpu_load = pick("cpuLoad", "cpu_load", "cpu.load", "cpu.usage", "sensors.cpuLoad")
    gpu_load = pick("gpuLoad", "gpu_load", "gpu.load", "gpu.usage", "sensors.gpuLoad")

    fans: list[FanReading] = []
    raw_fans = data.get("fans") or (data.get("sensors", {}).get("fans") if isinstance(data.get("sensors"), dict) else None)
    if isinstance(raw_fans, list):
        for idx, item in enumerate(raw_fans[:MAX_FANS]):
            if not isinstance(item, dict):
                continue
            name = sanitize_fan_name(item.get("name") or item.get("label") or f"FAN{idx + 1}")
            rpm = _to_int(item.get("rpm"))
            pct = _to_int(item.get("pct") if item.get("pct") is not None else item.get("percent"))
            if rpm >= 0 or pct >= 0:
                fans.append(FanReading(name=name, rpm=rpm, pct=pct))

    has_any = any(v >= 0 for v in (cpu_c, gpu_c, cpu_load, gpu_load)) or bool(fans)
    return PcSnapshot(
        cpu_c=cpu_c,
        gpu_c=gpu_c,
        cpu_load=cpu_load,
        gpu_load=gpu_load,
        fans=fans,
        source="phonebox" if has_any else "none",
    )


def parse_nvidia_smi(output: str) -> PcSnapshot:
    for line in (output or "").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2:
            continue
        gpu_c = _to_int(parts[0])
        gpu_load = _to_int(parts[1])
        fan_pct = _to_int(parts[2]) if len(parts) >= 3 else -1
        fans = [FanReading("GPU", -1, fan_pct)] if fan_pct >= 0 else []
        if gpu_c >= 0 or gpu_load >= 0 or fans:
            return PcSnapshot(gpu_c=gpu_c, gpu_load=gpu_load, fans=fans, source="nvidia")
    return PcSnapshot()


def merge_snapshots(snaps: list[PcSnapshot]) -> PcSnapshot:
    out = PcSnapshot()
    sources: list[str] = []
    seen_fans: set[str] = set()
    for s in snaps:
        if not s or s.source == "none":
            continue
        used = False
        if out.cpu_c < 0 and s.cpu_c >= 0:
            out.cpu_c = s.cpu_c
            used = True
        if out.gpu_c < 0 and s.gpu_c >= 0:
            out.gpu_c = s.gpu_c
            used = True
        if out.cpu_load < 0 and s.cpu_load >= 0:
            out.cpu_load = s.cpu_load
            used = True
        if out.gpu_load < 0 and s.gpu_load >= 0:
            out.gpu_load = s.gpu_load
            used = True
        for f in s.fans:
            if len(out.fans) >= MAX_FANS:
                break
            key = sanitize_fan_name(f.name).lower()
            if key in seen_fans:
                continue
            seen_fans.add(key)
            out.fans.append(FanReading(sanitize_fan_name(f.name), f.rpm, f.pct))
            used = True
        if used and s.source not in sources:
            sources.append(s.source)
    out.source = "+".join(sources) if sources else "none"
    return out


def _http_json(url: str, timeout: float = 0.5) -> dict | None:
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None


def probe_phonebox(base_url: str = "http://127.0.0.1:8765", timeout: float = 0.4) -> PcSnapshot:
    for path in ("/api/telemetry", "/api/metrics", "/api/sensors", "/api/stats"):
        data = _http_json(base_url + path, timeout=timeout)
        if data:
            snap = parse_phonebox_json(data)
            if snap.source != "none":
                return snap
    return PcSnapshot()


def probe_lhm_http(url: str = "http://127.0.0.1:8085/data.json", timeout: float = 0.5) -> PcSnapshot:
    data = _http_json(url, timeout=timeout)
    return parse_lhm_tree(data) if data else PcSnapshot()


def probe_lhm_wmi(timeout: float = 1.5) -> PcSnapshot:
    if os.name != "nt":
        return PcSnapshot()
    ps = (
        "$ns = @('root\\LibreHardwareMonitor','root\\OpenHardwareMonitor');"
        "foreach($n in $ns){ try { $s = Get-CimInstance -Namespace $n -ClassName Sensor -ErrorAction Stop;"
        "if($s){ $s | Select-Object Name,SensorType,Value,Parent | ConvertTo-Json -Compress; break } } catch {} }"
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps],
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).strip()
        if not out:
            return PcSnapshot()
        rows = json.loads(out)
        if isinstance(rows, dict):
            rows = [rows]
    except (OSError, subprocess.SubprocessError, ValueError):
        return PcSnapshot()

    cpu_c, gpu_c, cpu_load, gpu_load = -1, -1, -1, -1
    fan_rpm: dict[str, tuple[str, int]] = {}
    fan_pct: dict[str, int] = {}
    for r in rows:
        name = str(r.get("Name") or "")
        low = name.lower()
        stype = str(r.get("SensorType") or "").lower()
        parent = str(r.get("Parent") or "").lower()
        val = _to_int(r.get("Value"))
        if val < 0:
            continue
        is_cpu = "cpu" in parent or "cpu" in low or "tctl" in low or "package" in low
        is_gpu = "gpu" in parent or "gpu" in low
        if stype == "temperature":
            if is_cpu and (any(k in low for k in ("package", "tctl", "tdie", "average")) or cpu_c < 0):
                cpu_c = val
            elif is_gpu and ("core" in low or "edge" in low or gpu_c < 0):
                gpu_c = val
        elif stype == "load":
            if is_cpu and ("total" in low or cpu_load < 0):
                cpu_load = val
            elif is_gpu and ("core" in low or gpu_load < 0):
                gpu_load = val
        elif stype == "fan" and val > 0:
            k = sanitize_fan_name(name).lower()
            fan_rpm[k] = (sanitize_fan_name(name), val)
        elif stype == "control":
            k = sanitize_fan_name(name).lower()
            fan_pct[k] = val

    fans = [FanReading(n, rpm, fan_pct.get(k, -1)) for k, (n, rpm) in fan_rpm.items()][:MAX_FANS]
    has_any = any(v >= 0 for v in (cpu_c, gpu_c, cpu_load, gpu_load)) or bool(fans)
    return PcSnapshot(cpu_c, gpu_c, cpu_load, gpu_load, fans, "lhm-wmi" if has_any else "none")


def probe_nvidia_smi(timeout: float = 1.0) -> PcSnapshot:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu,fan.speed", "--format=csv,noheader,nounits"],
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return parse_nvidia_smi(out)
    except (OSError, subprocess.SubprocessError):
        return PcSnapshot()


def probe_os_fallback() -> PcSnapshot:
    cpu_c, cpu_load = -1, -1
    fans: list[FanReading] = []
    if sys.platform.startswith("linux"):
        for p in sorted(glob.glob("/sys/class/hwmon/hwmon*/temp1_input")):
            try:
                with open(p, encoding="utf-8") as fh:
                    v = int(fh.read().strip()) // 1000
                if 5 <= v <= 125:
                    cpu_c = v
                    break
            except (OSError, ValueError):
                pass
        for idx, p in enumerate(sorted(glob.glob("/sys/class/hwmon/hwmon*/fan*_input"))[:MAX_FANS]):
            try:
                with open(p, encoding="utf-8") as fh:
                    rpm = int(fh.read().strip())
                if rpm > 0:
                    fans.append(FanReading(f"FAN{idx + 1}", rpm, -1))
            except (OSError, ValueError):
                pass
    try:
        import psutil  # type: ignore

        cpu_load = int(round(psutil.cpu_percent(interval=None)))
    except Exception:
        pass
    has_any = cpu_c >= 0 or cpu_load >= 0 or bool(fans)
    return PcSnapshot(cpu_c=cpu_c, cpu_load=cpu_load, fans=fans, source="os" if has_any else "none")


def collect_snapshot(source: str = "auto", timeout: float = 0.5) -> PcSnapshot:
    src = (source or "auto").lower()
    if src == "phonebox":
        return probe_phonebox(timeout=timeout)
    if src == "lhm":
        s = probe_lhm_http(timeout=timeout)
        return s if s.source != "none" else probe_lhm_wmi()
    if src == "nvidia":
        return probe_nvidia_smi()

    snaps: list[PcSnapshot] = []
    pb = probe_phonebox(timeout=timeout)
    if pb.source != "none":
        snaps.append(pb)
    lhm = probe_lhm_http(timeout=timeout)
    if lhm.source == "none":
        lhm = probe_lhm_wmi()
    if lhm.source != "none":
        snaps.append(lhm)
    merged = merge_snapshots(snaps)
    if merged.gpu_c < 0 or merged.gpu_load < 0 or not merged.fans:
        nv = probe_nvidia_smi()
        if nv.source != "none":
            snaps.append(nv)
    if not snaps or merge_snapshots(snaps).cpu_load < 0:
        os_snap = probe_os_fallback()
        if os_snap.source != "none":
            snaps.append(os_snap)
    return merge_snapshots(snaps)


def _auto_detect_port() -> str | None:
    try:
        from serial.tools import list_ports  # type: ignore

        for p in list_ports.comports():
            if p.vid in (0x303A, 0x1A86):  # Espressif USB-JTAG/CDC & CH340/CH343
                return p.device
    except Exception:
        pass
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Send PC temperatures and fan speeds to PopkaWatch over USB Serial.")
    ap.add_argument("--port", default="", help="Serial port (e.g. COM5, /dev/ttyACM0); auto-detects ESP32 if omitted")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--interval", type=float, default=1.5, help="Update interval in seconds")
    ap.add_argument("--source", default="auto", choices=("auto", "phonebox", "lhm", "nvidia"))
    ap.add_argument("--once", action="store_true", help="Collect once, print line, and exit (no serial)")
    args = ap.parse_args(argv)

    if args.once:
        snap = collect_snapshot(source=args.source)
        sys.stdout.write(format_pc_line(snap))
        sys.stderr.write(f"# source={snap.source}\n")
        return 0

    import serial  # type: ignore

    ser = None
    try:
        while True:
            port = args.port or _auto_detect_port()
            if not port:
                time.sleep(2.0)
                continue
            try:
                if ser is None or not ser.is_open:
                    ser = serial.Serial()
                    ser.port, ser.baudrate, ser.timeout, ser.write_timeout = port, args.baud, 0.2, 0.5
                    ser.dtr, ser.rts = True, False
                    ser.open()
                snap = collect_snapshot(source=args.source)
                ser.write(format_pc_line(snap).encode("ascii"))
                ser.flush()
            except Exception:
                if ser is not None:
                    try:
                        ser.close()
                    except Exception:
                        pass
                    ser = None
                time.sleep(2.0)
                continue
            time.sleep(max(0.5, args.interval))
    except KeyboardInterrupt:
        return 0
    finally:
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
