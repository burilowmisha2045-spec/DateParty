/* «Мои билеты» (Этап 3): вход по одноразовому коду из письма (magic-link), список билетов с QR,
   .ics «Добавить в календарь», привязка Telegram. */
(() => {
  const $ = (s, root = document) => root.querySelector(s);
  const api = window.DPApi;
  const TOKEN_KEY = 'dp_my_token';
  const EMAIL_KEY = 'dp_my_email';
  const STATUS_LABELS = {
    issued: 'Действителен',
    checked_in: 'Вход выполнен',
    cancelled: 'Отменён',
    prepared: 'Не выдан',
  };

  let pendingEmail = '';

  function esc(v) {
    return String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function fmtPrice(value) {
    const n = Number(value) || 0;
    if (n <= 0) return 'Бесплатно';
    return `${n.toLocaleString('ru-RU')} ₽`;
  }

  function show(el, visible) {
    if (el) el.hidden = !visible;
  }

  function setMessage(el, text, kind = '', html = false) {
    if (!el) return;
    if (!text) {
      el.hidden = true;
      el.textContent = '';
      return;
    }
    el.hidden = false;
    el.className = 'my-message' + (kind ? ` ${kind}` : '');
    if (html) el.innerHTML = text;
    else el.textContent = text;
  }

  function clearDevCode() {
    const hint = $('#devCodeHint');
    if (hint) {
      hint.hidden = true;
      hint.innerHTML = '';
    }
  }

  function showLogin(prefillEmail) {
    show($('#loginCard'), true);
    show($('#ticketsSection'), false);
    show($('#requestStep'), true);
    show($('#verifyStep'), false);
    setMessage($('#requestMessage'), '');
    setMessage($('#verifyMessage'), '');
    setMessage($('#codeSentMessage'), '');
    clearDevCode();
    const emailInput = $('#myEmail');
    if (emailInput) emailInput.value = prefillEmail || '';
    document.title = 'Мои билеты — Date Party';
  }

  function accentOf(ticket) {
    const value = String(ticket.event_accent || '');
    return /^#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?$/.test(value) ? value : '#c6f36b';
  }

  function renderTickets(tickets) {
    const grid = $('#myTickets');
    const empty = $('#myEmpty');
    if (!tickets.length) {
      grid.innerHTML = '';
      setMessage(empty, 'Билетов пока нет. <a href="index.html">Выбрать событие →</a>', '', true);
      show(empty, true);
      return;
    }
    show(empty, false);
    grid.innerHTML = tickets.map((t) => {
      const accent = accentOf(t);
      const status = String(t.status || 'issued');
      const label = STATUS_LABELS[status] || status;
      const inactive = status === 'checked_in' || status === 'cancelled';
      const image = String(t.event_image || '').replace(/'/g, '%27').replace(/\)/g, '%29');
      const coverStyle = image
        ? ` style="background-image:linear-gradient(180deg, rgba(8,8,8,.18), rgba(8,8,8,.88)), url('${esc(image)}')"`
        : '';
      const participants = (t.participants || []).join(', ') || '—';
      const discount = Number(t.discount) || 0;
      const priceHtml = discount > 0
        ? `<s>${esc(fmtPrice((Number(t.price) || 0) + discount))}</s>${esc(fmtPrice(t.price))}${t.promo_code ? ` · ${esc(t.promo_code)}` : ''}`
        : esc(fmtPrice(t.price));
      const qrHtml = t.qr_data_url
        ? `<div class="my-qr-wrap"><img src="${esc(t.qr_data_url)}" alt="QR-код билета ${esc(t.code)}"${inactive ? ' style="opacity:.28;filter:grayscale(1)"' : ''}>${
            status === 'checked_in' ? '<div class="my-qr-stamp">Вход выполнен</div>'
              : (status === 'cancelled' ? '<div class="my-qr-stamp">Отменён</div>' : '')
          }</div>`
        : '';
      const place = [t.event_place, t.event_address].filter(Boolean).join(', ') || '—';
      return `<article class="my-ticket${inactive ? ' inactive' : ''}" style="--ticket-accent:${esc(accent)}">
        <div class="my-ticket-cover"${coverStyle}>
          <span class="my-status ${esc(status)}">${esc(label)}</span>
          <h3>${esc(t.event_title)}</h3>
          <p>${esc([t.event_date_label, t.event_place].filter(Boolean).join(' · '))}</p>
        </div>
        <div class="my-ticket-body">
          ${qrHtml}
          <p class="my-code">${esc(t.code)}</p>
          <dl class="my-info">
            <div><dt>Тип</dt><dd>${esc(t.ticket_type_name || 'Стандартный')}</dd></div>
            <div><dt>Участники</dt><dd>${esc(participants)}</dd></div>
            <div><dt>Цена</dt><dd>${priceHtml}</dd></div>
            <div><dt>Когда</dt><dd>${esc(t.event_date_label || '—')}</dd></div>
            <div><dt>Где</dt><dd>${esc(place)}</dd></div>
          </dl>
          <div class="my-actions">
            ${status !== 'cancelled' ? `<a class="my-action-btn primary" href="${esc(api.calendarUrl(t.qr_payload))}" target="_blank" rel="noopener">Добавить в календарь (.ics)</a>` : ''}
            ${status !== 'cancelled' ? `<button type="button" class="my-action-btn tg" data-tg-email="${esc(t.email)}">Получить в Telegram</button><div class="tg-panel" hidden></div>` : ''}
            <a class="my-action-btn" href="event.html?id=${encodeURIComponent(t.event_id)}">К событию</a>
          </div>
        </div>
      </article>`;
    }).join('');
  }

  async function loadTickets(token, email) {
    show($('#loginCard'), false);
    show($('#ticketsSection'), true);
    $('#myEmailLabel').textContent = email || 'ваш email';
    const grid = $('#myTickets');
    grid.innerHTML = '<p class="my-intro">Загружаем билеты…</p>';
    show($('#myEmpty'), false);
    try {
      const tickets = await api.getMyTickets(token);
      renderTickets(Array.isArray(tickets) ? tickets : []);
    } catch (err) {
      if (err && err.status === 401) {
        localStorage.removeItem(TOKEN_KEY);
        localStorage.removeItem(EMAIL_KEY);
        showLogin(email);
        setMessage($('#requestMessage'), 'Сессия истекла — запросите новый код.', 'err');
        return;
      }
      grid.innerHTML = '';
      setMessage($('#myEmpty'), (err && err.message) || 'Не удалось загрузить билеты', 'err');
      show($('#myEmpty'), true);
    }
  }

  function bindEvents() {
    $('#requestForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const emailInput = $('#myEmail');
      const email = emailInput.value.trim().toLowerCase();
      setMessage($('#requestMessage'), '');
      if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
        setMessage($('#requestMessage'), 'Укажите корректный email', 'err');
        emailInput.focus();
        return;
      }
      const btn = $('#requestBtn');
      const label = btn.textContent;
      btn.disabled = true;
      btn.textContent = 'Отправляем…';
      try {
        const res = await api.requestMyCode(email);
        pendingEmail = email;
        show($('#requestStep'), false);
        show($('#verifyStep'), true);
        setMessage($('#codeSentMessage'), (res && res.message) || 'Код отправлен на почту.', 'ok');
        setMessage($('#verifyMessage'), '');
        const codeInput = $('#myCode');
        const hint = $('#devCodeHint');
        if (res && res.dev_code) {
          hint.hidden = false;
          hint.innerHTML = `Демо-режим (SMTP не настроен): код входа <b>${esc(res.dev_code)}</b><small>Код уже подставлен в поле ниже — нажмите «Войти».</small>`;
          codeInput.value = res.dev_code;
        } else {
          clearDevCode();
          codeInput.value = '';
        }
        codeInput.focus();
      } catch (err) {
        setMessage($('#requestMessage'), (err && err.message) || 'Не удалось отправить код', 'err');
      } finally {
        btn.disabled = false;
        btn.textContent = label;
      }
    });

    $('#verifyForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const code = $('#myCode').value.trim();
      setMessage($('#verifyMessage'), '');
      if (!code) {
        setMessage($('#verifyMessage'), 'Введите код из письма', 'err');
        return;
      }
      if (!pendingEmail) {
        showLogin($('#myEmail').value.trim());
        return;
      }
      const btn = $('#verifyBtn');
      const label = btn.textContent;
      btn.disabled = true;
      btn.textContent = 'Проверяем…';
      try {
        const res = await api.verifyMyCode(pendingEmail, code);
        localStorage.setItem(TOKEN_KEY, res.access_token);
        localStorage.setItem(EMAIL_KEY, res.email || pendingEmail);
        $('#myCode').value = '';
        show($('#verifyStep'), false);
        await loadTickets(res.access_token, res.email || pendingEmail);
      } catch (err) {
        setMessage($('#verifyMessage'), (err && err.message) || 'Не удалось войти', 'err');
      } finally {
        btn.disabled = false;
        btn.textContent = label;
      }
    });

    $('#changeEmailBtn').addEventListener('click', () => {
      showLogin(pendingEmail || $('#myEmail').value.trim());
    });

    $('#logoutBtn').addEventListener('click', () => {
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(EMAIL_KEY);
      pendingEmail = '';
      showLogin('');
    });

    $('#myTickets').addEventListener('click', async (e) => {
      const btn = e.target && e.target.closest ? e.target.closest('button.tg') : null;
      if (!btn) return;
      const panel = btn.parentElement ? btn.parentElement.querySelector('.tg-panel') : null;
      if (!panel) return;
      const email = btn.dataset.tgEmail || '';
      const originalLabel = 'Получить в Telegram';
      btn.disabled = true;
      panel.hidden = false;
      panel.textContent = 'Создаём ссылку для Telegram…';
      try {
        const token = localStorage.getItem(TOKEN_KEY) || '';
        const res = await api.telegramLinkCode(email, token);
        if (res && res.deep_link) {
          panel.innerHTML = `${esc(res.instructions)}<br><a href="${esc(res.deep_link)}" target="_blank" rel="noopener">Открыть Telegram ↗</a>`;
        } else {
          panel.textContent = (res && res.instructions) || 'Telegram-бот не настроен.';
        }
      } catch (err) {
        panel.textContent = (err && err.message) || 'Не удалось создать ссылку для Telegram';
      } finally {
        btn.disabled = false;
        btn.textContent = originalLabel;
      }
    });
  }

  async function init() {
    bindEvents();
    const params = new URLSearchParams(location.search);
    const emailParam = (params.get('email') || '').trim().toLowerCase();
    const savedToken = localStorage.getItem(TOKEN_KEY) || '';
    const savedEmail = localStorage.getItem(EMAIL_KEY) || emailParam;
    if (savedToken) {
      pendingEmail = savedEmail;
      await loadTickets(savedToken, savedEmail);
    } else {
      showLogin(emailParam);
    }
  }

  init();
})();
