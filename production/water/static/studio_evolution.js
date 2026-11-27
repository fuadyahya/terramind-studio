/* TerraMind Studio — Complete 13-Section Operational UI Controller
 * Sections: Overview · Topic Radar · Daily Queue · Production Monitor · Quality Center ·
 *           Final Library · Publishing Manager · Pub History · Google Resource Center ·
 *           Improvement Center · Analytics · System Health · Settings
 * Safety: NEVER auto-publishes; enforces human publication approval gate; never handles OAuth tokens in JS.
 */
(function () {
  'use strict';

  const SECTIONS = [
    { id: 'dashboard', label: 'Overview' },
    { id: 'radar', label: 'Topic Radar' },
    { id: 'daily_queue', label: 'Daily Queue' },
    { id: 'production', label: 'Production Monitor' },
    { id: 'quality_center', label: 'Quality Center' },
    { id: 'library', label: 'Final Library' },
    { id: 'publishing', label: 'Publishing Manager' },
    { id: 'history', label: 'Pub History' },
    { id: 'google_resources', label: 'Google Resources' },
    { id: 'improvement', label: 'Improvement Center' },
    { id: 'analytics', label: 'Analytics' },
    { id: 'system_health', label: 'System Health' },
    { id: 'settings', label: 'Settings' },
  ];

  const state = {
    activeSection: 'production',
    radarCategory: 'all',
    radarStatus: 'all',
    radarData: null,
    libQuery: '',
    libPillar: 'all',
    libProdStatus: 'ALL',
    libPubStatus: 'ALL',
    libEpisodes: [],
    pubJobId: '',
    pubPrep: null,
    pubSelectedPlatforms: new Set(),
    pubMode: 'NOW',
    historyPlatform: 'all',
    historyStatus: 'ALL',
    producingSuggestionId: null,
  };

  function esc(v) {
    return String(v == null ? '' : v)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  async function apiJson(url, opts) {
    const r = await fetch(url, opts);
    const data = await r.json().catch(() => ({}));
    return { ok: r.ok, status: r.status, data };
  }

  function badge(text, cls) {
    return `<span class="tm-badge ${esc(cls || text)}">${esc(text)}</span>`;
  }

  function mountShell() {
    const header = document.querySelector('header.topbar');
    const main = document.querySelector('main');
    if (!header || !main || document.getElementById('tm-nav-bar')) return;

    const nav = document.createElement('nav');
    nav.id = 'tm-nav-bar';
    nav.className = 'tm-nav-bar';
    nav.innerHTML = `<div class="tm-nav-inner" role="tablist">${SECTIONS.map(
      (s) =>
        `<button type="button" class="tm-nav-btn${s.id === state.activeSection ? ' active' : ''}" data-section="${s.id}" role="tab">${esc(s.label)}</button>`
    ).join('')}</div>`;
    header.insertAdjacentElement('afterend', nav);
    const syncTopOffset = () => {
      nav.style.setProperty('--tm-topbar-h', `${header.offsetHeight || 57}px`);
    };
    syncTopOffset();
    if (typeof ResizeObserver === 'function') {
      new ResizeObserver(syncTopOffset).observe(header);
    } else {
      window.addEventListener('resize', syncTopOffset);
    }

    const root = document.createElement('section');
    root.id = 'tm-evo-root';
    root.hidden = true;
    main.insertAdjacentElement('beforebegin', root);

    nav.addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-section]');
      if (!btn) return;
      switchSection(btn.dataset.section);
    });

    // Enhance existing Screening Room review panel with live Visual Uniqueness Audit card
    observeReviewForUniqueness();
  }

  function switchSection(sectionId, opts) {
    state.activeSection = sectionId;
    document.querySelectorAll('#tm-nav-bar .tm-nav-btn').forEach((b) => {
      b.classList.toggle('active', b.dataset.section === sectionId);
    });
    const main = document.querySelector('main');
    const root = document.getElementById('tm-evo-root');
    if (!main || !root) return;

    if (sectionId === 'production') {
      main.hidden = false;
      root.hidden = true;
      return;
    }
    main.hidden = true;
    root.hidden = false;
    if (sectionId === 'publishing' && opts && opts.jobId) {
      state.pubJobId = opts.jobId;
    }
    renderActiveSection();
  }
  window.switchStudioSection = switchSection;

  async function renderActiveSection() {
    const root = document.getElementById('tm-evo-root');
    if (!root) return;
    root.setAttribute('aria-busy', 'true');
    root.innerHTML = `<div class="tm-notice" role="status" aria-live="polite">Loading <strong>${esc((SECTIONS.find((s) => s.id === state.activeSection) || {}).label || state.activeSection)}</strong>…</div>`;
    try {
      if (state.activeSection === 'dashboard') return await renderDashboard(root);
      if (state.activeSection === 'radar') return await renderRadar(root);
      if (state.activeSection === 'daily_queue') return await renderDailyQueue(root);
      if (state.activeSection === 'quality_center') return await renderQualityCenter(root);
      if (state.activeSection === 'library') return await renderLibrary(root);
      if (state.activeSection === 'google_resources') return await renderGoogleResources(root);
      if (state.activeSection === 'improvement') return await renderImprovementCenter(root);
      if (state.activeSection === 'publishing') return await renderPublishing(root);
      if (state.activeSection === 'history') return await renderHistory(root);
      if (state.activeSection === 'analytics') return await renderAnalytics(root);
      if (state.activeSection === 'system_health') return await renderSystemHealth(root);
      if (state.activeSection === 'settings') return await renderSettings(root);
    } finally {
      root.setAttribute('aria-busy', 'false');
    }
  }

  // ------------------------------------------------------------------
  // Visual Uniqueness Panel Injection into Existing Screening Room
  // ------------------------------------------------------------------
  function observeReviewForUniqueness() {
    const revEl = document.getElementById('review');
    if (!revEl) return;
    let lastJob = null;
    const obs = new MutationObserver(() => {
      const sel = document.querySelector('#history .ep-item.selected a[data-job]');
      const jid = sel ? sel.dataset.job : null;
      if (!jid || jid === lastJob || revEl.querySelector('.tm-uniq-panel')) return;
      lastJob = jid;
      injectUniquenessPanel(revEl, jid);
    });
    obs.observe(revEl, { childList: true });
  }

  async function injectUniquenessPanel(container, jobId) {
    const res = await apiJson(`api/episodes/${encodeURIComponent(jobId)}/review`);
    if (!res.ok) return;
    const d = res.data || {};
    const panel = document.createElement('div');
    panel.className = 'tm-uniq-panel';

    const sections = [];

    // 1. Structured Failure & Evidence Gate Diagnostics
    const fd = d.failure_diagnostics;
    const evRec = d.evidence_recovery;
    const fc = d.fact_check || {};
    if (fd) {
      sections.push(`
        <div style="border:1px solid rgba(248,113,113,0.45);background:rgba(127,29,29,0.22);border-radius:10px;padding:12px;margin-bottom:10px">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
            <strong style="color:#fecaca">${fd.is_research_failure ? 'Research / Evidence Pipeline Stop' : 'Production Stage Failure'} (${esc(fd.failed_stage)})</strong>
            ${badge(fd.failure_category || 'FAILED', 'err')}
          </div>
          <div class="detail" style="color:#fee2e2;margin-top:6px">${esc(fd.actual_reason || '')}</div>
          ${(fd.missing_evidence || []).length ? `<div class="detail" style="margin-top:4px;color:#fde68a"><strong>Missing Evidence:</strong> ${esc(fd.missing_evidence.join(' '))}</div>` : ''}
          ${(fd.affected_claims || []).length ? `<div class="detail" style="margin-top:4px"><strong>Affected Claims (${fd.affected_claims.length}):</strong> ${esc(fd.affected_claims.slice(0, 3).join(' · '))}</div>` : ''}
          <div class="detail" style="margin-top:6px;color:#a7f3d0"><strong>Recommended Action:</strong> ${esc(fd.recommended_recovery_action || '')}</div>
          <div class="detail" style="margin-top:4px">Evidence Gate: <code>${esc(fd.evidence_gate_status || 'N/A')}</code> · Publication Status: <code>${esc(fd.publication_approval_status || 'N/A')}</code></div>
        </div>`);
    } else if (fc.evidence_gate_status || evRec) {
      sections.push(`
        <div style="margin-bottom:10px;padding-bottom:8px;border-bottom:1px solid #1c2936">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
            <strong style="color:#edf2f7">Evidence &amp; Verification Gate</strong>
            <div class="tm-pill-row">
              ${badge(fc.evidence_gate_status || 'CHECKED', String(fc.evidence_gate_status || '').startsWith('PASSED') ? 'ok' : 'warn')}
              ${badge(fc.publication_approval_status || 'PENDING_HUMAN_REVIEW', 'info')}
            </div>
          </div>
          ${evRec && evRec.triggered ? `<div class="detail" style="margin-top:6px;color:#5eead4">Bounded Evidence Recovery ran ${(evRec.attempts || []).length} step(s) — ${evRec.recovered ? 'Recovered usable scholarly evidence cleanly' : 'Stopped honestly without fabricating evidence'}.</div>` : ''}
        </div>`);
    }

    // 2. Strict 90-Second Duration Policy Telemetry (max_video_duration_seconds = 90)
    const dt = d.duration_telemetry;
    if (dt && (dt.final_mp4_seconds != null || dt.estimated_script_seconds != null)) {
      const hardLim = dt.max_video_duration_seconds || dt.hard_limit_seconds || 90;
      const within = dt.within_90s_limit !== undefined ? dt.within_90s_limit : dt.within_hard_limit;
      const limitLabel = within === true ? `≤ ${hardLim}s PASS` : within === false ? `> ${hardLim}s FAIL` : 'PENDING';
      const limitKind = within === true ? 'ok' : within === false ? 'err' : 'info';
      sections.push(`
        <div style="margin-bottom:10px;padding-bottom:8px;border-bottom:1px solid #1c2936">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
            <strong style="color:#edf2f7">90-Second Duration Policy Telemetry</strong>
            ${badge(limitLabel, limitKind)}
          </div>
          <div class="detail" style="margin-top:6px">
            Script Est.: <strong>${dt.estimated_script_seconds != null ? `${esc(dt.estimated_script_seconds)}s` : '—'}</strong> ·
            Narration Audio: <strong>${dt.actual_narration_seconds != null ? `${esc(dt.actual_narration_seconds)}s` : '—'}</strong> ·
            Storyboard Plan: <strong>${dt.planned_storyboard_seconds != null ? `${esc(dt.planned_storyboard_seconds)}s` : '—'}</strong> ·
            Final MP4: <strong>${dt.final_mp4_seconds != null ? `${esc(dt.final_mp4_seconds)}s` : '—'}</strong> /
            Hard Max: <strong>${esc(hardLim)}s</strong>
          </div>
        </div>`);
    }

    // 3. Narration Audio Listening Player & General-Audience Readability Review
    const takes = (d.narration_takes || []).filter((t) => t && t.exists && t.url);
    const nqa = d.narration_qa;
    const readRep = d.readability_report;
    if (takes.length || readRep) {
      sections.push(`
        <div style="margin-bottom:10px;padding-bottom:8px;border-bottom:1px solid #1c2936">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
            <strong style="color:#edf2f7">Storyteller Narration &amp; Audio Review</strong>
            <div class="tm-pill-row">
              ${readRep ? badge(`Readability: ${readRep.readability_grade} (${readRep.plain_language_score}/100)`, readRep.readability_grade === 'ACCESSIBLE' ? 'ok' : 'warn') : ''}
              ${nqa ? badge(nqa.passed ? 'Audio QC PASS' : 'Audio QC Review', nqa.passed ? 'ok' : 'warn') : ''}
            </div>
          </div>
          ${readRep ? `<div class="detail" style="margin-top:6px">Avg sentence: <strong>${esc(readRep.avg_sentence_words)} words</strong> · Cliché opening: <strong>${readRep.cliche_opening_detected ? 'Detected' : 'None'}</strong> · Unexplained jargon: <strong>${(readRep.unexplained_technical_terms || []).length}</strong></div>` : ''}
          ${nqa ? `<div class="detail" style="margin-top:4px">Pocket TTS (CPU): <code>--temperature</code>, <code>--eos-threshold</code>, <code>--frames-after-eos</code> · Loudness spread: <strong>${esc(nqa.loudness_spread_db)} dB</strong> · Clipping: <strong>${nqa.any_clipping ? 'Yes' : 'None'}</strong> · <em>Human listening check required before approval</em></div>` : ''}
          ${takes.length ? `
            <details style="margin-top:8px">
              <summary class="detail" style="cursor:pointer;color:#5eead4">Listen to Narration Takes (${takes.length} scene audio files)</summary>
              <div style="display:grid;gap:8px;margin-top:8px">
                ${takes.map((t) => `
                  <div style="background:rgba(15,23,42,0.55);border:1px solid #1c2936;border-radius:8px;padding:8px">
                    <div class="detail" style="margin-bottom:4px"><strong>Scene ${esc(t.scene_number)}</strong>${t.title ? ` — ${esc(t.title)}` : ''}</div>
                    <audio controls preload="none" src="${esc(t.url)}" style="width:100%;height:32px"></audio>
                  </div>`).join('')}
              </div>
            </details>` : ''}
        </div>`);
    }

    // 4. Visual Uniqueness Engine Audit (preserved Water 4.0 Evolution)
    const vua = d.visual_uniqueness_audit || (d.creative_qa && d.creative_qa.visual_uniqueness_audit);
    if (vua && vua.total_shots) {
      const pct = Math.round((vua.within_episode_composition_uniqueness || 0) * 100);
      const reuses = vua.legitimate_asset_reuses || {};
      const charReuses = Object.entries(reuses.characters || {}).map(([k, v]) => `${k} (${v}x)`).join(', ') || 'none';
      sections.push(`
        <div>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
            <strong style="color:#edf2f7">Visual Uniqueness Engine Audit</strong>
            ${badge(vua.audit_status || 'CHECKED', vua.audit_status === 'PASSED' ? 'ok' : 'warn')}
          </div>
          <div class="detail" style="margin-top:8px">
            Composition Uniqueness: <strong>${pct}%</strong> (${esc(vua.unique_compositions)}/${esc(vua.total_shots)} shots) ·
            Repeated Compositions: <strong>${esc(vua.scene_repetition_count)}</strong> ·
            Redesign Passes: <strong>${esc(vua.regeneration_passes || 0)}</strong> ·
            Verified on MP4: <strong>${vua.verified_on_encoded_mp4 ? 'Yes' : 'Pre-encode'}</strong>
          </div>
          <div class="detail" style="margin-top:4px">
            Legitimate Recurring Character Reuse: ${esc(charReuses)}
          </div>
          <div style="margin-top:10px">
            <button type="button" class="ghost tm-btn-sm" id="tm-jump-pub-btn">Open in Publishing Manager →</button>
          </div>
        </div>`);
    }

    if (!sections.length) return;
    panel.innerHTML = sections.join('');
    container.prepend(panel);
    const jump = panel.querySelector('#tm-jump-pub-btn');
    if (jump) jump.onclick = () => switchSection('publishing', { jobId });
  }

  // ------------------------------------------------------------------
  // 1. OVERVIEW (Studio Control Center)
  // ------------------------------------------------------------------
  async function renderDashboard(root) {
    const [res, ovRes] = await Promise.all([
      apiJson('api/evolution/dashboard'),
      apiJson('api/studio/overview'),
    ]);
    if (!res.ok) {
      root.innerHTML = `<div class="tm-notice err">Unable to load dashboard: ${esc(res.data.error || res.status)}</div>`;
      return;
    }
    const d = res.data;
    const ov = ovRes.ok ? ovRes.data : {};
    const c = d.counts || {};
    const bl = ov.active_baseline || {};
    const hr = ov.host_resources || {};
    const caps = d.hardware_capabilities || {};
    root.innerHTML = `
      <div class="tm-section-head">
        <div>
          <span class="eyebrow">TerraMind · Autonomous Educational Content Studio</span>
          <h1>Studio Overview</h1>
        </div>
        <div class="tm-pill-row">
          <button type="button" class="ghost" data-go="daily_queue">Daily Queue (${esc(ov.completed_today || 0)}/${esc(ov.daily_target || 3)})</button>
          <button type="button" class="ghost" data-go="google_resources">Google Resources ${ov.google_active_notifications ? `(${esc(ov.google_active_notifications)} alert)` : ''}</button>
          <button type="button" data-go="production">+ New Episode</button>
        </div>
      </div>
      <div class="tm-notice">
        <strong>Human-Approval Policy Active:</strong> Auto-publishing is permanently disabled (<code>auto_publish_allowed = false</code>).
        Human selection is mandatory for the 3 daily slots; mandatory Gemini scientific review is never silently bypassed.
        Active Baseline: <code>${esc(bl.version_id || 'v1.4.0')}</code> · System Health: <strong>${esc(ov.system_health_status || 'HEALTHY')}</strong> (${esc(hr.ram_available_mb || '—')} MB RAM free) · Local TZ: <strong>${esc(d.local_timezone)}</strong>.
      </div>
      <div class="tm-kpi-grid">
        <div class="tm-kpi"><div class="tm-kpi-label">Daily Target</div><div class="tm-kpi-val">${esc(ov.completed_today || 0)} / ${esc(ov.daily_target || 3)}</div><div class="tm-kpi-sub">Active renders: ${esc(ov.active_jobs || 0)} · Carryover: ${esc(ov.carryover_count || 0)}</div></div>
        <div class="tm-kpi"><div class="tm-kpi-label">QA Warnings &amp; Review</div><div class="tm-kpi-val">${esc(ov.qa_warnings || 0)}</div><div class="tm-kpi-sub">${esc(ov.human_review_queue || 0)} awaiting human review</div></div>
        <div class="tm-kpi"><div class="tm-kpi-label">Final Library</div><div class="tm-kpi-val">${esc(ov.final_library_count || c.verified_episodes || 0)}</div><div class="tm-kpi-sub">${esc(ov.publication_approved_count || 0)} publication-approved</div></div>
        <div class="tm-kpi"><div class="tm-kpi-label">Baseline &amp; Experiments</div><div class="tm-kpi-val">${esc(ov.active_experiments_count || 0)}</div><div class="tm-kpi-sub">${esc(bl.version_id || 'v1.4.0')}</div></div>
      </div>
      <div class="tm-grid-2">
        <div class="tm-card">
          <h2><span>Recent Episodes</span><div class="tm-pill-row"><button type="button" class="ghost tm-btn-sm" data-go="quality_center">Quality Center</button><button type="button" class="ghost tm-btn-sm" data-go="library">Final Library</button></div></h2>
          ${(d.recent_episodes || []).slice(0, 6).map((ep) => `
            <div style="display:flex;justify-content:space-between;gap:10px;padding:9px 0;border-bottom:1px solid #1c2936">
              <div>
                <strong style="color:#edf2f7">${esc(ep.topic || ep.job_id)}</strong>
                <div class="detail">${esc(ep.pillar)} · ${esc(ep.renderer)} ${ep.within_episode_composition_uniqueness != null ? `· ${Math.round(ep.within_episode_composition_uniqueness * 100)}% unique` : ''}</div>
              </div>
              <div class="tm-pill-row">
                ${badge(ep.status, ep.status === 'VERIFIED' ? 'ok' : 'warn')}
                ${badge(ep.publication_status, ep.publication_status === 'PUBLISHED' ? 'ok' : 'info')}
              </div>
            </div>`).join('') || '<p class="muted">No episodes yet.</p>'}
        </div>
        <div class="tm-card">
          <h2><span>Top Topic Radar Suggestions</span><button type="button" class="ghost tm-btn-sm" data-go="radar">Open Radar</button></h2>
          ${((d.radar && d.radar.top_suggestions) || []).map((s) => `
            <div style="display:flex;justify-content:space-between;gap:10px;padding:9px 0;border-bottom:1px solid #1c2936">
              <div>
                <strong style="color:#edf2f7">${esc(s.title)}</strong>
                <div class="detail">${esc(s.category)} · Score ${esc(s.overall_score)} · Visual ${esc(s.visual_potential)}</div>
              </div>
              ${badge(s.status)}
            </div>`).join('') || '<p class="muted">No suggestions loaded.</p>'}
        </div>
      </div>
      <div class="tm-card">
        <h2><span>Platform Connection Readiness &amp; Hardware Audit</span><button type="button" class="ghost tm-btn-sm" data-go="settings">Manage Connections</button></h2>
        <div class="tm-pill-row" style="margin-bottom:10px">
          ${(d.platforms || []).map((p) => `${badge(`${p.display_name}: ${(p.account && p.account.connection_status) || 'DISCONNECTED'}`, (p.account && p.account.connection_status) === 'CONNECTED' ? 'ok' : 'info')}`).join('')}
        </div>
        <div class="detail">
          Layer 3 AI Illustration Mode: <strong>${esc(caps.active_layer3_mode || 'procedural_asset_fallback')}</strong> ·
          RAM: ${esc(caps.total_ram_gb || '?')} GiB · NVIDIA GPU: ${caps.has_nvidia_gpu ? 'Yes' : 'No'} ·
          Cloud/Paid Image APIs: <strong>Disabled</strong>
        </div>
      </div>`;
    root.querySelectorAll('[data-go]').forEach((el) => {
      el.onclick = () => switchSection(el.dataset.go);
    });
  }

  // ------------------------------------------------------------------
  // 3. TOPIC RADAR
  // ------------------------------------------------------------------
  async function renderRadar(root) {
    const qs = new URLSearchParams();
    if (state.radarCategory && state.radarCategory !== 'all') qs.set('category', state.radarCategory);
    if (state.radarStatus && state.radarStatus !== 'all') qs.set('status', state.radarStatus);
    const res = await apiJson(`api/radar/suggestions?${qs.toString()}`);
    if (!res.ok) {
      root.innerHTML = `<div class="tm-notice err">Topic Radar unavailable: ${esc(res.data.error || res.status)}</div>`;
      return;
    }
    state.radarData = res.data;
    const cats = res.data.categories || [];
    const items = res.data.suggestions || [];

    const latestRefresh = res.data.latest_refresh || null;
    const refreshBanner = state.radarNoticeHtml || (latestRefresh ? `<div class="tm-notice"><strong>Latest Refresh:</strong> <code>${esc(latestRefresh.status || 'UNKNOWN')}</code> · Selected: <strong>${esc(latestRefresh.saved_count ?? latestRefresh.selected_count ?? 0)}</strong> · Generated: ${esc(latestRefresh.completed_at || latestRefresh.requested_at || latestRefresh.created_at || 'n/a')}${latestRefresh.error_message ? ` · ${esc(latestRefresh.error_message)}` : ''}</div>` : '');

    root.innerHTML = `
      <div class="tm-section-head">
        <div>
          <span class="eyebrow">Feature B · Topic Discovery &amp; Editorial Evaluation</span>
          <h1>Topic Radar</h1>
        </div>
        <div class="tm-pill-row">
          <button type="button" class="ghost" id="tm-radar-refresh-cat">${state.radarCategory === 'all' ? 'Refresh All 6 Pillars' : `Refresh ${esc(state.radarCategory)}`}</button>
          <button type="button" id="tm-radar-refresh-all">Generate Fresh Batch (30)</button>
        </div>
      </div>
      <div class="tm-notice">
        <strong>Transparent Scoring:</strong> Weighted across Visual Potential, Source Quality, Novelty, Educational Value, Production Feasibility, and Historical Distinctness across all 6 pillars (<code>Science</code>, <code>History</code>, <code>Space</code>, <code>Psychology</code>, <code>Phenomena</code>, <code>Story</code>).
        <strong>Discovery:</strong> Queries live sources (OpenAlex, Crossref, Wikipedia) and deduplicates semantically before suggesting.
        <strong>One-Click Produce</strong> runs the normal TerraMind pipeline and <strong>never publishes automatically</strong>.
      </div>
      <div class="tm-toolbar">
        <div class="tm-pill-row">
          <button type="button" class="ghost tm-btn-sm ${state.radarCategory === 'all' ? 'active' : ''}" data-rcat="all">All (${items.length})</button>
          ${cats.map((c) => `<button type="button" class="ghost tm-btn-sm ${state.radarCategory === c.key ? 'active' : ''}" data-rcat="${esc(c.key)}">${esc(c.label)} (${esc(c.active_count)})</button>`).join('')}
        </div>
        <select id="tm-radar-status">
          <option value="all" ${state.radarStatus === 'all' ? 'selected' : ''}>All active statuses</option>
          <option value="SUGGESTED" ${state.radarStatus === 'SUGGESTED' ? 'selected' : ''}>Suggested</option>
          <option value="SAVED" ${state.radarStatus === 'SAVED' ? 'selected' : ''}>Saved</option>
          <option value="PRODUCING" ${state.radarStatus === 'PRODUCING' ? 'selected' : ''}>Producing</option>
          <option value="PRODUCED" ${state.radarStatus === 'PRODUCED' ? 'selected' : ''}>Produced</option>
          <option value="REJECTED" ${state.radarStatus === 'REJECTED' ? 'selected' : ''}>Rejected</option>
        </select>
        <label class="chk" style="margin-left:auto"><input type="checkbox" id="tm-radar-demo"> Demo mode (offline test)</label>
      </div>
      <div id="tm-radar-msg">${refreshBanner}</div>
      <div class="tm-grid-3">
        ${items.map((s) => renderRadarCard(s)).join('') || '<div class="tm-card"><p class="muted">No topic suggestions match this filter.</p></div>'}
      </div>`;

    root.querySelectorAll('[data-rcat]').forEach((b) => {
      b.onclick = () => { state.radarCategory = b.dataset.rcat; renderRadar(root); };
    });
    const stSel = root.querySelector('#tm-radar-status');
    if (stSel) stSel.onchange = () => { state.radarStatus = stSel.value; renderRadar(root); };

    const doRefresh = async (cat) => {
      const msg = root.querySelector('#tm-radar-msg');
      const rAllBtn = root.querySelector('#tm-radar-refresh-all');
      const rCatBtn = root.querySelector('#tm-radar-refresh-cat');
      if (rAllBtn) rAllBtn.disabled = true;
      if (rCatBtn) rCatBtn.disabled = true;
      if (msg) msg.innerHTML = '<div class="tm-notice">Discovering fresh non-duplicate topics from live sources…</div>';
      const reqId = `ui_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
      const r = await apiJson('api/radar/refresh', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ category: cat || 'all', refresh_request_id: reqId, live_discovery: true }),
      });
      if (rAllBtn) rAllBtn.disabled = false;
      if (rCatBtn) rCatBtn.disabled = false;
      if (!r.ok) {
        state.radarNoticeHtml = `<div class="tm-notice err">${esc(r.data.error || 'Refresh failed')} <button type="button" class="ghost tm-btn-sm" id="tm-radar-retry">Retry</button></div>`;
        if (msg) {
          msg.innerHTML = state.radarNoticeHtml;
          const retryBtn = root.querySelector('#tm-radar-retry');
          if (retryBtn) retryBtn.onclick = () => doRefresh(cat);
        }
        return;
      }
      const st = r.data.status || 'SUCCESS';
      if (st === 'NO_NEW_QUALIFIED_TOPICS') {
        state.radarNoticeHtml = `<div class="tm-notice"><strong>NO_NEW_QUALIFIED_TOPICS:</strong> ${esc(r.data.message || 'All discovered candidates were already covered or rejected.')}</div>`;
      } else if (st === 'ERROR') {
        state.radarNoticeHtml = `<div class="tm-notice err"><strong>Refresh Error:</strong> ${esc(r.data.error_message || 'Discovery failed')} <button type="button" class="ghost tm-btn-sm" id="tm-radar-retry">Retry</button></div>`;
      } else if (r.data.fallback_used) {
        state.radarNoticeHtml = `<div class="tm-notice"><strong>Refreshed (${esc(r.data.selected_count || 0)} topics)</strong> using curated reserve fallback (live sources partial/unavailable). Deduplicated: ${esc(r.data.dedup_rejected_count || 0)}.</div>`;
      } else {
        state.radarNoticeHtml = `<div class="tm-notice"><strong>Refreshed (${esc(r.data.selected_count || 0)} fresh topics)</strong> · Discovered: ${esc(r.data.discovered_count || 0)} · Deduplicated: ${esc(r.data.dedup_rejected_count || 0)}.</div>`;
      }
      await renderRadar(root);
      const retryAfter = root.querySelector('#tm-radar-retry');
      if (retryAfter) retryAfter.onclick = () => doRefresh(cat);
    };
    const rAll = root.querySelector('#tm-radar-refresh-all');
    if (rAll) rAll.onclick = () => doRefresh('all');
    const rCat = root.querySelector('#tm-radar-refresh-cat');
    if (rCat) rCat.onclick = () => doRefresh(state.radarCategory);

    root.querySelectorAll('[data-rstatus]').forEach((btn) => {
      btn.onclick = async () => {
        if (btn.dataset.rstatus === 'REJECTED' && !window.confirm('Reject this topic suggestion so it is excluded from active Radar cards?')) return;
        btn.disabled = true;
        await apiJson(`api/radar/suggestions/${encodeURIComponent(btn.dataset.sid)}/status`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ status: btn.dataset.rstatus }),
        });
        renderRadar(root);
      };
    });

    root.querySelectorAll('[data-rproduce]').forEach((btn) => {
      btn.onclick = async () => {
        const sid = btn.dataset.rproduce;
        if (state.producingSuggestionId === sid) return;
        state.producingSuggestionId = sid;
        btn.disabled = true;
        btn.textContent = 'Starting…';
        const demoChk = root.querySelector('#tm-radar-demo');
        const r = await apiJson(`api/radar/suggestions/${encodeURIComponent(sid)}/produce`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ demo: !!(demoChk && demoChk.checked), voice_backend: 'pocket_tts' }),
        });
        state.producingSuggestionId = null;
        const msg = root.querySelector('#tm-radar-msg');
        if (!r.ok) {
          btn.disabled = false;
          btn.textContent = 'Produce';
          if (msg) msg.innerHTML = `<div class="tm-notice err">${esc(r.data.error || 'Could not start production')} ${(r.data.blockers || []).join('; ')}</div>`;
          return;
        }
        // Switch straight into the Production Screening Room to track live progress!
        switchSection('production');
        if (typeof window.startTracking === 'function') {
          window.startTracking(r.data.job_id);
        } else if (typeof window.loadHistory === 'function') {
          window.loadHistory();
        }
      };
    });

    root.querySelectorAll('[data-rqueue-title]').forEach((btn) => {
      btn.onclick = async () => {
        const approver = (window.prompt('Enter your reviewer name to approve adding this topic to the Daily Queue:', 'Studio Editor') || '').trim();
        if (!approver) return;
        const msg = root.querySelector('#tm-radar-msg');
        const r = await apiJson('api/studio/daily-queue/enqueue', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            topic: btn.dataset.rqueueTitle,
            pillar: btn.dataset.rqueueCat,
            suggestion_id: btn.dataset.rqueueSid,
            approved_by: approver,
          }),
        });
        if (!r.ok) {
          if (msg) msg.innerHTML = `<div class="tm-notice err">${esc(r.data.error || 'Could not enqueue topic')}</div>`;
          return;
        }
        if (msg) msg.innerHTML = `<div class="tm-notice">Approved by <strong>${esc(approver)}</strong> and added to <strong>Daily Queue Slot ${esc(r.data.item.slot_number)}</strong>.</div>`;
      };
    });
  }

  function renderRadarCard(s) {
    const bd = s.score_breakdown || {};
    const canProduce = s.status === 'SUGGESTED' || s.status === 'SAVED';
    return `
      <article class="tm-card" style="display:flex;flex-direction:column;justify-content:space-between">
        <div>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
            ${badge(s.category, 'info')}
            <div class="tm-pill-row">
              ${badge(`Score ${s.overall_score}`, 'ok')}
              ${badge(s.status)}
            </div>
          </div>
          <div class="tm-card-title">${esc(s.title)}</div>
          <p class="detail" style="color:#edf2f7;margin-bottom:6px"><em>"${esc(s.hook)}"</em></p>
          <p class="detail">${esc(s.synopsis)}</p>
          <p class="detail" style="margin-top:6px"><strong style="color:#5eead4">Why it works:</strong> ${esc(s.why_interesting)}</p>
          <p class="detail" style="margin-top:4px"><strong style="color:#fbbf24">Visual Angle:</strong> ${esc(s.narrative_angle)}</p>
          <div style="margin:10px 0">
            <div class="detail">Visual Potential: <strong>${esc(s.visual_potential)}/100</strong> · Novelty: <strong>${esc(s.novelty_score)}/100</strong> · ≤90s Fit: <strong>${esc((bd.production_feasibility && bd.production_feasibility.duration_90s_feasibility) || (bd.production_feasibility && bd.production_feasibility.score) || 90)}/100</strong></div>
            ${s.recommended_duration_seconds || s.suggested_visual_treatment ? `<div class="detail" style="margin-top:4px">${s.recommended_duration_seconds ? `Est. Duration: <strong>${esc(s.recommended_duration_seconds)}s</strong>` : ''}${s.audience_interest_estimate ? ` · Audience Fit: <strong>${esc(s.audience_interest_estimate)}/100</strong>` : ''}${s.suggested_visual_treatment ? ` · Mix: <strong>${esc(s.suggested_visual_treatment)}</strong>` : ''}</div>` : ''}
            <div class="tm-score-bar"><div class="tm-score-fill" style="width:${Math.min(100, Math.round(s.overall_score || 0))}%"></div></div>
          </div>
          <details style="margin:8px 0">
            <summary class="detail" style="cursor:pointer;color:#5eead4">Score Breakdown &amp; Sources (${(s.source_refs || []).length})</summary>
            <div class="detail" style="margin-top:6px">
              ${Object.entries(bd).map(([k, v]) => `<div>• <strong>${esc(k)}</strong>: ${v.available ? `${esc(v.score)} (w=${esc(v.effective_weight)})` : badge('UNAVAILABLE', 'warn')} — ${esc(v.reason || '')}</div>`).join('')}
              <div style="margin-top:6px"><strong>References:</strong> ${esc((s.source_refs || []).join(' · '))}</div>
            </div>
          </details>
        </div>
        <div class="tm-pill-row" style="margin-top:10px;padding-top:10px;border-top:1px solid #1c2936">
          <button type="button" class="tm-btn-sm" data-rproduce="${esc(s.suggestion_id)}" ${canProduce ? '' : 'disabled'}>${s.status === 'PRODUCING' ? 'Producing…' : s.status === 'PRODUCED' ? 'Produced' : 'One-Click Produce'}</button>
          <button type="button" class="ghost tm-btn-sm" data-rqueue-title="${esc(s.title)}" data-rqueue-cat="${esc(s.category)}" data-rqueue-sid="${esc(s.suggestion_id)}" ${canProduce ? '' : 'disabled'}>+ Daily Queue</button>
          <button type="button" class="ghost tm-btn-sm" data-sid="${esc(s.suggestion_id)}" data-rstatus="${s.status === 'SAVED' ? 'SUGGESTED' : 'SAVED'}">${s.status === 'SAVED' ? 'Unsave' : 'Save'}</button>
          <button type="button" class="ghost tm-btn-sm" data-sid="${esc(s.suggestion_id)}" data-rstatus="REJECTED">Reject</button>
        </div>
      </article>`;
  }

  // ------------------------------------------------------------------
  // 4. PRODUCTION LIBRARY
  // ------------------------------------------------------------------
  async function renderLibrary(root) {
    const qs = new URLSearchParams();
    if (state.libQuery) qs.set('q', state.libQuery);
    if (state.libPillar !== 'all') qs.set('pillar', state.libPillar);
    if (state.libProdStatus !== 'ALL') qs.set('production_status', state.libProdStatus);
    if (state.libPubStatus !== 'ALL') qs.set('publication_status', state.libPubStatus);
    const res = await apiJson(`api/library/episodes?${qs.toString()}`);
    const eps = (res.ok && res.data.episodes) || [];
    state.libEpisodes = eps;

    root.innerHTML = `
      <div class="tm-section-head">
        <div>
          <span class="eyebrow">Feature D · Episode Asset &amp; Audit Repository</span>
          <h1>Production Library (${eps.length})</h1>
        </div>
      </div>
      <div class="tm-toolbar">
        <input type="text" id="tm-lib-q" placeholder="Search topic, job ID, pillar…" value="${esc(state.libQuery)}" style="min-width:260px">
        <select id="tm-lib-pillar">
          <option value="all">All Categories</option>
          ${['science', 'history', 'space', 'psychology', 'phenomena', 'story'].map((p) => `<option value="${p}" ${state.libPillar === p ? 'selected' : ''}>${p}</option>`).join('')}
        </select>
        <select id="tm-lib-prod">
          <option value="ALL">All Production Statuses</option>
          ${['VERIFIED', 'RUNNING', 'FAILED'].map((s) => `<option value="${s}" ${state.libProdStatus === s ? 'selected' : ''}>${s}</option>`).join('')}
        </select>
        <select id="tm-lib-pub">
          <option value="ALL">All Publication Statuses</option>
          ${['NOT_PUBLISHED', 'READY_TO_PUBLISH', 'SCHEDULED', 'PUBLISHED', 'REQUIRES_MANUAL_ACTION', 'FAILED'].map((s) => `<option value="${s}" ${state.libPubStatus === s ? 'selected' : ''}>${s}</option>`).join('')}
        </select>
      </div>
      <div class="tm-card" style="overflow-x:auto">
        <table class="tm-table">
          <thead><tr><th>Episode</th><th>Pillar &amp; Renderer</th><th>QA &amp; Visual Uniqueness</th><th>Approval</th><th>Distribution</th><th>Actions</th></tr></thead>
          <tbody>
            ${eps.map((ep) => `
              <tr>
                <td>
                  <strong style="color:#edf2f7">${esc(ep.topic || ep.job_id)}</strong>
                  <div class="detail">${esc(ep.job_id)} · ${ep.duration_seconds ? `${ep.duration_seconds}s` : '—'} · ${esc(ep.production_mode || '')}</div>
                </td>
                <td>${badge(ep.pillar || '?', 'info')}<div class="detail" style="margin-top:4px">${esc(ep.renderer || '')}${ep.total_shots ? ` · ${ep.total_shots} shots` : ''}</div></td>
                <td>
                  ${badge(`Tech: ${ep.technical_qa}`, ep.technical_qa === 'PASSED' ? 'ok' : 'warn')}
                  ${badge(`Creative: ${ep.creative_qa_status || ep.creative_qa}`, (ep.creative_qa_status || ep.creative_qa) === 'PASSED' ? 'ok' : 'warn')}
                  ${ep.post_script_fact_check_status ? badge(`Script FC: ${ep.post_script_fact_check_status}`, ep.post_script_fact_check_status === 'PASS' ? 'ok' : 'warn') : ''}
                  ${ep.story_qa_status ? badge(`Story QA: ${ep.story_qa_status}`, ep.story_qa_status === 'PASS' ? 'ok' : 'warn') : ''}
                  ${ep.visual_mode_ratio && ep.visual_mode_ratio.ratio_2d != null ? `<div class="detail" style="margin-top:4px">Mix: <strong>${Math.round(ep.visual_mode_ratio.ratio_2d * 100)}% 2D / ${Math.round((ep.visual_mode_ratio.ratio_3d || 0) * 100)}% 3D</strong></div>` : ''}
                  ${ep.within_episode_composition_uniqueness != null ? `<div class="detail" style="margin-top:4px">Uniqueness: <strong>${Math.round(ep.within_episode_composition_uniqueness * 100)}%</strong> (repeats: ${esc(ep.scene_repetition_count)})</div>` : ''}
                </td>
                <td>${badge(ep.approval_status || 'PENDING', ep.publication_approved ? 'ok' : 'warn')}</td>
                <td>
                  ${badge(ep.publication_status)}
                  <div class="detail" style="margin-top:4px">${Object.entries(ep.platform_statuses || {}).map(([p, s]) => `${p}: ${s}`).join(' · ') || 'Not dispatched'}</div>
                </td>
                <td>
                  <div class="tm-pill-row">
                    <button type="button" class="ghost tm-btn-sm" data-open-prod="${esc(ep.job_id)}">Inspect</button>
                    <button type="button" class="tm-btn-sm" data-open-pub="${esc(ep.job_id)}">Publish / Schedule</button>
                    ${ep.download_url ? `<a class="ghost tm-btn-sm" href="${esc(ep.download_url)}">MP4</a>` : ''}
                  </div>
                </td>
              </tr>`).join('') || '<tr><td colspan="6" class="muted">No episodes match the current filters.</td></tr>'}
          </tbody>
        </table>
      </div>`;

    let timer = null;
    root.querySelector('#tm-lib-q').oninput = (e) => {
      state.libQuery = e.target.value;
      clearTimeout(timer);
      timer = setTimeout(() => renderLibrary(root), 220);
    };
    root.querySelector('#tm-lib-pillar').onchange = (e) => { state.libPillar = e.target.value; renderLibrary(root); };
    root.querySelector('#tm-lib-prod').onchange = (e) => { state.libProdStatus = e.target.value; renderLibrary(root); };
    root.querySelector('#tm-lib-pub').onchange = (e) => { state.libPubStatus = e.target.value; renderLibrary(root); };
    root.querySelectorAll('[data-open-pub]').forEach((b) => {
      b.onclick = () => switchSection('publishing', { jobId: b.dataset.openPub });
    });
    root.querySelectorAll('[data-open-prod]').forEach((b) => {
      b.onclick = () => {
        switchSection('production');
        const link = document.querySelector(`#history a[data-job="${CSS.escape(b.dataset.openProd)}"]`);
        if (link) link.click();
      };
    });
  }

  // ------------------------------------------------------------------
  // 5. MULTI-PLATFORM PUBLISHING MANAGER
  // ------------------------------------------------------------------
  async function renderPublishing(root) {
    const libRes = await apiJson('api/library/episodes');
    const eps = (libRes.ok && libRes.data.episodes) || [];
    if (!state.pubJobId && eps.length) {
      const approved = eps.find((e) => e.publication_approved) || eps[0];
      state.pubJobId = approved.job_id;
    }
    if (!state.pubJobId) {
      root.innerHTML = '<div class="tm-card"><p class="muted">No episodes available yet. Produce an episode first.</p></div>';
      return;
    }
    const prepRes = await apiJson(`api/distribution/prepare/${encodeURIComponent(state.pubJobId)}`);
    if (!prepRes.ok) {
      root.innerHTML = `<div class="tm-notice err">Failed to load publishing workspace: ${esc(prepRes.data.error || prepRes.status)}</div>`;
      return;
    }
    const prep = prepRes.data;
    state.pubPrep = prep;
    const platKeys = ['youtube_shorts', 'tiktok', 'facebook_reels', 'instagram_reels', 'x'];
    const localDefault = (prep.local_time_now || '').slice(0, 16);

    root.innerHTML = `
      <div class="tm-section-head">
        <div>
          <span class="eyebrow">Feature C · Multi-Platform Distribution Workspace</span>
          <h1>Publishing Manager</h1>
        </div>
        <div class="tm-pill-row">
          <select id="tm-pub-ep-select" style="min-width:300px">
            ${eps.map((e) => `<option value="${esc(e.job_id)}" ${e.job_id === state.pubJobId ? 'selected' : ''}>${esc(e.topic || e.job_id)} ${e.publication_approved ? '✓ Approved' : '(Needs Approval)'}</option>`).join('')}
          </select>
        </div>
      </div>

      ${prep.human_publication_approved
        ? `<div class="tm-notice"><strong>Human Publication Approval Verified:</strong> Approved by <strong>${esc(prep.approval && prep.approval.reviewer)}</strong>. Nothing is published until you select platforms and click Dispatch below.</div>`
        : `<div class="tm-notice err"><strong>Human Approval Required Before Publishing:</strong> This episode does not yet have an APPROVED <code>publication</code> gate decision. Review and approve it in the <strong>Production</strong> Screening Room first (auto-publishing is permanently disabled). <button type="button" class="ghost tm-btn-sm" id="tm-go-approve" style="margin-left:8px">Open Screening Room</button></div>`}

      <div class="tm-card">
        <h2><span>1. Select Target Platforms &amp; Customize Metadata</span><small>Master MP4 stays untouched</small></h2>
        ${platKeys.map((pk) => renderPlatformEditorCard(prep.platforms[pk])).join('')}
      </div>

      <div class="tm-card">
        <h2><span>2. Dispatch Mode &amp; Human Confirmation</span><small>Timezone: ${esc(prep.local_timezone)}</small></h2>
        <div class="tm-toolbar">
          <label class="chk"><input type="radio" name="tm-pub-mode" value="NOW" ${state.pubMode === 'NOW' ? 'checked' : ''}> Publish Now</label>
          <label class="chk"><input type="radio" name="tm-pub-mode" value="SCHEDULED" ${state.pubMode === 'SCHEDULED' ? 'checked' : ''}> Schedule (Local Timezone)</label>
          <label class="chk"><input type="radio" name="tm-pub-mode" value="MANUAL" ${state.pubMode === 'MANUAL' ? 'checked' : ''}> Prepare Manual Fallback Package</label>
        </div>
        <div class="tm-toolbar">
          <div id="tm-sched-wrap" style="${state.pubMode === 'SCHEDULED' ? '' : 'display:none'}">
            <label class="tm-field-label">Scheduled Local Date &amp; Time (${esc(prep.local_timezone)})</label>
            <input type="datetime-local" id="tm-sched-dt" value="${esc(localDefault)}">
          </div>
          <div>
            <label class="tm-field-label">Human Reviewer Confirmation Name *</label>
            <input type="text" id="tm-pub-reviewer" placeholder="Enter your name to confirm" value="${esc((prep.approval && prep.approval.reviewer) || '')}">
          </div>
          <div style="align-self:flex-end">
            <button type="button" id="tm-pub-dispatch" ${prep.human_publication_approved ? '' : 'disabled'}>Confirm &amp; Dispatch Selected Platforms</button>
          </div>
        </div>
        <div id="tm-pub-result"></div>
      </div>`;

    const epSel = root.querySelector('#tm-pub-ep-select');
    if (epSel) epSel.onchange = () => { state.pubJobId = epSel.value; state.pubSelectedPlatforms.clear(); renderPublishing(root); };

    const goApprove = root.querySelector('#tm-go-approve');
    if (goApprove) goApprove.onclick = () => {
      switchSection('production');
      const link = document.querySelector(`#history a[data-job="${CSS.escape(state.pubJobId)}"]`);
      if (link) link.click();
    };

    root.querySelectorAll('input[name="tm-pub-mode"]').forEach((r) => {
      r.onchange = () => {
        state.pubMode = r.value;
        const sw = root.querySelector('#tm-sched-wrap');
        if (sw) sw.style.display = state.pubMode === 'SCHEDULED' ? '' : 'none';
      };
    });

    root.querySelectorAll('[data-plat-chk]').forEach((chk) => {
      chk.onchange = () => {
        const pk = chk.dataset.platChk;
        if (chk.checked) state.pubSelectedPlatforms.add(pk);
        else state.pubSelectedPlatforms.delete(pk);
        chk.closest('.tm-plat-card').classList.toggle('selected', chk.checked);
      };
    });

    const dispBtn = root.querySelector('#tm-pub-dispatch');
    if (dispBtn) {
      dispBtn.onclick = async () => {
        const selected = Array.from(root.querySelectorAll('[data-plat-chk]:checked')).map((el) => el.dataset.platChk);
        const reviewer = (root.querySelector('#tm-pub-reviewer').value || '').trim();
        const outBox = root.querySelector('#tm-pub-result');
        if (!selected.length) {
          outBox.innerHTML = '<div class="tm-notice warn">Select at least one platform checkbox above.</div>';
          return;
        }
        if (!reviewer) {
          outBox.innerHTML = '<div class="tm-notice warn">Enter your reviewer name to confirm publishing.</div>';
          return;
        }
        const metaByPlat = {};
        const costAck = [];
        selected.forEach((pk) => {
          const card = root.querySelector(`.tm-plat-card[data-plat="${pk}"]`);
          const titleEl = card.querySelector('[data-field="title"]');
          const capEl = card.querySelector('[data-field="caption"]');
          const visEl = card.querySelector('[data-field="visibility"]');
          const opts = {};
          const modeEl = card.querySelector('[data-opt="post_mode"]');
          if (modeEl) opts.post_mode = modeEl.value;
          const aiEl = card.querySelector('[data-opt="ai_generated_disclosure"]');
          if (aiEl) opts.ai_generated_disclosure = aiEl.checked;
          const stagEl = card.querySelector('[data-opt="staged_video_url"]');
          if (stagEl && stagEl.value.trim()) opts.staged_video_url = stagEl.value.trim();
          const xCostEl = card.querySelector('[data-opt="cost_acknowledged"]');
          if (xCostEl && xCostEl.checked) costAck.push(pk);
          metaByPlat[pk] = {
            title: titleEl ? titleEl.value : '',
            caption: capEl ? capEl.value : '',
            description: capEl ? capEl.value : '',
            visibility: visEl ? visEl.value : '',
            platform_options: opts,
          };
        });
        dispBtn.disabled = true;
        outBox.innerHTML = '<div class="tm-notice">Dispatching selected platforms independently…</div>';
        const schedInput = root.querySelector('#tm-sched-dt');
        const res = await apiJson('api/distribution/dispatch', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            job_id: state.pubJobId,
            reviewer,
            mode: state.pubMode,
            platforms: selected,
            metadata_by_platform: metaByPlat,
            scheduled_for_local: state.pubMode === 'SCHEDULED' && schedInput ? schedInput.value : null,
            cost_acknowledged_platforms: costAck,
            idempotency_token: `ui_${Date.now()}`,
          }),
        });
        dispBtn.disabled = false;
        if (!res.ok) {
          outBox.innerHTML = `<div class="tm-notice err">${esc(res.data.error || `HTTP ${res.status}`)}</div>`;
          return;
        }
        const results = res.data.results || {};
        outBox.innerHTML = `<div class="tm-notice"><strong>Dispatch Completed:</strong></div>` +
          Object.entries(results).map(([pk, pj]) => `
            <div class="tm-plat-card" style="margin-top:8px">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
                <strong>${esc(pk)}</strong>
                ${badge(pj.status)}
              </div>
              ${pj.error_message ? `<div class="detail" style="color:#fde68a;margin-top:4px">${esc(pj.error_message)}</div>` : ''}
              ${pj.external_post_url ? `<div class="detail" style="margin-top:4px"><a href="${esc(pj.external_post_url)}" target="_blank" rel="noopener">${esc(pj.external_post_url)}</a></div>` : ''}
              ${pj.status === 'REQUIRES_MANUAL_ACTION' && pj.manual_instructions ? `
                <div class="detail" style="margin-top:6px">
                  Prepared file: <code>${esc(pj.manual_instructions.prepared_video_path || pj.export_file_path || '')}</code> ·
                  <a href="${esc(pj.manual_instructions.destination_url || '#')}" target="_blank" rel="noopener">Open Official Uploader ↗</a>
                </div>` : ''}
            </div>`).join('');
      };
    }
  }

  function renderPlatformEditorCard(p) {
    if (!p) return '';
    const pk = p.platform;
    const acc = p.account || {};
    const m = p.metadata || {};
    const val = p.validation || {};
    const checked = state.pubSelectedPlatforms.has(pk);
    const visOptions = m.allowed_visibilities || ['private', 'public'];
    return `
      <div class="tm-plat-card${checked ? ' selected' : ''}" data-plat="${esc(pk)}">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
          <label class="chk" style="font-weight:700;color:#edf2f7">
            <input type="checkbox" data-plat-chk="${esc(pk)}" ${checked ? 'checked' : ''}>
            ${esc(p.display_name)}
          </label>
          <div class="tm-pill-row">
            ${badge(acc.connection_status || 'DISCONNECTED')}
            ${badge(val.valid ? 'MEDIA OK' : 'CHECK MEDIA', val.valid ? 'ok' : 'err')}
            ${p.latest_publication ? badge(`Last: ${p.latest_publication.status}`, p.latest_publication.status) : ''}
          </div>
        </div>
        ${(val.warnings || []).map((w) => `<div class="detail" style="color:#fde68a;margin-top:5px">⚠ ${esc(w)}</div>`).join('')}
        ${(val.errors || []).map((e) => `<div class="detail" style="color:#f87171;margin-top:5px">✖ ${esc(e)}</div>`).join('')}
        <div class="detail" style="margin-top:5px">${esc(m.policy_notice || '')}</div>
        ${m.cost_warning ? `<div class="tm-notice warn" style="margin:8px 0 4px">${esc(m.cost_warning)}<label class="chk" style="margin-top:6px"><input type="checkbox" data-opt="cost_acknowledged"> I acknowledge X API v2 pay-per-use credit charges for API posting</label></div>` : ''}
        <div class="tm-grid-2" style="margin-top:8px">
          ${pk !== 'instagram_reels' && pk !== 'x' ? `
            <div>
              <label class="tm-field-label">Title</label>
              <input type="text" data-field="title" value="${esc(m.title || '')}">
            </div>` : ''}
          <div>
            <label class="tm-field-label">Visibility / Privacy ${pk === 'tiktok' ? '(Explicit User Selection Required)' : ''}</label>
            <select data-field="visibility">
              ${pk === 'tiktok' ? '<option value="">— Select privacy level (required for Direct Post) —</option>' : ''}
              ${visOptions.map((v) => `<option value="${esc(v)}" ${m.visibility === v ? 'selected' : ''}>${esc(v)}</option>`).join('')}
            </select>
          </div>
        </div>
        <label class="tm-field-label">Caption / Description ${pk === 'x' ? '(Max 280 chars)' : ''}</label>
        <textarea data-field="caption">${esc(m.caption || m.description || '')}</textarea>
        ${pk === 'tiktok' ? `
          <div class="tm-toolbar" style="margin-top:8px;margin-bottom:0">
            <select data-opt="post_mode">
              <option value="inbox_draft" selected>TikTok Inbox Draft (video.upload — recommended)</option>
              <option value="direct_post">TikTok Direct Post (video.publish — requires audit)</option>
            </select>
            <label class="chk"><input type="checkbox" data-opt="ai_generated_disclosure" checked> Disclose AI-assisted media</label>
          </div>` : ''}
        ${pk === 'instagram_reels' ? `
          <label class="tm-field-label">Optional Opt-In Public HTTPS Staged Video URL (leave blank for Manual Fallback)</label>
          <input type="text" data-opt="staged_video_url" placeholder="https://your-staging-host/video.mp4 (disabled by default)">` : ''}
      </div>`;
  }

  // ------------------------------------------------------------------
  // 6. PUBLICATION HISTORY & SCHEDULE
  // ------------------------------------------------------------------
  async function renderHistory(root) {
    const qs = new URLSearchParams();
    if (state.historyPlatform !== 'all') qs.set('platform', state.historyPlatform);
    if (state.historyStatus !== 'ALL') qs.set('status', state.historyStatus);
    const res = await apiJson(`api/distribution/jobs?${qs.toString()}`);
    const jobs = (res.ok && res.data.jobs) || [];

    root.innerHTML = `
      <div class="tm-section-head">
        <div>
          <span class="eyebrow">Audit Trail &amp; Persistent Local Schedule</span>
          <h1>Publication History (${jobs.length})</h1>
        </div>
      </div>
      <div class="tm-toolbar">
        <select id="tm-h-plat">
          <option value="all">All Platforms</option>
          ${['youtube_shorts', 'tiktok', 'facebook_reels', 'instagram_reels', 'x'].map((p) => `<option value="${p}" ${state.historyPlatform === p ? 'selected' : ''}>${p}</option>`).join('')}
        </select>
        <select id="tm-h-st">
          <option value="ALL">All Statuses</option>
          ${['SCHEDULED', 'UPLOADING', 'PUBLISHED', 'FAILED', 'REQUIRES_MANUAL_ACTION', 'CANCELLED'].map((s) => `<option value="${s}" ${state.historyStatus === s ? 'selected' : ''}>${s}</option>`).join('')}
        </select>
      </div>
      <div class="tm-card" style="overflow-x:auto">
        <table class="tm-table">
          <thead><tr><th>Episode &amp; Platform</th><th>Status &amp; Mode</th><th>Schedule / Timestamp</th><th>Approved By &amp; Output</th><th>Actions</th></tr></thead>
          <tbody>
            ${jobs.map((j) => `
              <tr>
                <td><strong>${esc(j.job_id)}</strong><div class="detail">${esc(j.platform)} · ${esc(j.export_profile || '')}</div></td>
                <td>${badge(j.status)} <span class="detail">${esc(j.mode)}</span>${j.error_message ? `<div class="detail" style="color:#fde68a;margin-top:4px">${esc(j.error_message)}</div>` : ''}</td>
                <td class="detail">
                  ${j.scheduled_for_local ? `Scheduled: ${esc(j.scheduled_for_local)} (${esc(j.local_timezone || '')})` : ''}
                  ${j.published_at ? `<div>Published: ${esc(j.published_at)}</div>` : `<div>Created: ${esc(j.created_at)}</div>`}
                </td>
                <td class="detail">
                  By: <strong>${esc(j.human_approved_by || '?')}</strong>
                  ${j.external_post_url ? `<div><a href="${esc(j.external_post_url)}" target="_blank" rel="noopener">${esc(j.external_post_url)}</a></div>` : ''}
                </td>
                <td>
                  <div class="tm-pill-row">
                    ${j.status === 'SCHEDULED' ? `<button type="button" class="ghost tm-btn-sm" data-cancel="${esc(j.pub_job_id)}">Cancel</button>` : ''}
                    ${(j.status === 'FAILED' || j.status === 'REQUIRES_MANUAL_ACTION') ? `<button type="button" class="ghost tm-btn-sm" data-retry="${esc(j.pub_job_id)}">Retry</button>` : ''}
                    ${j.status === 'REQUIRES_MANUAL_ACTION' ? `<button type="button" class="tm-btn-sm" data-manconfirm="${esc(j.pub_job_id)}">Mark Manually Published</button>` : ''}
                  </div>
                </td>
              </tr>`).join('') || '<tr><td colspan="5" class="muted">No publication jobs recorded yet.</td></tr>'}
          </tbody>
        </table>
      </div>`;

    root.querySelector('#tm-h-plat').onchange = (e) => { state.historyPlatform = e.target.value; renderHistory(root); };
    root.querySelector('#tm-h-st').onchange = (e) => { state.historyStatus = e.target.value; renderHistory(root); };
    root.querySelectorAll('[data-cancel]').forEach((b) => {
      b.onclick = async () => {
        if (!window.confirm(`Cancel scheduled publication job ${b.dataset.cancel}?`)) return;
        await apiJson(`api/distribution/jobs/${encodeURIComponent(b.dataset.cancel)}/cancel`, { method: 'POST' });
        renderHistory(root);
      };
    });
    root.querySelectorAll('[data-retry]').forEach((b) => {
      b.onclick = async () => {
        if (!window.confirm(`Retry publication job ${b.dataset.retry}?`)) return;
        b.disabled = true;
        await apiJson(`api/distribution/jobs/${encodeURIComponent(b.dataset.retry)}/retry`, { method: 'POST' });
        renderHistory(root);
      };
    });
    root.querySelectorAll('[data-manconfirm]').forEach((b) => {
      b.onclick = async () => {
        const url = window.prompt('Enter the live published post URL (optional):', '') || '';
        await apiJson(`api/distribution/jobs/${encodeURIComponent(b.dataset.manconfirm)}/manual-complete`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ external_post_url: url }),
        });
        renderHistory(root);
      };
    });
  }

  // ------------------------------------------------------------------
  // 7. ANALYTICS (Honest Telemetry)
  // ------------------------------------------------------------------
  async function renderAnalytics(root) {
    const res = await apiJson('api/distribution/analytics');
    if (!res.ok) {
      root.innerHTML = `<div class="tm-notice err">Analytics unavailable: ${esc(res.data.error || res.status)}</div>`;
      return;
    }
    const d = res.data;
    const plats = Object.values(d.platforms || {});
    root.innerHTML = `
      <div class="tm-section-head">
        <div>
          <span class="eyebrow">Feature E · Honest Cross-Platform Telemetry</span>
          <h1>Performance Analytics</h1>
        </div>
      </div>
      <div class="tm-notice">${esc(d.honest_telemetry_notice || '')}</div>
      <div class="tm-grid-3">
        ${plats.map((p) => `
          <div class="tm-card">
            <div style="display:flex;justify-content:space-between;align-items:center">
              <strong>${esc(p.display_name)}</strong>
              ${badge(p.availability_status, p.availability_status === 'AVAILABLE' ? 'ok' : 'warn')}
            </div>
            <div class="detail" style="margin-top:8px">Connection: ${esc(p.connection_status)} · Published Posts: <strong>${esc(p.published_count)}</strong></div>
            <div class="detail" style="margin-top:6px">
              Views: <strong>${p.total_views != null ? esc(p.total_views) : 'Unavailable'}</strong> ·
              Likes: <strong>${p.total_likes != null ? esc(p.total_likes) : 'Unavailable'}</strong> ·
              Comments: <strong>${p.total_comments != null ? esc(p.total_comments) : 'Unavailable'}</strong> ·
              Shares: <strong>${p.total_shares != null ? esc(p.total_shares) : 'Unavailable'}</strong>
            </div>
            <div class="detail" style="margin-top:4px">Last synced: ${esc(p.last_collected_at || 'Never synced')}</div>
          </div>`).join('')}
      </div>`;
  }

  // ------------------------------------------------------------------
  // 8. SETTINGS & ACCOUNT CONNECTIONS
  // ------------------------------------------------------------------
  async function renderSettings(root) {
    const res = await apiJson('api/distribution/platforms');
    if (!res.ok) {
      root.innerHTML = `<div class="tm-notice err">Unable to load platform settings: ${esc(res.data.error || res.status)}</div>`;
      return;
    }
    const plats = res.data.platforms || [];
    const caps = res.data.layer3_ai_capabilities || {};
    root.innerHTML = `
      <div class="tm-section-head">
        <div>
          <span class="eyebrow">Encrypted Local Vault · Official OAuth 2.0</span>
          <h1>Account Connections &amp; Studio Settings</h1>
        </div>
      </div>
      <div class="tm-notice">
        <strong>Security Guarantee:</strong> OAuth tokens are encrypted locally with PBKDF2-HMAC-SHA256 + Encrypt-then-MAC and never sent to browser JavaScript.
        All 5 platforms support official API connections (1 account per platform) plus zero-cost Manual Fallback.
      </div>
      <div id="tm-set-msg"></div>
      <div class="tm-grid-2">
        ${plats.map((p) => {
          const acc = p.account || {};
          const cap = p.capabilities || {};
          const isConn = acc.connection_status === 'CONNECTED';
          return `
            <div class="tm-card">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
                <strong style="font-size:16px">${esc(p.display_name)}</strong>
                ${badge(acc.connection_status || 'DISCONNECTED')}
              </div>
              <div class="detail" style="margin-top:6px"><strong>Official API:</strong> ${esc(cap.official_api || '')}</div>
              <div class="detail" style="margin-top:4px"><strong>Cost / Policy:</strong> ${esc(cap.cost_model || '')}</div>
              ${cap.missing_env_vars && cap.missing_env_vars.length
                ? `<div class="detail" style="color:#fde68a;margin-top:6px">Missing <code>.env</code> keys for OAuth: <code>${esc(cap.missing_env_vars.join(', '))}</code> (Manual Fallback still ready).</div>`
                : `<div class="detail" style="color:#4ade80;margin-top:6px">OAuth client credentials configured in environment.</div>`}
              ${acc.account_handle ? `<div class="detail" style="margin-top:4px">Connected Account: <strong>${esc(acc.account_handle)}</strong> (${esc(acc.account_type || '')})</div>` : ''}
              <div class="tm-pill-row" style="margin-top:12px">
                <button type="button" class="tm-btn-sm" data-oauth="${esc(p.platform)}">${isConn ? 'Reconnect OAuth' : 'Connect Account'}</button>
                <button type="button" class="ghost tm-btn-sm" data-chk="${esc(p.platform)}">Check Status</button>
                ${isConn ? `<button type="button" class="ghost tm-btn-sm" data-disc="${esc(p.platform)}">Disconnect</button>` : ''}
              </div>
            </div>`;
        }).join('')}
      </div>
      <div class="tm-card">
        <h2><span>Visual Uniqueness Engine — Layer 3 Hardware Capabilities</span></h2>
        <div class="detail">${esc(caps.assessment || '')}</div>
        <div class="detail" style="margin-top:6px">
          Active Mode: <strong>${esc(caps.active_layer3_mode)}</strong> ·
          Total RAM: ${esc(caps.total_ram_gb)} GiB ·
          NVIDIA GPU: ${caps.has_nvidia_gpu ? 'Yes' : 'No'} ·
          Local Diffusers Feasible: ${caps.local_diffusion_feasible ? 'Yes' : 'No'} ·
          Cloud Image APIs Enabled: <strong>No</strong>
        </div>
      </div>`;

    const msgBox = root.querySelector('#tm-set-msg');
    root.querySelectorAll('[data-oauth]').forEach((b) => {
      b.onclick = async () => {
        const r = await apiJson(`api/distribution/oauth/${encodeURIComponent(b.dataset.oauth)}/start`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({}),
        });
        if (!r.ok || !r.data.auth_url) {
          msgBox.innerHTML = `<div class="tm-notice warn">${esc(r.data.message || r.data.error || 'OAuth credentials not configured in .env')}</div>`;
          return;
        }
        window.open(r.data.auth_url, '_blank', 'noopener');
        msgBox.innerHTML = `<div class="tm-notice">Opened official OAuth consent page for <strong>${esc(b.dataset.oauth)}</strong>.</div>`;
      };
    });
    root.querySelectorAll('[data-chk]').forEach((b) => {
      b.onclick = async () => {
        const r = await apiJson(`api/distribution/accounts/${encodeURIComponent(b.dataset.chk)}/check`, { method: 'POST' });
        msgBox.innerHTML = `<div class="tm-notice">${esc(b.dataset.chk)}: ${esc((r.data.account && r.data.account.connection_status) || r.data.status || 'checked')}</div>`;
        renderSettings(root);
      };
    });
    root.querySelectorAll('[data-disc]').forEach((b) => {
      b.onclick = async () => {
        if (!window.confirm(`Disconnect OAuth account for ${b.dataset.disc}?`)) return;
        await apiJson(`api/distribution/accounts/${encodeURIComponent(b.dataset.disc)}/disconnect`, { method: 'POST' });
        renderSettings(root);
      };
    });
  }

  // ------------------------------------------------------------------
  // 9. DAILY QUEUE (3 Fixed Human-Approved Daily Production Slots)
  // ------------------------------------------------------------------
  async function renderDailyQueue(root) {
    const res = await apiJson('api/studio/daily-queue');
    if (!res.ok) {
      root.innerHTML = `<div class="tm-notice err">Daily Queue unavailable: ${esc(res.data.error || res.status)}</div>`;
      return;
    }
    const b = res.data;
    const slots = b.slots || [];
    const carry = b.carryover || [];
    root.innerHTML = `
      <div class="tm-section-head">
        <div>
          <span class="eyebrow">Continuous Orchestration · ${esc(b.queue_date)} (${esc(b.timezone)})</span>
          <h1>Daily Production Queue (${esc(b.completed_today)} / ${esc(b.daily_target)})</h1>
        </div>
        <div class="tm-pill-row">
          <button type="button" class="ghost" id="tm-dq-recover">Check Restart Recovery</button>
          <button type="button" class="ghost" data-go="radar">Pick from Topic Radar</button>
        </div>
      </div>
      <div class="tm-notice">
        <strong>Human Editorial Control:</strong> Exactly <strong>3 fixed daily slots</strong>. Unapproved topics are NEVER autonomously substituted for rejected, failed, or empty slots.
        Render Slot: <strong>${b.render_slot_available ? 'AVAILABLE (1 active render max)' : 'BUSY / RESOURCE PRESSURE'}</strong>.
      </div>
      <div id="tm-dq-msg"></div>
      <div class="tm-grid-3">
        ${slots.map((s) => `
          <div class="tm-card">
            <div style="display:flex;justify-content:space-between;align-items:center">
              <strong>Slot ${esc(s.slot_number)} of 3</strong>
              ${badge(s.status || 'EMPTY', s.status === 'COMPLETED' ? 'ok' : s.status === 'FAILED' ? 'err' : 'info')}
            </div>
            ${s.topic ? `
              <div class="tm-card-title" style="margin-top:8px">${esc(s.topic)}</div>
              <div class="detail">Pillar: <strong>${esc(s.pillar)}</strong> · Approved by: <strong>${esc(s.approved_by)}</strong></div>
              ${s.checkpoint_stage ? `<div class="detail">Last checkpoint: <code>${esc(s.checkpoint_stage)}</code> · Retries: ${esc(s.retry_count || 0)}/${esc(s.max_retries || 2)}</div>` : ''}
              ${s.last_error ? `<div class="detail" style="color:#fde68a;margin-top:4px">${esc(s.last_error)}</div>` : ''}
              <div class="tm-pill-row" style="margin-top:10px">
                <button type="button" class="ghost tm-btn-sm" data-dq-cancel="${esc(s.queue_id)}">Cancel Slot</button>
              </div>
            ` : `<p class="detail" style="margin-top:10px">Empty — awaiting human-approved topic selection.</p>`}
          </div>`).join('')}
      </div>
      <div class="tm-card">
        <h2><span>Approve &amp; Enqueue Topic Manually</span><small>Mandatory human sign-off</small></h2>
        <div class="tm-grid-3">
          <input type="text" id="tm-dq-topic" placeholder="Educational question (e.g. Why Does Ice Float?)">
          <select id="tm-dq-pillar">
            <option value="science">Science</option>
            <option value="history">History</option>
            <option value="space">Space</option>
            <option value="psychology">Psychology</option>
            <option value="phenomena">Phenomena</option>
            <option value="story">Story</option>
          </select>
          <input type="text" id="tm-dq-approver" placeholder="Approver name (required)">
        </div>
        <div style="margin-top:10px"><button type="button" id="tm-dq-add">Approve &amp; Add to Daily Queue</button></div>
      </div>
      ${carry.length ? `
        <div class="tm-card">
          <h2><span>Carryover / Waiting Items (${carry.length})</span></h2>
          ${carry.map((c) => `<div class="detail" style="padding:6px 0;border-bottom:1px solid #1c2936"><strong>${esc(c.queue_date)}</strong> · ${esc(c.topic)} · ${badge(c.status)} ${c.last_error ? `· ${esc(c.last_error)}` : ''}</div>`).join('')}
        </div>` : ''}`;

    root.querySelectorAll('[data-go]').forEach((el) => { el.onclick = () => switchSection(el.dataset.go); });
    const recBtn = root.querySelector('#tm-dq-recover');
    if (recBtn) recBtn.onclick = async () => {
      const r = await apiJson('api/studio/daily-queue/recover', { method: 'POST' });
      root.querySelector('#tm-dq-msg').innerHTML = `<div class="tm-notice">Restart recovery scan complete: <strong>${esc(r.data.recovered_count || 0)}</strong> interrupted job(s) moved safely to RECOVERABLE.</div>`;
      if (r.data.recovered_count) renderDailyQueue(root);
    };
    const addBtn = root.querySelector('#tm-dq-add');
    if (addBtn) addBtn.onclick = async () => {
      const r = await apiJson('api/studio/daily-queue/enqueue', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          topic: (root.querySelector('#tm-dq-topic').value || '').trim(),
          pillar: root.querySelector('#tm-dq-pillar').value,
          approved_by: (root.querySelector('#tm-dq-approver').value || '').trim(),
        }),
      });
      if (!r.ok) {
        root.querySelector('#tm-dq-msg').innerHTML = `<div class="tm-notice err">${esc(r.data.error || 'Could not enqueue')}</div>`;
        return;
      }
      renderDailyQueue(root);
    };
    root.querySelectorAll('[data-dq-cancel]').forEach((b) => {
      b.onclick = async () => {
        if (!window.confirm(`Cancel Daily Queue slot ${b.dataset.dqCancel}? Empty slots are never filled automatically without human approval.`)) return;
        await apiJson(`api/studio/daily-queue/${encodeURIComponent(b.dataset.dqCancel)}/cancel`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
        renderDailyQueue(root);
      };
    });
  }

  // ------------------------------------------------------------------
  // 10. QUALITY CENTER (6-Domain Scientific, Creative & Monetization QA)
  // ------------------------------------------------------------------
  async function renderQualityCenter(root) {
    const res = await apiJson('api/studio/quality-center');
    if (!res.ok) {
      root.innerHTML = `<div class="tm-notice err">Quality Center unavailable: ${esc(res.data.error || res.status)}</div>`;
      return;
    }
    const eps = res.data.episodes || [];
    root.innerHTML = `
      <div class="tm-section-head">
        <div>
          <span class="eyebrow">6-Domain Quality &amp; Monetization Intelligence</span>
          <h1>Quality Center (${eps.length})</h1>
        </div>
      </div>
      <div class="tm-notice">
        <strong>Hard Gates Enforced:</strong> Scientific Accuracy (including independent Gemini review) and Technical Quality (<=90.00s hard max) are hard gates.
        Monetization Readiness (<code>MONETIZATION_READY | REVIEW_REQUIRED | BLOCKED | UNKNOWN</code>) is tracked separately from Production QA and Publication Approval (never claims guaranteed monetization).
      </div>
      <div id="tm-qc-msg"></div>
      ${eps.map((ep) => {
        const q = ep.quality || {};
        const doms = q.domains || {};
        const mon = ep.monetization || {};
        const grev = ep.gemini_review || {};
        return `
          <div class="tm-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
              <div>
                <strong style="color:#edf2f7;font-size:15px">${esc(ep.topic)}</strong>
                <div class="detail"><code>${esc(ep.job_id)}</code> · Routing: <strong>${esc(q.routing)}</strong></div>
              </div>
              <div class="tm-pill-row">
                ${badge(`Overall: ${q.overall_status} (${q.overall_score})`, q.overall_status === 'PASS' ? 'ok' : q.overall_status === 'FAIL' ? 'err' : 'warn')}
                ${badge(`Gemini: ${grev.status || 'NOT_RUN'}`, grev.status === 'PASSED' ? 'ok' : 'warn')}
                ${badge(`Monetization: ${mon.readiness_status || 'UNKNOWN'}`, mon.readiness_status === 'MONETIZATION_READY' ? 'ok' : mon.readiness_status === 'BLOCKED' ? 'err' : 'warn')}
              </div>
            </div>
            <div class="tm-grid-3" style="margin-top:10px">
              ${Object.entries(doms).map(([dk, dv]) => `
                <div style="background:rgba(15,23,42,0.5);border:1px solid #1c2936;border-radius:8px;padding:8px">
                  <div style="display:flex;justify-content:space-between;gap:6px">
                    <strong style="font-size:12px">${esc(dk.replace(/_/g, ' ').toUpperCase())}</strong>
                    ${badge(dv.status, dv.status === 'PASS' ? 'ok' : dv.status === 'FAIL' ? 'err' : 'warn')}
                  </div>
                  <div class="detail" style="margin-top:4px">${esc(dv.rationale || '')}</div>
                </div>`).join('')}
            </div>
            <div class="tm-pill-row" style="margin-top:10px">
              <button type="button" class="ghost tm-btn-sm" data-run-grev="${esc(ep.job_id)}">Run Independent Gemini Review</button>
              <button type="button" class="ghost tm-btn-sm" data-run-mon="${esc(ep.job_id)}">Refresh Monetization &amp; Rights Audit</button>
            </div>
          </div>`;
      }).join('')}`;

    root.querySelectorAll('[data-run-grev]').forEach((b) => {
      b.onclick = async () => {
        b.disabled = true;
        const r = await apiJson(`api/studio/episodes/${encodeURIComponent(b.dataset.runGrev)}/gemini-review`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ force: true }),
        });
        const rev = r.data.review || {};
        root.querySelector('#tm-qc-msg').innerHTML = `<div class="tm-notice">Gemini Scientific Review (${esc(b.dataset.runGrev)}): <strong>${esc(rev.status || 'ERROR')}</strong> — ${esc((rev.issues || [])[0] || 'Completed.')}</div>`;
        renderQualityCenter(root);
      };
    });
    root.querySelectorAll('[data-run-mon]').forEach((b) => {
      b.onclick = async () => {
        b.disabled = true;
        await apiJson(`api/studio/episodes/${encodeURIComponent(b.dataset.runMon)}/monetization-audit`, { method: 'POST' });
        renderQualityCenter(root);
      };
    });
  }

  // ------------------------------------------------------------------
  // 11. GOOGLE RESOURCE CENTER (Provider Registry, Quota & Reset Monitor)
  // ------------------------------------------------------------------
  async function renderGoogleResources(root) {
    const res = await apiJson('api/studio/google-resources');
    if (!res.ok) {
      root.innerHTML = `<div class="tm-notice err">Google Resource Center unavailable: ${esc(res.data.error || res.status)}</div>`;
      return;
    }
    const d = res.data;
    const provs = d.providers || [];
    const notifs = d.notifications || [];
    root.innerHTML = `
      <div class="tm-section-head">
        <div>
          <span class="eyebrow">Google AI Ecosystem · Quota &amp; Reset Monitor (${esc(d.timezone)})</span>
          <h1>Google Resource Center</h1>
        </div>
        <div class="tm-pill-row">
          <button type="button" class="ghost" id="tm-gr-flow-brief">+ Flow Scene Brief</button>
          <button type="button" class="ghost" id="tm-gr-nlm-exp">Export NotebookLM Pack</button>
          <button type="button" class="ghost" id="tm-gr-colab-nb">Generate Colab .ipynb</button>
        </div>
      </div>
      <div class="tm-notice">
        <strong>Strict Honesty Policy:</strong> TerraMind never fabricates remaining credits or reset timestamps, never activates paid API billing automatically, and never uses unofficial browser/cookie auth bypasses.
        Unknown reset times display <em>"Reset time unavailable from provider."</em>
      </div>
      <div id="tm-gr-msg"></div>
      ${notifs.length ? `
        <div class="tm-card">
          <h2><span>Persistent Provider Notifications (${notifs.length})</span></h2>
          ${notifs.map((n) => `
            <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:8px 0;border-bottom:1px solid #1c2936">
              <div>
                ${badge(n.notification_type, n.severity === 'error' ? 'err' : 'warn')}
                <strong>${esc(n.provider_id)}</strong> (${esc(n.capability)}) — ${esc(n.reason)}
                <div class="detail">Detected: ${esc(n.detected_at)} · Reset: ${esc((n.expected_reset && n.expected_reset.human_countdown) || 'Reset time unavailable from provider.')} · Action: ${esc(n.recommended_action)}</div>
              </div>
              <button type="button" class="ghost tm-btn-sm" data-ack-ntf="${esc(n.notification_id)}">Acknowledge</button>
            </div>`).join('')}
        </div>` : ''}
      <div class="tm-grid-2">
        ${provs.map((p) => {
          const rst = p.reset || {};
          const stCls = p.connection_status === 'AVAILABLE' ? 'ok' : (p.connection_status === 'EXHAUSTED' || p.connection_status === 'AUTH_REQUIRED') ? 'err' : 'warn';
          return `
            <div class="tm-card">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
                <strong style="font-size:15px;color:#edf2f7">${esc(p.product_name)}</strong>
                <div class="tm-pill-row">
                  ${badge(p.connection_status, stCls)}
                  ${badge(p.integration_type, 'info')}
                </div>
              </div>
              <div class="detail" style="margin-top:6px">
                Quota Source: <code>${esc(p.quota_source)}</code> ·
                Usage: <strong>${esc(p.usage_count)} ${esc(p.quota_unit)}</strong> (${esc(p.usage_tokens)} tokens) ·
                Remaining: <strong>${p.remaining_quota != null ? `${esc(p.remaining_quota)} / ${esc(p.quota_limit)}` : 'Unknown'}</strong>
              </div>
              <div class="detail" style="margin-top:4px">
                Reset (${esc(rst.timezone || d.timezone)}): <strong>${esc(rst.reset_at_local || 'Reset time unavailable from provider.')}</strong> ·
                Countdown: <strong>${esc(rst.human_countdown || 'Reset time unavailable from provider.')}</strong>
              </div>
              <div class="detail" style="margin-top:4px">
                Billing: <code>${esc(p.billing_status)}</code> · Est. Cost: <strong>$${esc(p.estimated_cost_usd)}</strong> · Freshness: <code>${esc(p.data_freshness)}</code>
              </div>
              <div class="detail" style="margin-top:4px"><strong>Auth:</strong> ${esc(p.auth_requirements || '')}</div>
              <div class="detail" style="margin-top:4px"><strong>Fallback:</strong> ${esc(p.fallback_behavior || '')}</div>
              ${p.last_error ? `<div class="detail" style="color:#fde68a;margin-top:4px"><strong>Last Error:</strong> ${esc(p.last_error)}</div>` : ''}
              <div class="tm-pill-row" style="margin-top:10px">
                <button type="button" class="tm-btn-sm" data-gr-refresh="${esc(p.provider_id)}">Refresh Status</button>
                <button type="button" class="ghost tm-btn-sm" data-gr-budget="${esc(p.provider_id)}">Configure Budget</button>
                ${p.official_url ? `<a class="ghost tm-btn-sm" style="text-decoration:none;padding:6px 10px;border:1px solid #2b3f52;border-radius:7px;color:#edf2f7;font-size:12px" href="${esc(p.official_url)}" target="_blank" rel="noopener">Open Official Service ↗</a>` : ''}
              </div>
            </div>`;
        }).join('')}
      </div>`;

    const msg = root.querySelector('#tm-gr-msg');
    root.querySelectorAll('[data-gr-refresh]').forEach((b) => {
      b.onclick = async () => {
        b.disabled = true;
        const r = await apiJson(`api/studio/google-resources/${encodeURIComponent(b.dataset.grRefresh)}/refresh`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ live_probe: true }),
        });
        if (msg) msg.innerHTML = `<div class="tm-notice">Refreshed <strong>${esc(b.dataset.grRefresh)}</strong>: status <code>${esc((r.data.provider || {}).connection_status || 'UPDATED')}</code>.</div>`;
        renderGoogleResources(root);
      };
    });
    root.querySelectorAll('[data-gr-budget]').forEach((b) => {
      b.onclick = async () => {
        const limStr = window.prompt(`Configure user daily/monthly quota limit for ${b.dataset.grBudget} (e.g. 500):`, '500');
        if (!limStr) return;
        const lim = parseFloat(limStr);
        if (!Number.isFinite(lim) || lim <= 0) return;
        await apiJson(`api/studio/google-resources/${encodeURIComponent(b.dataset.grBudget)}/budget`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ user_quota_limit: lim, paid_api_authorized: false, monthly_usd_cap: 0 }),
        });
        renderGoogleResources(root);
      };
    });
    root.querySelectorAll('[data-ack-ntf]').forEach((b) => {
      b.onclick = async () => {
        await apiJson(`api/studio/notifications/${encodeURIComponent(b.dataset.ackNtf)}/ack`, { method: 'POST' });
        renderGoogleResources(root);
      };
    });
    const flowBtn = root.querySelector('#tm-gr-flow-brief');
    if (flowBtn) flowBtn.onclick = async () => {
      const topic = window.prompt('Enter scene topic for Google Flow Asset Workbench brief:', 'Why Do Desert Mirages Look Like Shimmering Pools of Water?');
      if (!topic) return;
      const r = await apiJson('api/studio/workbenches/flow-brief', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ topic, scene_number: 1, visual_description: `Cinematic 9:16 illustrated documentary opening for ${topic}` }),
      });
      if (msg && r.ok) msg.innerHTML = `<div class="tm-notice">Created Flow Scene Brief <code>${esc(r.data.asset.asset_id)}</code>. Prompt ready for official Google Flow UI.</div>`;
    };
    const nlmBtn = root.querySelector('#tm-gr-nlm-exp');
    if (nlmBtn) nlmBtn.onclick = async () => {
      const r = await apiJson('api/studio/workbenches/notebooklm-export', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ topic: 'TerraMind Scholarly Pack', pillar: 'science' }),
      });
      if (msg && r.ok) msg.innerHTML = `<div class="tm-notice">Exported NotebookLM source pack <code>${esc(r.data.dossier.file_path)}</code> (retains primary source provenance; never replaces fact-checking).</div>`;
    };
    const colabBtn = root.querySelector('#tm-gr-colab-nb');
    if (colabBtn) colabBtn.onclick = async () => {
      const r = await apiJson('api/studio/workbenches/colab-notebook', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ experiment_name: 'terramind_eval_suite', experiment_type: 'model_benchmark' }),
      });
      if (msg && r.ok) msg.innerHTML = `<div class="tm-notice">Generated Colab notebook <code>${esc(r.data.notebook_path)}</code> ready for offline experimental compute.</div>`;
    };
  }

  // ------------------------------------------------------------------
  // 12. IMPROVEMENT CENTER (Adaptive Baseline, Experiments & Invariants)
  // ------------------------------------------------------------------
  async function renderImprovementCenter(root) {
    const res = await apiJson('api/studio/improvement');
    if (!res.ok) {
      root.innerHTML = `<div class="tm-notice err">Improvement Center unavailable: ${esc(res.data.error || res.status)}</div>`;
      return;
    }
    const d = res.data;
    const bl = d.active_baseline || {};
    const pats = (d.patterns && d.patterns.patterns) || [];
    const exps = d.experiments || [];
    const baselines = d.baselines || [];
    root.innerHTML = `
      <div class="tm-section-head">
        <div>
          <span class="eyebrow">Autonomous Learning · Adaptive Baseline &amp; Rollback</span>
          <h1>Improvement Center</h1>
        </div>
      </div>
      <div class="tm-notice">
        <strong>Active Baseline:</strong> <code>${esc(bl.version_id)}</code> ·
        <strong>Enforceable Protected Invariants (${(d.protected_invariants || []).length}):</strong>
        <code>${esc((d.protected_invariants || []).join(', '))}</code>.
        Any experiment touching protected gates or arbitrary raw code is automatically blocked by <code>ProtectedInvariantGuard</code>.
      </div>
      <div id="tm-impr-msg"></div>
      <div class="tm-grid-2">
        <div class="tm-card">
          <h2><span>Detected Production Patterns (${pats.length})</span><small>${esc((d.patterns || {}).jobs_scanned || 0)} jobs scanned</small></h2>
          ${pats.map((p) => `<div style="padding:8px 0;border-bottom:1px solid #1c2936">${badge(p.domain, 'info')} <strong>${esc(p.summary)}</strong><div class="detail">Hypothesis: ${esc(p.suggested_hypothesis)}</div></div>`).join('') || '<p class="detail">No anomalies detected.</p>'}
        </div>
        <div class="tm-card">
          <h2><span>Immutable Baseline History (${baselines.length})</span></h2>
          ${baselines.map((b) => `
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 0;border-bottom:1px solid #1c2936">
              <div>
                <strong><code>${esc(b.version_id)}</code></strong> ${b.is_active ? badge('ACTIVE', 'ok') : ''}
                <div class="detail">${esc(b.promotion_reason || '')}</div>
              </div>
              ${!b.is_active ? `<button type="button" class="ghost tm-btn-sm" data-rollback="${esc(b.version_id)}">Rollback</button>` : ''}
            </div>`).join('')}
        </div>
      </div>
      <div class="tm-card">
        <h2><span>Isolated Experiments (${exps.length})</span></h2>
        ${exps.map((e) => `
          <div style="padding:8px 0;border-bottom:1px solid #1c2936">
            <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap">
              <strong>${esc(e.experiment_id)} · ${esc(e.hypothesis)}</strong>
              ${badge(e.status, e.status === 'DEPLOYED' ? 'ok' : e.status === 'BLOCKED_INVARIANT' ? 'err' : 'info')}
            </div>
            <div class="detail">Domain: ${esc(e.domain)} · Target: <code>${esc(e.target_module)}</code> · Decision: <code>${esc(e.deployment_decision)}</code></div>
            ${(e.invariant_violations || []).length ? `<div class="detail" style="color:#f87171">Blocked Invariant: ${esc(e.invariant_violations.map((v) => v.reason).join('; '))}</div>` : ''}
          </div>`).join('') || '<p class="detail">No isolated experiments logged yet.</p>'}
      </div>`;

    root.querySelectorAll('[data-rollback]').forEach((b) => {
      b.onclick = async () => {
        if (!window.confirm(`Roll back active studio baseline to ${b.dataset.rollback}?`)) return;
        await apiJson('api/studio/improvement/rollback', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ target_version_id: b.dataset.rollback, reason: 'Operator rollback from Improvement Center' }),
        });
        renderImprovementCenter(root);
      };
    });
  }

  // ------------------------------------------------------------------
  // 13. SYSTEM HEALTH (Host Hardware, Services, SQLite & Recovery)
  // ------------------------------------------------------------------
  async function renderSystemHealth(root) {
    const res = await apiJson('api/studio/system-health');
    if (!res.ok) {
      root.innerHTML = `<div class="tm-notice err">System Health unavailable: ${esc(res.data.error || res.status)}</div>`;
      return;
    }
    const d = res.data;
    const h = d.host_resources || {};
    const sv = d.services || {};
    const ph = d.provider_health || {};
    const ap = d.active_production;
    const recJobs = d.recoverable_jobs || [];
    root.innerHTML = `
      <div class="tm-section-head">
        <div>
          <span class="eyebrow">Localhost Infrastructure, Monitoring &amp; Recovery</span>
          <h1>System Health · ${badge(d.status, d.status === 'HEALTHY' ? 'ok' : 'warn')}</h1>
        </div>
        <div class="tm-pill-row">
          <button type="button" class="ghost" id="tm-sys-recover">Scan &amp; Recover Interrupted Jobs</button>
          <button type="button" class="ghost" data-go="publishing">Publishing Manager</button>
          <button type="button" class="ghost" data-go="history">Pub History</button>
        </div>
      </div>
      <div id="tm-sys-msg"></div>
      <div class="tm-kpi-grid">
        <div class="tm-kpi"><div class="tm-kpi-label">CPU Utilization</div><div class="tm-kpi-val">${h.cpu_utilization_pct != null ? `${esc(h.cpu_utilization_pct)}%` : '—'}</div><div class="tm-kpi-sub">${esc(h.cpu_cores)} cores · 1m load: ${esc(h.load_avg_1m)}</div></div>
        <div class="tm-kpi"><div class="tm-kpi-label">RAM Utilization</div><div class="tm-kpi-val">${h.ram_used_pct != null ? `${esc(h.ram_used_pct)}%` : '—'}</div><div class="tm-kpi-sub">${esc(h.ram_available_mb)} MB free / ${esc(h.ram_total_mb)} MB</div></div>
        <div class="tm-kpi"><div class="tm-kpi-label">Disk Usage</div><div class="tm-kpi-val">${h.disk_used_pct != null ? `${esc(h.disk_used_pct)}%` : `${esc(h.disk_free_gb)} GB`}</div><div class="tm-kpi-sub">${esc(h.disk_free_gb)} GB free / ${esc(h.disk_total_gb)} GB (${esc(h.resource_pressure)})</div></div>
        <div class="tm-kpi"><div class="tm-kpi-label">SQLite Integrity</div><div class="tm-kpi-val">${esc((sv.sqlite || {}).integrity)}</div><div class="tm-kpi-sub">${esc((sv.sqlite || {}).backups_count || 0)} verified backup(s)</div></div>
      </div>
      <div class="tm-grid-2">
        <div class="tm-card">
          <h2><span>Active Production &amp; Queue Status</span></h2>
          ${ap ? `
            <div class="detail"><strong>Running Job:</strong> <code>${esc(ap.job_id)}</code> — ${esc(ap.topic || '')}</div>
            <div class="detail" style="margin-top:4px">Current Stage: <strong>${esc(ap.current_stage || 'starting')}</strong> · Progress: <strong>${esc((ap.progress || {}).stages_completed || 0)} / ${esc((ap.progress || {}).stages_total || 12)}</strong></div>
            <div class="detail" style="margin-top:4px">Estimated Completion: <strong>${esc((ap.progress || {}).eta_display || 'ETA unavailable')}</strong></div>
          ` : `<div class="detail">No active render running (slot available · max 1 concurrent render enforced). Daily Queue carryover: <strong>${esc((d.daily_board_summary || {}).carryover_count || 0)}</strong>.</div>`}
        </div>
        <div class="tm-card">
          <h2><span>Provider Health, Fallback &amp; Local Binaries</span></h2>
          <div class="detail">Fallback Chain: <code>${esc((ph.provider_order || []).join(' → ') || 'gemini → groq → openai → ollama')}</code> · Failovers: <strong>${esc(ph.total_failovers || 0)}</strong> ${ph.local_fallback_active ? badge('LOCAL FALLBACK ACTIVE', 'warn') : ''}</div>
          <div class="detail" style="margin-top:6px">Ollama: ${badge((sv.ollama || {}).available ? 'ONLINE' : 'OFFLINE', (sv.ollama || {}).available ? 'ok' : 'err')} Models: <code>${esc(((sv.ollama || {}).models || []).join(', ') || 'none')}</code></div>
          <div class="detail" style="margin-top:6px">Pocket TTS: ${badge((sv.pocket_tts || {}).available ? 'READY' : 'MISSING', (sv.pocket_tts || {}).available ? 'ok' : 'err')} · FFmpeg: ${badge((sv.ffmpeg || {}).available ? 'READY' : 'MISSING', (sv.ffmpeg || {}).available ? 'ok' : 'err')} · FFprobe: ${badge((sv.ffprobe || {}).available ? 'READY' : 'MISSING', (sv.ffprobe || {}).available ? 'ok' : 'err')}</div>
          <div class="detail" style="margin-top:6px">Recommended Ollama Concurrency: <strong>${esc(h.recommended_ollama_concurrency)}</strong> · Max Active Renders: <strong>${esc(h.max_active_renders)}</strong></div>
        </div>
      </div>
      <div class="tm-card">
        <h2><span>Failed &amp; Recoverable Jobs (${esc(d.recoverable_jobs_count || 0)})</span></h2>
        ${recJobs.length ? `
          <table class="tm-table">
            <thead><tr><th>Job ID</th><th>Topic</th><th>Status</th><th>Stopped Stage</th><th>Action</th></tr></thead>
            <tbody>
              ${recJobs.map((j) => `<tr>
                <td><code>${esc(j.job_id)}</code></td>
                <td>${esc(j.topic || '')}</td>
                <td>${badge(j.status, j.status === 'FAILED' ? 'err' : 'warn')}</td>
                <td><code>${esc(j.stopped_at_stage || '—')}</code></td>
                <td><button type="button" class="ghost tm-btn-sm" data-sys-open="${esc(j.job_id)}">Inspect &amp; Recover →</button></td>
              </tr>`).join('')}
            </tbody>
          </table>
        ` : '<p class="detail">Zero failed or interrupted jobs awaiting recovery.</p>'}
      </div>`;
    root.querySelectorAll('[data-go]').forEach((el) => { el.onclick = () => switchSection(el.dataset.go); });
    const recScanBtn = root.querySelector('#tm-sys-recover');
    if (recScanBtn) {
      recScanBtn.onclick = async () => {
        recScanBtn.disabled = true;
        const r = await apiJson('api/episodes/recover-restart', { method: 'POST' });
        const msgBox = root.querySelector('#tm-sys-msg');
        if (msgBox) {
          msgBox.innerHTML = `<div class="tm-notice">Recovery scan finished: <strong>${esc(r.data.recovered_disk_count || 0)}</strong> disk job(s), <strong>${esc((r.data.recovered_queue || {}).recovered_count || 0)}</strong> queue item(s), and <strong>${esc(r.data.recovered_checkpoints_count || 0)}</strong> checkpoint(s) normalized safely.</div>`;
        }
        recScanBtn.disabled = false;
      };
    }
    root.querySelectorAll('[data-sys-open]').forEach((b) => {
      b.onclick = () => {
        switchSection('production');
        const link = document.querySelector(`#history a[data-job="${CSS.escape(b.dataset.sysOpen)}"]`);
        if (link) link.click();
      };
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', mountShell);
  } else {
    mountShell();
  }
})();
