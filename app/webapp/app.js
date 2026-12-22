// Fit Coach Mini App: یک صفحه‌ی فعال، یک سربرگ، یک نوار تب. هر نمایش کل صفحه را جایگزین می‌کند (هیچ چیز انباشته نمی‌شود).
const tg = window.Telegram.WebApp, root = document.getElementById('root');
tg.ready(); tg.expand();
const css = new CSSStyleSheet();
css.replaceSync(`*{box-sizing:border-box}body{margin:0;font-family:Tahoma,sans-serif;background:var(--tg-theme-secondary-bg-color,#eef2f5);color:var(--tg-theme-text-color,#17212b);line-height:1.7}
#root{max-width:720px;margin:auto;min-height:100vh;display:flex;flex-direction:column}header{display:flex;align-items:center;gap:8px;padding:12px 14px;position:sticky;top:0;background:var(--tg-theme-bg-color,#fff);border-bottom:1px solid #8883;z-index:2}
header h1{font-size:1.05rem;margin:0;flex:1}.back{background:none;color:inherit;font-size:1.3rem;padding:0 6px}main{flex:1;padding:14px 14px 90px}
.card{background:var(--tg-theme-bg-color,#fff);border-radius:14px;padding:14px;margin-bottom:12px}.card h3{margin:0 0 4px;font-size:1rem}.muted{opacity:.7;font-size:.85rem}
button,input,textarea{font:inherit;border-radius:10px;padding:10px 14px;border:1px solid #8886;background:transparent;color:inherit}input,textarea{width:100%;margin:4px 0}
button{background:var(--tg-theme-button-color,#1b4f72);color:var(--tg-theme-button-text-color,#fff);border:0;margin:3px}button.alt{background:#8882;color:inherit}button.bad{background:#c0392b}button:disabled{opacity:.5}
nav{position:fixed;bottom:0;left:0;right:0;display:flex;justify-content:center;background:var(--tg-theme-bg-color,#fff);border-top:1px solid #8883}nav div{display:flex;width:100%;max-width:720px}
nav button{flex:1;background:none;color:inherit;border-radius:0;margin:0;padding:12px 4px;opacity:.6}nav button.on{opacity:1;font-weight:700;border-top:3px solid var(--tg-theme-button-color,#1b4f72)}
.row{display:flex;gap:6px;flex-wrap:wrap;align-items:center}.row input{flex:1;min-width:70px}.tag{display:inline-block;border-radius:8px;padding:0 8px;background:#8882;font-size:.8rem}`);
document.adoptedStyleSheets = [css];
function el(tag, props = {}, ...kids) { const e = Object.assign(document.createElement(tag), props); e.append(...kids.filter(k => k != null && k !== false)); return e; }
const T = (tag, text, cls) => el(tag, {textContent: text, className: cls || ''}), card = (...k) => el('div', {className: 'card'}, ...k);
const btn = (text, fn, cls = '') => el('button', {textContent: text, className: cls, onclick: async e => {
  const b = e.currentTarget, old = b.textContent; b.disabled = true; b.textContent = '…';
  try { await fn(); } catch (x) { tg.showAlert(x.message); } finally { b.disabled = false; b.textContent = old; } }});
const ask = t => new Promise(r => tg.showConfirm(t, r)), money = n => Number(n).toLocaleString('fa-IR') + ' تومان';
async function api(path, method = 'GET', body) {
  const form = body instanceof FormData, r = await fetch('/api/' + path, {method, headers: {Authorization: 'tma ' + tg.initData, ...(body && !form ? {'Content-Type': 'application/json'} : {})}, body: body && (form ? body : JSON.stringify(body))});
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || 'خطا در ارتباط'); return data;
}
let me, stack = [], tab;
const TABS = {visitor: [['intro', 'معرفی'], ['shop', 'خرید اشتراک'], ['orders', 'سفارش‌ها']], coach: [['plans', 'برنامه‌ها'], ['new', 'ساخت برنامه'], ['account', 'اشتراک من']],
  admin: [['pay', 'پرداخت‌ها'], ['coaches', 'مربیان']]};
// صفحه‌ی فعال: {title, tab, build(main)}؛ push = صفحه‌ی داخلی با دکمه‌ی بازگشت
async function show(page, push = false) {
  if (push) stack.push(page); else { stack = [page]; tab = page.tab; }
  const main = el('main', {}, T('p', 'در حال بارگذاری…', 'muted')), cur = stack.at(-1);
  const back = stack.length > 1 ? el('button', {className: 'back', textContent: '‹', title: 'بازگشت', onclick: () => pop()}) : null;
  const nav = el('nav', {}, el('div', {}, ...TABS[me.role === 'athlete' ? 'visitor' : me.role].map(([k, t]) => el('button', {textContent: t, className: k === tab ? 'on' : '', onclick: () => route(k)}))));
  root.replaceChildren(el('header', {}, back, T('h1', cur.title)), main, nav);
  back ? tg.BackButton.show() : tg.BackButton.hide(); scrollTo(0, 0);
  try { main.replaceChildren(); await cur.build(main); } catch (x) { main.replaceChildren(card(T('p', x.message), btn('تلاش دوباره', () => redo()))); }
}
const redo = () => show(stack.pop(), true);
function pop() { if (stack.length > 1) { stack.pop(); const p = stack.pop(); show(p, stack.length > 0 || true); } }
tg.BackButton.onClick(pop);
const refresh = async () => { me = await api('me?s=' + encodeURIComponent(new URLSearchParams(tg.initData).get('start_param') || '')); };

const pages = {
  intro: () => ({title: 'Fit Coach', tab: 'intro', build: m => m.append(
    card(T('h3', 'دستیار حرفه‌ای مربیان تمرین'), T('p', 'برنامه‌ی تمرینی چندجلسه‌ای بسازید، با لینک اختصاصی برای ورزشکار بفرستید و خروجی PDF، Excel، TXT و HTML بگیرید.')),
    card(T('h3', 'اشتراک چگونه کار می‌کند؟'), T('p', 'اشتراک ماهانه یا سالانه تهیه می‌کنید؛ پس از تأیید پرداخت توسط ادمین، حساب مربی شما فعال و ۱۵ اعتبار ساخت برنامه اضافه می‌شود. اعتبار باقی‌مانده با تمدید حفظ می‌شود.')),
    btn('مشاهده‌ی اشتراک‌ها', () => route('shop')))}),
  shop: () => ({title: 'خرید اشتراک', tab: 'shop', build: async m => {
    const s = await api('shop');
    m.append(...[['MONTHLY', 'ماهانه', s.monthly], ['YEARLY', 'سالانه', s.yearly]].map(([k, t, price]) => card(T('h3', 'اشتراک ' + t), T('p', money(price) + ' · شامل ' + s.credits + ' اعتبار ساخت برنامه'),
      btn('انتخاب و ادامه', async () => { const inv = await api('invoices', 'POST', {plan: k}); show(pages.invoice(inv), true); }))), card(T('p', s.rules, 'muted')));
  }}),
  invoice: inv => ({title: 'پرداخت فاکتور ' + inv.id, tab, build: m => {
    const file = el('input', {type: 'file', accept: 'image/jpeg,image/png'}), text = el('textarea', {placeholder: 'متن رسید / شماره پیگیری (اختیاری)', rows: 2});
    m.append(card(T('h3', inv.plan), T('p', 'مبلغ: ' + money(inv.amount)), T('p', 'شماره کارت (ضربه بزنید تا انتخاب شود):'),
      el('input', {value: inv.card || 'هنوز ثبت نشده', readOnly: true, dir: 'ltr', onclick: e => e.target.select()}), T('p', 'پس از واریز، رسید را ارسال کنید. اشتراک پس از تأیید ادمین فعال می‌شود.', 'muted')),
      card(T('h3', 'ارسال رسید'), file, text, btn('ارسال برای بررسی', async () => {
        const f = new FormData(); if (file.files[0]) f.append('image', file.files[0]); f.append('text', text.value);
        await api(`invoices/${inv.id}/receipt`, 'POST', f); tg.showAlert('رسید ارسال شد. نتیجه در ربات اطلاع داده می‌شود.'); route(me.role === 'coach' ? 'account' : 'orders'); })));
  }}),
  orders: () => ({title: 'سفارش‌ها', tab: 'orders', build: async m => {
    const rows = await api('invoices'); if (!rows.length) m.append(card(T('p', 'هنوز سفارشی ندارید.')));
    m.append(...rows.map(i => card(T('h3', `${i.plan} · ${money(i.amount)}`), T('p', i.status), i.open && btn('ادامه‌ی پرداخت', async () => show(pages.invoice({...i, card: (await api('shop')).card}), true)))));
  }}),
  plans: () => ({title: 'برنامه‌های من', tab: 'plans', build: async m => {
    const d = await api('me'); if (!d.plans.length) m.append(card(T('p', 'هنوز برنامه‌ای نساخته‌اید.'), btn('ساخت اولین برنامه', () => route('new'))));
    m.append(...d.plans.map(p => card(T('h3', p.title), T('p', `${p.athlete || 'بدون ورزشکار'} · ${p.sessions} جلسه · ${p.items} حرکت`, 'muted'), p.until && T('span', 'لینک فعال تا ' + p.until, 'tag'), el('div', {}, btn('باز کردن', () => show(pages.plan(p), true))))));
  }}),
  plan: p => ({title: p.title, tab, build: async m => {
    const d = await api('plans/' + p.id);
    m.append(...d.sessions.map(s => card(T('h3', s.title), s.notes && T('p', s.notes, 'muted'), ...s.items.map(i => T('p', `• ${i.name}` + (i.sets ? ` — ${i.sets}×${i.reps || ''}` : '') + (i.rest ? ` · ${i.rest}ث` : ''))))));
    const box = el('div');
    m.append(card(T('h3', 'اشتراک‌گذاری'), T('p', d.until ? 'لینک فعال تا ' + d.until : 'لینکی ساخته نشده', 'muted'), btn('🔗 لینک برنامه', async () => {
      if (!await ask('لینک همیشه آخرین نسخه را نشان می‌دهد. حداکثر ۳۰ روز از ساخت یا ۷ روز بی‌استفاده اعتبار دارد.')) return;
      const {url} = await api(`plans/${p.id}/link`, 'POST');
      box.replaceChildren(el('input', {value: url, readOnly: true, dir: 'ltr', onclick: e => e.target.select()}), btn('ارسال در تلگرام', async () => tg.openTelegramLink('https://t.me/share/url?url=' + encodeURIComponent(url))));
    }), d.until && btn('لغو لینک', async () => { await api(`plans/${p.id}/link`, 'DELETE'); redo(); }, 'alt'), box),
      card(T('h3', 'خروجی (به چت شما فرستاده می‌شود)'), ...['pdf', 'xlsx', 'txt', 'html'].map(k => btn(k.toUpperCase(), async () => { await api(`plans/${p.id}/${k}`, 'POST'); tg.showAlert('ارسال شد.'); }, 'alt'))),
      card(btn('🗑 حذف برنامه', async () => { if (await ask('برنامه و لینک آن برای همیشه حذف می‌شود و اعتبار برنمی‌گردد. ادامه می‌دهید؟')) { await api('plans/' + p.id, 'DELETE'); route('plans'); } }, 'bad')));
  }}),
  new: () => ({title: 'ساخت برنامه‌ی جدید', tab: 'new', build: m => {
    const title = el('input', {placeholder: 'نام برنامه', maxLength: 120}), list = el('div'), sessions = [];
    function addSession() {
      const s = {items: []}, items = el('div'), results = el('div'); let t;
      s.title = el('input', {placeholder: `نام جلسه ${sessions.length + 1} (اختیاری)`, maxLength: 80}); s.notes = el('textarea', {placeholder: 'راهنمای جلسه (اختیاری)', rows: 2, maxLength: 1000});
      const search = el('input', {placeholder: '🔍 جستجوی حرکت', oninput: () => { clearTimeout(t); t = setTimeout(async () => {
        const rows = await api('exercises?q=' + encodeURIComponent(search.value));
        results.replaceChildren(...rows.map(x => btn('＋ ' + x.name, async () => {
          const f = ['ست', 'تکرار', 'استراحت (ثانیه)'].map((p, i) => el('input', {placeholder: p, inputMode: i === 1 ? 'text' : 'numeric'})), item = {id: x.id, f}, row = el('div', {className: 'row'}, T('b', x.name), ...f, btn('✕', async () => { s.items.splice(s.items.indexOf(item), 1); row.remove(); }, 'alt'));
          s.items.push(item); items.append(row); }, 'alt'))); }, 300); }});
      sessions.push(s); list.append(card(T('h3', 'جلسه ' + sessions.length), s.title, s.notes, items, search, results));
    }
    addSession();
    m.append(card(title, T('p', me.rules, 'muted')), list, btn('＋ افزودن جلسه', async () => addSession(), 'alt'), btn('✅ ذخیره‌ی برنامه (۱ اعتبار)', async () => {
      await api('plans', 'POST', {title: title.value, sessions: sessions.map(s => ({title: s.title.value, notes: s.notes.value, items: s.items.map(i => ({id: i.id, sets: i.f[0].value, reps: i.f[1].value, rest: i.f[2].value}))}))}); route('plans'); }));
  }}),
  account: () => ({title: 'اشتراک و اعتبار', tab: 'account', build: async m => {
    const d = await api('me'), o = await api('invoices');
    m.append(card(T('h3', d.subscription ? 'اشتراک تا ' + d.subscription : 'اشتراک فعالی ندارید'), T('p', d.credits), T('p', d.rules, 'muted'), btn('تمدید / خرید اشتراک', () => show(pages.shop(), true))),
      ...o.map(i => card(T('h3', `${i.plan} · ${money(i.amount)}`), T('p', i.status), i.open && btn('ادامه‌ی پرداخت', async () => show(pages.invoice({...i, card: (await api('shop')).card}), true)))));
  }}),
  pay: () => ({title: 'رسیدهای در انتظار', tab: 'pay', build: async m => {
    const rows = await api('admin/payments'); if (!rows.length) m.append(card(T('p', '✅ رسیدی در انتظار نیست.')));
    m.append(...rows.map(i => card(T('h3', `${i.who} · ${i.plan}`), T('p', money(i.amount)), i.text && T('p', i.text, 'muted'), T('p', 'تصویر رسید در چت ربات برای ادمین ارسال شده است.', 'muted'),
      btn('✅ تأیید', async () => { if (await ask('تأیید پرداخت؟')) { await api(`admin/payments/${i.id}/approve`, 'POST'); redo(); } }),
      btn('❌ رد', async () => { await api(`admin/payments/${i.id}/reject`, 'POST', {reason: ''}); redo(); }, 'bad'))));
  }}),
  coaches: () => ({title: 'مدیریت مربیان', tab: 'coaches', build: async m => {
    const list = el('div'), q = el('input', {placeholder: '🔍 جستجوی نام یا نام کاربری'});
    const load = async () => { const rows = await api('admin/coaches?q=' + encodeURIComponent(q.value));
      const act = (id, type, value) => async () => { await api('admin/coaches/' + id, 'POST', {type, value}); load(); };
      list.replaceChildren(...rows.map(c => card(T('h3', c.name + (c.active ? '' : ' (غیرفعال)')), T('p', `اشتراک: ${c.until || 'ندارد'} · اعتبار: ${c.credits}`, 'muted'),
        btn('+۳۰ روز', act(c.id, 'days', 30), 'alt'), btn('−۷ روز', act(c.id, 'days', -7), 'alt'), btn('صفر', act(c.id, 'days', -3650), 'alt'),
        btn('+۵ اعتبار', act(c.id, 'credits', 5), 'alt'), btn('−۵ اعتبار', act(c.id, 'credits', -5), 'alt'), btn(c.active ? 'غیرفعال‌سازی' : 'فعال‌سازی', act(c.id, 'toggle', 0), 'bad')))); };
    let t; q.oninput = () => { clearTimeout(t); t = setTimeout(load, 300); }; m.append(q, list); await load();
  }}),
};
const HOME = {visitor: 'intro', coach: 'plans', admin: 'pay'};
function route(k) { if (!pages[k]) k = HOME[me.role] || 'intro'; show(pages[k]()); }
// ورودی‌ها: Menu Button / Main Mini App / Direct Link با startapp: shop | orders | plans | new | account | pay | coaches
(async () => { try { await refresh(); if (me.role === 'athlete') me.role = 'visitor';
  const want = new URLSearchParams(tg.initData).get('start_param') || '', ok = TABS[me.role].some(([k]) => k === want);
  route(ok ? want : HOME[me.role]); } catch (x) { root.replaceChildren(card(T('h3', 'Fit Coach'), T('p', x.message), T('p', 'لطفاً Mini App را از داخل ربات @imfitcoach_bot باز کنید.', 'muted'))); } })();
