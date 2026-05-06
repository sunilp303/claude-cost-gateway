from fastapi import Response

_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0"/>
  <title>Claude LLM Gateway — Dashboard</title>
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
  <style>
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

    :root {
      --bg:       #0f1117;
      --surface:  #1a1d27;
      --border:   #2a2d3a;
      --text:     #e2e8f0;
      --muted:    #8892a4;
      --haiku:    #34d399;
      --sonnet:   #60a5fa;
      --opus:     #c084fc;
      --hit:      #fbbf24;
      --red:      #f87171;
      --radius:   12px;
    }

    body {
      background: var(--bg);
      color: var(--text);
      font-family: 'Inter', 'Segoe UI', system-ui, sans-serif;
      font-size: 14px;
      min-height: 100vh;
    }

    /* ── Header ── */
    header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 20px 32px;
      border-bottom: 1px solid var(--border);
      background: var(--surface);
    }
    header h1 { font-size: 18px; font-weight: 600; letter-spacing: -0.3px; }
    header h1 span { color: var(--sonnet); }
    #last-updated { color: var(--muted); font-size: 12px; }
    #status-dot {
      display: inline-block; width: 8px; height: 8px;
      border-radius: 50%; background: var(--haiku);
      margin-right: 6px; animation: pulse 2s infinite;
    }
    @keyframes pulse {
      0%, 100% { opacity: 1; } 50% { opacity: 0.4; }
    }

    /* ── Layout ── */
    main { padding: 28px 32px; max-width: 1400px; margin: 0 auto; }
    section { margin-bottom: 32px; }
    section h2 {
      font-size: 11px; font-weight: 600; letter-spacing: 1px;
      text-transform: uppercase; color: var(--muted); margin-bottom: 14px;
    }

    /* ── KPI Cards ── */
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
      gap: 14px;
    }
    .kpi {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 18px 20px;
      position: relative;
      overflow: hidden;
    }
    .kpi::before {
      content: '';
      position: absolute; top: 0; left: 0; right: 0; height: 3px;
    }
    .kpi.green::before  { background: var(--haiku); }
    .kpi.blue::before   { background: var(--sonnet); }
    .kpi.purple::before { background: var(--opus); }
    .kpi.yellow::before { background: var(--hit); }
    .kpi.red::before    { background: var(--red); }

    .kpi-label { font-size: 11px; color: var(--muted); font-weight: 500; margin-bottom: 8px; text-transform: uppercase; letter-spacing: 0.5px; }
    .kpi-value { font-size: 28px; font-weight: 700; line-height: 1; letter-spacing: -1px; }
    .kpi-sub   { font-size: 11px; color: var(--muted); margin-top: 6px; }

    /* ── Chart Grid ── */
    .chart-grid {
      display: grid;
      grid-template-columns: 1fr 1fr 1fr;
      gap: 16px;
    }
    @media (max-width: 1100px) { .chart-grid { grid-template-columns: 1fr 1fr; } }
    @media (max-width: 700px)  { .chart-grid { grid-template-columns: 1fr; } }

    .chart-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 20px;
    }
    .chart-card h3 { font-size: 12px; font-weight: 600; color: var(--muted); margin-bottom: 16px; text-transform: uppercase; letter-spacing: 0.5px; }
    .chart-wrap { position: relative; height: 200px; }

    /* ── Recent table ── */
    .table-wrap {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      overflow: hidden;
    }
    table { width: 100%; border-collapse: collapse; }
    thead tr { background: rgba(255,255,255,0.03); }
    th {
      text-align: left; padding: 10px 16px;
      font-size: 11px; font-weight: 600; color: var(--muted);
      text-transform: uppercase; letter-spacing: 0.5px;
      border-bottom: 1px solid var(--border);
    }
    td { padding: 10px 16px; border-bottom: 1px solid rgba(255,255,255,0.04); font-size: 13px; }
    tr:last-child td { border-bottom: none; }
    tr:hover td { background: rgba(255,255,255,0.02); }

    .badge {
      display: inline-block; padding: 2px 8px; border-radius: 99px;
      font-size: 11px; font-weight: 600;
    }
    .badge-haiku  { background: rgba(52,211,153,.15); color: var(--haiku); }
    .badge-sonnet { background: rgba(96,165,250,.15); color: var(--sonnet); }
    .badge-opus   { background: rgba(192,132,252,.15); color: var(--opus); }
    .badge-exact    { background: rgba(251,191,36,.15); color: var(--hit); }
    .badge-semantic { background: rgba(251,191,36,.10); color: #f59e0b; }
    .badge-none     { background: rgba(255,255,255,.06); color: var(--muted); }
    .badge-yes  { background: rgba(248,113,113,.15); color: var(--red); }
    .badge-no   { background: rgba(255,255,255,.06); color: var(--muted); }

    .savings { color: var(--haiku); font-weight: 600; }
    .cost    { color: var(--muted); }

    #empty-state {
      text-align: center; padding: 40px; color: var(--muted);
      display: none;
    }

    /* ── Savings bar ── */
    .savings-bar-wrap { margin-top: 12px; }
    .savings-bar-track {
      height: 8px; background: rgba(255,255,255,.06);
      border-radius: 99px; overflow: hidden;
    }
    .savings-bar-fill {
      height: 100%; border-radius: 99px;
      background: linear-gradient(90deg, var(--haiku), var(--sonnet));
      transition: width .6s ease;
    }
    .savings-bar-labels { display: flex; justify-content: space-between; font-size: 11px; color: var(--muted); margin-top: 5px; }
  </style>
</head>
<body>

<header>
  <h1>Claude LLM <span>Gateway</span> — Dashboard</h1>
  <div>
    <span id="status-dot"></span>
    <span id="last-updated">Loading…</span>
  </div>
</header>

<main>

  <!-- KPIs -->
  <section>
    <h2>Overview</h2>
    <div class="kpi-grid">
      <div class="kpi blue">
        <div class="kpi-label">Total Requests</div>
        <div class="kpi-value" id="kpi-total">—</div>
        <div class="kpi-sub">since server start</div>
      </div>
      <div class="kpi yellow">
        <div class="kpi-label">Cache Hit Rate</div>
        <div class="kpi-value" id="kpi-cache">—</div>
        <div class="kpi-sub" id="kpi-cache-sub">exact + semantic</div>
      </div>
      <div class="kpi green">
        <div class="kpi-label">Total Saved</div>
        <div class="kpi-value" id="kpi-saved">—</div>
        <div class="kpi-sub" id="kpi-savings-rate">vs. all-Opus baseline</div>
      </div>
      <div class="kpi purple">
        <div class="kpi-label">Actual Cost</div>
        <div class="kpi-value" id="kpi-cost">—</div>
        <div class="kpi-sub">USD spent so far</div>
      </div>
      <div class="kpi red">
        <div class="kpi-label">Escalation Rate</div>
        <div class="kpi-value" id="kpi-escalation">—</div>
        <div class="kpi-sub">quality upgrades</div>
      </div>
    </div>

    <!-- Savings progress bar -->
    <div class="savings-bar-wrap" style="margin-top:16px;">
      <div class="savings-bar-track">
        <div class="savings-bar-fill" id="savings-bar" style="width:0%"></div>
      </div>
      <div class="savings-bar-labels">
        <span>Cost efficiency</span>
        <span id="savings-bar-label">—</span>
      </div>
    </div>
  </section>

  <!-- Charts -->
  <section>
    <h2>Breakdown</h2>
    <div class="chart-grid">

      <div class="chart-card">
        <h3>Model Distribution</h3>
        <div class="chart-wrap"><canvas id="chart-model"></canvas></div>
      </div>

      <div class="chart-card">
        <h3>Cache Breakdown</h3>
        <div class="chart-wrap"><canvas id="chart-cache"></canvas></div>
      </div>

      <div class="chart-card">
        <h3>Classifier Paths</h3>
        <div class="chart-wrap"><canvas id="chart-classifier"></canvas></div>
      </div>

    </div>
  </section>

  <!-- Recent requests -->
  <section>
    <h2>Recent Requests</h2>
    <div class="table-wrap">
      <div id="empty-state">No requests yet — send a query to see it here.</div>
      <table id="recent-table">
        <thead>
          <tr>
            <th>ID</th>
            <th>Model Used</th>
            <th>Cache</th>
            <th>Classifier</th>
            <th>Escalated</th>
            <th>Input</th>
            <th>Output</th>
            <th>Cost</th>
            <th>Saved</th>
            <th>Time</th>
          </tr>
        </thead>
        <tbody id="recent-body"></tbody>
      </table>
    </div>
  </section>

</main>

<script>
  // ── Chart instances ──────────────────────────────────────────────────────
  const CHART_DEFAULTS = {
    responsive: true,
    maintainAspectRatio: false,
    plugins: { legend: { labels: { color: '#8892a4', font: { size: 12 } } } },
  };

  const modelChart = new Chart(document.getElementById('chart-model'), {
    type: 'doughnut',
    data: { labels: [], datasets: [{ data: [], borderWidth: 0, hoverOffset: 6 }] },
    options: {
      ...CHART_DEFAULTS,
      cutout: '68%',
      plugins: {
        ...CHART_DEFAULTS.plugins,
        legend: { position: 'bottom', labels: { color: '#8892a4', font: { size: 11 }, padding: 14 } },
      },
    },
  });

  const cacheChart = new Chart(document.getElementById('chart-cache'), {
    type: 'bar',
    data: { labels: ['Exact Hit', 'Semantic Hit', 'Miss'], datasets: [{ data: [], borderRadius: 6, borderWidth: 0 }] },
    options: {
      ...CHART_DEFAULTS,
      scales: {
        x: { ticks: { color: '#8892a4' }, grid: { color: 'rgba(255,255,255,.04)' } },
        y: { ticks: { color: '#8892a4' }, grid: { color: 'rgba(255,255,255,.04)' }, beginAtZero: true },
      },
      plugins: { legend: { display: false } },
    },
  });

  const classifierChart = new Chart(document.getElementById('chart-classifier'), {
    type: 'bar',
    data: { labels: [], datasets: [{ data: [], borderRadius: 6, borderWidth: 0 }] },
    options: {
      ...CHART_DEFAULTS,
      indexAxis: 'y',
      scales: {
        x: { ticks: { color: '#8892a4' }, grid: { color: 'rgba(255,255,255,.04)' }, beginAtZero: true },
        y: { ticks: { color: '#8892a4' }, grid: { display: false } },
      },
      plugins: { legend: { display: false } },
    },
  });

  // ── Helpers ──────────────────────────────────────────────────────────────
  const $ = id => document.getElementById(id);
  const pct = v => (v * 100).toFixed(1) + '%';
  const usd = v => '$' + Number(v).toFixed(v < 0.01 ? 6 : 4);
  const shortModel = m => m.replace('claude-', '').replace('-20251001', '');

  const MODEL_COLORS = {
    'claude-haiku-4-5-20251001': '#34d399',
    'claude-sonnet-4-6':         '#60a5fa',
    'claude-opus-4-7':           '#c084fc',
  };

  function modelBadge(m) {
    const cls = m.includes('haiku') ? 'haiku' : m.includes('sonnet') ? 'sonnet' : 'opus';
    return `<span class="badge badge-${cls}">${shortModel(m)}</span>`;
  }
  function cacheBadge(c) {
    return `<span class="badge badge-${c || 'none'}">${c || 'none'}</span>`;
  }
  function boolBadge(v) {
    return `<span class="badge badge-${v ? 'yes' : 'no'}">${v ? 'yes' : 'no'}</span>`;
  }
  function timeAgo(ts) {
    const s = Math.round(Date.now() / 1000 - ts);
    if (s < 60) return s + 's ago';
    if (s < 3600) return Math.floor(s/60) + 'm ago';
    return Math.floor(s/3600) + 'h ago';
  }

  // ── Fetch & render ───────────────────────────────────────────────────────
  async function refresh() {
    try {
      const [summary, recent] = await Promise.all([
        fetch('/v1/metrics').then(r => r.json()),
        fetch('/v1/metrics/recent?n=20').then(r => r.json()),
      ]);

      // KPIs
      $('kpi-total').textContent = summary.total_requests ?? '0';
      $('kpi-cache').textContent = pct(summary.cache_hit_rate ?? 0);
      $('kpi-cache-sub').textContent =
        `exact: ${summary.cache_hits?.exact ?? 0}  semantic: ${summary.cache_hits?.semantic ?? 0}`;
      $('kpi-saved').textContent = usd(summary.total_saved_usd ?? 0);
      $('kpi-savings-rate').textContent = `${pct(summary.savings_rate ?? 0)} savings rate`;
      $('kpi-cost').textContent = usd(summary.total_cost_usd ?? 0);
      $('kpi-escalation').textContent = pct(summary.escalation_rate ?? 0);

      const sr = (summary.savings_rate ?? 0) * 100;
      $('savings-bar').style.width = sr.toFixed(1) + '%';
      $('savings-bar-label').textContent = sr.toFixed(1) + '% of baseline cost saved';

      // Model distribution chart
      const dist = summary.model_distribution ?? {};
      const total = summary.total_requests || 1;
      modelChart.data.labels = Object.keys(dist).map(shortModel);
      modelChart.data.datasets[0].data = Object.values(dist).map(r => Math.round(r * total));
      modelChart.data.datasets[0].backgroundColor = Object.keys(dist).map(k => MODEL_COLORS[k] || '#8892a4');
      modelChart.update();

      // Cache chart
      const miss = total - (summary.cache_hits?.total ?? 0);
      cacheChart.data.datasets[0].data = [
        summary.cache_hits?.exact ?? 0,
        summary.cache_hits?.semantic ?? 0,
        miss,
      ];
      cacheChart.data.datasets[0].backgroundColor = ['#fbbf24', '#f59e0b', 'rgba(255,255,255,.08)'];
      cacheChart.update();

      // Classifier chart
      const cp = summary.classifier_paths ?? {};
      classifierChart.data.labels = Object.keys(cp);
      classifierChart.data.datasets[0].data = Object.values(cp);
      classifierChart.data.datasets[0].backgroundColor = ['#60a5fa', '#34d399', '#c084fc', '#8892a4'];
      classifierChart.update();

      // Recent requests table
      const tbody = $('recent-body');
      if (!recent.length) {
        $('empty-state').style.display = 'block';
        $('recent-table').style.display = 'none';
      } else {
        $('empty-state').style.display = 'none';
        $('recent-table').style.display = 'table';
        tbody.innerHTML = [...recent].reverse().map(d => `
          <tr>
            <td style="font-family:monospace;font-size:11px;color:var(--muted)">${d.query_id}</td>
            <td>${modelBadge(d.routed_to || '—')}</td>
            <td>${cacheBadge(d.cache_type)}</td>
            <td><span style="color:var(--muted)">${d.classifier_path || '—'}</span></td>
            <td>${boolBadge(d.escalated)}</td>
            <td style="color:var(--muted)">${d.input_tokens}</td>
            <td style="color:var(--muted)">${d.output_tokens}</td>
            <td class="cost">${usd(d.actual_cost_usd)}</td>
            <td class="savings">${usd(d.saved_usd)}</td>
            <td style="color:var(--muted)">${timeAgo(d.timestamp)}</td>
          </tr>`).join('');
      }

      $('last-updated').textContent = 'Updated ' + new Date().toLocaleTimeString();
    } catch (e) {
      $('last-updated').textContent = 'Error fetching data';
      console.error(e);
    }
  }

  refresh();
  setInterval(refresh, 10_000);
</script>
</body>
</html>"""


def dashboard_html() -> Response:
    return Response(content=_HTML, media_type="text/html")
