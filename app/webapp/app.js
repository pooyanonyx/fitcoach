// Fit Coach Mini App — single-page workspace for coaches, admins, visitors and athletes.
const tg = window.Telegram.WebApp;
const root = document.getElementById('root');
tg.ready(); tg.expand();
try { tg.setHeaderColor && tg.setHeaderColor('#1b4f72'); tg.setBackgroundColor && tg.setBackgroundColor('#eef2f5'); } catch (_) {}

const css = new CSSStyleSheet();
css.replaceSync(`
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
:root{--bg:#eef2f5;--card:#fff;--ink:#17212b;--soft:#607080;--line:#dbe3ea;--brand:#1b4f72;--brand2:#2a6f9e;--accent:#f2b705;--ok:#1e8449;--bad:#c0392b;--radius:16px}
@media (prefers-color-scheme:dark){:root{--bg:#10171e;--card:#18232d;--ink:#e8eef3;--soft:#9fb0bd;--line:#2a3947;--brand:#245f87;--brand2:#2d78a8}}
html,body{margin:0;padding:0;background:var(--bg);color:var(--ink);font-family:Vazirmatn,Tahoma,system-ui,sans-serif;line-height:1.75;font-size:15px}
body{min-height:100vh}
#root{max-width:920px;margin:0 auto;min-height:100vh;display:flex;flex-direction:column}
header{position:sticky;top:0;z-index:10;display:flex;align-items:center;gap:10px;padding:12px 14px;background:linear-gradient(135deg,var(--brand),var(--brand2));color:#fff;box-shadow:0 2px 12px #0002}
header h1{font-size:1.05rem;margin:0;flex:1;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
header .back{background:#ffffff22;color:#fff;border:0;border-radius:10px;width:36px;height:36px;font-size:1.35rem;line-height:1;cursor:pointer;padding:0}
header .sub{font-size:.78rem;opacity:.85;display:block;font-weight:400}
main{flex:1;padding:14px 14px calc(96px + env(safe-area-inset-bottom));width:100%}
nav{position:fixed;bottom:0;left:0;right:0;z-index:20;background:var(--card);border-top:1px solid var(--line);padding-bottom:env(safe-area-inset-bottom);box-shadow:0 -2px 14px #0001}
nav .inner{display:flex;max-width:920px;margin:0 auto;overflow-x:auto;scrollbar-width:none}
nav .inner::-webkit-scrollbar{display:none}
nav button{flex:1 0 auto;min-width:74px;background:none;border:0;color:var(--soft);padding:9px 8px 8px;font:inherit;font-size:.78rem;cursor:pointer;display:flex;flex-direction:column;align-items:center;gap:3px;border-radius:0}
nav button .ic{font-size:1.15rem;line-height:1}
nav button.on{color:var(--brand2);font-weight:700;position:relative}
nav button.on::before{content:"";position:absolute;top:0;right:20%;left:20%;height:3px;border-radius:0 0 4px 4px;background:var(--brand2)}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:14px;margin-bottom:12px;box-shadow:0 1px 4px #0000000a}
.card h3{margin:0 0 6px;font-size:1rem;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.card h4{margin:10px 0 4px;font-size:.9rem}
.muted{color:var(--soft);font-size:.84rem}
.small{font-size:.8rem}
.hero{background:linear-gradient(135deg,#1b4f72,#2a6f9e);color:#fff;border:0}
.hero h2{margin:0 0 6px;font-size:1.3rem}
.hero p{margin:0;opacity:.92}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px;text-align:center}
.stat .n{font-size:1.35rem;font-weight:800;color:var(--brand2)}
.stat .l{font-size:.78rem;color:var(--soft)}
button,.btn{font:inherit;border-radius:12px;padding:10px 14px;border:0;background:var(--brand2);color:#fff;cursor:pointer;transition:filter .15s,opacity .15s}
button:hover{filter:brightness(1.06)}
button:active{transform:translateY(1px)}
button.alt{background:var(--card);color:var(--ink);border:1px solid var(--line)}
button.ghost{background:#8881;color:inherit}
button.ok{background:var(--ok)}
button.bad{background:var(--bad)}
button:disabled{opacity:.5;cursor:default}
.btnrow{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
input,textarea,select{font:inherit;width:100%;margin:5px 0;border-radius:11px;padding:10px 12px;border:1px solid var(--line);background:var(--card);color:var(--ink);outline:none}
input:focus,textarea:focus,select:focus{border-color:var(--brand2);box-shadow:0 0 0 3px #2a6f9e22}
textarea{resize:vertical;min-height:64px}
label{font-size:.82rem;color:var(--soft);display:block;margin-top:8px}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.row>input,.row>select{flex:1;min-width:110px;margin:0}
.tag{display:inline-flex;align-items:center;gap:4px;border-radius:999px;padding:2px 9px;background:#2a6f9e18;color:var(--brand2);font-size:.76rem;font-weight:600}
.tag.ok{background:#1e844922;color:var(--ok)}
.tag.warn{background:#f2b70533;color:#8a6400}
.tag.bad{background:#c0392b22;color:var(--bad)}
@media (prefers-color-scheme:dark){.tag.warn{color:#f2b705}}
.item{display:flex;align-items:center;gap:8px;padding:8px 10px;border:1px solid var(--line);border-radius:12px;margin:6px 0;background:var(--card)}
.item .grow{flex:1;min-width:0}
.item .nm{font-weight:600;font-size:.92rem}
.item .meta{font-size:.78rem;color:var(--soft)}
.iconbtn{background:none;border:1px solid var(--line);color:inherit;padding:6px 9px;border-radius:10px}
.list{display:flex;flex-direction:column;gap:8px}
.list .line{display:flex;justify-content:space-between;gap:8px;padding:8px 0;border-bottom:1px dashed var(--line);font-size:.86rem}
.list .line:last-child{border:0}
.plus{color:var(--ok);font-weight:700}.minus{color:var(--bad);font-weight:700}
img.prev,video.prev{max-width:100%;max-height:220px;border-radius:12px;display:block;margin:8px 0;background:#0001}
.center{text-align:center}
.empty{padding:22px 10px;text-align:center;color:var(--soft)}
.pilltabs{display:flex;gap:6px;overflow-x:auto;margin-bottom:10px;padding-bottom:2px}
.pilltabs button{flex:0 0 auto;border-radius:999px;background:var(--card);color:var(--ink);border:1px solid var(--line);padding:6px 12px;font-size:.82rem}
.pilltabs button.on{background:var(--brand2);color:#fff;border-color:transparent}
.session{border:1px solid var(--line);border-radius:14px;padding:10px;margin:10px 0;background:var(--card)}
.session .head{display:flex;gap:8px;align-items:center;margin-bottom:4px}
.hr{height:1px;background:var(--line);margin:10px 0}
`);
try { document.adoptedStyleSheets = [css]; } catch (_) { const s = document.createElement('style'); s.textContent = css; document.head.append(s); }

function el(tag, props = {}, ...kids) {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids.filter(k => k != null && k !== false));
  return e;
}
const T = (tag, text, cls) => el(tag, {textContent: text == null ? '' : String(text), className: cls || ''});
const card = (...k) => el('div', {className: 'card'}, ...k);
const btn = (text, fn, cls = '') => el('button', {textContent: text, className: cls, onclick: async ev => {
  const b = ev.currentTarget, old = b.textContent; b.disabled = true; b.textContent = '…';
  try { await fn(ev); } catch (x) { tg.showAlert(x.message || String(x)); } finally { b.disabled = false; b.textContent = old; }
}});
const ask = t => new Promise(r => tg.showConfirm(t, r));
const money = n => Number(n || 0).toLocaleString('fa-IR') + ' تومان';
const fa = n => Number(n || 0).toLocaleString('fa-IR');
const MEDIA_ICON = {gif: '🎞', image: '🖼', mp4: '🎬', url: '👁'};
const KIND_LABEL = {purchase: 'پرداخت خرید', refund: 'برگشت کیف پول', referral_reward: 'پاداش معرفی',
  referral_reversal: 'برگشت پاداش معرفی', admin_adjust: 'تنظیم ادمین', other: 'تراکنش'};
const STATUS_TAG = key => ({APPROVED: 'ok', REWARDED: 'ok', PENDING: 'warn', RECEIPT_SENT: 'warn',
  REJECTED: 'bad', REVERSED: 'bad', REFUNDED: 'bad', CANCELLED: 'bad', EXPIRED: 'bad'}[key] || '');

let me, stack = [], tab = '';

async function api(path, method = 'GET', body) {
  const form = body instanceof FormData;
  const headers = {Authorization: 'tma ' + tg.initData};
  if (body && !form) headers['Content-Type'] = 'application/json';
  const r = await fetch('/api/' + path, {method, headers, body: body == null ? undefined : (form ? body : JSON.stringify(body))});
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || 'خطا در ارتباط با سرور');
  return data;
}
async function apiBlob(path) {
  const r = await fetch('/api/' + path, {headers: {Authorization: 'tma ' + tg.initData}});
  if (!r.ok) throw new Error('دریافت رسانه ناموفق بود');
  return URL.createObjectURL(await r.blob());
}
function copyText(text, label = 'کپی شد') {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(() => tg.showAlert(label)).catch(() => fallbackCopy(text, label));
  } else fallbackCopy(text, label);
}
function fallbackCopy(text, label) {
  const ta = el('textarea', {value: text}); ta.style.position = 'fixed'; ta.style.opacity = '0';
  document.body.append(ta); ta.select();
  try { document.execCommand('copy'); tg.showAlert(label); } catch (_) { tg.showAlert(text); }
  ta.remove();
}
function shareUrl(url) {
  try { tg.openTelegramLink('https://t.me/share/url?url=' + encodeURIComponent(url)); }
  catch (_) { copyText(url); }
}

const TABS = {
  visitor: [['intro', 'معرفی', '🏠'], ['shop', 'خرید', '🛒'], ['orders', 'سفارش‌ها', '🧾'], ['referral', 'کد معرف', '🎁']],
  athlete: [['intro', 'Fit Coach', '🏠']],
  coach: [['plans', 'برنامه‌ها', '🏋️'], ['new', 'ساخت برنامه', '➕'], ['wallet', 'کیف پول', '👛'], ['shop', 'خرید', '🛒'], ['account', 'حساب', '👤']],
  admin: [['pay', 'پرداخت‌ها', '💳'], ['coaches', 'مربیان', '👥'], ['finance', 'مالی', '💰'], ['products', 'محصولات', '📦'], ['exercises', 'حرکات', '🏃']],
};
const HOME = {visitor: 'intro', athlete: 'intro', coach: 'plans', admin: 'pay'};
const roleKey = () => (TABS[me.role] ? me.role : 'visitor');

function render(frame) {
  const cur = stack[stack.length - 1];
  const main = el('main', {}, T('p', 'در حال بارگذاری…', 'muted center'));
  const back = stack.length > 1
    ? el('button', {className: 'back', textContent: '‹', title: 'بازگشت', onclick: pop}) : null;
  const tabs = TABS[roleKey()] || TABS.visitor;
  const navInner = el('div', {className: 'inner'}, ...tabs.map(([k, label, ic]) =>
    el('button', {className: k === tab ? 'on' : '', onclick: () => route(k)},
      T('span', ic, 'ic'), T('span', label))));
  const h = el('h1', {}, cur.title, cur.subtitle ? T('span', cur.subtitle, 'sub') : null);
  root.replaceChildren(el('header', {}, back, h), main, el('nav', {}, navInner));
  (stack.length > 1 ? tg.BackButton.show.bind(tg.BackButton) : tg.BackButton.hide.bind(tg.BackButton))();
  window.scrollTo(0, 0);
  Promise.resolve().then(() => cur.build(main, frame)).catch(x => {
    main.replaceChildren(card(T('p', x.message || String(x)), btn('تلاش دوباره', () => { main.replaceChildren(); cur.build(main, frame).catch(e => main.append(T('p', e.message))); })));
  });
}
async function show(page, push = false) {
  if (push) stack.push(page); else { stack = [page]; tab = page.tab; if (page.title) document.title = page.title; }
  render();
}
function pop() {
  if (stack.length > 1) { stack.pop(); render(); } else route(HOME[roleKey()] || 'intro');
}
tg.BackButton.onClick(pop);
function route(k) {
  if (!PAGES[k]) k = HOME[roleKey()] || 'intro';
  show(PAGES[k]());
}
async function refreshMe() {
  const start = new URLSearchParams(tg.initData).get('start_param') || '';
  me = await api('me?s=' + encodeURIComponent(start));
}
const reload = async (k) => { await refreshMe(); route(k || tab || HOME[roleKey()]); };

// ---------------- shared UI builders ----------------
function invoiceCard(i, opts = {}) {
  const lines = [
    T('p', `${i.plan}${i.who ? ' · ' + i.who : ''}`, 'muted small'),
    T('p', `مبلغ کل: ${money(i.original)}${i.wallet_used ? ` · از کیف پول: ${money(i.wallet_used)}` : ''}${i.wallet_used ? ` · پرداخت نقدی: ${money(i.amount)}` : ''}`, 'small'),
    el('div', {className: 'row'}, T('span', i.status, 'tag ' + STATUS_TAG(i.statusKey)),
      i.credits ? T('span', `${fa(i.credits)} اعتبار`, 'tag') : null),
    T('p', `تاریخ: ${i.created}`, 'muted small'),
    i.reject_reason ? T('p', 'دلیل: ' + i.reject_reason, 'small') : null,
  ];
  const c = card(T('h3', `فاکتور #${i.id}`), ...lines);
  const row = el('div', {className: 'btnrow'});
  if (i.open && !opts.noPay) row.append(btn('ادامه‌ی پرداخت', async () => {
    const s = await api('shop');
    show(PAGES.invoice({...i, card: s.card, card_owner: s.card_owner}), true);
  }));
  if (i.open) row.append(btn('لغو فاکتور', async () => {
    if (!await ask('فاکتور لغو شود؟ سهم کیف پول برمی‌گردد.')) return;
    await api(`invoices/${i.id}/cancel`, 'POST'); reload();
  }, 'alt'));
  if (opts.admin) {
    if (i.has_receipt) row.append(btn('🖼 مشاهده رسید', async () => {
      const url = await apiBlob(`admin/invoices/${i.id}/receipt`);
      tg.showPopup ? tg.showPopup({title: 'رسید پرداخت', message: 'تصویر رسید', buttons: [{type: 'close'}]}) : null;
      openImageModal(url);
    }, 'alt'));
    if (i.statusKey === 'RECEIPT_SENT') {
      row.append(btn('✅ تأیید', async () => {
        if (!await ask('پرداخت تأیید شود؟')) return;
        await api(`admin/payments/${i.id}/approve`, 'POST'); reload('pay');
      }, 'ok'));
      const reason = el('input', {placeholder: 'دلیل رد (اختیاری)'});
      c.append(reason, el('div', {className: 'btnrow'},
        btn('❌ رد', async () => {
          if (!await ask('رسید رد شود؟')) return;
          await api(`admin/payments/${i.id}/reject`, 'POST', {reason: reason.value}); reload('pay');
        }, 'bad')));
    }
    if (i.statusKey === 'APPROVED') row.append(btn('↩️ برگشت وجه', async () => {
      if (!await ask('فاکتور برگشت داده شود؟ مزایا و پاداش معرفی پس گرفته می‌شوند.')) return;
      await api(`admin/invoices/${i.id}/reverse`, 'POST', {reason: 'برگشت توسط ادمین'});
      tg.showAlert('برگشت وجه ثبت شد.'); reload('pay');
    }, 'alt'));
  }
  if (row.childNodes.length) c.append(row);
  return c;
}
function openImageModal(url) {
  const overlay = el('div');
  Object.assign(overlay.style, {position: 'fixed', inset: '0', background: '#000c', zIndex: '99',
    display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '16px'});
  const img = el('img', {src: url}); Object.assign(img.style, {maxWidth: '100%', maxHeight: '85vh', borderRadius: '12px'});
  overlay.append(img);
  overlay.onclick = () => { overlay.remove(); URL.revokeObjectURL(url); };
  document.body.append(overlay);
}

async function buildInvoicePage(inv, m) {
  const c = card(T('h3', inv.plan),
    el('div', {className: 'row'},
      T('span', `مبلغ کل: ${money(inv.original)}`, 'tag'),
      inv.wallet_used ? T('span', `از کیف پول: ${money(inv.wallet_used)}`, 'tag ok') : null,
      T('span', `قابل پرداخت: ${money(inv.amount)}`, 'tag warn')));
  if (inv.statusKey === 'APPROVED') {
    c.append(T('p', '✅ این فاکتور پرداخت و تکمیل شده است.', 'small'));
    m.append(c); return;
  }
  if (!inv.open) { c.append(T('p', 'این فاکتور باز نیست.', 'muted')); m.append(c); return; }
  c.append(T('p', `شماره کارت (${inv.card_owner || 'صاحب کارت'}):`, 'muted small'));
  const cardInput = el('input', {value: inv.card || 'هنوز ثبت نشده', readOnly: true, dir: 'ltr'});
  cardInput.onclick = e => { e.target.select(); copyText(inv.card || '', 'شماره کارت کپی شد'); };
  c.append(cardInput, T('p', 'مبلغ قابل پرداخت را کارت‌به‌کارت کنید، سپس رسید را بفرستید. اشتراک/اعتبار پس از تأیید ادمین فعال می‌شود.', 'muted small'));
  const file = el('input', {type: 'file', accept: 'image/jpeg,image/png'});
  const text = el('textarea', {placeholder: 'متن رسید / شماره پیگیری (اختیاری)', rows: 2, maxLength: 1000});
  const submit = btn('📤 ارسال رسید برای بررسی', async () => {
    const f = new FormData();
    if (file.files[0]) f.append('image', file.files[0]);
    f.append('text', text.value);
    if (!file.files[0] && !text.value.trim()) throw new Error('عکس یا متن رسید را وارد کنید.');
    await api(`invoices/${inv.id}/receipt`, 'POST', f);
    tg.showAlert('رسید ارسال شد. نتیجه در ربات اطلاع داده می‌شود.');
    reload(me.role === 'coach' ? 'account' : 'orders');
  });
  m.append(c, card(T('h4', 'ارسال رسید'), file, text, submit,
    el('div', {className: 'btnrow'}, btn('لغو فاکتور', async () => {
      if (!await ask('فاکتور لغو شود؟')) return;
      await api(`invoices/${inv.id}/cancel`, 'POST'); reload('shop');
    }, 'alt'))));
}

async function buildShop(m) {
  const s = await api('shop');
  if (me.role === 'coach' || s.wallet > 0) {
    m.append(card(el('div', {className: 'row'}, T('span', '👛 موجودی کیف پول:', 'muted'),
      T('strong', money(s.wallet)), T('span', `اعتبار برنامه: ${fa((me.credits || {}).remaining || 0)}`, 'tag'))));
  }
  const buy = async body => {
    const inv = await api('invoices', 'POST', body);
    if (inv.statusKey === 'APPROVED') {
      tg.showAlert('✅ پرداخت کامل از کیف پول انجام شد و محصول فعال شد.');
      reload(); return;
    }
    show(PAGES.invoice(inv), true);
  };
  const options = [
    ['MONTHLY', 'اشتراک ماهانه', s.monthly, `${fa(s.credits)} اعتبار ساخت برنامه · ۳۰ روز`],
    ['YEARLY', 'اشتراک سالانه', s.yearly, `${fa(s.credits)} اعتبار ساخت برنامه · ۳۶۵ روز`],
  ];
  for (const [plan, title, price, desc] of options) {
    const wu = Math.min(s.wallet || 0, price);
    m.append(card(T('h3', title), T('p', desc, 'muted'),
      T('p', `قیمت: ${money(price)}`),
      s.wallet ? T('p', `کیف پول: ${money(s.wallet)} → کسر ${money(wu)} · پرداخت نقدی ${money(price - wu)}`, 'small') : null,
      btn('خرید اشتراک', () => buy({plan, use_wallet: true}))));
  }
  for (const p of s.packages) {
    const wu = Math.min(s.wallet || 0, p.price);
    m.append(card(T('h3', p.title), T('p', `${fa(p.credits)} اعتبار ساخت برنامه‌ی اضافه`, 'muted'),
      T('p', `قیمت: ${money(p.price)}`),
      s.wallet ? T('p', `کیف پول: ${money(s.wallet)} → کسر ${money(wu)} · پرداخت نقدی ${money(p.price - wu)}`, 'small') : null,
      btn('خرید بسته اعتبار', () => buy({product_id: p.id, use_wallet: true}))));
  }
  m.append(card(T('h3', 'قواعد اعتبار و ماندگاری'), T('p', s.rules, 'small'), T('p', s.retention, 'muted small'),
    T('p', s.walletRules, 'muted small')));
}

async function buildOrders(m) {
  const rows = await api('invoices');
  if (!rows.length) { m.append(card(T('p', 'هنوز سفارشی ندارید.', 'muted center'))); return; }
  rows.forEach(i => m.append(invoiceCard(i)));
}

async function buildReferralPage(m, frame, forCoach) {
  if (forCoach) {
    const d = await api('referral');
    const linkInput = el('input', {value: d.link, readOnly: true, dir: 'ltr'});
    m.append(card(T('h3', '🎁 کد معرف شما'), T('p', `کد: ${d.code}`, 'muted'),
      el('div', {className: 'row'}, el('input', {value: d.code, readOnly: true, dir: 'ltr'}),
        btn('کپی کد', () => copyText(d.code, 'کد معرف کپی شد'), 'alt')),
      linkInput,
      el('div', {className: 'btnrow'}, btn('کپی لینک', () => copyText(d.link, 'لینک کپی شد')),
        btn('اشتراک در تلگرام', () => shareUrl(d.link), 'alt'))));
    m.append(card(T('h3', '📊 وضعیت معرفی‌ها'),
      el('div', {className: 'grid'},
        el('div', {className: 'stat'}, T('div', fa(d.qualified), 'n'), T('div', 'معرفی واجدشرایط', 'l')),
        el('div', {className: 'stat'}, T('div', fa(d.referrals.length), 'n'), T('div', 'کل معرفی‌ها', 'l'))),
      T('p', d.rules, 'muted small'),
      ...d.tiers.map(t => T('p', `معرفی ${t.n === '3+' ? 'سوم و بعد' : (t.n === 1 ? 'اول' : 'دوم')}: ${money(t.amount)} برای هر دو طرف`, 'small'))));
    const listCard = card(T('h3', 'فهرست معرفی‌ها'));
    if (!d.referrals.length) listCard.append(T('p', 'هنوز کسی با کد شما ثبت نام نکرده است.', 'muted'));
    else d.referrals.forEach(r => listCard.append(el('div', {className: 'line'},
      el('span', {}, r.name, T('span', ` · ${r.created}`, 'muted small')),
      el('span', {}, T('span', r.status === 'REWARDED' ? 'واجد شرایط' : r.status === 'PENDING' ? 'در انتظار اولین خرید' : 'برگشت‌خورده', 'tag ' + STATUS_TAG(r.status)),
        r.reward ? T('span', ' ' + money(r.reward), 'small') : null))));
    m.append(listCard);
  } else {
    const st = await api('referral/status');
    if (st.status) {
      m.append(card(T('h3', '🎁 کد معرف'),
        T('p', st.status === 'PENDING' ? 'کد معرف شما ثبت شد. پس از اولین خرید تأییدشده، پاداش به کیف پول شما اضافه می‌شود.'
          : st.status === 'REWARDED' ? `✅ پاداش ${money(st.reward)} به کیف پول شما اضافه شد.` : 'این معرفی برگشت خورده است.', ''),
        T('p', st.referrer ? `معرف: ${st.referrer}` : '', 'muted small')));
    } else {
      const input = el('input', {placeholder: 'کد معرف (مثلاً AB12CD34)', maxLength: 24, dir: 'ltr'});
      m.append(card(T('h3', '🎁 ثبت کد معرف'),
        T('p', 'اگر معرف دارید، کد او را پیش از اولین خرید وارد کنید تا هر دو طرف پاداش بگیرید.', 'muted small'),
        input, btn('ثبت کد معرف', async () => {
          await api('referral/apply', 'POST', {code: input.value});
          tg.showAlert('کد معرف ثبت شد.'); reload('referral');
        })));
    }
    m.append(card(T('h3', 'قواعد معرفی'), T('p', (await api('shop')).referralRules, 'muted small')));
  }
}

// ---------------- exercise picker & plan editor ----------------
function exerciseRow(ex, onPick) {
  const badges = (ex.media || []).map(k => MEDIA_ICON[k]).join(' ');
  return btn(`${ex.name} ${badges}`.trim(), () => onPick(ex), 'alt');
}
function makeExercisePicker(onPick) {
  const input = el('input', {placeholder: '🔍 جستجوی حرکت در کتابخانه'});
  const results = el('div', {className: 'list'});
  let timer;
  input.oninput = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      try {
        const d = await api('exercises?q=' + encodeURIComponent(input.value) + '&limit=20');
        results.replaceChildren(...d.items.map(ex => el('div', {}, exerciseRow(ex, ex2 => {
          onPick(ex2); results.replaceChildren(); input.value = '';
        }))));
        if (!d.items.length) results.replaceChildren(T('p', 'حرکتی پیدا نشد.', 'muted small'));
      } catch (x) { results.replaceChildren(T('p', x.message, 'muted small')); }
    }, 280);
  };
  return el('div', {}, input, results);
}

function buildPlanEditor(initial = {}, mode = 'new', planId = null) {
  const state = {
    title: initial.title || '', notes: initial.notes || '',
    athlete_name: initial.athlete_name || initial.athlete || '',
    athlete_weight: initial.athlete_weight || '', athlete_height: initial.athlete_height || '',
    athlete_notes: initial.athlete_notes || '', copy_from: mode === 'copy' ? planId : null,
    sessions: (initial.sessionsData && initial.sessionsData.length ? initial.sessionsData : [{title: '', notes: '', items: []}])
      .map(s => ({title: s.title || '', notes: s.notes || '',
        items: (s.items || []).map(it => ({id: it.exercise_id, name: it.name, sets: it.sets ?? '', reps: it.reps ?? '',
          rest: it.rest ?? '', notes: it.notes ?? ''}))})),
  };
  return {
    title: mode === 'edit' ? 'ویرایش برنامه' : mode === 'copy' ? 'کپی برنامه برای ورزشکار جدید' : 'ساخت برنامه‌ی جدید',
    tab, subtitle: mode === 'new' || mode === 'copy' ? `ذخیره = ۱ اعتبار · ${me.retention}` : me.rules,
    build: m => {
      const title = el('input', {placeholder: 'نام برنامه', maxLength: 120, value: state.title});
      title.oninput = () => state.title = title.value;
      const an = el('input', {placeholder: 'نام ورزشکار (الزامی)', maxLength: 120, value: state.athlete_name});
      an.oninput = () => state.athlete_name = an.value;
      const aw = el('input', {placeholder: 'وزن (مثلاً ۷۵ کیلوگرم)', maxLength: 20, value: state.athlete_weight});
      aw.oninput = () => state.athlete_weight = aw.value;
      const ah = el('input', {placeholder: 'قد (مثلاً ۱۸۰ سانتی‌متر)', maxLength: 20, value: state.athlete_height});
      ah.oninput = () => state.athlete_height = ah.value;
      const anotes = el('textarea', {placeholder: 'توضیحات ورزشکار / سابقه (اختیاری)', maxLength: 1000});
      anotes.value = state.athlete_notes; anotes.oninput = () => state.athlete_notes = anotes.value;
      const pnotes = el('textarea', {placeholder: 'توضیحات برنامه (اختیاری)', maxLength: 1000});
      pnotes.value = state.notes; pnotes.oninput = () => state.notes = pnotes.value;
      m.append(card(T('h3', 'مشخصات برنامه و ورزشکار'), title, an,
        el('div', {className: 'row'}, aw, ah), anotes,
        T('label', 'توضیحات برنامه'), pnotes,
        T('p', mode === 'edit' ? 'ویرایش برنامه‌ی موجود اعتبار مصرف نمی‌کند؛ اما عوض‌کردن نام ورزشکار ۱ اعتبار می‌خواهد.' :
          'هر برنامه به یک ورزشکار اختصاص دارد. کپی یا ساخت برای ورزشکار دیگر ۱ اعتبار مصرف می‌کند.', 'muted small')));
      const sessionsWrap = el('div');
      const renderSessions = () => {
        sessionsWrap.replaceChildren();
        state.sessions.forEach((s, si) => {
          const st = el('input', {placeholder: `نام جلسه ${fa(si + 1)} (اختیاری)`, maxLength: 80, value: s.title});
          st.oninput = () => s.title = st.value;
          const sn = el('textarea', {placeholder: 'راهنمای جلسه (اختیاری)', maxLength: 1000, rows: 2});
          sn.value = s.notes; sn.oninput = () => s.notes = sn.value;
          const itemsWrap = el('div');
          const renderItems = () => {
            itemsWrap.replaceChildren();
            s.items.forEach((it, ii) => {
              const sets = el('input', {placeholder: 'ست', inputMode: 'numeric', value: it.sets}); sets.oninput = () => it.sets = sets.value;
              const reps = el('input', {placeholder: 'تکرار', value: it.reps}); reps.oninput = () => it.reps = reps.value;
              const rest = el('input', {placeholder: 'استراحت (ثانیه)', inputMode: 'numeric', value: it.rest}); rest.oninput = () => it.rest = rest.value;
              const notes = el('input', {placeholder: 'توضیح حرکت (اختیاری)', value: it.notes}); notes.oninput = () => it.notes = notes.value;
              const row = el('div', {className: 'item'}, el('div', {className: 'grow'},
                T('div', `${fa(ii + 1)}. ${it.name}`, 'nm'),
                el('div', {className: 'row'}, sets, reps, rest), notes));
              row.append(btn('✕', () => { s.items.splice(ii, 1); renderItems(); }, 'iconbtn'));
              itemsWrap.append(row);
            });
          };
          renderItems();
          const picker = makeExercisePicker(ex => {
            s.items.push({id: ex.id, name: ex.name, sets: '', reps: '', rest: '', notes: ''}); renderItems();
          });
          const head = el('div', {className: 'head'}, T('h4', `جلسه ${fa(si + 1)}`));
          if (state.sessions.length > 1) head.append(btn('🗑 حذف جلسه', () => {
            state.sessions.splice(si, 1); renderSessions();
          }, 'iconbtn bad'));
          sessionsWrap.append(el('div', {className: 'session'}, head, st, sn, itemsWrap, T('label', 'افزودن حرکت'), picker));
        });
      };
      renderSessions();
      m.append(sessionsWrap,
        btn('➕ افزودن جلسه‌ی تمرین', () => { state.sessions.push({title: '', notes: '', items: []}); renderSessions(); }, 'alt'));
      m.append(btn(mode === 'edit' ? '✅ ذخیره‌ی تغییرات' : '✅ ذخیره‌ی برنامه (۱ اعتبار)', async () => {
        if (!state.athlete_name.trim()) throw new Error('نام ورزشکار را وارد کنید.');
        if (!state.title.trim()) throw new Error('نام برنامه را وارد کنید.');
        if (state.sessions.some(s => !s.items.length)) throw new Error('هر جلسه باید حداقل یک حرکت داشته باشد.');
        if (mode !== 'edit') {
          if (!await ask(`${me.retention}\nادامه می‌دهید؟ (۱ اعتبار مصرف می‌شود)`)) return;
        } else if (!await ask('تغییرات ذخیره شود؟ اگر نام ورزشکار عوض شده باشد، ۱ اعتبار مصرف می‌شود.')) return;
        const body = {title: state.title, notes: state.notes,
          athlete: {name: state.athlete_name, weight: state.athlete_weight, height: state.athlete_height, notes: state.athlete_notes},
          sessions: state.sessions.map(s => ({title: s.title, notes: s.notes,
            items: s.items.map(it => ({id: it.id, sets: it.sets, reps: it.reps, rest: it.rest, notes: it.notes}))}))};
        const saved = mode === 'edit'
          ? await api(`plans/${planId}`, 'PUT', body)
          : await api('plans', 'POST', mode === 'copy' ? {...body, copy_from: planId} : body);
        await refreshMe();
        tab = 'plans';
        show(PAGES.plan(saved), false);
      }));
    },
  };
}

const PAGES = {
  // ---------- intro ----------
  intro: () => ({title: 'Fit Coach', tab: 'intro', subtitle: me.role === 'athlete' ? '' : `سلام ${me.name || ''} 👋`, build: async m => {
    if (me.role === 'athlete') {
      m.append(card(T('h3', 'برنامه‌ی تمرینی شما'),
        T('p', 'برنامه‌های تمرینی و لینک آن‌ها در ربات تلگرام @imfitcoach_bot در دسترس است. اگر مربی لینک برنامه را برای شما فرستاده، همان لینک را باز کنید.')));
      return;
    }
    m.append(el('div', {className: 'card hero'}, T('h2', 'پلتفرم حرفه‌ای مربیگری Fit Coach'),
      T('p', 'برنامه‌ی تمرینی چندجلسه‌ای بسازید، با لینک اختصاصی و همیشه-به‌روز برای ورزشکار بفرستید و خروجی PDF، Excel، TXT و HTML بگیرید.')));
    m.append(card(T('h3', '✨ امکانات'),
      T('p', '• ساخت و ویرایش برنامه با کتابخانه‌ی حرکات و رسانه‌ها'),
      T('p', '• لینک برنامه‌ی پویا برای ورزشکار (بدون ثبت‌نام، همیشه آخرین نسخه)'),
      T('p', '• ۱۵ اعتبار ساخت برنامه در هر اشتراک ماهانه/سالانه + بسته‌های اعتبار اضافه'),
      T('p', '• کیف پول تومانی برای پرداخت کامل یا بخشی از خریدها'),
      T('p', '• کد معرف با پاداش پلکانی برای هر دو طرف'),
      T('p', '• خروجی PDF، Excel، TXT و HTML')));
    m.append(card(T('h3', 'اشتراک چگونه کار می‌کند؟'),
      T('p', 'اشتراک ماهانه یا سالانه تهیه می‌کنید. پس از تأیید پرداخت، حساب مربی فعال و ۱۵ اعتبار ساخت برنامه اضافه می‌شود. اعتبار باقی‌مانده با تمدید حفظ می‌شود.'),
      T('p', me.retention, 'muted small')));
    m.append(card(T('h3', 'قواعد اعتبار'), T('p', (await api('shop')).rules, 'muted small')));
    m.append(el('div', {className: 'btnrow'},
      btn('🛒 مشاهده‌ی اشتراک‌ها و بسته‌ها', () => route('shop')),
      btn('🎁 ثبت کد معرف', () => route('referral'), 'alt')));
  }}),

  // ---------- shop / orders / invoice ----------
  shop: () => ({title: 'خرید اشتراک و بسته اعتبار', tab: 'shop', build: buildShop}),
  orders: () => ({title: 'سفارش‌ها و پرداخت‌ها', tab: 'orders', build: buildOrders}),
  invoice: inv => ({title: 'پرداخت فاکتور ' + inv.id, tab, build: async m => buildInvoicePage(inv, m)}),

  // ---------- referral ----------
  referral: () => ({title: me.role === 'coach' ? 'کد معرف و پاداش‌ها' : 'کد معرف', tab: me.role === 'coach' ? 'wallet' : 'referral',
    build: async (m, frame) => buildReferralPage(m, frame, me.role === 'coach')}),

  // ---------- coach: plans ----------
  plans: () => ({title: 'برنامه‌های من', tab: 'plans', build: async m => {
    const d = await api('plans');
    const q = el('input', {placeholder: '🔍 جستجوی نام برنامه یا ورزشکار'});
    const list = el('div');
    const draw = () => {
      const text = q.value.trim();
      const rows = text ? d.filter(p => (p.title + ' ' + (p.athlete || '')).includes(text)) : d;
      list.replaceChildren();
      if (!rows.length) {
        list.append(card(T('p', 'هنوز برنامه‌ای نساخته‌اید.', 'muted center'),
          btn('➕ ساخت اولین برنامه', () => route('new'))));
        return;
      }
      rows.forEach(p => list.append(card(
        T('h3', p.title, ''),
        el('div', {className: 'row'}, T('span', `👤 ${p.athlete || 'بدون ورزشکار'}`, 'tag'),
          p.weight || p.height ? T('span', `${p.weight || '—'} / ${p.height || '—'}`, 'tag') : null,
          T('span', `${fa(p.sessions)} جلسه · ${fa(p.items)} حرکت`, 'muted small')),
        p.until ? T('span', '🔗 لینک فعال تا ' + p.until, 'tag ok') : null,
        p.retention ? T('p', 'ماندگاری تا ' + p.retention, 'muted small') : null,
        el('div', {className: 'btnrow'}, btn('باز کردن', () => show(PAGES.plan(p), true))))));
    };
    q.oninput = draw;
    draw();
    m.append(card(el('div', {className: 'row'},
      T('span', `اعتبار باقی‌مانده: ${fa(me.credits.remaining)}`, 'tag'),
      `اشتراک: ${me.subscription || 'ندارد'}`,
      btn('➕ برنامه‌ی جدید', () => route('new')))), q, list);
  }}),

  plan: p => ({title: p.title, tab, subtitle: p.athlete || '', build: async m => {
    const d = await api(`plans/${p.id}`);
    m.append(card(
      el('h3', d.title),
      el('div', {className: 'row'},
        T('span', `👤 ${d.athlete_name || '—'}`, 'tag'),
        d.athlete_weight ? T('span', `وزن: ${d.athlete_weight}`, 'tag') : null,
        d.athlete_height ? T('span', `قد: ${d.athlete_height}`, 'tag') : null),
      d.athlete_notes ? T('p', d.athlete_notes, 'small') : null,
      d.notes ? T('p', d.notes, 'muted small') : null,
      d.retention ? T('p', `⏳ ماندگاری برنامه تا ${d.retention} (${me.retention})`, 'muted small') : null,
      el('div', {className: 'btnrow'},
        btn('✏️ ویرایش برنامه', async () => {
          const full = await api(`plans/${p.id}`);
          show(buildPlanEditor(full, 'edit', p.id), true);
        }),
        btn('📄 کپی برای ورزشکار دیگر', async () => {
          const full = await api(`plans/${p.id}`);
          show(buildPlanEditor({...full, title: full.title + ' (کپی)'}, 'copy', p.id), true);
        }, 'alt'))));
    d.sessionsData.forEach(s => m.append(card(
      T('h3', s.label || 'حرکات'), s.notes ? T('p', s.notes, 'muted small') : null,
      ...(s.items.length ? s.items.map(it => {
        const parts = [];
        if (it.sets) parts.push(`${fa(it.sets)} ست`);
        if (it.reps) parts.push(`${fa(it.reps)} تکرار`);
        if (it.rest) parts.push(`استراحت ${fa(it.rest)} ثانیه`);
        return el('div', {className: 'item'}, el('div', {className: 'grow'},
          T('div', it.name + ' ' + (it.media || []).map(k => MEDIA_ICON[k]).join(' '), 'nm'),
          parts.length ? T('div', parts.join(' · '), 'meta') : null,
          it.notes ? T('div', it.notes, 'meta') : null));
      }) : [T('p', 'بدون حرکت', 'muted small')]))));
    // share link
    const linkBox = el('div');
    m.append(card(T('h3', '🔗 لینک برنامه برای ورزشکار'),
      T('p', me.linkRules, 'muted small'),
      d.until ? T('p', 'لینک فعال تا ' + d.until, 'tag ok') : T('p', 'لینکی ساخته نشده است.', 'muted small'),
      el('div', {className: 'btnrow'},
        btn('ساخت / نمایش لینک', async () => {
          if (!await ask(me.linkRules + '\nلینک همیشه آخرین نسخه‌ی ذخیره‌شده را نشان می‌دهد. ادامه می‌دهید؟')) return;
          const {url, until} = await api(`plans/${p.id}/link`, 'POST');
          const input = el('input', {value: url, readOnly: true, dir: 'ltr'});
          linkBox.replaceChildren(card(T('h4', 'لینک آماده است'),
            T('p', 'فعال تا ' + until, 'muted small'), input,
            el('div', {className: 'btnrow'},
              btn('کپی لینک', () => copyText(url, 'لینک کپی شد')),
              btn('ارسال در تلگرام', () => shareUrl(url), 'alt'),
              btn('لغو لینک', async () => {
                if (!await ask('لینک لغو شود؟ صفحه‌ی ورزشکار دیگر باز نمی‌شود.')) return;
                await api(`plans/${p.id}/link`, 'DELETE'); reload('plans');
              }, 'bad'))));
        }),
        d.has_link ? btn('لغو لینک', async () => {
          if (!await ask('لینک لغو شود؟')) return;
          await api(`plans/${p.id}/link`, 'DELETE'); reload('plans');
        }, 'alt') : null),
      linkBox));
    m.append(card(T('h3', '📤 خروجی (به چت ربات شما فرستاده می‌شود)'),
      T('p', 'فایل‌ها فقط هنگام درخواست ساخته می‌شوند و روی سرور ذخیره نمی‌مانند.', 'muted small'),
      el('div', {className: 'btnrow'}, ...['pdf', 'xlsx', 'txt', 'html'].map(k =>
        btn(k.toUpperCase(), async () => {
          if (k === 'html' && !await ask('خروجی HTML شامل تصاویر حرکات است. ساخته شود؟')) return;
          await api(`plans/${p.id}/${k}`, 'POST');
          tg.showAlert(k === 'txt' ? 'متن برنامه به چت ربات ارسال شد.' : 'فایل به چت ربات شما ارسال شد.');
        }, 'alt')))));
    m.append(card(btn('🗑 حذف کامل برنامه', async () => {
      if (!await ask('برنامه و لینک آن همان لحظه حذف می‌شود، صفحه‌ی ورزشکار بسته می‌شود و اعتبار مصرف‌شده برنمی‌گردد. ادامه می‌دهید؟')) return;
      await api(`plans/${p.id}`, 'DELETE'); tg.showAlert('برنامه حذف شد.'); reload('plans');
    }, 'bad')));
  }}),

  new: () => buildPlanEditor({}, 'new'),

  // ---------- coach: wallet / account ----------
  wallet: () => ({title: 'کیف پول و اعتبار', tab: 'wallet', build: async m => {
    const w = await api('wallet');
    m.append(card(el('h3', '👛 موجودی کیف پول'), T('h2', money(w.balance), ''),
      T('p', 'از موجودی برای خرید اشتراک یا بسته‌ی اعتبار استفاده می‌شود؛ اگر کافی نباشد فقط بخش باقی‌مانده نقدی پرداخت می‌شود.', 'muted small'),
      el('div', {className: 'btnrow'}, btn('🛒 خرید', () => route('shop')),
        btn('🎁 کد معرف', () => show(PAGES.referral(), true), 'alt'))));
    const c = w.credits || {};
    m.append(card(el('h3', '🎯 اعتبار ساخت برنامه'),
      el('div', {className: 'grid'},
        el('div', {className: 'stat'}, T('div', fa(c.remaining), 'n'), T('div', 'باقی‌مانده', 'l')),
        el('div', {className: 'stat'}, T('div', fa(c.included), 'n'), T('div', 'از اشتراک', 'l')),
        el('div', {className: 'stat'}, T('div', fa(c.purchased), 'n'), T('div', 'بسته‌ی خریداری‌شده', 'l')),
        el('div', {className: 'stat'}, T('div', fa(c.used), 'n'), T('div', 'مصرف‌شده', 'l'))),
      c.admin ? T('p', `تنظیم ادمین: ${fa(c.admin)}`, 'muted small') : null,
      T('p', w.creditRules, 'muted small')));
    const tx = card(T('h3', '📜 تراکنش‌های کیف پول'));
    if (!w.transactions.length) tx.append(T('p', 'هنوز تراکنشی ندارید.', 'muted center'));
    w.transactions.forEach(t => tx.append(el('div', {className: 'line'},
      el('div', {}, T('div', (t.amount > 0 ? '+' : '') + money(t.amount), t.amount > 0 ? 'plus' : 'minus'),
        T('div', `${KIND_LABEL[t.kind] || t.kind}${t.description ? ' · ' + t.description : ''}`, 'muted small')),
      el('div', {className: 'muted small'}, T('div', t.created), T('div', `${fa(t.before)} → ${fa(t.after)}`)))));
    m.append(tx);
    const ch = card(T('h3', '📜 تاریخچه‌ی اعتبار'));
    if (!w.creditHistory.length) ch.append(T('p', 'هنوز اعتباری ثبت نشده است.', 'muted center'));
    w.creditHistory.slice(0, 30).forEach(e => ch.append(el('div', {className: 'line'},
      el('span', {}, e.source === 'sub' ? 'خرید/تمدید اشتراک' : e.source === 'pkg' ? 'بسته اعتبار' :
        e.source === 'admin' ? 'تنظیم ادمین' : e.source === 'plan' ? 'مصرف ساخت/واگذاری برنامه' : e.source),
      el('span', {}, T('span', (e.amount > 0 ? '+' : '') + fa(e.amount), e.amount > 0 ? 'plus' : 'minus'),
        T('span', ' · ' + e.created, 'muted small')))));
    m.append(ch);
  }}),

  account: () => ({title: 'حساب و اشتراک', tab: 'account', build: async m => {
    const name = el('input', {value: me.display_name || me.name || '', maxLength: 100});
    m.append(card(T('h3', '👤 پروفایل مربی'),
      T('p', `نام تلگرام: ${me.name || '—'}${me.username ? ' (@' + me.username + ')' : ''}`, 'muted small'),
      T('label', 'نام نمایشی (برای ورزشکار و خروجی‌ها)'), name,
      btn('ذخیره‌ی نام نمایشی', async () => {
        await api('profile', 'POST', {display_name: name.value});
        tg.showAlert('نام ذخیره شد.'); reload('account');
      })));
    m.append(card(T('h3', 'اشتراک من'),
      T('p', me.subscriptionActive ? `✅ فعال تا ${me.subscription}` : (me.subscription ? `⛔ منقضی از ${me.subscription}` : 'هنوز اشتراکی ندارید.')),
      T('p', me.creditSummary || '', 'muted small'),
      el('div', {className: 'btnrow'}, btn('تمدید / خرید اشتراک', () => route('shop')),
        btn('👛 کیف پول', () => route('wallet'), 'alt'),
        btn('🎁 کد معرف', () => show(PAGES.referral(), true), 'alt'))));
    const rows = await api('invoices');
    if (rows.length) rows.slice(0, 12).forEach(i => m.append(invoiceCard(i, {noPay: true})));
  }}),

  // ---------- admin ----------
  pay: () => ({title: 'رسیدهای در انتظار', tab: 'pay', subtitle: 'بررسی پرداخت‌ها', build: async m => {
    const rows = await api('admin/payments');
    if (!rows.length) m.append(card(T('p', '✅ رسیدی در انتظار بررسی نیست.', 'muted center')));
    rows.forEach(i => m.append(invoiceCard(i, {admin: true})));
    const recent = await api('admin/invoices');
    const rc = card(T('h3', '📜 همه‌ی فاکتورها'));
    recent.slice(0, 30).forEach(i => rc.append(invoiceCard(i, {admin: true, noPay: true})));
    m.append(rc);
  }}),

  coaches: () => ({title: 'مدیریت مربیان', tab: 'coaches', build: async m => {
    const q = el('input', {placeholder: '🔍 جستجوی نام یا نام کاربری'});
    const list = el('div');
    const load = async () => {
      const rows = await api('admin/coaches?q=' + encodeURIComponent(q.value));
      list.replaceChildren();
      if (!rows.length) list.append(card(T('p', 'مربی‌ای پیدا نشد.', 'muted center')));
      rows.forEach(c => list.append(card(
        T('h3', c.name + (c.active ? '' : ' (غیرفعال)')),
        T('p', `اشتراک: ${c.until || 'ندارد'} · اعتبار: ${fa(c.credits)} · کیف پول: ${money(c.wallet)}`, 'muted small'),
        btn('مدیریت و جزئیات', () => show(PAGES.coachDetail(c), true)))));
    };
    let timer; q.oninput = () => { clearTimeout(timer); timer = setTimeout(load, 280); };
    m.append(card(q), list); await load();
  }}),

  coachDetail: c => ({title: c.name, tab: 'coaches', build: async m => {
    const d = await api(`admin/coaches/${c.id}`);
    let reason = el('input', {placeholder: 'دلیل تنظیم دستی (الزامی برای کیف پول)'});
    const act = async body => { await api(`admin/coaches/${c.id}`, 'POST', body); tg.showAlert('اعمال شد.'); reload('coaches'); };
    m.append(card(T('h3', d.name + (d.active ? '' : ' ⛔ غیرفعال')),
      T('p', `@${d.username || '—'} · شناسه: ${d.tg}`, 'muted small'),
      T('p', `اشتراک: ${d.subscriptionActive ? 'فعال تا ' + d.until : (d.until ? 'منقضی از ' + d.until : 'ندارد')}`),
      T('p', `اعتبار: ${fa(d.credits.remaining)} (اشتراک ${fa(d.credits.included)} · بسته ${fa(d.credits.purchased)} · ادمین ${fa(d.credits.admin)} · مصرف ${fa(d.credits.used)})`, 'small'),
      T('p', `👛 کیف پول: ${money(d.wallet)}`, ''),
      T('p', `کد معرف: ${d.referral_code}`, 'muted small')));
    m.append(card(T('h3', 'مدیریت اشتراک و اعتبار'),
      el('div', {className: 'btnrow'},
        btn('+۳۰ روز', () => act({type: 'days', value: 30}), 'alt'),
        btn('+۳۶۵ روز', () => act({type: 'days', value: 365}), 'alt'),
        btn('−۷ روز', () => act({type: 'days', value: -7}), 'alt'),
        btn('−۳۰ روز', () => act({type: 'days', value: -30}), 'alt'),
        btn('صفر کردن اشتراک', () => act({type: 'days', value: 0}), 'bad')),
      el('div', {className: 'btnrow'},
        btn('+۵ اعتبار', () => act({type: 'credits', value: 5}), 'alt'),
        btn('−۵ اعتبار', () => act({type: 'credits', value: -5}), 'alt'),
        btn(d.active ? 'غیرفعال‌سازی حساب' : 'فعال‌سازی حساب', () => act({type: 'toggle', value: 0}), 'bad'))));
    const wamt = el('input', {placeholder: 'مبلغ (مثلاً 100000 یا -50000)', inputMode: 'numeric', dir: 'ltr'});
    m.append(card(T('h3', 'تنظیم دستی کیف پول'),
      T('p', 'هر تغییر دستی با شناسه‌ی ادمین، دلیل و زمان در گزارش عملیات ثبت می‌شود.', 'muted small'),
      wamt, reason,
      btn('اعمال تنظیم کیف پول', async () => {
        const val = parseInt((wamt.value || '').replace(/[^\d-]/g, ''), 10);
        if (!val) throw new Error('مبلغ را درست وارد کنید.');
        if ((reason.value || '').trim().length < 2) throw new Error('دلیل را بنویسید.');
        await act({type: 'wallet', value: val, reason: reason.value.trim()});
      })));
    const tx = card(T('h3', '📜 تراکنش‌های کیف پول'));
    d.transactions.forEach(t => tx.append(el('div', {className: 'line'},
      el('span', {}, T('span', (t.amount > 0 ? '+' : '') + money(t.amount), t.amount > 0 ? 'plus' : 'minus'),
        T('div', `${KIND_LABEL[t.kind] || t.kind}${t.description ? ' · ' + t.description : ''}`, 'muted small')),
      T('span', `${t.created} · ${fa(t.before)}→${fa(t.after)}`, 'muted small'))));
    if (!d.transactions.length) tx.append(T('p', 'بدون تراکنش', 'muted center'));
    m.append(tx);
    const rc = card(T('h3', '🎁 معرفی‌ها'));
    if (d.referred_by) rc.append(T('p', `این مربی با کد معرف ثبت شده: ${d.referred_by.status === 'REWARDED' ? 'واجد شرایط' : d.referred_by.status === 'REVERSED' ? 'برگشت‌خورده' : 'در انتظار'} · ${d.referred_by.reward ? money(d.referred_by.reward) : ''}`, 'small'));
    d.referrals.forEach(r => rc.append(el('div', {className: 'line'},
      el('span', {}, r.name), el('span', {}, T('span', r.status, 'tag ' + STATUS_TAG(r.status)), ' ' + money(r.reward)))));
    if (!d.referrals.length && !d.referred_by) rc.append(T('p', 'بدون معرفی', 'muted center'));
    m.append(rc);
    const ic = card(T('h3', '📜 فاکتورها'));
    d.invoices.slice(0, 15).forEach(i => ic.append(invoiceCard(i, {admin: true, noPay: true})));
    if (!d.invoices.length) ic.append(T('p', 'بدون فاکتور', 'muted center'));
    m.append(ic);
  }}),

  finance: () => ({title: 'امور مالی و معرفی‌ها', tab: 'finance', build: async m => {
    const d = await api('admin/finance');
    m.append(card(el('h3', '💰 خلاصه‌ی مالی'),
      el('div', {className: 'grid'},
        el('div', {className: 'stat'}, T('div', money(d.total_wallets), 'n'), T('div', 'مجموع کیف پول مربیان', 'l'))),
      T('p', 'پاداش معرفی: اولی ۱۰۰٬۰۰۰ · دومی ۱۵۰٬۰۰۰ · سومی و بعد ۲۰۰٬۰۰۰ تومان برای هر دو طرف.', 'muted small')));
    const tx = card(T('h3', '📜 تراکنش‌های کیف پول'));
    d.transactions.forEach(t => tx.append(el('div', {className: 'line'},
      el('div', {}, T('div', `${t.coach} · ${KIND_LABEL[t.kind] || t.kind}`, 'small'),
        T('div', t.description || '', 'muted small')),
      el('div', {className: 'muted small', dir: 'rtl'}, T('div', (t.amount > 0 ? '+' : '') + money(t.amount), t.amount > 0 ? 'plus' : 'minus'),
        T('div', t.created), T('div', `${fa(t.before)}→${fa(t.after)}`)))));
    if (!d.transactions.length) tx.append(T('p', 'بدون تراکنش', 'muted center'));
    m.append(tx);
    const ref = card(T('h3', '🎁 معرفی‌ها'));
    d.referrals.forEach(r => ref.append(el('div', {className: 'line'},
      el('div', {}, T('div', `${r.referrer} ← ${r.referred}`, 'small'), T('div', `کد ${r.code} · ${r.created}`, 'muted small')),
      el('span', {}, T('span', r.status, 'tag ' + STATUS_TAG(r.status)), r.reward ? T('span', ' ' + money(r.reward), 'small') : null))));
    if (!d.referrals.length) ref.append(T('p', 'بدون معرفی', 'muted center'));
    m.append(ref);
  }}),

  products: () => ({title: 'محصولات و بسته‌های اعتبار', tab: 'products', build: async m => {
    const rows = await api('admin/products');
    const list = el('div');
    const draw = () => {
      list.replaceChildren();
      rows.forEach(p => {
        const title = el('input', {value: p.title, maxLength: 120});
        const credits = el('input', {value: p.credits, inputMode: 'numeric'});
        const price = el('input', {value: p.price, inputMode: 'numeric'});
        list.append(card(T('h3', `${p.code} ${p.active ? '' : '(غیرفعال)'}`),
          T('label', 'نام محصول'), title,
          el('div', {className: 'row'}, el('div', {className: 'grow'}, T('label', 'تعداد اعتبار'), credits),
            el('div', {className: 'grow'}, T('label', 'قیمت (تومان)'), price)),
          el('div', {className: 'btnrow'},
            btn('ذخیره', async () => {
              await api(`admin/products/${p.id}`, 'PUT', {title: title.value, credits: Number(credits.value), price: Number(price.value)});
              tg.showAlert('ذخیره شد.'); reload('products');
            }),
            btn(p.active ? 'غیرفعال‌سازی' : 'فعال‌سازی', async () => {
              await api(`admin/products/${p.id}`, 'PUT', {active: !p.active}); reload('products');
            }, 'alt'))));
      });
    };
    draw();
    const nt = el('input', {placeholder: 'نام بسته‌ی جدید (مثلاً بسته ۵۰ اعتبار)'});
    const nc = el('input', {placeholder: 'تعداد اعتبار', inputMode: 'numeric'});
    const np = el('input', {placeholder: 'قیمت (تومان)', inputMode: 'numeric'});
    m.append(card(T('h3', '➕ افزودن بسته‌ی اعتبار جدید'), nt, el('div', {className: 'row'}, nc, np),
      btn('افزودن بسته', async () => {
        await api('admin/products', 'POST', {title: nt.value, credits: Number(nc.value), price: Number(np.value)});
        tg.showAlert('بسته اضافه شد.'); reload('products');
      })), list);
  }}),

  exercises: () => ({title: 'کتابخانه‌ی حرکات و رسانه', tab: 'exercises', build: async m => {
    const input = el('input', {placeholder: '🔍 جستجوی حرکت'});
    const list = el('div');
    const load = async () => {
      const d = await api('admin/exercises?q=' + encodeURIComponent(input.value) + '&limit=40');
      const s = d.stats;
      list.replaceChildren(card(T('h3', '📊 وضعیت کتابخانه'),
        T('p', `کل: ${fa(s.total)} · بدون GIF: ${fa(s.no_gif)} · بدون عکس: ${fa(s.no_image)} · بدون MP4: ${fa(s.no_mp4)} · بدون لینک: ${fa(s.no_url)}`, 'muted small')),
        ...d.items.map(ex => card(
          el('h3', ex.name + ' ' + (ex.media || []).map(k => MEDIA_ICON[k]).join(' ')),
          T('p', ex.group, 'muted small'),
          btn('مدیریت حرکت و رسانه', () => show(PAGES.exerciseAdmin(ex), true), 'alt'))));
    };
    let timer; input.oninput = () => { clearTimeout(timer); timer = setTimeout(load, 280); };
    const group = el('select', {}, el('option', {value: '', textContent: 'همه‌ی گروه‌ها'}),
      ...(await api('admin/exercises?limit=1')).groups.map(g => el('option', {value: g, textContent: g})));
    group.onchange = () => load();
    const nt = el('input', {placeholder: 'نام حرکت جدید (فارسی)'});
    const ng = el('select', {}, ...(await api('admin/exercises?limit=1')).groups.map(g => el('option', {value: g, textContent: g})));
    m.append(card(T('h3', '➕ حرکت جدید'), nt, ng, btn('افزودن حرکت', async () => {
      await api('admin/exercises', 'POST', {name: nt.value, group: ng.value});
      tg.showAlert('حرکت اضافه شد.'); nt.value = ''; load();
    })), input, list);
    await load();
  }}),

  exerciseAdmin: ex => ({title: ex.name, tab: 'exercises', build: async m => {
    const d = await api(`exercises/${ex.id}`);
    const name = el('input', {value: d.name, maxLength: 120});
    const groups = (await api('admin/exercises?limit=1')).groups;
    const group = el('select', {}, ...groups.map(g => el('option', {value: g, textContent: g})));
    group.value = d.group;
    const url = el('input', {value: d.video_url || '', placeholder: 'لینک ویدئو (https://...)', dir: 'ltr'});
    const instr = el('textarea', {placeholder: 'مراحل اجرا (هر خط یک مرحله)', rows: 4});
    instr.value = d.instructions || '';
    m.append(card(T('h3', '✏️ مشخصات حرکت'), T('label', 'نام حرکت'), name,
      T('label', 'گروه عضلانی'), group, T('label', 'لینک ویدئو'), url,
      T('label', 'آموزش متنی'), instr,
      el('div', {className: 'btnrow'},
        btn('ذخیره‌ی مشخصات', async () => {
          await api(`admin/exercises/${d.id}`, 'PUT', {name: name.value, group: group.value,
            url: url.value.trim() || undefined, clear_url: !url.value.trim(), instructions: instr.value});
          tg.showAlert('ذخیره شد.'); reload('exercises');
        }),
        btn('🗑 حذف/غیرفعال‌سازی حرکت', async () => {
          if (!await ask('این حرکت حذف یا غیرفعال شود؟ اگر در برنامه‌ای استفاده شده باشد فقط بایگانی می‌شود.')) return;
          await api(`admin/exercises/${d.id}`, 'DELETE'); tg.showAlert('انجام شد.'); reload('exercises');
        }, 'bad'))));
    for (const kind of ['gif', 'image', 'mp4']) {
      const has = (d.media || []).includes(kind);
      const c = card(T('h3', `${MEDIA_ICON[kind]} ${kind.toUpperCase()} ${has ? '✅' : '❌'}`));
      const prevWrap = el('div');
      if (has) {
        (async () => {
          try {
            const blobUrl = await apiBlob(`exercises/${d.id}/media/${kind}`);
            const media = kind === 'mp4' ? el('video', {src: blobUrl, controls: true, className: 'prev'})
              : el('img', {src: blobUrl, className: 'prev'});
            prevWrap.append(media);
          } catch (_) { prevWrap.append(T('p', 'پیش‌نمایش در دسترس نیست (فایل محلی موجود نیست).', 'muted small')); }
        })();
      }
      const file = el('input', {type: 'file', accept: kind === 'image' ? 'image/jpeg,image/png' : kind === 'gif' ? 'image/gif' : 'video/mp4'});
      c.append(prevWrap, file,
        el('div', {className: 'btnrow'},
          btn(has ? 'جایگزینی فایل' : 'آپلود فایل', async () => {
            if (!file.files[0]) throw new Error('فایل را انتخاب کنید.');
            const f = new FormData(); f.append('file', file.files[0]);
            await api(`admin/exercises/${d.id}/media/${kind}`, 'POST', f);
            tg.showAlert('ذخیره شد.'); reload('exercises');
          }),
          has ? btn('🗑 حذف این رسانه', async () => {
            if (!await ask('این رسانه حذف شود؟ رسانه‌های دیگر حرکت دست نمی‌خورند.')) return;
            await api(`admin/exercises/${d.id}/media/${kind}`, 'DELETE'); reload('exercises');
          }, 'alt') : null));
      m.append(c);
    }
  }}),
};

// ---------------- boot ----------------
(async () => {
  try {
    await refreshMe();
    const want = new URLSearchParams(tg.initData).get('start_param') || '';
    const ok = (TABS[roleKey()] || []).some(([k]) => k === want);
    route(ok ? want : HOME[roleKey()]);
  } catch (x) {
    root.replaceChildren(card(T('h3', 'Fit Coach'), T('p', x.message || String(x)),
      T('p', 'لطفاً Mini App را از داخل ربات @imfitcoach_bot باز کنید.', 'muted')));
  }
})();
