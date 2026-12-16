const DPApi = (() => {
  const defaultBase = () => {
    const loc = window.location;
    if (loc.protocol === 'file:') return 'http://localhost:8000';
    // Live Server / Vite и т.п. раздают только статику — API отдельно на :8000.
    const devPorts = ['5500', '5501', '5502', '5173', '4173', '3000'];
    if (devPorts.includes(loc.port) && ['localhost', '127.0.0.1'].includes(loc.hostname)) {
      return 'http://localhost:8000';
    }
    // За Nginx (docker compose) фронтенд и API на одном origin — запросы идут через прокси.
    return loc.origin;
  };

  const getBase = () => {
    const raw = window.DP_API_BASE || localStorage.getItem('dp_api_base') || defaultBase();
    return String(raw).replace(/\/+$/, '');
  };

  const getToken = () => localStorage.getItem('dp_admin_token') || '';
  const setToken = (token) => localStorage.setItem('dp_admin_token', token);
  const clearToken = () => localStorage.removeItem('dp_admin_token');

  async function request(path, options = {}) {
    const { method = 'GET', body, token, multipart = false, headers: customHeaders } = options;
    const headers = {};
    if (!multipart) headers['Content-Type'] = 'application/json';
    const authToken = token !== undefined ? token : null;
    if (authToken) headers['Authorization'] = `Bearer ${authToken}`;
    if (customHeaders && typeof customHeaders === 'object') {
      Object.entries(customHeaders).forEach(([k, v]) => { if (v !== undefined && v !== null) headers[k] = v; });
    }

    const res = await fetch(getBase() + path, {
      method,
      headers,
      body: body === undefined ? undefined : (multipart ? body : JSON.stringify(body)),
    });

    if (res.status === 204) return null;

    let data = null;
    const text = await res.text();
    if (text) {
      try { data = JSON.parse(text); } catch { data = text; }
    }

    if (!res.ok) {
      const detail = data && typeof data === 'object' && data.detail
        ? (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail))
        : (typeof data === 'string' && data ? data : `Request failed (${res.status})`);
      const err = new Error(detail);
      err.status = res.status;
      err.data = data;
      throw err;
    }

    return data;
  }

  const normalizeEvent = (e) => {
    if (!e || typeof e !== 'object') return e;
    return {
      ...e,
      dateLabel: e.dateLabel ?? e.date_label ?? '',
      date_label: e.date_label ?? e.dateLabel ?? '',
      image: e.image ?? e.image_url ?? '',
      place: e.place ?? '',
      address: e.address ?? '',
      latitude: e.latitude ?? null,
      longitude: e.longitude ?? null,
      accent: e.accent ?? '',
      description: e.description ?? '',
      published: e.published !== false,
      price: Number(e.price) || 0,
      capacity: e.capacity ?? null,
      sold: Number(e.sold) || 0,
      remaining: e.remaining ?? null,
      ticket_types: Array.isArray(e.ticket_types) ? e.ticket_types : [],
      media: Array.isArray(e.media) ? e.media : [],
    };
  };

  const normalizeRecap = (r) => {
    if (!r || typeof r !== 'object') return r;
    return {
      ...r,
      image: r.image ?? r.image_url ?? '',
      title: r.title ?? '',
      date: r.date ?? '',
      media: Array.isArray(r.media) ? r.media : [],
      video_url: r.video_url ?? (Array.isArray(r.media) ? (r.media.find(m => m.kind === 'video') || {}).url : '') ?? '',
    };
  };

  const normalizePartner = (p) => {
    if (!p || typeof p !== 'object') return p;
    return {
      ...p,
      name: p.name ?? '',
      url: p.url ?? '',
      logo_url: p.logo_url ?? p.logoUrl ?? '',
    };
  };

  const normalizeContact = (c) => {
    if (!c || typeof c !== 'object') return c;
    return {
      ...c,
      type: c.type ?? '',
      value: c.value ?? '',
      url: c.url ?? '',
    };
  };

  const normalizeSettings = (s) => {
    if (!s || typeof s !== 'object') return s;
    return {
      bg: s.bg || '#080808',
      text: s.text || '#f4f4f1',
      accent: s.accent || '',
      updated_at: s.updated_at,
    };
  };

  const toEventPayload = (payload) => {
    const out = { ...payload };
    if (out.dateLabel !== undefined && out.date_label === undefined) {
      out.date_label = out.dateLabel;
    }
    delete out.dateLabel;
    // Empty text inputs must become null for typed API fields (datetime, hex color).
    ['date', 'accent', 'address', 'place', 'image', 'description', 'latitude', 'longitude'].forEach((key) => {
      if (out[key] === '') out[key] = null;
    });
    // price: пустое значение не отправляем (остаётся текущая цена), иначе приводим к числу
    if (out.price === '' || out.price === null || out.price === undefined) {
      delete out.price;
    } else if (!Number.isNaN(Number(out.price))) {
      out.price = Number(out.price);
    }
    // capacity: пусто = без лимита мест (null), иначе число
    if (out.capacity === '' || out.capacity === undefined) {
      out.capacity = null;
    } else if (out.capacity !== null && !Number.isNaN(Number(out.capacity))) {
      out.capacity = Number(out.capacity);
    }
    return out;
  };

  const toPromoPayload = (payload) => {
    const out = { ...payload };
    if (out.code !== undefined) out.code = String(out.code).trim().toUpperCase();
    ['value', 'max_uses'].forEach((key) => {
      if (out[key] === '' || out[key] === null || out[key] === undefined) out[key] = null;
      else if (!Number.isNaN(Number(out[key]))) out[key] = Number(out[key]);
    });
    if (out.valid_until === '') out.valid_until = null;
    return out;
  };

  const toTicketTypePayload = (payload) => {
    const out = { ...payload };
    if (out.price === '' || out.price === null || out.price === undefined) out.price = 0;
    else if (!Number.isNaN(Number(out.price))) out.price = Number(out.price);
    if (out.quantity === '' || out.quantity === undefined) out.quantity = null;
    else if (out.quantity !== null && !Number.isNaN(Number(out.quantity))) out.quantity = Number(out.quantity);
    if (out.sort_order === '' || out.sort_order === undefined) delete out.sort_order;
    else if (!Number.isNaN(Number(out.sort_order))) out.sort_order = Number(out.sort_order);
    return out;
  };

  return {
    getBase,
    getToken,
    setToken,
    clearToken,
    request,
    normalizeEvent,
    normalizeRecap,
    normalizePartner,
    normalizeContact,
    normalizeSettings,

    // Public
    getEvents: async () => {
      const data = await request('/api/events');
      return Array.isArray(data) ? data.map(normalizeEvent) : [];
    },
    getEvent: async (id) => normalizeEvent(await request(`/api/events/${encodeURIComponent(id)}`)),
    createTicket: async (payload, options = {}) => request('/api/tickets', {
      method: 'POST',
      body: payload,
      headers: options.idempotencyKey ? { 'Idempotency-Key': options.idempotencyKey } : undefined,
    }),
    // Public: только подписанный QR-токен (короткий код не принимается).
    verifyTicket: (code) => request(`/api/tickets/verify?code=${encodeURIComponent(code)}`),
    // Staff: подписанный QR или короткий код из билета/письма.
    verifyTicketAdmin: (code, token = getToken()) => request(`/api/admin/tickets/verify?code=${encodeURIComponent(code)}`, { token }),
    validatePromo: (eventId, code, ticketTypeId) => request('/api/promo-codes/validate', {
      method: 'POST',
      body: { event_id: eventId, code, ticket_type_id: ticketTypeId || null },
    }),
    calendarUrl: (code) => `${getBase()}/api/tickets/${encodeURIComponent(code)}/calendar.ics`,
    telegramLinkCode: (email, token) => request('/api/telegram/link-code', {
      method: 'POST',
      body: { email },
      token,
    }),
    askConcierge: (eventId, question) => request('/api/ai/concierge', {
      method: 'POST',
      body: { event_id: eventId, question },
    }),

    // «Мои билеты» (magic-link по email)
    requestMyCode: (email) => request('/api/my/request-code', { method: 'POST', body: { email } }),
    verifyMyCode: (email, code) => request('/api/my/verify-code', { method: 'POST', body: { email, code } }),
    getMyTickets: (token) => request('/api/my/tickets', { token }),
    getRecaps: async () => {
      const data = await request('/api/recaps');
      return Array.isArray(data) ? data.map(normalizeRecap) : [];
    },
    getPartners: async () => {
      const data = await request('/api/partners');
      return Array.isArray(data) ? data.map(normalizePartner) : [];
    },
    getContacts: async () => {
      const data = await request('/api/contacts');
      return Array.isArray(data) ? data.map(normalizeContact) : [];
    },
    getSettings: async () => normalizeSettings(await request('/api/settings')),

    // Auth
    login: async (email, password) => request('/api/auth/login', { method: 'POST', body: { email, password } }),
    me: () => request('/api/auth/me', { token: getToken() }),
    trackEventView: (id) => {
      try {
        return fetch(`${getBase()}/api/events/${encodeURIComponent(id)}/view`, { method: 'POST', keepalive: true }).catch(() => null);
      } catch { return Promise.resolve(null); }
    },

    // Admin
    getAdminEvents: async (token = getToken()) => {
      const data = await request('/api/admin/events', { token });
      return Array.isArray(data) ? data.map(normalizeEvent) : [];
    },
    createEvent: async (payload, token = getToken()) => normalizeEvent(await request('/api/admin/events', { method: 'POST', body: toEventPayload(payload), token })),
    updateEvent: async (id, payload, token = getToken()) => normalizeEvent(await request(`/api/admin/events/${encodeURIComponent(id)}`, { method: 'PUT', body: toEventPayload(payload), token })),
    deleteEvent: async (id, token = getToken()) => request(`/api/admin/events/${encodeURIComponent(id)}`, { method: 'DELETE', token }),

    uploadMedia: async (formData, token = getToken()) => request('/api/admin/media', { method: 'POST', body: formData, token, multipart: true }),

    createPartner: async (payload, token = getToken()) => normalizePartner(await request('/api/admin/partners', { method: 'POST', body: payload, token })),
    updatePartner: async (id, payload, token = getToken()) => normalizePartner(await request(`/api/admin/partners/${encodeURIComponent(id)}`, { method: 'PUT', body: payload, token })),
    deletePartner: async (id, token = getToken()) => request(`/api/admin/partners/${encodeURIComponent(id)}`, { method: 'DELETE', token }),

    createContact: async (payload, token = getToken()) => normalizeContact(await request('/api/admin/contacts', { method: 'POST', body: payload, token })),
    updateContact: async (id, payload, token = getToken()) => normalizeContact(await request(`/api/admin/contacts/${encodeURIComponent(id)}`, { method: 'PUT', body: payload, token })),
    deleteContact: async (id, token = getToken()) => request(`/api/admin/contacts/${encodeURIComponent(id)}`, { method: 'DELETE', token }),

    createRecap: async (payload, token = getToken()) => normalizeRecap(await request('/api/admin/recaps', { method: 'POST', body: payload, token })),
    updateRecap: async (id, payload, token = getToken()) => normalizeRecap(await request(`/api/admin/recaps/${encodeURIComponent(id)}`, { method: 'PUT', body: payload, token })),
    deleteRecap: async (id, token = getToken()) => request(`/api/admin/recaps/${encodeURIComponent(id)}`, { method: 'DELETE', token }),

    getAdminTickets: async (params = {}, token = getToken()) => {
      const qs = new URLSearchParams();
      Object.entries(params || {}).forEach(([k, v]) => { if (v) qs.set(k, v); });
      const suffix = qs.toString() ? `?${qs.toString()}` : '';
      const data = await request(`/api/admin/tickets${suffix}`, { token });
      return Array.isArray(data) ? data : [];
    },
    checkInTicket: (code, token = getToken()) => request(`/api/admin/tickets/${encodeURIComponent(code)}/check-in`, { method: 'POST', token }),
    cancelTicket: (code, token = getToken()) => request(`/api/admin/tickets/${encodeURIComponent(code)}/cancel`, { method: 'POST', token }),
    reinstateTicket: (code, token = getToken()) => request(`/api/admin/tickets/${encodeURIComponent(code)}/reinstate`, { method: 'POST', token }),

    getAdminSettings: async (token = getToken()) => normalizeSettings(await request('/api/admin/settings', { token })),
    updateSettings: async (payload, token = getToken()) => normalizeSettings(await request('/api/admin/settings', { method: 'PUT', body: payload, token })),

    // Dashboard (owner / manager)
    getDashboard: (token = getToken()) => request('/api/admin/dashboard', { token }),
    exportGuestsCsv: async (params = {}, token = getToken()) => {
      const qs = new URLSearchParams();
      Object.entries(params || {}).forEach(([k, v]) => { if (v) qs.set(k, v); });
      const suffix = qs.toString() ? `?${qs.toString()}` : '';
      const res = await fetch(`${getBase()}/api/admin/dashboard/export.csv${suffix}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) {
        const err = new Error(`Не удалось экспортировать CSV (${res.status})`);
        err.status = res.status;
        throw err;
      }
      return res.blob();
    },

    // Ticket types & promo codes (owner / manager)
    createTicketType: (payload, token = getToken()) => request('/api/admin/ticket-types', { method: 'POST', body: toTicketTypePayload(payload), token }),
    updateTicketType: (id, payload, token = getToken()) => request(`/api/admin/ticket-types/${encodeURIComponent(id)}`, { method: 'PUT', body: toTicketTypePayload(payload), token }),
    deleteTicketType: (id, token = getToken()) => request(`/api/admin/ticket-types/${encodeURIComponent(id)}`, { method: 'DELETE', token }),
    getPromoCodes: async (eventId, token = getToken()) => {
      const suffix = eventId ? `?event_id=${encodeURIComponent(eventId)}` : '';
      const data = await request(`/api/admin/promo-codes${suffix}`, { token });
      return Array.isArray(data) ? data : [];
    },
    createPromoCode: (payload, token = getToken()) => request('/api/admin/promo-codes', { method: 'POST', body: toPromoPayload(payload), token }),
    updatePromoCode: (id, payload, token = getToken()) => request(`/api/admin/promo-codes/${encodeURIComponent(id)}`, { method: 'PUT', body: toPromoPayload(payload), token }),
    deletePromoCode: (id, token = getToken()) => request(`/api/admin/promo-codes/${encodeURIComponent(id)}`, { method: 'DELETE', token }),

    // Administrators (owner only)
    getAdmins: async (token = getToken()) => {
      const data = await request('/api/admin/admins', { token });
      return Array.isArray(data) ? data : [];
    },
    createAdmin: (payload, token = getToken()) => request('/api/admin/admins', { method: 'POST', body: payload, token }),
    updateAdmin: (id, payload, token = getToken()) => request(`/api/admin/admins/${encodeURIComponent(id)}`, { method: 'PUT', body: payload, token }),
    deleteAdmin: (id, token = getToken()) => request(`/api/admin/admins/${encodeURIComponent(id)}`, { method: 'DELETE', token }),
  };
})();

window.DPApi = DPApi;
window.DP_API = DPApi;
