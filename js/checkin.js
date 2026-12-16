(() => {
  const $=(s,r=document)=>r.querySelector(s);
  const toast=m=>{const el=$('#toast');el.textContent=m;el.classList.add('show');setTimeout(()=>el.classList.remove('show'),2200);};
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const STATUS={issued:['Допущен','ok'],checked_in:['Уже вошёл','warn'],cancelled:['Отменён','bad'],prepared:['Не выдан','warn']};
  let history=JSON.parse(sessionStorage.getItem('dp_checkin_log')||'[]');
  let scanner=null;

  const renderAuth=()=>{$('#authState').textContent=DPApi.getToken()?'● авторизован':'○ гость — вход не отмечается';};
  const renderHistory=()=>{$('#historyList').innerHTML=history.map(h=>`<li><span class="dot ${h.cls}"></span><strong>${esc(h.code)}</strong> — ${esc(h.text)} <small>${esc(h.time)}</small></li>`).join('')||'<li class="muted">Пусто</li>';};
  const logHistory=(code,text,cls)=>{history.unshift({code,text,cls,time:new Date().toLocaleTimeString('ru-RU')});history=history.slice(0,50);sessionStorage.setItem('dp_checkin_log',JSON.stringify(history));renderHistory();};

  function renderResult(v){
    const box=$('#result');box.style.display='block';
    if(!v.found){box.innerHTML=`<div class="ticket-card bad"><h3>Билет не найден</h3><p class="muted">Проверьте код — возможно, это подделка.</p></div>`;logHistory($('#codeInput').value.trim(),'не найден','bad');return;}
    const [label,cls]=STATUS[v.status]||[v.status,'warn'];
    box.innerHTML=`<div class="ticket-card ${cls}">
      <div class="tc-head"><span class="tc-status">${label}</span><span class="tc-code">${esc(v.code)}</span></div>
      <h3>${esc(v.event_title||'')}</h3>
      <p>Участники: <strong>${esc((v.participants||[]).join(', ')||'—')}</strong></p>
      ${v.checked_in_at?`<p class="muted">Время входа: ${esc(new Date(v.checked_in_at).toLocaleString('ru-RU'))}</p>`:''}
      <div class="tc-actions">${v.status==='issued'?`<button class="primary-btn" id="checkInBtn" ${DPApi.getToken()?'':'disabled'}>Отметить вход</button>`:''}
      ${v.status==='issued'&&!DPApi.getToken()?'<p class="muted">Войдите в админку, чтобы отмечать вход.</p>':''}</div></div>`;
    const btn=$('#checkInBtn');
    if(btn)btn.addEventListener('click',async()=>{btn.disabled=true;
      try{const r=await DPApi.checkInTicket(v.code);toast('Вход отмечен');logHistory(v.code,'вход отмечен','ok');renderResult({...v,status:r.status,checked_in_at:r.checked_in_at});}
      catch(err){btn.disabled=false;toast(err.message||'Ошибка');logHistory(v.code,'ошибка: '+(err.message||'—'),'bad');}});
  }

  async function verify(code,manual=false){code=(code||'').trim();if(!code)return;
    try{
      // QR с камеры всегда проверяется только как подписанный токен (публичный endpoint).
      // Короткий код из БД принимается лишь при ручном вводе сотрудником через админку.
      const v=(manual&&DPApi.getToken())?await DPApi.verifyTicketAdmin(code):await DPApi.verifyTicket(code);
      renderResult(v);if(v.found)logHistory(v.code,v.status==='checked_in'?'повторное сканирование':'найден: '+v.status,v.status==='issued'?'ok':'warn');
    }
    catch(e){toast('Не удалось проверить: '+(e.message||''));}}

  $('#verifyForm').addEventListener('submit',e=>{e.preventDefault();verify($('#codeInput').value,true);});
  $('#camToggle').addEventListener('click',async()=>{
    const box=$('#camBox');
    if(scanner){try{await scanner.stop();}catch(_){/* noop */}scanner.clear();scanner=null;box.style.display='none';$('#camToggle').textContent='Сканировать камерой';return;}
    if(typeof Html5Qrcode==='undefined'){toast('Библиотека сканера не загрузилась — введите код вручную');return;}
    box.style.display='block';$('#camToggle').textContent='Выключить камеру';
    scanner=new Html5Qrcode('camBox');
    try{await scanner.start({facingMode:'environment'},{fps:10,qrbox:250},text=>verify(text));}
    catch(e){toast('Камера недоступна');scanner=null;box.style.display='none';$('#camToggle').textContent='Сканировать камерой';}
  });

  const pre=new URLSearchParams(location.search).get('code');
  if(pre){$('#codeInput').value=pre;verify(pre,true);}
  renderAuth();renderHistory();
})();
