/* 色牢度染厂台 · lights —— df_f07_wl 晒机席开窗管控 */
(function () {
  /* 原有通用 CRUD 页：在机数据正式列 + 本工序结果写入（服务端已加皂洗硬闸） */
  DF.bindPage({
    active: 'lights',
    apiBase: '/api/lights',
    preferredKeys: ['id', 'test_no', 'lot_no', 'hours', 'grade', 'status', 'note'],
    formMap: {
      hours: (v) => Number(v),
      grade: (v) => Number(v),
    },
  });

  const $ = (id) => document.getElementById(id);
  const esc = DF.esc;

  async function getJson(url) {
    const res = await fetch(url, { credentials: 'same-origin' });
    const data = await res.json().catch(() => ({}));
    return { status: res.status, data };
  }

  function lampClass(tone) {
    return tone === 'ok' ? 'lamp-ok' : tone === 'bad' ? 'lamp-bad' : tone === 'warn' ? 'lamp-warn' : 'lamp-unknown';
  }

  function badgeClass(tone) {
    return tone === 'ok' ? 'badge-ok' : tone === 'bad' ? 'badge-bad' : tone === 'warn' ? 'badge-warn' : 'badge-unknown';
  }

  function renderLamp(lamp) {
    const host = $('light-lamp');
    const text = $('light-lamp-text');
    if (!host || !lamp) return;
    host.className = 'lamp ' + lampClass(lamp.tone);
    text.textContent = `${lamp.lamp || '未知'} · ${lamp.reason || ''}`;
  }

  function renderWashCheck(lamp, letter) {
    const host = $('wash-flag-check');
    if (!host) return;
    const w = lamp && lamp.wash;
    const pkg = (letter && letter.package) || {};
    if (!w) {
      host.innerHTML = `<span class="muted">皂洗详情：该批尚无 wash_fast 记录；物化包达标旗 = ${esc(pkg.wash_flag || '缺失')}</span>`;
      return;
    }
    const stClass = DF.STATUS_CLASS[w.status] || '';
    host.innerHTML =
      `<div><strong>皂洗详情同屏核（wash_fast 最新）</strong></div>` +
      `<div>检测号 ${esc(w.test_no)} ｜ 等级 ${esc(w.grade)} ｜ 状态 <span class="${stClass}">${esc(w.status)}</span> ｜ 更新 ${esc(w.updated_at || w.created_at || '')}</div>` +
      `<div>染程物化包 ${esc(pkg.package_no || '')} 烙定达标旗：<span class="${pkg.wash_passed ? 'st-ok' : 'st-bad'}">${esc(pkg.wash_flag || lamp.wash_flag)}</span>` +
      ` ｜ 旁路角标轨：${esc((letter && letter.badge_track && letter.badge_track.label) || '—')}</div>`;
  }

  function renderLetter(letter) {
    const badge = $('light-badge');
    const directive = $('light-letter-directive');
    const reason = $('light-letter-reason');
    if (!badge || !letter) return;
    badge.className = 'badge ' + badgeClass(letter.tone);
    badge.textContent = letter.badge || '—';
    const dirText = { forbid: '晒机函：禁晒', may_open: '晒机函：可开', window_open: '晒机函：开窗中' }[letter.directive] || '晒机函';
    if (directive) directive.textContent = dirText;
    if (reason) reason.textContent = letter.reason || '';
  }

  function renderLampQueue(items) {
    const host = $('lamp-queue');
    if (!host) return;
    if (!items || !items.length) { host.innerHTML = '<p class="muted">暂无坯布批</p>'; return; }
    const rows = items.map((it) => `
      <tr>
        <td>${esc(it.lot_no)}</td>
        <td><span class="lamp lamp-inline ${lampClass(it.tone)}"><span class="lamp-dot"></span>${esc(it.lamp)}</span></td>
        <td><span class="${it.wash_ok ? 'st-ok' : 'st-bad'}">${esc(it.wash_flag)}</span></td>
        <td>${esc(it.reason)}</td>
      </tr>`).join('');
    host.innerHTML = `<table class="data"><thead><tr><th>坯布批号</th><th>齐套灯</th><th>皂洗旗</th><th>联读拒因</th></tr></thead><tbody>${rows}</tbody></table>`;
  }

  function renderOpened(items) {
    const host = $('board-opened');
    if (!host) return;
    if (!items || !items.length) { host.innerHTML = '<p class="muted">暂无已开窗（皂洗未达标批不会进入本集合）</p>'; return; }
    const keys = ['window_no', 'lot_no', 'form', 'wash_flag', 'status', 'actor', 'opened_at'];
    DF.renderTable(host, items, keys);
  }

  function renderBlocked(items) {
    const host = $('board-blocked');
    if (!host) return;
    if (!items || !items.length) { host.innerHTML = '<p class="muted">暂无拒因条</p>'; return; }
    host.innerHTML = '<ul class="rej-list">' + items.map((b) => `
      <li class="rej-row">
        <div class="rej-head">
          <span class="badge badge-bad">${esc(b.code || 'DENIED')}</span>
          <strong>${esc(b.lot_no)}</strong>
          <span class="muted">${esc(b.form || '未择形态')} ｜ 皂洗旗 ${esc(b.wash_flag || '未知')} ｜ ${esc(b.actor || 'system')} ｜ ${esc(b.created_at || '')}</span>
        </div>
        <div class="rej-reason">${esc(b.reason || '')}</div>
      </li>`).join('') + '</ul>';
  }

  function renderShadows(items) {
    const host = $('board-shadows');
    if (!host) return;
    if (!items || !items.length) { host.innerHTML = '<p class="muted">旁路账册暂无影子事件</p>'; return; }
    host.innerHTML = '<ul class="rej-list">' + items.map((e) => `
      <li class="rej-row rej-archive">
        <div class="rej-head">
          <span class="badge badge-unknown">${esc(e.kind || e.event)}</span>
          <strong>${esc(e.lot_no)}</strong>
          <span class="muted">${esc(e.event)} ｜ ${esc(e.actor || 'system')} ｜ ${esc(e.created_at || '')}</span>
        </div>
        <div class="rej-reason">${esc(e.reason || '')}</div>
      </li>`).join('') + '</ul>';
  }

  async function refreshDesk() {
    const lot = ($('open-lot') && $('open-lot').value || 'LOT-秋香03').trim();
    try {
      const [lampR, letterR, boardR, lampsR] = await Promise.all([
        getJson(`/api/lights/readiness?lot_no=${encodeURIComponent(lot)}`),
        getJson(`/api/lights/letter?lot_no=${encodeURIComponent(lot)}`),
        getJson('/api/lights/board'),
        getJson('/api/lights/lamps'),
      ]);
      if (lampR.status === 200) { renderLamp(lampR.data); renderWashCheck(lampR.data, letterR.data); }
      if (letterR.status === 200) renderLetter(letterR.data);
      if (boardR.status === 200) {
        renderOpened(boardR.data.opened);
        renderBlocked(boardR.data.blocked);
        renderShadows(boardR.data.shadows);
      }
      if (lampsR.status === 200) renderLampQueue(lampsR.data.items);
    } catch (ex) {
      DF.flash('开窗看板加载失败：' + (ex.message || ex), true);
    }
  }

  async function submitOpen(ev) {
    ev.preventDefault();
    const lot = ($('open-lot').value || '').trim();
    const form = $('open-form').value;
    if (!lot) { DF.flash('请填写坯布批号', true); return; }
    if (!form) { DF.flash('开日晒前须择定工程形态', true); return; }
    const btn = $('btn-open-window');
    if (btn) btn.disabled = true;
    try {
      const res = await fetch('/api/lights/open', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'same-origin',
        body: JSON.stringify({ lot_no: lot, form }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.ok) {
        DF.flash(`开窗成功：${data.window.window_no}（${form}），皂洗旗 ${data.window.wash_flag}`, false);
      } else {
        DF.flash(`拒开[${data.code || res.status}]：${data.detail || data.description || data.reason || res.statusText}`, true);
      }
      await refreshDesk();
      document.getElementById('btn-refresh')?.click();
    } catch (ex) {
      DF.flash('开窗请求失败：' + (ex.message || ex), true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function init() {
    $('open-desk-form')?.addEventListener('submit', submitOpen);
    $('btn-desk-refresh')?.addEventListener('click', refreshDesk);
    $('btn-lamps-refresh')?.addEventListener('click', refreshDesk);
    $('open-lot')?.addEventListener('change', refreshDesk);
    refreshDesk();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
