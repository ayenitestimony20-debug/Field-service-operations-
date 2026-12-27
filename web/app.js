(() => {
  const $ = (id) => document.getElementById(id);
  let token = sessionStorage.getItem('fieldToken') || '';
  let orders = [];
  let currentDetail = null;
  const api = async (path, options = {}) => {
    const response = await fetch(`/api${path}`, { ...options, headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(options.headers || {}) } });
    const body = response.status === 204 ? null : await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || `Request failed (${response.status})`);
    return body;
  };
  const message = (text, error = false) => { $('message').textContent = text; $('message').style.color = error ? '#a52d32' : '#356775'; };
  function showApp() { $('login-panel').hidden = true; $('app-panel').hidden = false; }
  function showLogin() { $('login-panel').hidden = false; $('app-panel').hidden = true; $('session').textContent = 'Not signed in'; }
  function badge(status) { return `<span class="pill">${status.replaceAll('_', ' ')}</span>`; }
  function escapeHtml(value) { return String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch])); }
  async function loadOrders() {
    try {
      const filter = $('status-filter').value;
      orders = await api(`/work-orders${filter ? `?status=${encodeURIComponent(filter)}` : ''}`);
      $('orders').innerHTML = orders.map(o => `<tr><td class="ref">${escapeHtml(o.reference)}</td><td>${escapeHtml(o.title)}</td><td>${badge(o.priority)}</td><td>${badge(o.status)}</td><td>${o.technician_id ?? 'Unassigned'}</td><td>${o.scheduled_start ? new Date(o.scheduled_start).toLocaleString() : '—'}</td><td><button class="open-detail" data-id="${o.id}">Open →</button></td></tr>`).join('') || '<tr><td colspan="7" class="muted">No work orders found.</td></tr>';
      const all = await api('/work-orders');
      $('open-count').textContent = all.filter(x => !['COMPLETED','CANCELLED'].includes(x.status)).length;
      $('scheduled-count').textContent = all.filter(x => x.status === 'SCHEDULED').length;
      $('progress-count').textContent = all.filter(x => x.status === 'IN_PROGRESS').length;
      $('completed-count').textContent = all.filter(x => x.status === 'COMPLETED').length;
      $('session').textContent = 'Connected';
    } catch (err) { message(err.message, true); if (/token|auth|unauthorized/i.test(err.message)) logout(); }
  }
  function logout() { token = ''; sessionStorage.removeItem('fieldToken'); showLogin(); }
  async function openDetail(id) {
    try {
      const data = await api(`/work-orders/${id}`); const o = data.work_order;
      currentDetail = data;
      $('detail-title').textContent = `${o.reference} · ${o.title}`;
      $('detail-body').innerHTML = `<div class="detail-row"><b>Status</b><div>${badge(o.status)} &nbsp; ${badge(o.priority)}</div></div><div class="detail-row"><b>Technician ID</b><div>${o.technician_id ?? 'Unassigned'}</div></div><div class="detail-row"><b>Schedule</b><div>${o.scheduled_start ? new Date(o.scheduled_start).toLocaleString() : 'Not scheduled'}</div></div><div class="detail-row"><b>Description</b><div>${escapeHtml(o.description || 'No description')}</div></div><div class="detail-row"><b>Checklist</b>${data.checklist.map(c => `<label class="check"><input type="checkbox" data-check="${c.id}" ${c.completed ? 'checked' : ''} ${o.status !== 'IN_PROGRESS' ? 'disabled' : ''}>${escapeHtml(c.label)} ${c.required ? '(required)' : ''}</label>`).join('') || '<div class="muted">No checklist items.</div>'}</div><div class="detail-row"><b>Parts used</b><div>${data.parts.map(p => `${escapeHtml(p.name)} × ${p.quantity}`).join('<br>') || 'None recorded'}</div></div><div class="detail-row"><b>Sign-off</b><div>${escapeHtml(o.customer_signoff_name || 'Awaiting customer sign-off')}</div></div><div class="detail-actions">${o.status === 'SCHEDULED' ? `<button data-action="start" data-id="${o.id}">Start work</button>` : ''}${o.status === 'IN_PROGRESS' ? `<button class="secondary" data-action="block" data-id="${o.id}">Block work</button><button data-action="complete" data-id="${o.id}">Complete with sign-off</button>` : ''}${o.status === 'BLOCKED' ? `<button data-action="resume" data-id="${o.id}">Resume work</button>` : ''}</div>`;
      $('detail-dialog').showModal();
    } catch (err) { message(err.message, true); }
  }
  $('login-form').addEventListener('submit', async e => {
    e.preventDefault(); $('login-error').textContent = '';
    const form = new FormData(e.currentTarget);
    try { const data = await fetch('/api/auth/login', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ email: form.get('email'), password: form.get('password') }) }).then(async r => { const b = await r.json(); if (!r.ok) throw new Error(b.detail || 'Sign-in failed'); return b; }); token = data.access_token; sessionStorage.setItem('fieldToken', token); showApp(); await loadOrders(); }
    catch (err) { $('login-error').textContent = err.message; }
  });
  $('orders').addEventListener('click', e => { const btn = e.target.closest('[data-id]'); if (btn) openDetail(Number(btn.dataset.id)); });
  $('detail-body').addEventListener('click', async e => {
    const btn = e.target.closest('[data-action]'); if (!btn) return;
    const id = Number(btn.dataset.id);
    try {
      if (btn.dataset.action === 'start') await api(`/work-orders/${id}/start`, { method: 'POST' });
      if (btn.dataset.action === 'block') {
        const reason = window.prompt('Why is this work blocked?');
        if (!reason || !reason.trim()) return;
        await api(`/work-orders/${id}/block?reason=${encodeURIComponent(reason.trim())}`, { method: 'POST' });
      }
      if (btn.dataset.action === 'resume') await api(`/work-orders/${id}/resume`, { method: 'POST' });
      if (btn.dataset.action === 'complete') {
        const name = window.prompt('Enter the customer name confirming completion:'); if (!name || !name.trim()) return;
        const expected = currentDetail?.work_order?.version;
        if (!Number.isInteger(expected)) throw new Error('Refresh the work order before completing it.');
        await api(`/work-orders/${id}/complete`, { method: 'POST', body: JSON.stringify({ customer_signoff_name: name.trim(), completion_notes: '', expected_version: expected }) });
      }
      $('detail-dialog').close(); currentDetail = null; await loadOrders(); message('Work order updated.');
    } catch (err) { message(err.message, true); }
  });
  $('detail-body').addEventListener('change', async e => {
    if (!e.target.matches('[data-check]')) return;
    const checkId = Number(e.target.dataset.check);
    const order = currentDetail?.work_order;
    if (!order) { e.target.checked = !e.target.checked; message('Work order details are unavailable; reopen the record.', true); return; }
    try {
      const result = await api(`/work-orders/${order.id}/checklist/${checkId}`, { method: 'PATCH', body: JSON.stringify({ completed: e.target.checked }) });
      currentDetail.work_order.version = result.work_order_version;
      const listed = orders.find(item => item.id === order.id);
      if (listed) listed.version = result.work_order_version;
      message('Checklist updated.');
    } catch (err) { e.target.checked = !e.target.checked; message(err.message, true); }
  });
  $('refresh').addEventListener('click', loadOrders); $('logout').addEventListener('click', logout); $('status-filter').addEventListener('change', loadOrders); $('close-dialog').addEventListener('click', () => $('detail-dialog').close());
  if (token) { showApp(); loadOrders(); }
})();
