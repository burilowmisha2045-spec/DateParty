(() => {
 const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
 const api = window.DPApi;
 let data={events:[],tickets:[],recaps:[],partners:[],contacts:[],settings:{bg:"#080808",text:"#f4f4f1"},dashboard:null,admins:[],me:null,promoCodes:[]};
 let page="dashboard";
 let loading=false;
 let ticketFilter={event_id:'',status:'',q:''};
 let dashFilter={event_id:'',status:'',q:''};
 let offersEventId='';
 const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
 const toast=msg=>{const el=$("#toast");if(!el)return;el.textContent=msg;el.classList.add("show");setTimeout(()=>el.classList.remove("show"),2200)};
 const titleMap={dashboard:'Dashboard',events:'Мероприятия',tickets:'Билеты',offers:'Тарифы и промокоды',recaps:'Recaps',partners:'Партнёры',contacts:'Контакты',settings:'Оформление',admins:'Пользователи'};
 const isOwner=()=>['owner','admin'].includes(String(data.me&&data.me.role||''));
 const OWNER_PAGES=['partners','contacts','settings','admins'];
 const ROLE_LABEL={owner:'owner',admin:'owner (legacy)',manager:'manager'};
 const TICKET_STATUS_LABEL={prepared:'Не выдан',issued:'Выдан',checked_in:'Вошёл',cancelled:'Отменён'};
 const fmtMoney=v=>Number(v||0).toLocaleString('ru-RU')+' ₽';
 const fmtDate=v=>v?new Date(v).toLocaleString('ru-RU',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'}):'—';
 const ticketBadge=st=>st==='checked_in'?'<span class="badge ok">Вошёл</span>':st==='cancelled'?'<span class="badge bad">Отменён</span>':st==='prepared'?'<span class="badge warn">Не выдан</span>':'<span class="badge">Выдан</span>';
 function applyRole(){
  const owner=isOwner();
  document.body.dataset.role=String(data.me&&data.me.role||'');
  $$('.owner-only').forEach(el=>{el.style.display=owner?'':'none';});
  const nameEl=$('#sideName'),roleEl=$('#sideRole');
  if(nameEl&&data.me)nameEl.textContent=data.me.email||'Admin';
  if(roleEl&&data.me)roleEl.textContent=ROLE_LABEL[data.me.role]||data.me.role||'';
  if(!owner&&OWNER_PAGES.includes(page)){page='dashboard';$$('.nav-item').forEach(b=>b.classList.toggle('active',b.dataset.page===page));const pt=$('#pageTitle');if(pt)pt.textContent=titleMap[page];}
 }
 const DEFAULT_SETTINGS={bg:"#080808",text:"#f4f4f1"},DEFAULT_ACCENT="#c6f36b";
 const settings=()=>({bg:data.settings?.bg||DEFAULT_SETTINGS.bg,text:data.settings?.text||DEFAULT_SETTINGS.text});
 const imageHint='Для фото можно: открыть фото на <a class="inline-link" href="https://unsplash.com/" target="_blank" rel="noopener">Unsplash</a> (в бесплатной коллекции можно брать фото без проблем), нажать правой кнопкой по картинке -> «Копировать адрес изображения» и вставить прямую ссылку, начинающуюся с <code>https://...</code>. Ссылка должна вести на файл (.jpg, .png, .webp), а не на страницу сайта.';

 function showLogin(message=""){
  const login=$("#adminLogin"), layout=$("#adminLayout");
  if(layout) layout.style.display="none";
  if(login) login.style.display="flex";
  const err=$("#loginError");
  if(err){ err.style.display=message?"block":"none"; err.textContent=message; }
 }
 function showAdmin(){
  const login=$("#adminLogin"), layout=$("#adminLayout");
  if(login) login.style.display="none";
  if(layout) layout.style.display="";
 }

 function handleAuthError(err){
  if(err && err.status===401){
   api.clearToken();
   showLogin();
   return true;
  }
  return false;
 }

 async function loadAll(){
  loading=true;
  try{
   // Сначала узнаём роль: manager не имеет доступа к настройкам и админам (403).
   const me=await api.me();
   const owner=['owner','admin'].includes(String(me&&me.role||''));
   const [events,tickets,recaps,partners,contacts,settingsData,dashboard,admins,promoCodes]=await Promise.all([
    api.getAdminEvents(),
    api.getAdminTickets().catch(()=>[]),
    api.getRecaps(),
    api.getPartners(),
    api.getContacts(),
    owner?api.getAdminSettings():Promise.resolve(null),
    api.getDashboard().catch(()=>null),
    owner?api.getAdmins().catch(()=>[]):Promise.resolve([]),
    api.getPromoCodes(null).catch(()=>[]),
   ]);
   const recapsFixed=recaps.map(r=>({...r,video_url:r.video_url||(Array.isArray(r.media)?(r.media.find(m=>m.kind==='video')||{}).url:'')||''}));
   data={events,tickets,recaps:recapsFixed,partners,contacts,settings:settingsData||DEFAULT_SETTINGS,dashboard,admins,me,promoCodes};
   applyRole();
  }catch(err){
   console.error(err);
   if(handleAuthError(err)) return;
   toast(err.message||'Не удалось загрузить данные. Проверьте, что backend запущен.');
  }finally{
   loading=false;
  }
 }

 function updatePreview(){
  const form=$("#settingsForm"),preview=$("#themePreview");if(!form||!preview)return;
  const fd=new FormData(form);
  preview.style.setProperty("--preview-bg",fd.get("bg")||DEFAULT_SETTINGS.bg);
  preview.style.setProperty("--preview-text",fd.get("text")||DEFAULT_SETTINGS.text);
 }
 function updateAccentPreview(){
  const form=$("#itemForm"),preview=$("#accentPreview");if(!form||!preview)return;
  const accent=new FormData(form).get("accent")||DEFAULT_ACCENT;
  preview.style.setProperty("--preview-accent",accent);
  const value=$("#accentValue");if(value)value.textContent=accent.toUpperCase();
 }
 async function navigate(p){if(OWNER_PAGES.includes(p)&&!isOwner()){toast('Недостаточно прав: раздел доступен только owner');p='dashboard';}page=p;$$(".nav-item").forEach(b=>b.classList.toggle("active",b.dataset.page===p));$("#pageTitle").textContent=titleMap[p]||p; render()}

 $("#adminNav").addEventListener("click",e=>{const b=e.target.closest("[data-page]");if(b)navigate(b.dataset.page)});

 function dashGuestRows(){
  return (data.tickets||[]).filter(t=>{
   if(dashFilter.event_id&&String(t.event_id)!==String(dashFilter.event_id))return false;
   if(dashFilter.status&&t.status!==dashFilter.status)return false;
   if(dashFilter.q){const q=dashFilter.q.toLowerCase();const hay=[t.email,t.code,(t.participants||[]).join(' ')].join(' ').toLowerCase();if(!hay.includes(q))return false;}
   return true;
  });
 }
 function dashboardHtml(){
  const t=(data.dashboard&&data.dashboard.totals)||{};
  const evStats=(data.dashboard&&data.dashboard.events)||[];
  const rows=dashGuestRows();
  const statCards=`<div class="stats-grid dash-grid"><div class="stat-card"><span>Выручка</span><strong>${fmtMoney(t.revenue)}</strong><small>По проданным билетам</small></div><div class="stat-card"><span>Продано билетов</span><strong>${t.sold??0}</strong><small>Отменено: ${t.cancelled??0}</small></div><div class="stat-card"><span>Гостей</span><strong>${t.guests??0}</strong><small>Участников в билетах</small></div><div class="stat-card"><span>Конверсия</span><strong>${Number(t.conversion||0).toFixed(1)}%</strong><small>Билеты / просмотры (${t.views??0})</small></div><div class="stat-card"><span>Посещаемость</span><strong>${Number(t.attendance||0).toFixed(1)}%</strong><small>Вошло: ${t.checked_in??0}</small></div></div>`;
  const sales=`<section class="panel"><div class="panel-head"><h3>Продажи по мероприятиям</h3><span class="muted">${evStats.length} событий</span></div><div class="table-wrap"><table><thead><tr><th>Мероприятие</th><th>Цена</th><th>Просмотры</th><th>Продано</th><th>Вошло</th><th>Гости</th><th>Выручка</th><th>Конверсия</th><th>Посещаемость</th></tr></thead><tbody>${evStats.map(s=>`<tr><td><strong>${esc(s.title)}</strong><br><span class="muted">${esc(s.date_label||'')}</span></td><td class="dash-num">${fmtMoney(s.price)}</td><td class="dash-num">${s.views}</td><td class="dash-num">${s.sold}</td><td class="dash-num">${s.checked_in}</td><td class="dash-num">${s.guests}</td><td class="dash-num"><strong>${fmtMoney(s.revenue)}</strong></td><td class="dash-num">${Number(s.conversion||0).toFixed(1)}%</td><td class="dash-num">${Number(s.attendance||0).toFixed(1)}%</td></tr>`).join('')||'<tr><td colspan="9" class="muted">Пока нет мероприятий</td></tr>'}</tbody></table></div></section>`;
  const guests=`<section class="panel" style="margin-top:14px"><div class="panel-head"><h3>Список гостей</h3><div class="dash-toolbar"><input id="dashQ" value="${esc(dashFilter.q)}" placeholder="Email / код / участник"><select id="dashEvent"><option value="">Все мероприятия</option>${data.events.map(e=>`<option value="${esc(e.id)}" ${String(dashFilter.event_id)===String(e.id)?'selected':''}>${esc(e.title)}</option>`).join('')}</select><select id="dashStatus"><option value="">Все статусы</option>${Object.entries(TICKET_STATUS_LABEL).map(([k,v])=>`<option value="${k}" ${dashFilter.status===k?'selected':''}>${v}</option>`).join('')}</select><button class="secondary-btn" type="button" id="exportCsvBtn">Экспорт CSV ↓</button></div></div><div class="table-wrap"><table><thead><tr><th>Код</th><th>Событие</th><th>Email</th><th>Участники</th><th>Статус</th><th>Цена</th><th>Куплен</th><th>Вход</th></tr></thead><tbody>${rows.map(r=>`<tr><td><strong>${esc(r.code)}</strong></td><td>${esc(r.event_title||'')}</td><td>${esc(r.email)}</td><td>${esc((r.participants||[]).join(', ')||'—')}</td><td>${ticketBadge(r.status)}</td><td class="dash-num">${fmtMoney(r.price)}</td><td>${esc(fmtDate(r.created_at))}</td><td>${esc(fmtDate(r.checked_in_at))}</td></tr>`).join('')||'<tr><td colspan="8" class="muted">Гостей пока нет</td></tr>'}</tbody></table></div></section>`;
  return statCards+sales+guests;
 }
 function adminsHtml(){
  const meId=String(data.me&&data.me.id||'');
  const rows=(data.admins||[]).map(a=>{const self=String(a.id)===meId;return `<tr><td><strong>${esc(a.email)}</strong>${self?' <span class="muted">— это вы</span>':''}</td><td><span class="badge ${a.role==='manager'?'warn':''}">${esc(ROLE_LABEL[a.role]||a.role)}</span></td><td>${a.is_active?'<span class="badge ok">Активен</span>':'<span class="badge bad">Отключён</span>'}</td><td>${esc(fmtDate(a.created_at))}</td><td><div class="dash-actions">${self?'<span class="muted">—</span>':`<button class="icon-btn" data-admin-role="${esc(a.id)}">${a.role==='manager'?'Сделать owner':'Сделать manager'}</button><button class="icon-btn" data-admin-active="${esc(a.id)}">${a.is_active?'Отключить':'Включить'}</button><button class="icon-btn" data-admin-delete="${esc(a.id)}">✕</button>`}</div></td></tr>`;}).join('')||'<tr><td colspan="5" class="muted">Нет пользователей</td></tr>';
  return `<div class="section-toolbar"><span class="muted">${data.admins.length} пользователей</span><button class="primary-btn" data-action="new-admin">+ Добавить пользователя</button></div><div class="panel" style="margin-bottom:14px"><table><thead><tr><th>Email</th><th>Роль</th><th>Статус</th><th>Создан</th><th>Действия</th></tr></thead><tbody>${rows}</tbody></table></div><section class="form-panel" id="adminCreatePanel" style="display:none"><h3>Новый пользователь</h3><p class="muted">owner — полный доступ (события, билеты, медиа, настройки, пользователи). manager — события, билеты, медиа и дашборд, без настроек и управления пользователями.</p><form id="adminCreateForm" class="form-grid"><div class="field"><label>Email</label><input type="email" name="email" required placeholder="manager@dateparty.local"></div><div class="field"><label>Пароль (от 6 символов)</label><input type="text" name="password" minlength="6" required placeholder="secret1"></div><div class="field"><label>Роль</label><select name="role"><option value="manager">manager</option><option value="owner">owner</option></select></div><div class="field full"><div class="form-actions"><button class="primary-btn">Создать</button><button type="button" class="secondary-btn" data-cancel>Отмена</button></div></div></form></section>`;
 }
 function offerEvent(){
  if(!offersEventId||!data.events.some(e=>String(e.id)===String(offersEventId))){offersEventId=data.events[0]?String(data.events[0].id):'';}
  return data.events.find(e=>String(e.id)===String(offersEventId))||null;
 }
 function offersHtml(){
  const ev=offerEvent();
  const evOptions=data.events.map(e=>`<option value="${esc(e.id)}" ${ev&&String(e.id)===String(ev.id)?'selected':''}>${esc(e.title)}</option>`).join('');
  if(!ev){return `<div class="section-toolbar"><span class="muted">Сначала создайте мероприятие</span></div><div class="panel"><div class="empty">Нет мероприятий — типы билетов и промокоды привязываются к событию.</div></div>`;}
  const types=ev.ticket_types||[];
  const promos=(data.promoCodes||[]).filter(p=>String(p.event_id)===String(ev.id));
  const typeRows=types.map(t=>{
   const rem=t.remaining===null||t.remaining===undefined?'∞':t.remaining;
   return `<tr><td><strong>${esc(t.name)}</strong>${t.description?`<br><span class="muted">${esc(t.description)}</span>`:''}</td><td class="dash-num">${Number(t.price)>0?fmtMoney(t.price):'Бесплатно'}</td><td class="dash-num">${t.quantity===null||t.quantity===undefined?'∞':t.quantity}</td><td class="dash-num">${t.sold??0}</td><td class="dash-num">${rem}</td><td>${t.is_active!==false?'<span class="badge ok">Активен</span>':'<span class="badge">Выключен</span>'}</td><td><div class="actions"><button class="icon-btn" data-offer-edit="ticket-type" data-id="${esc(t.id)}">Изменить</button><button class="icon-btn" data-offer-delete="ticket-type" data-id="${esc(t.id)}">✕</button></div></td></tr>`;
  }).join('')||`<tr><td colspan="7" class="muted">Типов билетов нет — продаётся стандартный билет по цене события (${fmtMoney(ev.price)}).</td></tr>`;
  const promoRows=promos.map(p=>{
   const label=p.discount_type==='percent'?`${p.value}%`:fmtMoney(p.value);
   const usage=`${p.used_count??0}${p.max_uses===null||p.max_uses===undefined?' / ∞':` / ${p.max_uses}`}`;
   const until=p.valid_until?fmtDate(p.valid_until):'—';
   return `<tr><td><strong>${esc(p.code)}</strong></td><td>${p.discount_type==='percent'?'Процент':'Фиксированная сумма'}</td><td class="dash-num">${label}</td><td class="dash-num">${usage}</td><td>${esc(until)}</td><td>${p.is_active?'<span class="badge ok">Активен</span>':'<span class="badge">Выключен</span>'}</td><td><div class="actions"><button class="icon-btn" data-offer-edit="promo" data-id="${esc(p.id)}">Изменить</button><button class="icon-btn" data-offer-delete="promo" data-id="${esc(p.id)}">✕</button></div></td></tr>`;
  }).join('')||'<tr><td colspan="7" class="muted">Промокодов пока нет</td></tr>';
  return `<div class="section-toolbar"><div class="dash-toolbar"><label class="muted" for="offersEvent">Мероприятие:</label><select id="offersEvent">${evOptions}</select></div><span class="muted">Лимит мест: ${ev.capacity===null||ev.capacity===undefined?'без лимита':`${ev.sold??0} / ${ev.capacity}`}</span></div>
   <section class="panel" style="margin-bottom:14px"><div class="panel-head"><h3>Типы билетов</h3><button class="primary-btn" data-action="new-ticket-type">+ Добавить тип</button></div><div class="table-wrap"><table><thead><tr><th>Название</th><th>Цена</th><th>Лимит</th><th>Продано</th><th>Осталось</th><th>Статус</th><th>Действия</th></tr></thead><tbody>${typeRows}</tbody></table></div></section>
   <section class="panel"><div class="panel-head"><h3>Промокоды</h3><button class="primary-btn" data-action="new-promo">+ Добавить промокод</button></div><div class="table-wrap"><table><thead><tr><th>Код</th><th>Тип скидки</th><th>Значение</th><th>Использовано</th><th>Действует до</th><th>Статус</th><th>Действия</th></tr></thead><tbody>${promoRows}</tbody></table></div></section>`;
 }
 function toLocalInput(value){
  if(!value)return '';
  const d=new Date(value);if(Number.isNaN(d.getTime()))return '';
  const pad=n=>String(n).padStart(2,'0');
  return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
 }
 function offerForm(kind,item){
  const editing=Boolean(item&&item.id);
  const ev=offerEvent();
  if(!ev){toast('Сначала создайте мероприятие');return;}
  let fields='',title='';
  if(kind==='ticket-type'){
   title=editing?'Редактировать тип билета':'Новый тип билета';
   fields=`<div class="field"><label>Название</label><input type="text" name="name" required value="${esc(item.name||'')}" placeholder="Early bird"></div>
    <div class="field"><label>Цена, ₽ (0 — бесплатно)</label><input type="number" name="price" min="0" step="1" value="${esc(item.price??0)}"></div>
    <div class="field"><label>Лимит билетов (пусто — без лимита)</label><input type="number" name="quantity" min="0" step="1" value="${item.quantity===null||item.quantity===undefined?'':esc(item.quantity)}" placeholder="например, 30"></div>
    <div class="field"><label>Порядок сортировки</label><input type="number" name="sort_order" step="1" value="${esc(item.sort_order??0)}"></div>
    <div class="field"><label>Статус</label><select name="is_active"><option value="true" ${item.is_active!==false?'selected':''}>Активен (доступен для покупки)</option><option value="false" ${item.is_active===false?'selected':''}>Выключен</option></select></div>
    <div class="field full"><label>Описание (видно на странице события)</label><input type="text" name="description" maxlength="255" value="${esc(item.description||'')}" placeholder="Первые 30 билетов по специальной цене"></div>`;
  }else{
   title=editing?'Редактировать промокод':'Новый промокод';
   fields=`<div class="field"><label>Код (латиницей, без пробелов)</label><input type="text" name="code" required value="${esc(item.code||'')}" placeholder="DATE10" style="text-transform:uppercase"></div>
    <div class="field"><label>Тип скидки</label><select name="discount_type"><option value="percent" ${(item.discount_type||'percent')==='percent'?'selected':''}>Процент (%)</option><option value="fixed" ${item.discount_type==='fixed'?'selected':''}>Фиксированная сумма (₽)</option></select></div>
    <div class="field"><label>Размер скидки</label><input type="number" name="value" min="0" step="1" required value="${esc(item.value??10)}"></div>
    <div class="field"><label>Лимит использований (пусто — без лимита)</label><input type="number" name="max_uses" min="0" step="1" value="${item.max_uses===null||item.max_uses===undefined?'':esc(item.max_uses)}"></div>
    <div class="field"><label>Действует до (необязательно)</label><input type="datetime-local" name="valid_until" value="${esc(toLocalInput(item.valid_until))}"></div>
    <div class="field"><label>Статус</label><select name="is_active"><option value="true" ${item.is_active!==false?'selected':''}>Активен</option><option value="false" ${item.is_active===false?'selected':''}>Выключен</option></select></div>`;
  }
  $("#adminContent").innerHTML=`<section class="form-panel"><p class="muted" style="margin-bottom:6px">${kind==='ticket-type'?'Тип билета':'Промокод'} · ${esc(ev.title)}</p><h3>${title}</h3><form id="${kind==='ticket-type'?'ticketTypeForm':'promoForm'}" data-editing-id="${editing?esc(item.id):''}" class="form-grid">${fields}<div class="field full"><div class="form-actions"><button class="primary-btn">Сохранить</button><button type="button" class="secondary-btn" data-cancel>Отмена</button></div></div></form></section>`;
 }
 function render(){
  const root=$("#adminContent");
  if(OWNER_PAGES.includes(page)&&!isOwner()){page="dashboard";}
  if(page==="dashboard"){root.innerHTML=dashboardHtml();return}
  if(page==="admins"){root.innerHTML=adminsHtml();return}
  if(page==="offers"){root.innerHTML=offersHtml();return}
  if(page==="events")root.innerHTML=`<div class="section-toolbar"><span class="muted">${data.events.length} мероприятий</span><button class="primary-btn" data-action="new-event">+ Создать мероприятие</button></div>${eventTable()}`;
  if(page==="recaps")root.innerHTML=`<div class="section-toolbar"><span class="muted">${data.recaps.length} материалов</span><button class="primary-btn" data-action="new-recap">+ Добавить материал</button></div><div class="list-grid">${data.recaps.map(r=>`<article class="item-card"><img src="${esc(r.image)}" alt=""><div class="item-card-body"><h3>${esc(r.title)}</h3><p>${esc(r.date||"")}</p><div class="item-card-actions"><button class="icon-btn" data-edit="recap" data-id="${esc(r.id)}">Изменить</button><button class="icon-btn" data-delete="recap" data-id="${esc(r.id)}">Удалить</button></div></div></article>`).join("")||'<div class="empty">Пока нет материалов</div>'}</div>`;
  if(page==="partners")root.innerHTML=`<div class="section-toolbar"><span class="muted">${data.partners.length} партнёров</span><button class="primary-btn" data-action="new-partner">+ Добавить партнёра</button></div><div class="panel"><table><thead><tr><th>Название</th><th>Ссылка</th><th>Действия</th></tr></thead><tbody>${data.partners.map(p=>`<tr><td><strong>${esc(p.name)}</strong></td><td>${esc(p.url||"\u2014")}</td><td><div class="actions"><button class="icon-btn" data-edit="partner" data-id="${esc(p.id)}">Изменить</button><button class="icon-btn" data-delete="partner" data-id="${esc(p.id)}">\u2715</button></div></td></tr>`).join("")}</tbody></table></div>`;
  if(page==="contacts")root.innerHTML=`<div class="section-toolbar"><span class="muted">Ссылки и контакты команды управляются на сайте</span><button class="primary-btn" data-action="new-contact">+ Добавить контакт</button></div><div class="panel"><table><thead><tr><th>Тип</th><th>Значение</th><th>URL</th><th>Действия</th></tr></thead><tbody>${data.contacts.map(c=>`<tr><td>${esc(c.type)}</td><td><strong>${esc(c.value)}</strong></td><td>${esc(c.url)}</td><td><div class="actions"><button class="icon-btn" data-edit="contact" data-id="${esc(c.id)}">Изменить</button><button class="icon-btn" data-delete="contact" data-id="${esc(c.id)}">\u2715</button></div></td></tr>`).join("")}</tbody></table></div>`;
  if(page==="tickets"){
  const rows=(data.tickets||[]).filter(t=>{
    if(ticketFilter.event_id&&String(t.event_id)!==String(ticketFilter.event_id))return false;
    if(ticketFilter.status&&t.status!==ticketFilter.status)return false;
    if(ticketFilter.q){const q=ticketFilter.q.toLowerCase();if(!(String(t.email||'').toLowerCase().includes(q)||String(t.code||'').toLowerCase().includes(q)))return false;}
    return true;
  });
  const badge=st=>st==='checked_in'?'<span class="badge ok">Вошёл</span>':st==='cancelled'?'<span class="badge bad">Отменён</span>':'<span class="badge">Выдан</span>';
  root.innerHTML=`<div class="section-toolbar"><span class="muted">${rows.length} билетов</span><a class="secondary-btn" href="checkin.html" target="_blank" style="text-decoration:none;display:inline-flex;align-items:center;">Открыть сканер ↗</a></div>
  <div class="panel" style="margin-bottom:14px"><div class="form-grid" style="grid-template-columns:2fr 1fr 1fr;gap:10px">
    <div class="field"><label>Поиск (email / код)</label><input id="ticketQ" value="${esc(ticketFilter.q)}" placeholder="guest@example.com"></div>
    <div class="field"><label>Событие</label><select id="ticketEvent"><option value="">Все</option>${data.events.map(e=>`<option value="${esc(e.id)}" ${String(ticketFilter.event_id)===String(e.id)?'selected':''}>${esc(e.title)}</option>`).join('')}</select></div>
    <div class="field"><label>Статус</label><select id="ticketStatus"><option value="">Все</option><option value="issued" ${ticketFilter.status==='issued'?'selected':''}>Выдан</option><option value="checked_in" ${ticketFilter.status==='checked_in'?'selected':''}>Вошёл</option><option value="cancelled" ${ticketFilter.status==='cancelled'?'selected':''}>Отменён</option></select></div>
  </div></div>
  <div class="panel"><table><thead><tr><th>Код</th><th>Событие</th><th>Email</th><th>Участники</th><th>Тип</th><th>Статус</th><th>Время входа</th><th>Действия</th></tr></thead><tbody>
  ${rows.map(t=>`<tr><td><strong>${esc(t.code)}</strong></td><td>${esc(t.event_title||'')}</td><td>${esc(t.email)}</td><td>${esc((t.participants||[]).join(', '))}</td><td>${esc(t.ticket_type_name||'—')}${t.promo_code?`<br><span class="badge">${esc(t.promo_code)}</span>`:''}${Number(t.discount)>0?`<br><span class="muted">−${fmtMoney(t.discount)}</span>`:''}</td><td>${badge(t.status)}</td><td>${t.checked_in_at?esc(new Date(t.checked_in_at).toLocaleTimeString('ru-RU')):'—'}</td><td><div class="actions">
    ${t.status==='issued'?`<button class="icon-btn" data-checkin="${esc(t.code)}">Вход</button><button class="icon-btn" data-cancelticket="${esc(t.code)}">Отменить</button>`:''}
    ${t.status==='cancelled'?`<button class="icon-btn" data-reinstate="${esc(t.code)}">Восстановить</button>`:''}
  </div></td></tr>`).join('')||'<tr><td colspan="8" class="muted">Пока нет билетов</td></tr>'}
  </tbody></table></div>`;
 }
 if(page==="settings"){
   const s=settings();
   root.innerHTML=`<section class="form-panel"><h3>Основная цветовая тема</h3><p class="muted">Эти цвета применяются к публичной странице (index.html). Акцентный цвет можно выбрать отдельно в карточке мероприятия.</p><form id="settingsForm" class="form-grid"><div class="field"><label>Цвет фона</label><input type="color" name="bg" value="${esc(s.bg)}" class="color-input"></div><div class="field"><label>Цвет текста</label><input type="color" name="text" value="${esc(s.text)}" class="color-input"></div><div class="field full"><button class="primary-btn">Сохранить настройки</button></div></form><div class="theme-preview-wrap"><span class="preview-label">Предпросмотр темы</span><div class="theme-preview" id="themePreview"><div class="theme-preview-top">DATE PARTY <span>&#8599;</span></div><div class="theme-preview-title">События, которые остаются<span>.</span></div><p>Пример текста на фоне</p><span class="theme-preview-badge">Скоро</span></div></div></section>`;
   updatePreview();
  }
 }
 function eventTable(){return `<div class="panel table-wrap"><table><thead><tr><th>Мероприятие</th><th>Дата</th><th>Продано / лимит</th><th>Статус</th><th>Действия</th></tr></thead><tbody>${data.events.map(e=>`<tr><td><strong>${esc(e.title)}</strong><br><span class="muted">${esc(e.place||"")}</span></td><td>${esc(e.date_label||e.dateLabel||e.date||"\u2014")}</td><td>${e.capacity===null||e.capacity===undefined?`${e.sold??0} / ∞`:`${e.sold??0} / ${e.capacity}`}${(e.ticket_types||[]).length?`<br><span class="muted">${(e.ticket_types||[]).length} тариф(ов)</span>`:''}</td><td><span class="status ${e.published!==false?"published":""}">${e.published!==false?'Опубликовано':'Черновик'}</span></td><td><div class="actions"><button class="icon-btn" data-offers-event="${esc(e.id)}">Тарифы</button><button class="icon-btn" data-edit="event" data-id="${esc(e.id)}">Изменить</button><button class="icon-btn" data-delete="event" data-id="${esc(e.id)}">\u2715</button></div></td></tr>`).join("")||'<tr><td colspan="5" class="empty">Мероприятий пока нет</td></tr>'}</tbody></table></div>`}

 function form(type,item={}){
  const configs={
   event:{title:item.id?'Редактировать мероприятие':'Новое мероприятие',fields:[["title",'Название',"text",true],["dateLabel",'Дата и время (текст)',"text",true],["date",'Дата (ISO)',"text",false],["place",'Место',"text",true],["address",'Адрес для карты',"text",false],["latitude",'Широта ( lat )',"text",false],["longitude",'Долгота ( lng )',"text",false],["price",'Цена билета, ₽ (0 — бесплатно; для событий с тарифами — запасная)',"number",false],["capacity",'Лимит мест (пусто — без лимита)',"number",false],["image",'URL обложки',"url",true,imageHint],["accent",'Акцентный цвет',"color",false],["description",'Описание',"textarea",true]]},
   recap:{title:item.id?'Редактировать материал':'Новый материал Recap',fields:[["title",'Название',"text",true],["date",'Дата / подпись',"text",false],["image",'URL изображения',"url",true,imageHint],["video_url",'URL видео (YouTube / .mp4)',"url",false]]},
   partner:{title:item.id?'Редактировать партнёра':'Новый партнёр',fields:[["name",'Название',"text",true],["url",'URL / mailto',"url",false]]},
   contact:{title:item.id?'Редактировать контакт':'Новый контакт',fields:[["type",'Тип (Instagram, Telegram...)',"text",true],["value",'Отображаемое значение',"text",true],["url",'URL / mailto',"text",true]]}
  };
  const c=configs[type];const fields=c.fields.map(([name,label,input,required,hint])=>`<div class="field ${input==="textarea"?"full":""}"><label>${label}</label>${input==="textarea"?`<textarea name="${name}" ${required?"required":""}>${esc(item[name]||"")}</textarea>`:`<input type="${input}" name="${name}" ${input==="number"?'min="0" step="1"':''} value="${esc(item[name]??(name==="accent"?DEFAULT_ACCENT:(name==="price"?0:"")))}" ${required?"required":""}>`}${hint?`<small class="field-hint">${hint}</small>`:""}</div>`).join("");
  $("#adminContent").innerHTML=`<section class="form-panel"><h3>${c.title}</h3><form id="itemForm" class="form-grid">${fields}${type==="event"?`<div class="field"><label>Публикация</label><select name="published"><option value="true" ${item.published!==false?"selected":""}>Опубликовано</option><option value="false" ${item.published===false?"selected":""}>Черновик</option></select></div><div class="field full accent-preview" id="accentPreview"><span class="muted">Так будет выглядеть акцент события на сайте</span><div class="accent-sample"><span class="accent-badge">Скоро</span><span class="accent-line"></span><b id="accentValue">${esc(item.accent||DEFAULT_ACCENT)}</b></div></div>`:""}<div class="field full"><div class="form-actions"><button class="primary-btn">Сохранить</button><button type="button" class="secondary-btn" data-cancel>Отмена</button></div></div></form></section>`;
  updateAccentPreview();
  $("#itemForm").addEventListener("submit",async e=>{
   e.preventDefault();
   const obj=Object.fromEntries(new FormData(e.currentTarget));
   if(type==="event") obj.published=obj.published==="true";
   if(type==="recap" && !obj.video_url) delete obj.video_url;
   try{
    if(type==="event"){
     if(item.id) await api.updateEvent(item.id,obj); else await api.createEvent(obj);
    } else if(type==="recap"){
     if(item.id) await api.updateRecap(item.id,obj); else await api.createRecap(obj);
    } else if(type==="partner"){
     if(item.id) await api.updatePartner(item.id,obj); else await api.createPartner(obj);
    } else if(type==="contact"){
     if(item.id) await api.updateContact(item.id,obj); else await api.createContact(obj);
    }
    toast('Изменения сохранены');
    await loadAll();
    render();
   }catch(err){
    console.error(err);
    if(handleAuthError(err)) return;
    toast(err.message||'Не удалось сохранить изменения');
   }
  });
 }

 $("#adminContent").addEventListener("click",async e=>{
  const go=e.target.closest("[data-go]");if(go){navigate(go.dataset.go);return}
  const action=e.target.closest("[data-action]");if(action){const a=action.dataset.action;if(a==="new-event")form("event");if(a==="new-recap")form("recap");if(a==="new-partner")form("partner");if(a==="new-contact")form("contact");if(a==="new-ticket-type")offerForm("ticket-type",{});if(a==="new-promo")offerForm("promo",{});if(a==="new-admin"){const p=$("#adminCreatePanel");if(p){p.style.display='';p.scrollIntoView({behavior:'smooth',block:'nearest'});}}return}
  const edit=e.target.closest("[data-edit]");if(edit){const type=edit.dataset.edit,list=type==="event"?"events":type==="recap"?"recaps":type==="partner"?"partners":"contacts";const item=data[list].find(x=>String(x.id)===String(edit.dataset.id));form(type,{...item});return}
  const del=e.target.closest("[data-delete]");if(del){if(!confirm('Удалить запись?'))return;const type=del.dataset.delete;try{
    if(type==="event") await api.deleteEvent(del.dataset.id);
    if(type==="recap") await api.deleteRecap(del.dataset.id);
    if(type==="partner") await api.deletePartner(del.dataset.id);
    if(type==="contact") await api.deleteContact(del.dataset.id);
    toast('Запись удалена');
    await loadAll();
    render();
   }catch(err){console.error(err); if(handleAuthError(err)) return; toast(err.message||'Не удалось сохранить изменения');}
   return}
  if(e.target.closest("[data-cancel]"))render();
 });

 $("#adminContent").addEventListener("click",async e=>{
  const offersGo=e.target.closest("[data-offers-event]");
  if(offersGo){offersEventId=offersGo.dataset.offersEvent;navigate('offers');return;}
  const oEdit=e.target.closest("[data-offer-edit]");
  if(oEdit){
   const kind=oEdit.dataset.offerEdit,id=oEdit.dataset.id;
   if(kind==='ticket-type'){const ev=offerEvent();const t=ev&&(ev.ticket_types||[]).find(x=>String(x.id)===String(id));if(t)offerForm('ticket-type',t);}
   else{const p=(data.promoCodes||[]).find(x=>String(x.id)===String(id));if(p)offerForm('promo',p);}
   return;
  }
  const oDel=e.target.closest("[data-offer-delete]");
  if(oDel){
   const kind=oDel.dataset.offerDelete,id=oDel.dataset.id;
   if(!confirm(kind==='ticket-type'?'Удалить тип билета? Уже проданные билеты сохранят название типа.':'Удалить промокод?'))return;
   try{
    if(kind==='ticket-type')await api.deleteTicketType(id);else await api.deletePromoCode(id);
    toast('Удалено');
    await loadAll();render();
   }catch(err){console.error(err);if(handleAuthError(err))return;toast(err.message||'Не удалось удалить');}
   return;
  }
 });

 $("#adminContent").addEventListener("input",e=>{
  if(e.target.closest("#settingsForm"))updatePreview();
  if(e.target.name==="accent")updateAccentPreview();
 });

 $("#adminContent").addEventListener("submit",async e=>{
  if(e.target.id==="adminCreateForm"){
   e.preventDefault();
   const obj=Object.fromEntries(new FormData(e.target));
   try{
    await api.createAdmin({email:obj.email,password:obj.password,role:obj.role});
    toast('Пользователь создан');
    await loadAll();render();
   }catch(err){console.error(err);if(handleAuthError(err))return;toast(err.message||'Не удалось создать пользователя');}
   return;
  }
  if(e.target.id==="settingsForm"){
   e.preventDefault();
   try{
    const payload={...settings(),...Object.fromEntries(new FormData(e.target))};
    data.settings = await api.updateSettings(payload);
    updatePreview();
    toast('Изменения сохранены');
   }catch(err){
    console.error(err);
    if(handleAuthError(err)) return;
    toast(err.message||'Не удалось сохранить изменения');
   }
   return;
  }
  if(e.target.id==="ticketTypeForm"){
   e.preventDefault();
   const obj=Object.fromEntries(new FormData(e.target));
   const editingId=e.target.dataset.editingId||'';
   const ev=offerEvent();if(!ev)return;
   const payload={name:obj.name,description:obj.description||'',price:obj.price===''?0:Number(obj.price),quantity:obj.quantity===''?null:Number(obj.quantity),is_active:obj.is_active==='true',sort_order:obj.sort_order===''?0:Number(obj.sort_order)};
   if(!editingId)payload.event_id=ev.id;
   try{
    if(editingId)await api.updateTicketType(editingId,payload);else await api.createTicketType(payload);
    toast('Изменения сохранены');
    await loadAll();render();
   }catch(err){console.error(err);if(handleAuthError(err))return;toast(err.message||'Не удалось сохранить тип билета');}
   return;
  }
  if(e.target.id==="promoForm"){
   e.preventDefault();
   const obj=Object.fromEntries(new FormData(e.target));
   const editingId=e.target.dataset.editingId||'';
   const ev=offerEvent();if(!ev)return;
   const payload={code:obj.code,discount_type:obj.discount_type,value:obj.value===''?0:Number(obj.value),max_uses:obj.max_uses===''?null:Number(obj.max_uses),is_active:obj.is_active==='true',valid_until:obj.valid_until?new Date(obj.valid_until).toISOString():null};
   if(!editingId)payload.event_id=ev.id;
   try{
    if(editingId)await api.updatePromoCode(editingId,payload);else await api.createPromoCode(payload);
    toast('Изменения сохранены');
    await loadAll();render();
   }catch(err){console.error(err);if(handleAuthError(err))return;toast(err.message||'Не удалось сохранить промокод');}
   return;
  }
 });

 // Login / logout
 const loginForm = $("#loginForm");
 if(loginForm){
  loginForm.addEventListener("submit", async (e)=>{
   e.preventDefault();
   const fd=new FormData(loginForm);
   const email=String(fd.get("email")||"").trim();
   const password=String(fd.get("password")||"");
   const btn=loginForm.querySelector('button[type="submit"]');
   if(btn) btn.disabled=true;
   try{
    const res = await api.login(email,password);
    if(res && res.access_token){
     api.setToken(res.access_token);
     showAdmin();
     await loadAll();
     render();
    } else {
     showLogin('Не удалось войти. Проверьте email и пароль.');
    }
   }catch(err){
    console.error(err);
    showLogin(err.message||'Не удалось войти. Проверьте email и пароль.');
   }finally{
    if(btn) btn.disabled=false;
   }
  });
 }

 const logoutBtn = $("#logoutBtn");
 if(logoutBtn){
  logoutBtn.addEventListener("click", ()=>{
   api.clearToken();
   data={events:[],tickets:[],recaps:[],partners:[],contacts:[],settings:{bg:"#080808",text:"#f4f4f1"},dashboard:null,admins:[],me:null,promoCodes:[]};
   applyRole();
   showLogin();
  });
 }

 $("#adminContent").addEventListener("click", async e=>{
  const cin=e.target.closest("[data-checkin]");
  if(cin){try{await api.checkInTicket(cin.dataset.checkin);toast('Вход отмечен');await loadAll();render();}catch(err){console.error(err);if(handleAuthError(err))return;toast(err.message||'Не удалось отметить вход');}return}
  const ct=e.target.closest("[data-cancelticket]");
  if(ct){if(!confirm('Отменить билет?'))return;try{await api.cancelTicket(ct.dataset.cancelticket);toast('Билет отменён');await loadAll();render();}catch(err){console.error(err);if(handleAuthError(err))return;toast(err.message||'Не удалось отменить билет');}return}
  const rs=e.target.closest("[data-reinstate]");
  if(rs){try{await api.reinstateTicket(rs.dataset.reinstate);toast('Билет восстановлен');await loadAll();render();}catch(err){console.error(err);if(handleAuthError(err))return;toast(err.message||'Не удалось восстановить билет');}return}
 });
 $("#adminContent").addEventListener("input",e=>{
  if(e.target.id==="ticketQ"){ticketFilter.q=e.target.value;render();const el=$("#ticketQ");if(el){el.focus();el.setSelectionRange(el.value.length,el.value.length);}}
  if(e.target.id==="dashQ"){dashFilter.q=e.target.value;render();const el=$("#dashQ");if(el){el.focus();el.setSelectionRange(el.value.length,el.value.length);}}
 });
 $("#adminContent").addEventListener("change",e=>{
  if(e.target.id==="ticketEvent"){ticketFilter.event_id=e.target.value;render();}
  if(e.target.id==="ticketStatus"){ticketFilter.status=e.target.value;render();}
  if(e.target.id==="dashEvent"){dashFilter.event_id=e.target.value;render();}
  if(e.target.id==="dashStatus"){dashFilter.status=e.target.value;render();}
  if(e.target.id==="offersEvent"){offersEventId=e.target.value;render();}
 });

 // Дашборд: экспорт CSV и управление пользователями (owner)
 $("#adminContent").addEventListener("click",async e=>{
  const exp=e.target.closest("#exportCsvBtn");
  if(exp){
   exp.disabled=true;
   try{
    const blob=await api.exportGuestsCsv({event_id:dashFilter.event_id,status:dashFilter.status,q:dashFilter.q});
    const url=URL.createObjectURL(blob);
    const a=document.createElement('a');a.href=url;a.download='dateparty-guests.csv';document.body.appendChild(a);a.click();a.remove();
    setTimeout(()=>URL.revokeObjectURL(url),2000);
    toast('CSV скачан');
   }catch(err){console.error(err);if(handleAuthError(err))return;toast(err.message||'Не удалось экспортировать CSV');}
   finally{exp.disabled=false;}
   return;
  }
  const roleBtn=e.target.closest("[data-admin-role]");
  if(roleBtn){const a=data.admins.find(x=>String(x.id)===String(roleBtn.dataset.adminRole));if(!a)return;const role=a.role==='manager'?'owner':'manager';
   try{await api.updateAdmin(a.id,{role});toast('Роль изменена');await loadAll();render();}catch(err){console.error(err);if(handleAuthError(err))return;toast(err.message||'Не удалось изменить роль');}return;}
  const activeBtn=e.target.closest("[data-admin-active]");
  if(activeBtn){const a=data.admins.find(x=>String(x.id)===String(activeBtn.dataset.adminActive));if(!a)return;
   try{await api.updateAdmin(a.id,{is_active:!a.is_active});toast(a.is_active?'Пользователь отключён':'Пользователь включён');await loadAll();render();}catch(err){console.error(err);if(handleAuthError(err))return;toast(err.message||'Не удалось изменить статус');}return;}
  const delBtn=e.target.closest("[data-admin-delete]");
  if(delBtn){if(!confirm('Удалить пользователя?'))return;
   try{await api.deleteAdmin(delBtn.dataset.adminDelete);toast('Пользователь удалён');await loadAll();render();}catch(err){console.error(err);if(handleAuthError(err))return;toast(err.message||'Не удалось удалить пользователя');}return;}
 });

 async function bootstrap(){
  const token = api.getToken();
  if(!token){ showLogin(); return; }
  showAdmin();
  await loadAll();
  if(!api.getToken()){ showLogin(); return; }
  render();
 }

 bootstrap();
})();
