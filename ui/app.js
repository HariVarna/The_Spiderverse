/**
 * ARACHNOS / SPIDEY — Dashboard V2 UI Controller
 */
const api = window.spideyApi;
let currentSessionId = 'default';
let voiceOn = true;
let presentingScreen = false;
let presentInterval = null;
let lastScreenObjectUrl = null;
let pendingApproval = null;

marked.setOptions({
  highlight: function(code, lang) {
    if (lang && hljs.getLanguage(lang)) {
      return hljs.highlight(code, { language: lang }).value;
    }
    return hljs.highlightAuto(code).value;
  },
  breaks: true
});

api.onUnauthorized = () => showLoginModal();

function escapeHtml(text) {
  const div = document.createElement('div');
  div.textContent = text == null ? '' : String(text);
  return div.innerHTML;
}

function ts(iso) {
  if (iso) {
    const d = new Date(iso);
    if (!isNaN(d.getTime())) return d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  }
  return new Date().toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

// ── Auth ───────────────────────────────────────────────────────────────────────
function showLoginModal() {
  document.getElementById('login-overlay').classList.add('active');
  document.getElementById('login-pass').focus();
}

async function doLogin() {
  const pass = document.getElementById('login-pass').value;
  const err = document.getElementById('login-err');
  try {
    const d = await api.login(pass);
    api.setToken(d.token);
    document.getElementById('login-overlay').classList.remove('active');
    document.getElementById('login-pass').value = '';
    err.style.display = 'none';
    await refreshAllOnLogin();
  } catch (e) {
    err.textContent = e.message || 'Invalid passcode';
    err.style.display = 'block';
  }
}

async function doLogout() {
  if (presentingScreen) await toggleScreenPresent();
  try { await api.logout(); } catch (_) {}
  api.setToken('');
  showLoginModal();
}

async function refreshAllOnLogin() {
  await Promise.all([updateStatus(), loadSessions(), loadOverview()]);
}

// ── Navigation ─────────────────────────────────────────────────────────────────
function toggleSidebar() {
  document.getElementById('sidebar').classList.toggle('open');
}

function sw(name, el) {
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.sb-item').forEach(i => i.classList.remove('active'));
  const panel = document.getElementById('panel-' + name);
  if (panel) panel.classList.add('active');
  if (el) el.classList.add('active');
  if (window.innerWidth <= 900) document.getElementById('sidebar').classList.remove('open');

  if (name === 'overview') loadOverview();
  if (name === 'chat') loadChatHistory();
  if (name === 'memory') loadMemory();
  if (name === 'automation') loadAutomation();
  if (name === 'tasks') loadTasks();
  if (name === 'integrations') loadIntegrations();
  if (name === 'settings') loadSettings();
}

// ── Overview Workspace ─────────────────────────────────────────────────────────
async function loadOverview() {
  const body = document.getElementById('overview-body');
  if (!api.getToken()) return;
  try {
    const [st, hlth, vs, integ] = await Promise.all([
      api.status(currentSessionId),
      api.health(),
      api.voiceStatus(),
      api.integrations(),
    ]);
    const connectedCount = ['groq', 'elevenlabs', 'tavily', 'telegram', 'notion'].filter(k => integ[k] && integ[k].configured).length;
    body.innerHTML = `
      <div class="grid-4">
        <div class="card">
          <div class="card-label">SYSTEM HEALTH</div>
          <div class="card-value"><span class="badge badge-ok">${escapeHtml(hlth.status.toUpperCase())}</span></div>
          <div class="card-sub">Uptime: ${escapeHtml(st.uptime)}</div>
        </div>
        <div class="card">
          <div class="card-label">AI PROVIDER / MODEL</div>
          <div class="card-value" style="font-size:14px;">${escapeHtml(st.model)}</div>
          <div class="card-sub">Provider: ${escapeHtml(integ.groq.provider)}</div>
        </div>
        <div class="card">
          <div class="card-label">MEMORY &amp; SESSION</div>
          <div class="card-value">${escapeHtml(String(st.memory.facts))} facts</div>
          <div class="card-sub">${escapeHtml(String(st.memory.conversations))} turns · session: ${escapeHtml(currentSessionId)}</div>
        </div>
        <div class="card">
          <div class="card-label">ACTIVE TASKS &amp; VOICE</div>
          <div class="card-value">${escapeHtml(String(st.queue_depth))} queued</div>
          <div class="card-sub">Voice: ${vs.muted ? 'Muted' : escapeHtml(vs.provider)} · ${connectedCount}/5 integrations</div>
        </div>
      </div>
      <div class="grid-2">
        <div class="card">
          <div class="card-label">ACTIVE INTEGRATIONS</div>
          <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:8px;">
            ${['groq', 'elevenlabs', 'tavily', 'telegram', 'notion'].map(k => {
              const ok = integ[k] && integ[k].configured;
              return `<span class="badge ${ok ? 'badge-ok' : 'badge-warn'}">${escapeHtml(k.toUpperCase())}: ${ok ? 'READY' : 'UNSET'}</span>`;
            }).join('')}
          </div>
        </div>
        <div class="card">
          <div class="card-label">QUICK ACTIONS</div>
          <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:8px;">
            <button class="btn-sm" onclick="sw('chat', document.querySelectorAll('.sb-item')[1])">Open Terminal</button>
            <button class="btn-sm" onclick="sw('memory', document.querySelectorAll('.sb-item')[2])">Browse Memory</button>
            <button class="btn-sm" onclick="sw('automation', document.querySelectorAll('.sb-item')[3])">Automation Hub</button>
            <button class="btn-sm" onclick="sw('tasks', document.querySelectorAll('.sb-item')[4])">Task Queue</button>
          </div>
        </div>
      </div>`;
  } catch (e) {
    body.innerHTML = `<div class="empty-state">[ERROR] ${escapeHtml(e.message)}</div>`;
  }
}

// ── Markdown & Chat ────────────────────────────────────────────────────────────
function renderFormattedText(text) {
  try {
    const rawHtml = marked.parse(text || '');
    const cleanHtml = (typeof DOMPurify !== 'undefined')
      ? DOMPurify.sanitize(rawHtml, {
          ALLOWED_URI_REGEXP: /^(?:https?:|mailto:|#)/i,
          FORBID_TAGS: ['style', 'iframe', 'object', 'embed', 'form', 'input'],
          FORBID_ATTR: ['onerror', 'onload', 'onclick', 'onmouseover', 'style']
        })
      : escapeHtml(text || '');
    const temp = document.createElement('div');
    temp.innerHTML = cleanHtml;
    temp.querySelectorAll('a').forEach(a => {
      const href = a.getAttribute('href') || '';
      if (!/^(https?:|mailto:|#)/i.test(href)) {
        a.removeAttribute('href');
      } else {
        a.setAttribute('target', '_blank');
        a.setAttribute('rel', 'noopener noreferrer');
      }
    });
    temp.querySelectorAll('pre').forEach(pre => {
      const code = pre.querySelector('code');
      const lang = code ? (code.className.match(/language-(\w+)/) || [])[1] || 'code' : 'code';
      const wrapper = document.createElement('div');
      wrapper.className = 'code-block-wrapper';
      wrapper.innerHTML = `
        <div class="code-header">
          <span>[${escapeHtml(lang.toUpperCase())}]</span>
          <button class="copy-btn" onclick="copyCode(this)">[COPY]</button>
        </div>`;
      pre.parentNode.insertBefore(wrapper, pre);
      wrapper.appendChild(pre);
    });
    return temp.innerHTML;
  } catch (_) {
    return escapeHtml(text || '');
  }
}

function copyCode(btn) {
  const code = btn.closest('.code-block-wrapper').querySelector('code').innerText;
  navigator.clipboard.writeText(code);
  btn.textContent = '[COPIED]';
  setTimeout(() => btn.textContent = '[COPY]', 1800);
}

function copyMsg(btn) {
  const text = btn.closest('.msg').querySelector('.msg-body').innerText;
  navigator.clipboard.writeText(text);
  btn.textContent = '[COPIED]';
  setTimeout(() => btn.textContent = '[COPY]', 1800);
}

function speakMsg(btn) {
  const text = btn.closest('.msg').querySelector('.msg-body').innerText;
  speakBrowser(text);
}

function addMsg(who, text, timestampIso = null) {
  const log = document.getElementById('chat-log');
  const div = document.createElement('div');
  div.className = 'msg';
  const isSp = who === 'SPIDEY';
  const formatted = isSp ? renderFormattedText(text) : escapeHtml(text);
  div.innerHTML = `
    <div class="msg-hdr">
      <span class="who ${isSp ? 'sp' : 'usr'}">[${escapeHtml(who)}]</span>
      <span class="ts">${escapeHtml(ts(timestampIso))}</span>
    </div>
    <div class="msg-body">${formatted}</div>
    ${isSp ? `<div class="msg-actions">
      <button class="act-btn" onclick="speakMsg(this)">[SPEAK]</button>
      <button class="act-btn" onclick="copyMsg(this)">[COPY]</button>
    </div>` : ''}`;
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
  return div.querySelector('.msg-body');
}

async function loadSessions() {
  if (!api.getToken()) return;
  try {
    const d = await api.listSessions();
    const sel = document.getElementById('session-select');
    const sessions = d.sessions || [];
    const ids = new Set(sessions.map(s => s.id));
    if (!ids.has('default')) sessions.unshift({ id: 'default', title: 'default' });
    sel.innerHTML = sessions.map(s =>
      `<option value="${escapeHtml(s.id)}" ${s.id === currentSessionId ? 'selected' : ''}>${escapeHtml(s.id)}${s.title && s.title !== s.id ? ' — ' + escapeHtml(s.title) : ''}</option>`
    ).join('');
  } catch (_) {}
}

async function switchSession(sid) {
  currentSessionId = sid || 'default';
  document.getElementById('tb-session-badge').textContent = `session: ${currentSessionId}`;
  await loadChatHistory();
  await updateStatus();
}

async function createNewSession() {
  const title = prompt('New session title:', 'Work Session');
  if (!title) return;
  try {
    const d = await api.createSession(title);
    currentSessionId = d.session.id;
    document.getElementById('tb-session-badge').textContent = `session: ${currentSessionId}`;
    await loadSessions();
    await loadChatHistory();
  } catch (e) {
    alert(e.message);
  }
}

async function deleteCurrentSession() {
  if (currentSessionId === 'default') {
    await clearSession();
    return;
  }
  if (!confirm(`Delete session '${currentSessionId}'?`)) return;
  try {
    await api.deleteSession(currentSessionId);
    currentSessionId = 'default';
    document.getElementById('tb-session-badge').textContent = 'session: default';
    await loadSessions();
    await loadChatHistory();
  } catch (e) {
    alert(e.message);
  }
}

async function loadChatHistory() {
  if (!api.getToken()) return;
  const log = document.getElementById('chat-log');
  log.innerHTML = '<div class="empty-state">Loading history...</div>';
  try {
    const d = await api.getHistory(currentSessionId, 30);
    log.innerHTML = '';
    const hist = d.history || [];
    if (!hist.length) {
      addMsg('SPIDEY', 'Session ready, boss. Ask me anything.');
      return;
    }
    hist.forEach(item => {
      addMsg('YOU', item.user_msg, item.created_at);
      addMsg('SPIDEY', item.ai_msg, item.created_at);
    });
  } catch (e) {
    log.innerHTML = `<div class="empty-state">[ERROR] ${escapeHtml(e.message)}</div>`;
  }
}

async function clearSession() {
  await api.clearHistory(currentSessionId);
  document.getElementById('chat-log').innerHTML = '';
  addMsg('SPIDEY', 'Session cleared, boss.');
}

async function send(override) {
  const input = document.getElementById('cmd-input');
  const msg = override || input.value.trim();
  if (!msg) return;
  input.value = '';
  addMsg('YOU', msg);
  document.getElementById('typing').classList.add('show');
  const bubble = addMsg('SPIDEY', '');
  try {
    const res = await api.chatStream(msg, currentSessionId, false);
    if (!res.ok) {
      let errMsg = `HTTP ${res.status}`;
      try { const e = await res.json(); errMsg = e.detail || errMsg; } catch (_) {}
      bubble.textContent = `[ERROR] ${errMsg}`;
      document.getElementById('typing').classList.remove('show');
      return;
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let full = '';
    let buffer = '';
    let streamDone = false;
    while (!streamDone) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() || '';
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue;
        const text = line.slice(6);
        if (text.trim() === '[DONE]') { streamDone = true; break; }
        if (text.startsWith('[ERROR]')) { bubble.textContent = text; streamDone = true; break; }
        full += text;
        bubble.innerHTML = renderFormattedText(full);
        document.getElementById('chat-log').scrollTop = document.getElementById('chat-log').scrollHeight;
      }
    }
  } catch (e) {
    bubble.textContent = `[ERROR] ${e.message || 'Cannot reach SPIDEY server.'}`;
  }
  document.getElementById('typing').classList.remove('show');
  updateStatus();
}

// ── Memory Workspace ───────────────────────────────────────────────────────────
async function loadMemory() {
  const body = document.getElementById('memory-body');
  body.innerHTML = '<div class="empty-state">Loading memory storage...</div>';
  try {
    const q = document.getElementById('mem-search-input').value.trim();
    const cat = document.getElementById('mem-cat-filter').value;
    const [srch, prof, stats, cats] = await Promise.all([
      api.memorySearch(q, cat),
      api.memoryProfile(),
      api.memoryStats(),
      api.memoryCategories(),
    ]);

    const sel = document.getElementById('mem-cat-filter');
    const prev = sel.value;
    const catKeys = Object.keys(cats.categories || {});
    sel.innerHTML = '<option value="">All categories</option>' + catKeys.map(c =>
      `<option value="${escapeHtml(c)}" ${c === prev ? 'selected' : ''}>${escapeHtml(c)} (${cats.categories[c]})</option>`
    ).join('');

    const facts = srch.results || [];
    const profile = prof.profile || {};
    const profKeys = Object.keys(profile);

    let html = `
      <div class="grid-4">
        <div class="card"><div class="card-label">CONVERSATIONS</div><div class="card-value">${escapeHtml(String(stats.conversations))}</div></div>
        <div class="card"><div class="card-label">FACTS</div><div class="card-value">${escapeHtml(String(stats.facts))}</div></div>
        <div class="card"><div class="card-label">PROFILE KEYS</div><div class="card-value">${escapeHtml(String(stats.profile_keys))}</div></div>
        <div class="card"><div class="card-label">SESSIONS</div><div class="card-value">${escapeHtml(String(stats.sessions || 0))}</div></div>
      </div>`;

    html += `<div class="card" style="margin-bottom:14px;"><div class="card-label">OWNER PROFILE</div>`;
    if (!profKeys.length) {
      html += `<div class="empty-state">No profile data stored yet.</div>`;
    } else {
      html += `<div class="grid-4" style="margin-bottom:0;margin-top:8px;">` +
        profKeys.map(k => `<div class="item-row"><div class="item-meta">${escapeHtml(k)}</div><div>${escapeHtml(profile[k].value)}</div></div>`).join('') +
        `</div>`;
    }
    html += `</div>`;

    html += `<div class="card"><div class="card-label">MEMORIES (${facts.length})</div>`;
    if (!facts.length) {
      html += `<div class="empty-state">No matching memories found.</div>`;
    } else {
      html += facts.map(f => `
        <div class="item-row">
          <div class="item-meta">
            <span>[${escapeHtml(String(f.category).toUpperCase())}] · imp:${escapeHtml(String(f.importance || 5))} · ${escapeHtml(String(f.timestamp))}</span>
            <span style="display:flex;gap:6px;">
              <button class="act-btn" onclick="editFactPrompt('${escapeHtml(f.id)}', '${escapeHtml(f.fact).replace(/'/g, '&#39;')}')">[EDIT]</button>
              <button class="act-btn" onclick="deleteFactUI('${escapeHtml(f.id)}')">[DELETE]</button>
            </span>
          </div>
          <div>${escapeHtml(f.fact)}</div>
        </div>`).join('');
    }
    html += `</div>`;
    body.innerHTML = html;
  } catch (e) {
    body.innerHTML = `<div class="empty-state">[ERROR] ${escapeHtml(e.message)}</div>`;
  }
}

async function promptAddFact() {
  const fact = prompt('Fact to remember:');
  if (!fact) return;
  const cat = prompt('Category (identity, preference, fact, project, goal, technical):', 'fact') || 'fact';
  await api.addFact(fact, cat, 7);
  await loadMemory();
}

async function editFactPrompt(id, currentText) {
  const next = prompt('Edit memory fact:', currentText);
  if (next === null || !next.trim()) return;
  await api.updateFact(id, { fact: next.trim() });
  await loadMemory();
}

async function deleteFactUI(id) {
  if (!confirm('Delete this memory?')) return;
  await api.deleteFact(id);
  await loadMemory();
}

// ── Automation Workspace ───────────────────────────────────────────────────────
async function loadAutomation() {
  const body = document.getElementById('automation-body');
  body.innerHTML = '<div class="empty-state">Loading automation workspace...</div>';
  try {
    const [caps, logRes, appsRes, monRes] = await Promise.all([
      api.automationCapabilities(),
      api.automationLog(),
      api.appsList(),
      api.visionMonitors(),
    ]);
    const browserApps = (appsRes.apps && appsRes.apps.browser_apps) || [];
    const sysApps = (appsRes.apps && appsRes.apps.system_apps) || [];
    const logs = (logRes.log || []).slice().reverse();
    const monitors = monRes.monitors || [];

    body.innerHTML = `
      <div class="grid-2" style="margin-bottom:14px;">
        <div class="card">
          <div class="card-label">SCREEN PRESENTATION &amp; VISION</div>
          <div class="card-sub">Detected monitors: ${monitors.length || 0} · Platform: ${escapeHtml(caps.platform || 'Unknown')}</div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;">
            <button class="btn-sm btn-primary" onclick="toggleScreenPresent()">${presentingScreen ? '[STOP SCREEN]' : '[PRESENT FULL SCREEN]'}</button>
            <button class="btn-sm" onclick="startRegionPresent()">[PRESENT REGION]</button>
            <button class="btn-sm" onclick="analyzeScreenUI()">[ANALYZE SCREEN]</button>
          </div>
          <div id="vision-analysis-out" class="card-sub" style="margin-top:10px;"></div>
        </div>

        <div class="card">
          <div class="card-label">VOICE TYPING &amp; WINDOW CHECK (REQUIRES APPROVAL)</div>
          <div style="display:flex;gap:8px;margin-top:8px;">
            <input type="text" id="auto-type-input" class="input" placeholder="Text to type into active window...">
            <button class="btn-sm" onclick="requestTypeApproval()">[STAGE]</button>
          </div>
          <div style="display:flex;gap:8px;margin-top:8px;">
            <button class="btn-sm" onclick="runReadOnlyAction('get_active_window')">[ACTIVE WINDOW]</button>
            <button class="btn-sm" onclick="runReadOnlyAction('list_windows')">[LIST WINDOWS]</button>
          </div>
          <div id="approval-box" style="margin-top:10px;"></div>
        </div>
      </div>

      <div class="grid-2" style="margin-bottom:14px;">
        <div class="card">
          <div class="card-label">APPLICATION LAUNCHER</div>
          <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;">
            ${browserApps.concat(sysApps).map(a => `<button class="btn-sm" onclick="launchAppUI('${escapeHtml(a)}')">${escapeHtml(a)}</button>`).join('')}
          </div>
          <div id="app-launch-out" class="card-sub" style="margin-top:8px;"></div>
        </div>

        <div class="card">
          <div class="card-label">WHITELISTED FILE ACCESS</div>
          <div style="display:flex;gap:8px;margin-top:8px;">
            <input type="text" id="file-search-q" class="input" placeholder="Search whitelisted files..." onkeydown="if(event.key==='Enter')searchFilesUI()">
            <button class="btn-sm" onclick="searchFilesUI()">[SEARCH]</button>
            <button class="btn-sm" onclick="listFolderUI('downloads')">[DOWNLOADS]</button>
          </div>
          <pre id="file-out" class="card-sub" style="margin-top:8px;white-space:pre-wrap;font-family:var(--mono);"></pre>
        </div>
      </div>

      <div class="card">
        <div class="card-label">AUTOMATION EXECUTION LOG</div>
        ${!logs.length ? '<div class="empty-state">No automation actions recorded yet.</div>' : logs.slice(0, 15).map(l => `
          <div class="item-row">
            <div class="item-meta">
              <span>${escapeHtml(l.action)} (${escapeHtml(l.level)})</span>
              <span class="badge ${l.ok ? 'badge-ok' : 'badge-err'}">${l.ok ? 'OK' : 'BLOCKED/ERR'}</span>
            </div>
            <div style="font-size:12px;">${escapeHtml(l.message)}</div>
          </div>`).join('')}
      </div>`;
    renderApprovalBox();
  } catch (e) {
    body.innerHTML = `<div class="empty-state">[ERROR] ${escapeHtml(e.message)}</div>`;
  }
}

function requestTypeApproval() {
  const txt = document.getElementById('auto-type-input').value;
  if (!txt) return;
  pendingApproval = { type: 'type_text', text: txt };
  renderApprovalBox();
}

function renderApprovalBox() {
  const box = document.getElementById('approval-box');
  if (!box) return;
  if (!pendingApproval) { box.innerHTML = ''; return; }
  box.innerHTML = `
    <div class="item-row" style="border-color:var(--amber);">
      <div class="item-meta"><span>PENDING APPROVAL: ${escapeHtml(pendingApproval.type)}</span></div>
      <div style="font-size:12px;margin-bottom:8px;">Text: "${escapeHtml(pendingApproval.text)}"</div>
      <button class="btn-sm btn-primary" onclick="approvePendingAction()">[APPROVE &amp; EXECUTE]</button>
      <button class="btn-sm" onclick="pendingApproval=null;renderApprovalBox()">[REJECT]</button>
    </div>`;
}

async function approvePendingAction() {
  if (!pendingApproval) return;
  const action = pendingApproval;
  pendingApproval = null;
  try {
    const res = await api.automationType(action.text, true);
    alert(res.result);
    await loadAutomation();
  } catch (e) {
    alert(e.message);
  }
}

async function runReadOnlyAction(action) {
  try {
    const res = await api.automationExecute(action, {}, false);
    alert(Array.isArray(res.data) ? res.data.join('\n') : String(res.data || res.message));
    await loadAutomation();
  } catch (e) {
    alert(e.message);
  }
}

async function analyzeScreenUI() {
  const out = document.getElementById('vision-analysis-out');
  out.textContent = 'Analyzing screen...';
  try {
    const res = await api.visionAnalyze('Describe what is visible on screen.');
    out.textContent = res.analysis;
  } catch (e) {
    out.textContent = `[ERROR] ${e.message}`;
  }
}

async function launchAppUI(app) {
  const out = document.getElementById('app-launch-out');
  try {
    const res = await api.appsOpen(app);
    out.textContent = res.result;
  } catch (e) {
    out.textContent = `[ERROR] ${e.message}`;
  }
}

async function searchFilesUI() {
  const q = document.getElementById('file-search-q').value.trim();
  if (!q) return;
  const out = document.getElementById('file-out');
  const res = await api.filesSearch(q);
  out.textContent = res.results;
}

async function listFolderUI(folder) {
  const out = document.getElementById('file-out');
  const res = await api.filesList(folder);
  out.textContent = res.contents;
}

// ── Tasks Workspace ────────────────────────────────────────────────────────────
async function loadTasks() {
  const list = document.getElementById('task-list');
  try {
    const data = await api.listTasks();
    const queued = data.queued || [];
    const completed = data.completed || [];
    if (!queued.length && !completed.length) {
      list.innerHTML = '<div class="empty-state">Task queue is clear.</div>';
      return;
    }
    let html = '';
    if (queued.length) {
      html += `<div class="card-label">ACTIVE TASKS (${queued.length})</div>` + queued.map(t => `
        <div class="item-row">
          <div class="item-meta">
            <span>#${escapeHtml(t.id)} · ${escapeHtml(t.status.toUpperCase())} (${escapeHtml(t.progress || 'running')})</span>
            <button class="act-btn" onclick="cancelTaskUI('${escapeHtml(t.id)}')">[CANCEL]</button>
          </div>
          <div>${escapeHtml(t.description)}</div>
        </div>`).join('');
    }
    if (completed.length) {
      html += `<div class="card-label" style="margin-top:12px;">TASK HISTORY</div>` + completed.map(t => `
        <div class="item-row">
          <div class="item-meta">
            <span>#${escapeHtml(t.id)}</span>
            <span class="badge ${t.status === 'done' ? 'badge-ok' : t.status === 'cancelled' ? 'badge-warn' : 'badge-err'}">${escapeHtml(t.status.toUpperCase())}</span>
          </div>
          <div>${escapeHtml(t.description)}</div>
          ${t.result ? `<div class="card-sub" style="margin-top:6px;">${escapeHtml(t.result)}</div>` : ''}
        </div>`).join('');
    }
    list.innerHTML = html;
  } catch (e) {
    list.innerHTML = `<div class="empty-state">[ERROR] ${escapeHtml(e.message)}</div>`;
  }
}

async function createTaskFromUI() {
  const inp = document.getElementById('new-task-input');
  const desc = inp.value.trim();
  if (!desc) return;
  inp.value = '';
  await api.createTask(desc, currentSessionId);
  await loadTasks();
  await updateStatus();
}

async function cancelTaskUI(id) {
  try {
    await api.cancelTask(id);
    await loadTasks();
    await updateStatus();
  } catch (e) {
    alert(e.message);
  }
}

// ── Integrations Workspace ─────────────────────────────────────────────────────
async function loadIntegrations() {
  const body = document.getElementById('integrations-body');
  body.innerHTML = '<div class="empty-state">Checking integrations...</div>';
  try {
    const d = await api.integrations();
    const cards = [
      { key: 'groq', title: 'Groq LLM', detail: `Model: ${d.groq.model} · Vision: ${d.groq.vision_model}` },
      { key: 'elevenlabs', title: 'ElevenLabs Voice', detail: `Mode: ${d.elevenlabs.provider} · Piper offline: ${d.elevenlabs.piper_fallback ? 'Ready' : 'Not installed'}` },
      { key: 'tavily', title: 'Tavily Web Search', detail: 'Real-time search tool integration' },
      { key: 'telegram', title: 'Telegram Bot', detail: `Bot token: ${d.telegram.bot_token_set ? 'Set' : 'Missing'} · User ID: ${d.telegram.user_id_set ? 'Set' : 'Missing'}` },
      { key: 'notion', title: 'Notion Workspace', detail: 'Page & database search integration' },
    ];
    body.innerHTML = `<div class="grid-2">` + cards.map(c => {
      const ok = d[c.key] && d[c.key].configured;
      return `<div class="card">
        <div class="item-meta">
          <span class="card-label" style="margin:0;">${escapeHtml(c.title)}</span>
          <span class="badge ${ok ? 'badge-ok' : 'badge-warn'}">${ok ? 'CONFIGURED' : 'NOT CONFIGURED'}</span>
        </div>
        <div class="card-sub" style="margin-top:8px;">${escapeHtml(c.detail)}</div>
      </div>`;
    }).join('') + `</div>`;
  } catch (e) {
    body.innerHTML = `<div class="empty-state">[ERROR] ${escapeHtml(e.message)}</div>`;
  }
}

// ── Settings Workspace ─────────────────────────────────────────────────────────
async function loadSettings() {
  try {
    const d = await api.getSettings();
    document.getElementById('set-owner').value = d.OWNER_NAME || '';
    document.getElementById('set-groq').value = d.GROQ_API_KEY || '';
    document.getElementById('set-eleven').value = d.ELEVENLABS_API_KEY || '';
    document.getElementById('set-tavily').value = d.TAVILY_API_KEY || '';
    document.getElementById('set-notion').value = d.NOTION_TOKEN || '';
    document.getElementById('set-tg-token').value = d.TELEGRAM_BOT_TOKEN || '';
    document.getElementById('set-tg-uid').value = d.TELEGRAM_USER_ID || '';
    document.getElementById('set-web-pass').value = d.WEB_PASSWORD || '';
    document.getElementById('set-db-url').value = d.DATABASE_URL || '';
  } catch (_) {}
}

async function saveSettings() {
  const status = document.getElementById('set-status-msg');
  status.style.display = 'block';
  status.style.color = 'var(--blue)';
  status.textContent = 'Saving settings...';
  const payload = {
    OWNER_NAME: document.getElementById('set-owner').value,
    GROQ_API_KEY: document.getElementById('set-groq').value,
    ELEVENLABS_API_KEY: document.getElementById('set-eleven').value,
    TAVILY_API_KEY: document.getElementById('set-tavily').value,
    NOTION_TOKEN: document.getElementById('set-notion').value,
    TELEGRAM_BOT_TOKEN: document.getElementById('set-tg-token').value,
    TELEGRAM_USER_ID: document.getElementById('set-tg-uid').value,
    WEB_PASSWORD: document.getElementById('set-web-pass').value,
    DATABASE_URL: document.getElementById('set-db-url').value,
  };
  try {
    await api.saveSettings(payload);
    status.style.color = 'var(--green)';
    status.textContent = '[SUCCESS] Settings updated and persisted to .env.';
    setTimeout(() => loadSettings(), 800);
  } catch (e) {
    status.style.color = 'var(--red)';
    status.textContent = `[ERROR] ${e.message}`;
  }
}

// ── Status & Voice Controls ────────────────────────────────────────────────────
async function updateStatus() {
  try {
    if (!api.getToken()) {
      const c = await api.authConfig();
      if (c.requires_auth) showLoginModal();
      return;
    }
    const [d, vs] = await Promise.all([api.status(currentSessionId), api.voiceStatus()]);
    document.getElementById('sb-status').textContent = 'Online';
    document.getElementById('sb-mem').textContent = d.memory.conversations;
    document.getElementById('sb-queue').textContent = d.queue_depth;
    document.getElementById('sb-voice').textContent = vs.muted ? 'Muted' : vs.provider;
    document.getElementById('stat-status').textContent = 'ONLINE';
    document.getElementById('stat-uptime').textContent = d.uptime;
    document.getElementById('stat-queue').textContent = d.queue_depth;
    document.getElementById('stat-model').textContent = d.model;
  } catch (_) {
    document.getElementById('stat-status').textContent = 'OFFLINE';
  }
}

async function toggleVoice() {
  voiceOn = !voiceOn;
  const btn = document.getElementById('voice-btn');
  await api.voiceMute(!voiceOn);
  btn.textContent = voiceOn ? '[VOICE: ON]' : '[VOICE: OFF]';
  await updateStatus();
}

async function stopVoicePlayback() {
  if ('speechSynthesis' in window) window.speechSynthesis.cancel();
  await api.voiceStop();
}

function speakBrowser(text) {
  if (!voiceOn || !('speechSynthesis' in window)) return;
  window.speechSynthesis.cancel();
  const clean = text.replace(/https?:\/\/\S+/g, '').replace(/[\u{1F000}-\u{1FFFF}\u2600-\u27BF\uFE0F]/gu, '').replace(/[*#`_]/g, '').trim();
  if (!clean) return;
  const u = new SpeechSynthesisUtterance(clean);
  window.speechSynthesis.speak(u);
}

let recog = null, micOn = false;
function toggleMic() {
  if (!('SpeechRecognition' in window) && !('webkitSpeechRecognition' in window)) {
    alert('Speech recognition is not supported in this browser.');
    return;
  }
  if (micOn) { recog && recog.stop(); return; }
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  recog = new SR();
  recog.lang = 'en-US';
  const btn = document.getElementById('mic-btn');
  btn.classList.add('btn-active');
  micOn = true;
  recog.onresult = e => { document.getElementById('cmd-input').value = e.results[0][0].transcript; send(); };
  recog.onend = () => { micOn = false; btn.classList.remove('btn-active'); };
  recog.onerror = () => { micOn = false; btn.classList.remove('btn-active'); };
  recog.start();
}

// ── Screen Presentation ────────────────────────────────────────────────────────
async function startRegionPresent() {
  const raw = prompt('Region x,y,width,height:', '0,0,800,600');
  if (!raw) return;
  const [x, y, width, height] = raw.split(',').map(n => parseInt(n.trim(), 10) || 0);
  await toggleScreenPresent('region', { x, y, width, height });
}

async function toggleScreenPresent(mode = 'full', region = null) {
  presentingScreen = !presentingScreen;
  const btn = document.getElementById('present-btn');
  const box = document.getElementById('screen-present-box');
  const img = document.getElementById('screen-preview-img');
  const ftr = document.getElementById('spb-ftr');

  if (presentingScreen) {
    try {
      await api.visionConsent(true, mode, 1, region);
    } catch (e) {
      presentingScreen = false;
      alert(e.message);
      return;
    }
    btn.textContent = '[STOP SCREEN]';
    btn.classList.add('btn-active');
    box.classList.add('active');
    ftr.textContent = mode === 'region' ? 'Partial region stream active' : 'Full screen stream active';

    const updatePreview = async () => {
      if (!presentingScreen) return;
      try {
        const res = await api.visionScreenshot();
        if (!res.ok) {
          ftr.textContent = `Capture unavailable (HTTP ${res.status})`;
          return;
        }
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        if (lastScreenObjectUrl) URL.revokeObjectURL(lastScreenObjectUrl);
        lastScreenObjectUrl = url;
        img.src = url;
      } catch (_) {}
    };
    await updatePreview();
    presentInterval = setInterval(updatePreview, 2000);
  } else {
    btn.textContent = '[PRESENT SCREEN]';
    btn.classList.remove('btn-active');
    box.classList.remove('active');
    if (presentInterval) clearInterval(presentInterval);
    if (lastScreenObjectUrl) { URL.revokeObjectURL(lastScreenObjectUrl); lastScreenObjectUrl = null; }
    img.removeAttribute('src');
    if (api.getToken()) api.visionConsent(false).catch(() => {});
  }
}

// ── Keyboard Shortcuts ─────────────────────────────────────────────────────────
document.addEventListener('keydown', e => {
  const items = document.querySelectorAll('.sb-item');
  if (e.ctrlKey && e.key === '1') sw('overview', items[0]);
  if (e.ctrlKey && e.key === '2') sw('chat', items[1]);
  if (e.ctrlKey && e.key === '3') sw('memory', items[2]);
  if (e.ctrlKey && e.key === '4') sw('automation', items[3]);
  if (e.ctrlKey && e.key === '5') sw('tasks', items[4]);
  if (e.ctrlKey && e.key === '6') sw('integrations', items[5]);
  if (e.ctrlKey && e.key === '7') sw('settings', items[6]);
  if (e.key === 'Enter' && document.activeElement === document.getElementById('cmd-input')) send();
});

if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/static/sw.js').catch(() => {});
}

updateStatus();
setInterval(updateStatus, 15000);
