/* DG-LAB Studio 前端：SPA + 实时事件流 + 主题系统 */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

const state = {
  config: null, status: null, transports: [], waves: [], plugins: [],
  presets: {}, tools: [], selectedTransport: 'socket_v4',
  selectedWave: 'breath', aiHistory: [], programModes: {},
  // v0.2.4
  categories: [], activeCategory: '', sync: null, fire: null,
  devices: [], links: [], accessories: {}, simEvents: [],
  triggerPresets: [], actionTypes: {}, about: null, fireBusy: false,
};

/* ---------------- 基础工具 ---------------- */
async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const type = res.headers.get('content-type') || '';
  const data = type.includes('application/json') ? await res.json() : await res.text();
  if (!res.ok) throw new Error(data?.detail || data?.error || data || res.statusText);
  return data;
}
const post = (path, body = {}) => api(path, {
  method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});
function toast(msg, isError = false) {
  const el = document.createElement('div');
  el.className = 'toast-item' + (isError ? ' error' : '');
  el.textContent = msg;
  $('#toast').appendChild(el);
  setTimeout(() => el.remove(), 3200);
}
const ok = (fn) => async (...args) => {
  try { await fn(...args); } catch (e) { toast(e.message, true); }
};
function download(name, text) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
  a.download = name; a.click(); URL.revokeObjectURL(a.href);
}
const esc = (s) => String(s ?? '').replace(/[&<>"']/g,
  c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/* ---------------- 主题 ---------------- */
const COLOR_KEYS = [
  ['accent', '强调色'], ['accent_soft', '辅助色'], ['bg', '背景'],
  ['surface', '卡片'], ['surface_alt', '次级卡片'], ['text', '文字'],
  ['text_muted', '次要文字'], ['danger', '危险'], ['success', '成功'],
];
function applyTheme(t) {
  if (!t) return;
  const root = document.documentElement.style;
  COLOR_KEYS.forEach(([k]) => { if (t[k]) root.setProperty('--' + k.replace('_', '-'), t[k]); });
  root.setProperty('--radius', (t.radius || 16) + 'px');
  const bg = $('#bg-layer');
  bg.style.backgroundImage = t.background_image ? `url("${t.background_image}")` : 'none';
  bg.style.filter = `blur(${(t.background_blur || 0)}px)`;
  bg.style.opacity = String(t.background_opacity ?? 0.18);
  $$('.preset').forEach(p => p.classList.toggle('active', p.dataset.name === t.preset));
  COLOR_KEYS.forEach(([k]) => { const el = $('#color-' + k); if (el && t[k]) el.value = t[k]; });
  const blur = $('#bg-blur'), op = $('#bg-opacity');
  if (blur) { blur.value = t.background_blur || 0; $('#blur-label').textContent = blur.value; }
  if (op) { op.value = Math.round((t.background_opacity ?? 0.18) * 100); $('#opacity-label').textContent = (op.value / 100).toFixed(2); }
}
function renderThemeControls() {
  $('#preset-row').innerHTML = Object.entries(state.presets).map(([k, v]) =>
    `<button class="preset" data-name="${k}" title="${k}" style="background:linear-gradient(135deg,${v.accent},${v.bg})"></button>`).join('');
  $('#color-grid').innerHTML = COLOR_KEYS.map(([k, label]) =>
    `<label class="color-field">${label}<input type="color" id="color-${k}" value="#6c8cff"></label>`).join('');
  $$('.preset').forEach(p => p.onclick = () => ok(async () => {
    const v = state.presets[p.dataset.name];
    state.config = await post('/api/config', { theme: { preset: p.dataset.name, ...v } });
    applyTheme(state.config.theme);
  })());
  COLOR_KEYS.forEach(([k]) => {
    const el = $('#color-' + k);
    el.onchange = () => ok(async () => {
      state.config = await post('/api/config', { theme: { [k]: el.value, preset: 'custom' } });
      applyTheme(state.config.theme);
    })();
  });
}

/* ---------------- 导航 ---------------- */
function setPage(name) {
  $$('.page').forEach(p => p.classList.toggle('active', p.id === 'page-' + name));
  $$('.nav-item').forEach(n => n.classList.toggle('active', n.dataset.page === name));
  if (name === 'waveforms') drawCanvas();
  if (name === 'sync') ok(() => Promise.all([loadSync(), loadFire()]))();
  if (name === 'link') ok(() => Promise.all([loadDevices(), loadLinks()]))();
  if (name === 'about') ok(() => loadAbout())();
}

/* ---------------- 状态 ---------------- */
function renderStatus(s) {
  if (!s) return;
  state.status = s;
  const map = {
    disconnected: ['未连接设备', 'off'], connecting: ['正在连接…', 'warn'],
    waiting_peer: ['等待 App 扫码接入', 'warn'], paired: ['已连接 · 可控制', 'on'],
    error: ['连接异常', 'off'],
  };
  const [text, cls] = map[s.state] || [s.state, 'off'];
  $('#status-text').textContent = s.emergency_stop ? '急停已触发' : text;
  $('#status-pill .dot').className = 'dot ' + (s.emergency_stop ? 'off' : cls);
  $('#foot-text').textContent = s.transport_key || '未连接';
  $('#foot-dot').className = 'dot ' + (s.emergency_stop ? 'off' : cls);
  $('#transport-chip').textContent = s.transport_key || '—';
  const lim = s.safety || {};
  $('#safety-chip').textContent = `安全上限 A${lim.max_strength_a ?? 100} / B${lim.max_strength_b ?? 100}`;
  $('#btn-estop').textContent = s.emergency_stop ? '▶ 解除急停' : '■ 急停';
  ['a', 'b'].forEach(c => {
    const v = (s[c] || {}).strength || 0;
    $('#' + c + '-value').textContent = v;
    $('#dial-' + c).style.setProperty('--pct', Math.min(100, v / 2) + '%');
    $('#slider-' + c).value = v;
    $('#exact-' + c).value = v;
    $('#' + c + '-playing').textContent = (s[c] || {}).playing || '空闲';
    $('#' + c + '-playing').classList.toggle('on', !!(s[c] || {}).playing);
  });
  $('#program-state').textContent = s.program?.running
    ? `运行中 · ${s.program.label || s.program.mode}` : '未运行';
  $('#program-state').classList.toggle('on', !!s.program?.running);
}
let statusTimer = null;
function scheduleStatus() {
  clearTimeout(statusTimer);
  statusTimer = setTimeout(() => ok(async () => renderStatus(await api('/api/device/status')))(), 120);
}
async function loadStatus() { renderStatus(await api('/api/device/status')); }

/* ---------------- 连接页 ---------------- */
function renderTransports() {
  $('#transport-grid').innerHTML = state.transports.map(t => `
    <div class="card transport-card ${t.key === state.selectedTransport ? 'selected' : ''}" data-key="${t.key}">
      <div class="card-top"><h3>${esc(t.name)}</h3><span class="tag ${t.kind}">${t.kind.toUpperCase()}</span></div>
      <p>${esc(t.note || t.protocol_doc)}</p>
      <div><span class="tag">${t.needs_bluetooth ? '需要蓝牙' : '无需蓝牙'}</span>
      ${t.default_port ? `<span class="tag">:${t.default_port}</span>` : ''}
      ${t.available ? '<span class="tag">可用</span>' : '<span class="tag">不可用</span>'}</div>
    </div>`).join('');
  $$('.transport-card').forEach(c => c.onclick = () => {
    state.selectedTransport = c.dataset.key; renderTransports();
  });
}
async function loadTransports() {
  const d = await api('/api/device/transports');
  state.transports = d.transports; state.programModes = d.program_modes || {};
  renderTransports();
  $('#program-mode').innerHTML = Object.entries(state.programModes)
    .map(([k, v]) => `<option value="${k}">${v}</option>`).join('');
}
async function loadPair() {
  try {
    const p = await api('/api/device/pair');
    $('#pair-version').textContent = p.version ? p.version.toUpperCase() + ' 协议' : '直连';
    $('#pair-url').textContent = p.qrcode || p.ws_url || '—';
    $('#pair-hint').textContent = p.hint || '当前为直连协议，无需扫码。';
    $('#qr-image').src = p.qrcode ? '/api/qr.png?data=' + encodeURIComponent(p.qrcode) : '';
    $('#qr-image').style.visibility = p.qrcode ? 'visible' : 'hidden';
  } catch (e) { /* ignore */ }
}
async function loadRelay() {
  try {
    const s = await api('/api/device/relay');
    $('#relay-badge').textContent = s.running ? '运行中' : '未启动';
    $('#relay-badge').classList.toggle('on', !!s.running);
    $('#relay-stats').textContent = JSON.stringify(s, null, 2);
  } catch (e) { /* ignore */ }
}

/* ---------------- 波形 ---------------- */
async function loadWaves(category) {
  const cat = category === undefined ? state.activeCategory : category;
  if (category !== undefined) state.activeCategory = category;
  const d = await api('/api/waveforms' + (cat ? '?category=' + encodeURIComponent(cat) : ''));
  state.waves = d.waveforms;
  if (d.categories) { state.categories = d.categories; renderCategoryControls(); }
  $('#wave-count').textContent = state.waves.length + ' 个波形';
  if ($('#wave-total')) $('#wave-total').textContent = (d.total ?? state.waves.length) + ' 个';
  $('#quick-wave').innerHTML = state.waves.map(w =>
    `<option value="${esc(w.key)}">${esc(w.name)} · ${w.frame_count} 帧</option>`).join('');
  $('#wave-list').innerHTML = state.waves.map(w => `
    <div class="wave-item ${w.key === state.selectedWave ? 'active' : ''}" data-key="${esc(w.key)}">
      <b>${esc(w.name)}</b><span class="cat-tag">${esc(w.category || '未分类')}</span>
      <span>${w.frame_count} 帧 · ${w.duration}s · ${esc(w.source)}</span>
      <span>${esc((w.description || '').slice(0, 46))}</span></div>`).join('');
  $$('.wave-item').forEach(el => el.onclick = async () => {
    state.selectedWave = el.dataset.key; loadWaves();
    try {
      const wf = await api('/api/waveforms/' + encodeURIComponent(state.selectedWave));
      waveData = wf.frames.map(f => parseInt(f.slice(8, 10), 16)).slice(0, 100);
      $('#editor-frames').value = waveData.length;
      $('#editor-name').value = wf.name + ' (副本)';
      drawCanvas();
    } catch (e) { toast(e.message, true); }
  });
}
/* Canvas 波形编辑器 */
let waveData = new Array(30).fill(0);
let drawing = false;
function editorFreq() { return parseInt($('#editor-freq').value, 10) || 10; }
function framesFromEditor() {
  const f = editorFreq();
  return waveData.map(v => {
    const b = [f, f, f, f, v, v, v, v];
    return b.map(x => x.toString(16).padStart(2, '0').toUpperCase()).join('');
  });
}
function drawCanvas() {
  const cv = $('#wave-canvas'); if (!cv) return;
  const ctx = cv.getContext('2d');
  const w = cv.width, h = cv.height, n = waveData.length;
  const css = getComputedStyle(document.documentElement);
  const accent = css.getPropertyValue('--accent').trim() || '#6c8cff';
  const muted = css.getPropertyValue('--text-muted').trim() || '#888';
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = 'rgba(0,0,0,.25)'; ctx.fillRect(0, 0, w, h);
  ctx.strokeStyle = 'rgba(255,255,255,.07)'; ctx.lineWidth = 1;
  for (let i = 0; i <= 10; i++) {
    const y = (h - 20) * i / 10 + 10;
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
  }
  const cw = w / n;
  for (let i = 0; i < n; i++) {
    const bh = (h - 20) * waveData[i] / 100;
    ctx.fillStyle = accent + '99';
    ctx.fillRect(i * cw + 1, h - 10 - bh, Math.max(1, cw - 2), bh);
  }
  ctx.strokeStyle = accent; ctx.lineWidth = 2; ctx.beginPath();
  waveData.forEach((v, i) => {
    const x = i * cw + cw / 2, y = h - 10 - (h - 20) * v / 100;
    i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
  });
  ctx.stroke();
  ctx.fillStyle = muted; ctx.font = '11px sans-serif';
  ctx.fillText('100', 4, 14); ctx.fillText('0', 4, h - 12);
  $('#editor-info').textContent = `${n} 帧 · ${(n / 10).toFixed(1)}s · 频率 ${editorFreq()}`;
  $('#editor-hex').textContent = framesFromEditor().slice(0, 8).join(' ') + ' …';
}
function canvasPaint(ev) {
  const cv = $('#wave-canvas'), r = cv.getBoundingClientRect();
  const x = (ev.clientX - r.left) / r.width * cv.width;
  const y = (ev.clientY - r.top) / r.height * cv.height;
  const idx = Math.max(0, Math.min(waveData.length - 1, Math.floor(x / (cv.width / waveData.length))));
  const val = Math.max(0, Math.min(100, Math.round((cv.height - 10 - y) / (cv.height - 20) * 100)));
  waveData[idx] = val; drawCanvas();
}

/* ---------------- 插件 ---------------- */
async function loadPlugins() {
  const d = await api('/api/plugins');
  state.plugins = d.plugins;
  $('#plugin-grid').innerHTML = d.plugins.map(p => `
    <div class="card plugin-card" data-id="${esc(p.id)}">
      <div class="card-top"><h3>${esc(p.name)} <span class="badge">v${esc(p.version)}</span></h3>
        <label class="switch"><input type="checkbox" data-toggle="${esc(p.id)}" ${p.enabled ? 'checked' : ''}><span class="track"></span></label></div>
      <div class="plugin-meta">${esc(p.author || '—')} · ${esc(p.id)} · ${p.builtin ? '内置' : '用户插件'}</div>
      <div class="hint" style="margin:0">${esc(p.description)}</div>
      ${p.error ? `<div class="notice" style="margin-top:8px">加载错误: ${esc(p.error)}</div>` : ''}
      <div class="plugin-actions">
        <button class="btn btn-sm" data-reload="${esc(p.id)}">↻ 热重载</button>
        ${p.commands.map(c => `<span class="tag">${esc(c)}</span>`).join('')}
      </div>
      ${p.has_panel ? `<div class="plugin-panel" id="panel-${esc(p.id)}">加载中…</div>` : ''}
      <details style="margin-top:10px"><summary class="tiny">配置 JSON</summary>
        <textarea class="input textarea" rows="4" id="cfg-${esc(p.id)}">${esc(JSON.stringify(p.state.settings || {}, null, 2))}</textarea>
        <button class="btn btn-sm" data-config="${esc(p.id)}">保存配置</button></details>
    </div>`).join('');
  $$('[data-toggle]').forEach(el => el.onchange = ok(async () => {
    await post(`/api/plugins/${el.dataset.toggle}/${el.checked ? 'enable' : 'disable'}`);
    await loadPlugins();
  }));
  $$('[data-reload]').forEach(el => el.onclick = ok(async () => {
    await post(`/api/plugins/${el.dataset.reload}/reload`);
    toast('插件已热重载'); await loadPlugins();
  }));
  $$('[data-config]').forEach(el => el.onclick = ok(async () => {
    const id = el.dataset.config;
    const settings = JSON.parse($('#cfg-' + id).value);
    await post(`/api/plugins/${id}/configure`, { settings });
    toast('配置已保存'); await loadPlugins();
  }));
  for (const p of d.plugins.filter(x => x.has_panel)) {
    try {
      const html = await api(`/api/plugins/${p.id}/panel`);
      const box = $('#panel-' + p.id); if (box) box.innerHTML = html;
    } catch (e) { /* ignore */ }
  }
}

/* ---------------- AI ---------------- */
function renderChat() {
  $('#chat-log').innerHTML = state.aiHistory.length ? state.aiHistory.map(m =>
    `<div class="chat-msg user">${esc(m.prompt)}</div>
     <div class="chat-msg bot">${esc(m.reply)}<small>${(m.actions || []).map(a => a.tool).join(' · ') || '无工具调用'}</small></div>`).join('')
    : '<div class="hint">试试：「把 A 设到 20」「A 加 5」「播放呼吸波形」「急停」</div>';
  $('#chat-log').scrollTop = $('#chat-log').scrollHeight;
}
async function loadAI() {
  const [info, tools] = await Promise.all([api('/api/ai/status'), api('/api/ai/tools')]);
  state.tools = tools.tools;
  $('#ai-provider').textContent = info.provider + (info.warnings?.length ? ' ⚠' : '');
  $('#tool-count').textContent = state.tools.length + ' 个工具';
  $('#tool-grid').innerHTML = state.tools.map(t =>
    `<div class="tool-item"><b>${esc(t.name)}</b><p>${esc(t.description)}</p></div>`).join('');
  $('#ai-provider-select').value = info.configured_provider === 'openai' ? 'openai' : 'local';
  $('#ai-allow').checked = info.allow_control;
  $('#ai-max').value = info.max_strength;
  $('#ai-base-url').value = info.base_url || '';
  $('#ai-model').value = info.model || '';
  $('#ai-key').placeholder = info.has_api_key ? '已配置（留空保持不变）' : 'sk-...';
  const warn = $('#ai-warning');
  if (info.warnings?.length) { warn.style.display = ''; warn.textContent = info.warnings.join('；'); }
  else { warn.style.display = 'none'; warn.textContent = ''; }
  $('#mcp-config').textContent = JSON.stringify({
    mcpServers: { "dglab-studio": {
      command: 'python', args: ['<项目绝对路径>/mcp_server.py'],
      env: { DG_STUDIO_URL: location.origin },
    } },
  }, null, 2);
}

/* ---------------- 设置 / 更新 ---------------- */
async function loadUpdateInfo() {
  const info = await api('/api/update/info');
  $('#upd-repo').value = info.repo || '';
  $('#upd-channel').value = info.channel || 'stable';
  $('#upd-startup').checked = !!info.check_on_startup;
  $('#app-version').textContent = info.current_version;
  $('#upd-links').innerHTML = info.repo_url
    ? `<a class="btn btn-sm" href="${esc(info.repo_url)}" target="_blank">仓库</a>
       <a class="btn btn-sm" href="${esc(info.releases_url)}" target="_blank">Releases</a>` : '';
}
function fillSafety() {
  const s = state.config?.safety || {};
  $('#safe-a').value = s.max_strength_a ?? 100;
  $('#safe-b').value = s.max_strength_b ?? 100;
  $('#safe-step').value = s.max_step ?? 20;
  $('#safe-session').value = s.max_session_minutes ?? 0;
}

/* ---------------- 实时事件流 ---------------- */
function appendEvent(ev) {
  const box = $('#event-log'); if (!box) return;
  const time = new Date((ev.ts || Date.now() / 1000) * 1000).toLocaleTimeString('zh-CN', { hour12: false });
  const detail = typeof ev.data === 'object' ? JSON.stringify(ev.data).slice(0, 130) : String(ev.data);
  const line = document.createElement('div');
  line.className = 'event-line';
  line.innerHTML = `<time>${time}</time><b>${esc(ev.topic)}</b><span>${esc(detail)}</span>`;
  box.prepend(line);
  while (box.children.length > 80) box.lastChild.remove();
}
function connectLive() {
  const proto = location.protocol === 'https:' ? 'wss://' : 'ws://';
  const ws = new WebSocket(proto + location.host + '/api/live');
  ws.onopen = () => { $('#live-badge').textContent = '实时连接'; $('#live-badge').classList.add('on'); };
  ws.onmessage = (e) => {
    let ev; try { ev = JSON.parse(e.data); } catch { return; }
    appendEvent(ev);
    if (ev.topic === 'hello') renderStatus(ev.data);
    if (ev.topic.startsWith('device.') || ev.topic.startsWith('control.')
        || ev.topic.startsWith('safety.') || ev.topic.startsWith('program.')) scheduleStatus();
    if (ev.topic === 'theme.changed') applyTheme(ev.data.theme);
  };
  ws.onclose = () => {
    $('#live-badge').textContent = '已断开（5s 重连）';
    $('#live-badge').classList.remove('on');
    setTimeout(connectLive, 5000);
  };
}

/* ---------------- 事件绑定 ---------------- */
function bindEvents() {
  $('#nav').onclick = (e) => { const b = e.target.closest('.nav-item'); if (b) setPage(b.dataset.page); };
  $('#btn-refresh').onclick = ok(async () => {
    await Promise.all([loadStatus(), loadTransports(), loadWaves(), loadPair(), loadRelay()]);
    toast('已刷新');
  });
  $('#btn-theme-cycle').onclick = ok(async () => {
    const names = Object.keys(state.presets);
    const cur = names.indexOf(state.config?.theme?.preset);
    const next = names[(cur + 1 + names.length) % names.length];
    const v = state.presets[next];
    state.config = await post('/api/config', { theme: { preset: next, ...v } });
    applyTheme(state.config.theme);
  });
  $('#btn-estop').onclick = ok(async () => {
    const engage = !(state.status?.emergency_stop);
    renderStatus(await post('/api/device/estop', { engage }));
    toast(engage ? '已急停：强度归零、波形清空' : '已解除急停');
  });

  // 通道控制
  $$('[data-adjust]').forEach(b => b.onclick = ok(async () => {
    const [ch, d] = b.dataset.adjust.split(':');
    renderStatus(await post('/api/device/add', { channel: ch.toUpperCase(), delta: Number(d) }));
  }));
  $$('[data-zero]').forEach(b => b.onclick = ok(async () => {
    renderStatus(await post('/api/device/strength', { channel: b.dataset.zero, value: 0 }));
  }));
  ['a', 'b'].forEach(c => {
    $('#slider-' + c).max = 200; $('#exact-' + c).max = 200;
    $('#slider-' + c).oninput = (e) => { $('#exact-' + c).value = e.target.value; };
    $('#slider-' + c).onchange = ok(async () => {
      renderStatus(await post('/api/device/strength', { channel: c.toUpperCase(), value: Number($('#slider-' + c).value) }));
    });
    $('#set-' + c).onclick = ok(async () => {
      renderStatus(await post('/api/device/strength', { channel: c.toUpperCase(), value: Number($('#exact-' + c).value) }));
    });
  });
  $('#btn-quick-play').onclick = ok(async () => {
    renderStatus(await post('/api/device/play', {
      key: $('#quick-wave').value, channel: $('#quick-channel').value,
      loop: $('#quick-loop').checked,
    }));
    toast('波形已下发');
  });
  $('#btn-quick-clear').onclick = ok(async () => { await post('/api/device/stop'); toast('已停止'); });
  $('#btn-program-start').onclick = ok(async () => {
    renderStatus(await post('/api/device/program/start', { mode: $('#program-mode').value, params: {
      a_max: Number($('#prog-a').value), b_max: Number($('#prog-b').value),
      period: Number($('#prog-period').value), interval: 1,
    } })); toast('程序模式已启动');
  });
  $('#btn-program-stop').onclick = ok(async () => {
    renderStatus(await post('/api/device/program/stop')); toast('已停止');
  });

  // 连接
  $('#btn-connect').onclick = ok(async () => {
    renderStatus(await post('/api/device/connect', {
      transport: state.selectedTransport, address: $('#device-address').value.trim(),
    }));
    await loadPair(); toast('已连接 ' + state.selectedTransport);
  });
  $('#btn-disconnect').onclick = ok(async () => { await post('/api/device/disconnect'); await loadStatus(); await loadPair(); });
  $('#btn-scan').onclick = ok(async () => {
    const d = await post('/api/device/scan', { timeout: 5 });
    $('#scan-list').innerHTML = (d.devices || []).length
      ? d.devices.map(x => `<div class="scan-item" data-addr="${esc(x.address)}"><span>${esc(x.name)}</span><span>${esc(x.address)}</span></div>`).join('')
      : `<div class="hint">${esc(d.error || '未发现设备（模拟后端会列出官方设备名）')}</div>`;
    $$('.scan-item').forEach(el => el.onclick = () => { $('#device-address').value = el.dataset.addr; });
  });
  $('#btn-copy-url').onclick = () => { navigator.clipboard?.writeText($('#pair-url').textContent); toast('已复制'); };
  $('#btn-refresh-pair').onclick = ok(async () => { await loadPair(); await loadRelay(); });

  // 波形编辑器
  const cv = $('#wave-canvas');
  cv.addEventListener('mousedown', (e) => { drawing = true; canvasPaint(e); });
  cv.addEventListener('mousemove', (e) => { if (drawing) canvasPaint(e); });
  window.addEventListener('mouseup', () => { drawing = false; });
  $('#editor-freq').oninput = () => { $('#freq-label').textContent = editorFreq(); drawCanvas(); };
  $('#editor-frames').onchange = () => {
    const n = Math.max(1, Math.min(100, Number($('#editor-frames').value) || 30));
    const old = waveData; waveData = Array.from({ length: n }, (_, i) => old[i % old.length] || 0);
    drawCanvas();
  };
  $('#btn-editor-clear').onclick = () => { waveData.fill(0); drawCanvas(); };
  $('#btn-editor-preset').onclick = () => {
    waveData = waveData.map((_, i) => Math.round(50 + 45 * Math.sin(i / 3))); drawCanvas();
  };
  $('#btn-editor-save').onclick = ok(async () => {
    const r = await post('/api/waveforms', {
      name: $('#editor-name').value.trim() || '自定义波形',
      frames: framesFromEditor(), channels: [$('#editor-channel').value],
    });
    state.selectedWave = r.key; await loadWaves(); toast('已保存：' + r.key);
  });
  $('#btn-editor-play').onclick = ok(async () => {
    await post('/api/device/frames', { frames: framesFromEditor(), channel: $('#editor-channel').value });
    toast('试播中');
  });
  $('#import-file').onchange = ok(async (e) => {
    const files = [...e.target.files]; if (!files.length) return;
    const messages = []; let total = 0;
    for (const f of files) {
      const fd = new FormData(); fd.append('file', f);
      const r = await api('/api/waveforms/import-archive', { method: 'POST', body: fd });
      total += r.count || 0;
      messages.push(`${f.name}: 导入 ${r.count} 个`);
      (r.errors || []).forEach(x => messages.push('  ! ' + x));
      if (r.categories) { state.categories = r.categories; }
    }
    $('#import-result').textContent = messages.join('\n') || '没有可导入内容';
    e.target.value = '';
    await loadCategories(); await loadWaves();
    toast(`已导入 ${total} 个波形`);
  });
  $('#btn-import-text').onclick = ok(async () => {
    const r = await post('/api/waveforms/import-text', { text: $('#import-text').value, filename: 'pasted' });
    await loadWaves(); toast('已导入 ' + r.name);
  });
  $('#btn-export').onclick = ok(async () => {
    const fmt = $('#export-fmt').value;
    const text = await api(`/api/waveforms/${encodeURIComponent(state.selectedWave)}/export?fmt=${fmt}`);
    download(`${state.selectedWave}.${fmt === 'csv' ? 'csv' : fmt === 'pulse' ? 'txt' : 'json'}`, text);
  });

  // 插件
  $('#btn-rescan').onclick = ok(async () => { await post('/api/plugins/rescan'); await loadPlugins(); toast('已重新扫描'); });
  $('#btn-game-event').onclick = ok(async () => {
    const r = await post('/api/plugins/game_link/command/event', {
      type: $('#game-event').value, amount: Number($('#game-amount').value),
    });
    $('#game-result').textContent = JSON.stringify(r, null, 2);
    scheduleStatus();
  });

  // AI
  const sendChat = ok(async () => {
    const prompt = $('#ai-prompt').value.trim(); if (!prompt) return;
    $('#ai-prompt').value = '';
    state.aiHistory.push({ prompt, reply: '思考中…', actions: [] }); renderChat();
    const r = await post('/api/ai/chat', { prompt });
    state.aiHistory[state.aiHistory.length - 1] = r; renderChat(); scheduleStatus();
  });
  $('#btn-ai-send').onclick = sendChat;
  $('#ai-prompt').onkeydown = (e) => { if (e.key === 'Enter') sendChat(); };
  $('#btn-ai-save').onclick = ok(async () => {
    const r = await post('/api/ai/config', {
      provider: $('#ai-provider-select').value, base_url: $('#ai-base-url').value.trim(),
      api_key: $('#ai-key').value, model: $('#ai-model').value.trim(),
      allow_control: $('#ai-allow').checked, max_strength: Number($('#ai-max').value),
    });
    $('#ai-key').value = '';
    await loadAI();
    toast(r.warnings?.length ? '已保存，请留意配置提示' : 'AI 配置已保存');
  });
  $('#btn-ai-test').onclick = ok(async () => {
    const box = $('#ai-test-result');
    box.style.color = 'var(--text-muted)';
    box.textContent = '正在测试…';
    const r = await post('/api/ai/test', {
      base_url: $('#ai-base-url').value.trim(), api_key: $('#ai-key').value,
      model: $('#ai-model').value.trim(),
    });
    box.style.color = r.ok ? 'var(--success)' : 'var(--danger)';
    box.textContent = r.ok
      ? `✓ 连接成功 · ${r.model} · ${r.latency_ms}ms · 端点已接受 tools 参数`
      : `✗ ${r.error}${r.hint ? ' · ' + r.hint : ''}`;
    await loadAI();
  });

  // 设置
  $('#bg-file').onchange = ok(async (e) => {
    const f = e.target.files[0]; if (!f) return;
    const fd = new FormData(); fd.append('file', f);
    await api('/api/theme/background', { method: 'POST', body: fd });
    state.config = await api('/api/config'); applyTheme(state.config.theme); toast('背景已应用');
  });
  $('#btn-bg-clear').onclick = ok(async () => {
    await api('/api/theme/background', { method: 'DELETE' });
    state.config = await api('/api/config'); applyTheme(state.config.theme);
  });
  $('#btn-bg-url').onclick = ok(async () => {
    await post('/api/theme/background-url', { url: $('#bg-url').value.trim() });
    state.config = await api('/api/config'); applyTheme(state.config.theme);
  });
  ['bg-blur', 'bg-opacity'].forEach(id => $('#' + id).onchange = ok(async () => {
    state.config = await post('/api/config', { theme: {
      background_blur: Number($('#bg-blur').value),
      background_opacity: Number($('#bg-opacity').value) / 100,
    } });
    applyTheme(state.config.theme);
  }));
  $('#btn-safe-save').onclick = ok(async () => {
    state.config = await post('/api/config', { safety: {
      max_strength_a: Number($('#safe-a').value), max_strength_b: Number($('#safe-b').value),
      max_step: Number($('#safe-step').value), max_session_minutes: Number($('#safe-session').value),
    } });
    toast('安全设置已保存'); scheduleStatus();
  });
  $('#btn-upd-save').onclick = ok(async () => {
    await post('/api/update/config', {
      repo: $('#upd-repo').value.trim(), channel: $('#upd-channel').value,
      check_on_startup: $('#upd-startup').checked,
    });
    await loadUpdateInfo(); toast('更新渠道已保存');
  });
  $('#btn-upd-check').onclick = ok(async () => {
    $('#upd-result').textContent = '正在检查…';
    const r = await post('/api/update/check');
    $('#upd-result').textContent = JSON.stringify(r, null, 2);
    toast(r.error ? r.error : (r.update_available ? '发现新版本 ' + r.latest_version : '已是最新版本'));
    await loadUpdateInfo();
  });
  $('#btn-upd-apply').onclick = ok(async () => {
    const r = await post('/api/update/apply', { mode: 'git' });
    $('#upd-result').textContent = JSON.stringify(r, null, 2);
    toast(r.message || (r.ok ? '更新完成' : '更新失败'));
  });
  bindV024();
}

/* ---------------- 初始化 ---------------- */
async function init() {
  try {
    state.config = await api('/api/config');
    state.presets = (await api('/api/theme/presets')).presets;
    renderThemeControls(); applyTheme(state.config.theme);
    await Promise.all([loadStatus(), loadTransports(), loadWaves(), loadPlugins(), loadAI(), loadUpdateInfo()]);
    fillSafety(); await loadPair(); await loadRelay();
    await loadV024();
    bindEvents(); drawCanvas(); renderChat(); connectLive();
  } catch (e) {
    toast('初始化失败: ' + e.message, true);
    console.error(e);
  }
}
/* ---------------- v0.2.4：分类 / 同步 / 开火 / 多设备 / 联动 / 关于 ---------------- */
async function loadCategories() {
  const d = await api('/api/waveforms/categories');
  state.categories = d.categories;
  renderCategoryControls();
}
function renderCategoryControls() {
  const filter = $('#wave-category-filter');
  if (filter) filter.innerHTML = '<option value="">全部分类</option>' +
    state.categories.map(c => `<option value="${esc(c)}" ${c === state.activeCategory ? 'selected' : ''}>${esc(c)}</option>`).join('');
  const assign = $('#wave-category-assign');
  if (assign) assign.innerHTML = state.categories.map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join('');
}

async function loadSync() {
  const d = await api('/api/sync');
  state.sync = d.sync;
  $('#sync-wave').checked = !!d.sync.wave;
  $('#sync-strength').checked = !!d.sync.strength;
  $('#sync-wave-mode').value = d.sync.wave_mode || 'same';
  $('#sync-strength-mode').value = d.sync.strength_mode || 'same';
  $('#quick-sync-wave').checked = !!d.sync.wave;
  $('#quick-sync-strength').checked = !!d.sync.strength;
  $('#sync-hint').textContent = (d.sync.wave || d.sync.strength)
    ? '同步已开启：控制台手动控制会同时作用于 A / B' : '同步未开启';
}
async function saveSync(body, silent = false) {
  await post('/api/sync', body || {
    wave: $('#sync-wave').checked, wave_mode: $('#sync-wave-mode').value,
    strength: $('#sync-strength').checked, strength_mode: $('#sync-strength-mode').value,
  });
  await loadSync();
  if (!silent) toast('同步设置已保存');
}

async function loadFire() {
  const d = await api('/api/fire');
  state.fire = d.fire; state.fireHolding = !!d.holding;
  $('#fire-channel').value = d.fire.channel || 'A';
  $('#fire-target').value = d.fire.target || 'strength';
  $('#fire-value').value = d.fire.value ?? 30;
  $('#fire-loop').checked = !!d.fire.loop;
  $('#fire-hold').value = d.fire.max_hold ?? 30;
  $('#fire-wave').innerHTML = state.waves.map(w =>
    `<option value="${esc(w.key)}" ${w.key === d.fire.waveform ? 'selected' : ''}>${esc(w.name)}</option>`).join('');
  $('#fire-config-hint').textContent = d.fire.target === 'waveform'
    ? `当前：${d.fire.channel} 通道播放「${d.fire.waveform}」${d.fire.loop ? '（循环）' : ''}`
    : `当前：${d.fire.channel} 通道输出强度 ${d.fire.value}`;
  renderFireState();
}
function renderFireState() {
  const on = !!state.fireHolding;
  ['#fire-badge', '#fire-state-badge'].forEach(sel => {
    const el = $(sel); if (!el) return;
    el.textContent = on ? '输出中' : '待机'; el.classList.toggle('on', on);
  });
  const btn = $('#btn-fire-hold'); if (btn) btn.classList.toggle('firing', on);
}
/* 串行队列：避免快速按下/松开时两个请求乱序导致强度卡住 */
let fireQueue = Promise.resolve();
function queueFire(path) {
  fireQueue = fireQueue.then(async () => {
    const r = await post(path);
    state.fireHolding = !!r.holding;
    renderFireState(); scheduleStatus();
    if (r.error) toast(r.error, true);
  }).catch(e => toast(e.message, true));
}
const firePress = () => queueFire('/api/fire/press');
const fireRelease = () => queueFire('/api/fire/release');

async function loadDevices() {
  const d = await api('/api/devices');
  state.devices = d.devices;
  if (d.transports) state.transports = d.transports;
  if (d.accessories) state.accessories = d.accessories;
  renderDevices(); renderAccessorySelect();
  $('#new-device-transport').innerHTML = state.transports.map(t =>
    `<option value="${esc(t.key)}" ${t.key === state.selectedTransport ? 'selected' : ''}>${esc(t.name)}</option>`).join('');
}
function renderDevices() {
  $('#device-count-badge').textContent = state.devices.length + ' 台';
  $('#device-grid').innerHTML = state.devices.length ? state.devices.map(d => `
    <div class="device-card ${d.active ? 'active' : ''}" data-dev="${esc(d.id)}">
      <div class="card-top"><h3>${esc(d.label)}</h3><span class="badge ${d.active ? 'on' : ''}">${d.active ? '活动设备' : '在线'}</span></div>
      <div class="hint">${esc(d.id)} · ${esc(d.key)} · ${esc(d.state)}</div>
      <div class="hint">A ${d.a.strength} / B ${d.b.strength}${d.battery != null ? ' · 电量 ' + d.battery : ''}</div>
      <div class="row wrap">
        <button class="btn btn-sm" data-dev-active="${esc(d.id)}">设为活动</button>
        <button class="btn btn-sm btn-ghost" data-dev-del="${esc(d.id)}">断开</button>
      </div>
    </div>`).join('') : '<div class="hint">尚未连接设备。在下方选择协议后点击「添加设备」。</div>';
  $$('[data-dev-active]').forEach(el => el.onclick = ok(async () => {
    await post('/api/devices/active', { device_id: el.dataset.devActive });
    await Promise.all([loadDevices(), loadStatus()]); toast('已切换活动设备');
  }));
  $$('[data-dev-del]').forEach(el => el.onclick = ok(async () => {
    await api('/api/devices/' + encodeURIComponent(el.dataset.devDel), { method: 'DELETE' });
    await Promise.all([loadDevices(), loadStatus()]); toast('设备已断开');
  }));
}
function renderAccessorySelect() {
  const accs = state.devices.filter(d => state.accessories[d.key]);
  $('#accessory-device').innerHTML = accs.length
    ? accs.map(d => `<option value="${esc(d.id)}">${esc(d.label)} · ${esc(d.id)}</option>`).join('')
    : '<option value="">（未连接配件设备）</option>';
  renderAccessoryCommands();
}
function renderAccessoryCommands() {
  const box = $('#accessory-commands'); if (!box) return;
  const dev = state.devices.find(d => d.id === $('#accessory-device').value);
  const spec = dev && state.accessories[dev.key];
  if (!spec) { box.innerHTML = '<span class="hint">先连接爪印 / 灵猫 / 负鼠等配件设备</span>'; return; }
  box.innerHTML = spec.commands.map(c => `
    <div class="acc-cmd" data-cmd-name="${esc(c.name)}">
      <b>${esc(c.label)}</b>
      <div class="row wrap">
        ${c.args.map(a => `<input class="input tiny-input" type="${a.type === 'int' ? 'number' : 'text'}"
            data-arg="${esc(c.name)}:${esc(a.key)}" value="${a.optional ? '' : esc(a.default ?? '')}"
            placeholder="${esc(a.label)}">`).join('')}
        <button class="btn btn-sm" data-acc-cmd="${esc(c.name)}">执行</button>
      </div>
    </div>`).join('');
  $$('[data-acc-cmd]').forEach(el => el.onclick = ok(async () => {
    const wrap = el.closest('.acc-cmd');
    const args = {};
    $$('[data-arg]', wrap).forEach(inp => {
      if (inp.value === '') return;
      args[inp.dataset.arg.split(':')[1]] = inp.type === 'number' ? Number(inp.value) : inp.value;
    });
    await post('/api/accessories/command', {
      device_id: $('#accessory-device').value, command: wrap.dataset.cmdName, args,
    });
    toast('配件指令已下发'); scheduleStatus();
  }));
}

async function loadLinks() {
  const d = await api('/api/links');
  state.links = d.rules; state.triggerPresets = d.trigger_presets;
  state.actionTypes = d.action_types; state.simEvents = d.simulate_events;
  renderLinks(); renderLinkForms();
}
function renderLinks() {
  $('#link-count').textContent = state.links.length + ' 条';
  $('#link-rules').innerHTML = state.links.length ? state.links.map(r => `
    <div class="link-rule">
      <label class="switch"><input type="checkbox" data-link-toggle="${esc(r.id)}" ${r.enabled ? 'checked' : ''}><span class="track"></span></label>
      <div class="link-rule-body"><b>${esc(r.name)}</b>
        <div class="hint">${esc((r.trigger || {}).topic || '*')} → ${esc((r.action || {}).type || '?')} · 冷却 ${r.cooldown}s</div></div>
      <button class="btn btn-sm btn-ghost" data-link-del="${esc(r.id)}">删除</button>
    </div>`).join('') : '<div class="hint">还没有联动规则，在下方添加一条。</div>';
  $$('[data-link-toggle]').forEach(el => el.onchange = ok(async () => {
    await api('/api/links/' + encodeURIComponent(el.dataset.linkToggle), {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: el.checked }),
    });
    await loadLinks();
  }));
  $$('[data-link-del]').forEach(el => el.onclick = ok(async () => {
    await api('/api/links/' + encodeURIComponent(el.dataset.linkDel), { method: 'DELETE' });
    await loadLinks(); toast('规则已删除');
  }));
}
function renderLinkForms() {
  $('#link-trigger').innerHTML = state.triggerPresets.map((p, i) =>
    `<option value="${i}">${esc(p.label)}</option>`).join('');
  $('#link-action').innerHTML = Object.entries(state.actionTypes).map(([k, v]) =>
    `<option value="${esc(k)}">${esc(v)}</option>`).join('');
  $('#simulate-buttons').innerHTML = state.simEvents.map((e, i) =>
    `<button class="btn btn-sm" data-sim="${i}">${esc(e.label)}</button>`).join('');
  $$('[data-sim]').forEach(el => el.onclick = ok(async () => {
    const ev = state.simEvents[Number(el.dataset.sim)];
    await post('/api/links/simulate', { topic: ev.topic, data: ev.data });
    toast('已注入：' + ev.label); scheduleStatus();
  }));
}

async function loadAbout() {
  const a = await api('/api/about');
  state.about = a;
  $('#about-app').textContent = a.app;
  $('#about-version').textContent = `v${a.version} · ${a.license} 开源`;
  $('#about-author').textContent = `${a.author}（GitHub @${a.github_name}）`;
  $('#about-email').textContent = '联系邮箱：' + a.email;
  $('#about-sponsor').href = a.sponsor;
  $('#side-sponsor').href = a.sponsor;
  $('#about-links').innerHTML = a.links.map(l =>
    `<a class="about-link ${l.primary ? 'primary' : ''}" href="${esc(l.url)}" target="_blank" rel="noopener"><b>${esc(l.label)}</b><span>${esc(l.desc)}</span></a>`).join('');
  $('#about-docs').innerHTML = a.official_docs.map(d =>
    `<a class="btn btn-sm" href="${esc(d.url)}" target="_blank" rel="noopener">${esc(d.label)}</a>`).join('');
  $('#about-notice').textContent = a.notice;
  $('#about-runtime').textContent = JSON.stringify(a.runtime, null, 2);
}

async function loadV024() {
  await Promise.all([loadCategories(), loadSync(), loadFire(),
                     loadDevices(), loadLinks(), loadAbout()]);
}

function bindV024() {
  // 波形分类
  $('#wave-category-filter').onchange = ok(e => loadWaves(e.target.value));
  $('#btn-category-add').onclick = ok(async () => {
    const name = $('#wave-category-new').value.trim(); if (!name) return;
    await post('/api/waveforms/categories', { name });
    $('#wave-category-new').value = '';
    await loadCategories(); toast('分类已添加');
  });
  $('#btn-category-assign').onclick = ok(async () => {
    const cat = $('#wave-category-assign').value;
    await api('/api/waveforms/' + encodeURIComponent(state.selectedWave) + '/category', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ category: cat }),
    });
    await loadWaves(); toast('已归入「' + cat + '」');
  });
  $('#btn-category-del').onclick = ok(async () => {
    const cat = state.activeCategory;
    if (!cat) { toast('请先选择一个分类', true); return; }
    await api('/api/waveforms/categories/' + encodeURIComponent(cat), { method: 'DELETE' });
    state.activeCategory = '';
    await Promise.all([loadCategories(), loadWaves('')]); toast('分类已删除，波形归入未分类');
  });

  // AB 同步
  $('#btn-sync-save').onclick = ok(() => saveSync());
  $('#quick-sync-wave').onchange = ok(e => saveSync({ ...state.sync, wave: e.target.checked }, true));
  $('#quick-sync-strength').onchange = ok(e => saveSync({ ...state.sync, strength: e.target.checked }, true));

  // 一键开火
  $('#btn-fire-save').onclick = ok(async () => {
    await post('/api/fire/config', {
      channel: $('#fire-channel').value, target: $('#fire-target').value,
      value: Number($('#fire-value').value), waveform: $('#fire-wave').value,
      loop: $('#fire-loop').checked, max_hold: Number($('#fire-hold').value),
    });
    await loadFire(); toast('开火设置已保存');
  });
  const hold = $('#btn-fire-hold');
  hold.addEventListener('pointerdown', e => { e.preventDefault(); firePress(); });
  hold.addEventListener('pointerup', fireRelease);
  hold.addEventListener('pointercancel', fireRelease);
  window.addEventListener('mouseup', () => { if (state.fireHolding) fireRelease(); });
  window.addEventListener('blur', () => { if (state.fireHolding) fireRelease(); });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden && state.fireHolding) fireRelease();
  });
  $('#btn-fire-press').onclick = ok(firePress);
  $('#btn-fire-release').onclick = ok(fireRelease);

  // 多设备
  $('#btn-device-add').onclick = ok(async () => {
    await post('/api/device/connect', {
      transport: $('#new-device-transport').value,
      address: $('#new-device-address').value.trim(),
    });
    await Promise.all([loadDevices(), loadStatus(), loadPair()]);
    toast('设备已添加（已有连接保持在线）');
  });
  $('#btn-devices-refresh').onclick = ok(async () => {
    await Promise.all([loadDevices(), loadLinks()]); toast('已刷新');
  });
  $('#accessory-device').onchange = () => renderAccessoryCommands();

  // 联动规则
  $('#btn-link-add').onclick = ok(async () => {
    const preset = state.triggerPresets[Number($('#link-trigger').value)] || {};
    const type = $('#link-action').value;
    const param = $('#link-param').value.trim();
    const action = { type };
    if (type === 'set_strength') { action.value = Number(param) || 30; action.channel = 'A'; }
    else if (type === 'add_strength') { action.delta = Number(param) || 5; action.channel = 'A'; }
    else if (type === 'play_waveform') { action.key = param || 'breath'; action.channel = 'A'; action.loop = false; }
    else if (type === 'clear') { action.channel = 'A'; }
    const r = await post('/api/links', {
      name: $('#link-name').value.trim() || `${preset.label || '事件'} → ${state.actionTypes[type] || type}`,
      enabled: true, cooldown: 0.5, trigger: preset.trigger || { topic: 'sensor.event' }, action,
    });
    $('#link-name').value = ''; $('#link-result').textContent = '已添加：' + r.rule.name;
    await loadLinks(); toast('联动规则已添加');
  });
}

init();
