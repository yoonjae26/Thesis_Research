/* Thesis - single-page UI over the REST API (spec §3.8). No build step, no external requests.
   Screens: dashboard (#/), new research (#/new), workspace (#/p/<id>/<tab>).
   UI text is English; I18N.t() translates it to Korean or Vietnamese (see i18n.js). */
(function () {
  'use strict';
  const $ = (sel, el = document) => el.querySelector(sel);
  const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
  const esc = MD.esc;
  const t = I18N.t, tm = I18N.tm;
  const main = $('#main');

  // ------------------------------------------------------------------ labels
  const LANGS = { en: 'English', ko: '한국어', vi: 'Tiếng Việt' };
  const PROVIDERS = { openalex: ['OpenAlex', t('open scholarly index')], crossref: ['Crossref', t('DOI metadata')], arxiv: ['arXiv', t('preprints')] };
  const PSTATUS = { draft: [t('Draft'), ''], running: [t('Running'), 'info'], completed: [t('Completed'), 'good'], failed: [t('Failed'), 'bad'] };
  const STEPS = [['plan', t('Plan')], ['search', t('Search')], ['process', t('Indexing')], ['analyze', t('Analysis')], ['report', t('Report')]];
  const STEP_NAME = Object.fromEntries(STEPS);
  const VER = { verified: [t('DOI verified'), 'good'], provider_metadata: [t('API metadata'), 'warn'], user_upload: [t('User PDF'), 'info'],
    doi_not_found: [t('DOI not found'), 'bad'], doi_mismatch: [t('DOI mismatch'), 'bad'], unverified: [t('Unverified'), 'warn'] };
  const REL = { high: [t('Highly relevant'), 'good'], medium: [t('Somewhat relevant'), 'warn'], low: [t('Barely relevant'), 'bad'] };
  const SYN = { supported: [t('Supported by evidence'), 'good'], partial: [t('Partial evidence'), 'warn'], insufficient: [t('Insufficient evidence'), ''] };
  const VERDICT = { supported: [t('Supported'), 'good'], partial: [t('Partially supported'), 'warn'], not_supported: [t('Not supported'), 'bad'], removed: [t('Removed from report'), ''] };
  const FIELD = { title: t('Title'), research_question: t('Research question'), scope: t('Scope'), max_sources: t('Number of papers'), providers: t('Search sources') };
  const DONE_EVENT = 'Completed';

  // ------------------------------------------------------------------ api
  class ApiError extends Error {
    constructor(status, body) { super(body.message ? tm(body.message) : `HTTP ${status}`); this.status = status; this.body = body; }
  }
  async function api(method, path, { json, form, params } = {}) {
    const url = new URL(path, location.origin);
    Object.entries(params || {}).forEach(([k, v]) => url.searchParams.set(k, v));
    const opt = { method, headers: {} };
    if (json !== undefined) { opt.body = JSON.stringify(json); opt.headers['Content-Type'] = 'application/json'; }
    if (form) opt.body = form;
    let r;
    try { r = await fetch(url, opt); } catch (e) { throw new ApiError(0, { message: t('Cannot reach the backend server.') }); }
    if (r.status === 204) return null;
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new ApiError(r.status, body);
    return body;
  }
  const get = (p, o) => api('GET', p, o);
  const tryGet = async (p) => { try { return await get(p); } catch (e) { if (e.status === 404) return null; throw e; } };

  // ------------------------------------------------------------------ helpers
  function toast(msg, kind = '') {
    const el = document.createElement('div');
    el.className = 'toast ' + kind; el.textContent = msg;
    $('#toasts').appendChild(el);
    setTimeout(() => el.remove(), 4200);
  }
  const fail = (e) => toast(e.message || String(e), 'bad');
  const badge = (text, cls = '') => `<span class="badge ${cls}">${esc(String(text))}</span>`;
  const toDate = (iso) => new Date(iso.endsWith('Z') || iso.includes('+') ? iso : iso + 'Z');
  const fmtTime = (iso) => toDate(iso).toLocaleString(I18N.locale(), { hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit' });
  const fmtClock = (iso) => toDate(iso).toLocaleTimeString(I18N.locale(), { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  const authors = (a) => !a || !a.length ? t('Unknown authors') : a.slice(0, 3).join(', ') + (a.length > 3 ? ' et al.' : '');
  // Title and question in the interface language when a translation exists (translated once by the backend).
  const disp = (p) => { const d = p.display_i18n && p.display_i18n[I18N.lang()]; return { title: (d && d.title) || p.title, question: (d && d.research_question) || p.research_question, scope: (d && d.scope) || p.scope }; };
  const linkOf = (s) => s.doi ? `https://doi.org/${s.doi}` : s.url;
  const cited = (text, keys, ctx) => MD.inline(text + (keys && keys.length ? ` [${keys.join(', ')}]` : ''), ctx);
  function busy(btn, on, label) {
    if (!btn) return;
    if (on) { btn.dataset.label = btn.innerHTML; btn.innerHTML = `<span class="spin"></span> ${label || ''}`; btn.disabled = true; }
    else { btn.innerHTML = btn.dataset.label || btn.innerHTML; btn.disabled = false; }
  }
  function confirmBox(anchor, text, okLabel, onOk) {
    const box = document.createElement('div');
    box.className = 'alert bad'; box.style.marginTop = '10px';
    box.innerHTML = `<div style="flex:1">${esc(text)}<div class="modal-actions"><button class="btn sm" data-no>${t('Cancel')}</button><button class="btn sm danger solid" data-yes>${esc(okLabel)}</button></div></div>`;
    anchor.after(box);
    $('[data-no]', box).onclick = () => box.remove();
    $('[data-yes]', box).onclick = async (ev) => { busy(ev.target, true); try { await onOk(); } finally { box.remove(); } };
  }

  // ------------------------------------------------------------------ drawer (citation / source details)
  const drawer = $('#drawer');
  function openDrawer(html) {
    $('#drawer-body').innerHTML = html; drawer.classList.add('open'); drawer.setAttribute('aria-hidden', 'false');
    setTimeout(() => $('.drawer-x').focus(), 50);
  }
  function closeDrawer() { drawer.classList.remove('open'); drawer.setAttribute('aria-hidden', 'true'); }
  drawer.addEventListener('click', (e) => { if (e.target.closest('[data-close]')) closeDrawer(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeDrawer(); });

  function sourceDrawer(key) {
    const s = W.sources.find((x) => x.cite_key === key);
    if (!s) {
      openDrawer(`<span class="badge bad">${esc(key)}</span><h2 id="drawer-title">${t('Invalid citation')}</h2>
        <p>${t('There is no source {0} in this research session. The citation check marks it as invalid.', `<b>${esc(key)}</b>`)}</p>`);
      return;
    }
    const v = VER[s.verification_status] || [s.verification_status, 'warn'];
    const checks = ((W.report && W.report.validation_json.support) || []).filter((c) => (c.citations || []).includes(key));
    const summ = ((W.analyses && W.analyses.source_summary) || []).find((x) => x.cite_key === key);
    const link = linkOf(s);
    openDrawer(`
      <div class="row"><span class="key">${esc(key)}</span>${badge(v[0], v[1])}${s.relevance ? badge(REL[s.relevance][0], REL[s.relevance][1]) : ''}</div>
      <h2 id="drawer-title">${esc(s.title)}</h2>
      <dl class="kv">
        <dt>${t('Authors')}</dt><dd>${esc((s.authors_json || []).join(', ') || '—')}</dd>
        <dt>${t('Year')}</dt><dd>${esc(String(s.publication_year || 'n.d.'))}</dd>
        <dt>${t('Venue')}</dt><dd>${esc(s.venue || '—')}</dd>
        <dt>DOI</dt><dd>${s.doi ? `<a href="https://doi.org/${esc(s.doi)}" target="_blank" rel="noopener">${esc(s.doi)}</a>` : '—'}</dd>
        <dt>${t('Data source')}</dt><dd>${esc(s.provider)}</dd>
        ${s.missing_fields && s.missing_fields.length ? `<dt>${t('Missing')}</dt><dd>${esc(s.missing_fields.join(', '))}</dd>` : ''}
      </dl>
      ${link ? `<a class="btn primary" href="${esc(link)}" target="_blank" rel="noopener">${t('Open original source')} ↗</a>` : ''}
      ${$('#ref-' + key.toLowerCase()) ? ` <button class="btn" data-goref="${esc(key)}">${t('Go to reference')}</button>` : ''}
      ${summ ? `<h3 class="h2">${t("Agent's summary")}</h3><p>${esc(summ.summary)}</p>` : ''}
      ${checks.length ? `<h3 class="h2">${t('Checks of claims citing {0}', esc(key))}</h3>` + checks.map((c) => `
        <div class="check-item">${badge(VERDICT[c.verdict][0], VERDICT[c.verdict][1])}${c.revised ? ' ' + badge(t('Rewritten to match the evidence'), 'info') : ''}
          <div style="margin-top:6px">${esc(c.text || c.original || '')}</div><div class="why">${esc(c.reason || '')}</div></div>`).join('') : ''}
      <h3 class="h2">Abstract</h3>
      <p style="color:var(--ink-2)">${esc(s.abstract || t('The source provides no abstract.'))}</p>`);
    const go = $('[data-goref]', drawer);
    if (go) go.onclick = () => { closeDrawer(); const el = $('#ref-' + key.toLowerCase()); el.scrollIntoView({ behavior: 'smooth', block: 'center' }); el.style.background = '#fff7d1'; setTimeout(() => el.style.background = '', 1800); };
  }
  document.addEventListener('click', (e) => {
    const c = e.target.closest('[data-cite]');
    if (c && W.pid) { e.preventDefault(); sourceDrawer(c.dataset.cite); }
  });

  // ------------------------------------------------------------------ sidebar
  function initChrome() {
    $$('[data-i18n]').forEach((el) => { el.textContent = t(el.dataset.i18n); });
    $$('[data-i18n-label]').forEach((el) => el.setAttribute('aria-label', t(el.dataset.i18nLabel)));
    document.documentElement.lang = I18N.lang();
    const sel = $('#ui-lang');
    sel.innerHTML = Object.entries(LANGS).map(([k, v]) => `<option value="${k}" ${k === I18N.lang() ? 'selected' : ''}>${v}</option>`).join('');
    sel.onchange = () => I18N.set(sel.value);
  }
  async function refreshHealth() {
    const h = $('#health');
    try {
      const r = await get('/api/health');
      h.className = 'health ' + (r.llm_configured ? 'ok' : 'bad');
      h.innerHTML = `<span class="dot"></span><span>${r.llm_configured ? t('LLM connected') : t('LLM not configured')}<br><b style="color:#fff">${esc(r.llm_model)}</b></span>`;
    } catch (e) {
      h.className = 'health bad'; h.innerHTML = `<span class="dot"></span><span>${t('Backend unreachable')}</span>`;
    }
  }
  async function refreshRecent() {
    try {
      const ps = await get('/api/research');
      $('#recent').innerHTML = ps.slice(0, 12).map((p) => `<a class="recent-item ${W.pid === p.id ? 'on' : ''}" href="#/p/${p.id}" title="${esc(disp(p).title)}"><span class="st ${p.status}"></span>${esc(disp(p).title)}</a>`).join('') ||
        `<div class="small" style="padding:4px 10px;color:#6e76a0">${t('No sessions yet')}</div>`;
      return ps;
    } catch (e) { return []; }
  }

  // ------------------------------------------------------------------ router
  let W = {};                        // workspace state
  let poll = null;
  function route() {
    clearInterval(poll); poll = null; closeDrawer();
    const h = location.hash.replace(/^#/, '') || '/';
    const m = h.match(/^\/p\/([\w-]+)(?:\/(\w+))?/);
    $('#nav-home').classList.toggle('on', h === '/');
    if (m) return workspace(m[1], m[2] || null);
    W = {};
    if (h === '/new') return newResearch();
    return dashboard();
  }
  window.addEventListener('hashchange', route);

  // ------------------------------------------------------------------ dashboard
  async function dashboard() {
    main.innerHTML = `<div class="page"><div class="skeleton" style="height:180px;margin-bottom:20px"></div><div class="skeleton" style="height:300px"></div></div>`;
    const ps = await refreshRecent();
    const n = (st) => ps.filter((p) => p.status === st).length;
    main.innerHTML = `<div class="page">
      <section class="hero">
        <div class="card hero-main">
          <span class="eyebrow">${t('Evidence-first research agent')}</span>
          <h1>${t('Literature reviews with verifiable citations')}</h1>
          <p>${t('The agent plans the search, finds real papers on OpenAlex, Crossref and arXiv, reads abstracts and PDFs with RAG, then writes a report in which every claim points to a source — and checks every citation again.')}</p>
          <a class="btn" href="#/new">＋ ${t('Start new research')}</a>
          <div class="flow">${STEPS.map(([, l], i) => `<span>${i + 1}. ${l}</span>`).join('')}<span>6. ${t('Citation check')}</span><span>7. ${t('Export')}</span></div>
        </div>
        <div class="stats">
          <div class="card stat"><div class="n">${ps.length}</div><div class="l">${t('Research sessions')}</div></div>
          <div class="card stat"><div class="n" style="color:var(--good)">${n('completed')}</div><div class="l">${t('With a report')}</div></div>
          <div class="card stat"><div class="n" style="color:var(--info)">${n('running')}</div><div class="l">${t('Running')}</div></div>
          <div class="card stat"><div class="n" style="color:var(--bad)">${n('failed')}</div><div class="l">${t('Failed')}</div></div>
        </div>
      </section>
      <div class="spread" style="margin-bottom:14px"><h2 style="font-size:18px">${t('Research sessions')}</h2>
        ${ps.length ? `<input class="input search" id="q" placeholder="${esc(t('Filter by title or question…'))}" aria-label="${esc(t('Filter research sessions'))}">` : ''}</div>
      <div id="plist"></div></div>`;
    const draw = (q = '') => {
      const list = ps.filter((p) => [p.title, p.research_question, disp(p).title, disp(p).question].join(' ').toLowerCase().includes(q.toLowerCase()));
      $('#plist').innerHTML = !ps.length ? `<div class="card empty"><div class="big">🔎</div><h3>${t('No research sessions yet')}</h3>
          <p>${t('Enter a research question. The agent proposes a plan for you to review before it searches for papers.')}</p><a class="btn primary" href="#/new">＋ ${t('New research')}</a></div>`
        : !list.length ? `<div class="card empty"><h3>${t('No session matches “{0}”', esc(q))}</h3></div>`
        : `<div class="projects">${list.map((p) => `<article class="card proj" data-id="${p.id}">
            <div class="spread">${badge(...PSTATUS[p.status] || [p.status])}<span class="small muted">${fmtTime(p.updated_at)}</span></div>
            <h3><a href="#/p/${p.id}">${esc(disp(p).title)}</a></h3>
            <p>${esc(disp(p).question)}</p>
            <div class="foot"><span class="small muted">${LANGS[p.language]} · ${t('up to {0} papers', p.max_sources)}</span>
              <span class="row"><button class="btn sm ghost danger" data-del>${t('Delete')}</button><a class="btn sm" href="#/p/${p.id}">${t('Open')} →</a></span></div>
          </article>`).join('')}</div>`;
      $$('[data-del]').forEach((b) => b.onclick = () => {
        const card = b.closest('.proj');
        if ($('.alert', card)) return;
        confirmBox($('.foot', card), t('Delete this session with all its sources, PDFs, vector index and reports? This cannot be undone.'), t('Delete permanently'), async () => {
          try { await api('DELETE', `/api/research/${card.dataset.id}`); toast(t('Research session deleted.'), 'good'); dashboard(); } catch (e) { fail(e); }
        });
      });
    };
    draw();
    const q = $('#q'); if (q) q.oninput = () => draw(q.value);
  }

  // ------------------------------------------------------------------ new research
  // Example questions in the UI language; each one suggests a matching report language.
  const EXAMPLES = {
    en: [
      ['AI agents in scientific research', 'How do LLM-based AI agent systems support the scientific research workflow (literature search, reviews, experiments), and what are their limitations?', 'Papers from 2023 onward'],
      ['RAG and LLM hallucination', 'To what extent does Retrieval-Augmented Generation (RAG) reduce hallucination in large language models, and what limitations remain?', 'Papers from 2022 onward'],
      ['LLMs in education', 'How do large language models affect the learning outcomes of university students, according to empirical studies?', 'Empirical studies, from 2023'],
    ],
    ko: [
      ['과학 연구에서의 AI 에이전트', 'LLM 기반 AI 에이전트 시스템은 과학 연구 과정(문헌 검색, 리뷰, 실험)을 어떻게 지원하며, 그 한계는 무엇인가?', '2023년 이후 논문'],
      ['RAG와 LLM 환각', '검색 증강 생성(RAG)은 대규모 언어 모델의 환각을 어느 정도 줄이며, 남아 있는 한계는 무엇인가?', '2022년 이후 논문'],
      ['교육에서의 LLM', '실증 연구에 따르면 대규모 언어 모델은 대학생의 학습 성과에 어떤 영향을 미치는가?', '2023년 이후 실증 연구'],
    ],
    vi: [
      ['Ứng dụng AI Agent trong nghiên cứu khoa học', 'Các hệ thống AI Agent dựa trên LLM hỗ trợ quy trình nghiên cứu khoa học (tìm tài liệu, tổng quan, thí nghiệm) như thế nào, và hạn chế của chúng là gì?', 'Bài báo từ 2023 trở đi'],
      ['RAG giảm ảo giác của LLM', 'Retrieval-Augmented Generation (RAG) giúp giảm ảo giác (hallucination) của mô hình ngôn ngữ lớn đến mức nào, và những hạn chế còn lại là gì?', 'Bài báo từ 2022 trở đi'],
      ['LLM trong giáo dục', 'Mô hình ngôn ngữ lớn ảnh hưởng thế nào đến kết quả học tập của sinh viên đại học, theo các nghiên cứu thực nghiệm?', 'Nghiên cứu thực nghiệm, từ 2023'],
    ],
  };
  function newResearch() {
    refreshRecent();
    const examples = EXAMPLES[I18N.lang()] || EXAMPLES.en;
    main.innerHTML = `<div class="page form">
      <div class="crumbs"><a href="#/">${t('Research sessions')}</a> / ${t('New')}</div>
      <div class="page-head"><div><h1>${t('New research')}</h1><p>${t('The agent analyses your question and proposes a search plan. You review or edit the plan before the agent searches for papers.')}</p></div></div>
      <form class="card pad" id="f" novalidate>
        <label class="field" data-f="title"><span>${t('Title')}</span><input class="input" name="title" maxlength="300" placeholder="${esc(t('e.g. AI agents in scientific research'))}" required></label>
        <label class="field" data-f="research_question"><span>${t('Research question')}</span>
          <textarea class="textarea" name="research_question" rows="3" maxlength="2000" placeholder="${esc(t('A specific question the scientific literature can answer.'))}" required></textarea>
          <em>${t('The more specific the question, the closer the plan and the report. Try an example:')}</em>
          <div class="examples">${examples.map((x, i) => `<button type="button" data-ex="${i}">${esc(x[0])}</button>`).join('')}</div></label>
        <label class="field" data-f="scope"><span>${t('Scope')} <small class="muted">(${t('optional')})</small></span>
          <input class="input" name="scope" maxlength="2000" placeholder="${esc(t('e.g. papers from 2023 onward, computer science'))}">
          <em>${t('If you give a start year (“from 2023”), the agent filters papers by year.')}</em></label>
        <div class="grid2">
          <div class="field"><span>${t('Report language')}</span><div class="seg" id="lang">${Object.entries(LANGS).map(([k, v]) => `<button type="button" data-v="${k}" class="${k === I18N.lang() ? 'on' : ''}">${v}</button>`).join('')}</div></div>
          <div class="field" data-f="max_sources"><span>${t('Maximum number of papers')}</span><div class="range"><input type="range" min="3" max="15" value="8" name="max_sources"><output>8</output></div></div>
        </div>
        <div class="field" data-f="providers"><span>${t('Search sources')}</span><div class="chips-select">${Object.entries(PROVIDERS).map(([k, [nm, d]]) =>
          `<label class="chip-check on"><input type="checkbox" name="providers" value="${k}" checked> <b>${nm}</b> <small>${d}</small></label>`).join('')}</div></div>
        <div id="ferr"></div>
        <div class="row" style="justify-content:flex-end;margin-top:8px"><a class="btn ghost" href="#/">${t('Cancel')}</a><button class="btn primary" type="submit">${t('Create and plan')} →</button></div>
      </form></div>`;
    const f = $('#f');
    let lang = I18N.lang();
    $$('#lang button').forEach((b) => b.onclick = () => { lang = b.dataset.v; $$('#lang button').forEach((x) => x.classList.toggle('on', x === b)); });
    const rng = $('[name=max_sources]', f); rng.oninput = () => rng.nextElementSibling.textContent = rng.value;
    $$('.chip-check input', f).forEach((c) => c.onchange = () => c.parentElement.classList.toggle('on', c.checked));
    $$('[data-ex]', f).forEach((b) => b.onclick = () => { const x = examples[+b.dataset.ex]; f.title.value = x[0]; f.research_question.value = x[1]; f.scope.value = x[2]; });
    f.onsubmit = async (e) => {
      e.preventDefault();
      $$('.field', f).forEach((x) => { x.classList.remove('err'); const m = $('.msg', x); if (m) m.remove(); });
      $('#ferr').innerHTML = '';
      const body = { title: f.title.value.trim(), research_question: f.research_question.value.trim(), scope: f.scope.value.trim(),
        language: lang, max_sources: +rng.value, providers: $$('[name=providers]:checked', f).map((x) => x.value) };
      const local = [];
      if (body.title.length < 3) local.push(['title', t('The title needs at least 3 characters.')]);
      if (body.research_question.length < 10) local.push(['research_question', t('The research question needs at least 10 characters.')]);
      if (!body.providers.length) local.push(['providers', t('Choose at least one search source.')]);
      const show = (list) => list.forEach(([k, m]) => { const fl = $(`[data-f="${k}"]`, f); if (fl) { fl.classList.add('err'); fl.insertAdjacentHTML('beforeend', `<div class="msg">${esc(m)}</div>`); } });
      if (local.length) return show(local);
      const btn = $('[type=submit]', f); busy(btn, true, t('Creating…'));
      try {
        const p = await api('POST', '/api/research', { json: body });
        await api('POST', `/api/research/${p.id}/plan`);
        location.hash = `#/p/${p.id}/plan`;
      } catch (err) {
        busy(btn, false);
        if (err.body && err.body.details) show(err.body.details.map((d) => [d.field, `${FIELD[d.field] || d.field}: ${d.message}`]));
        $('#ferr').innerHTML = `<div class="alert bad">${esc(err.message)}</div>`;
      }
    };
    f.title.focus();
  }

  // ------------------------------------------------------------------ workspace
  async function workspace(pid, tab) {
    if (W.pid !== pid) W = { pid, tab: tab || null };
    if (tab) W.tab = tab;
    main.innerHTML = `<div class="page"><div class="skeleton" style="height:110px;margin-bottom:16px"></div><div class="skeleton" style="height:70px;margin-bottom:16px"></div><div class="skeleton" style="height:420px"></div></div>`;
    try {
      [W.project, W.status] = await Promise.all([get(`/api/research/${pid}`), get(`/api/research/${pid}/status`)]);
    } catch (e) {
      main.innerHTML = `<div class="page"><div class="card empty"><div class="big">🗂</div><h3>${e.status === 404 ? t('Research session not found') : t('Could not load the research session')}</h3><p>${esc(e.message)}</p><a class="btn" href="#/">← ${t('Back to the list')}</a></div></div>`;
      return;
    }
    refreshRecent();
    await loadAll();
    if (!W.tab) W.tab = W.report ? 'report' : W.analyses && W.analyses.source_summary.length ? 'analysis' : W.sources.length ? 'sources' : 'plan';
    renderWorkspace();
    startPolling();
  }

  async function loadAll() {
    const pid = W.pid;
    [W.plan, W.sources, W.docs, W.analyses, W.report] = await Promise.all([
      tryGet(`/api/research/${pid}/plan`), get(`/api/research/${pid}/sources`), get(`/api/research/${pid}/documents`),
      get(`/api/research/${pid}/analyses`), tryGet(`/api/research/${pid}/report`)]);
  }
  const running = () => !!(W.status && W.status.run && W.status.run.status === 'running');
  const isDone = (msg) => msg === DONE_EVENT || msg === 'Hoàn thành';   // older sessions logged the Vietnamese text

  function stepStates() {
    const done = new Set(W.status.events.filter((e) => isDone(e.message)).map((e) => e.step));
    if (W.plan) done.add('plan');
    if (W.sources.length) done.add('search');
    if (W.analyses && W.analyses.source_summary.length) { done.add('process'); done.add('analyze'); }
    if (W.report) done.add('report');
    const run = W.status.run;
    return STEPS.map(([k, label], i) => {
      let st = done.has(k) ? 'done' : '', sub = done.has(k) ? t('Completed') : t('Not run yet');
      if (run && run.step === k && run.status === 'running') { st = 'now'; sub = run.progress_message ? tm(run.progress_message) : t('Running…'); }
      if (run && run.step === k && run.status === 'failed') { st = 'err'; sub = t('Failed'); }
      if (k === 'plan' && W.plan && !W.plan.approved_by_user && st === 'done') sub = t('Waiting for your approval');
      return { k, label, st, sub, i };
    });
  }

  function renderWorkspace() {
    const p = W.project;
    const counts = { sources: W.sources.filter((s) => s.selected).length };
    main.innerHTML = `<div class="page">
      <div class="crumbs"><a href="#/">${t('Research sessions')}</a> / ${esc(disp(p).title)}</div>
      <div class="ws">
        <div>
          <header class="ws-head">
            <div class="spread" style="align-items:flex-start"><h1>${esc(disp(p).title)}</h1><span id="pstatus">${badge(...PSTATUS[p.status] || [p.status])}</span></div>
            <p class="muted" style="margin:6px 0 0;max-width:860px">${esc(disp(p).question)}</p>
            <div class="meta">${badge(t('Report: {0}', LANGS[p.language]), 'outline')}${badge(t('Up to {0} papers', p.max_sources), 'outline')}${p.scope ? badge(disp(p).scope, 'outline') : ''}${p.providers.map((x) => badge(PROVIDERS[x] ? PROVIDERS[x][0] : x, 'outline')).join('')}</div>
          </header>
          <div class="card stepper" id="stepper"></div>
          <div id="banner"></div>
          <nav class="tabs" role="tablist">
            ${[['plan', t('Plan')], ['sources', t('Sources'), counts.sources], ['analysis', t('Analysis')], ['report', t('Report')]].map(([k, l, c]) =>
              `<button class="tab ${W.tab === k ? 'on' : ''}" role="tab" aria-selected="${W.tab === k}" data-tab="${k}">${l}${c !== undefined ? `<span class="count">${c}</span>` : ''}</button>`).join('')}
          </nav>
          <section id="tab"></section>
        </div>
        <aside class="card activity"><h3>${t('Agent activity')} <span id="live"></span></h3><div class="events" id="events"></div></aside>
      </div></div>`;
    $$('.tab').forEach((b) => b.onclick = () => { history.replaceState(null, '', `#/p/${W.pid}/${b.dataset.tab}`); W.tab = b.dataset.tab; $$('.tab').forEach((x) => { x.classList.toggle('on', x === b); x.setAttribute('aria-selected', x === b); }); renderTab(); });
    renderProgress();
    renderTab();
  }

  function renderProgress() {
    $('#stepper').innerHTML = stepStates().map((s) => `<div class="step ${s.st}"><span class="num">${s.st === 'done' ? '✓' : s.st === 'err' ? '!' : s.st === 'now' ? '<span class="spin"></span>' : s.i + 1}</span>
      <span class="txt"><b>${s.label}</b><small>${esc(s.sub)}</small></span></div>`).join('');
    const run = W.status.run;
    let html = '';
    if (run && run.status === 'running') html = `<div class="alert info run-banner"><span class="spin"></span><div><b>${STEP_NAME[run.step]}:</b> ${esc(run.progress_message ? tm(run.progress_message) : t('Running…'))}<div class="small">${t('You can look at the other tabs; the page updates itself when this step finishes.')}</div></div></div>`;
    else if (run && run.status === 'failed') html = `<div class="alert bad run-banner"><div style="flex:1"><b>${t('The “{0}” step failed.', STEP_NAME[run.step])}</b> ${esc(tm(run.error_message || ''))}</div><button class="btn sm" id="retry">${t('Run this step again')}</button></div>`;
    $('#banner').innerHTML = html;
    const r = $('#retry'); if (r) r.onclick = () => startStep(run.step, ['process', 'analyze'].includes(run.step), r);
    $('#pstatus').innerHTML = badge(...PSTATUS[W.project.status] || [W.project.status]);
    $('#live').innerHTML = running() ? badge(t('Live'), 'info') : '';
    layout();
    const evs = W.status.events.slice().reverse();
    $('#events').innerHTML = evs.length ? evs.map((e) => `<div class="ev ${isDone(e.message) ? 'done' : e.level}"><i></i><div>${esc(tm(e.message))}<div class="t">${fmtClock(e.created_at)}<span class="s">${esc(STEP_NAME[e.step] || e.step)}</span></div></div></div>`).join('')
      : `<div class="small muted" style="padding:10px 0">${t('No activity yet.')}</div>`;
    $$('button[data-run]').forEach((b) => { b.disabled = running() || b.hasAttribute('data-block'); });
  }

  async function startStep(step, chain, btn) {
    busy(btn, true, t('Starting…'));
    try {
      await api('POST', `/api/research/${W.pid}/${step}`, { params: chain ? { chain: 'true' } : {} });
      W.status = await get(`/api/research/${W.pid}/status`);
      W.project.status = 'running';
      renderProgress(); renderTab(); startPolling();
    } catch (e) { busy(btn, false); fail(e); }
  }

  function startPolling() {
    clearInterval(poll);
    let wasRunning = running();
    const pid = W.pid;
    poll = setInterval(async () => {
      if (W.pid !== pid) return clearInterval(poll);
      try {
        W.status = await get(`/api/research/${pid}/status`);
        const now = running();
        if (wasRunning && !now) {
          const run = W.status.run;
          [W.project] = await Promise.all([get(`/api/research/${pid}`), loadAll()]);
          if (run.status === 'completed') {
            toast(t('Done: {0}', STEP_NAME[run.step]), 'good');
            const next = { plan: 'plan', search: 'sources', process: 'sources', analyze: 'analysis', report: 'report' }[run.step];
            if (next && next !== W.tab) { W.tab = next; history.replaceState(null, '', `#/p/${pid}/${next}`); }
          } else toast(t('The “{0}” step failed.', STEP_NAME[run.step]), 'bad');
          renderWorkspace(); refreshRecent();
        } else renderProgress();
        wasRunning = now;
      } catch (e) { /* transient network error: keep polling */ }
    }, running() ? 2000 : 6000);
    if (!running()) { clearInterval(poll); poll = setInterval(async () => { try { W.status = await get(`/api/research/${pid}/status`); if (running()) { startPolling(); renderProgress(); } } catch (e) { } }, 6000); }
  }

  function layout() {          // the report needs the full width; the activity log returns while a step runs
    const ws = $('.ws'); if (ws) ws.classList.toggle('wide', W.tab === 'report' && !running());
  }

  function renderTab() {
    layout();
    const el = $('#tab');
    ({ plan: tabPlan, sources: tabSources, analysis: tabAnalysis, report: tabReport }[W.tab] || tabPlan)(el);
  }

  // ------------------------------------------------------------------ tab: plan
  function listEditor(id, items, placeholder) {
    return `<div class="list-edit" id="${id}">${items.map((x, i) => liRow(x, i, placeholder)).join('')}</div>
      <button type="button" class="btn sm ghost" data-add="${id}" data-ph="${esc(placeholder)}" style="margin-top:6px">＋ ${t('Add line')}</button>`;
  }
  const liRow = (x, i, ph) => `<div class="li"><span class="n">${i + 1}</span><input class="input" value="${esc(x)}" placeholder="${esc(ph)}"><button type="button" class="icon-btn" data-rm title="${esc(t('Remove line'))}" aria-label="${esc(t('Remove line'))}">✕</button></div>`;
  const readList = (id) => $$(`#${id} input`).map((x) => x.value.trim()).filter(Boolean);

  function tabPlan(el) {
    if (!W.plan) {
      el.innerHTML = running() && W.status.run.step === 'plan'
        ? `<div class="card pad stack"><div class="skeleton" style="height:22px;width:50%"></div><div class="skeleton" style="height:120px"></div><div class="skeleton" style="height:120px"></div></div>`
        : `<div class="card empty"><div class="big">🧭</div><h3>${t('No plan yet')}</h3><p>${t('The agent splits the question into sub-questions and proposes search queries and selection criteria.')}</p><button class="btn primary" data-run id="mk">${t('Create plan')}</button></div>`;
      const b = $('#mk'); if (b) b.onclick = () => startStep('plan', false, b);
      return;
    }
    const pj = W.plan.plan_json, ok = W.plan.approved_by_user;
    el.innerHTML = `
      <div class="alert ${ok ? 'good' : 'warn'}" style="margin-bottom:16px"><div style="flex:1">${ok
        ? `<b>${t('Plan approved')}</b> (${t('version {0}', W.plan.version)}). ${W.sources.length ? t('You can edit it and search again.') : t('Next step: search for papers.')}`
        : `<b>${t('Please review the plan')}</b> (${t('version {0}', W.plan.version)}). ${t('The agent searches only after you approve it. You can edit any line.')}`}</div>
        ${ok ? `<button class="btn primary" data-run id="search">${W.sources.length ? t('Search again') : t('Search for papers') + ' →'}</button>` : ''}</div>
      <div class="card pad" style="margin-bottom:16px"><div class="section-title">${t('Request summary')}</div><p style="margin:0">${esc(pj.request_summary)}</p></div>
      <div class="plan-grid">
        <div class="card pad full"><div class="section-title">${t('Sub-questions')} <small>${t('Each one is answered separately in the report')}</small></div>${listEditor('subq', pj.sub_questions, t('Sub-question'))}</div>
        <div class="card pad"><div class="section-title">${t('Search queries')} <small>${t('In English, at most 4')}</small></div>${listEditor('queries', pj.search_queries, 'keyword query')}</div>
        <div class="card pad"><div class="section-title">${t('Main keywords')}</div>${listEditor('kw', (pj.keywords && pj.keywords.main) || [], 'keyword')}</div>
        <div class="card pad"><div class="section-title">${t('Inclusion criteria')}</div>${listEditor('inc', pj.inclusion_criteria || [], t('Inclusion criterion'))}</div>
        <div class="card pad"><div class="section-title">${t('Exclusion criteria')}</div>${listEditor('exc', pj.exclusion_criteria || [], t('Exclusion criterion'))}</div>
        <div class="card pad"><div class="section-title">${t('From year')} <small>${t('Leave empty for no limit')}</small></div><input class="input" id="year" type="number" min="1900" max="2100" value="${pj.year_from || ''}" placeholder="${esc(t('e.g. 2023'))}" style="max-width:180px"></div>
        <div class="card pad"><div class="section-title">${t('Report outline')}</div>${listEditor('outline', pj.outline || [], t('Report section'))}</div>
      </div>
      <div class="sticky-actions">
        <button class="btn" data-run id="regen">${t('Regenerate plan')}</button>
        <button class="btn" data-run id="save">${t('Save changes')}</button>
        <button class="btn primary" data-run id="approve">${ok ? t('Save and keep approval') : t('Save and approve plan')}</button>
      </div>`;
    el.onclick = (e) => {
      const add = e.target.closest('[data-add]');
      if (add) { const box = $('#' + add.dataset.add); box.insertAdjacentHTML('beforeend', liRow('', box.children.length, add.dataset.ph)); box.lastElementChild.querySelector('input').focus(); }
      const rm = e.target.closest('[data-rm]');
      if (rm) { const box = rm.closest('.list-edit'); rm.parentElement.remove(); $$('.n', box).forEach((n, i) => n.textContent = i + 1); }
    };
    const save = async (approve, btn) => {
      const plan = { ...pj, sub_questions: readList('subq'), search_queries: readList('queries'), keywords: { ...(pj.keywords || {}), main: readList('kw') },
        inclusion_criteria: readList('inc'), exclusion_criteria: readList('exc'), outline: readList('outline'), year_from: +$('#year').value || null };
      if (!plan.sub_questions.length || !plan.search_queries.length) return toast(t('At least one sub-question and one query are needed.'), 'bad');
      if (plan.search_queries.length > 6 || plan.sub_questions.length > 6) return toast(t('At most 6 sub-questions and 6 queries.'), 'bad');
      busy(btn, true, t('Saving…'));
      try {
        W.plan = await api('PUT', `/api/research/${W.pid}/plan`, { json: { plan, approve } });
        toast(approve ? t('Plan approved. You can search for papers now.') : t('Plan saved.'), 'good');
        renderProgress(); tabPlan(el);
      } catch (err) { busy(btn, false); fail(err); }
    };
    $('#save').onclick = (e) => save(false, e.currentTarget);
    $('#approve').onclick = (e) => save(true, e.currentTarget);
    $('#regen').onclick = (e) => startStep('plan', false, e.currentTarget);
    const s = $('#search'); if (s) s.onclick = () => startStep('search', false, s);
    $$('button[data-run]', el).forEach((b) => b.disabled = running());
  }

  // ------------------------------------------------------------------ tab: sources
  function tabSources(el) {
    const log = W.analyses && W.analyses.search_log && W.analyses.search_log.length ? W.analyses.search_log[W.analyses.search_log.length - 1] : null;
    const sel = W.sources.filter((s) => s.selected);
    const filter = W.srcFilter || 'all';
    const list = W.sources.filter((s) => filter === 'all' || (filter === 'on' ? s.selected : !s.selected));
    if (!W.sources.length && running() && W.status.run.step === 'search') {
      el.innerHTML = `<div class="card pad stack">${'<div class="skeleton" style="height:96px"></div>'.repeat(3)}</div>`; return;
    }
    const DOC = { uploaded: '⏸ ' + t('not indexed'), processed: '✓ ' + t('indexed') };
    el.innerHTML = `
      ${log ? `<div class="card funnel"><div><b>${log.found}</b><span>${t('API results')}</span></div><div><b>${log.unique}</b><span>${t('After deduplication')}</span></div>
        <div><b>${log.screened ?? '—'}</b><span>${t('Screened by the LLM')}</span></div><div><b style="color:var(--good)">${log.added}</b><span>${t('Selected')}</span></div><div><b style="color:var(--ink-3)">${log.excluded ?? 0}</b><span>${t('Excluded (still shown)')}</span></div></div>` : ''}
      ${log && log.errors && log.errors.length ? `<div class="alert warn" style="margin-bottom:14px"><div><b>${t('Some search sources returned errors:')}</b> ${esc(log.errors.map(tm).join('; '))}</div></div>` : ''}
      <div class="spread" style="margin-bottom:14px">
        <div class="seg" id="sf">${[['all', t('All ({0})', W.sources.length)], ['on', t('In use ({0})', sel.length)], ['off', t('Not used ({0})', W.sources.length - sel.length)]].map(([k, l]) => `<button class="${filter === k ? 'on' : ''}" data-v="${k}">${l}</button>`).join('')}</div>
        <button class="btn primary" data-run id="go" ${sel.length ? '' : 'data-block disabled'}>${t('Index → Analyse → Report')}</button>
      </div>
      ${!W.sources.length ? `<div class="card empty"><div class="big">📚</div><h3>${t('No papers yet')}</h3><p>${W.plan && W.plan.approved_by_user ? t('Run the search with the approved plan, or upload PDFs below.') : t('Approve the plan in the Plan tab and search, or upload PDFs below.')}</p>
        ${W.plan && W.plan.approved_by_user ? `<button class="btn primary" data-run id="srch">${t('Search for papers')}</button>` : `<button class="btn" data-goto="plan">${t('Go to the Plan tab')}</button>`}</div>` : ''}
      <div id="srcs">${list.map(srcCard).join('')}</div>
      <h3 class="h2">${t('PDF documents')}</h3>
      <div class="grid2">
        <div class="card pad"><div class="drop" id="drop"><div style="font-size:26px">📄</div><b>${t('Drop a PDF here')}</b><div class="small muted" style="margin:4px 0 10px">${t('or choose a file · PDF with a text layer · up to 25 MB')}</div>
          <input type="file" id="file" accept="application/pdf,.pdf" hidden><button class="btn sm" id="pick">${t('Choose file…')}</button></div>
          <label class="field" style="margin:12px 0 0"><span class="small">${t('Attach to source')}</span><select class="input" id="target"><option value="">${t('New document (its own source)')}</option>
            ${W.sources.filter((s) => s.source_type !== 'upload').map((s) => `<option value="${s.id}">[${s.cite_key}] ${esc(s.title.slice(0, 70))}</option>`).join('')}</select></label>
          <p class="small muted" style="margin:10px 0 0">${t('Upload only documents you have the right to use. After uploading, run indexing again to include the PDF in the analysis.')}</p></div>
        <div class="card pad"><div class="section-title">${t('Uploaded')} <small>${t('{0} files', W.docs.length)}</small></div>
          ${W.docs.length ? W.docs.map((d) => `<div class="doc" data-id="${d.id}"><span class="ico">PDF</span><div style="flex:1;min-width:0"><div style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(d.filename)}</div>
            <div class="small muted">${t('{0} pages', d.page_count)} · ${DOC[d.processing_status] || '✕ ' + esc(tm(d.error_message || t('error')))}</div></div>
            <button class="icon-btn" data-deldoc title="${esc(t('Delete PDF'))}" aria-label="${esc(t('Delete PDF'))}">🗑</button></div>`).join('') : `<p class="muted small">${t('No PDFs yet.')}</p>`}</div>
      </div>`;
    $$('#sf button').forEach((b) => b.onclick = () => { W.srcFilter = b.dataset.v; tabSources(el); });
    const go = $('#go'); if (go) go.onclick = () => startStep('process', true, go);
    const sr = $('#srch'); if (sr) sr.onclick = () => startStep('search', false, sr);
    $$('[data-goto]', el).forEach((b) => b.onclick = () => $(`.tab[data-tab="${b.dataset.goto}"]`).click());
    $$('.src [data-toggle]', el).forEach((tg) => tg.onchange = async () => {
      const id = +tg.closest('.src').dataset.id;
      try {
        const s = await api('PATCH', `/api/research/${W.pid}/sources/${id}`, { json: { selected: tg.checked } });
        W.sources = W.sources.map((x) => x.id === id ? s : x);
        tabSources(el); const c = $('.tab[data-tab=sources] .count'); if (c) c.textContent = W.sources.filter((x) => x.selected).length;
      } catch (e) { tg.checked = !tg.checked; fail(e); }
    });
    $$('[data-more]', el).forEach((b) => b.onclick = () => { const a = b.previousElementSibling; a.classList.toggle('clamp'); b.textContent = a.classList.contains('clamp') ? t('Show more') : t('Show less'); });
    $$('[data-detail]', el).forEach((b) => b.onclick = () => sourceDrawer(b.dataset.detail));
    // upload
    const drop = $('#drop'), file = $('#file');
    $('#pick').onclick = () => file.click();
    const upload = async (f) => {
      if (!f) return;
      if (!/\.pdf$/i.test(f.name)) return toast(t('Only PDF files are accepted.'), 'bad');
      const fd = new FormData(); fd.append('file', f);
      if ($('#target').value) fd.append('source_id', $('#target').value);
      drop.innerHTML = `<span class="spin"></span> ${t('Uploading and checking the PDF…')}`;
      try { await api('POST', `/api/research/${W.pid}/documents`, { form: fd }); toast(t('PDF uploaded.'), 'good'); }
      catch (e) { fail(e); }
      await loadAll(); tabSources(el);
    };
    file.onchange = () => upload(file.files[0]);
    drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('over'); };
    drop.ondragleave = () => drop.classList.remove('over');
    drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove('over'); upload(e.dataTransfer.files[0]); };
    $$('[data-deldoc]', el).forEach((b) => b.onclick = () => {
      const row = b.closest('.doc');
      if (row.nextElementSibling && row.nextElementSibling.classList.contains('alert')) return;
      confirmBox(row, t('Delete this PDF and its indexed passages?'), t('Delete'), async () => {
        try { await api('DELETE', `/api/research/${W.pid}/documents/${row.dataset.id}`); toast(t('PDF deleted.'), 'good'); await loadAll(); tabSources(el); } catch (e) { fail(e); }
      });
    });
    $$('button[data-run]', el).forEach((b) => b.disabled = running() || b.hasAttribute('data-block'));
  }

  function srcCard(s) {
    const v = VER[s.verification_status] || [s.verification_status, 'warn'];
    const link = linkOf(s);
    return `<article class="card src ${s.selected ? '' : 'off'}" data-id="${s.id}">
      <span class="key">${esc(s.cite_key)}</span>
      <div style="min-width:0">
        <div class="src-title">${esc(s.title)}</div>
        <div class="src-meta">${esc(authors(s.authors_json))} · ${esc(String(s.publication_year || 'n.d.'))}${s.venue ? ' · <i>' + esc(s.venue) + '</i>' : ''}</div>
        <div class="badges">${badge(PROVIDERS[s.provider] ? PROVIDERS[s.provider][0] : s.provider, 'outline')}${badge(v[0], v[1])}${s.relevance ? badge(REL[s.relevance][0], REL[s.relevance][1]) : ''}${s.missing_fields && s.missing_fields.length ? badge(t('Missing: {0}', s.missing_fields.join(', ')), 'warn') : ''}</div>
        ${s.relevance_reason ? `<div class="reason"><b>${t('Screening reason:')}</b> ${esc(s.relevance_reason)}</div>` : ''}
        ${s.abstract ? `<div class="abstract clamp">${esc(s.abstract)}</div><button class="linkish" data-more>${t('Show more')}</button>` : `<div class="abstract"><i>${t('The source provides no abstract.')}</i></div>`}
      </div>
      <div class="src-actions">
        <label class="switch"><input type="checkbox" data-toggle ${s.selected ? 'checked' : ''} ${running() ? 'disabled' : ''} aria-label="${esc(t('Use source {0}', s.cite_key))}"> ${t('Use')}</label>
        ${link ? `<a class="btn sm" href="${esc(link)}" target="_blank" rel="noopener">${t('Open source')} ↗</a>` : ''}
        <button class="btn sm ghost" data-detail="${esc(s.cite_key)}">${t('Details')}</button>
      </div></article>`;
  }

  // ------------------------------------------------------------------ tab: analysis
  function tabAnalysis(el) {
    const an = W.analyses;
    const ctx = { sources: Object.fromEntries(W.sources.map((s) => [s.cite_key, s])) };
    if (!an || !an.source_summary.length) {
      el.innerHTML = running() && ['process', 'analyze'].includes(W.status.run.step)
        ? `<div class="card pad stack"><div class="skeleton" style="height:200px"></div><div class="skeleton" style="height:140px"></div></div>`
        : `<div class="card empty"><div class="big">🧪</div><h3>${t('No analysis yet')}</h3><p>${t('Select sources in the Sources tab, then run indexing and analysis.')}</p>
          <div class="row" style="justify-content:center"><button class="btn" data-goto="sources">${t('Go to the Sources tab')}</button><button class="btn primary" data-run id="an" ${W.sources.some((s) => s.selected) ? '' : 'data-block disabled'}>${t('Index and analyse')}</button></div></div>`;
      $$('[data-goto]', el).forEach((b) => b.onclick = () => $(`.tab[data-tab="${b.dataset.goto}"]`).click());
      const b = $('#an'); if (b) b.onclick = () => startStep('process', true, b);
      return;
    }
    const comp = an.comparison && an.comparison[0];
    const nr = `<span class="muted"><i>${t('not stated')}</i></span>`;
    const pts = (arr) => arr && arr.length ? `<ul class="points">${arr.map((p) => `<li>${cited(p.text, p.citations, ctx)}</li>`).join('')}</ul>` : `<p class="muted small">${t('None.')}</p>`;
    const COLS = [['objective', t('Objective')], ['method', t('Method')], ['data', t('Data')], ['results', t('Results')], ['limitations', t('Limitations')]];
    el.innerHTML = `
      <div class="spread" style="margin-bottom:6px"><p class="muted" style="margin:0">${t('{0} sources analysed · {1} sub-questions · click', an.source_summary.length, an.synthesis.length)} <span class="cite" style="cursor:default">S1</span> ${t('to see a source')}</p>
        <span class="row"><button class="btn sm" data-run id="rean">${t('Run analysis again')}</button></span></div>
      ${comp ? `<h3 class="h2">${t('Comparison of studies')}</h3>
        <div class="table-wrap"><table><thead><tr><th>${t('Source')}</th>${COLS.map(([, l]) => `<th>${l}</th>`).join('')}</tr></thead><tbody>
        ${comp.table.map((r) => `<tr><td>${MD.inline('[' + r.cite_key + ']', ctx)}</td>${COLS.map(([k]) => r[k] ? `<td>${esc(r[k])}</td>` : `<td class="nr">${nr}</td>`).join('')}</tr>`).join('')}
        </tbody></table></div>
        <div class="grid2" style="margin-top:16px"><div class="card pad"><div class="section-title">${t('Similarities')}</div>${pts(comp.similarities)}</div>
          <div class="card pad"><div class="section-title">${t('Differences')}</div>${pts(comp.differences)}</div></div>
        <div class="card pad" style="margin-top:16px"><div class="section-title">${t('Research gaps')} <small>${t('Suggestions, not conclusions')}</small></div>${pts(comp.research_gaps)}</div>` : ''}
      <h3 class="h2">${t('Answer to each sub-question')}</h3>
      ${an.synthesis.map((s, i) => `<div class="card subq"><h4><span>${i + 1}. ${esc(s.question)}</span>${badge(...SYN[s.status])}</h4>
        ${s.paragraphs.length ? s.paragraphs.map((p) => `<p>${cited(p.text, p.citations, ctx)}</p>`).join('') : `<p class="muted">${t('The collected sources give no evidence for this question.')}</p>`}
        ${s.evidence && s.evidence.length ? `<details class="ev-list"><summary>${t('Retrieved evidence passages ({0})', s.evidence.length)}</summary>
          ${s.evidence.map((e) => `<div class="passage"><div class="ph">${MD.inline('[' + e.cite_key + ']', ctx)}<span>${e.page ? t('page {0}', e.page) : 'abstract'}</span><span>${t('similarity {0}', Number(e.score).toFixed(2))}</span></div>${esc(e.text.slice(0, 600))}${e.text.length > 600 ? '…' : ''}</div>`).join('')}</details>` : ''}</div>`).join('')}
      <h3 class="h2">${t('Summary of each source')}</h3>
      <div class="sum-grid">${an.source_summary.map((x) => { const s = ctx.sources[x.cite_key] || {}; return `<div class="card sum">
        <div class="row">${MD.inline('[' + x.cite_key + ']', ctx)}${badge(x.basis === 'abstract' ? t('Based on the abstract') : t('Based on the full-text PDF'), x.basis === 'abstract' ? '' : 'info')}</div>
        <div style="font-weight:650;margin-top:8px">${esc(s.title || '')}</div><p style="margin:8px 0 0;font-size:13.5px">${esc(x.summary)}</p>
        <dl>${COLS.map(([k, l]) => `<dt>${l}</dt><dd>${x[k] ? esc(x[k]) : nr}</dd>`).join('')}</dl></div>`; }).join('')}</div>`;
    $('#rean').onclick = (e) => startStep('analyze', false, e.currentTarget);
    $$('button[data-run]', el).forEach((b) => b.disabled = running());
  }

  // ------------------------------------------------------------------ tab: report
  function tabReport(el) {
    const r = W.report;
    if (!r) {
      const ready = W.analyses && W.analyses.source_summary.length;
      el.innerHTML = running() && W.status.run.step === 'report'
        ? `<div class="card pad stack"><div class="skeleton" style="height:30px;width:60%"></div><div class="skeleton" style="height:400px"></div></div>`
        : `<div class="card empty"><div class="big">📄</div><h3>${t('No report yet')}</h3><p>${ready ? t('The analysis is ready; you can create the report.') : t('Run the analysis before creating the report.')}</p>
          <button class="btn primary" data-run id="mkrep" ${ready ? '' : 'data-block disabled'}>${t('Create report')}</button></div>`;
      const b = $('#mkrep'); if (b) b.onclick = () => startStep('report', false, b);
      return;
    }
    if (W.editing) return reportEditor(el);
    const v = r.validation_json, sup = v.support || [];
    const ok = sup.filter((x) => x.verdict === 'supported').length, rev = sup.filter((x) => x.revised).length;
    const ctx = { sources: Object.fromEntries(W.sources.map((s) => [s.cite_key, s])) };
    const { html, toc } = MD.render(r.content_markdown, ctx);
    const issues = [
      ...(v.invalid_keys || []).map((k) => ['bad', t('Citation {0} does not exist in this session', `<b>${esc(k)}</b>`)]),
      ...(v.unselected_keys || []).map((k) => ['warn', t('{0} is cited but is not among the sources in use', `<b>${esc(k)}</b>`)]),
      ...(v.unverified_keys || []).map((k) => ['warn', t('The DOI of source {0} could not be verified', `<b>${esc(k)}</b>`)]),
      ...(v.uncited_sentences || []).map((u) => ['warn', t('Paragraph without citation: “{0}…”', esc(u.sentence.slice(0, 120)))]),
      ...sup.filter((x) => x.verdict === 'not_supported').map((x) => ['bad', t('Claim not confirmed by its sources: “{0}…”', esc((x.text || '').slice(0, 110)))]),
    ];
    const metric = (n, label, cls) => `<div class="metric ${cls}"><b>${n}</b><span>${label}</span></div>`;
    el.innerHTML = `<div class="report-wrap">
      <article class="card doc-body" id="doc" lang="${esc(W.project.language)}">${html}</article>
      <aside class="side-panel">
        <div class="card pad"><div class="spread" style="margin-bottom:10px"><b>${t('Citation check')}</b><span class="small muted">v${r.version}${v.edited_by_user ? ' · ' + t('edited') : ''}</span></div>
          <div class="metrics">
            ${metric((v.used_keys || []).length, t('sources cited'), '')}
            ${metric((v.invalid_keys || []).length, t('invalid IDs'), (v.invalid_keys || []).length ? 'bad' : 'good')}
            ${metric((v.uncited_sentences || []).length, t('paragraphs without citation'), (v.uncited_sentences || []).length ? 'warn' : 'good')}
            ${metric(sup.length ? `${ok}/${sup.length}` : '—', t('claims supported'), sup.length && ok === sup.length ? 'good' : sup.length ? 'warn' : '')}
          </div>
          ${rev ? `<p class="small muted" style="margin:10px 0 0">${t('{0} paragraphs were rewritten by the agent to match the evidence.', rev)}</p>` : ''}
          ${issues.length ? `<details style="margin-top:12px"${issues.some((i) => i[0] === 'bad') ? ' open' : ''}><summary class="small" style="cursor:pointer;font-weight:600">${t('{0} issues to review', issues.length)}</summary>${issues.map(([c, txt]) => `<div class="check-item">${badge(c === 'bad' ? t('Error') : t('Note'), c)} ${txt}</div>`).join('')}</details>`
            : `<div class="alert good small" style="margin-top:12px">${t('No citation problems found.')}</div>`}
          ${sup.length ? `<button class="btn sm block" id="sup" style="margin-top:12px">${t('See each claim')}</button>` : ''}
        </div>
        <div class="card pad"><b style="display:block;margin-bottom:10px">${t('Export and edit')}</b>
          <div class="row"><a class="btn sm" href="/api/research/${W.pid}/export?format=md" download>⬇ Markdown</a><a class="btn sm" href="/api/research/${W.pid}/export?format=pdf" download>⬇ PDF</a></div>
          <div class="row" style="margin-top:8px"><button class="btn sm" id="edit">✎ ${t('Edit')}</button><button class="btn sm" data-run id="regen">↻ ${t('Regenerate')}</button></div></div>
        ${toc.length ? `<div class="card pad toc"><b style="display:block;margin-bottom:6px">${t('Contents')}</b>${toc.map((x) => `<a href="#${x.id}" data-toc>${esc(x.text)}</a>`).join('')}</div>` : ''}
      </aside></div>`;
    $$('[data-toc]', el).forEach((a) => a.onclick = (e) => { e.preventDefault(); $('#' + a.getAttribute('href').slice(1)).scrollIntoView({ behavior: 'smooth' }); });
    $('#edit').onclick = () => { W.editing = true; tabReport(el); };
    $('#regen').onclick = (e) => startStep('report', false, e.currentTarget);
    const s = $('#sup'); if (s) s.onclick = () => openDrawer(`<h2 id="drawer-title">${t('Check of each claim')}</h2><p class="muted small">${t('Each claim is checked again against the evidence passages of the sources it cites.')}</p>` +
      sup.map((c) => `<div class="check-item"><div class="row">${badge(...VERDICT[c.verdict])}${c.revised ? badge(t('Rewritten'), 'info') : ''}${MD.inline('[' + (c.citations || []).join(', ') + ']', ctx)}</div>
        <div style="margin-top:6px">${esc(c.text || '')}</div>${c.revised && c.original ? `<div class="why"><b>${t('Original:')}</b> ${esc(c.original)}</div>` : ''}<div class="why">${esc(c.reason || '')}</div></div>`).join(''));
    $$('button[data-run]', el).forEach((b) => b.disabled = running());
  }

  function reportEditor(el) {
    const r = W.report;
    const ctx = { sources: Object.fromEntries(W.sources.map((s) => [s.cite_key, s])) };
    el.innerHTML = `<div class="alert info" style="margin-bottom:14px"><div style="flex:1">${t('Edit the Markdown on the left and see the preview on the right. Saving creates a new version and checks every citation again — IDs that do not exist are flagged.')}</div></div>
      <div class="editor"><textarea class="textarea" id="md" spellcheck="false" aria-label="${esc(t('Markdown content'))}">${esc(r.content_markdown)}</textarea><div class="card doc-body preview" id="pv"></div></div>
      <div class="sticky-actions"><button class="btn" id="cancel">${t('Cancel')}</button><button class="btn primary" id="savemd">${t('Save version {0}', r.version + 1)}</button></div>`;
    const ta = $('#md'), pv = $('#pv');
    let tmr;
    const draw = () => { pv.innerHTML = MD.render(ta.value, ctx).html; };
    ta.oninput = () => { clearTimeout(tmr); tmr = setTimeout(draw, 200); };
    draw();
    $('#cancel').onclick = () => { W.editing = false; tabReport(el); };
    $('#savemd').onclick = async (e) => {
      busy(e.currentTarget, true, t('Saving and checking…'));
      try {
        W.report = await api('PUT', `/api/research/${W.pid}/report`, { json: { content_markdown: ta.value } });
        W.editing = false;
        const bad = W.report.validation_json.invalid_keys || [];
        toast(bad.length ? t('Saved. Invalid citations found: {0}', bad.join(', ')) : t('New version saved; citations are valid.'), bad.length ? 'bad' : 'good');
        tabReport(el);
      } catch (err) { busy(e.currentTarget, false); fail(err); }
    };
  }

  // ------------------------------------------------------------------ boot
  initChrome();
  refreshHealth();
  setInterval(refreshHealth, 30000);
  route();
})();
