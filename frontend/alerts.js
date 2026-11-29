'use strict';

(() => {
  const trigger = document.querySelector('#open-alerts');
  const badge = document.querySelector('#alerts-count-badge');
  const drawer = document.querySelector('#alerts-drawer');
  const closeBtn = document.querySelector('#close-alerts');
  const body = document.querySelector('#alerts-drawer-body');
  if (!trigger || !badge || !drawer || !closeBtn || !body) return;

  async function callPlugin(plugin, action, payload = {}) {
    const resp = await fetch(`/api/plugins/${plugin}/actions/${action}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ payload }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
    return data;
  }

  async function refreshBadge() {
    try {
      const [notif, core] = await Promise.all([
        callPlugin('notifications', 'status', {}),
        callPlugin('agentic_core', 'status', {}),
      ]);
      const total = Number(notif.unread_count || 0) + Number(core.pending_approvals || 0);
      if (total > 0) {
        badge.textContent = String(total);
        badge.hidden = false;
        badge.style.background = Number(notif.unread_critical || 0) > 0 ? '#dc2626' : '#d97706';
      } else {
        badge.hidden = true;
      }
    } catch {
      badge.hidden = true;
    }
  }

  async function renderDrawer() {
    body.textContent = 'Yükleniyor…';
    try {
      const [alertsRes, triggersRes, schedRes] = await Promise.all([
        callPlugin('notifications', 'list_alerts', { unread_only: true, limit: 15 }),
        callPlugin('agentic_core', 'list_triggers', {}),
        callPlugin('agentic_core', 'list_schedules', {}),
      ]);
      body.replaceChildren();

      const hAlerts = document.createElement('h3');
      hAlerts.textContent = 'Okunmamış Uyarılar';
      body.append(hAlerts);

      const alerts = alertsRes.alerts || [];
      if (!alerts.length) {
        const empty = document.createElement('p');
        empty.className = 'memory-status';
        empty.textContent = 'Okunmamış uyarı bulunmuyor.';
        body.append(empty);
      } else {
        for (const item of alerts) {
          const card = document.createElement('div');
          card.style.cssText = 'padding:10px;border:1px solid #e2e8f0;border-radius:8px;margin-bottom:8px;';
          const title = document.createElement('strong');
          title.textContent = `[${String(item.severity || '').toUpperCase()}] ${item.title}`;
          const msg = document.createElement('p');
          msg.style.margin = '6px 0';
          msg.textContent = item.message;
          const ackBtn = document.createElement('button');
          ackBtn.type = 'button';
          ackBtn.className = 'task-step-action';
          ackBtn.textContent = 'Okundu İşaretle';
          ackBtn.addEventListener('click', async () => {
            ackBtn.disabled = true;
            try {
              await callPlugin('notifications', 'acknowledge_alert', { alert_id: item.alert_id });
              await refreshBadge();
              await renderDrawer();
            } catch (err) {
              ackBtn.disabled = false;
              msg.textContent = `${item.message} · Hata: ${err.message || err}`;
            }
          });
          card.append(title, msg, ackBtn);
          body.append(card);
        }
      }

      const hQueue = document.createElement('h3');
      hQueue.style.marginTop = '16px';
      hQueue.textContent = 'Onay Bekleyen Otonom Eylemler';
      body.append(hQueue);

      const pending = triggersRes.pending_approvals || [];
      if (!pending.length) {
        const emptyQ = document.createElement('p');
        emptyQ.className = 'memory-status';
        emptyQ.textContent = 'Onay kuyruğunda bekleyen yüksek riskli eylem yok.';
        body.append(emptyQ);
      } else {
        for (const q of pending) {
          const card = document.createElement('div');
          card.style.cssText = 'padding:10px;border:1px solid #cbd5e1;border-radius:8px;margin-bottom:8px;';
          const target = document.createElement('strong');
          target.textContent = `${q.target} (${q.queue_id})`;
          const pre = document.createElement('pre');
          pre.className = 'tools-output';
          pre.textContent = JSON.stringify(q.payload || {}, null, 2);
          const btnRow = document.createElement('div');
          btnRow.style.cssText = 'display:flex;gap:8px;margin-top:6px;';
          const approveBtn = document.createElement('button');
          approveBtn.type = 'button';
          approveBtn.className = 'task-step-action';
          approveBtn.textContent = 'Onayla ve Çalıştır';
          approveBtn.addEventListener('click', async () => {
            if (!window.confirm(`${q.target} eylemini onaylayıp çalıştırmak istiyor musunuz?`)) return;
            approveBtn.disabled = true;
            try {
              await callPlugin('agentic_core', 'approve_queued_action', { approved: true, queue_id: q.queue_id });
              await refreshBadge();
              await renderDrawer();
            } catch (err) {
              approveBtn.disabled = false;
              target.textContent = `${q.target} (${q.queue_id}) · Hata: ${err.message || err}`;
            }
          });
          const rejectBtn = document.createElement('button');
          rejectBtn.type = 'button';
          rejectBtn.className = 'secondary-action';
          rejectBtn.textContent = 'Reddet';
          rejectBtn.addEventListener('click', async () => {
            if (!window.confirm(`${q.target} kaydı onay kuyruğundan reddedilsin mi?`)) return;
            rejectBtn.disabled = true;
            try {
              await callPlugin('agentic_core', 'reject_queued_action', {
                approved: true,
                queue_id: q.queue_id,
                reason: 'Web Studio üzerinden reddedildi.',
              });
              await refreshBadge();
              await renderDrawer();
            } catch (err) {
              rejectBtn.disabled = false;
              target.textContent = `${q.target} (${q.queue_id}) · Hata: ${err.message || err}`;
            }
          });
          btnRow.append(approveBtn, rejectBtn);
          card.append(target, pre, btnRow);
          body.append(card);
        }
      }

      const hSched = document.createElement('h3');
      hSched.style.marginTop = '16px';
      hSched.textContent = `Zamanlanmış Görevler (${(schedRes.schedules || []).length})`;
      const runDueBtn = document.createElement('button');
      runDueBtn.type = 'button';
      runDueBtn.className = 'secondary-action';
      runDueBtn.textContent = 'Vadesi Gelenleri Çalıştır';
      runDueBtn.addEventListener('click', async () => {
        if (!window.confirm('Vadesi gelen zamanlanmış görevler şimdi çalıştırılsın mı?')) return;
        runDueBtn.disabled = true;
        try {
          await callPlugin('agentic_core', 'run_due_schedules', {});
          await refreshBadge();
          await renderDrawer();
        } catch (err) {
          runDueBtn.disabled = false;
          hSched.textContent = `Zamanlanmış Görevler · Hata: ${err.message || err}`;
        }
      });
      body.append(hSched, runDueBtn);
    } catch (err) {
      body.textContent = `Hata: ${err.message || err}`;
    }
  }

  trigger.addEventListener('click', () => {
    drawer.hidden = !drawer.hidden;
    if (!drawer.hidden) void renderDrawer();
  });
  closeBtn.addEventListener('click', () => {
    drawer.hidden = true;
  });

  refreshBadge();
  setInterval(refreshBadge, 30000);
})();
