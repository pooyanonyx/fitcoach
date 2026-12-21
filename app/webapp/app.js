const tg = window.Telegram.WebApp, root = document.getElementById('root');
tg.ready(); tg.expand();
const css = new CSSStyleSheet();
css.replaceSync(`body{margin:0;font-family:Tahoma,sans-serif;background:var(--tg-theme-secondary-bg-color,#eef2f5);color:var(--tg-theme-text-color,#17212b)}
main{max-width:760px;margin:auto;padding:14px}.card{background:var(--tg-theme-bg-color,#fff);border-radius:14px;padding:14px;margin-bottom:12px}
button,input,textarea{font:inherit;border-radius:10px;padding:9px 12px;margin:3px;border:1px solid #8886;background:transparent;color:inherit}
input,textarea{width:100%;box-sizing:border-box;margin:3px 0}input.s{width:30%}
button{background:var(--tg-theme-button-color,#1b4f72);color:var(--tg-theme-button-text-color,#fff);border:0}small{opacity:.7;display:block}`);
document.adoptedStyleSheets = [css];
// همه‌ی متن‌ها با textContent درج می‌شوند (بدون innerHTML)
function el(tag, props = {}, ...kids) { const e = Object.assign(document.createElement(tag), props); e.append(...kids.filter(Boolean)); return e; }
const card = (...k) => el('div', {className: 'card'}, ...k);
const button = (text, fn) => el('button', {textContent: text, onclick: async e => { e.target.disabled = true; try { await fn(); } catch (x) { tg.showAlert(x.message); } e.target.disabled = false; }});
const ask = text => new Promise(done => tg.showConfirm(text, done));
async function api(path, method = 'GET', body) {
  const r = await fetch('/api/' + path, {method, headers: {Authorization: 'tma ' + tg.initData}, body: body && JSON.stringify(body)});
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || 'خطا در ارتباط');
  return data;
}
async function home() {
  tg.BackButton.hide();
  const me = await api('me');
  root.replaceChildren(
    card(el('h2', {textContent: 'Fit Coach'}), el('p', {textContent: me.subscription ? 'اشتراک تا ' + me.subscription : 'بدون اشتراک'}),
      el('p', {textContent: me.credits}), el('small', {textContent: me.rules}), button('➕ برنامه‌ی جدید', () => editor(me))),
    ...me.plans.map(p => card(el('h3', {textContent: p.title}),
      el('small', {textContent: `${p.athlete || 'برنامه‌ی مستقل'} · ${p.sessions} جلسه · ${p.items} حرکت` + (p.until ? ` · لینک تا ${p.until}` : '')}),
      button('🔗 لینک', async () => {
        if (!await ask(me.linkRules)) return;
        const {url} = await api(`plans/${p.id}/link`, 'POST');
        root.prepend(card(el('input', {value: url, readOnly: true, dir: 'ltr', onclick: e => e.target.select()}),
          button('ارسال در تلگرام', async () => tg.openTelegramLink('https://t.me/share/url?url=' + encodeURIComponent(url)))));
        scrollTo(0, 0);
      }),
      p.until && button('لغو لینک', async () => { await api(`plans/${p.id}/link`, 'DELETE'); await home(); }),
      ...['pdf', 'xlsx', 'txt', 'html'].map(k => button(k.toUpperCase(), async () => { await api(`plans/${p.id}/${k}`, 'POST'); tg.showAlert('به چت شما با ربات فرستاده شد.'); })),
      button('🗑 حذف', async () => { if (await ask('برنامه و لینک آن برای همیشه حذف شود؟ اعتبار برنمی‌گردد.')) { await api(`plans/${p.id}`, 'DELETE'); await home(); } }))));
}
function editor(me) {
  tg.BackButton.show();
  const title = el('input', {placeholder: 'نام برنامه', maxLength: 120}), list = el('div'), sessions = [];
  function addSession() {
    const s = {items: []}, items = el('div'), results = el('div');
    s.title = el('input', {placeholder: `نام جلسه ${sessions.length + 1} (اختیاری)`, maxLength: 80});
    s.notes = el('textarea', {placeholder: 'راهنمای جلسه (اختیاری)', maxLength: 1000});
    let timer;
    const search = el('input', {placeholder: '🔍 جستجوی حرکت', oninput: () => { clearTimeout(timer); timer = setTimeout(find, 300); }});
    async function find() {
      const rows = await api('exercises?q=' + encodeURIComponent(search.value));
      results.replaceChildren(...rows.map(x => button('+ ' + x.name, async () => {
        const f = ['ست', 'تکرار', 'استراحت (ثانیه)'].map((t, i) => el('input', {className: 's', placeholder: t, inputMode: i === 1 ? 'text' : 'numeric'}));
        const item = {id: x.id, f}, row = el('div', {}, el('b', {textContent: x.name}), button('✕', async () => { s.items.splice(s.items.indexOf(item), 1); row.remove(); }), el('div', {}, ...f));
        s.items.push(item); items.append(row);
      })));
    }
    sessions.push(s);
    list.append(card(s.title, s.notes, items, search, results));
  }
  addSession();
  root.replaceChildren(card(el('h2', {textContent: 'برنامه‌ی جدید'}), title, el('small', {textContent: me.rules + ' ' + me.linkRules})), list,
    button('➕ جلسه', async () => addSession()),
    button('✅ ذخیره (۱ اعتبار)', async () => {
      await api('plans', 'POST', {title: title.value, sessions: sessions.map(s => ({title: s.title.value, notes: s.notes.value,
        items: s.items.map(i => ({id: i.id, sets: i.f[0].value, reps: i.f[1].value, rest: i.f[2].value}))}))});
      await home();
    }));
}
tg.BackButton.onClick(() => home());
home().catch(e => root.replaceChildren(card(el('p', {textContent: e.message}))));
