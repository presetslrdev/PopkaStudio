// pcmon.h — PC Monitor (FL_PCMON): real-time PC CPU/GPU temperatures and fan speeds (RPM & %) over USB Serial.
// Command: pc <cpu_c> <gpu_c> <cpu_load> <gpu_load> <fan_count> [name:rpm:pct ...] <SUM_HEX>
//          pc ?   — print current parsed state and packet age.
// Does NOT wake a sleeping display (pw_cmd_wake is never touched). Under __EMSCRIPTEN__, runs a smooth demo simulation
// until real telemetry arrives. Included from settings.h when HAS_PCMON is 1.
#pragma once

#define PC_MAX_FANS 4
#define PC_STALE_MS 10000u
#define PC_TEXT 0xFFF8EE
#define PC_DIM 0x9E9E9E
#define PC_SURF 0x1B1C1F
#define PC_TRACK 0x232428
#define PC_OK 0x6DD58C
#define PC_WARN 0xFFA630
#define PC_HOT 0xFF6B6B
#define PC_FAN 0xA8C7FA

extern const HaloFont gl_pc_n44;

struct PcFan {
  char name[10];
  int16_t rpm;
  int8_t pct;
};

struct PcState {
  int16_t cpu_c, gpu_c;
  int8_t cpu_load, gpu_load, fan_n;
  PcFan fans[PC_MAX_FANS];
  uint32_t rx_ms;
  bool has_data;
};

static PcState pc_st = {-1, -1, -1, -1, 0, {}, 0, false};
static PcState pc_live = {-1, -1, -1, -1, 0, {}, 0, false};
#ifndef __EMSCRIPTEN__
static portMUX_TYPE pc_mux = portMUX_INITIALIZER_UNLOCKED;
#endif

static int pc_page = 0;  // 0 = Temps overview, 1 = Fans detail (round screens)
static HaloSpring pc_in, pc_cpu_arc, pc_gpu_arc, pc_fan_bar[PC_MAX_FANS];
static HaloSpringK K_PC;
static float pc_mid_title, pc_mid_24, pc_mid_20, pc_mid_44;
static float pc_demo_t = 0.0f;
static bool pc_armed = false;

// Persistent text buffers referenced by HaloItem pointers during a frame
static char pc_cpu_s[12], pc_gpu_s[12], pc_cpul_s[16], pc_gpul_s[16], pc_pill_s[36], pc_card_s[24];
static char pc_fan_val_s[PC_MAX_FANS][24], pc_fan_pct_s[PC_MAX_FANS][8];

#define PC_IT 44
static HaloItem pc_it[PC_IT];
static int pc_n;

static uint32_t pc_temp_col(int t, bool gpu, bool stale) {
  if (stale || t < 0) return PC_DIM;
  if (gpu) return t < 70 ? PC_OK : (t <= 83 ? PC_WARN : PC_HOT);
  return t < 65 ? PC_OK : (t <= 82 ? PC_WARN : PC_HOT);
}

static bool pc_is_stale(const PcState &s) {
#ifdef __EMSCRIPTEN__
  if (!s.has_data) return false;  // demo mode active in browser preview
#endif
  if (!s.has_data) return true;
  return (halo_ms() - s.rx_ms) > PC_STALE_MS;
}

static void pc_snapshot_read(PcState &out) {
#ifndef __EMSCRIPTEN__
  portENTER_CRITICAL(&pc_mux);
  out = pc_st;
  portEXIT_CRITICAL(&pc_mux);
#else
  out = pc_st;
  if (!out.has_data) {
    // Smooth demo simulation in browser preview
    out.cpu_c = (int16_t)lroundf(58.0f + 7.0f * sinf(pc_demo_t * 0.45f));
    out.gpu_c = (int16_t)lroundf(64.0f + 8.0f * sinf(pc_demo_t * 0.35f + 1.1f));
    out.cpu_load = (int8_t)lroundf(34.0f + 14.0f * sinf(pc_demo_t * 0.55f));
    out.gpu_load = (int8_t)lroundf(68.0f + 16.0f * sinf(pc_demo_t * 0.40f + 0.7f));
    out.fan_n = 3;
    snprintf(out.fans[0].name, sizeof out.fans[0].name, "CPU");
    out.fans[0].rpm = (int16_t)lroundf(1420.0f + 160.0f * sinf(pc_demo_t * 0.45f));
    out.fans[0].pct = (int8_t)lroundf(58.0f + 8.0f * sinf(pc_demo_t * 0.45f));
    snprintf(out.fans[1].name, sizeof out.fans[1].name, "GPU");
    out.fans[1].rpm = (int16_t)lroundf(1850.0f + 220.0f * sinf(pc_demo_t * 0.35f + 1.1f));
    out.fans[1].pct = (int8_t)lroundf(64.0f + 10.0f * sinf(pc_demo_t * 0.35f + 1.1f));
    snprintf(out.fans[2].name, sizeof out.fans[2].name, "SYS");
    out.fans[2].rpm = (int16_t)lroundf(920.0f + 60.0f * sinf(pc_demo_t * 0.30f));
    out.fans[2].pct = 40;
  }
#endif
}

static const char *pcmon_card_sub(char *out, int n) {
  PcState s;
  pc_snapshot_read(s);
  if (pc_is_stale(s)) {
    snprintf(out, n, "Offline");
    return out;
  }
  if (s.cpu_c >= 0 && s.gpu_c >= 0) snprintf(out, n, "%d\xC2\xB0 \xC2\xB7 %d\xC2\xB0", s.cpu_c, s.gpu_c);
  else if (s.cpu_c >= 0) snprintf(out, n, "CPU %d\xC2\xB0", s.cpu_c);
  else if (s.gpu_c >= 0) snprintf(out, n, "GPU %d\xC2\xB0", s.gpu_c);
  else snprintf(out, n, "PC online");
  return out;
}

static const char *pcmon_card_sub_str() {
  return pcmon_card_sub(pc_card_s, sizeof pc_card_s);
}

static void pcmon_wide_val(char *out, int n) {
  PcState s;
  pc_snapshot_read(s);
  if (pc_is_stale(s)) {
    snprintf(out, n, "\xE2\x80\x94");
    return;
  }
  if (s.cpu_c >= 0 && s.gpu_c >= 0) snprintf(out, n, "%d\xC2\xB0 %d\xC2\xB0", s.cpu_c, s.gpu_c);
  else if (s.cpu_c >= 0) snprintf(out, n, "%d\xC2\xB0", s.cpu_c);
  else if (s.gpu_c >= 0) snprintf(out, n, "%d\xC2\xB0", s.gpu_c);
  else snprintf(out, n, "\xE2\x80\x94");
}

static void pcmon_cmd(const char *a) {
  while (*a == ' ') a++;
  if (*a == '?') {
    PcState s;
    pc_snapshot_read(s);
    const uint32_t age = s.has_data ? (halo_ms() - s.rx_ms) : 0;
    LOG("PC %d %d %d %d %d age=%lu\n", s.cpu_c, s.gpu_c, s.cpu_load, s.gpu_load, s.fan_n, (unsigned long)age);
    return;
  }
  const char *sum_at = strrchr(a, ' ');
  if (!sum_at || sum_at <= a) return;
  unsigned sum = 0;
  for (const char *c = a; c < sum_at; c++) sum += (uint8_t)*c;
  char *sum_end = nullptr;
  const unsigned long parsed_sum = strtoul(sum_at + 1, &sum_end, 16);
  if (sum_end == sum_at + 1 || (*sum_end && *sum_end != ' ' && *sum_end != '\r' && *sum_end != '\n')) return;
  if ((sum & 255u) != parsed_sum) return;

  char *e = nullptr;
  const char *cur = a;
  const long cpu_c = strtol(cur, &e, 10);
  if (e == cur) return;
  cur = e;
  const long gpu_c = strtol(cur, &e, 10);
  if (e == cur) return;
  cur = e;
  const long cpu_l = strtol(cur, &e, 10);
  if (e == cur) return;
  cur = e;
  const long gpu_l = strtol(cur, &e, 10);
  if (e == cur) return;
  cur = e;
  long fan_n = strtol(cur, &e, 10);
  if (e == cur) return;
  if (fan_n < 0) fan_n = 0;
  if (fan_n > PC_MAX_FANS) fan_n = PC_MAX_FANS;

  PcState next = {};
  next.cpu_c = (cpu_c >= 0 && cpu_c <= 150) ? (int16_t)cpu_c : -1;
  next.gpu_c = (gpu_c >= 0 && gpu_c <= 150) ? (int16_t)gpu_c : -1;
  next.cpu_load = (cpu_l >= 0 && cpu_l <= 100) ? (int8_t)cpu_l : -1;
  next.gpu_load = (gpu_l >= 0 && gpu_l <= 100) ? (int8_t)gpu_l : -1;
  next.fan_n = 0;

  const char *p = e;
  for (int i = 0; i < fan_n && p < sum_at; i++) {
    while (p < sum_at && *p == ' ') p++;
    if (p >= sum_at) break;
    const char *tok_end = (const char *)memchr(p, ' ', (size_t)(sum_at - p));
    if (!tok_end) tok_end = sum_at;
    const char *c1 = (const char *)memchr(p, ':', (size_t)(tok_end - p));
    if (!c1) { p = tok_end; continue; }
    const char *c2 = (const char *)memchr(c1 + 1, ':', (size_t)(tok_end - (c1 + 1)));
    if (!c2) { p = tok_end; continue; }
    PcFan &f = next.fans[next.fan_n];
    int nl = (int)(c1 - p);
    if (nl > (int)sizeof(f.name) - 1) nl = (int)sizeof(f.name) - 1;
    memcpy(f.name, p, nl);
    f.name[nl] = 0;
    char *rpm_end = nullptr, *pct_end = nullptr;
    const long rpm = (c2 > c1 + 1) ? strtol(c1 + 1, &rpm_end, 10) : -1;
    const long pct = (tok_end > c2 + 1) ? strtol(c2 + 1, &pct_end, 10) : -1;
    f.rpm = (rpm_end && rpm_end == c2 && rpm >= 0 && rpm <= 30000) ? (int16_t)rpm : -1;
    f.pct = (pct_end && pct_end == tok_end && pct >= 0 && pct <= 100) ? (int8_t)pct : -1;
    next.fan_n++;
    p = tok_end;
  }
  next.rx_ms = halo_ms();
  next.has_data = true;
#ifndef __EMSCRIPTEN__
  portENTER_CRITICAL(&pc_mux);
  pc_st = next;
  portEXIT_CRITICAL(&pc_mux);
#else
  pc_st = next;
#endif
}

static void pcmon_build_cmd() {
  halo_command("pc", pcmon_cmd);
}

static void pcmon_build() {
  K_PC = halo_spring(HALO_M3X_FAST);
  halo_spring_set(pc_in, 1);
  halo_spring_set(pc_cpu_arc, 0);
  halo_spring_set(pc_gpu_arc, 0);
  for (int i = 0; i < PC_MAX_FANS; i++) halo_spring_set(pc_fan_bar[i], 0);
  pc_mid_title = halo_text_mid(gl_title, "PC Monitor");
  pc_mid_24 = halo_text_mid(gl_t24, "CPU GPU 0123456789%");
  pc_mid_20 = halo_text_mid(gl_t20, "1420 RPM 58% Waiting");
  pc_mid_44 = halo_text_mid(gl_pc_n44, "58\xC2\xB0");
}

static void pcmon_enter() {
  pc_page = 0;
  pc_armed = false;
  halo_spring_set(pc_in, 1);
  pc_snapshot_read(pc_live);
}

static void pcmon_update(float dt) {
  pc_demo_t += dt;
  pc_snapshot_read(pc_live);
  const bool stale = pc_is_stale(pc_live);
  pc_cpu_arc.target = (!stale && pc_live.cpu_c >= 0) ? halo_clamp01((pc_live.cpu_c - 20.0f) / 80.0f) : 0.0f;
  pc_gpu_arc.target = (!stale && pc_live.gpu_c >= 0) ? halo_clamp01((pc_live.gpu_c - 20.0f) / 80.0f) : 0.0f;
  halo_spring_run(pc_cpu_arc, K_PC, dt);
  halo_spring_run(pc_gpu_arc, K_PC, dt);
  for (int i = 0; i < PC_MAX_FANS; i++) {
    float tgt = 0.0f;
    if (!stale && i < pc_live.fan_n) {
      if (pc_live.fans[i].pct >= 0) tgt = halo_clamp01(pc_live.fans[i].pct / 100.0f);
      else if (pc_live.fans[i].rpm > 0) tgt = halo_clamp01(pc_live.fans[i].rpm / 3000.0f);
    }
    pc_fan_bar[i].target = tgt;
    halo_spring_run(pc_fan_bar[i], K_PC, dt);
  }
  pc_in.target = 1.0f;
  halo_spring_run(pc_in, K_PC, dt);

  HaloFinger &f = halo_finger;
  if (f.pressed && !f.owner) pc_armed = true;
  if (f.dragging) pc_armed = false;
  if (f.tap && pc_armed) {
#ifdef HALO_ROUND
    pc_page = 1 - pc_page;
    halo_spring_set(pc_in, 0);
#endif
  }
  if (!f.down) pc_armed = false;
}

static HaloItem &pc_shape(int kind, float x, float y, float w, float h, float r, uint32_t c) {
  HaloItem &it = pc_it[pc_n < PC_IT ? pc_n++ : PC_IT - 1];
  it.kind = kind, it.x = x, it.y = y, it.w = w, it.h = h, it.r = r, it.scale = 1, it.color = c, it.alpha = 1;
  it.on_black = true, it.on = nullptr;
  return it;
}

static HaloItem &pc_arc(float r, float w, float a0, float a1, uint32_t c) {
  HaloItem &it = pc_it[pc_n < PC_IT ? pc_n++ : PC_IT - 1];
  it.kind = HI_ARC, it.x = CX, it.y = CY, it.r = r, it.w = w, it.scale = 1, it.a0 = a0, it.a1 = a1;
  it.color = c, it.alpha = a1 > a0 + 0.005f ? 1.0f : 0.0f, it.on_black = true, it.on = nullptr;
  return it;
}

static HaloItem &pc_text(const HaloFont &f, const char *s, float mid, int align, float x, float y, uint32_t c, const HaloItem *on) {
  HaloItem &it = pc_it[pc_n < PC_IT ? pc_n++ : PC_IT - 1];
  gl_text_mid(it, f, s, mid, x, y, 1, c, 1, on);
  it.align = align, it.on_black = on == &halo_black;
  return it;
}

static void pc_format_strings(const PcState &s, bool stale) {
  if (!stale && s.cpu_c >= 0) snprintf(pc_cpu_s, sizeof pc_cpu_s, "%d\xC2\xB0", s.cpu_c);
  else snprintf(pc_cpu_s, sizeof pc_cpu_s, "--");
  if (!stale && s.gpu_c >= 0) snprintf(pc_gpu_s, sizeof pc_gpu_s, "%d\xC2\xB0", s.gpu_c);
  else snprintf(pc_gpu_s, sizeof pc_gpu_s, "--");
  if (!stale && s.cpu_load >= 0) snprintf(pc_cpul_s, sizeof pc_cpul_s, "%d%%", s.cpu_load);
  else snprintf(pc_cpul_s, sizeof pc_cpul_s, "—");
  if (!stale && s.gpu_load >= 0) snprintf(pc_gpul_s, sizeof pc_gpul_s, "%d%%", s.gpu_load);
  else snprintf(pc_gpul_s, sizeof pc_gpul_s, "—");

  if (stale) {
    snprintf(pc_pill_s, sizeof pc_pill_s, "Waiting for PC");
  } else if (s.fan_n > 0) {
    int best = 0;
    for (int i = 1; i < s.fan_n; i++)
      if (s.fans[i].rpm > s.fans[best].rpm) best = i;
    if (s.fans[best].rpm >= 0)
      snprintf(pc_pill_s, sizeof pc_pill_s, "%d RPM \xC2\xB7 %d %s", s.fans[best].rpm, s.fan_n, s.fan_n == 1 ? "fan" : "fans");
    else if (s.fans[best].pct >= 0)
      snprintf(pc_pill_s, sizeof pc_pill_s, "Fan %d%% \xC2\xB7 %d", s.fans[best].pct, s.fan_n);
    else
      snprintf(pc_pill_s, sizeof pc_pill_s, "%d fans", s.fan_n);
  } else {
    snprintf(pc_pill_s, sizeof pc_pill_s, "No fan sensors");
  }

  for (int i = 0; i < s.fan_n && i < PC_MAX_FANS; i++) {
    const PcFan &fn = s.fans[i];
    if (fn.rpm >= 0 && fn.pct >= 0) snprintf(pc_fan_val_s[i], sizeof pc_fan_val_s[i], "%d \xC2\xB7 %d%%", fn.rpm, fn.pct);
    else if (fn.rpm >= 0) snprintf(pc_fan_val_s[i], sizeof pc_fan_val_s[i], "%d RPM", fn.rpm);
    else if (fn.pct >= 0) snprintf(pc_fan_val_s[i], sizeof pc_fan_val_s[i], "%d%%", fn.pct);
    else snprintf(pc_fan_val_s[i], sizeof pc_fan_val_s[i], "\xE2\x80\x94");
    pc_fan_pct_s[i][0] = 0;
  }
}

static void pcmon_layout(const HaloView &view) {
  pc_n = 0;
  const bool stale = pc_is_stale(pc_live);
  pc_format_strings(pc_live, stale);
  const float in = halo_clamp01(pc_in.x);
  HaloView v = view;
  v.a *= in, v.s *= 0.97f + 0.03f * in;

  const uint32_t cpu_col = pc_temp_col(pc_live.cpu_c, false, stale);
  const uint32_t gpu_col = pc_temp_col(pc_live.gpu_c, true, stale);

#ifdef HALO_ROUND
  const float arc_r = CX - ROUND(14.0f), arc_w = ROUND(10.0f);
  const float span = 0.56f * HALO_PI;  // ~100 deg each side
  if (pc_page == 0) {
    // Left arc: CPU (lower-left -> upper-left); Right arc: GPU (lower-right -> upper-right)
    const float la0 = 1.22f * HALO_PI, la1 = la0 + span;
    const float ra0 = 0.22f * HALO_PI, ra1 = ra0 + span;
    pc_arc(arc_r, arc_w, la0, la1, PC_TRACK);
    pc_arc(arc_r, arc_w, ra0, ra1, PC_TRACK);
    const float lfill = span * halo_clamp01(pc_cpu_arc.x);
    const float rfill = span * halo_clamp01(pc_gpu_arc.x);
    if (lfill > 0.02f) pc_arc(arc_r, arc_w, la0, la0 + lfill, cpu_col);
    if (rfill > 0.02f) pc_arc(arc_r, arc_w, ra1 - rfill, ra1, gpu_col);

    pc_text(gl_t20, "PC MONITOR", pc_mid_20, 1, CX, ROUND(94.0f), PC_DIM, &halo_black);

    const float lx = CX - ROUND(78.0f), rx = CX + ROUND(78.0f);
    pc_text(gl_t20, "CPU", pc_mid_20, 1, lx, ROUND(154.0f), PC_DIM, &halo_black);
    pc_text(gl_pc_n44, pc_cpu_s, pc_mid_44, 1, lx, ROUND(206.0f), cpu_col, &halo_black);
    pc_text(gl_t20, pc_cpul_s, pc_mid_20, 1, lx, ROUND(252.0f), PC_DIM, &halo_black);

    pc_text(gl_t20, "GPU", pc_mid_20, 1, rx, ROUND(154.0f), PC_DIM, &halo_black);
    pc_text(gl_pc_n44, pc_gpu_s, pc_mid_44, 1, rx, ROUND(206.0f), gpu_col, &halo_black);
    pc_text(gl_t20, pc_gpul_s, pc_mid_20, 1, rx, ROUND(252.0f), PC_DIM, &halo_black);

    // Fan summary pill
    HaloItem &pill = pc_shape(HI_RRECT, CX, ROUND(328.0f), ROUND(246.0f), ROUND(52.0f), ROUND(26.0f), PC_SURF);
    pc_text(gl_t20, pc_pill_s, pc_mid_20, 1, CX, ROUND(328.0f), stale ? PC_DIM : PC_FAN, &pill);
  } else {
    pc_text(gl_t24, "FANS", pc_mid_24, 1, CX, ROUND(82.0f), PC_TEXT, &halo_black);
    if (stale || pc_live.fan_n == 0) {
      pc_text(gl_t24, stale ? "Waiting for PC" : "No fan sensors", pc_mid_24, 1, CX, CY, PC_DIM, &halo_black);
    } else {
      const float bw = ROUND(256.0f), bh = ROUND(7.0f), x0 = CX - bw / 2.0f;
      const float y0 = ROUND(136.0f), dy = ROUND(62.0f);
      for (int i = 0; i < pc_live.fan_n && i < PC_MAX_FANS; i++) {
        const float y = y0 + dy * i;
        pc_text(gl_t20, pc_live.fans[i].name, pc_mid_20, 0, x0, y, PC_TEXT, &halo_black);
        pc_text(gl_t20, pc_fan_val_s[i], pc_mid_20, 2, x0 + bw, y, PC_FAN, &halo_black);
        const float by = y + ROUND(22.0f);
        pc_shape(HI_RRECT, CX, by, bw, bh, bh / 2.0f, PC_TRACK);
        const float fw = fmaxf(bh, bw * halo_clamp01(pc_fan_bar[i].x));
        if (pc_fan_bar[i].x > 0.01f) pc_shape(HI_RRECT, x0 + fw / 2.0f, by, fw, bh, bh / 2.0f, PC_FAN);
      }
    }
  }
  // Page dots at bottom
  pc_shape(HI_CIRCLE, CX - ROUND(8.0f), ROUND(402.0f), 0, 0, ROUND(4.0f), pc_page == 0 ? PC_TEXT : PC_TRACK);
  pc_shape(HI_CIRCLE, CX + ROUND(8.0f), ROUND(402.0f), 0, 0, ROUND(4.0f), pc_page == 1 ? PC_TEXT : PC_TRACK);
#else
  // Rectangular / square boards: combined Temps + Fans layout (safe corner clearance on HALO_WATCH)
#if defined(HALO_WATCH) || defined(HALO_WATCH_WIDE)
  const float pad = 42.0f, top_y = 80.0f;
#else
  const float pad = 28.0f, top_y = 52.0f;
#endif
  const float bw = W - pad * 2.0f;
  pc_text(gl_title, "PC Monitor", pc_mid_title, 0, pad, top_y, PC_TEXT, &halo_black);
  if (stale) pc_text(gl_t20, "Waiting for PC", pc_mid_20, 2, W - pad, top_y + 2.0f, PC_DIM, &halo_black);

  const float cw = (bw - 14.0f) / 2.0f, ch = 104.0f, cy = top_y + 88.0f;
  HaloItem &cc = pc_shape(HI_RRECT, pad + cw / 2.0f, cy, cw, ch, 22.0f, PC_SURF);
  pc_text(gl_t20, "CPU", pc_mid_20, 0, pad + 16.0f, cy - 28.0f, PC_DIM, &cc);
  pc_text(gl_t20, pc_cpul_s, pc_mid_20, 2, pad + cw - 16.0f, cy - 28.0f, PC_DIM, &cc);
  pc_text(gl_pc_n44, pc_cpu_s, pc_mid_44, 0, pad + 16.0f, cy + 16.0f, cpu_col, &cc);

  const float gx = pad + cw + 14.0f;
  HaloItem &gc = pc_shape(HI_RRECT, gx + cw / 2.0f, cy, cw, ch, 22.0f, PC_SURF);
  pc_text(gl_t20, "GPU", pc_mid_20, 0, gx + 16.0f, cy - 28.0f, PC_DIM, &gc);
  pc_text(gl_t20, pc_gpul_s, pc_mid_20, 2, gx + cw - 16.0f, cy - 28.0f, PC_DIM, &gc);
  pc_text(gl_pc_n44, pc_gpu_s, pc_mid_44, 0, gx + 16.0f, cy + 16.0f, gpu_col, &gc);

  const float fy0 = cy + ch / 2.0f + 30.0f, fdy = 50.0f, bar_h = 7.0f;
  if (stale || pc_live.fan_n == 0) {
    pc_text(gl_t20, stale ? "Waiting for PC" : "No fan sensors", pc_mid_20, 0, pad, fy0 + 12.0f, PC_DIM, &halo_black);
  } else {
    for (int i = 0; i < pc_live.fan_n && i < PC_MAX_FANS; i++) {
      const float y = fy0 + fdy * i;
      if (y + 24.0f > HALO_H - 16.0f) break;
      pc_text(gl_t20, pc_live.fans[i].name, pc_mid_20, 0, pad, y, PC_TEXT, &halo_black);
      pc_text(gl_t20, pc_fan_val_s[i], pc_mid_20, 2, W - pad, y, PC_FAN, &halo_black);
      const float by = y + 20.0f;
      pc_shape(HI_RRECT, pad + bw / 2.0f, by, bw, bar_h, bar_h / 2.0f, PC_TRACK);
      const float fw = fmaxf(bar_h, bw * halo_clamp01(pc_fan_bar[i].x));
      if (pc_fan_bar[i].x > 0.01f) pc_shape(HI_RRECT, pad + fw / 2.0f, by, fw, bar_h, bar_h / 2.0f, PC_FAN);
    }
  }
#endif

  const int used = pc_n;
  for (int i = used; i < PC_IT; i++) {
    HaloItem &it = pc_it[i];
    it.kind = HI_CIRCLE, it.x = CX, it.y = CY, it.r = 0, it.scale = 1, it.alpha = 0, it.on_black = true, it.on = nullptr;
  }
  for (int i = 0; i < PC_IT; i++) halo_view_commit(pc_it[i], v);
}

static void pcmon_draw() {
  for (int i = 0; i < pc_n; i++) halo_item_draw(pc_it[i]);
}
