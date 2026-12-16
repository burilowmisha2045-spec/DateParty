(() => {
  const $ = (s,root=document)=>root.querySelector(s);
  const $$ = (s,root=document)=>[...root.querySelectorAll(s)];
  const translations = {
    ru:{navEvents:"Мероприятия",navRecaps:"Рекапы",navAbout:"О нас",navContacts:"Контакты",navMy:"Мои билеты",admin:"Админка",chooseTicket:"ВЫБРАТЬ БИЛЕТ",soldOut:"МЕСТ НЕТ",seatsLeft:"Осталось мест",from:"от",free:"Бесплатно",heroKicker:"СОЗДАЁМ СОБЫТИЯ, КОТОРЫЕ ОСТАЮТСЯ",heroText:"Моменты, люди и музыка. Мы создаём пространства, в которых случайные встречи становятся историями.",explore:"Смотреть события",heroCaption:"НЕ ПРОСТО ВЕЧЕРИНКИ. ВПЕЧАТЛЕНИЯ.",upcoming:"UPCOMING",eventsTitle:"Ближайшие<br>мероприятия<span>.</span>",eventsNote:"Выбери свой следующий повод<br>выйти из дома.",aboutTitle:"WE DON'T<br>DO ORDINARY<span>.</span>",aboutText:"Date Party — команда, которая превращает идеи в события. Музыка, эстетика, новые знакомства и внимание к деталям — в основе каждого нашего проекта.",recapsTitle:"Это уже<br>случилось<span>.</span>",recapsNote:"Кадры, к которым<br>хочется возвращаться.",withUs:"WITH US",partnersTitle:"В хорошей компании.",contactTitle:"ЕСТЬ ПОВОД<br>ОБЩАТЬСЯ<span>?</span>",contactText:"По вопросам сотрудничества, партнёрства<br>и просто хороших идей — пишите нам.",showOnMap:"ПОКАЗАТЬ НА КАРТЕ",soon:"СКОРО"},
    en:{navEvents:"Events",navRecaps:"Recaps",navAbout:"About",navContacts:"Contacts",navMy:"My tickets",admin:"Admin",chooseTicket:"GET TICKETS",soldOut:"SOLD OUT",seatsLeft:"Seats left",from:"from",free:"Free",heroKicker:"WE CREATE MOMENTS THAT STAY",heroText:"Moments, people and music. We create spaces where random encounters turn into stories.",explore:"Explore events",heroCaption:"MORE THAN PARTIES. REAL EXPERIENCES.",upcoming:"UPCOMING",eventsTitle:"Upcoming<br>events<span>.</span>",eventsNote:"Find your next reason<br>to go out.",aboutTitle:"WE DON'T<br>DO ORDINARY<span>.</span>",aboutText:"Date Party is a team turning ideas into events. Music, aesthetics, new connections and attention to detail are at the heart of every project.",recapsTitle:"Already<br>happened<span>.</span>",recapsNote:"Moments worth<br>coming back to.",withUs:"WITH US",partnersTitle:"Better together.",contactTitle:"GOT A REASON<br>TO SAY HELLO<span>?</span>",contactText:"For collaborations, partnerships<br>and good ideas — get in touch.",showOnMap:"SHOW ON MAP",soon:"COMING SOON"}
  };
  let lang="ru";
  const api = window.DPApi;
  let data={events:[],recaps:[],partners:[],contacts:[],settings:{bg:"#080808",text:"#f4f4f1"}};
  const t=k=>translations[lang][k]||k;
  function applyTheme(eventAccent){
    const s=data.settings||{},root=document.documentElement;
    if(s.bg)root.style.setProperty("--bg",s.bg);
    if(s.text)root.style.setProperty("--text",s.text);
    const accent = eventAccent || s.accent || "";
    if(accent)root.style.setProperty("--accent",accent);
    else root.style.removeProperty("--accent");
  }
  function esc(v){return String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}
  function mapLink(e){
    if(e.latitude!=null && e.longitude!=null){
      const lat=encodeURIComponent(e.latitude),lon=encodeURIComponent(e.longitude);
      return `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=15/${lat}/${lon}`;
    }
    const query=e.address||e.place||e.title||"";
    return `https://www.openstreetmap.org/search?query=${encodeURIComponent(query)}`;
  }
  function showLoadError(message){
    const grid=$("#eventsGrid");
    if(grid) grid.innerHTML=`<div class="empty-state" style="padding:24px 0;opacity:.8">${esc(message)}</div>`;
  }
  async function loadData(){
    try{
      const [events,recaps,partners,contacts,settings] = await Promise.all([
        api.getEvents(),
        api.getRecaps(),
        api.getPartners(),
        api.getContacts(),
        api.getSettings(),
      ]);
      data={events,recaps,partners,contacts,settings:settings||data.settings};
      applyTheme();
      render();
    }catch(err){
      console.error(err);
      applyTheme();
      const msg = lang==="ru"
        ? "Не удалось загрузить данные. Проверьте, что backend запущен на " + api.getBase() + "."
        : "Could not load data. Make sure the backend is running at " + api.getBase() + ".";
      showLoadError(msg);
    }
  }
  function videoEmbed(url, title){
    const value=String(url||"").trim();
    const yt=value.match(/(?:youtube(?:-nocookie)?\.com\/(?:watch\?v=|embed\/|shorts\/)|youtu\.be\/)([\w-]+)/);
    if(yt)return `<iframe src="https://www.youtube-nocookie.com/embed/${encodeURIComponent(yt[1])}" title="${esc(title)}" allowfullscreen loading="lazy"></iframe>`;
    if(/^https?:\/\/[^\s]+\.(mp4|webm|ogg)(?:[?#].*)?$/i.test(value)||/^\/[^\s]+\.(mp4|webm|ogg)(?:[?#].*)?$/i.test(value)){
      return `<video controls playsinline preload="metadata" src="${esc(value)}" aria-label="${esc(title)}"></video>`;
    }
    // Произвольные iframe не встраиваем: только проверенный YouTube или прямой видеофайл.
    return "";
  }
  function render(){
    const events=$("#eventsGrid"); events.innerHTML="";
    (data.events||[]).filter(e=>e.published!==false).forEach((e,i)=>{
      const accent=e.accent||"#c6f36b";
      const card=document.createElement("a");
      card.className="event-card";card.href=`event.html?id=${encodeURIComponent(e.id)}`;
      card.style.setProperty("--event-accent",accent);
      const types=(e.ticket_types||[]).filter(t=>t.is_active!==false);
      const minPrice=types.length?Math.min(...types.map(t=>Number(t.price)||0)):(Number(e.price)||0);
      const priceLabel=types.length
        ? (minPrice>0?` &nbsp;·&nbsp; ${t("from")} ${minPrice.toLocaleString("ru-RU")} ₽`:` &nbsp;·&nbsp; ${t("free")}`)
        : (minPrice>0?` &nbsp;·&nbsp; ${minPrice.toLocaleString("ru-RU")} ₽`:"");
      const soldOut=e.remaining!==null&&e.remaining!==undefined&&Number(e.remaining)<=0;
      const seatsLabel=e.remaining!==null&&e.remaining!==undefined
        ? `<span class="event-seats${soldOut?" sold-out":""}">${soldOut?t("soldOut"):`${t("seatsLeft")}: ${Number(e.remaining)}`}</span>`
        : "";
      card.innerHTML=`<div class="event-image"><img src="${esc(e.image)}" alt="${esc(e.title)}"><span class="event-index">0${i+1} / DATE PARTY</span><span class="event-status">${soldOut?t("soldOut"):t("soon")}</span></div><div class="event-info"><div><h3>${esc(e.title)}</h3><p>${esc(e.dateLabel||e.date||"")} &nbsp;·&nbsp; ${esc(e.place||"")}${priceLabel}</p>${seatsLabel}</div><span class="map-button">${soldOut?t("soldOut"):t("chooseTicket")} <b>↗</b></span></div>`;
      card.querySelector(".map-button").style.background=accent;
      card.querySelector(".event-info").style.borderBottomColor=accent;
      // просмотр карточки события учитывается в конверсии админ-дашборда
      card.addEventListener("click",()=>{ if(api && api.trackEventView) api.trackEventView(e.id); });
      card.addEventListener("mouseenter",()=>applyTheme(e.accent));
      card.addEventListener("mouseleave",()=>applyTheme());
      events.append(card);
    });
    $("#recapsGrid").innerHTML=(data.recaps||[]).map(r=>{
      const media=(r.media||[]);
      const video=media.find(m=>String(m.kind).toLowerCase()==="video");
      const photos=media.filter(m=>String(m.kind).toLowerCase()!=="video");
      const cover=photos[0]?.url||r.image||"";
      const videoHtml=video?`<div class="recap-video">${videoEmbed(video.url, r.title)}</div>`:"";
      return `<article class="recap-card"><img src="${esc(cover)}" alt="${esc(r.title)}">${videoHtml}<div class="recap-caption"><b>${esc(r.title)}</b><span>${esc(r.date||"DATE PARTY RECAP")}${video?" · VIDEO":""}</span></div></article>`;
    }).join("");
    $("#partnersList").innerHTML=(data.partners||[]).map(p=>`<a class="partner-name" href="${esc(p.url||"#")}" target="_blank" rel="noopener">${esc(p.name)}</a>`).join("");
    $("#contactsList").innerHTML=(data.contacts||[]).map(c=>`<a href="${esc(c.url||"#")}" target="_blank" rel="noopener">${esc(c.type)} ↗</a>`).join("");
  }
  $("#langSwitch").addEventListener("click",()=>{lang=lang==="ru"?"en":"ru";document.documentElement.lang=lang;$("#langSwitch").textContent=lang==="ru"?"EN":"RU";$$("[data-i18n]").forEach(el=>{const key=el.dataset.i18n;if(translations[lang][key])el.innerHTML=translations[lang][key]});render()});
  $("#menuToggle").addEventListener("click",()=>$(".main-nav").classList.toggle("open"));
  loadData();
})();
