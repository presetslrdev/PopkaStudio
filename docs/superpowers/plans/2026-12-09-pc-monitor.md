# PC Monitor (Temperatures & Fans) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a native PC Monitor app (gallery card + full-screen `FL_PCMON` view) to PopkaStudio displaying real-time PC CPU/GPU temperatures and fan speeds (RPM & %) over USB Serial, with automatic data collection from PhoneBox, LibreHardwareMonitor/OpenHardwareMonitor, `nvidia-smi`, and OS fallback.

**Architecture:** A standalone, reusable Python collector (`tools/pc_monitor.py`) auto-detects and merges hardware sensors and formats checksummed `pc ... <SUM>` lines. `studio/studio.py` integrates this collector alongside `LiveLink` (sharing the USB port without Windows COM contention and exposing `POST /api/pcmon` for PhoneBox webhooks), while `firmware/PopkaWatch/pcmon.h` parses the lines without waking a sleeping screen and renders a 60 fps Halo UI (2 tap-toggled views on round 360×360/466×466 screens, combined layout on rectangles).

**Tech Stack:** C++17 / Arduino ESP32 (`lib/Halo`, Emscripten WASM), Python 3 (`pyserial`, `urllib`, `subprocess`, `unittest`), Vanilla JS (`studio/web/js/`).

**Spec:** `docs/superpowers/specs/2026-12-09-pc-monitor-design.md`

## Global Constraints
- Branch: `feat/pc-monitor` (branched from `jc3636-v3.1`).
- Feature gating: *«Only what you add gets in»* — `FN_PCMON` is `1` only when the project includes a `pcmon` layer (`__EMSCRIPTEN__` always enables it with demo data).
- No wake-on-telemetry: `pc ...` serial packets MUST NOT set `pw_cmd_wake`.
- Visual tokens: `#000000` background, `#1B1C1F` / `#232428` surfaces/tracks, `#FFF8EE` text, `#9E9E9E` dim, `#6DD58C` normal (`CPU < 65°C`, `GPU < 70°C`), `#FFA630` warm (`65–82°C` / `70–83°C`), `#FF6B6B` hot (`> 82°C` / `> 83°C`), `#A8C7FA` fans accent.
- Scaling: Round screens scale via `ROUND(...)` so 360×360 (`jc3636`) and 466×466 (`amoled175`) render cleanly without clipping.
- No COM-port contention on Windows when `studio.py` `LiveLink` or `Load` is active.

## Review Focus
1. **Garbled/truncated USB Serial lines:** A partial or corrupted `pc ...` line must be rejected by the 8-bit hex checksum without mutating `PcState` or crashing.
2. **Missing/partial sensors (`-1`):** Systems without GPU or without fan RPM sensors (e.g. laptops or no LHM admin rights) must format `-1` and render `—` cleanly instead of `0°` or `-1°`.
3. **Stale telemetry (> 10 s):** When the PC stops sending (sleep/unplugged/app closed), the watch must dim values to `#9E9E9E` and show `Waiting for PC` rather than freezing on old hot temperatures.
4. **COM-port busy during Load/Flash:** Both `studio.py` and standalone `tools/pc_monitor.py` must pause/retry gracefully when the COM port is locked by `arduino-cli` or `LiveLink`.
5. **Fan name sanitization & > 4 fans:** Long or space/colon-containing fan names from LHM/PhoneBox (e.g. `"Chassis Fan #1: Front"`) must be truncated/sanitized to safe ASCII tokens and capped at 4 fans so firmware fixed buffers never overflow.

---

### Task 1: PC Telemetry Collector, Auto-Detection & Serial Protocol

**Files:**
- Create: `tools/pc_monitor.py`
- Test: `tests/test_pc_monitor.py`

**Interfaces:**
- Produces:
  - `FanReading(name: str, rpm: int, pct: int)` (dataclass; `-1` when unavailable)
  - `PcSnapshot(cpu_c: int, gpu_c: int, cpu_load: int, gpu_load: int, fans: list[FanReading], source: str)` (dataclass; `-1` when unavailable)
  - `checksum8(payload: str) -> str` (returns 2-char uppercase hex of `sum(payload.encode('ascii')) & 0xFF`)
  - `sanitize_fan_name(raw: str) -> str` (ASCII `[A-Za-z0-9_-]`, max 8 chars, fallback `"FAN"`)
  - `format_pc_line(snap: PcSnapshot) -> str` (`"pc <cpu_c> <gpu_c> <cpu_load> <gpu_load> <n> [name:rpm:pct ...] <SUM>\n"`)
  - `parse_lhm_tree(data: dict) -> PcSnapshot`
  - `parse_phonebox_json(data: dict) -> PcSnapshot`
  - `parse_nvidia_smi(output: str) -> PcSnapshot`
  - `merge_snapshots(snaps: list[PcSnapshot]) -> PcSnapshot`
  - `collect_snapshot(source: str = "auto", timeout: float = 0.6) -> PcSnapshot`
  - `main(argv: list[str] | None = None) -> int`

- [ ] **Step 1: Write failing unit tests in `tests/test_pc_monitor.py`**

Cover:
- `test_format_pc_line_checksum_and_sanitization`: verifies exact line format, 8-bit checksum matching `live.h`, fan name sanitization (`"Chassis Fan #1: Front"` -> `"ChassisF"`), capping at 4 fans, and `-1` for missing values.
- `test_parse_lhm_tree`: nested LHM JSON with CPU Package temp (`58.4 °C`), CPU Total load (`34.2 %`), GPU Core temp (`64.0 °C`), GPU Core load (`72.0 %`), and 2 Fan RPM + Control `%` nodes.
- `test_parse_phonebox_json`: parses flat/nested PhoneBox/webhook JSON (`cpuTemp`, `gpuTemp`, `cpuLoad`, `gpuLoad`, `fans: [{name, rpm, percent}]`).
- `test_parse_nvidia_smi`: parses `"64, 72, 58\n"` and handles `"[N/A]"` as `-1`.
- `test_merge_snapshots_prefers_first_valid`: merges LHM CPU + `nvidia-smi` GPU without overwriting valid readings with `-1`.

- [ ] **Step 2: Run tests to verify failure**

Run: `.\.venv\Scripts\python.exe -m unittest tests/test_pc_monitor.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'pc_monitor'`).

- [ ] **Step 3: Implement `tools/pc_monitor.py`**

Implement the dataclasses, parsers, `collect_snapshot(source="auto")` (probing PhoneBox `127.0.0.1:8765`, LHM `127.0.0.1:8085/data.json`, Windows WMI `root\LibreHardwareMonitor` / `root\OpenHardwareMonitor`, `nvidia-smi`, and OS fallback), and CLI (`--port`, `--baud 115200`, `--interval 1.5`, `--source auto|phonebox|lhm|nvidia`, `--once`) with graceful serial reconnect on `SerialException`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.\.venv\Scripts\python.exe -m unittest tests/test_pc_monitor.py -v`
Expected: All tests PASS.

- [ ] **Step 5: Commit Task 1**

```powershell
git add tools/pc_monitor.py tests/test_pc_monitor.py
git commit -m "feat(pcmon): add PC telemetry collector and checksummed serial protocol"
```

---

### Task 2: Firmware PC Monitor Screen, Serial Parser & Gallery Card

**Files:**
- Create: `firmware/PopkaWatch/pcmon.h`
- Modify: `firmware/PopkaWatch/face.h` (add `FL_PCMON` at end of enum + `fl_fixed`/`face_has` check alongside `FL_POMODORO`)
- Modify: `firmware/PopkaWatch/layers.h` (add `#define FN_PCMON 0`)
- Modify: `firmware/PopkaWatch/settings.h` (include `pcmon.h`, call `pcmon_build`, `pcmon_enter`, `pcmon_update`, `pcmon_layout`, `pcmon_draw`)
- Modify: `firmware/PopkaWatch/gallery.h` (show live `pcmon_card_sub(...)` subtitle for `FL_CARD` linked to `FL_PCMON`)
- Modify: `firmware/PopkaWatch/gallery_value.h` (add `#if HAS_PCMON case FL_PCMON:` returning `58°/64°` or `—`)
- Modify: `firmware/PopkaWatch/PopkaWatch.ino` (register `halo_command("pc", pcmon_cmd)` via `pcmon_build_cmd()`)

**Interfaces:**
- Consumes: `pc <cpu_c> <gpu_c> <cpu_load> <gpu_load> <fan_count> [name:rpm:pct ...] <SUM>` from Task 1; `gl_title`, `gl_t24`, `gl_t20`, `gl_ic24` (always in `halo.conf`), and `gl_pc_n44` (added in Task 3).
- Produces:
  - `FL_PCMON` layer enum value in `face.h`
  - `HAS_PCMON` macro (`1` when `__EMSCRIPTEN__` or `FN_PCMON`)
  - `pcmon_build()`, `pcmon_build_cmd()`, `pcmon_enter()`, `pcmon_update(float dt)`, `pcmon_layout(float v)`, `pcmon_draw()`
  - `pcmon_card_sub(char *out, int n)` (formats `"58° · 64°"` or `"Offline"`)

- [ ] **Step 1: Add `FL_PCMON` to `face.h` and `FN_PCMON` to `layers.h`**

Append `FL_PCMON` right after `FL_PRESENCE` in `face.h` (preserving all existing enum IDs) and add `k == FL_PCMON` wherever `FL_POMODORO` is checked for full-screen app layers. Add `#define FN_PCMON 0` to `layers.h`.

- [ ] **Step 2: Create `firmware/PopkaWatch/pcmon.h`**

Implement:
- `PcFan` (`char name[10]; int16_t rpm; int8_t pct;`) and `PcState` (`int16_t cpu_c, gpu_c; int8_t cpu_load, gpu_load, fan_n; PcFan fans[4]; uint32_t rx_ms; bool has_data;`).
- `pcmon_cmd(const char *a)`: handles `pc ?`, verifies 8-bit hex checksum, parses fields without heap allocations under `portMUX_TYPE` (on ESP32), updates `rx_ms = millis()`, does NOT touch `pw_cmd_wake`.
- `__EMSCRIPTEN__` demo animation (CPU 52–68°, GPU 58–74°, 3 fans: `CPU`, `GPU`, `SYS`) when no real packet received.
- Color helper `pc_temp_col(int t, bool gpu)` using spec thresholds (`#6DD58C` / `#FFA630` / `#FF6B6B`, `#9E9E9E` when stale > 10 s or `< 0`).
- Round layout (`HALO_ROUND`, scaled by `ROUND(...)`):
  - View 0: left/right `HI_ARC` gauges with `HaloSpring` smoothing, large `CPU`/`GPU` temperatures (`gl_pc_n44`) + load `%`, bottom fan summary pill, page dots `• ◦`.
  - View 1 (toggled by tap): `FANS` title, up to 4 rows (`name`, `RPM`, `%`) with `HaloSpring`-animated horizontal bars (`#A8C7FA`), page dots `◦ •`.
- Rectangular layout (`#else`): combined CPU/GPU header + fan rows on one screen.
- `pcmon_card_sub(char *out, int n)` for gallery cards.

- [ ] **Step 3: Wire `pcmon.h` into `settings.h`, `gallery.h`, `gallery_value.h`, and `PopkaWatch.ino`**

Hook `pcmon_build()`, `pcmon_enter()`, `pcmon_update(dt)`, `pcmon_layout(v)`, `pcmon_draw()` in `settings.h` (exact same pattern as `FL_POMODORO`), register `pcmon_build_cmd()` in `PopkaWatch.ino`, and wire live card text in `gallery.h` and `gallery_value.h`.

- [ ] **Step 4: Commit Task 2 (firmware ready for Task 3 fonts + build verification)**

```powershell
git add firmware/PopkaWatch/pcmon.h firmware/PopkaWatch/face.h firmware/PopkaWatch/layers.h firmware/PopkaWatch/settings.h firmware/PopkaWatch/gallery.h firmware/PopkaWatch/gallery_value.h firmware/PopkaWatch/PopkaWatch.ino
git commit -m "feat(firmware): add FL_PCMON screen, serial parser, and gallery card value"
```

---

### Task 3: Studio Backend (`studio.py`), Fonts & PhoneBox Webhook Bridge

**Files:**
- Modify: `studio/studio.py` (`PCMON_FONTS` in `ROUND_APP_FONTS`/`WATCH_APP_FONTS`/`SQUARE_APP_FONTS`, `FN_PCMON` generation, `PcMonitorLink` background sender coordinated with `LiveLink`, `GET /api/pcmon` and `POST /api/pcmon` endpoints)
- Test: `tests/test_studio_pcmon.py`

**Interfaces:**
- Consumes: `tools/pc_monitor.py` (`collect_snapshot`, `format_pc_line`, `parse_phonebox_json`).
- Produces:
  - `#define FN_PCMON 1/0` in generated `layers.h`
  - `gl_pc_n44` font in generated `halo.conf` (and scaled for `jc3636`)
  - `GET /api/pcmon` -> JSON `{on, source, snapshot, line}`
  - `POST /api/pcmon` -> accepts `{on, port, source}` control OR PhoneBox webhook payload `{cpuTemp, gpuTemp, fans, ...}`

- [ ] **Step 1: Write failing tests in `tests/test_studio_pcmon.py`**

Verify:
- `PCMON_FONTS` is registered in `ROUND_APP_FONTS["pcmon"]`, `WATCH_APP_FONTS["pcmon"]`, `SQUARE_APP_FONTS["pcmon"]` with `gl_pc_n44`.
- `make_layers_h(...)` emits `#define FN_PCMON 1` when a `pcmon` layer is present and `0` when absent.
- `PcMonitorLink.ingest_webhook(payload)` updates the cached snapshot and formats a valid checksummed `pc ...` line.

- [ ] **Step 2: Run tests to verify failure**

Run: `.\.venv\Scripts\python.exe -m unittest tests/test_studio_pcmon.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `studio/studio.py` changes**

Add `PCMON_FONTS`, `FN_PCMON` define, `PcMonitorLink` (sending via `LiveLink` when Live holds USB, or opening serial directly with `LiveLink.pause()` awareness when Live is off), and `/api/pcmon` GET/POST handlers.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.\.venv\Scripts\python.exe -m unittest tests/test_pc_monitor.py tests/test_studio_pcmon.py -v`
Expected: All tests PASS.

- [ ] **Step 5: Commit Task 3**

```powershell
git add studio/studio.py tests/test_studio_pcmon.py
git commit -m "feat(studio): wire FN_PCMON, fonts, LiveLink-safe sender, and /api/pcmon"
```

---

### Task 4: Editor UI (`studio/web/js/`) & End-to-End Build Verification (WASM + ESP32)

**Files:**
- Modify: `studio/web/js/state.js` (register `pcmon` layer definition, enum index matching `FL_PCMON`, gallery card preset `{ text: 'PC Monitor', subtitle: 'CPU · GPU · Fans', icon: 'microchip', color: '#6DD58C' }`)
- Modify: `studio/web/js/panels.js` (add `pcmon` SVG icon and add `'pcmon'` to the `Tools` shelf next to `'pomodoro'`)

**Interfaces:**
- Consumes: `FL_PCMON` enum index from `face.h`, `FN_PCMON` & `PCMON_FONTS` from `studio.py`.
- Produces: Working `PC Monitor` app in the browser editor + rebuilt `jc3636` WASM preview + verified ESP32 `jc3636` firmware compile.

- [ ] **Step 1: Register `pcmon` in `studio/web/js/state.js` and `studio/web/js/panels.js`**

Match the exact `FL_PCMON` numeric ID from `face.h` in `state.js`'s layer kind map, add `pcmon` layer metadata + gallery card preset, and add its SVG icon + Tools shelf entry in `panels.js`.

- [ ] **Step 2: Rebuild WASM engine for `jc3636` and verify zero Emscripten errors**

Run: `.\.venv\Scripts\python.exe studio/studio.py --build jc3636` (or the repo's exact `--build` target)
Expected: Exit code 0, updated `studio/web/build/jc3636/PopkaWatch.wasm` & `.js`.

- [ ] **Step 3: Verify ESP32 firmware compilation for `jc3636` with `FN_PCMON 1`**

Generate a test sketch with a `pcmon` layer and compile it using the repo's `.tools/arduino-cli` for `jc3636` FQBN.
Expected: Exit code 0, zero warnings/errors in `pcmon.h`, `settings.h`, `gallery.h`.

- [ ] **Step 4: Run full Python unit test suite & `tools/pc_monitor.py --once`**

Run:
- `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
- `.\.venv\Scripts\python.exe tools/pc_monitor.py --once`
Expected: All tests PASS and `--once` prints a valid checksummed `pc ...` line on this Windows machine.

- [ ] **Step 5: Commit Task 4**

```powershell
git add studio/web/js/state.js studio/web/js/panels.js studio/web/build/jc3636/PopkaWatch.js studio/web/build/jc3636/PopkaWatch.wasm
git commit -m "feat(web): add PC Monitor app to editor and rebuild jc3636 WASM preview"
```
