/* Страница события (Этап 3): полноэкранный hero с анимированной палитрой, типы билетов,
   остаток мест, промокоды, покупка с Idempotency-Key, .ics, Telegram, «пригласить друга». */
(() => {
  const $ = (s, root = document) => root.querySelector(s);
  const $$ = (s, root = document) => [...root.querySelectorAll(s)];
  const api = window.DPApi;
  const params = new URLSearchParams(location.search);
  const eventId = params.get('id');
  const refCode = params.get('ref') || '';
  const DEFAULT_ACCENT = '#c6f36b';

  let event = null;
  let selectedTypeId = null; // UUID выбранного типа или null (legacy-событие без типов)
  let appliedPromo = null; // { code, discount, final_price }
  let idempotencyKey = newIdempotencyKey();
  let promoRequestSeq = 0;
  let busy = false;

  function newIdempotencyKey() {
    if (window.crypto && typeof window.crypto.randomUUID === 'function') return window.crypto.randomUUID();
    return 'buy-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 12);
  }

  function esc(v) {
    return String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function fmtPrice(value) {
    const n = Number(value) || 0;
    if (n <= 0) return 'Бесплатно';
    return `${n.toLocaleString('ru-RU')} ₽`;
  }

  function parseColor(value) {
    let hex = String(value || '').trim().replace('#', '');
    if (hex.length === 3) hex = hex.split('').map((c) => c + c).join('');
    if (!/^[0-9a-fA-F]{6}$/.test(hex)) return null;
    return {
      r: parseInt(hex.slice(0, 2), 16) / 255,
      g: parseInt(hex.slice(2, 4), 16) / 255,
      b: parseInt(hex.slice(4, 6), 16) / 255,
    };
  }

  function rgbToHsl({ r, g, b }) {
    const max = Math.max(r, g, b);
    const min = Math.min(r, g, b);
    let h = 0;
    let s = 0;
    const l = (max + min) / 2;
    if (max !== min) {
      const d = max - min;
      s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
      if (max === r) h = (g - b) / d + (g < b ? 6 : 0);
      else if (max === g) h = (b - r) / d + 2;
      else h = (r - g) / d + 4;
      h /= 6;
    }
    return { h: h * 360, s: s * 100, l: l * 100 };
  }

  function hslToHex({ h, s, l }) {
    const hh = ((h % 360) + 360) % 360 / 360;
    const ss = Math.max(0, Math.min(100, s)) / 100;
    const ll = Math.max(0, Math.min(100, l)) / 100;
    const hue = (p, q, t) => {
      let tt = t;
      if (tt < 0) tt += 1;
      if (tt > 1) tt -= 1;
      if (tt < 1 / 6) return p + (q - p) * 6 * tt;
      if (tt < 1 / 2) return q;
      if (tt < 2 / 3) return p + (q - p) * (2 / 3 - tt) * 6;
      return p;
    };
    let r;
    let g;
    let b;
    if (ss === 0) {
      r = ll; g = ll; b = ll;
    } else {
      const q = ll < 0.5 ? ll * (1 + ss) : ll + ss - ll * ss;
      const p = 2 * ll - q;
      r = hue(p, q, hh + 1 / 3);
      g = hue(p, q, hh);
      b = hue(p, q, hh - 1 / 3);
    }
    const toHex = (x) => Math.round(x * 255).toString(16).padStart(2, '0');
    return `#${toHex(r)}${toHex(g)}${toHex(b)}`;
  }

  function rotateHue(color, deg) {
    const rgb = parseColor(color);
    if (!rgb) return null;
    const hsl = rgbToHsl(rgb);
    return hslToHex({ h: hsl.h + deg, s: Math.max(55, Math.min(100, hsl.s)), l: Math.max(42, Math.min(68, hsl.l)) });
  }

  function applyPalette(accentValue) {
    const accent = parseColor(accentValue) ? String(accentValue).trim() : DEFAULT_ACCENT;
    const body = document.body;
    body.style.setProperty('--accent', accent);
    body.style.setProperty('--accent-2', rotateHue(accent, 58) || '#7bd8ff');
    body.style.setProperty('--accent-3', rotateHue(accent, -68) || '#ff7bd5');
    document.documentElement.style.setProperty('--accent', accent);
  }

  function setMeta(attr, key, content) {
    let el = document.head.querySelector(`meta[${attr}="${key}"]`);
    if (!el) {
      el = document.createElement('meta');
      el.setAttribute(attr, key);
      document.head.appendChild(el);
    }
    el.setAttribute('content', content);
  }

  function mapLink(e) {
    if (e.latitude != null && e.longitude != null) {
      const lat = encodeURIComponent(e.latitude);
      const lon = encodeURIComponent(e.longitude);
      return `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=15/${lat}/${lon}`;
    }
    const query = e.address || e.place || e.title || '';
    return `https://www.openstreetmap.org/search?query=${encodeURIComponent(query)}`;
  }

  function activeTypes() {
    return (event && Array.isArray(event.ticket_types) ? event.ticket_types : []).filter((t) => t.is_active !== false);
  }

  function isSoldOutReal() {
    return Boolean(event) && event.remaining !== null && event.remaining !== undefined && Number(event.remaining) <= 0;
  }

  function typeSoldOut(t) {
    return Boolean(t) && t.remaining !== null && t.remaining !== undefined && Number(t.remaining) <= 0;
  }

  function findType(id) {
    return activeTypes().find((t) => String(t.id) === String(id)) || null;
  }

  function selectedType() {
    const types = activeTypes();
    if (!types.length) return null;
    return findType(selectedTypeId) || null;
  }

  function basePrice() {
    const t = selectedType();
    return t ? Number(t.price) || 0 : (Number(event && event.price) || 0);
  }

  function minPriceLabel(e) {
    const types = (e.ticket_types || []).filter((t) => t.is_active !== false);
    if (types.length) {
      const min = Math.min(...types.map((t) => Number(t.price) || 0));
      return min > 0 ? `от ${fmtPrice(min)}` : 'Бесплатно';
    }
    const p = Number(e.price) || 0;
    return p > 0 ? `от ${fmtPrice(p)}` : 'Бесплатно';
  }

  function seatsLabel(e) {
    if (e.remaining === null || e.remaining === undefined) return '';
    return Number(e.remaining) > 0 ? `Осталось мест: ${e.remaining}` : 'Мест нет';
  }

  function updateHeroBadges() {
    if (!event) return;
    const priceEl = $('#heroPrice');
    const seatsEl = $('#heroSeats');
    if (priceEl) priceEl.textContent = minPriceLabel(event);
    if (seatsEl) seatsEl.textContent = seatsLabel(event);
  }

  function showBuyError(message) {
    const el = $('#buyError');
    if (!el) return;
    el.textContent = message;
    el.hidden = false;
  }

  function hideBuyError() {
    const el = $('#buyError');
    if (el) el.hidden = true;
  }

  function shareUrl() {
    const url = new URL(location.href);
    url.search = '';
    url.hash = '';
    url.searchParams.set('id', event.id);
    if (refCode) url.searchParams.set('ref', refCode);
    return url.toString();
  }

  function shareText() {
    return [event.title, event.date_label || '', event.place || ''].filter(Boolean).join(' — ');
  }

  function shareLinks(url, text) {
    return {
      telegram: `https://t.me/share/url?url=${encodeURIComponent(url)}&text=${encodeURIComponent(text)}`,
      whatsapp: `https://wa.me/?text=${encodeURIComponent(`${text} ${url}`)}`,
      vk: `https://vk.com/share.php?url=${encodeURIComponent(url)}&title=${encodeURIComponent(event.title)}`,
    };
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch { /* fallback ниже */ }
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok;
    } catch { return false; }
  }

  function flashCopied(el) {
    if (!el) return;
    el.hidden = false;
    window.setTimeout(() => { el.hidden = true; }, 2500);
  }

  let countdownTimer = null;

  function formatCountdown(target) {
    const diff = target.getTime() - Date.now();
    if (Number.isNaN(diff)) return '';
    if (diff <= 0) return 'Событие уже началось';
    const total = Math.floor(diff / 1000);
    const days = Math.floor(total / 86400);
    const h = Math.floor((total % 86400) / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    const pad = (n) => String(n).padStart(2, '0');
    return days > 0
      ? `До старта: ${days} д ${pad(h)}:${pad(m)}:${pad(s)}`
      : `До старта: ${pad(h)}:${pad(m)}:${pad(s)}`;
  }

  function setupCountdown() {
    const el = $('#heroCountdown');
    if (!el) return;
    if (countdownTimer) {
      clearInterval(countdownTimer);
      countdownTimer = null;
    }
    const target = event && event.date ? new Date(event.date) : null;
    if (!target || Number.isNaN(target.getTime())) {
      el.hidden = true;
      el.textContent = '';
      return;
    }
    const tick = () => {
      const text = formatCountdown(target);
      el.textContent = text;
      el.hidden = !text;
    };
    tick();
    countdownTimer = setInterval(tick, 1000);
  }

  function setAiLoading(loading) {
    const btn = $('#aiAskBtn');
    const input = $('#aiQuestion');
    const answer = $('#aiAnswer');
    const err = $('#aiError');
    if (btn) {
      btn.disabled = loading;
      btn.innerHTML = loading ? 'Думаем…' : 'Спросить <b>↗</b>';
    }
    if (input) input.disabled = loading;
    if (loading && answer) {
      answer.hidden = false;
      answer.classList.add('is-loading');
      const src = $('#aiSource');
      const note = $('#aiSourceNote');
      const text = $('#aiAnswerText');
      if (src) src.textContent = 'AI';
      if (note) note.textContent = 'печатает…';
      if (text) text.textContent = 'Секунду, смотрю детали события…';
    }
    if (loading && err) err.hidden = true;
  }

  function showAiError(message) {
    const err = $('#aiError');
    if (err) {
      err.textContent = message;
      err.hidden = false;
    }
    const answer = $('#aiAnswer');
    if (answer) {
      answer.hidden = true;
      answer.classList.remove('is-loading');
    }
  }

  async function askAi(question) {
    const q = String(question || '').trim();
    if (q.length < 2) {
      showAiError('Напишите вопрос чуть подробнее — например, «Что надеть?»');
      return;
    }
    if (!event) return;
    setAiLoading(true);
    try {
      const res = await api.askConcierge(event.id, q);
      const answer = $('#aiAnswer');
      const text = $('#aiAnswerText');
      const src = $('#aiSource');
      const note = $('#aiSourceNote');
      if (answer) {
        answer.hidden = false;
        answer.classList.remove('is-loading');
      }
      if (text) text.textContent = res.answer || 'Не удалось получить ответ.';
      const isLlm = res.source === 'llm';
      if (src) src.textContent = isLlm ? 'LLM' : 'Локально';
      if (note) {
        note.textContent = isLlm
          ? `ответ модели ${res.model || ''}`.trim()
          : 'правила по данным события — без внешних запросов';
      }
    } catch (err) {
      showAiError(err && err.message ? err.message : 'AI-консьерж временно недоступен. Попробуйте ещё раз.');
    } finally {
      setAiLoading(false);
    }
  }

  function setupAiConcierge() {
    const form = $('#aiForm');
    const input = $('#aiQuestion');
    if (!form || !input) return;
    form.addEventListener('submit', (ev) => {
      ev.preventDefault();
      askAi(input.value);
    });
    $$('#aiChips .ai-chip').forEach((chip) => {
      chip.addEventListener('click', () => {
        input.value = chip.dataset.aiQ || chip.textContent || '';
        askAi(input.value);
      });
    });
  }

  function setupShare() {
    const url = shareUrl();
    const text = shareText();
    const links = shareLinks(url, text);
    $('#shareTelegram').href = links.telegram;
    $('#shareWhatsapp').href = links.whatsapp;
    $('#shareVk').href = links.vk;
    $('#copyLinkBtn').addEventListener('click', async () => {
      if (await copyText(url)) flashCopied($('#shareCopied'));
    });
    $('#shareHeroBtn').addEventListener('click', async () => {
      $('#eventShare').scrollIntoView({ behavior: 'smooth', block: 'start' });
      if (await copyText(url)) flashCopied($('#shareCopied'));
    });
  }

  function updateBuyButtonState() {
    const btn = $('#buySubmit');
    if (!btn) return;
    const types = activeTypes();
    let disabled = busy || !event || isSoldOutReal();
    if (types.length) {
      const t = selectedType();
      if (!t || typeSoldOut(t)) disabled = true;
    }
    btn.disabled = disabled;
  }

  function updateSummary() {
    if (!event) return;
    const base = basePrice();
    const hasPromo = Boolean(appliedPromo && appliedPromo.code);
    const discount = hasPromo ? Math.max(0, Math.min(base, Number(appliedPromo.discount) || 0)) : 0;
    const total = hasPromo ? Math.max(base - discount, 0) : base;
    $('#priceBase').textContent = fmtPrice(base);
    $('#priceTotal').textContent = fmtPrice(total);
    const discountRow = $('#discountRow');
    if (discount > 0) {
      discountRow.hidden = false;
      $('#priceDiscount').textContent = `−${fmtPrice(discount)}`;
      $('#discountLabel').textContent = hasPromo ? appliedPromo.code : '';
    } else {
      discountRow.hidden = true;
      $('#priceDiscount').textContent = '—';
      $('#discountLabel').textContent = '';
    }
    updateBuyButtonState();
  }

  function renderTicketTypes() {
    const box = $('#ticketTypes');
    if (!box) return;
    const types = activeTypes();
    const banner = $('#soldOutBanner');
    if (banner) banner.hidden = !isSoldOutReal();
    if (!types.length) {
      selectedTypeId = null;
      const price = Number(event.price) || 0;
      box.innerHTML = `<div class="ticket-type selected" style="cursor:default">
        <span class="type-info"><span class="type-name">Стандартный билет</span><span class="type-desc">Единая цена для этого события</span></span>
        <span class="type-meta"><span class="type-price">${esc(fmtPrice(price))}</span></span>
      </div>`;
      updateSummary();
      return;
    }
    if (!findType(selectedTypeId)) {
      const firstAvailable = types.find((t) => !typeSoldOut(t));
      selectedTypeId = (firstAvailable || types[0]).id;
    }
    box.innerHTML = types.map((t) => {
      const soldOut = typeSoldOut(t);
      const checked = String(t.id) === String(selectedTypeId);
      let remainingText = 'В наличии';
      let remClass = '';
      if (t.quantity !== null && t.quantity !== undefined) {
        const left = t.remaining !== null && t.remaining !== undefined
          ? Number(t.remaining)
          : Math.max((Number(t.quantity) || 0) - (Number(t.sold) || 0), 0);
        if (left <= 0) { remainingText = 'Мест нет'; remClass = ' zero'; }
        else { remainingText = `Осталось ${left} из ${t.quantity}`; if (left <= 5) remClass = ' low'; }
      } else if (t.remaining !== null && t.remaining !== undefined) {
        const left = Number(t.remaining);
        remainingText = left > 0 ? `Осталось ${left}` : 'Мест нет';
        if (left <= 0) remClass = ' zero';
      }
      return `<label class="ticket-type${checked ? ' selected' : ''}${soldOut ? ' disabled' : ''}">
        <input type="radio" name="ticketType" value="${esc(t.id)}" ${checked ? 'checked' : ''} ${soldOut ? 'disabled' : ''}>
        <span class="type-info">
          <span class="type-name">${esc(t.name)}</span>
          ${t.description ? `<span class="type-desc">${esc(t.description)}</span>` : ''}
        </span>
        <span class="type-meta">
          <span class="type-price">${esc(fmtPrice(t.price))}</span>
          <span class="type-remaining${remClass}">${esc(remainingText)}</span>
        </span>
      </label>`;
    }).join('');
    $$('input[name="ticketType"]', box).forEach((input) => {
      input.addEventListener('change', async () => {
        selectedTypeId = input.value;
        $$('.ticket-type', box).forEach((label) => {
          const radio = label.querySelector('input');
          label.classList.toggle('selected', Boolean(radio && radio.checked));
        });
        appliedPromo = null;
        const promoText = $('#promoInput').value.trim();
        if (promoText) await applyPromo(false);
        else { $('#promoMessage').textContent = ''; $('#promoMessage').className = 'promo-message'; }
        hideBuyError();
        updateSummary();
      });
    });
    updateSummary();
  }

  async function applyPromo(showEmptyError = true) {
    const input = $('#promoInput');
    const msg = $('#promoMessage');
    const code = input.value.trim();
    const seq = ++promoRequestSeq;
    if (!event) return;
    if (!code) {
      appliedPromo = null;
      if (showEmptyError) {
        msg.textContent = 'Введите промокод';
        msg.className = 'promo-message err';
      } else {
        msg.textContent = '';
        msg.className = 'promo-message';
      }
      updateSummary();
      return;
    }
    msg.textContent = 'Проверяем промокод…';
    msg.className = 'promo-message';
    try {
      const res = await api.validatePromo(event.id, code, activeTypes().length ? selectedTypeId : null);
      if (seq !== promoRequestSeq) return;
      if (res && res.valid) {
        appliedPromo = {
          code: res.code || code.toUpperCase(),
          discount: Number(res.discount) || 0,
          final_price: Number(res.final_price) || 0,
        };
        input.value = appliedPromo.code;
        msg.textContent = `Промокод ${appliedPromo.code} применён: скидка ${fmtPrice(appliedPromo.discount)}`;
        msg.className = 'promo-message ok';
      } else {
        appliedPromo = null;
        msg.textContent = (res && res.message) || 'Промокод не подошёл';
        msg.className = 'promo-message err';
      }
    } catch (err) {
      if (seq !== promoRequestSeq) return;
      appliedPromo = null;
      msg.textContent = err && err.message ? err.message : 'Не удалось проверить промокод';
      msg.className = 'promo-message err';
    }
    updateSummary();
  }

  function renderEvent() {
    const e = event;
    applyPalette(e.accent);
    const accent = parseColor(e.accent) ? String(e.accent).trim() : DEFAULT_ACCENT;
    $('#heroBg').style.setProperty(
      '--hero-image',
      e.image ? `url("${String(e.image).replace(/"/g, '\\"')}")` : `linear-gradient(135deg, ${accent}33, #070707 62%)`
    );
    $('#heroTitle').textContent = e.title;
    $('#heroDate').textContent = e.date_label || '';
    $('#heroPlace').textContent = e.place || '';
    updateHeroBadges();
    setupCountdown();
    document.title = `${e.title} — Date Party`;

    const descParts = [e.date_label, e.place].filter(Boolean).join(' · ');
    const metaDesc = [descParts, e.description || ''].filter(Boolean).join(' — ').slice(0, 220);
    setMeta('name', 'description', metaDesc);
    setMeta('property', 'og:title', `${e.title} — Date Party`);
    setMeta('property', 'og:description', metaDesc);
    setMeta('property', 'og:url', shareUrl());
    if (e.image) {
      let img = e.image;
      if (!/^https?:\/\//i.test(img)) {
        try { img = new URL(img, location.href).href; } catch { /* оставляем как есть */ }
      }
      setMeta('property', 'og:image', img);
      setMeta('name', 'twitter:image', img);
    }

    $('#eventDescription').textContent = e.description || 'Описание события скоро появится.';
    $('#detailDate').textContent = e.date_label || e.date || '—';
    $('#detailPlace').textContent = e.place || '—';
    $('#detailAddress').textContent = e.address || '—';
    const map = $('#eventMapLink');
    map.href = mapLink(e);
    setupShare();
    renderTicketTypes();
  }

  async function refreshEvent() {
    if (!eventId) return;
    const fresh = await api.getEvent(eventId);
    event = fresh;
    applyPalette(fresh.accent);
    updateHeroBadges();
    renderTicketTypes();
  }

  function buildResultShare(url, text) {
    const links = shareLinks(url, text);
    return `<div class="share-buttons">
      <a class="share-btn share-tg" href="${esc(links.telegram)}" target="_blank" rel="noopener">Telegram</a>
      <a class="share-btn share-wa" href="${esc(links.whatsapp)}" target="_blank" rel="noopener">WhatsApp</a>
      <a class="share-btn share-vk" href="${esc(links.vk)}" target="_blank" rel="noopener">VK</a>
      <button type="button" class="share-btn share-copy-btn" data-copy-share>Скопировать ссылку</button>
    </div>
    <p class="share-copied" data-copy-ok hidden>Ссылка скопирована ✓</p>`;
  }

  function showTicketResult(ticket) {
    const form = $('#buyForm');
    const typesBox = $('#ticketTypes');
    const result = $('#ticketResult');
    const banner = $('#soldOutBanner');
    if (form) form.hidden = true;
    if (typesBox) typesBox.hidden = true;
    if (banner) banner.hidden = true;
    const url = shareUrl();
    const text = shareText();
    const codeLabel = ticket.status === 'checked_in' ? 'Вход выполнен' : (ticket.status === 'cancelled' ? 'Отменён' : 'Действителен');
    const participants = (ticket.participants || []).join(', ') || '—';
    const discountHtml = Number(ticket.discount) > 0
      ? ` <i style="opacity:.7;font-style:normal">(скидка ${esc(fmtPrice(ticket.discount))}${ticket.promo_code ? `, ${esc(ticket.promo_code)}` : ''})</i>`
      : '';
    result.innerHTML = `
      <p class="result-kicker">Билет оформлен ✓</p>
      <h3 class="result-title">${esc(event.title)}</h3>
      <p class="result-sub">${esc([event.date_label, event.place].filter(Boolean).join(' · '))}</p>
      ${ticket.qr_data_url ? `<div class="result-qr"><img src="${esc(ticket.qr_data_url)}" alt="QR-код билета ${esc(ticket.code)}"></div>` : ''}
      <p class="result-code">${esc(ticket.code)}</p>
      <div class="result-info">
        <div><span>Email</span><b>${esc(ticket.email)}</b></div>
        <div><span>Статус</span><b>${esc(codeLabel)}</b></div>
        ${ticket.ticket_type_name ? `<div><span>Тип билета</span><b>${esc(ticket.ticket_type_name)}</b></div>` : ''}
        <div><span>Участники</span><b>${esc(participants)}</b></div>
        <div><span>Цена</span><b>${esc(fmtPrice(ticket.price))}${discountHtml}</b></div>
      </div>
      <div class="result-actions">
        <a class="event-cta" href="${esc(api.calendarUrl(ticket.qr_payload))}" target="_blank" rel="noopener">Добавить в календарь (.ics) <b>↓</b></a>
        <a class="result-link" href="my.html?email=${encodeURIComponent(ticket.email)}">Все мои билеты</a>
        <button type="button" class="result-link tg-link" id="tgLinkBtn">Получить билет в Telegram</button>
        <div id="tgPanel" class="tg-panel" hidden></div>
        <button type="button" class="result-link" id="buyMoreBtn">Купить ещё билет</button>
      </div>
      <div class="result-share">
        <p class="eyebrow">INVITE A FRIEND</p>
        <p class="result-share-title">Пригласить друга на «${esc(event.title)}»</p>
        ${buildResultShare(url, text)}
      </div>`;
    result.hidden = false;
    $('#tgLinkBtn').addEventListener('click', async () => {
      const panel = $('#tgPanel');
      panel.hidden = false;
      const token = localStorage.getItem('dp_my_token') || '';
      if (!token) {
        panel.innerHTML = 'Сначала подтвердите email в <a href="my.html?email=' +
          encodeURIComponent(ticket.email) + '">«Моих билетах»</a> — после этого можно привязать Telegram.';
        return;
      }
      panel.textContent = 'Создаём ссылку для Telegram…';
      try {
        const res = await api.telegramLinkCode(ticket.email, token);
        if (res.deep_link) {
          panel.innerHTML = `${esc(res.instructions)}<br><a href="${esc(res.deep_link)}" target="_blank" rel="noopener">Открыть Telegram и получить билет ↗</a>`;
        } else {
          panel.textContent = res.instructions || 'Telegram-бот не настроен.';
        }
      } catch (err) {
        panel.textContent = err && err.message ? err.message : 'Не удалось создать ссылку для Telegram';
      }
    });
    $('#buyMoreBtn').addEventListener('click', async () => {
      result.hidden = true;
      result.innerHTML = '';
      if (form) {
        form.hidden = false;
        form.reset();
      }
      appliedPromo = null;
      promoRequestSeq += 1;
      $('#promoMessage').textContent = '';
      $('#promoMessage').className = 'promo-message';
      hideBuyError();
      idempotencyKey = newIdempotencyKey();
      if (typesBox) typesBox.hidden = false;
      try { await refreshEvent(); } catch { renderTicketTypes(); }
      $('#tickets').scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    const copyBtn = result.querySelector('[data-copy-share]');
    if (copyBtn) {
      copyBtn.addEventListener('click', async () => {
        if (await copyText(url)) flashCopied(result.querySelector('[data-copy-ok]'));
      });
    }
  }

  async function handleSubmit(ev) {
    ev.preventDefault();
    if (busy || !event) return;
    hideBuyError();
    if (isSoldOutReal()) { showBuyError('Места на это событие закончились'); return; }
    const types = activeTypes();
    if (types.length) {
      const t = selectedType();
      if (!t) { showBuyError('Выберите тип билета'); return; }
      if (typeSoldOut(t)) { showBuyError('Билеты этого типа закончились — выберите другой'); return; }
    }
    const emailInput = $('#buyEmail');
    const email = emailInput.value.trim();
    if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      showBuyError('Укажите корректный email — на него придёт билет');
      emailInput.focus();
      return;
    }
    const promoText = $('#promoInput').value.trim();
    if (promoText && (!appliedPromo || appliedPromo.code !== promoText.toUpperCase())) {
      await applyPromo(true);
      if (!appliedPromo) {
        showBuyError('Промокод не применён — исправьте код или очистите поле');
        return;
      }
    } else if (!promoText && appliedPromo) {
      appliedPromo = null;
      updateSummary();
    }
    const participants = $('#buyParticipants').value.split(',').map((s) => s.trim()).filter(Boolean);
    const payload = { event_id: event.id, email, participants };
    if (types.length && selectedTypeId) payload.ticket_type_id = selectedTypeId;
    if (appliedPromo && appliedPromo.code) payload.promo_code = appliedPromo.code;

    const submitBtn = $('#buySubmit');
    const defaultLabel = 'Купить билет';
    busy = true;
    updateBuyButtonState();
    submitBtn.textContent = 'Оформляем…';
    try {
      const ticket = await api.createTicket(payload, { idempotencyKey });
      idempotencyKey = newIdempotencyKey();
      showTicketResult(ticket);
    } catch (err) {
      showBuyError(err && err.message ? err.message : 'Не удалось купить билет');
      if (err && (err.status === 409 || err.status === 400)) {
        try { await refreshEvent(); } catch { /* оставляем текущие данные */ }
      }
    } finally {
      busy = false;
      submitBtn.textContent = defaultLabel;
      updateBuyButtonState();
    }
  }

  function showFatal(message) {
    const content = $('.event-hero-content');
    if (content) content.innerHTML = `<div class="event-error">${message}</div>`;
    const tickets = $('#tickets');
    if (tickets) tickets.hidden = true;
    const share = $('#eventShare');
    if (share) share.hidden = true;
    const concierge = $('#aiConcierge');
    if (concierge) concierge.hidden = true;
    if (countdownTimer) {
      clearInterval(countdownTimer);
      countdownTimer = null;
    }
    applyPalette(null);
    if ($('#heroBg')) $('#heroBg').style.removeProperty('--hero-image');
  }

  async function init() {
    applyPalette(null);
    if (!eventId) {
      showFatal('Событие не выбрано. <a href="index.html">Вернуться к списку событий ↗</a>');
      return;
    }
    $('#promoApplyBtn').addEventListener('click', () => applyPromo(true));
    $('#promoInput').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); applyPromo(true); }
    });
    $('#buyForm').addEventListener('submit', handleSubmit);
    setupAiConcierge();
    try {
      event = await api.getEvent(eventId);
    } catch (err) {
      const message = err && err.status === 404
        ? 'Событие не найдено или снято с публикации.'
        : `Не удалось загрузить событие. Проверьте, что backend запущен (${esc(api.getBase())}).`;
      showFatal(`${esc(message)} <a href="index.html">К списку событий ↗</a>`);
      return;
    }
    renderEvent();
  }

  init();
})();
