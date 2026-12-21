/**
 * ARACHNOS / SPIDEY — API Client Layer
 * Isolates all HTTP / auth communication from UI rendering.
 */
const API = window.location.origin + '/api';

class SpideyAPI {
  constructor() {
    this.token = '';
    this.onUnauthorized = null;
  }

  setToken(token) {
    this.token = token || '';
  }

  getToken() {
    return this.token;
  }

  async request(path, options = {}, isRoot = false) {
    const url = isRoot ? window.location.origin + path : `${API}${path}`;
    const headers = Object.assign({}, options.headers || {});
    if (this.token) {
      headers['Authorization'] = `Bearer ${this.token}`;
    }
    const res = await fetch(url, Object.assign({}, options, { headers }));
    if (res.status === 401 && this.onUnauthorized) {
      this.token = '';
      this.onUnauthorized();
    }
    return res;
  }

  async json(path, options = {}, isRoot = false) {
    const res = await this.request(path, options, isRoot);
    let data = null;
    try {
      data = await res.json();
    } catch (_) {
      data = null;
    }
    if (!res.ok) {
      const detail = (data && (data.detail || data.error)) || `HTTP ${res.status}`;
      const err = new Error(detail);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  authConfig() { return this.json('/auth/config'); }
  login(password) {
    return this.json('/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password })
    });
  }
  logout() { return this.request('/auth/logout', { method: 'POST' }); }

  health() { return this.json('/health', {}, true); }
  status(sessionId = 'default') { return this.json(`/status?session_id=${encodeURIComponent(sessionId)}`); }
  integrations() { return this.json('/integrations/status'); }
  voiceStatus() { return this.json('/voice/status'); }
  voiceMute(mute) { return this.json(`/voice/${mute ? 'mute' : 'unmute'}`, { method: 'POST' }); }
  voiceStop() { return this.json('/voice/stop', { method: 'POST' }); }

  listSessions() { return this.json('/sessions'); }
  createSession(title) {
    return this.json('/sessions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title })
    });
  }
  deleteSession(sessionId) { return this.json(`/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' }); }
  getHistory(sessionId = 'default', limit = 30) {
    return this.json(`/history?session_id=${encodeURIComponent(sessionId)}&limit=${limit}`);
  }
  clearHistory(sessionId = 'default') {
    return this.json(`/history?session_id=${encodeURIComponent(sessionId)}`, { method: 'DELETE' });
  }

  chatStream(message, sessionId = 'default', confirmed = false) {
    return this.request('/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message, stream: true, session_id: sessionId, confirmed })
    });
  }

  memoryStats() { return this.json('/memory/stats'); }
  memoryProfile() { return this.json('/memory/profile'); }
  memoryCategories() { return this.json('/memory/categories'); }
  memorySearch(q = '', category = '') {
    const params = new URLSearchParams();
    if (q) params.set('q', q);
    if (category) params.set('category', category);
    params.set('limit', '50');
    return this.json(`/memory/search?${params.toString()}`);
  }
  addFact(fact, category = 'general', importance = 5) {
    return this.json('/memory/fact', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ fact, category, importance: Number(importance) || 5 })
    });
  }
  updateFact(id, payload) {
    return this.json(`/memory/fact/${encodeURIComponent(id)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
  }
  deleteFact(id) { return this.json(`/memory/fact/${encodeURIComponent(id)}`, { method: 'DELETE' }); }

  listTasks() { return this.json('/tasks'); }
  createTask(description, sessionId = 'default') {
    return this.json('/task', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ description, session_id: sessionId })
    });
  }
  cancelTask(id) { return this.json(`/tasks/${encodeURIComponent(id)}/cancel`, { method: 'POST' }); }

  visionConsent(active, mode = 'full', monitor = 1, region = null) {
    return this.json('/vision/consent', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ active, mode, monitor, region })
    });
  }
  visionMonitors() { return this.json('/vision/monitors'); }
  visionScreenshot() { return this.request('/vision/screenshot'); }
  visionAnalyze(prompt) {
    return this.json(`/vision/analyze?prompt=${encodeURIComponent(prompt)}&consent=true`, { method: 'POST' });
  }

  automationCapabilities() { return this.json('/automation/capabilities'); }
  automationLog() { return this.json('/automation/log'); }
  automationExecute(action, params = {}, confirm = false) {
    return this.json('/automation/execute', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, params, confirm })
    });
  }
  automationType(text, confirm = false) {
    return this.json('/automation/type', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, confirm })
    });
  }

  appsList() { return this.json('/apps/list'); }
  appsOpen(app) {
    return this.json('/apps/open', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ app })
    });
  }
  filesList(folder = 'downloads') { return this.json(`/files/list?folder=${encodeURIComponent(folder)}`); }
  filesSearch(q) { return this.json(`/files/search?q=${encodeURIComponent(q)}`); }

  getSettings() { return this.json('/settings'); }
  saveSettings(payload) {
    return this.json('/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
  }
}

window.spideyApi = new SpideyAPI();
