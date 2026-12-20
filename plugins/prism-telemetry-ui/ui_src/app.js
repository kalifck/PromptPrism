import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';

const OUTER_ARC = 245.04; // pi * 78
const INNER_ARC = 188.50; // pi * 60

const el = (id) => document.getElementById(id);

const state = {
  days: 7,
  window: 500000,
  rootsText: '',
  defaultRoot: '',
  loading: false,
  canCallServer: true,
};

function fmtInt(n) {
  return Number(n || 0).toLocaleString('en-US');
}

function fmtPct(v, digits = 1) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return 'N/A';
  return `${Number(v).toFixed(digits)}%`;
}

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

function setBanner(kind, message) {
  const b = el('statusBanner');
  if (!message) {
    b.className = 'banner';
    b.textContent = '';
    return;
  }
  b.className = `banner visible ${kind}`;
  b.textContent = message;
}

function setTheme(theme) {
  if (!theme) return;
  applyDocumentTheme(theme);
  document.documentElement.setAttribute('data-theme', theme);
}

function applyContext(ctx) {
  if (!ctx) return;
  if (ctx.theme) setTheme(ctx.theme);
  if (ctx.styles && ctx.styles.variables) {
    applyHostStyleVariables(ctx.styles.variables);
  }
}

function setArc(arcEl, totalLen, pct, isNegative, defaultColor) {
  const frac = clamp(Math.abs(Number(pct || 0)) / 100, 0, 1);
  arcEl.setAttribute('stroke-dashoffset', String((totalLen * (1 - frac)).toFixed(2)));
  arcEl.setAttribute('stroke', isNegative ? 'var(--accent-danger)' : defaultColor);
}

function renderMetrics(payload) {
  if (!payload || typeof payload !== 'object') return;
  const metrics = payload.metrics || payload;
  if (!metrics.stdout || !metrics.runway) return;

  if (payload.default_root) {
    state.defaultRoot = payload.default_root;
  }
  if (typeof metrics.days === 'number') {
    state.days = metrics.days;
    const ds = el('daysSelect');
    if ([...ds.options].some((o) => Number(o.value) === metrics.days)) {
      ds.value = String(metrics.days);
    }
  }
  if (typeof metrics.window_tokens === 'number') {
    state.window = metrics.window_tokens;
    const ws = el('windowSelect');
    if ([...ws.options].some((o) => Number(o.value) === metrics.window_tokens)) {
      ws.value = String(metrics.window_tokens);
    }
  }
  if (Array.isArray(payload.active_roots) && payload.active_roots.length > 0 && payload.custom_roots) {
    state.rootsText = payload.active_roots.join(', ');
    el('rootsInput').value = state.rootsText;
  }

  const s = metrics.stdout;
  const a = metrics.ast_offload;
  const r = metrics.recall_health;
  const q = metrics.quality_guardrail;
  const w = metrics.runway;

  const span = metrics.days <= 0 ? 'all-time' : `last ${metrics.days}d`;
  const evWord = metrics.total_events === 1 ? 'event' : 'events';
  const wsWord = metrics.workspaces_count === 1 ? 'workspace' : 'workspaces';
  el('metaPill').textContent = `${span} · ${fmtInt(metrics.total_events)} ${evWord} · ${metrics.workspaces_count} ${wsWord}`;

  const emptyEl = el('emptyState');
  emptyEl.className = metrics.total_events === 0 ? 'empty-state visible' : 'empty-state';

  // Dual 500k Window Runway gauge + bars
  const hardTok = Number(w.hard_measured_tokens || 0);
  const hardPct = Number(w.hard_measured_pct || 0);
  const effTok = Number(w.estimated_effective_tokens || 0);
  const effPct = Number(w.estimated_effective_pct || 0);

  setArc(el('arcEffective'), OUTER_ARC, effPct, effTok < 0, 'var(--accent-success)');
  setArc(el('arcHard'), INNER_ARC, hardPct, hardTok < 0, 'var(--accent-info)');

  el('gaugeMainPct').textContent = `${effPct.toFixed(2)}%`;
  el('gaugeSubLabel').textContent = effTok < 0 ? 'Net Negative Runway' : 'Effective Runway';
  el('gaugeCaption').textContent = `${fmtInt(w.window_tokens)}-token reference window`;

  el('hardVal').textContent = `${fmtInt(hardTok)} tok (${hardPct.toFixed(2)}%)`;
  el('effVal').textContent = `${fmtInt(effTok)} tok (${effPct.toFixed(2)}%)`;

  const hardBar = el('hardBar');
  hardBar.style.width = `${clamp(Math.abs(hardPct), 0, 100).toFixed(2)}%`;
  hardBar.className = `bar-fill ${hardTok < 0 ? 'danger' : 'info'}`;
  el('hardDot').className = `dot ${hardTok < 0 ? 'danger' : 'info'}`;

  const effBar = el('effBar');
  effBar.style.width = `${clamp(Math.abs(effPct), 0, 100).toFixed(2)}%`;
  effBar.className = `bar-fill ${effTok < 0 ? 'danger' : 'success'}`;
  el('effDot').className = `dot ${effTok < 0 ? 'danger' : 'success'}`;

  // Card 1: Stdout Compression
  const comp = s.compression_pct;
  el('compBig').textContent = fmtPct(comp, 1);
  const compBadge = el('compBadge');
  if (comp === null || comp === undefined) {
    compBadge.className = 'status-badge muted';
    compBadge.textContent = 'N/A';
  } else if (comp >= 85) {
    compBadge.className = 'status-badge success';
    compBadge.textContent = 'HIGH';
  } else if (comp >= 50) {
    compBadge.className = 'status-badge warning';
    compBadge.textContent = 'MED';
  } else {
    compBadge.className = 'status-badge danger';
    compBadge.textContent = 'LOW';
  }
  el('stdoutRaw').textContent = `${fmtInt(s.raw_tokens)} tok`;
  el('stdoutEmit').textContent = `${fmtInt(s.emitted_tokens)} tok`;
  el('stdoutNet').textContent = `${fmtInt(s.net_saved_tokens)} tok`;

  // Card 2: AST Offload Dividend
  el('astBig').textContent = `${fmtInt(a.net_offload_tokens)} tok`;
  el('astBadge').textContent = `${fmtInt(a.calls)} calls`;
  el('astCorpus').textContent = `${fmtInt(a.corpus_tokens)} tok`;
  el('astHood').textContent = `${fmtInt(a.deduped_neighborhood_tokens)} tok`;
  el('astDigest').textContent = `${fmtInt(a.digest_emitted_tokens)} tok · ${fmtInt(a.dedup_skipped)} dedup`;

  // Card 3: Deep Recall Rate
  const dr = r.deep_recall_rate_pct;
  el('recallBig').textContent = fmtPct(dr, 1);
  const recallBadge = el('recallBadge');
  if (dr === null || dr === undefined) {
    recallBadge.className = 'status-badge muted';
    recallBadge.textContent = 'N/A';
  } else if (dr <= 15) {
    recallBadge.className = 'status-badge success';
    recallBadge.textContent = 'HEALTHY';
  } else if (dr <= 35) {
    recallBadge.className = 'status-badge warning';
    recallBadge.textContent = 'WATCH';
  } else {
    recallBadge.className = 'status-badge danger';
    recallBadge.textContent = 'TIGHT CAP';
  }
  el('recallCounts').textContent = `${fmtInt(r.bb_fail_runs)} / ${fmtInt(r.recalls)}`;
  el('recallDeep').textContent = fmtInt(r.deep_recalls);
  el('recallSlice').textContent = fmtPct(r.avg_slice_ratio_pct, 1);

  // Card 4: 1-Shot Recovery Episodes
  const rec = q.one_shot_recovery_pct;
  el('qualBig').textContent = fmtPct(rec, 1);
  const qualBadge = el('qualBadge');
  if (rec === null || rec === undefined) {
    qualBadge.className = 'status-badge muted';
    qualBadge.textContent = q.open_episodes > 0 ? `${q.open_episodes} OPEN` : 'N/A';
  } else if (rec >= 75) {
    qualBadge.className = 'status-badge success';
    qualBadge.textContent = 'STRONG';
  } else if (rec >= 45) {
    qualBadge.className = 'status-badge warning';
    qualBadge.textContent = 'MIXED';
  } else {
    qualBadge.className = 'status-badge danger';
    qualBadge.textContent = 'RETRYING';
  }
  el('qualPass').textContent = `${fmtPct(q.pass_rate_pct, 1)} (${q.pass_runs}/${q.total_runs})`;
  el('epOne').textContent = `1-shot: ${q.one_shot_recoveries}`;
  el('epMulti').textContent = `multi: ${q.multi_shot_recoveries}`;
  el('epOpen').textContent = `open: ${q.open_episodes}`;

  if (payload.scope_label) {
    el('scopeNote').textContent = payload.scope_label;
  }
}

function parseRootsInput(raw) {
  return raw
    .split(/[\n,]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function currentQueryArgs() {
  const days = Number(el('daysSelect').value);
  const win = Number(el('windowSelect').value);
  const roots = parseRootsInput(el('rootsInput').value);
  const args = { days, window: win };
  if (roots.length > 0) {
    args.roots = roots;
  }
  return args;
}

function setLoading(flag) {
  state.loading = flag;
  const btn = el('refreshBtn');
  btn.disabled = flag || !state.canCallServer;
  btn.textContent = flag ? 'Loading…' : 'Refresh';
}

const app = new App({ name: 'PromptPrism Telemetry', version: '2.0.0' }, {});

async function fetchTelemetry() {
  if (!state.canCallServer || state.loading) return;
  setLoading(true);
  setBanner('', '');
  try {
    const res = await app.callServerTool({
      name: 'fetch_prism_telemetry',
      arguments: currentQueryArgs(),
    });
    if (res && res.isError) {
      const msg = (res.content && res.content[0] && res.content[0].text) || 'Failed to load telemetry.';
      setBanner('error', msg);
    } else if (res && res.structuredContent) {
      renderMetrics(res.structuredContent);
    }
  } catch (err) {
    setBanner('error', `Refresh failed: ${err instanceof Error ? err.message : String(err)}`);
  } finally {
    setLoading(false);
  }
}

async function exportMarkdown() {
  if (!state.canCallServer) return;
  const btn = el('copyMdBtn');
  btn.disabled = true;
  try {
    const res = await app.callServerTool({
      name: 'export_prism_markdown',
      arguments: currentQueryArgs(),
    });
    const md =
      (res && res.structuredContent && res.structuredContent.markdown) ||
      (res && res.content && res.content[0] && res.content[0].text) ||
      '';
    if (!md) {
      setBanner('error', 'No markdown output returned.');
      return;
    }
    el('mdText').value = md;
    el('mdDrawer').className = 'md-drawer visible';
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(md);
        setBanner('info', 'Copied aggregate-only Markdown table + Shields.io badges to clipboard.');
      } else {
        el('mdText').focus();
        el('mdText').select();
        setBanner('info', 'Markdown ready below — press Ctrl/Cmd+C to copy.');
      }
    } catch {
      el('mdText').focus();
      el('mdText').select();
      setBanner('info', 'Markdown ready below — press Ctrl/Cmd+C to copy.');
    }
  } catch (err) {
    setBanner('error', `Export failed: ${err instanceof Error ? err.message : String(err)}`);
  } finally {
    btn.disabled = false;
  }
}

// Register handlers BEFORE app.connect() so no initial notification is missed.
app.ontoolinput = ({ arguments: args }) => {
  if (args && typeof args === 'object') {
    if (typeof args.days === 'number') el('daysSelect').value = String(args.days);
    if (typeof args.window === 'number') el('windowSelect').value = String(args.window);
    if (Array.isArray(args.roots) && args.roots.length > 0) {
      el('rootsInput').value = args.roots.join(', ');
    }
  }
  el('metaPill').textContent = 'Loading telemetry…';
};

app.ontoolresult = (result) => {
  if (result && result.isError) {
    const msg = (result.content && result.content[0] && result.content[0].text) || 'Telemetry query failed.';
    setBanner('error', msg);
    return;
  }
  setBanner('', '');
  if (result && result.structuredContent) {
    renderMetrics(result.structuredContent);
  }
};

app.ontoolcancelled = () => {
  setLoading(false);
  el('metaPill').textContent = 'Cancelled';
};

app.onhostcontextchanged = (ctx) => {
  applyContext(ctx);
};

el('filterForm').addEventListener('submit', (ev) => {
  ev.preventDefault();
  fetchTelemetry();
});

el('daysSelect').addEventListener('change', () => fetchTelemetry());
el('windowSelect').addEventListener('change', () => fetchTelemetry());
el('copyMdBtn').addEventListener('click', () => exportMarkdown());
el('closeMdBtn').addEventListener('click', () => {
  el('mdDrawer').className = 'md-drawer';
});

async function boot() {
  try {
    await app.connect();
    applyContext(app.getHostContext());
    const caps = app.getHostCapabilities();
    state.canCallServer = Boolean(!caps || caps.serverTools !== false);
    el('refreshBtn').disabled = !state.canCallServer;
    el('copyMdBtn').disabled = !state.canCallServer;
  } catch (err) {
    // Graceful standalone preview fallback (no host postMessage bridge)
    state.canCallServer = false;
    el('refreshBtn').disabled = true;
    el('copyMdBtn').disabled = true;
    el('metaPill').textContent = 'Standalone preview';
    setBanner('info', 'Connect via Antigravity MCP App host to query live .blackbox/prism_metrics.db data.');
  }
}

boot();
