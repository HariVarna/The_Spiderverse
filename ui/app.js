const API = window.location.origin + '/api';
let authToken = '';
localStorage.removeItem('spidey_token');
let voiceOn = true;

// Configure Marked Renderer for Highlight.js
marked.setOptions({
  highlight: function(code, lang) {
    if (lang && hljs.getLanguage(lang)) {
      return hljs.highlight(code, { language: lang }).value;
    }
    return hljs.highlightAuto(code).value;
  },
  breaks: true
});

async function authFetch(url, options = {}) {
  options.headers = options.headers || {};
  if (authToken) {
    options.headers['Authorization'] = `Bearer ${authToken}`;
  }
  const res = await fetch(url, options);
  if (res.status === 401) {
    authToken = '';
    showLoginModal();
  }
  return res;
}

async function doLogin() {
  const pass = document.getElementById('login-pass').value;
  const err = document.getElementById('login-err');
  try {
    const res = await fetch(`${API}/auth/login`, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({password: pass})
    });
    const d = await res.json();
    if (res.ok && d.token) {
      authToken = d.token;
      document.getElementById('login-overlay').classList.remove('active');
      document.getElementById('login-pass').value = '';
      err.style.display = 'none';
      updateStatus();
    } else {
      err.style.display = 'block';
    }
  } catch(e) {
    err.style.display = 'block';
  }
}

async function doLogout() {
  if (presentingScreen) {
    await toggleScreenPresent();
  }
  if (authToken) {
    try {
      await fetch(`${API}/auth/logout`, {
        method: 'POST',
        headers: {'Authorization': `Bearer ${authToken}`}
      });
    } catch(_) {}
  }
  authToken = '';
  showLoginModal();
}

function showLoginModal() {
  document.getElementById('login-overlay').classList.add('active');
  document.getElementById('login-pass').focus();
}

function toggleSidebar() {
  document.getElementById('sidebar').classList.toggle('open');
}

// ── Panel switching ────────────────────────────────────────────────────────────
function sw(name, el) {
  document.querySelectorAll('.panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.sb-item').forEach(i => i.classList.remove('active'));
  document.getElementById('panel-' + name).classList.add('active');
  if(el) el.classList.add('active');
  if (window.innerWidth <= 768) document.getElementById('sidebar').classList.remove('open');
  if(name === 'memory') loadMemory();
  if(name === 'tasks') loadTasks();
  if(name === 'settings') loadSettings();
}

function qcmd(cmd) {
  sw('chat', document.querySelectorAll('.sb-item')[0]);
  const input = document.getElementById('cmd-input');
  input.value = cmd;
  input.focus();
}

// ── Chat & Render Logic ────────────────────────────────────────────────────────
function ts() { return new Date().toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit',second:'2-digit'}); }

function renderFormattedText(text) {
  try {
    const rawHtml = marked.parse(text);
    const cleanHtml = (typeof DOMPurify !== 'undefined')
      ? DOMPurify.sanitize(rawHtml, {
          ALLOWED_URI_REGEXP: /^(?:https?:|mailto:|#)/i,
          FORBID_TAGS: ['style', 'iframe', 'object', 'embed', 'form', 'input'],
          FORBID_ATTR: ['onerror', 'onload', 'onclick', 'onmouseover', 'style']
        })
      : escapeHtml(text);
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
  } catch(e) {
    return escapeHtml(text);
  }
}

function copyCode(btn) {
  const code = btn.closest('.code-block-wrapper').querySelector('code').innerText;
  navigator.clipboard.writeText(code);
  btn.textContent = '[COPIED]';
  setTimeout(() => btn.textContent = '[COPY]', 2000);
}

function copyMsg(btn) {
  const text = btn.closest('.msg').querySelector('.msg-body').innerText;
  navigator.clipboard.writeText(text);
  btn.textContent = '[COPIED]';
  setTimeout(() => btn.textContent = '[COPY]', 2000);
}

function speakMsg(btn) {
  const text = btn.closest('.msg').querySelector('.msg-body').innerText;
  speakBrowser(text);
}

function escapeHtml(text) {
  const div = document.createElement('div');
  div.textContent = text;
  return div.innerHTML;
}

function addMsg(who, text) {
  const log = document.getElementById('chat-log');
  const div = document.createElement('div');
  div.className = 'msg';
  const isSp = who === 'SPIDEY';
  const formatted = isSp ? renderFormattedText(text) : escapeHtml(text);
  
  div.innerHTML = `
    <div class="msg-hdr">
      <span class="who ${isSp?'sp':'usr'}">[${who}]</span>
      <span class="ts">${ts()}</span>
    </div>
    <div class="msg-body ${isSp?'sp':'usr'}" id="mb-${Date.now()}">${formatted}</div>
    ${isSp ? `
    <div class="msg-actions">
      <button class="act-btn" onclick="speakMsg(this)">[SPEAK]</button>
      <button class="act-btn" onclick="copyMsg(this)">[COPY]</button>
    </div>` : ''}
  `;
  
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
  return div.querySelector('[id^="mb-"]');
}

function speakBrowser(text) {
  if (!voiceOn || !('speechSynthesis' in window)) return;
  window.speechSynthesis.cancel();
  const vis = document.getElementById('voice-vis');
  vis.classList.add('active');
  const clean = text
    .replace(/^(?:🔍\s*searching the web\.\.\.|⚡\s*executing action\.\.\.)\s*/gi, '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/https?:\/\/\S+/g, '')
    .replace(/[\u{1F000}-\u{1FFFF}\u2600-\u27BF\uFE0F]/gu, '')
    .replace(/[*#`_]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
  if (!clean) { vis.classList.remove('active'); return; }
  const u = new SpeechSynthesisUtterance(clean);
  const voices = window.speechSynthesis.getVoices();
  const preferred = voices.find(v => /natural|neural|google us english|aria|guy|ryan/i.test(v.name));
  if (preferred) u.voice = preferred;
  u.rate = 1.02;
  u.pitch = 1.0;
  u.onend = () => vis.classList.remove('active');
  u.onerror = () => vis.classList.remove('active');
  window.speechSynthesis.speak(u);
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
    const res = await authFetch(`${API}/chat`, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({message: msg, stream: true})
    });
    if (!res.ok) {
      let errMsg = `HTTP ${res.status}`;
      try {
        const e = await res.json();
        errMsg = e.detail || errMsg;
      } catch(_) {}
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
      const {done, value} = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, {stream: true});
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
  } catch(e) {
    bubble.textContent = '[ERROR] Cannot reach SPIDEY server.';
  }
  document.getElementById('typing').classList.remove('show');
  updateStatus();
}

async function clearSession() {
  await authFetch(`${API}/history`, {method:'DELETE'});
  document.getElementById('chat-log').innerHTML = '';
  addMsg('SPIDEY', 'Session cleared, boss.');
}

// ── Memory panel ───────────────────────────────────────────────────────────────
async function loadMemory() {
  const body = document.getElementById('memory-body');
  body.innerHTML = '<div class="mem-empty">Loading memory storage...</div>';
  try {
    const [factsRes, profileRes, statsRes] = await Promise.all([
      authFetch(`${API}/memory/facts`),
      authFetch(`${API}/memory/profile`),
      authFetch(`${API}/memory/stats`)
    ]);
    const facts = (await factsRes.json()).facts || [];
    const profile = (await profileRes.json()).profile || {};
    const stats = await statsRes.json();

    let html = '';

    // Stats
    html += `<div class="mem-section">
      <div class="mem-lbl">MEMORY METRICS</div>
      <div class="profile-grid">
        <div class="profile-item"><div class="profile-key">conversations</div><div class="profile-val">${escapeHtml(String(stats.conversations))}</div></div>
        <div class="profile-item"><div class="profile-key">facts remembered</div><div class="profile-val">${escapeHtml(String(stats.facts))}</div></div>
      </div>
    </div>`;

    // Profile
    const profKeys = Object.keys(profile);
    html += `<div class="mem-section"><div class="mem-lbl">OWNER PROFILE</div>`;
    if (profKeys.length === 0) {
      html += `<div class="mem-empty">No profile data stored yet.</div>`;
    } else {
      html += `<div class="profile-grid">`;
      profKeys.forEach(k => {
        html += `<div class="profile-item"><div class="profile-key">${escapeHtml(k)}</div><div class="profile-val">${escapeHtml(String(profile[k].value))}</div></div>`;
      });
      html += `</div>`;
    }
    html += `</div>`;

    // Facts
    html += `<div class="mem-section"><div class="mem-lbl">RECALLED FACTS</div>`;
    if (facts.length === 0) {
      html += `<div class="mem-empty">No facts stored yet.</div>`;
    } else {
      facts.forEach(f => {
        html += `<div class="mem-item">
          <div class="mem-cat">[${escapeHtml(String(f.category).toUpperCase())}]</div>
          <div class="mem-text">${escapeHtml(String(f.fact))}</div>
          <div class="mem-date">${escapeHtml(String(f.timestamp))}</div>
        </div>`;
      });
    }
    html += `</div>`;

    body.innerHTML = html;
  } catch(e) {
    body.innerHTML = `<div class="mem-empty">[ERROR] ${escapeHtml(e.message)}</div>`;
  }
}

// ── Tasks ──────────────────────────────────────────────────────────────────────
async function loadTasks() {
  try {
    const res = await authFetch(`${API}/tasks`);
    const data = await res.json();
    const list = document.getElementById('task-list');
    const all = [...(data.queued || []), ...(data.completed || [])];
    if (!all.length) { list.innerHTML = '<div class="mem-empty">Task queue is clear.</div>'; return; }
    list.innerHTML = all.map(t => `
      <div class="mem-item">
        <div class="mem-cat">#${escapeHtml(String(t.id))} &nbsp;·&nbsp; ${escapeHtml(String(t.status).toUpperCase())}</div>
        <div class="mem-text">${escapeHtml(String(t.description))}</div>
        ${t.result ? `<div class="mem-date" style="color:var(--txt)">Result: ${escapeHtml(String(t.result))}</div>` : ''}
      </div>`).join('');
  } catch(e) {}
}

// ── Status ─────────────────────────────────────────────────────────────────────
async function updateStatus() {
  try {
    if (!authToken) {
      const cfg = await fetch(`${API}/auth/config`);
      if (cfg.ok) {
        const c = await cfg.json();
        if (c.requires_auth) showLoginModal();
      }
      return;
    }
    const res = await authFetch(`${API}/status`);
    if (!res.ok) return;
    const d = await res.json();
    document.getElementById('sb-mem').textContent = d.memory.conversations;
    document.getElementById('sb-queue').textContent = d.queue_depth;
    document.getElementById('sb-model').textContent = d.model?.split('-').slice(0,3).join('-') || 'Llama-3.3';
    document.getElementById('stat-uptime').textContent = d.uptime;
    document.getElementById('stat-queue').textContent = d.queue_depth;
    document.getElementById('stat-model').textContent = d.model || 'Llama-3.3';
  } catch(e) {
    document.getElementById('stat-status').textContent = 'OFFLINE';
  }
}

// ── Voice Toggle ───────────────────────────────────────────────────────────────
async function toggleVoice() {
  voiceOn = !voiceOn;
  const btn = document.getElementById('voice-btn');
  await authFetch(`${API}/voice/${voiceOn ? 'unmute' : 'mute'}`, {method:'POST'});
  btn.textContent = voiceOn ? '[VOICE: ON]' : '[VOICE: OFF]';
  btn.className = voiceOn ? 'voice-btn' : 'voice-btn off';
}

// ── Mic ────────────────────────────────────────────────────────────────────────
let recog = null, micOn = false;
function toggleMic() {
  if (!('SpeechRecognition' in window) && !('webkitSpeechRecognition' in window)) {
    alert('Speech recognition is not supported in this browser.'); return;
  }
  const vis = document.getElementById('voice-vis');
  if (micOn) { recog && recog.stop(); vis.classList.remove('active'); return; }
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  recog = new SR();
  recog.lang = 'en-US';
  recog.interimResults = false;
  const btn = document.getElementById('mic-btn');
  btn.classList.add('active');
  vis.classList.add('active');
  micOn = true;
  recog.onresult = e => { document.getElementById('cmd-input').value = e.results[0][0].transcript; send(); };
  recog.onend = () => { micOn = false; btn.classList.remove('active'); vis.classList.remove('active'); };
  recog.onerror = () => { micOn = false; btn.classList.remove('active'); vis.classList.remove('active'); };
  recog.start();
}

// ── Settings ───────────────────────────────────────────────────────────────────
async function loadSettings() {
  try {
    const res = await authFetch(`${API}/settings`);
    if (!res.ok) return;
    const d = await res.json();
    document.getElementById('set-owner').value = d.OWNER_NAME || '';
    document.getElementById('set-groq').value = d.GROQ_API_KEY || '';
    document.getElementById('set-eleven').value = d.ELEVENLABS_API_KEY || '';
    document.getElementById('set-tavily').value = d.TAVILY_API_KEY || '';
    document.getElementById('set-tg-token').value = d.TELEGRAM_BOT_TOKEN || '';
    document.getElementById('set-tg-uid').value = d.TELEGRAM_USER_ID || '';
    document.getElementById('set-web-pass').value = d.WEB_PASSWORD || '';
    document.getElementById('set-db-url').value = d.DATABASE_URL || '';
  } catch(e){}
}

async function saveSettings() {
  const status = document.getElementById('set-status-msg');
  status.style.display = 'block';
  status.style.color = 'var(--cyan)';
  status.textContent = 'Saving settings...';
  
  const payload = {
    OWNER_NAME: document.getElementById('set-owner').value,
    GROQ_API_KEY: document.getElementById('set-groq').value,
    ELEVENLABS_API_KEY: document.getElementById('set-eleven').value,
    TAVILY_API_KEY: document.getElementById('set-tavily').value,
    TELEGRAM_BOT_TOKEN: document.getElementById('set-tg-token').value,
    TELEGRAM_USER_ID: document.getElementById('set-tg-uid').value,
    WEB_PASSWORD: document.getElementById('set-web-pass').value,
    DATABASE_URL: document.getElementById('set-db-url').value
  };

  try {
    const res = await authFetch(`${API}/settings`, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload)
    });
    if (res.ok) {
      status.style.color = 'var(--green)';
      status.textContent = '[SUCCESS] Settings updated and persisted to .env!';
      setTimeout(() => loadSettings(), 1000);
    } else {
      status.style.color = 'var(--red-glow)';
      status.textContent = '[ERROR] Failed to update settings.';
    }
  } catch(e) {
    status.style.color = 'var(--red-glow)';
    status.textContent = '[ERROR] Cannot reach server.';
  }
}

// ── Keyboard shortcuts ─────────────────────────────────────────────────────────
document.addEventListener('keydown', e => {
  if (e.ctrlKey && e.key === '1') sw('chat', document.querySelectorAll('.sb-item')[0]);
  if (e.ctrlKey && e.key === '2') sw('memory', document.querySelectorAll('.sb-item')[1]);
  if (e.ctrlKey && e.key === '3') sw('modules', document.querySelectorAll('.sb-item')[2]);
  if (e.ctrlKey && e.key === '4') sw('tasks', document.querySelectorAll('.sb-item')[3]);
  if (e.ctrlKey && e.key === '5') sw('settings', document.querySelectorAll('.sb-item')[4]);
  if (e.key === 'Enter' && document.activeElement === document.getElementById('cmd-input')) send();
});

// PWA Service Worker
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/static/sw.js').catch(()=>{});
}

// ── Screen Presentation Mode ───────────────────────────────────────────────────
let presentingScreen = false;
let presentInterval = null;
let lastScreenObjectUrl = null;

async function toggleScreenPresent() {
  presentingScreen = !presentingScreen;
  const btn = document.getElementById('present-btn');
  const box = document.getElementById('screen-present-box');
  const img = document.getElementById('screen-preview-img');

  if (presentingScreen) {
    const consentRes = await authFetch(`${API}/vision/consent`, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({active: true})
    });
    if (!consentRes.ok) {
      presentingScreen = false;
      return;
    }
    btn.textContent = '[PRESENTING SCREEN]';
    btn.classList.add('active');
    box.classList.add('active');

    const updatePreview = async () => {
      if (!presentingScreen) return;
      try {
        const res = await authFetch(`${API}/vision/screenshot`);
        if (!res.ok) return;
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        if (lastScreenObjectUrl) URL.revokeObjectURL(lastScreenObjectUrl);
        lastScreenObjectUrl = url;
        img.src = url;
      } catch(_) {}
    };
    await updatePreview();
    presentInterval = setInterval(updatePreview, 2000);
    addMsg('SPIDEY', 'Screen presentation mode active, boss. I can see your screen.');
  } else {
    btn.textContent = '[PRESENT SCREEN]';
    btn.classList.remove('active');
    box.classList.remove('active');
    if (presentInterval) clearInterval(presentInterval);
    if (lastScreenObjectUrl) {
      URL.revokeObjectURL(lastScreenObjectUrl);
      lastScreenObjectUrl = null;
    }
    img.removeAttribute('src');
    if (authToken) {
      authFetch(`${API}/vision/consent`, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({active: false})
      }).catch(() => {});
    }
  }
}

document.getElementById('cmd-input').focus();
updateStatus();
setInterval(updateStatus, 15000);
