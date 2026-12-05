/* Operations: live worker health, redacted alerts, the
 * approval inbox, and the emergency stop. Every number comes
 * from the API on each refresh; nothing is cached, averaged, or
 * guessed. Stopped means the row says so — a request receipt is
 * shown as a request until the state actually changes. */
import { api } from '../api.js';
import { esc, fmtWhen, statusPill, banner, emptyState } from '../format.js';

export async function viewOps(el) {
  let timer = null;

  async function load() {
    let health = null;
    let alerts = { rows: [], total: 0 };
    let pending = { approvals: [] };
    try {
      [health, alerts, pending] = await Promise.all([
        api.workers(), api.alerts('?page_size=20'), api.approvals(),
      ]);
    } catch (err) {
      el.innerHTML = `<div class="panel">${banner('bad', `<strong>Operations unreachable:</strong> ${esc(err.message)}`)}</div>`;
      return;
    }
    const rows = health.workers || [];
    el.innerHTML = `<div class="panel">`
      + `<h2>Worker health</h2>`
      + (health.frozen
        ? banner('bad', `<strong>Admission frozen</strong> — emergency stop is active. New submits are refused until cleared.`)
        : '')
      + `<div class="kv">`
      + `<div><span class="dim">Browser slots</span><strong>${esc(String(health.slots_held))} / ${esc(String(health.slots_total))} held</strong></div>`
      + `<div><span class="dim">Open runs</span><strong>${esc(String(health.open_executions))} / ${esc(String(health.inflight_limit))} admitted</strong></div>`
      + `</div>`
      + (rows.length
        ? `<div class="table-wrap"><table class="data"><thead><tr><th>Run</th><th>Workflow</th><th>Status</th><th>Phase</th><th>Flags</th></tr></thead><tbody>`
          + rows.map((w) => `<tr><td><a href="#/run/${esc(w.id)}"><code>${esc(String(w.id).slice(0, 8))}</code></a></td>`
            + `<td>${esc(w.workflow_id || '?')}</td><td>${statusPill(w.status)}</td>`
            + `<td class="mono">${esc(w.phase || '?')}</td>`
            + `<td>${w.cancelled ? '<span class="pill warn">cancel requested</span>' : ''}${w.paused ? ' <span class="pill warn">paused</span>' : ''}</td></tr>`).join('')
          + `</tbody></table></div>`
        : `<p class="dim">No live workers.</p>`)
      + `</div>`
      + `<div class="panel"><h2>Emergency stop</h2>`
      + `<p class="dim">Cancels every open run and freezes admission. Schedules halt. Restart clears the freeze; nothing else does.</p>`
      + `<div class="btn-row"><button class="btn danger" id="ops-stop">Emergency stop</button>`
      + `<button class="btn" id="ops-clear">Clear freeze</button>`
      + `<span class="dim" id="ops-stop-msg"></span></div></div>`
      + `<div class="panel"><h2>Approval inbox (${(pending.approvals || []).length} pending)</h2>`
      + ((pending.approvals || []).length
        ? `<div class="table-wrap"><table class="data"><thead><tr><th>Request</th><th>Action</th><th>Scope</th><th></th></tr></thead><tbody>`
          + pending.approvals.map((a) => `<tr><td class="mono">${esc(a.id.slice(0, 8))}</td>`
            + `<td><code>${esc(a.action)}</code></td>`
            + `<td class="mono">${esc(JSON.stringify(a.scope))}</td>`
            + `<td><button class="btn" data-approve="${esc(a.id)}">Approve ×1</button></td></tr>`).join('')
          + `</tbody></table></div>`
        : `<p class="dim">No pending approvals.</p>`)
      + `</div>`
      + `<div class="panel"><h2>Alerts (${esc(String(alerts.total))})</h2>`
      + (alerts.rows.length
        ? `<ul class="chronicle-events">` + alerts.rows.map((a) =>
          `<li><span><code>#${esc(String(a.id))}</code> `
          + `<span class="pill ${a.severity === 'critical' ? 'bad' : a.severity === 'warn' ? 'warn' : ''}">${esc(a.severity)}</span> `
          + `<strong>${esc(a.kind)}</strong> — ${esc(a.summary)} `
          + `<span class="dim">${esc(fmtWhen(a.created_at))}</span></span></li>`).join('')
          + `</ul>`
        : emptyState('No alerts recorded.'))
      + `</div>`;
    wire(el);
  }

  function wire(scope) {
    const stop = scope.querySelector('#ops-stop');
    if (stop) stop.addEventListener('click', async () => {
      if (!window.confirm('Emergency stop: cancel every open run and freeze admission?')) return;
      stop.disabled = true;
      const msg = scope.querySelector('#ops-stop-msg');
      try {
        const done = await api.emergencyStop('operator console stop');
        msg.textContent = `Stopped ${done.cancelled.length} run(s); admission frozen.`;
      } catch (err) {
        msg.textContent = `Failed: ${err.message}`;
      } finally {
        stop.disabled = false;
        load();
      }
    });
    const clear = scope.querySelector('#ops-clear');
    if (clear) clear.addEventListener('click', async () => {
      clear.disabled = true;
      try {
        await api.emergencyClear();
      } finally {
        clear.disabled = false;
        load();
      }
    });
    scope.querySelectorAll('[data-approve]').forEach((b) => b.addEventListener('click', async () => {
      b.disabled = true;
      try {
        await api.approvalApprove(b.dataset.approve);
      } finally {
        load();
      }
    }));
  }

  el.innerHTML = `<div class="panel"><p class="dim" style="margin:0">Loading operations…</p></div>`;
  await load();
  timer = setInterval(load, 5000);
  return () => { if (timer) clearInterval(timer); };
}
