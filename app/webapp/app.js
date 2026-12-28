// Fit Coach Mini App — polished coaching workspace (coach / admin / visitor / athlete)
const tg = window.Telegram.WebApp;
const root = document.getElementById('root');
tg.ready(); tg.expand();
/* Follow Telegram's theme, which can differ from the phone's. */
function applyTheme() {
  const dark = (tg.colorScheme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')) === 'dark';
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  try { tg.setHeaderColor && tg.setHeaderColor('#0f766e'); tg.setBackgroundColor && tg.setBackgroundColor(dark ? '#0b1220' : '#f3f5f7'); } catch (_) {}
}
applyTheme();
try { tg.onEvent && tg.onEvent('themeChanged', applyTheme); } catch (_) {}
try {
  tg.disableVerticalSwipes && tg.disableVerticalSwipes();
} catch (_) {}

/* Track the visible viewport (browser bars, Telegram header, on-screen keyboard).
   Overlays use these variables so bottom sheets stay fully on screen. */
function updateViewportVars() {
  const vv = window.visualViewport;
  const h = vv ? vv.height : window.innerHeight;
  const top = vv ? vv.offsetTop : 0;
  const s = document.documentElement.style;
  s.setProperty('--app-vh', Math.max(0, Math.round(h)) + 'px');
  s.setProperty('--app-top', Math.max(0, Math.round(top)) + 'px');
}
updateViewportVars();
window.addEventListener('resize', updateViewportVars);
window.addEventListener('orientationchange', updateViewportVars);
if (window.visualViewport) {
  window.visualViewport.addEventListener('resize', updateViewportVars);
  window.visualViewport.addEventListener('scroll', updateViewportVars);
}
try { tg.onEvent && tg.onEvent('viewportChanged', updateViewportVars); } catch (_) {}

/* Hide the bottom bar while the on-screen keyboard is open. */
const isTextField = n => n && n.matches && n.matches('textarea, input:not([type=checkbox]):not([type=file])');
if (matchMedia('(pointer: coarse)').matches) {
  document.addEventListener('focusin', e => { if (isTextField(e.target) && !e.target.readOnly) document.body.classList.add('typing'); });
  document.addEventListener('focusout', () => setTimeout(() => {
    if (!isTextField(document.activeElement)) document.body.classList.remove('typing');
  }, 80));
}
/* Persian/Arabic digits typed into numeric fields must still parse as numbers. */
const latinDigits = s => String(s).replace(/[۰-۹٠-٩]/g, d => d.charCodeAt(0) & 15);
document.addEventListener('input', e => {
  const n = e.target;
  if (n.inputMode === 'numeric' && /[۰-۹٠-٩]/.test(n.value)) n.value = latinDigits(n.value);
}, true);

/* ------------------------------------------------------------------ helpers */
function el(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith('data-') || k.startsWith('aria-')) e.setAttribute(k, v);
    else e[k] = v;
  }
  for (const k of kids.flat()) if (k != null && k !== false) e.append(k);
  return e;
}
const T = (tag, text, cls) => el(tag, {textContent: text == null ? '' : String(text), className: cls || ''});
const card = (...k) => el('div', {className: 'card'}, ...k);
const money = n => Number(n || 0).toLocaleString('fa-IR') + ' تومان';
const fa = n => Number(n || 0).toLocaleString('fa-IR');
/* Digits only, so free text such as "8-12" or "تا ناتوانی" survives. */
const faText = v => String(v ?? '').replace(/[0-9]/g, d => '۰۱۲۳۴۵۶۷۸۹'[d]);
/* Run a loader as the person types, ignoring answers that arrive out of order. */
function latest(fetcher, paint) {
  let seq = 0;
  return async (...args) => {
    const mine = ++seq;
    const data = await fetcher(...args);
    if (mine === seq) paint(data, ...args);
  };
}
const details = (title, iconName, open, ...kids) =>
  el('details', {className: 'card', open}, el('summary', {}, iconName ? ico(iconName) : null, T('span', title)), ...kids);
/* one monochrome inline-SVG icon set: 24x24, stroke 1.8, currentColor */
const ICONS = {
  home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M9.5 21v-6h5v6"/>',
  cart: '<circle cx="9" cy="20" r="1.4"/><circle cx="17" cy="20" r="1.4"/><path d="M2.5 3h2.2l2.3 12.2h11.3l2.2-8.7H6"/>',
  receipt: '<path d="M6 2.5h12v19l-3-2-3 2-3-2-3 2z"/><path d="M9 7h6M9 11h6M9 15h4"/>',
  gift: '<rect x="3" y="8" width="18" height="4" rx="1"/><path d="M5 12v8.5h14V12M12 8v12.5"/><path d="M12 8c-1.8-4-6-4-6-1.5S9.5 8 12 8zm0 0c1.8-4 6-4 6-1.5S14.5 8 12 8z"/>',
  dumbbell: '<path d="M6.5 6.5v11M3 9v6M17.5 6.5v11M21 9v6M6.5 12h11"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  wallet: '<path d="M4 7.5A2.5 2.5 0 0 1 6.5 5H18v3"/><rect x="3" y="8" width="18" height="11" rx="2.5"/><path d="M16 13.5h3"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-6.5 8-6.5s8 2.5 8 6.5"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c0-3.5 3-5.5 6.5-5.5s6.5 2 6.5 5.5"/><path d="M16 5.2a3.5 3.5 0 0 1 0 6.6M18 14.8c2 .8 3.5 2.4 3.5 5.2"/>',
  card: '<rect x="2.5" y="5" width="19" height="14" rx="2.5"/><path d="M2.5 9.5h19M6 15h4"/>',
  chart: '<path d="M4 20V10M10 20V4M16 20v-7M21 20H2"/>',
  ticket: '<path d="M3 8a2 2 0 0 0 2-2h14a2 2 0 0 0 2 2v2.5a2 2 0 0 0 0 3V16a2 2 0 0 0-2 2H5a2 2 0 0 0-2-2v-2.5a2 2 0 0 0 0-3z"/><path d="M14 6v12" stroke-dasharray="2 2"/>',
  box: '<path d="M21 8.5 12 3 3 8.5v7L12 21l9-5.5z"/><path d="M3 8.5 12 14l9-5.5M12 14v7"/>',
  activity: '<path d="M2 12h4l3-8 6 16 3-8h4"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  eye: '<path d="M2 12s3.8-7 10-7 10 7 10 7-3.8 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  edit: '<path d="M4 20h4L20 8l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1.2 1.2"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1.2-1.2"/>',
  download: '<path d="M12 3v12M7 10l5 5 5-5M4 21h16"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14"/><path d="M10 11v6M14 11v6"/>',
  check: '<path d="m4 12.5 5 5L20 6.5"/>',
  x: '<path d="m5 5 14 14M19 5 5 19"/>',
  upload: '<path d="M12 21V9M7 14l5-5 5 5M4 3h16"/>',
  refresh: '<path d="M20 11a8 8 0 0 0-14.5-3.5L4 9M4 4v5h5"/><path d="M4 13a8 8 0 0 0 14.5 3.5L20 15M20 20v-5h-5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
  ban: '<circle cx="12" cy="12" r="9"/><path d="m5.5 5.5 13 13"/>',
  'arrow-right': '<path d="M4 12h16M14 6l6 6-6 6"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="2.5"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="m21 16-5-5-9 9"/>',
  film: '<rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"/>',
  play: '<path d="M7 4.5v15l12-7.5z"/>',
  sliders: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M18 18h2"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="16" cy="18" r="2"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9M17 6l3 3M14 9l2 2"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.5"/>',
  star: '<path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6-5.4-2.8L6.6 20l1-6L3.2 9.5l6.1-.9z"/>',
  bolt: '<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>',
  clipboard: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2.8h6V4M9 10h6M9 14h6M9 18h4"/>',
  inbox: '<path d="M3 13h5l1.5 3h5L16 13h5"/><path d="M5 5h14l2 8v6H3v-6z"/>',
  food: '<path d="M4 11h16a8 8 0 0 1-16 0z"/><path d="M9 7c0-2 1-3 2-4M13 7c0-2 1-3 2-4"/><path d="M9 19h6"/>',
};
function ico(name, cls = '') {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  s.setAttribute('viewBox', '0 0 24 24');
  s.setAttribute('fill', 'none');
  s.setAttribute('stroke', 'currentColor');
  s.setAttribute('stroke-width', '1.8');
  s.setAttribute('stroke-linecap', 'round');
  s.setAttribute('stroke-linejoin', 'round');
  s.setAttribute('aria-hidden', 'true');
  s.setAttribute('focusable', 'false');
  s.setAttribute('class', 'ico' + (cls ? ' ' + cls : ''));
  s.innerHTML = ICONS[name] || ICONS.info;
  return s;
}
const iclab = (iconName, text) => el('span', {className: 'iclab'}, ico(iconName), T('span', text));
const MEDIA_ICON_NAMES = {gif: 'film', image: 'image', mp4: 'play', url: 'eye'};
const mediaIcons = kinds => el('span', {className: 'medialist', title: (kinds || []).join(', ')},
  ...(kinds || []).map(k => ico(MEDIA_ICON_NAMES[k] || 'image')));
const EMPTY = (text, icon = 'inbox', action) => el('div', {className: 'empty'}, el('div', {className: 'big'}, ico(icon)), T('p', text, 'muted'), action || null);
const SKELETON = () => el('div', {className: 'skeleton-wrap', 'aria-hidden': 'true'},
  el('div', {className: 'skeleton'}), el('div', {className: 'skeleton'}), el('div', {className: 'skeleton'}));

let toastTimer;
function toast(text, kind = '') {
  let node = document.getElementById('toast');
  if (!node) { node = el('div', {id: 'toast'}); document.body.append(node); }
  node.textContent = text; node.className = 'show ' + kind;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { node.className = kind; }, 2600);
}
function btn(text, fn, cls = '', iconName = '') {
  const b = el('button', {type: 'button', className: cls});
  if (iconName) b.append(ico(iconName));
  if (text) b.append(el('span', {className: 'btn-label'}, text));
  b.onclick = async ev => {
    if (b.disabled) return;
    b.disabled = true; b.classList.add('loading');
    try { await fn(ev); }
    catch (x) { toast(x.message || String(x), 'bad'); }
    finally { b.disabled = false; b.classList.remove('loading'); }
  };
  return b;
}
function iconBtn(iconName, title, fn, cls = 'iconbtn') {
  const b = btn('', fn, cls, iconName);
  b.title = title; b.setAttribute('aria-label', title);
  return b;
}
const overlays = [];
function syncBack() {
  const show = overlays.length || stack.length > 1;
  try { show ? tg.BackButton.show() : tg.BackButton.hide(); } catch (_) {}
}
let lockedScrollY = 0;
function lockPageScroll() {
  if (overlays.length === 1) {
    lockedScrollY = window.scrollY || window.pageYOffset || 0;
    document.body.style.top = `-${lockedScrollY}px`;
  }
  document.documentElement.classList.add('modal-open');
  document.body.classList.add('modal-open');
}
function unlockPageScroll() {
  document.documentElement.classList.remove('modal-open');
  document.body.classList.remove('modal-open');
  document.body.style.top = '';
  window.scrollTo(0, lockedScrollY);
}
function mountOverlay(overlay, onClose) {
  const close = () => {
    const i = overlays.indexOf(close);
    if (i < 0) return;
    overlays.splice(i, 1);
    overlay.querySelectorAll('[src^="blob:"]').forEach(n => URL.revokeObjectURL(n.src));
    overlay.remove();
    if (!overlays.length) unlockPageScroll();
    updateViewportVars();
    syncBack();
    onClose && onClose();
  };
  overlays.push(close);
  overlay.onclick = ev => { if (ev.target === overlay) close(); };
  updateViewportVars();
  document.body.append(overlay);
  lockPageScroll();
  syncBack();
  return close;
}
const closeAllOverlays = () => { while (overlays.length) overlays[overlays.length - 1](); };
document.addEventListener('keydown', e => { if (e.key === 'Escape' && overlays.length) overlays[overlays.length - 1](); });

function confirmDialog({title = 'تأیید', text = '', confirmText = 'تأیید', cancelText = 'انصراف', danger = false} = {}) {
  return new Promise(resolve => {
    let answer = false;
    const ok = el('button', {type: 'button', textContent: confirmText, className: danger ? 'bad' : 'ok'});
    const cancel = el('button', {type: 'button', textContent: cancelText, className: 'alt'});
    const sheet = el('div', {className: 'sheet', 'aria-modal': 'true'}, T('h3', title), T('p', text, 'small muted pre'),
      el('div', {className: 'btnrow'}, ok, cancel));
    sheet.setAttribute('role', 'dialog');
    const close = mountOverlay(el('div', {className: 'overlay'}, sheet), () => resolve(answer));
    ok.onclick = () => { answer = true; close(); };
    cancel.onclick = () => close();
  });
}
function openSheet(build) {
  const overlay = el('div', {className: 'overlay'});
  const sheet = el('div', {className: 'sheet'});
  sheet.setAttribute('role', 'dialog');
  const body = el('div', {className: 'sheet-body'});
  const bar = el('div', {className: 'sheet-bar'});
  sheet.append(bar, body);
  overlay.append(sheet);
  const close = mountOverlay(overlay);
  bar.append(iconBtn('x', 'بستن', close));
  Promise.resolve(build(body, close)).catch(x => body.replaceChildren(el('div', {className: 'error-box'}, x.message || String(x))));
  return close;
}
function copyText(text, label = 'کپی شد') {
  const done = () => toast(label, 'ok');
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done).catch(() => fallback());
  else fallback();
  function fallback() {
    const ta = el('textarea', {value: text}); ta.style.cssText = 'position:fixed;opacity:0';
    document.body.append(ta); ta.select();
    try { document.execCommand('copy'); done(); } catch (_) { toast(text); }
    ta.remove();
  }
}
function shareUrl(url) {
  try { tg.openTelegramLink('https://t.me/share/url?url=' + encodeURIComponent(url)); }
  catch (_) { copyText(url, 'لینک کپی شد'); }
}

/* ------------------------------------------------------------------ state/api */
let me, stack = [], tab = '';
let pendingCreditsScroll = false;
let pendingMsgMode = null;
const KIND_LABEL = {purchase: 'پرداخت خرید', refund: 'برگشت کیف پول', referral_reward: 'پاداش معرفی',
  referral_reversal: 'برگشت پاداش معرفی', admin_adjust: 'تنظیم ادمین', other: 'تراکنش'};
const SOURCE_LABEL = {sub: 'اشتراک', pkg: 'بسته‌ی اعتبار', admin: 'تنظیم ادمین', plan: 'ساخت/ویرایش/واگذاری برنامه', demo: 'اعتبار آزمایشی'};
const STATUS_TAG = key => ({APPROVED: 'ok', REWARDED: 'ok', ACTIVE: 'ok', PENDING: 'warn', RECEIPT_SENT: 'warn',
  DRAFT: 'warn', REJECTED: 'bad', REVERSED: 'bad', REFUNDED: 'bad', CANCELLED: 'bad', EXPIRED: 'bad', ARCHIVED: ''}[key] || '');
const PLAN_STATUS = {DRAFT: 'پیش‌نویس', ACTIVE: 'فعال', ARCHIVED: 'بایگانی'};
const REFERRAL_STATUS = {PENDING: 'در انتظار پرداخت', REWARDED: 'واجد شرایط', REVERSED: 'برگشت‌خورده'};

async function api(path, method = 'GET', body) {
  const form = body instanceof FormData;
  const headers = {Authorization: 'tma ' + tg.initData};
  if (body && !form) headers['Content-Type'] = 'application/json';
  const r = await fetch('/api/' + path, {method, headers, body: body == null ? undefined : (form ? body : JSON.stringify(body))});
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const err = new Error(data.error || 'خطا در ارتباط با سرور');
    if (data.code) err.code = data.code;
    throw err;
  }
  return data;
}
async function apiBlob(path) {
  const r = await fetch('/api/' + path, {headers: {Authorization: 'tma ' + tg.initData}});
  if (!r.ok) throw new Error('دریافت رسانه ناموفق بود');
  return URL.createObjectURL(await r.blob());
}
/* Upload with real byte progress (XHR exposes upload progress; fetch does not). */
function apiUpload(path, form, onEvent) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/' + path);
    xhr.setRequestHeader('Authorization', 'tma ' + tg.initData);
    xhr.upload.onprogress = e => { if (e.lengthComputable && e.total > 0) onEvent({phase: 'upload', loaded: e.loaded, total: e.total}); };
    xhr.upload.onload = () => onEvent({phase: 'processing'});
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText || '{}'); } catch (_) {}
      if (xhr.status >= 200 && xhr.status < 300) { resolve(data); return; }
      const err = new Error(data.error || 'خطا در ارتباط با سرور');
      if (data.code) err.code = data.code;
      reject(err);
    };
    xhr.timeout = 120000;
    xhr.onerror = () => reject(new Error('ارتباط با سرور قطع شد؛ دوباره تلاش کنید.'));
    xhr.ontimeout = () => reject(new Error('ارسال بیش از حد طول کشید؛ دوباره تلاش کنید.'));
    xhr.onabort = () => reject(new Error('ارسال لغو شد.'));
    xhr.send(form);
  });
}

/* ------------------------------------------------------------------ shell */
const TABS = {
  athlete: [['intro', 'معرفی', 'home']],
  visitor: [['intro', 'معرفی', 'home'], ['shop', 'خرید', 'cart'], ['orders', 'سفارش‌ها', 'receipt'], ['referral', 'کد معرف', 'gift']],
  coach: [['plans', 'برنامه‌ها', 'dumbbell'], ['new', 'برنامه‌ی جدید', 'plus'], ['wallet', 'کیف پول', 'wallet'], ['shop', 'خرید', 'cart'], ['account', 'حساب', 'user']],
  admin: [['dashboard', 'داشبورد', 'chart'], ['pay', 'پرداخت‌ها', 'card'], ['coaches', 'مربیان', 'users'], ['users', 'کاربران', 'user'], ['messages', 'پیام‌ها', 'inbox'], ['finance', 'مالی', 'wallet'], ['discounts', 'تخفیف‌ها', 'ticket'], ['products', 'محصولات', 'box'], ['exercises', 'حرکات', 'activity']],
};
const HOME = {athlete: 'intro', visitor: 'intro', coach: 'plans', admin: 'dashboard'};
const ROLE_LABEL = {coach: 'مربی', admin: 'مدیر', athlete: 'ورزشکار', visitor: 'کاربر'};
const roleKey = () => (TABS[me.role] ? me.role : 'visitor');

function render(frame) {
  const scrollCredits = pendingCreditsScroll;
  pendingCreditsScroll = false;
  closeAllOverlays();
  leaveGuard = null;
  document.body.classList.remove('typing');
  root.className = '';
  const cur = stack[stack.length - 1];
  const main = el('main');
  main.append(SKELETON());
  const back = stack.length > 1
    ? el('button', {type: 'button', className: 'back', title: 'بازگشت', onclick: pop}, ico('arrow-right')) : null;
  if (back) back.setAttribute('aria-label', 'بازگشت');
  const tabs = TABS[roleKey()] || TABS.visitor;
  const navInner = el('div', {className: 'inner'}, ...tabs.map(([k, label, ic]) =>
    el('button', {type: 'button', className: k === tab ? 'on' : '', title: label, onclick: async () => { if (await canLeave()) route(k); }},
      el('span', {className: 'ic'}, ico(ic)), T('span', label))));
  const mark = el('div', {className: 'brandmark'}, 'FC');
  const h = el('h1', {}, el('b', {textContent: cur.title}), cur.subtitle ? T('span', cur.subtitle) : null);
  const chip = me ? el('span', {className: 'chip'}, ROLE_LABEL[me.role] || '') : null;
  root.replaceChildren(el('header', {}, back || mark, h, chip), main, el('nav', {}, navInner));
  syncBack();
  window.scrollTo(0, 0);
  const on = navInner.querySelector('.on');
  if (on && on.scrollIntoView) on.scrollIntoView({inline: 'center', block: 'nearest'});
  /* Build into a detached container. The skeleton is removed only after the page build finishes. */
  const mount = () => {
    const content = el('div', {className: 'page'});
    Promise.resolve().then(() => cur.build(content, frame)).then(() => {
      if (!main.isConnected) return;
      main.replaceChildren(content);
      if (scrollCredits) {
        const target = content.querySelector('#credit-packages');
        if (target) requestAnimationFrame(() => target.scrollIntoView({behavior: 'smooth', block: 'start'}));
      }
    }).catch(x => {
      const retry = btn('تلاش دوباره', () => { main.replaceChildren(SKELETON()); mount(); }, 'alt', 'refresh');
      main.replaceChildren(card(el('div', {className: 'error-box'}, T('strong', 'خطا'), T('p', x.message || String(x), 'small')), retry));
    });
  };
  mount();
}
async function show(page, push = false) {
  if (push) stack.push(page); else { stack = [page]; tab = page.tab; if (page.title) document.title = page.title; }
  render();
}
/* The plan editor registers a check here so typed work is not lost by accident. */
let leaveGuard = null;
async function canLeave() {
  if (!leaveGuard || !leaveGuard()) return true;
  return confirmDialog({title: 'خروج بدون ذخیره؟', text: 'تغییرات این برنامه ذخیره نشده است.', confirmText: 'خروج', cancelText: 'ادامه‌ی ویرایش', danger: true});
}
async function pop() {
  if (overlays.length) { overlays[overlays.length - 1](); return; }
  if (!await canLeave()) return;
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

/* ------------------------------------------------------------------ shared components */
function subStatus(cls = '', {none = 'اشتراک فعال ندارید.', expiredSuffix = ''} = {}) {
  const active = !!me.subscriptionActive, demoActive = !!me.demoActive;
  const text = demoActive
    ? `دوره‌ی آزمایشی فعال تا ${me.demoExpiresAt} (${fa(me.demoDaysLeft)} روز مانده)`
    : active ? `اشتراک فعال تا ${me.subscription}${me.subscriptionDaysLeft ? ' (' + fa(me.subscriptionDaysLeft) + ' روز مانده)' : ''}`
    : me.subscription ? `اشتراک منقضی از ${me.subscription}${expiredSuffix}` : none;
  return el('p', {className: ('iclab' + (cls ? ' ' + cls : '')).trim()},
    ico(active || demoActive ? 'check' : 'ban'), T('span', text));
}
function priceLines(i) {
  const line = (label, value) => el('div', {className: 'checkout-row'}, T('span', label), T('span', value));
  return [line('قیمت اصلی', money(i.original)),
    i.discount_amount ? line('تخفیف', '− ' + money(i.discount_amount)) : null,
    i.wallet_used ? line('از کیف پول', '− ' + money(i.wallet_used)) : null,
    i.referral_code ? line('کد معرف', i.referral_code) : null];
}
function invoiceCard(i, opts = {}) {
  const more = el('details', {}, el('summary', {className: 'muted'}, T('span', `جزئیات · ${i.created}`)),
    el('div', {}, ...priceLines(i), i.credits ? T('p', `${fa(i.credits)} اعتبار`, 'small') : null));
  const c = card(
    el('div', {className: 'row between'}, el('h3', {className: 'grow'}, `فاکتور #${i.id}`), T('span', i.status, 'tag ' + STATUS_TAG(i.statusKey))),
    el('div', {className: 'row between'}, T('span', `${i.plan}${opts.admin && i.who ? ' · ' + i.who : ''}`, 'grow small'), T('strong', money(i.amount), 'price')),
    i.duplicate_of ? T('div', `تصویر این رسید با فاکتور #${i.duplicate_of} یکسان است.`, 'error-box') : null,
    opts.admin && i.text ? T('div', 'متن رسید: ' + i.text, 'notice pre') : null,
    i.reject_reason ? T('p', 'دلیل: ' + i.reject_reason, 'small') : null,
    more);
  const row = el('div', {className: 'btnrow'});
  if (i.open && !opts.noPay && !opts.admin) row.append(btn('ادامه‌ی پرداخت', () => show(PAGES.invoice(i), true), 'sm'));
  if (i.open && !opts.admin) row.append(btn('لغو فاکتور', async () => {
    if (!await confirmDialog({title: 'لغو فاکتور', text: 'فاکتور لغو شود؟ سهم کیف پول برمی‌گردد و کد تخفیف مصرف نمی‌شود.', confirmText: 'بله، لغو'})) return;
    await api(`invoices/${i.id}/cancel`, 'POST'); toast('فاکتور لغو شد.', 'ok'); reload();
  }, 'sm alt'));
  if (opts.admin) {
    if (i.has_receipt) row.append(btn('مشاهده رسید', async () => {
      const url = await apiBlob(`admin/invoices/${i.id}/receipt`);
      openSheet(body => body.append(T('h3', `رسید فاکتور #${i.id}`), el('img', {src: url, alt: 'رسید', className: 'preview-media'})));
    }, 'sm alt', 'image'));
    if (i.statusKey === 'RECEIPT_SENT') {
      const reason = el('input', {placeholder: 'دلیل رد (اختیاری)', maxLength: 300});
      c.append(reason);
      row.append(btn('تأیید', async () => {
        if (!await confirmDialog({title: 'تأیید پرداخت', text: 'پرداخت تأیید شود؟ اعتبار/اشتراک و پاداش معرف فقط پس از این تأیید فعال می‌شود.', confirmText: 'تأیید'})) return;
        await api(`admin/payments/${i.id}/approve`, 'POST'); toast('پرداخت تأیید شد.', 'ok'); reload('pay');
      }, 'sm ok', 'check'), btn('رد', async () => {
        if (!await confirmDialog({title: 'رد رسید', text: 'رسید رد شود؟ سهم کیف پول برمی‌گردد و کد تخفیف مصرف نمی‌شود.', confirmText: 'رد', danger: true})) return;
        await api(`admin/payments/${i.id}/reject`, 'POST', {reason: reason.value}); toast('رد شد.', 'ok'); reload('pay');
      }, 'sm bad', 'x'));
    }
    if (i.statusKey === 'APPROVED') row.append(btn('برگشت وجه', async () => {
      if (!await confirmDialog({title: 'برگشت وجه', text: 'فاکتور برگشت داده شود؟ مزایا، کد تخفیف و پاداش معرف به‌صورت سازگار پس گرفته می‌شوند.', confirmText: 'برگشت وجه', danger: true})) return;
      await api(`admin/invoices/${i.id}/reverse`, 'POST', {reason: 'برگشت توسط ادمین'});
      toast('برگشت وجه ثبت شد.', 'ok'); reload('pay');
    }, 'sm danger-text', 'refresh'));
  }
  if (row.childNodes.length) c.append(row);
  return c;
}

/* ------------------------------------------------------------------ shop & checkout */
async function buildInvoicePage(inv, m) {
  const c = card(T('h3', inv.plan),
    el('div', {className: 'list'},
      el('div', {className: 'checkout-row'}, T('span', 'قیمت اصلی'), T('span', money(inv.original))),
      inv.discount_amount ? el('div', {className: 'checkout-row'}, iclab('ticket', 'تخفیف'), T('span', '− ' + money(inv.discount_amount))) : null,
      inv.wallet_used ? el('div', {className: 'checkout-row'}, iclab('wallet', 'کیف پول'), T('span', '− ' + money(inv.wallet_used))) : null,
      el('div', {className: 'checkout-row total'}, T('span', 'قابل پرداخت'), T('span', money(inv.amount))),
      inv.referral_code ? el('div', {className: 'checkout-row'}, iclab('gift', 'کد معرف'), T('span', inv.referral_code)) : null));
  if (inv.referral_code) c.append(T('p', 'پاداش ۱۰۰٬۰۰۰ تومانی شما و پاداش پلکانی معرف پس از تأیید پرداخت توسط ادمین به کیف پول اضافه می‌شود.', 'muted small'));
  if (inv.statusKey === 'APPROVED') {
    c.append(el('div', {className: 'tag ok'}, ico('check'), T('span', 'این فاکتور پرداخت و تکمیل شده است.'))); m.append(c); return;
  }
  if (!inv.open) { c.append(T('p', 'این فاکتور باز نیست.', 'muted')); m.append(c); return; }
  c.append(T('h4', `شماره کارت (${inv.card_owner || 'صاحب کارت'})`));
  const cardInput = el('input', {value: inv.card || 'هنوز ثبت نشده', readOnly: true, dir: 'ltr'});
  cardInput.onclick = e => { e.target.select(); copyText(inv.card || '', 'شماره کارت کپی شد'); };
  c.append(cardInput, T('p', 'مبلغ قابل پرداخت را کارت‌به‌کارت کنید، سپس رسید را بفرستید. محصول پس از تأیید ادمین فعال می‌شود.', 'muted small'));
  const file = el('input', {type: 'file', accept: 'image/jpeg,image/png', className: 'file-hidden'});
  file.setAttribute('tabindex', '-1');
  const pickBtn = el('button', {type: 'button', className: 'file-pick'},
    ico('image'), el('span', {className: 'pick-text'},
      T('span', 'انتخاب عکس رسید', 'pick-title'),
      T('span', 'از گالری یا دوربین · JPG یا PNG', 'pick-hint')));
  pickBtn.onclick = () => file.click();
  const previewImg = el('img', {className: 'pick-preview', alt: 'پیش‌نمایش رسید'});
  const fileName = T('div', '', 'pick-name');
  let previewUrl = null;
  const changeBtn = btn('تغییر عکس', () => file.click(), 'sm alt', 'image');
  const removeBtn = btn('حذف عکس', () => { file.value = ''; syncFile(); }, 'sm danger-text', 'x');
  const selectedBox = el('div', {className: 'file-selected', hidden: true},
    el('div', {className: 'file-selected-row'}, previewImg, fileName),
    el('div', {className: 'btnrow'}, changeBtn, removeBtn));
  const syncFile = () => {
    if (previewUrl) { URL.revokeObjectURL(previewUrl); previewUrl = null; }
    const chosen = file.files[0];
    if (!chosen) { selectedBox.hidden = true; pickBtn.hidden = false; return; }
    previewUrl = URL.createObjectURL(chosen);
    previewImg.src = previewUrl;
    fileName.textContent = `${chosen.name} · ${fa(Math.max(1, Math.round(chosen.size / 1024)))} کیلوبایت`;
    selectedBox.hidden = false; pickBtn.hidden = true;
  };
  file.onchange = syncFile;
  const setPickEnabled = on => {
    pickBtn.disabled = !on; file.disabled = !on; changeBtn.disabled = !on; removeBtn.disabled = !on;
  };
  const text = el('textarea', {placeholder: 'متن رسید / شماره پیگیری (اختیاری)', rows: 2, maxLength: 1000});
  const pctText = T('span', '', 'send-progress-pct');
  const progressLabel = T('span', 'در حال ارسال رسید…', 'send-progress-label');
  const progressFill = el('div', {className: 'progress-fill'});
  const progressTrack = el('div', {className: 'progress-track', 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': '0'},
    progressFill);
  progressTrack.setAttribute('role', 'progressbar');
  const progressNote = T('div', '', 'send-progress-note');
  const progressBox = el('div', {className: 'send-progress', hidden: true},
    el('div', {className: 'send-progress-top'}, progressLabel, pctText), progressTrack, progressNote);
  const paintProgress = ({pct = 0, label, note = '', state = '', indeterminate = false}) => {
    progressBox.hidden = false;
    progressBox.className = 'send-progress' + (state ? ' ' + state : '');
    progressLabel.textContent = label;
    pctText.textContent = indeterminate ? '' : fa(pct) + '٪';
    progressFill.style.width = pct + '%';
    progressTrack.classList.toggle('indeterminate', indeterminate);
    progressTrack.classList.toggle('processing', state === 'processing');
    progressTrack.setAttribute('aria-valuenow', String(pct));
    progressTrack.setAttribute('aria-valuetext', label);
    progressNote.textContent = note;
  };
  let sending = false;
  let finished = false;
  let shownPct = 0;
  let ticker = null;
  const stopTicker = () => { if (ticker) { clearInterval(ticker); ticker = null; } };
  const paintPct = (pct, opts = {}) => paintProgress({pct: Math.floor(pct), ...opts});
  // Phase 1 (upload) uses real bytes, mapped to 4–44%. Phase 2 glides smoothly
  // toward 92% while the server works. Only a real success sets 100%.
  const glideToServerDone = (label = 'در حال ثبت رسید در سرور…', note = 'بارگذاری کامل شد؛ نتیجه در حال ثبت است.') => {
    stopTicker();
    ticker = setInterval(() => {
      if (finished) { stopTicker(); return; }
      const gap = 92 - shownPct;
      if (gap <= 0.4) { shownPct = 92; paintPct(shownPct, {label, note, state: 'processing'}); stopTicker(); return; }
      shownPct += Math.max(0.3, gap * 0.045);
      if (shownPct > 92) shownPct = 92;
      paintPct(shownPct, {label, note, state: 'processing'});
    }, 150);
  };
  const cancelBtn = btn('لغو فاکتور', async () => {
    if (sending) return;
    if (!await confirmDialog({title: 'لغو فاکتور', text: 'فاکتور لغو شود؟ سهم کیف پول برمی‌گردد.', confirmText: 'بله'})) return;
    await api(`invoices/${inv.id}/cancel`, 'POST'); reload('shop');
  }, 'alt', 'x');
  const submit = btn('ارسال رسید برای بررسی', async () => {
    if (sending) return;
    if (!file.files[0] && !text.value.trim()) throw new Error('عکس یا متن رسید را وارد کنید.');
    const f = new FormData();
    if (file.files[0]) f.append('image', file.files[0]);
    f.append('text', text.value);
    sending = true;
    finished = false;
    shownPct = 4;
    cancelBtn.disabled = true;
    cancelBtn.setAttribute('aria-disabled', 'true');
    setPickEnabled(false);
    stopTicker();
    if (file.files[0]) {
      paintPct(shownPct, {label: 'آماده‌سازی تصویر رسید…', note: 'بارگذاری فایل آغاز می‌شود.'});
    } else {
      paintPct(shownPct, {label: 'در حال ارسال رسید…', note: 'در حال ثبت رسید در سرور.', state: 'processing'});
      glideToServerDone('در حال ثبت رسید در سرور…', 'در حال ارسال متن رسید به سرور.');
    }
    try {
      await apiUpload(`invoices/${inv.id}/receipt`, f, ev => {
        if (finished) return;
        if (ev.phase === 'upload') {
          const ratio = Math.max(0, Math.min(1, ev.total ? ev.loaded / ev.total : 0));
          shownPct = Math.max(shownPct, 4 + ratio * 40);
          paintPct(shownPct, {label: 'در حال ارسال تصویر رسید…',
            note: `${fa(Math.round(ev.loaded / 1024))} از ${fa(Math.round(ev.total / 1024))} کیلوبایت`});
        } else if (!ticker) {
          shownPct = Math.max(shownPct, 44);
          paintPct(shownPct, {label: 'در حال ثبت رسید در سرور…', note: 'بارگذاری کامل شد؛ نتیجه در حال ثبت است.', state: 'processing'});
          glideToServerDone();
        }
      });
    } catch (x) {
      finished = true;
      stopTicker();
      paintPct(shownPct, {label: 'ارسال ناموفق بود', note: x.message || String(x), state: 'failed'});
      sending = false;
      cancelBtn.disabled = false;
      cancelBtn.removeAttribute('aria-disabled');
      setPickEnabled(true);
      throw x;
    }
    finished = true;
    stopTicker();
    shownPct = 100;
    paintProgress({pct: 100, label: 'رسید ارسال شد.', note: 'نتیجه در ربات اطلاع داده می‌شود.', state: 'done'});
    toast('رسید ارسال شد. نتیجه در ربات اطلاع داده می‌شود.', 'ok');
    await new Promise(resolve => setTimeout(resolve, 900));
    reload(me.role === 'coach' ? 'account' : 'orders');
  }, '', 'upload');
  m.append(c, card(T('h4', 'ارسال رسید'),
    T('p', 'عکس رسید را انتخاب کنید یا متن رسید را بنویسید.', 'muted small'),
    file, pickBtn, selectedBox, text, progressBox, submit,
    el('div', {className: 'btnrow'}, cancelBtn)));
}

function shopSection(icon, title, subtitle, productCards) {
  return el('section', {className: 'shop-section'}, el('h2', {}, ico(icon), T('span', title)),
    subtitle ? T('p', subtitle, 'muted') : null, ...productCards);
}

function productCard({icon, title, desc, price, cta, onBuy}) {
  return el('div', {className: 'item'}, el('span', {className: 'stat-ic'}, ico(icon)),
    el('div', {className: 'grow'}, T('div', title, 'nm'), desc ? T('div', desc, 'meta') : null, T('div', money(price), 'price')),
    btn(cta, onBuy, 'sm'));
}

async function buildShop(m) {
  const s = await api('shop');
  if (me.role === 'coach' || s.wallet > 0) {
    m.append(card(el('div', {className: 'row between'},
      el('div', {className: 'grow'}, T('span', 'موجودی کیف پول', 'muted small'), T('div', money(s.wallet), 'plan-name')),
      T('span', `اعتبار برنامه: ${fa((me.credits || {}).remaining || 0)}`, 'tag'))));
  }
  const openCheckout = (body, title, price) => show(PAGES.checkout({...body, title, price}), true);
  if (me.subscriptionActive || me.demoActive) {
    m.append(card(subStatus()));
  } else if (me.subscription) {
    m.append(card(subStatus('muted', {expiredSuffix: '؛ برای تمدید یکی از طرح‌ها را بخرید.'})));
  } else {
    m.append(card(T('p', 'اشتراک فعال ندارید؛ برای دسترسی به همه‌ی امکانات یکی از طرح‌ها را بخرید.', 'muted small')));
  }
  const subs = s.subscriptions || [];
  const subDesc = p => p.plan === 'YEARLY' ? '۳۶۵ روز دسترسی · ۱۵ اعتبار ساخت برنامه' : '۳۰ روز دسترسی · ۱۵ اعتبار ساخت برنامه';
  if (subs.length) {
    m.append(shopSection('star', 'اشتراک مربی', 'دسترسی به همه‌ی امکانات مربی؛ یکی از طرح‌ها را انتخاب کنید.',
      subs.map(p => productCard({icon: 'star', title: p.title, desc: subDesc(p), price: p.price, cta: 'خرید',
        onBuy: () => openCheckout({plan: p.plan, product_id: p.id, use_wallet: true}, p.title, p.price)}))));
  } else {
    m.append(card(T('p', 'فعلاً محصول اشتراک فعالی برای خرید وجود ندارد؛ کمی بعد دوباره تلاش کنید.', 'muted small')));
  }
  const creditsSection = shopSection('box', 'بسته‌های اعتبار', 'اعتبار جداگانه برای ساخت و ویرایش برنامه؛ بدون اشتراک هم قابل خرید است.',
    s.packages.map(p => productCard({icon: 'bolt', title: p.title, desc: `${fa(p.credits)} اعتبار ساخت برنامه`, price: p.price, cta: 'خرید',
      onBuy: () => openCheckout({product_id: p.id, use_wallet: true}, p.title, p.price)})));
  creditsSection.id = 'credit-packages';
  m.append(creditsSection);
  m.append(details('قواعد خرید و اعتبار', 'info', false,
    T('p', s.rules, 'small'), T('p', s.walletRules, 'muted'), T('p', s.referralRules, 'muted'), T('p', s.retention, 'muted')));
}

function buildCheckout(params) {
  const st = {...params, discount_code: '', referral_code: me.activeReferralCode || '', use_wallet: params.use_wallet !== false};
  let quote = null;
  return {
    title: 'تسویه‌ی خرید', tab: '', subtitle: params.title,
    build: async m => {
      const summary = card(T('h3', params.title),
        el('div', {className: 'list'},
          el('div', {className: 'checkout-row'}, T('span', 'قیمت اصلی'), T('span', money(params.price)))));
      const dcInput = el('input', {placeholder: 'کد تخفیف (اختیاری)', dir: 'ltr', maxLength: 24});
      const rfInput = el('input', {placeholder: 'کد معرف (اختیاری)', dir: 'ltr', maxLength: 24, value: me.activeReferralCode || ''});
      const walletToggle = el('input', {type: 'checkbox', checked: st.use_wallet});
      const walletRow = el('label', {className: 'check'},
        walletToggle, el('span', {}, `استفاده از موجودی کیف پول (${money(me.wallet || 0)})`));
      const breakdown = el('div');
      const applyBtn = btn('محاسبه‌ی مبلغ نهایی', async () => {
        st.discount_code = dcInput.value.trim();
        st.referral_code = rfInput.value.trim();
        st.use_wallet = walletToggle.checked;
        await refreshQuote();
      }, 'alt', 'refresh');
      async function refreshQuote() {
        breakdown.replaceChildren(SKELETON());
        try {
          const body = {use_wallet: st.use_wallet};
          if (st.plan) body.plan = st.plan;
          if (st.product_id) body.product_id = st.product_id;
          if (st.discount_code) body.discount_code = st.discount_code;
          if (st.referral_code) body.referral_code = st.referral_code;
          quote = await api('checkout/quote', 'POST', body);
          breakdown.replaceChildren(el('div', {className: 'list'},
            el('div', {className: 'checkout-row'}, iclab('receipt', 'قیمت اصلی'), T('span', money(quote.price))),
            el('div', {className: 'checkout-row'}, iclab('ticket', 'تخفیف کد'), T('span', quote.discount_amount ? '− ' + money(quote.discount_amount) : 'بدون تخفیف')),
            el('div', {className: 'checkout-row'}, iclab('wallet', 'کسر از کیف پول'), T('span', quote.wallet_used ? '− ' + money(quote.wallet_used) : 'بدون کسر')),
            el('div', {className: 'checkout-row total'}, iclab('card', 'قابل پرداخت با کارت'), T('span', money(quote.payable))),
            quote.referral ? el('div', {className: 'checkout-row'}, iclab('gift', 'پاداش شما پس از تأیید پرداخت'),
              T('span', money(quote.referral_reward), 'plus')) : null,
            quote.referral ? T('p', `کد معرف ${quote.referral.code} معتبر است؛ پاداش فقط پس از تأیید پرداخت اضافه می‌شود.`, 'muted small') : null));
        } catch (x) {
          quote = null;
          breakdown.replaceChildren(el('div', {className: 'error-box'}, x.message || String(x)));
        }
      }
      walletToggle.onchange = () => { st.use_wallet = walletToggle.checked; refreshQuote(); };
      const readInputs = () => {
        st.discount_code = dcInput.value.trim();
        st.referral_code = rfInput.value.trim();
        st.use_wallet = walletToggle.checked;
      };
      dcInput.oninput = rfInput.oninput = () => { quote = null; };   // the shown total is now stale
      const payBtn = btn('ثبت سفارش و صدور فاکتور', async () => {
        readInputs();
        if (!quote) {   // codes changed: show the new total first, never invoice an unseen amount
          await refreshQuote();
          if (!quote) throw new Error('لطفاً ابتدا خطاهای کدها را برطرف کنید.');
          toast('مبلغ به‌روز شد؛ بررسی کنید و دوباره ثبت را بزنید.'); return;
        }
        const body = {use_wallet: st.use_wallet};
        if (st.plan) body.plan = st.plan;
        if (st.product_id) body.product_id = st.product_id;
        if (st.discount_code) body.discount_code = st.discount_code;
        if (st.referral_code) body.referral_code = st.referral_code;
        const inv = await api('invoices', 'POST', body);
        await refreshMe();
        if (inv.statusKey === 'APPROVED') {
          toast('پرداخت کامل از کیف پول انجام شد و محصول فعال شد.', 'ok');
          show(PAGES.orders(), false); return;
        }
        show(PAGES.invoice(inv), true);
      }, '', 'check');
      m.append(summary, card(el('h3', {}, ico('ticket'), 'کد تخفیف و کد معرف'),
        T('label', 'کد تخفیف'), dcInput, T('label', 'کد معرف'), rfInput,
        T('p', 'کد تخفیف، کیف پول و کد معرف با هم قابل استفاده‌اند. پاداش معرف فقط پس از تأیید پرداخت پرداخت می‌شود.', 'muted small'),
        walletRow, applyBtn, el('div', {className: 'hr'}), breakdown, payBtn));
      await refreshQuote();
    },
  };
}

async function buildOrders(m) {
  const rows = await api('invoices');
  if (!rows.length) { m.append(card(EMPTY('هنوز سفارشی ندارید.', 'receipt', btn('خرید', () => route('shop'), '', 'cart')))); return; }
  rows.forEach(i => m.append(invoiceCard(i)));
}

/* ------------------------------------------------------------------ referral */
async function buildReferralPage(m, frame, forCoach) {
  if (forCoach) {
    const d = await api('referral');
    m.append(card(el('h3', {}, ico('gift'), 'کد شخصی و معرف شما'), T('p', 'این کد دائمی است و هرگز تغییر نمی‌کند؛ هم شناسه‌ی عمومی شماست و هم دیگران می‌توانند آن را به‌عنوان کد معرف هنگام خرید وارد کنند.', 'muted small'), T('p', d.rules, 'muted small'),
      el('div', {className: 'row'}, el('input', {value: d.code, readOnly: true, dir: 'ltr', className: 'code'}),
        btn('کپی کد', () => copyText(d.code, 'کد معرف کپی شد'), 'alt', 'copy')),
      el('input', {value: d.link, readOnly: true, dir: 'ltr'}),
      el('div', {className: 'btnrow'}, btn('کپی لینک', () => copyText(d.link, 'لینک کپی شد'), '', 'copy'),
        btn('اشتراک در تلگرام', () => shareUrl(d.link), 'alt', 'link'))));
    m.append(card(el('h3', {}, ico('chart'), 'وضعیت معرفی‌ها'),
      el('div', {className: 'grid'},
        el('div', {className: 'stat'}, T('div', fa(d.qualified), 'n'), T('div', 'معرفی موفق', 'l')),
        el('div', {className: 'stat'}, T('div', fa(d.referrals.length), 'n'), T('div', 'کل معرفی‌ها', 'l'))),
      T('h4', 'پاداش پلکانی معرف'),
      ...d.tiers.map(t => T('p', `معرفی ${t.n === '3+' ? 'سوم و هر معرفی بعدی (بدون محدودیت تعداد)' : (t.n === 1 ? 'اول' : 'دوم')}: ${money(t.amount)} برای معرف`, 'small')),
      T('p', 'خریدار معرفی‌شده همیشه ۱۰۰٬۰۰۰ تومان می‌گیرد (بدون افزایش پلکانی).', 'small'),
      T('p', 'کد فقط هنگام خرید وارد می‌شود و پاداش پس از تأیید پرداخت است.', 'muted small')));
    const listCard = card(el('h3', {}, ico('users'), 'فهرست معرفی‌ها'));
    if (!d.referrals.length) listCard.append(T('p', 'هنوز معرفی موفقی ندارید.', 'muted'));
    else d.referrals.forEach(r => listCard.append(el('div', {className: 'line'},
      el('span', {}, r.name, T('span', ` · ${r.created}`, 'muted small')),
      el('span', {}, T('span', REFERRAL_STATUS[r.status] || r.status, 'tag ' + STATUS_TAG(r.status)),
        r.reward ? T('span', ' ' + money(r.reward), 'small') : null))));
    m.append(listCard);
  } else {
    const shop = await api('shop');
    if (me.personal_code) m.append(card(el('h3', {}, ico('gift'), 'کد شخصی دائمی شما'),
      T('p', 'این کد دائمی است و هرگز تغییر نمی‌کند. هنگام خرید، دیگران می‌توانند این کد را به‌عنوان معرف وارد کنند.', 'muted small'),
      el('div', {className: 'row'}, el('input', {value: me.personal_code, readOnly: true, dir: 'ltr', className: 'code'}),
        btn('کپی کد', () => copyText(me.personal_code, 'کد شما کپی شد'), 'alt', 'copy'))));
    const st = await api('referral/status');
    if (st.status === 'REWARDED') {
      m.append(card(el('h3', {}, ico('gift'), 'کد معرف'), T('p', `پاداش ${money(st.reward || 100000)} به کیف پول شما اضافه شد.`),
        st.referrer ? T('p', `معرف: ${st.referrer}`, 'muted small') : null));
    } else if (st.status === 'REVERSED') {
      m.append(card(el('h3', {}, ico('gift'), 'کد معرف'), T('p', 'این معرفی برگشت خورده است.')));
    } else {
      m.append(card(el('h3', {}, ico('gift'), 'کد معرف'), T('p', 'کد معرف را هنگام خرید و در صفحه‌ی تسویه وارد کنید.'),
        T('p', 'پس از تأیید پرداخت، شما ۱۰۰٬۰۰۰ تومان به کیف پول می‌گیرید و معرف‌تان پاداش پلکانی می‌گیرد. ' +
          'واردکردن کد به‌تنهایی هیچ پاداشی نمی‌سازد.', 'muted small'),
        el('div', {className: 'btnrow'}, btn('رفتن به خرید', () => route('shop'), '', 'cart'))));
    }
    m.append(card(el('h3', {}, ico('info'), 'قواعد معرفی'), T('p', shop.referralRules, 'muted small')));
  }
}

/* ------------------------------------------------------------------ exercise preview & picker */
function openExercisePreview(ex) {
  openSheet(async (body, close) => {
    const loading = SKELETON(); body.replaceChildren(loading);
    try {
      const d = await api(`exercises/${ex.id}`);
      const wrap = el('div', {}, T('h3', d.name), el('div', {className: 'row'},
        T('span', d.group, 'tag'), d.equipment ? T('span', d.equipment, 'tag info') : null));
      const media = d.media || [];
      if (!media.length) {
        wrap.append(el('div', {className: 'preview-empty'}, 'برای این حرکت هنوز رسانه (GIF، ویدئو یا تصویر) ثبت نشده است.'));
      }
      for (const kind of media) {
        if (kind === 'url') {
          if (d.video_url) wrap.append(el('div', {className: 'btnrow'}, btn('مشاهده ویدئو', () => window.open(d.video_url, '_blank'), 'alt', 'play')));
          else wrap.append(T('p', 'لینک ویدئو در دسترس نیست.', 'muted small'));
          continue;
        }
        const box = el('div', {}, el('p', {className: 'iclab muted small'}, ico(MEDIA_ICON_NAMES[kind] || 'image'), T('span', kind.toUpperCase())));
        try {
          const url = await apiBlob(`exercises/${d.id}/media/${kind}`);
          box.append(kind === 'mp4'
            ? el('video', {src: url, controls: true, playsInline: true, className: 'preview-media'})
            : el('img', {src: url, alt: d.name, className: 'preview-media'}));
        } catch (_) {
          box.append(el('div', {className: 'preview-empty'}, 'فایل این رسانه در دسترس نیست.'));
        }
        wrap.append(box);
      }
      if (d.instructions && Array.from(d.instructions).some(c => c >= '\u0600')) {
        wrap.append(T('h4', 'مراحل اجرا'), ...d.instructions.split('\n').map(l => T('p', l, 'small')));
      }
      body.replaceChildren(wrap);
    } catch (x) {
      body.replaceChildren(el('div', {className: 'error-box'}, x.message || String(x)));
    }
  });
}

function openExercisePicker(onConfirm) {
  openSheet(async (body, close) => {
    const selected = new Map(); // id -> exercise
    let groups = [];
    function setPlusState(btn, on) {
      btn.classList.toggle('selected', !!on);
      const label = on ? 'انتخاب شده (برای حذف کلیک کنید)' : 'افزودن حرکت';
      btn.title = label;
      btn.setAttribute('aria-label', label);
      btn.replaceChildren(ico(on ? 'check' : 'plus'));
    }
    let group = '';
    let searchTimer;
    const cats = el('div', {className: 'scroll-x'});
    const input = el('input', {placeholder: 'جستجوی نام حرکت (اختیاری)'});
    const results = el('div', {className: 'picker-results'});
    const confirmBtn = btn('تأیید و ادامه', () => {}, 'wide', 'check');
    confirmBtn.disabled = true;
    function updateConfirm() {
      const n = selected.size;
      confirmBtn.disabled = n === 0;
      const label = confirmBtn.querySelector('.btn-label');
      if (label) label.textContent = n ? `تأیید ${fa(n)} حرکت و ادامه` : 'تأیید و ادامه';
    }
    function drawCats(active) {
      cats.replaceChildren(
        el('button', {type: 'button', className: active === '' ? 'on' : '', textContent: 'همه', onclick: () => { group = ''; drawCats(''); load(); }}),
        ...groups.map(g => el('button', {type: 'button', className: active === g ? 'on' : '', textContent: g,
          onclick: () => { group = g; drawCats(g); load(); }})));
    }
    const PAGE = 30;
    let shown = [], total = 0;
    function exerciseRow(ex) {
      const row = el('div', {className: 'exrow'},
        el('div', {className: 'grow'}, el('div', {className: 'exname'}, el('span', {}, ex.name), (ex.media || []).length ? mediaIcons(ex.media) : null),
          T('div', `${ex.group}${ex.equipment ? ' · ' + ex.equipment : ''}`, 'exmeta')));
      if ((ex.media || []).length) row.append(iconBtn('eye', 'پیش‌نمایش حرکت', () => openExercisePreview(ex)));
      const plus = iconBtn('plus', 'افزودن حرکت', () => {
        const now = !selected.has(ex.id);
        if (now) selected.set(ex.id, ex); else selected.delete(ex.id);
        setPlusState(plus, now);
        updateConfirm();
      }, 'iconbtn picker-plus');
      setPlusState(plus, selected.has(ex.id));
      row.append(plus);
      return row;
    }
    function paint(d, append) {
      shown = append ? shown.concat(d.items) : d.items;
      total = d.total;
      if (!groups.length && d.groups) { groups = d.groups; drawCats(group); }
      if (!shown.length) { results.replaceChildren(EMPTY('حرکتی با این فیلتر پیدا نشد.', 'search')); return; }
      results.replaceChildren(...shown.map(exerciseRow));
      if (shown.length < total) results.append(btn(`نمایش بیشتر (${fa(total - shown.length)})`, () => load(true), 'alt'));
    }
    const fetchPage = latest(async append => {
      const q = new URLSearchParams({limit: String(PAGE), offset: String(append ? shown.length : 0)});
      if (group) q.set('group', group);
      if (input.value.trim()) q.set('q', input.value.trim());
      return api('exercises?' + q.toString());
    }, paint);
    async function load(append = false) {
      if (append !== true) { append = false; results.replaceChildren(SKELETON()); }
      try { await fetchPage(append); }
      catch (x) { results.replaceChildren(el('div', {className: 'error-box'}, x.message || String(x))); }
    }
    input.oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => load(), 260); };
    confirmBtn.onclick = () => {
      if (!selected.size) return;
      onConfirm(Array.from(selected.values()));
      close();
    };
    body.append(T('h3', 'انتخاب حرکت از کتابخانه'), T('p', 'چند حرکت را پیاپی انتخاب کنید، سپس «تأیید» را بزنید.', 'muted small'),
      input, cats, results);
    // Sticky confirmation footer (mobile-friendly)
    const sheet = body.parentElement;
    if (sheet) {
      sheet.classList.add('picker-sheet');
      const footer = el('div', {className: 'picker-footer'});
      footer.append(confirmBtn);
      sheet.append(footer);
    }
    updateConfirm();
    const first = await api('exercises?limit=1').catch(() => null);
    if (first && first.groups) { groups = first.groups; drawCats(group); }
    await load();
  });
}

/* ------------------------------------------------------------------ plan table / view / editor */
async function openPlanLinkModal(p, refresh) {
  // One simple confirmation, then the link is created (or the valid link is reused) at once.
  if (!await confirmDialog({
    title: 'ارسال برنامه',
    text: `برنامه «${p.title}» برای ورزشکار ارسال شود؟`,
    confirmText: 'ادامه',
  })) return;
  let link;
  try {
    link = await api(`plans/${p.id}/link`, 'POST');
  } catch (x) {
    toast(x.message || String(x), 'bad');
    return;
  }
  openSheet((body, close) => {
    const input = el('input', {value: link.url, readOnly: true, dir: 'ltr'});
    body.append(
      el('h3', {}, ico('upload'), 'ارسال برنامه'),
      T('p', `برنامه «${p.title}» · فعال تا ${link.until}`, 'muted small'),
      card(T('h4', 'لینک برنامه آماده است'), input,
        el('div', {className: 'btnrow'},
          btn('کپی لینک', () => copyText(link.url, 'لینک کپی شد'), '', 'copy'),
          btn('ارسال در تلگرام', () => shareUrl(link.url), 'alt', 'link'))),
      btn('لغو لینک', async () => {
        if (!await confirmDialog({title: 'لغو لینک', text: 'لینک لغو شود؟ صفحه‌ی ورزشکار دیگر باز نمی‌شود.', confirmText: 'لغو لینک', danger: true})) return;
        await api(`plans/${p.id}/link`, 'DELETE'); close(); refresh();
      }, 'sm danger-text', 'ban'));
  });
}
async function deletePlanFlow(p, refresh) {
  if (!await confirmDialog({title: 'حذف برنامه', text: 'برنامه و لینک آن همان لحظه حذف می‌شود، صفحه‌ی ورزشکار بسته می‌شود و اعتبار مصرف‌شده برنمی‌گردد. ادامه می‌دهید؟', confirmText: 'حذف کامل', danger: true})) return;
  await api(`plans/${p.id}`, 'DELETE'); toast('برنامه حذف شد.', 'ok'); refresh();
}
/* No credit: keep the editor and its typed data, or open the shop at credit packages. */
async function promptInsufficientCredits() {
  const buy = await confirmDialog({
    title: 'اعتبار کافی نیست',
    text: `برای ذخیره‌ی این برنامه به ۱ اعتبار نیاز دارید.\nاعتبار باقی‌مانده‌ی شما: ${fa((me.credits || {}).remaining || 0)}\nبرنامه ذخیره نشد و اطلاعات واردشده حفظ می‌شود.`,
    confirmText: 'خرید اعتبار',
    cancelText: 'نه',
  });
  if (!buy) return;
  pendingCreditsScroll = true;
  show(PAGES.shop(), true);
}
async function openEditConfirm(p) {
  if (!await confirmDialog({title: 'ویرایش برنامه — ۱ اعتبار',
    text: 'برای ویرایش برنامه‌ی ذخیره‌شده ۱ اعتبار مصرف می‌شود.\nاگر ویرایش لغو شود، ناموفق باشد یا ذخیره نشود، اعتباری کم نمی‌شود.\nاعتبار باقی‌مانده‌ی شما: ' + fa((me.credits || {}).remaining || 0),
    confirmText: 'بله، ویرایش کن (۱ اعتبار)'})) return;
  const full = await api(`plans/${p.id}`);
  const editId = 'e' + Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
  show(buildPlanEditor(full, 'edit', p.id, editId), true);
}
async function openCopyFlow(p) {
  const full = await api(`plans/${p.id}`);
  show(buildPlanEditor({...full, title: full.title + ' (کپی)'}, 'copy', p.id, null), true);
}
async function exportPlan(p, kind) {
  await api(`plans/${p.id}/${kind}`, 'POST');
  toast(kind === 'txt' ? 'متن برنامه به چت ربات ارسال شد.' : 'فایل به چت ربات شما ارسال شد.', 'ok');
}

function planRowActions(p, refresh) {
  const more = () => openSheet((body, close) => {
    const act = (label, fn, iconName, cls = 'alt') => btn(label, async () => { close(); await fn(); }, cls, iconName);
    body.append(T('h3', p.title),
      act('کپی برنامه', () => openCopyFlow(p), 'copy'),
      act('ارسال برنامه', () => openPlanLinkModal(p, refresh), 'upload'),
      act('حذف برنامه', () => deletePlanFlow(p, refresh), 'trash', 'danger-text'));
  });
  return el('div', {className: 'btnrow'},
    btn('مشاهده و خروجی', () => show(PAGES.plan(p), true), 'sm ghost', 'eye'),
    btn('ویرایش', () => openEditConfirm(p), 'sm alt', 'edit'),
    el('button', {type: 'button', className: 'iconbtn', textContent: '⋯', title: 'گزینه‌های بیشتر', 'aria-label': 'گزینه‌های بیشتر', onclick: more}));
}

const NUTR_GOALS = {fat_loss: 'کاهش چربی', muscle_gain: 'افزایش حجم عضلانی', maintenance: 'تثبیت وزن',
  performance: 'عملکرد ورزشی', health: 'سلامت و تناسب'};
const toNum = v => {
  const x = Number(String(v ?? '').replace(/[۰-۹٠-٩]/g, d => d.charCodeAt(0) & 15).replace(/[^\d.-]/g, ''));
  return isFinite(x) ? x : 0;
};
const nv = v => (v === null || v === undefined ? '' : v);
const fmtNum = v => (v === null || v === undefined || v === '' ? '—' : faText(String(v)));
function nutritionState(n) {
  return {
    title: n?.title || '', goal: n?.goal || '',
    daily_calories: nv(n?.daily_calories), protein_g: nv(n?.protein_g), carbs_g: nv(n?.carbs_g),
    fat_g: nv(n?.fat_g), fiber_g: nv(n?.fiber_g), water_ml: nv(n?.water_ml),
    guidelines: n?.guidelines || '', allergies: n?.allergies || '', supplements: n?.supplements || '',
    meals: (n?.meals || []).map(m => ({
      title: m.title || '', time: m.time || '', notes: m.notes || '',
      target_calories: nv(m.target_calories), target_protein_g: nv(m.target_protein_g),
      target_carbs_g: nv(m.target_carbs_g), target_fat_g: nv(m.target_fat_g),
      items: (m.items || []).map(i => ({
        food_name: i.food_name || '', amount: i.amount || '', calories: nv(i.calories),
        protein_g: nv(i.protein_g), carbs_g: nv(i.carbs_g), fat_g: nv(i.fat_g),
        substitute: i.substitute || '', notes: i.notes || '',
      })),
    })),
  };
}
const emptyMeal = () => ({title: '', time: '', notes: '', target_calories: '', target_protein_g: '',
  target_carbs_g: '', target_fat_g: '', items: []});
const emptyFood = () => ({food_name: '', amount: '', calories: '', protein_g: '', carbs_g: '', fat_g: '',
  substitute: '', notes: ''});
const mealHasData = m => m.items.some(i => i.food_name.trim()) || m.title.trim() || m.time.trim() || m.notes.trim()
  || ['target_calories', 'target_protein_g', 'target_carbs_g', 'target_fat_g'].some(k => m[k] !== '' && m[k] != null);
function hasNutritionData(n) {
  if (!n) return false;
  if (['title', 'goal', 'daily_calories', 'protein_g', 'carbs_g', 'fat_g', 'fiber_g', 'water_ml',
       'guidelines', 'allergies', 'supplements'].some(k => n[k] !== '' && n[k] != null && String(n[k]).trim() !== '')) return true;
  return n.meals.some(mealHasData);
}
function nutritionPayload(n) {
  if (!hasNutritionData(n)) return null;
  return {
    title: n.title, goal: n.goal, daily_calories: n.daily_calories, protein_g: n.protein_g,
    carbs_g: n.carbs_g, fat_g: n.fat_g, fiber_g: n.fiber_g, water_ml: n.water_ml,
    guidelines: n.guidelines, allergies: n.allergies, supplements: n.supplements,
    meals: n.meals.filter(mealHasData).map(m => ({
      title: m.title, time: m.time, notes: m.notes, target_calories: m.target_calories,
      target_protein_g: m.target_protein_g, target_carbs_g: m.target_carbs_g, target_fat_g: m.target_fat_g,
      items: m.items.filter(i => i.food_name.trim()).map(i => ({
        food_name: i.food_name, amount: i.amount, calories: i.calories, protein_g: i.protein_g,
        carbs_g: i.carbs_g, fat_g: i.fat_g, substitute: i.substitute, notes: i.notes,
      })),
    })),
  };
}
function nutritionTotals(n) {
  const t = {calories: 0, protein_g: 0, carbs_g: 0, fat_g: 0};
  (n?.meals || []).forEach(m => (m.items || []).forEach(i => {
    t.calories += toNum(i.calories); t.protein_g += toNum(i.protein_g);
    t.carbs_g += toNum(i.carbs_g); t.fat_g += toNum(i.fat_g);
  }));
  return t;
}
function nutritionCard(n) {
  const t = n.totals || nutritionTotals(n);
  const c = card(el('h3', {}, ico('food'), T('span', n.title || 'برنامه‌ی غذایی')),
    n.goal_label ? T('span', n.goal_label, 'tag ok') : null);
  const rows = [];
  const target = (label, value, unit = '') => value != null && value !== ''
    ? `${label}: ${fmtNum(value)}${unit}` : null;
  const tLine = [target('کالری هدف', n.daily_calories), target('پروتئین', n.protein_g, ' گرم'),
    target('کربوهیدرات', n.carbs_g, ' گرم'), target('چربی', n.fat_g, ' گرم'),
    target('فیبر', n.fiber_g, ' گرم'), target('آب', n.water_ml, ' میلی‌لیتر')].filter(Boolean);
  if (tLine.length) rows.push(T('p', tLine.join(' · '), 'muted small'));
  rows.push(T('p', `جمع اقلام: ${fa(t.calories)} کالری · ${fmtNum(t.protein_g)} گرم پروتئین · ${fmtNum(t.carbs_g)} گرم کربوهیدرات · ${fmtNum(t.fat_g)} گرم چربی`, 'small'));
  if (n.guidelines) rows.push(T('p', n.guidelines, 'small pre'));
  if (n.allergies) rows.push(T('p', `حساسیت‌ها و محدودیت‌ها: ${n.allergies}`, 'muted small pre'));
  if (n.supplements) rows.push(T('p', `مکمل‌ها: ${n.supplements}`, 'muted small pre'));
  c.append(...rows);
  (n.meals || []).forEach((m, mi) => {
    const meal = el('div', {className: 'meal-view'},
      el('div', {className: 'row between'},
        T('strong', `${fa(mi + 1)}. ${m.title || 'وعده'}`),
        m.time ? T('span', `ساعت ${faText(m.time)}`, 'muted small') : null));
    if (m.notes) meal.append(T('p', m.notes, 'muted small pre'));
    (m.items || []).forEach(i => {
      const bits = [i.amount, i.calories !== null && i.calories !== '' ? `${fmtNum(i.calories)} کالری` : null,
        i.protein_g !== null && i.protein_g !== '' ? `پ ${fmtNum(i.protein_g)}` : null,
        i.carbs_g !== null && i.carbs_g !== '' ? `ک ${fmtNum(i.carbs_g)}` : null,
        i.fat_g !== null && i.fat_g !== '' ? `چ ${fmtNum(i.fat_g)}` : null].filter(Boolean);
      meal.append(el('div', {className: 'line'},
        el('div', {className: 'grow'}, T('div', i.food_name),
          bits.length ? T('div', bits.join(' · '), 'muted small') : null,
          i.substitute ? T('div', `جایگزین: ${i.substitute}`, 'muted small') : null,
          i.notes ? T('div', i.notes, 'muted small') : null)));
    });
    if (m.totals) meal.append(T('p', `جمع وعده: ${fa(m.totals.calories)} کالری · پ ${fmtNum(m.totals.protein_g)} · ک ${fmtNum(m.totals.carbs_g)} · چ ${fmtNum(m.totals.fat_g)}`, 'muted small'));
    c.append(meal);
  });
  if (!n.meals?.length) c.append(T('p', 'هنوز وعده‌ای ثبت نشده است.', 'muted small'));
  return c;
}

function buildPlanEditor(initial = {}, mode = 'new', planId = null, editId = null) {
  const itemOpen = new Map();
  const state = {
    title: initial.title || '', notes: initial.notes || '',
    copy_from: mode === 'copy' ? planId : null,
    edit_id: editId || ('e' + Date.now().toString(36) + Math.random().toString(36).slice(2, 10)),
    request_id: 'r' + Date.now().toString(36) + Math.random().toString(36).slice(2, 10),
    sessions: (initial.sessionsData && initial.sessionsData.length ? initial.sessionsData : [{title: '', notes: '', items: []}])
      .map(s => ({title: s.title || '', notes: s.notes || '',
        items: (s.items || []).map(it => ({id: it.exercise_id, name: it.name, sets: it.sets ?? '', reps: it.reps ?? '',
          rest: it.rest ?? '', notes: it.notes ?? ''}))})),
    nutrition: nutritionState(initial.nutrition),
  };
  const initialState = JSON.stringify([state.title, state.notes, state.sessions, state.nutrition]);
  const isDirty = () => JSON.stringify([state.title, state.notes, state.sessions, state.nutrition]) !== initialState;
  const itemSummary = it => {
    const parts = [];
    if (it.sets) parts.push(`${fa(it.sets)} ست`);
    if (it.reps) parts.push(`${faText(it.reps)} تکرار`);
    if (it.rest) parts.push(`${fa(it.rest)} ثانیه استراحت`);
    return parts.length ? parts.join(' · ') : 'ست، تکرار و استراحت ثبت نشده';
  };
  return {
    title: mode === 'edit' ? 'ویرایش برنامه' : mode === 'copy' ? 'کپی برنامه' : 'ساخت برنامه‌ی جدید',
    tab: mode === 'new' ? 'new' : 'plans',
    subtitle: mode === 'edit' ? 'ویرایش موفق = ۱ اعتبار' : 'ذخیره = ۱ اعتبار',
    build: m => {
      m.classList.add('editor-page');
      leaveGuard = isDirty;
      const title = el('input', {placeholder: 'نام برنامه', maxLength: 120, value: state.title});
      title.oninput = () => state.title = title.value;
      const pnotes = el('textarea', {placeholder: 'توضیحات برنامه (اختیاری)', maxLength: 1000});
      pnotes.value = state.notes; pnotes.oninput = () => state.notes = pnotes.value;
      m.append(card(el('h3', {}, ico('clipboard'), 'مشخصات برنامه'), title, pnotes,
        T('p', mode === 'edit' ? 'ویرایش تمرین و تغذیه با هم، فقط یک بار ۱ اعتبار مصرف می‌کند.'
          : 'تمرین و تغذیه در یک برنامه ذخیره می‌شوند و فقط ۱ اعتبار مصرف می‌شود.', 'muted')));
      // section switch: workout / nutrition
      const secTabs = el('div', {className: 'plan-sec-tabs', role: 'tablist', 'aria-label': 'نوع برنامه'});
      const workoutPane = el('div', {className: 'editor-pane'});
      const nutritionPane = el('div', {className: 'editor-pane'});
      let section = 'workout';
      const wTab = el('button', {type: 'button', className: 'plan-sec-tab on', role: 'tab'}, 'برنامه‌ی تمرینی');
      const nTab = el('button', {type: 'button', className: 'plan-sec-tab', role: 'tab'}, 'برنامه‌ی غذایی');
      const applySection = () => {
        workoutPane.hidden = section !== 'workout';
        nutritionPane.hidden = section !== 'nutrition';
        wTab.classList.toggle('on', section === 'workout');
        nTab.classList.toggle('on', section === 'nutrition');
        wTab.setAttribute('aria-selected', String(section === 'workout'));
        nTab.setAttribute('aria-selected', String(section === 'nutrition'));
        const wCount = state.sessions.reduce((n, s) => n + s.items.length, 0);
        wTab.textContent = `برنامه‌ی تمرینی (${fa(wCount)})`;
        nTab.textContent = `برنامه‌ی غذایی (${fa(state.nutrition.meals.length)} وعده)`;
      };
      wTab.onclick = () => { section = 'workout'; applySection(); };
      nTab.onclick = () => { section = 'nutrition'; applySection(); };
      secTabs.append(wTab, nTab);

      const sessionsNav = el('div', {className: 'scroll-x editor-sessions'});
      const summaryLine = T('p', '', 'muted small editor-summary');
      const sessionsWrap = el('div', {className: 'page editor-sessions-wrap'});
      const jumpButtons = [];
      const syncSummary = () => {
        const total = state.sessions.reduce((n, s) => n + s.items.length, 0);
        summaryLine.textContent = `${fa(state.sessions.length)} جلسه · ${fa(total)} حرکت`;
        applySection();
      };
      const renderSessions = () => {
        sessionsWrap.replaceChildren();
        sessionsNav.replaceChildren();
        jumpButtons.length = 0;
        if (state.sessions.length > 1) {
          state.sessions.forEach((s, si) => {
            const jump = el('button', {type: 'button', className: 'editor-jump'});
            jump.onclick = () => sessionsWrap.children[si]?.scrollIntoView({behavior: 'smooth', block: 'start'});
            jumpButtons.push(jump);
            sessionsNav.append(jump);
          });
        }
        state.sessions.forEach((s, si) => {
          const st = el('input', {placeholder: `نام جلسه ${fa(si + 1)} (اختیاری)`, maxLength: 80, value: s.title});
          st.oninput = () => s.title = st.value;
          const sn = el('textarea', {placeholder: 'راهنمای جلسه (اختیاری)', maxLength: 1000, rows: 2});
          sn.value = s.notes; sn.oninput = () => s.notes = sn.value;
          const itemsWrap = el('div', {className: 'page ex-list'});
          const search = el('input', {placeholder: 'جستجوی حرکت در این جلسه', className: 'editor-search'});
          let query = '';
          const isOpen = it => itemOpen.has(it) ? itemOpen.get(it) : s.items.length <= 3;
          const toggleAll = btn('بستن همه', () => {
            const openAll = s.items.some(it => !isOpen(it));
            s.items.forEach(it => itemOpen.set(it, openAll));
            renderItems();
          }, 'sm alt');
          const tools = el('div', {className: 'session-tools'}, search, toggleAll);
          const renderItems = () => {
            itemsWrap.replaceChildren();
            const jump = jumpButtons[si];
            if (jump) jump.textContent = `جلسه ${fa(si + 1)} · ${fa(s.items.length)} حرکت`;
            syncSummary();
            const syncToggleAll = () => {
              const allOpen = s.items.length > 0 && s.items.every(isOpen);
              const label = toggleAll.querySelector('.btn-label');
              if (label) label.textContent = allOpen ? 'بستن همه' : 'باز کردن همه';
            };
            tools.hidden = s.items.length < 4;
            if (!s.items.length) { syncToggleAll(); itemsWrap.append(T('p', 'هنوز حرکتی اضافه نشده است.', 'muted')); return; }
            const needle = query.toLowerCase();
            const visible = s.items.map((it, ii) => ({it, ii}))
              .filter(({it}) => !needle || it.name.toLowerCase().includes(needle));
            if (!visible.length) { syncToggleAll(); itemsWrap.append(T('p', 'حرکتی با این نام در این جلسه پیدا نشد.', 'muted')); return; }
            visible.forEach(({it, ii}) => {
              const field = (label, key, props = {}) => {
                const input = el('input', {value: it[key], ...props});
                input.oninput = () => it[key] = input.value;
                return el('label', {}, label, input);
              };
              const notes = el('input', {placeholder: 'توضیح حرکت (اختیاری)', value: it.notes, maxLength: 500}); notes.oninput = () => it.notes = notes.value;
              const meta = el('span', {className: 'ex-meta'});
              const titleEl = el('span', {className: 'ex-title'}, `${fa(ii + 1)}. ${it.name}`);
              const toggle = el('button', {type: 'button', className: 'ex-toggle'});
              toggle.append(titleEl, meta);
              toggle.setAttribute('aria-expanded', 'false');
              const fields = el('div', {className: 'ex-fields'},
                el('div', {className: 'fields'}, field('ست', 'sets', {inputMode: 'numeric'}), field('تکرار', 'reps', {maxLength: 30}),
                  field('استراحت (ثانیه)', 'rest', {inputMode: 'numeric'})),
                notes);
              const applyOpen = open => {
                meta.textContent = itemSummary(it);
                fields.hidden = !open;
                toggle.classList.toggle('open', open);
                toggle.setAttribute('aria-expanded', String(open));
                toggle.title = open ? 'بستن ویرایش حرکت' : 'ویرایش حرکت';
              };
              toggle.onclick = () => {
                itemOpen.set(it, !isOpen(it));
                applyOpen(isOpen(it));
                syncToggleAll();
              };
              applyOpen(isOpen(it));
              const head = el('div', {className: 'ex-head'}, toggle,
                iconBtn('trash', 'حذف حرکت', () => { s.items.splice(ii, 1); itemOpen.delete(it); renderItems(); }, 'iconbtn'));
              itemsWrap.append(el('div', {className: 'item col ex-item'}, head, fields));
            });
            syncToggleAll();
          };
          search.oninput = () => { query = search.value.trim(); renderItems(); };
          renderItems();
          const head = el('div', {className: 'head'}, T('h3', `جلسه ${fa(si + 1)}`),
            btn('افزودن حرکت', () => openExercisePicker(exs => {
              const start = s.items.length;
              exs.forEach(ex => s.items.push({id: ex.id, name: ex.name, sets: '', reps: '', rest: '', notes: ''}));
              if (exs.length) itemOpen.set(s.items[start], true);
              search.value = ''; query = '';
              renderItems();
              const target = itemsWrap.children[start];
              if (target && target.scrollIntoView) requestAnimationFrame(() => target.scrollIntoView({behavior: 'smooth', block: 'nearest'}));
            }), 'sm', 'plus'));
          const box = el('div', {className: 'session'}, head, st, sn, tools, itemsWrap);
          if (state.sessions.length > 1) {
            box.append(btn('حذف جلسه', async () => {
              if (s.items.length && !await confirmDialog({title: 'حذف جلسه', text: 'این جلسه و حرکاتش حذف شود؟', confirmText: 'حذف', danger: true})) return;
              state.sessions.splice(si, 1); renderSessions();
            }, 'sm danger-text', 'trash'));
          }
          sessionsWrap.append(box);
        });
        syncSummary();
      };
      renderSessions();
      const addSessionBtn = btn('افزودن جلسه‌ی تمرین', () => {
        state.sessions.push({title: '', notes: '', items: []}); renderSessions();
        const last = sessionsWrap.children[sessionsWrap.children.length - 1];
        if (last?.scrollIntoView) requestAnimationFrame(() => last.scrollIntoView({behavior: 'smooth', block: 'start'}));
      }, 'wide alt editor-add', 'plus');
      workoutPane.append(summaryLine, sessionsNav, sessionsWrap, addSessionBtn);

      /* ---------- nutrition editor ---------- */
      const nutrTotalsLine = T('p', '', 'muted small');
      const updateTotals = () => {
        const t = nutritionTotals(state.nutrition);
        nutrTotalsLine.textContent = `جمع اقلام: ${fa(Math.round(t.calories))} کالری · ${fmtNum(t.protein_g.toFixed(1))} گرم پروتئین · `
          + `${fmtNum(t.carbs_g.toFixed(1))} گرم کربوهیدرات · ${fmtNum(t.fat_g.toFixed(1))} گرم چربی`;
      };
      const nutrFields = el('div', {className: 'nutr-fields'});
      const nTitle = el('input', {placeholder: 'عنوان برنامه‌ی غذایی (اختیاری)', maxLength: 120, value: state.nutrition.title});
      nTitle.oninput = () => state.nutrition.title = nTitle.value;
      const nGoal = el('select', {});
      nGoal.append(el('option', {value: ''}, 'هدف برنامه (اختیاری)'));
      Object.entries(NUTR_GOALS).forEach(([k, label]) => nGoal.append(el('option', {value: k}, label)));
      nGoal.value = state.nutrition.goal;
      nGoal.onchange = () => state.nutrition.goal = nGoal.value;
      const numInput = (obj, key, placeholder, props = {}) => {
        const input = el('input', {value: obj[key], placeholder, inputMode: 'numeric', ...props});
        input.oninput = () => { obj[key] = input.value; updateTotals(); };
        return input;
      };
      const targetGrid = el('div', {className: 'fields'}, 
        el('label', {}, 'کالری روزانه', numInput(state.nutrition, 'daily_calories', 'مثلاً 2200')),
        el('label', {}, 'پروتئین (گرم)', numInput(state.nutrition, 'protein_g', 'مثلاً 150')),
        el('label', {}, 'کربوهیدرات (گرم)', numInput(state.nutrition, 'carbs_g', 'مثلاً 250')),
        el('label', {}, 'چربی (گرم)', numInput(state.nutrition, 'fat_g', 'مثلاً 70')),
        el('label', {}, 'فیبر (گرم)', numInput(state.nutrition, 'fiber_g', 'اختیاری')),
        el('label', {}, 'آب روزانه (میلی‌لیتر)', numInput(state.nutrition, 'water_ml', 'مثلاً 2500')));
      const nGuidelines = el('textarea', {placeholder: 'نکات و توصیه‌های کلی (اختیاری)', maxLength: 3000, rows: 2});
      nGuidelines.value = state.nutrition.guidelines; nGuidelines.oninput = () => state.nutrition.guidelines = nGuidelines.value;
      const nAllergies = el('textarea', {placeholder: 'حساسیت‌ها و محدودیت‌های غذایی (اختیاری)', maxLength: 1000, rows: 2});
      nAllergies.value = state.nutrition.allergies; nAllergies.oninput = () => state.nutrition.allergies = nAllergies.value;
      const nSupplements = el('textarea', {placeholder: 'مکمل‌ها و زمان مصرف (اختیاری)', maxLength: 1500, rows: 2});
      nSupplements.value = state.nutrition.supplements; nSupplements.oninput = () => state.nutrition.supplements = nSupplements.value;
      nutrFields.append(el('div', {className: 'row'}, nTitle, nGoal), targetGrid, nGuidelines, nAllergies, nSupplements);

      const mealsWrap = el('div', {className: 'nutr-meals'});
      const renderMeals = () => {
        mealsWrap.replaceChildren();
        if (!state.nutrition.meals.length) {
          mealsWrap.append(T('p', 'هنوز وعده‌ای اضافه نشده است. با دکمه‌ی «افزودن وعده‌ی غذایی» شروع کنید.', 'muted'));
        }
        state.nutrition.meals.forEach((meal, mi) => {
          const mTitle = el('input', {placeholder: `نام وعده (مثلاً صبحانه)`, maxLength: 80, value: meal.title});
          mTitle.oninput = () => meal.title = mTitle.value;
          const mTime = el('input', {placeholder: 'ساعت (مثلاً 08:00)', maxLength: 20, value: meal.time});
          mTime.oninput = () => meal.time = mTime.value;
          const mNotes = el('input', {placeholder: 'راهنمای وعده (اختیاری)', maxLength: 500, value: meal.notes});
          mNotes.oninput = () => meal.notes = mNotes.value;
          const mTargets = el('details', {className: 'nutr-meal-targets'},
            el('summary', {className: 'muted small'}, 'هدف‌های اختیاری این وعده'),
            el('div', {className: 'fields'},
              el('label', {}, 'کالری هدف', numInput(meal, 'target_calories', 'اختیاری')),
              el('label', {}, 'پروتئین هدف', numInput(meal, 'target_protein_g', 'اختیاری')),
              el('label', {}, 'کربوهیدرات هدف', numInput(meal, 'target_carbs_g', 'اختیاری')),
              el('label', {}, 'چربی هدف', numInput(meal, 'target_fat_g', 'اختیاری'))));
          const itemsWrap = el('div', {className: 'nutr-items'});
          meal.items.forEach((item, ii) => {
            const fName = el('input', {placeholder: 'نام ماده غذایی', maxLength: 160, value: item.food_name});
            fName.oninput = () => item.food_name = fName.value;
            const fAmount = el('input', {placeholder: 'مقدار (مثلاً ۱۰۰ گرم)', maxLength: 60, value: item.amount});
            fAmount.oninput = () => item.amount = fAmount.value;
            const fSub = el('input', {placeholder: 'جایگزین (اختیاری)', maxLength: 160, value: item.substitute});
            fSub.oninput = () => item.substitute = fSub.value;
            const fNotes = el('input', {placeholder: 'توضیح (اختیاری)', maxLength: 300, value: item.notes});
            fNotes.oninput = () => item.notes = fNotes.value;
            const itemBox = el('div', {className: 'nutr-item'},
              el('div', {className: 'row between'}, T('strong', `قلم ${fa(ii + 1)}`, 'small'),
                iconBtn('trash', 'حذف قلم', () => { meal.items.splice(ii, 1); renderMeals(); }, 'iconbtn')),
              el('div', {className: 'row'}, fName, fAmount),
              el('div', {className: 'fields'},
                el('label', {}, 'کالری', numInput(item, 'calories', 'اختیاری')),
                el('label', {}, 'پروتئین', numInput(item, 'protein_g', 'اختیاری')),
                el('label', {}, 'کربوهیدرات', numInput(item, 'carbs_g', 'اختیاری')),
                el('label', {}, 'چربی', numInput(item, 'fat_g', 'اختیاری'))),
              el('div', {className: 'row'}, fSub, fNotes));
            itemsWrap.append(itemBox);
          });
          const mealBox = el('div', {className: 'session nutr-meal'},
            el('div', {className: 'head'}, el('h3', {}, ico('food'), T('span', `وعده ${fa(mi + 1)}`)),
              iconBtn('trash', 'حذف وعده', async () => {
                if ((meal.items.length || meal.notes || meal.title) && !await confirmDialog({
                  title: 'حذف وعده', text: 'این وعده و اقلامش حذف شود؟', confirmText: 'حذف', danger: true})) return;
                state.nutrition.meals.splice(mi, 1); renderMeals();
              }, 'iconbtn')),
            el('div', {className: 'row'}, mTitle, mTime), mNotes, mTargets, itemsWrap,
            btn('افزودن قلم غذایی', () => {
              meal.items.push(emptyFood()); renderMeals();
              const items = mealsWrap.children[mi]?.querySelector('.nutr-items');
              const last = items?.lastElementChild;
              if (last?.scrollIntoView) requestAnimationFrame(() => last.scrollIntoView({behavior: 'smooth', block: 'center'}));
            }, 'wide alt', 'plus'));
          mealsWrap.append(mealBox);
        });
        applySection();
      };
      renderMeals();
      const mealsDetails = details('وعده‌های غذایی', 'food', true, mealsWrap);
      nutritionPane.append(nutrFields, nutrTotalsLine, mealsDetails,
        btn('افزودن وعده‌ی غذایی', () => {
          state.nutrition.meals.push(emptyMeal()); mealsDetails.open = true; renderMeals();
          const last = mealsWrap.children[mealsWrap.children.length - 1];
          if (last?.scrollIntoView) requestAnimationFrame(() => last.scrollIntoView({behavior: 'smooth', block: 'start'}));
        }, 'wide alt editor-add', 'plus'));
      updateTotals();
      applySection();
      m.append(secTabs, workoutPane, nutritionPane);
      m.append(el('div', {className: 'savebar'}, 
        btn(mode === 'edit' ? 'ذخیره‌ی تغییرات (۱ اعتبار)' : 'ذخیره‌ی برنامه (۱ اعتبار)', async () => {
          if (!state.title.trim()) throw new Error('نام برنامه را وارد کنید.');
          const hasWorkout = state.sessions.some(s => s.items.length);
          const nutritionData = hasNutritionData(state.nutrition);
          if (!hasWorkout && !nutritionData) throw new Error('حداقل یک حرکت یا یک وعده‌ی غذایی اضافه کنید.');
          if (hasWorkout && state.sessions.some(s => !s.items.length)) throw new Error('هر جلسه باید حداقل یک حرکت داشته باشد.');
          if (((me.credits || {}).remaining || 0) < 1) { await promptInsufficientCredits(); return; }
          if (mode === 'edit') {
            if (!await confirmDialog({title: 'ذخیره‌ی ویرایش',
              text: `با ذخیره‌ی موفق، ۱ اعتبار از اعتبار باقی‌مانده (${fa((me.credits || {}).remaining || 0)}) مصرف می‌شود. ادامه می‌دهید؟`,
              confirmText: 'ذخیره کن (۱ اعتبار)'})) return;
          } else {
            if (!await confirmDialog({title: 'ذخیره‌ی برنامه',
              text: `${me.retention || ''}\nبا ذخیره‌ی موفق، ۱ اعتبار مصرف می‌شود. ادامه می‌دهید؟`, confirmText: 'ذخیره کن'})) return;
          }
          const body = {title: state.title, notes: state.notes, edit_id: state.edit_id,
            request_id: state.request_id,
            nutrition: nutritionPayload(state.nutrition),
            sessions: hasWorkout ? state.sessions.map(s => ({title: s.title, notes: s.notes,
              items: s.items.map(it => ({id: it.id, sets: it.sets, reps: it.reps, rest: it.rest, notes: it.notes}))})) : []};
          let saved;
          try {
            saved = mode === 'edit'
              ? await api(`plans/${planId}`, 'PUT', body)
              : await api('plans', 'POST', mode === 'copy' ? {...body, copy_from: planId} : body);
          } catch (x) {
            if (x && x.code === 'insufficient_credit') {
              await refreshMe().catch(() => {});
              await promptInsufficientCredits();
              return;
            }
            throw x;
          }
          leaveGuard = null;
          await refreshMe();
          toast('برنامه ذخیره شد.', 'ok');
          tab = 'plans';
          show(PAGES.plan(saved), false);
        }, '', 'check'),
        btn('انصراف', () => pop(), 'alt', 'x')));
    },
  };
}

/* ------------------------------------------------------------------ pages */
const PAGES = {
  intro: () => ({title: 'Fit Coach', tab: 'intro', subtitle: me.role === 'athlete' ? '' : `سلام ${me.name || ''}`, build: async m => {
    if (me.role === 'athlete') {
      m.append(card(el('h3', {}, ico('dumbbell'), 'برنامه‌ی تمرینی شما'),
        T('p', 'برنامه‌های تمرینی و لینک آن‌ها در ربات تلگرام @imfitcoach_bot در دسترس است. اگر مربی لینک برنامه را برای شما فرستاده، همان لینک را باز کنید.')));
      m.append(card(el('h3', {}, ico('gift'), 'کد شخصی دائمی شما'),
        el('div', {className: 'row'}, el('input', {value: me.personal_code || '', readOnly: true, dir: 'ltr', className: 'code'}),
          btn('کپی کد', () => copyText(me.personal_code || '', 'کد شما کپی شد'), 'alt', 'copy'))));
      return;
    }
    m.append(card(el('div', {className: 'row between'},
      el('div', {className: 'grow'}, T('span', 'کد شخصی دائمی شما', 'muted small'), T('div', me.personal_code || '', 'plan-name')),
      btn('کپی کد', () => copyText(me.personal_code || '', 'کد شما کپی شد'), 'alt', 'copy'))));
    m.append(el('div', {className: 'card hero'}, T('h2', 'پلتفرم حرفه‌ای مربیگری Fit Coach'),
      T('p', 'برنامه‌ی تمرینی چندجلسه‌ای بسازید، با لینک اختصاصی و همیشه‌به‌روز بفرستید و خروجی PDF، Excel و TXT بگیرید.')));
    const feats = [
      ['dumbbell', 'ساخت و ویرایش برنامه', 'کتابخانه‌ی حرکات با دسته‌بندی و پیش‌نمایش واقعی GIF و ویدئو'],
      ['link', 'لینک پویا برای ورزشکار', 'بدون ثبت‌نام، همیشه آخرین نسخه‌ی ذخیره‌شده'],
      ['bolt', 'اعتبار ساخت برنامه', '۱۵ اعتبار در هر اشتراک + بسته‌های ۵/۱۰/۱۵ اعتباری'],
      ['wallet', 'کیف پول تومانی', 'پرداخت کامل یا بخشی از خرید، با برگشت خودکار در لغو یا رد'],
      ['gift', 'کد معرف و کد تخفیف', 'قابل استفاده‌ی هم‌زمان با کیف پول در تسویه‌ی خرید'],
      ['download', 'خروجی حرفه‌ای', 'PDF، Excel و TXT']];
    m.append(card(el('h3', {}, ico('star'), 'امکانات'), ...feats.map(([ic, title, text]) =>
      el('div', {className: 'feature'}, el('span', {className: 'stat-ic'}, ico(ic)),
        el('div', {className: 'grow'}, T('h4', title), T('p', text, 'muted'))))));
    m.append(card(el('h3', {}, ico('info'), 'اشتراک چگونه کار می‌کند؟'),
      T('p', 'اشتراک ماهانه یا سالانه تهیه می‌کنید. پس از تأیید پرداخت، حساب مربی فعال و ۱۵ اعتبار اضافه می‌شود. اعتبار باقی‌مانده با تمدید حفظ می‌شود.', 'small'),
      T('p', me.retention, 'muted small')));
    const shop = await api('shop');
    m.append(card(el('h3', {}, ico('info'), 'قواعد اعتبار'), T('p', shop.rules, 'muted small')));
    m.append(el('div', {className: 'btnrow'},
      btn('مشاهده‌ی اشتراک‌ها و بسته‌ها', () => route('shop'), '', 'cart'),
      btn('سفارش‌های من', () => route('orders'), 'alt', 'receipt')));
  }}),

  shop: () => ({title: 'خرید اشتراک و بسته‌ی اعتبار', tab: 'shop', build: buildShop}),
  orders: () => ({title: 'سفارش‌ها و پرداخت‌ها', tab: 'orders', build: buildOrders}),
  invoice: inv => ({title: 'پرداخت فاکتور ' + inv.id, tab, build: async m => buildInvoicePage(inv, m)}),
  checkout: params => buildCheckout(params),

  referral: () => ({title: me.role === 'coach' ? 'کد معرف و پاداش‌ها' : 'کد معرف',
    tab: me.role === 'coach' ? 'wallet' : 'referral',
    build: async (m, frame) => buildReferralPage(m, frame, me.role === 'coach')}),

  /* ---------- coach: plans table ---------- */
  plans: () => ({title: 'برنامه‌های من', tab: 'plans', subtitle: 'جدول مدیریت برنامه‌ها', build: async m => {
    const d = await api('plans');
    const q = el('input', {placeholder: 'جستجوی نام برنامه'});
    const list = el('div');
    const refresh = () => reload('plans');
    const draw = () => {
      const text = q.value.trim();
      const rows = text ? d.filter(p => `${p.title} ${p.athlete || ''}`.includes(text)) : d;
      list.replaceChildren();
      if (!rows.length) {
        list.append(card(text ? EMPTY('برنامه‌ای با این نام پیدا نشد.', 'search')
          : EMPTY('هنوز برنامه‌ای نساخته‌اید.', 'dumbbell', btn('ساخت اولین برنامه', () => route('new'), '', 'plus'))));
        return;
      }
      rows.forEach(p => list.append(card(
        el('div', {className: 'row between'}, el('h3', {className: 'grow'}, p.title),
          T('span', PLAN_STATUS[p.status] || p.status, 'tag ' + STATUS_TAG(p.status))),
        T('p', [p.athlete, `${fa(p.sessions)} جلسه`, `${fa(p.items)} حرکت`, p.has_nutrition ? 'با برنامه‌ی غذایی' : null, p.created].filter(Boolean).join(' · '), 'muted'),
        planRowActions(p, refresh))));
    };
    q.oninput = draw; draw();
    m.append(el('div', {className: 'row'},
      T('span', `اعتبار: ${fa((me.credits || {}).remaining || 0)}`, 'tag'),
      T('span', me.subscriptionActive ? `اشتراک تا ${me.subscription}${me.subscriptionDaysLeft ? ' (' + fa(me.subscriptionDaysLeft) + ' روز)' : ''}` : 'اشتراک فعال ندارید', me.subscriptionActive ? 'tag ok' : 'tag bad')));
    if (d.length > 3) m.append(q);
    m.append(list);
  }}),

  plan: p => ({title: p.title, tab: 'plans', subtitle: '', build: async (m, frame) => {
    const d = await api(`plans/${p.id}`);
    const refresh = () => reload('plans');
    m.append(card(
      el('div', {className: 'row between'}, el('h3', {className: 'grow'}, d.title),
        T('span', PLAN_STATUS[d.status] || d.status, 'tag ' + STATUS_TAG(d.status))),
      d.athlete_name ? T('p', [d.athlete_name, d.athlete_weight && faText(d.athlete_weight) + ' کیلو', d.athlete_height && faText(d.athlete_height) + ' سانت'].filter(Boolean).join(' · '), 'small') : null,
      d.notes ? T('p', d.notes, 'muted pre') : null,
      d.retention ? el('p', {className: 'iclab muted'}, ico('clock'), T('span', `ماندگاری تا ${d.retention}`)) : null,
      btn('ارسال برنامه', () => openPlanLinkModal(p, refresh), 'wide', 'upload'),
      el('div', {className: 'btnrow'},
        btn('ویرایش', () => openEditConfirm(p), 'sm alt', 'edit'),
        btn('کپی', () => openCopyFlow(p), 'sm alt', 'copy')),
      T('h4', 'خروجی در چت ربات (گزینه‌ی فرعی)'),
      el('div', {className: 'btnrow'}, ...['pdf', 'xlsx', 'txt'].map(k => btn(k.toUpperCase(), () => exportPlan(p, k), 'alt sm')))));
    d.sessionsData.forEach(s => {
      const c = card(T('h3', s.label || 'حرکات'), s.notes ? T('p', s.notes, 'muted pre') : null);
      if (!s.items.length) c.append(T('p', 'بدون حرکت', 'muted'));
      s.items.forEach((it, n) => {
        const parts = [];
        if (it.sets) parts.push(`${fa(it.sets)} ست`);
        if (it.reps) parts.push(`${faText(it.reps)} تکرار`);
        if (it.rest) parts.push(`استراحت ${fa(it.rest)} ثانیه`);
        const row = el('div', {className: 'item'}, el('div', {className: 'grow'},
          el('div', {className: 'nm'}, el('span', {}, `${fa(n + 1)}. ${it.name}`), (it.media || []).length ? mediaIcons(it.media) : null),
          parts.length ? T('div', parts.join(' · '), 'meta') : null,
          it.notes ? T('div', it.notes, 'meta') : null));
        if (it.exercise_id && (it.media || []).length) row.append(iconBtn('eye', 'پیش‌نمایش حرکت', () => openExercisePreview({id: it.exercise_id})));
        c.append(row);
      });
      m.append(c);
    });
    if (d.nutrition) m.append(nutritionCard(d.nutrition));
    else m.append(card(el('h3', {}, ico('food'), 'برنامه‌ی غذایی'),
      T('p', 'برای این برنامه هنوز برنامه‌ی غذایی ثبت نشده است. از «ویرایش» می‌توانید بخش تغذیه را اضافه کنید.', 'muted small')));
    m.append(btn('حذف برنامه', () => deletePlanFlow(p, refresh), 'sm danger-text', 'trash'));
  }}),

  new: () => buildPlanEditor({}, 'new'),

  /* ---------- coach: wallet / account ---------- */
  wallet: () => ({title: 'کیف پول و اعتبار', tab: 'wallet', build: async m => {
    const w = await api('wallet');
    m.append(card(el('div', {className: 'row between'}, el('h3', {}, ico('wallet'), 'موجودی کیف پول'), T('strong', money(w.balance), 'price')),
      T('p', 'کیف پول هنگام خرید خودکار کسر می‌شود و فقط باقی‌مانده را کارت‌به‌کارت می‌کنید.', 'muted'),
      subStatus('small'),
      el('div', {className: 'btnrow'}, btn('خرید', () => route('shop'), 'sm', 'cart'),
        btn('کد معرف', () => show(PAGES.referral(), true), 'sm alt', 'gift'))));
    const c = w.credits || {};
    const stat = (value, label) => el('div', {className: 'stat'}, T('div', fa(value), 'n'), T('div', label, 'l'));
    m.append(card(el('h3', {}, ico('bolt'), 'اعتبار ساخت برنامه'),
      el('div', {className: 'grid three'}, stat(c.remaining, 'باقی‌مانده'), stat(c.used, 'مصرف‌شده'), stat(c.included, 'از اشتراک'),
        stat(c.purchased, 'خریداری‌شده'), c.demo ? stat(c.demo, 'آزمایشی') : null, c.admin ? stat(c.admin, 'تنظیم ادمین') : null),
      el('details', {}, el('summary', {className: 'muted'}, 'قواعد اعتبار'), T('p', w.creditRules, 'muted'))));
    const tx = details('تراکنش‌های کیف پول', 'receipt', true);
    if (!w.transactions.length) tx.append(T('p', 'هنوز تراکنشی ندارید.', 'muted center'));
    w.transactions.forEach(t => tx.append(el('div', {className: 'line'},
      el('div', {className: 'grow'}, T('div', (t.amount > 0 ? '+' : '') + money(t.amount), t.amount > 0 ? 'plus' : 'minus'),
        T('div', `${KIND_LABEL[t.kind] || t.kind}${t.description ? ' · ' + t.description : ''}`, 'muted small')),
      el('div', {className: 'muted small'}, T('div', t.created), T('div', `${fa(t.before)} → ${fa(t.after)}`)))));
    m.append(tx);
    const ch = details('تاریخچه‌ی اعتبار', 'clock', false);
    if (!w.creditHistory.length) ch.append(T('p', 'هنوز اعتباری ثبت نشده است.', 'muted center'));
    w.creditHistory.slice(0, 30).forEach(e => ch.append(el('div', {className: 'line'},
      el('span', {}, SOURCE_LABEL[e.source] || e.source),
      el('span', {}, T('span', (e.amount > 0 ? '+' : '') + fa(e.amount), e.amount > 0 ? 'plus' : 'minus'),
        T('span', ' · ' + e.created, 'muted small')))));
    m.append(ch);
  }}),

  account: () => ({title: 'حساب و اشتراک', tab: 'account', build: async m => {
    if (me.demoActive) m.append(el('div', {className: 'demo-banner'},
      el('span', {className: 'ic'}, ico('clock')),
      el('div', {}, T('strong', 'دوره‌ی آزمایشی ۳ روزه فعال است'),
        T('p', `تا ${me.demoExpiresAt} (${fa(me.demoDaysLeft)} روز مانده). با خرید اشتراک، حساب شما دائمی می‌شود و همه‌ی برنامه‌ها و اطلاعات ورزشکاران حفظ می‌شود.`, 'small'))));
    const name = el('input', {value: me.display_name || me.name || '', maxLength: 100});
    m.append(card(el('h3', {}, ico('user'), 'پروفایل مربی'),
      T('p', `نام تلگرام: ${me.name || '—'}${me.username ? ' (@' + me.username + ')' : ''}`, 'muted small'),
      T('h4', 'کد شخصی دائمی'),
      el('div', {className: 'row'}, el('input', {value: me.personal_code || '', readOnly: true, dir: 'ltr', className: 'code'}),
        btn('کپی', () => copyText(me.personal_code || '', 'کد شخصی کپی شد'), 'alt', 'copy')),
      T('p', 'این کد هرگز تغییر نمی‌کند؛ هم شناسه‌ی شماست و هم کد معرف شما برای دیگران.', 'muted small'),
      T('label', 'نام نمایشی (برای ورزشکار و خروجی‌ها)'), name,
      btn('ذخیره‌ی نام نمایشی', async () => {
        await api('profile', 'POST', {display_name: name.value}); toast('نام ذخیره شد.', 'ok'); reload('account');
      })));
    const refCodeInput = el('input', {value: me.activeReferralCode || '', placeholder: 'کد معرف (اختیاری)', dir: 'ltr', maxLength: 24});
    m.append(card(el('h3', {}, ico('gift'), 'کد معرف فعال'),
      T('p', me.activeReferralCode ? `کد فعال فعلی: ${me.activeReferralCode}` : 'هنوز کد معرفی ذخیره نشده است.', 'muted small'),
      T('p', 'با ذخیره‌ی یک کد، در خریدهای آینده به‌صورت خودکار اعمال می‌شود. برای تغییر، کد جدید را وارد و ذخیره کنید.', 'muted small'),
      refCodeInput,
      btn('ذخیره / تغییر کد معرف', async () => {
        const code = refCodeInput.value.trim();
        if (!code) { toast('کد معرف را وارد کنید.', 'bad'); return; }
        try {
          const r = await api('referral/activate', 'POST', {code});
          me.activeReferralCode = r.code;
          toast('کد معرف ذخیره شد.', 'ok');
          reload('account');
        } catch (x) { toast(x.message || String(x), 'bad'); }
      }, 'sm', 'gift')));
    m.append(card(el('h3', {}, ico('star'), 'اشتراک من'),
      subStatus('', {none: 'هنوز اشتراکی ندارید.'}),
      me.demoConverted ? T('p', 'حساب شما از دوره‌ی آزمایشی به حساب دائمی تبدیل شده است.', 'muted small') : null,
      T('p', me.creditSummary || '', 'muted small'),
      el('div', {className: 'btnrow'}, btn(me.demoActive ? 'تبدیل به حساب دائمی / خرید اشتراک' : 'تمدید / خرید اشتراک', () => route('shop'), '', 'cart'),
        btn('کیف پول', () => route('wallet'), 'alt', 'wallet'),
        btn('کد معرف', () => show(PAGES.referral(), true), 'alt', 'gift'),
        btn('تاریخچه فعالیت', () => show(PAGES.activity(), true), 'alt', 'clock'))));
    const rows = await api('invoices');
    if (rows.length) rows.slice(0, 12).forEach(i => m.append(invoiceCard(i, {noPay: true})));
  }}),

  activity: () => ({title: 'تاریخچه فعالیت', tab: 'account', build: async m => {
    const rows = await api('activity?limit=100');
    if (!rows.length) m.append(card(EMPTY('رویدادی ثبت نشده است.', 'clock')));
    if (rows.length) m.append(card(...rows.map(r => el('div', {className: 'line'},
      T('span', r.summary || r.type, 'grow'), T('span', r.created, 'muted')))));
  }}),

  /* ---------- admin ---------- */
  pay: () => ({title: 'رسیدهای در انتظار', tab: 'pay', subtitle: 'بررسی پرداخت‌ها', build: async m => {
    const rows = await api('admin/payments');
    if (!rows.length) m.append(card(EMPTY('رسیدی در انتظار بررسی نیست.', 'check')));
    rows.forEach(i => m.append(invoiceCard(i, {admin: true})));
    const recent = (await api('admin/invoices')).filter(i => i.statusKey !== 'RECEIPT_SENT');   // those are listed above
    const rc = details(`سایر فاکتورها (${fa(Math.min(recent.length, 30))})`, 'receipt', !rows.length);
    recent.slice(0, 30).forEach(i => rc.append(invoiceCard(i, {admin: true, noPay: true})));
    m.append(rc);
  }}),

  coaches: () => ({title: 'مدیریت مربیان', tab: 'coaches', build: async m => {
    const q = el('input', {placeholder: 'جستجوی نام یا نام کاربری'});
    const list = el('div', {className: 'page'});
    const load = latest(() => api('admin/coaches?q=' + encodeURIComponent(q.value)), rows => {
      list.replaceChildren();
      if (!rows.length) list.append(card(EMPTY('مربی‌ای پیدا نشد.', 'users')));
      rows.forEach(c => list.append(el('div', {className: 'item'},
        el('div', {className: 'grow'}, T('div', c.name + (c.active ? '' : ' (غیرفعال)'), 'nm'),
          T('div', `اشتراک: ${c.subscriptionActive ? 'فعال تا ' + c.until + (c.subscriptionDaysLeft ? ' (' + fa(c.subscriptionDaysLeft) + ' روز مانده)' : '') : (c.until ? 'منقضی از ' + c.until : 'ندارد')} · اعتبار: ${fa(c.credits)}\nکیف پول: ${money(c.wallet)}`, 'meta')),
        btn('مدیریت', () => show(PAGES.coachDetail(c), true), 'sm alt'))));
    });
    let timer; q.oninput = () => { clearTimeout(timer); timer = setTimeout(load, 280); };
    m.append(q, list); await load();
  }}),

  coachDetail: c => ({title: c.name, tab: 'coaches', build: async m => {
    const d = await api(`admin/coaches/${c.id}`);
    const reason = el('input', {placeholder: 'دلیل تنظیم دستی (الزامی برای کیف پول)'});
    const act = async body => { await api(`admin/coaches/${c.id}`, 'POST', body); toast('اعمال شد.', 'ok'); reload('coaches'); };
    m.append(card(el('h3', {}, ico(d.active ? 'user' : 'ban'), d.name + (d.active ? '' : ' — غیرفعال')),
      T('p', `@${d.username || '—'} · شناسه: ${d.tg}`, 'muted small'),
      T('p', `اشتراک: ${d.subscriptionActive ? 'فعال تا ' + d.until + (d.subscriptionDaysLeft ? ' (' + fa(d.subscriptionDaysLeft) + ' روز مانده)' : '') : (d.until ? 'منقضی از ' + d.until : 'ندارد')}`),
      el('div', {className: 'grid'},
        el('div', {className: 'stat'}, T('div', fa(d.credits.remaining), 'n'), T('div', 'اعتبار باقی‌مانده', 'l')),
        el('div', {className: 'stat'}, T('div', money(d.wallet), 'n'), T('div', 'کیف پول', 'l'))),
      T('p', `اعتبار: اشتراک ${fa(d.credits.included)} · بسته ${fa(d.credits.purchased)} · ادمین ${fa(d.credits.admin)} · مصرف ${fa(d.credits.used)}`, 'small'),
      T('p', `کد معرف: ${d.referral_code}`, 'muted small')));
    m.append(card(el('h3', {}, ico('sliders'), 'مدیریت اشتراک و اعتبار'),
      el('div', {className: 'btnrow'},
        btn('+۳۰ روز', () => act({type: 'days', value: 30}), 'alt sm'),
        btn('+۳۶۵ روز', () => act({type: 'days', value: 365}), 'alt sm'),
        btn('−۷ روز', () => act({type: 'days', value: -7}), 'alt sm'),
        btn('−۳۰ روز', () => act({type: 'days', value: -30}), 'alt sm'),
        btn('صفر کردن اشتراک', () => act({type: 'days', value: 0}), 'bad sm')),
      el('div', {className: 'btnrow'},
        btn('+۵ اعتبار', () => act({type: 'credits', value: 5}), 'alt sm'),
        btn('−۵ اعتبار', () => act({type: 'credits', value: -5}), 'alt sm'),
        btn(d.active ? 'غیرفعال‌سازی حساب' : 'فعال‌سازی حساب', () => act({type: 'toggle', value: 0}), 'bad sm'))));
    const wamt = el('input', {placeholder: 'مبلغ (مثلاً 100000 یا -50000)', inputMode: 'numeric', dir: 'ltr'});
    m.append(card(el('h3', {}, ico('wallet'), 'تنظیم دستی کیف پول'),
      T('p', 'هر تغییر دستی با شناسه‌ی ادمین، دلیل و زمان در گزارش عملیات ثبت می‌شود.', 'muted small'), wamt, reason,
      btn('اعمال تنظیم کیف پول', async () => {
        const val = parseInt((wamt.value || '').replace(/[^\d-]/g, ''), 10);
        if (!val) throw new Error('مبلغ را درست وارد کنید.');
        if ((reason.value || '').trim().length < 2) throw new Error('دلیل را بنویسید.');
        await act({type: 'wallet', value: val, reason: reason.value.trim()});
      })));
    const tx = card(el('h3', {}, ico('receipt'), 'تراکنش‌های کیف پول'));
    d.transactions.forEach(t => tx.append(el('div', {className: 'line'},
      el('div', {className: 'grow'}, T('span', (t.amount > 0 ? '+' : '') + money(t.amount), t.amount > 0 ? 'plus' : 'minus'),
        T('div', `${KIND_LABEL[t.kind] || t.kind}${t.description ? ' · ' + t.description : ''}`, 'muted small')),
      T('span', `${t.created} · ${fa(t.before)}→${fa(t.after)}`, 'muted small'))));
    if (!d.transactions.length) tx.append(T('p', 'بدون تراکنش', 'muted center'));
    m.append(tx);
    const rc = card(el('h3', {}, ico('gift'), 'معرفی‌ها'));
    if (d.referred_by) rc.append(T('p', `این مربی با کد معرف ثبت شده: ${d.referred_by.status === 'REWARDED' ? 'واجد شرایط' : d.referred_by.status === 'REVERSED' ? 'برگشت‌خورده' : 'در انتظار'}`, 'small'));
    d.referrals.forEach(r => rc.append(el('div', {className: 'line'},
      el('span', {}, r.name), el('span', {}, T('span', REFERRAL_STATUS[r.status] || r.status, 'tag ' + STATUS_TAG(r.status)), ' ' + (r.reward ? money(r.reward) : '')))));
    if (!d.referrals.length && !d.referred_by) rc.append(T('p', 'بدون معرفی', 'muted center'));
    m.append(rc);
  }}),

  finance: () => ({title: 'امور مالی و معرفی‌ها', tab: 'finance', build: async m => {
    const d = await api('admin/finance');
    m.append(card(el('h3', {}, ico('chart'), 'خلاصه‌ی مالی'),
      el('div', {className: 'grid'}, el('div', {className: 'stat'}, T('div', money(d.total_wallets), 'n'), T('div', 'مجموع کیف پول مربیان', 'l'))),
      T('p', 'پاداش معرف: اولی ۱۰۰٬۰۰۰ · دومی ۱۵۰٬۰۰۰ · سومی و بعد ۲۰۰٬۰۰۰ تومان برای معرف؛ خریدار همیشه ۱۰۰٬۰۰۰ تومان.', 'muted small')));
    const tx = card(el('h3', {}, ico('receipt'), 'تراکنش‌های کیف پول'));
    d.transactions.forEach(t => tx.append(el('div', {className: 'line'},
      el('div', {className: 'grow'}, T('div', `${t.coach} · ${KIND_LABEL[t.kind] || t.kind}`, 'small'),
        T('div', t.description || '', 'muted small')),
      el('div', {className: 'muted small'}, T('div', (t.amount > 0 ? '+' : '') + money(t.amount), t.amount > 0 ? 'plus' : 'minus'),
        T('div', t.created), T('div', `${fa(t.before)}→${fa(t.after)}`)))));
    if (!d.transactions.length) tx.append(T('p', 'بدون تراکنش', 'muted center'));
    m.append(tx);
    const ref = card(el('h3', {}, ico('gift'), 'معرفی‌ها'));
    d.referrals.forEach(r => ref.append(el('div', {className: 'line'},
      el('div', {}, T('div', `${r.referrer} ← ${r.referred}`, 'small'), T('div', `کد ${r.code} · ${r.created}`, 'muted small')),
      el('span', {}, T('span', REFERRAL_STATUS[r.status] || r.status, 'tag ' + STATUS_TAG(r.status)), r.reward ? T('span', ' ' + money(r.reward), 'small') : null))));
    if (!d.referrals.length) ref.append(T('p', 'بدون معرفی', 'muted center'));
    m.append(ref);
  }}),

  discounts: () => ({title: 'کدهای تخفیف', tab: 'discounts', build: async m => {
    const rows = await api('admin/discounts');
    const list = el('div');
    const draw = () => {
      list.replaceChildren();
      if (!rows.length) list.append(card(EMPTY('هنوز کد تخفیفی نساخته‌اید.', 'ticket')));
      rows.forEach(dc => {
        const statusCls = !dc.active ? 'bad' : dc.expired ? 'warn' : (dc.max_uses && dc.used_count >= dc.max_uses ? 'bad' : 'ok');
        const statusTxt = !dc.active ? 'غیرفعال' : dc.expired ? 'منقضی' : (dc.max_uses && dc.used_count >= dc.max_uses ? 'پر شده' : 'فعال');
        const c = card(el('div', {className: 'row between'},
          el('div', {className: 'grow'}, el('h3', {}, ico('ticket'), dc.code),
            T('p', `${dc.kind === 'percent' ? fa(dc.value) + '٪' : money(dc.value)} · سقف: ${dc.max_uses ? `${fa(dc.used_count)}/${fa(dc.max_uses)}` : 'نامحدود'} · ${dc.applies_to === 'credits' ? 'بسته‌های اعتبار' : dc.applies_to === 'subscription' ? 'اشتراک' : 'همه‌ی محصولات'}`, 'muted small')),
          T('span', statusTxt, 'tag ' + statusCls)));
        const reds = (dc.redemptions || []).slice(0, 5).map(r => T('p', `فاکتور #${fa(r.invoice_id)} · تخفیف ${money(r.amount)} · ${r.created}`, 'muted small'));
        if (reds.length) c.append(T('h4', 'آخرین استفاده‌های موفق'), ...reds);
        c.append(el('div', {className: 'btnrow'},
          btn(dc.active ? 'غیرفعال‌سازی' : 'فعال‌سازی', async () => {
            await api(`admin/discounts/${dc.id}`, 'PUT', {active: !dc.active}); toast('وضعیت تغییر کرد.', 'ok'); reload('discounts');
          }, 'alt sm')));
        list.append(c);
      });
    };
    const code = el('input', {placeholder: 'کد (مثلاً NOWRUZ1405)', dir: 'ltr', maxLength: 24});
    const kind = el('select', {}, el('option', {value: 'percent', textContent: 'درصدی'}), el('option', {value: 'fixed', textContent: 'مبلغ ثابت'}));
    const value = el('input', {placeholder: 'مقدار (درصد یا تومان)', inputMode: 'numeric'});
    const maxUses = el('input', {placeholder: 'سقف استفاده (۰ = نامحدود)', inputMode: 'numeric'});
    const applies = el('select', {}, el('option', {value: 'all', textContent: 'همه‌ی محصولات'}),
      el('option', {value: 'credits', textContent: 'بسته‌های اعتبار'}), el('option', {value: 'subscription', textContent: 'اشتراک'}));
    const days = el('input', {placeholder: 'اعتبار روزانه (خالی = بدون انقضا)', inputMode: 'numeric'});
    m.append(details('ساخت کد تخفیف جدید', 'plus', !rows.length,
      T('label', 'کد تخفیف'), code,
      el('div', {className: 'row'}, kind, value),
      T('label', 'سقف تعداد استفاده‌ی موفق (۰ = نامحدود)'), maxUses,
      T('label', 'محصولات مجاز'), applies,
      T('label', 'اعتبار به روز (اختیاری)'), days,
      btn('ساخت کد تخفیف', async () => {
        const body = {code: code.value.trim(), kind: kind.value, value: Number(value.value), max_uses: Number(maxUses.value || 0), applies_to: applies.value};
        if (days.value.trim()) {
          if (!/^\d+$/.test(days.value.trim())) throw new Error('تعداد روز نامعتبر است.');
          body.expires_at = new Date(Date.now() + Number(days.value) * 86400000).toISOString();
        }
        await api('admin/discounts', 'POST', body);
        toast('کد تخفیف ساخته شد.', 'ok'); reload('discounts');
      })), list);
    draw();
  }}),

  products: () => ({title: 'محصولات و بسته‌های اعتبار', tab: 'products', build: async m => {
    const rows = await api('admin/products');
    const list = el('div', {className: 'page'});
    rows.forEach(p => {
      const title = el('input', {value: p.title, maxLength: 120});
      const credits = el('input', {value: p.credits, inputMode: 'numeric'});
      const price = el('input', {value: p.price, inputMode: 'numeric'});
      list.append(details(`${p.title} — ${money(p.price)}${p.active ? '' : ' (غیرفعال)'}`, '', false,
        T('p', p.code, 'muted ltr'),
        T('label', 'نام محصول'), title,
        el('div', {className: 'row'}, el('div', {className: 'grow'}, T('label', 'تعداد اعتبار'), credits),
          el('div', {className: 'grow'}, T('label', 'قیمت (تومان)'), price)),
        el('div', {className: 'btnrow'},
          btn('ذخیره', async () => {
            await api(`admin/products/${p.id}`, 'PUT', {title: title.value, credits: Number(credits.value), price: Number(price.value)});
            toast('ذخیره شد.', 'ok'); reload('products');
          }),
          btn(p.active ? 'غیرفعال‌سازی' : 'فعال‌سازی', async () => {
            await api(`admin/products/${p.id}`, 'PUT', {active: !p.active}); reload('products');
          }, 'alt'))));
    });
    const nt = el('input', {placeholder: 'نام محصول جدید'});
    const nk = el('select', {}, el('option', {value: 'credits', textContent: 'بسته‌ی اعتبار'}),
      el('option', {value: 'subscription:MONTHLY', textContent: 'اشتراک ماهانه'}),
      el('option', {value: 'subscription:YEARLY', textContent: 'اشتراک سالانه'}));
    const nc = el('input', {placeholder: 'تعداد اعتبار', inputMode: 'numeric'});
    const np = el('input', {placeholder: 'قیمت (تومان)', inputMode: 'numeric'});
    const ncWrap = el('div', {className: 'grow'}, T('label', 'تعداد اعتبار'), nc);
    const syncKind = () => { ncWrap.style.display = nk.value === 'credits' ? '' : 'none'; };
    nk.onchange = syncKind; syncKind();
    m.append(details('افزودن محصول جدید (مشترک با ربات)', 'plus', false,
      T('label', 'نوع محصول'), nk, nt, el('div', {className: 'row'}, ncWrap, el('div', {className: 'grow'}, T('label', 'قیمت (تومان)'), np)),
      btn('افزودن محصول', async () => {
        const [kind, plan] = nk.value.split(':');
        await api('admin/products', 'POST', {title: nt.value, kind, plan: plan || undefined,
          credits: kind === 'credits' ? Number(nc.value) : 0, price: Number(np.value)});
        toast('محصول اضافه شد.', 'ok'); reload('products');
      })), list);
  }}),

  users: () => ({title: 'مدیریت کاربران با کد شخصی', tab: 'users', build: async m => {
    const code = el('input', {placeholder: 'کد شخصی دائمی کاربر (مثلاً AB12CD34)', dir: 'ltr', maxLength: 24});
    const go = async () => {
      const c = (code.value || '').trim();
      if (!c) throw new Error('کد شخصی کاربر را وارد کنید.');
      const res = await api('admin/users?code=' + encodeURIComponent(c));
      if (!res.found) throw new Error('کاربری با این کد پیدا نشد.');
      show(PAGES.adminUser(res.user));
    };
    code.onkeydown = e => { if (e.key === 'Enter') go().catch(x => toast(x.message || String(x), 'bad')); };
    m.append(card(el('h3', {}, ico('search'), 'جستجوی کاربر با کد شخصی'),
      T('p', 'کد شخصی دائمی هر کاربر را وارد کنید. این کد حتی پس از پایان اشتراک یا غیرفعال شدن حساب تغییر نمی‌کند.', 'muted small'),
      code, btn('جستجو و مدیریت کاربر', go, '', 'search'),
      T('p', 'کد شخصی هر کاربر در بخش حساب/پروفایل او در ربات و Mini App نمایش داده می‌شود.', 'muted small')));
  }}),

  adminUser: u => ({title: u.name || 'مدیریت کاربر', tab: 'users', subtitle: 'کد شخصی: ' + u.personal_code, build: async m => {
    const apply = async (body, confirmText, danger = false) => {
      if (confirmText && !await confirmDialog({title: 'تأیید عملیات', text: confirmText + ' این تغییر در گزارش عملیات ثبت می‌شود و هیچ داده‌ای حذف نمی‌شود.', confirmText: 'بله، انجام شود', danger})) return;
      const nu = await api(`admin/users/${u.user_id}`, 'POST', body);
      toast('عملیات انجام و ثبت شد.', 'ok');
      show(PAGES.adminUser(nu));
    };
    const demo = u.demo_active ? `فعال تا ${u.demo_expires_at} (${fa(u.demo_days_left)} روز مانده)`
      : u.demo_converted ? 'به حساب دائمی تبدیل شده' : u.demo_cleaned ? 'تمام‌شده؛ داده‌های آزمایشی پاک شد'
      : u.demo_expired ? 'تمام‌شده' : 'ندارد';
    m.append(card(el('h3', {}, ico(u.active ? 'user' : 'ban'), (u.name || '—') + (u.active ? '' : ' — غیرفعال/مسدود')),
      T('p', `@${u.username || '—'} · شناسه تلگرام: ${u.telegram_id}`, 'muted small'),
      T('p', `نقش: ${u.role_label} · عضویت: ${u.created}`, 'muted small'),
      T('h4', 'کد شخصی دائمی'),
      el('div', {className: 'row'}, el('input', {value: u.personal_code, readOnly: true, dir: 'ltr', className: 'code'}),
        btn('کپی', () => copyText(u.personal_code, 'کد شخصی کپی شد'), 'alt', 'copy')),
      T('p', `اشتراک: ${u.subscription_active ? (u.subscription_plan || '') + ' فعال تا ' + u.subscription + ' (' + fa(u.subscription_days_left) + ' روز مانده)' : (u.subscription ? 'منقضی از ' + u.subscription : 'ندارد')}`),
      T('p', `دوره آزمایشی: ${demo}`, 'small'),
      el('div', {className: 'grid'},
        el('div', {className: 'stat'}, T('div', fa((u.credits || {}).remaining || 0), 'n'), T('div', 'اعتبار باقی‌مانده', 'l')),
        el('div', {className: 'stat'}, T('div', money(u.wallet), 'n'), T('div', 'کیف پول', 'l')))));
    const days = el('input', {placeholder: 'تعداد روز دلخواه', inputMode: 'numeric'});
    const creditVal = el('input', {placeholder: 'تعداد اعتبار (مثبت/منفی)', inputMode: 'numeric'});
    m.append(card(el('h3', {}, ico('clock'), 'اشتراک'),
      el('div', {className: 'btnrow'},
        btn('+۳۰ روز', () => apply({type: 'days', value: 30}, '۳۰ روز به اشتراک اضافه شود؟'), 'alt sm'),
        btn('+۳۶۵ روز', () => apply({type: 'days', value: 365}, '۳۶۵ روز به اشتراک اضافه شود؟'), 'alt sm'),
        btn('−۷ روز', () => apply({type: 'reduce_days', value: 7}, '۷ روز از اشتراک کم شود؟'), 'alt sm'),
        btn('−۳۰ روز', () => apply({type: 'reduce_days', value: 30}, '۳۰ روز از اشتراک کم شود؟'), 'alt sm'),
        btn('صفر کردن', () => apply({type: 'days', value: 0}, 'کل اشتراک فعال صفر شود؟', true), 'bad sm')),
      el('div', {className: 'row'}, el('div', {className: 'grow'}, days),
        btn('افزودن روز', async () => { const v = parseInt(days.value, 10); if (!v) throw new Error('تعداد روز را وارد کنید.'); await apply({type: 'days', value: v}, `${v} روز به اشتراک اضافه شود؟`); }, 'alt sm'),
        btn('کسر روز', async () => { const v = parseInt(days.value, 10); if (!v) throw new Error('تعداد روز را وارد کنید.'); await apply({type: 'reduce_days', value: v}, `${v} روز از اشتراک کم شود؟`); }, 'bad sm')),
      el('div', {className: 'btnrow'},
        btn('نوع: ماهانه', () => apply({type: 'plan', plan: 'MONTHLY'}, 'نوع اشتراک به ماهانه تغییر کند؟'), 'alt sm'),
        btn('نوع: سالانه', () => apply({type: 'plan', plan: 'YEARLY'}, 'نوع اشتراک به سالانه تغییر کند؟'), 'alt sm'))));
    m.append(card(el('h3', {}, ico('bolt'), 'اعتبار ساخت برنامه'),
      T('p', `اشتراک ${fa((u.credits || {}).included || 0)} · بسته ${fa((u.credits || {}).purchased || 0)} · ادمین ${fa((u.credits || {}).admin || 0)} · مصرف ${fa((u.credits || {}).used || 0)}`, 'muted small'),
      el('div', {className: 'btnrow'},
        btn('+۵ اعتبار', () => apply({type: 'credits', value: 5}, '۵ اعتبار اضافه شود؟'), 'alt sm'),
        btn('−۵ اعتبار', () => apply({type: 'credits', value: -5}, '۵ اعتبار کم شود؟'), 'alt sm')),
      el('div', {className: 'row'}, el('div', {className: 'grow'}, creditVal),
        btn('اعمال تعداد دلخواه', async () => { const v = parseInt(creditVal.value, 10); if (!v) throw new Error('تعداد اعتبار را وارد کنید.'); await apply({type: 'credits', value: v}, `${v} اعتبار اعمال شود؟`); }, 'alt sm'))));
    const wamt = el('input', {placeholder: 'مبلغ (مثلاً 100000 یا -50000)', inputMode: 'numeric', dir: 'ltr'});
    const wreason = el('input', {placeholder: 'دلیل تنظیم مالی (الزامی)'});
    m.append(card(el('h3', {}, ico('wallet'), 'کیف پول'),
      wamt, wreason,
      btn('اعمال تنظیم کیف پول', async () => {
        const v = parseInt((wamt.value || '').replace(/[^\d-]/g, ''), 10);
        if (!v) throw new Error('مبلغ را درست وارد کنید.');
        if ((wreason.value || '').trim().length < 2) throw new Error('دلیل را بنویسید.');
        await apply({type: 'wallet', value: v, reason: wreason.value.trim()}, `مبلغ ${money(v)} به کیف پول اعمال شود؟`, true);
      }, '', 'wallet')));
    m.append(card(el('h3', {}, ico('key'), 'کنترل دسترسی'),
      T('p', 'غیرفعال‌سازی یا مسدودسازی فقط دسترسی را می‌بندد؛ تاریخچه مالی، اشتراک و داده‌های حسابداری حذف نمی‌شوند.', 'muted small'),
      el('div', {className: 'btnrow'},
        btn(u.active ? 'غیرفعال‌سازی حساب' : 'فعال‌سازی حساب', () => apply({type: 'active', value: u.active ? 0 : 1}, u.active ? 'دسترسی این حساب غیرفعال شود؟' : 'دسترسی این حساب فعال شود؟', u.active), u.active ? 'bad sm' : '', 'ban'),
        btn(u.active ? 'مسدود کردن' : 'رفع مسدودی', () => apply({type: 'block', value: u.active ? 1 : 0}, u.active ? 'این حساب مسدود شود؟' : 'مسدودی این حساب برداشته شود؟', u.active), 'alt sm', 'ban'))));
    const hist = card(el('h3', {}, ico('receipt'), 'تاریخچه مالی و اشتراک'));
    (u.subscriptions || []).forEach(s => hist.append(T('p', `اشتراک #${s.id} · ${s.plan} · ${s.starts} → ${s.ends}`, 'small')));
    (u.invoices || []).forEach(i => hist.append(T('p', `فاکتور #${i.id} · ${i.plan} · ${money(i.amount)} · ${i.status} · ${i.created}`, 'small')));
    (u.wallet_transactions || []).forEach(t => hist.append(T('p', `کیف پول: ${t.amount > 0 ? '+' : ''}${money(t.amount)} · ${KIND_LABEL[t.kind] || t.kind}${t.description ? ' · ' + t.description : ''} · ${t.created}`, 'small')));
    (u.credit_history || []).forEach(e => hist.append(T('p', `اعتبار: ${e.amount > 0 ? '+' : ''}${fa(e.amount)} · ${SOURCE_LABEL[e.source] || e.source} · ${e.created}`, 'small')));
    (u.activity || []).forEach(e => hist.append(T('p', `فعالیت: ${e.type} · ${e.summary || ''} · ${e.created}`, 'small')));
    if (!(u.subscriptions || []).length && !(u.invoices || []).length && !(u.wallet_transactions || []).length && !(u.activity || []).length) hist.append(T('p', 'تاریخچه‌ای ثبت نشده است.', 'muted center'));
    m.append(hist);
    m.append(el('div', {className: 'btnrow'}, btn('بازگشت به جستجوی کاربر', () => route('users'), 'alt', 'search')));
  }}),

  dashboard: () => ({title: 'داشبورد مدیریت', tab: 'dashboard', build: async m => {
    const d = await api('admin/dashboard?days=30');
    const stats = (cls, ...pairs) => el('div', {className: 'grid ' + cls},
      ...pairs.map(([label, value]) => el('div', {className: 'stat'}, T('div', typeof value === 'number' ? fa(value) : value, 'n'), T('div', label, 'l'))));
    m.append(card(T('h3', 'مربیان'), stats('three', ['کل', d.users.total_coaches], ['اشتراک فعال', d.users.paid_active],
      ['آزمایشی', d.users.demo_active], ['بدون دسترسی', d.users.no_access], ['منقضی', d.users.expired_subscriptions],
      ['در حال انقضا', d.users.expiring_soon], ['جدید (۳۰ روز)', d.users.new_coaches])));
    m.append(card(T('h3', 'مالی'),
      stats('', ['درآمد کل', money(d.finance.revenue_total)], ['امروز', money(d.finance.revenue_today)],
        ['۷ روز اخیر', money(d.finance.revenue_week)], ['۳۰ روز اخیر', money(d.finance.revenue_month)]),
      stats('three', ['رسید در انتظار', d.finance.pending_payments], ['تأییدشده', d.finance.confirmed_payments], ['ردشده', d.finance.rejected_payments]),
      T('p', `موجودی کیف پول‌ها (بدهی پلتفرم، نه درآمد): ${money(d.finance.wallet_total_balance)}`, 'muted')));
    m.append(card(T('h3', 'فعالیت'), stats('three', ['کل برنامه‌ها', d.activity.plans_created], ['برنامه (۳۰ روز)', d.activity.plans_created_in_range],
      ['لینک آنلاین', d.activity.online_links], ['خروجی آفلاین', d.activity.offline_exports], ['معرفی موفق', d.activity.successful_referrals])));
    m.append(card(el('h3', {}, ico('inbox'), 'پیام به کاربران'),
      T('p', 'ارسال پیام همگانی به کاربران ربات یا پیام خصوصی با کد شخصی کاربر.', 'muted small'),
      el('div', {className: 'btnrow'},
        btn('پیام همگانی', () => { pendingMsgMode = 'broadcast'; route('messages'); }, '', 'inbox'),
        btn('پیام خصوصی', () => { pendingMsgMode = 'private'; route('messages'); }, 'alt', 'user'))));
  }}),

  messages: () => ({title: 'پیام‌ها به کاربران', tab: 'messages', build: async m => {
    const d = await api('admin/messages');
    const total = d.users || 0;
    const mode = pendingMsgMode; pendingMsgMode = null;
    const statBox = (label, value) => el('div', {className: 'stat'}, T('div', fa(value), 'n'), T('div', label, 'l'));
    const resultView = (r, kind) => {
      const box = el('div', {className: 'msg-result'});
      if (kind === 'broadcast') {
        box.append(T('h4', 'خلاصه‌ی ارسال'),
          el('div', {className: 'grid'}, statBox('کل گیرندگان', r.total), statBox('ارسال‌شده', r.sent),
            statBox('ناموفق', r.failed), statBox('ربات مسدود', r.blocked)),
          T('p', `زمان ارسال: ${(Number(r.duration_ms || 0) / 1000).toFixed(1)} ثانیه` + (r.media === 'photo' ? ' · نوع: تصویر' : ''), 'muted small'));
        (r.failures || []).slice(0, 10).forEach(f => box.append(T('p', `• ${f.name || f.code || f.chat_id}: ${f.reason || 'ناموفق'}`, 'muted small')));
      } else {
        const verb = r.media === 'photo' ? 'تصویر' : 'پیام';
        box.append(T('p', r.ok ? `${verb} با موفقیت ارسال شد.` : `ارسال ناموفق بود: ${r.error || 'خطای تلگرام'}`, r.ok ? 'plus' : 'minus'));
      }
      return box;
    };
    const imagePicker = () => {
      const input = el('input', {type: 'file', accept: 'image/jpeg,image/png,image/webp'});
      const preview = el('div', {className: 'msg-preview'});
      preview.hidden = true;
      let selected = null, url = null;
      const clear = () => {
        selected = null;
        if (url) { URL.revokeObjectURL(url); url = null; }
        preview.hidden = true; preview.replaceChildren(); input.value = '';
      };
      input.onchange = () => {
        const f = input.files && input.files[0];
        clear();
        if (!f) return;
        if (!/^image\/(jpeg|png|webp)$/.test(f.type)) { toast('فقط تصویر JPG، PNG یا WebP مجاز است.', 'bad'); return; }
        if (f.size > 8 * 1024 * 1024) { toast('حجم تصویر حداکثر ۸ مگابایت است.', 'bad'); return; }
        selected = f; url = URL.createObjectURL(f);
        preview.replaceChildren(el('img', {src: url, alt: 'پیش‌نمایش تصویر'}),
          btn('حذف تصویر', clear, 'sm alt', 'trash'));
        preview.hidden = false;
      };
      return {input, preview, clear, get selected() { return selected; }};
    };
    const checkMessage = (text, file) => {
      if (!text && !file) throw new Error('متن پیام یا یک تصویر انتخاب کنید.');
      if (file && text.length > 1024) throw new Error('کپشن تصویر حداکثر ۱۰۲۴ کاراکتر است.');
    };
    const attachImage = (form, file) => {
      if (file) form.append('image', file, file.name || 'image.jpg');
    };

    const bPick = imagePicker();
    const bText = el('textarea', {placeholder: 'متن پیام یا کپشن تصویر…', rows: 4, maxLength: 3500});
    const bOut = el('div');
    const broadcastCard = card(el('h3', {}, ico('inbox'), 'پیام همگانی'),
      T('p', `این پیام برای همه‌ی ${fa(total)} کاربری که ربات را شروع کرده‌اند ارسال می‌شود.`, 'muted small'),
      T('label', 'متن پیام (برای تصویر: کپشن اختیاری)'), bText,
      T('label', 'تصویر (اختیاری)'), bPick.input, bPick.preview, bOut,
      btn(`ارسال همگانی به ${fa(total)} کاربر`, async () => {
        const file = bPick.selected;
        const text = (bText.value || '').trim();
        checkMessage(text, file);
        if (!total) throw new Error('هنوز کاربری در ربات ثبت نشده است.');
        const go = await confirmDialog({title: 'ارسال پیام همگانی',
          text: file ? `این تصویر${text ? ' و متن آن' : ' (بدون متن)'} برای ${fa(total)} کاربر ربات ارسال می‌شود. ادامه می‌دهید؟`
            : `این پیام برای ${fa(total)} کاربر ربات ارسال می‌شود. ادامه می‌دهید؟`, confirmText: 'ادامه'});
        if (!go) return;
        const request_id = 'b' + Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
        const form = new FormData();
        form.append('text', text); form.append('request_id', request_id); attachImage(form, file);
        const r = await api('admin/messages/broadcast', 'POST', form);
        bOut.replaceChildren(resultView(r, 'broadcast'));
        if (r.duplicate) toast('این پیام قبلاً ارسال شده بود و دوباره فرستاده نشد.', 'ok');
        else { bText.value = ''; bPick.clear(); toast('ارسال همگانی تمام شد.', 'ok'); }
      }, '', 'inbox'));
    broadcastCard.id = 'msg-broadcast';

    const code = el('input', {placeholder: 'کد شخصی دائمی کاربر (مثلاً AB12CD34)', dir: 'ltr', maxLength: 24});
    const found = el('div');
    const composer = el('div', {className: 'msg-composer'});
    composer.hidden = true;
    const pOut = el('div');
    const pPick = imagePicker();
    const pText = el('textarea', {placeholder: 'متن پیام یا کپشن تصویر…', rows: 4, maxLength: 3500});
    let recipient = null;
    const lookup = async () => {
      const c = (code.value || '').trim();
      if (!c) throw new Error('کد شخصی کاربر را وارد کنید.');
      const res = await api('admin/messages/user?code=' + encodeURIComponent(c));
      if (!res.found) {
        recipient = null; composer.hidden = true; pOut.replaceChildren();
        found.replaceChildren(T('p', 'کاربری با این کد پیدا نشد.', 'minus'));
        return;
      }
      recipient = res.user;
      pOut.replaceChildren(); pPick.clear();
      found.replaceChildren(card(el('h4', {}, ico('user'), 'گیرنده'),
        T('p', recipient.name || '—', 'nm'),
        T('p', [recipient.username ? '@' + recipient.username : null, recipient.role_label,
          'وضعیت: ' + (recipient.active ? 'فعال' : 'غیرفعال')].filter(Boolean).join(' · '), 'muted small'),
        T('p', `کد شخصی: ${recipient.personal_code}`, 'small ltr')));
      composer.hidden = false;
      pText.value = '';
    };
    code.onkeydown = e => { if (e.key === 'Enter') lookup().catch(x => toast(x.message || String(x), 'bad')); };
    composer.append(T('p', 'این پیام فقط برای گیرنده‌ی بالا ارسال می‌شود.', 'muted small'),
      T('label', 'متن پیام (برای تصویر: کپشن اختیاری)'), pText,
      T('label', 'تصویر (اختیاری)'), pPick.input, pPick.preview, pOut,
      btn('ارسال پیام خصوصی', async () => {
        if (!recipient) throw new Error('ابتدا کاربر را پیدا کنید.');
        const file = pPick.selected;
        const text = (pText.value || '').trim();
        checkMessage(text, file);
        const target = `«${recipient.name || '—'}» (کد ${recipient.personal_code || code.value.trim()})`;
        const go = await confirmDialog({title: 'ارسال پیام خصوصی',
          text: file ? `تصویر${text ? ' و متن آن' : ' (بدون متن)'} برای ${target} ارسال شود؟`
            : `پیام برای ${target} ارسال شود؟`, confirmText: 'ادامه'});
        if (!go) return;
        const request_id = 'p' + Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
        const form = new FormData();
        form.append('user_id', String(recipient.user_id));
        form.append('code', recipient.personal_code || code.value.trim());
        form.append('text', text); form.append('request_id', request_id); attachImage(form, file);
        const r = await api('admin/messages/private', 'POST', form);
        pOut.replaceChildren(resultView(r, 'private'));
        if (r.ok) { pText.value = ''; pPick.clear(); toast(r.media === 'photo' ? 'تصویر ارسال شد.' : 'پیام ارسال شد.', 'ok'); }
        else if (!r.duplicate) toast('ارسال ناموفق بود.', 'bad');
      }, '', 'upload'));
    const privateCard = card(el('h3', {}, ico('user'), 'پیام خصوصی'),
      T('p', 'کد شخصی دائمی کاربر را وارد کنید، گیرنده را ببینید و سپس پیام را بنویسید.', 'muted small'),
      T('label', 'کد شخصی کاربر'), code,
      btn('یافتن کاربر', lookup, 'alt', 'search'),
      found, composer);
    privateCard.id = 'msg-private';

    m.append(broadcastCard, privateCard);
    if (mode === 'private') requestAnimationFrame(() => privateCard.scrollIntoView({behavior: 'smooth', block: 'start'}));
    else if (mode === 'broadcast') requestAnimationFrame(() => broadcastCard.scrollIntoView({behavior: 'smooth', block: 'start'}));
  }}),

  exercises: () => ({title: 'کتابخانه‌ی حرکات و رسانه', tab: 'exercises', build: async m => {
    const input = el('input', {placeholder: 'جستجوی حرکت'});
    const list = el('div', {className: 'page'});
    let group = '';
    const groupSel = el('select', {}, el('option', {value: '', textContent: 'همه‌ی گروه‌ها'}));
    const load = async () => {
      list.replaceChildren(SKELETON());
      try {
        const q = new URLSearchParams({q: input.value, limit: '40'});
        if (group) q.set('group', group);
        const d = await api('admin/exercises?' + q.toString());
        if (groupSel.options.length === 1 && d.groups) d.groups.forEach(g => groupSel.append(el('option', {value: g, textContent: g})));
        const s = d.stats;
        list.replaceChildren(card(el('h3', {}, ico('chart'), 'وضعیت کتابخانه'),
          T('p', `کل: ${fa(s.total)} · بدون GIF: ${fa(s.no_gif)} · بدون عکس: ${fa(s.no_image)} · بدون MP4: ${fa(s.no_mp4)} · بدون لینک: ${fa(s.no_url)}`, 'muted small')),
          ...d.items.map(ex => {
            const row = el('div', {className: 'item'}, el('div', {className: 'grow'},
              el('div', {className: 'nm'}, el('span', {}, ex.name), (ex.media || []).length ? mediaIcons(ex.media) : null), T('div', ex.group, 'meta')));
            if ((ex.media || []).length) row.append(iconBtn('eye', 'پیش‌نمایش حرکت', () => openExercisePreview(ex), 'iconbtn sm'));
            row.append(btn('مدیریت', () => show(PAGES.exerciseAdmin(ex), true), 'sm alt'));
            return row;
          }));
        if (!d.items.length) list.replaceChildren(card(EMPTY('حرکتی پیدا نشد.', 'search')));
      } catch (x) { list.replaceChildren(el('div', {className: 'error-box'}, x.message || String(x))); }
    };
    let timer; input.oninput = () => { clearTimeout(timer); timer = setTimeout(load, 280); };
    groupSel.onchange = () => { group = groupSel.value; load(); };
    const nt = el('input', {placeholder: 'نام حرکت جدید (فارسی)'});
    const ng = el('select', {}, ...(await api('admin/exercises?limit=1')).groups.map(g => el('option', {value: g, textContent: g})));
    m.append(details('حرکت جدید', 'plus', false, nt, ng, btn('افزودن حرکت', async () => {
      await api('admin/exercises', 'POST', {name: nt.value, group: ng.value});
      toast('حرکت اضافه شد.', 'ok'); nt.value = ''; load();
    })), input, groupSel, list);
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
    m.append(card(el('h3', {}, ico('edit'), 'مشخصات حرکت'), T('label', 'نام حرکت'), name,
      T('label', 'گروه عضلانی'), group, T('label', 'لینک ویدئو'), url,
      T('label', 'آموزش متنی'), instr,
      el('div', {className: 'btnrow'},
        btn('ذخیره‌ی مشخصات', async () => {
          await api(`admin/exercises/${d.id}`, 'PUT', {name: name.value, group: group.value,
            url: url.value.trim() || undefined, clear_url: !url.value.trim(), instructions: instr.value});
          toast('ذخیره شد.', 'ok'); reload('exercises');
        }),
        btn('پیش‌نمایش', () => openExercisePreview(ex), 'alt', 'eye'),
        btn('حذف/غیرفعال‌سازی حرکت', async () => {
          if (!await confirmDialog({title: 'حذف حرکت', text: 'این حرکت حذف یا غیرفعال شود؟ اگر در برنامه‌ای استفاده شده باشد فقط بایگانی می‌شود.', confirmText: 'حذف', danger: true})) return;
          await api(`admin/exercises/${d.id}`, 'DELETE'); toast('انجام شد.', 'ok'); reload('exercises');
        }, 'bad', 'trash'))));
    for (const kind of ['gif', 'image', 'mp4']) {
      const has = (d.media || []).includes(kind);
      const c = card(el('h3', {}, ico(MEDIA_ICON_NAMES[kind]), `${kind.toUpperCase()}`, T('span', has ? 'موجود' : 'ثبت نشده', 'tag ' + (has ? 'ok' : 'bad'))));
      const prevWrap = el('div');
      if (has) {
        (async () => {
          try {
            const blobUrl = await apiBlob(`exercises/${d.id}/media/${kind}`);
            prevWrap.append(kind === 'mp4' ? el('video', {src: blobUrl, controls: true, className: 'preview-media'})
              : el('img', {src: blobUrl, alt: d.name, className: 'preview-media'}));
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
            toast('ذخیره شد.', 'ok'); reload('exercises');
          }, '', 'upload'),
          has ? btn('حذف این رسانه', async () => {
            if (!await confirmDialog({title: 'حذف رسانه', text: 'این رسانه حذف شود؟ رسانه‌های دیگر حرکت دست نمی‌خورند.', confirmText: 'حذف', danger: true})) return;
            await api(`admin/exercises/${d.id}/media/${kind}`, 'DELETE'); reload('exercises');
          }, 'alt', 'trash') : null));
      m.append(c);
    }
  }}),
};

/* ------------------------------------------------------------------ boot */
(async () => {
  try {
    await refreshMe();
    const want = new URLSearchParams(tg.initData).get('start_param') || '';
    const ok = (TABS[roleKey()] || []).some(([k]) => k === want);
    route(ok ? want : HOME[roleKey()]);
  } catch (x) {
    root.replaceChildren(el('div', {className: 'card', style: 'margin:24px'},
      T('h3', 'Fit Coach'), T('p', x.message || String(x)),
      T('p', 'لطفاً Mini App را از داخل ربات @imfitcoach_bot باز کنید.', 'muted')));
  }
})();
