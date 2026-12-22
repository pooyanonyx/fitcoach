// Fit Coach Mini App — polished coaching workspace (coach / admin / visitor / athlete)
const tg = window.Telegram.WebApp;
const root = document.getElementById('root');
root.classList.remove('boot');
tg.ready(); tg.expand();
try {
  tg.setHeaderColor && tg.setHeaderColor('#0f766e');
  tg.setBackgroundColor && tg.setBackgroundColor('#f1f5f9');
  tg.disableVerticalSwipes && tg.disableVerticalSwipes();
} catch (_) {}

/* ------------------------------------------------------------------ styles */
const css = new CSSStyleSheet();
css.replaceSync(`
*,*::before,*::after{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
:root{
  --bg:#f1f5f9;--bg2:#e2e8f0;--card:#ffffff;--card2:#f8fafc;--ink:#0f172a;--soft:#64748b;
  --line:#e2e8f0;--brand:#0f766e;--brand2:#14b8a6;--brandInk:#ffffff;--accent:#f59e0b;
  --ok:#15803d;--okBg:#dcfce7;--bad:#b91c1c;--badBg:#fee2e2;--warn:#b45309;--warnBg:#fef3c7;
  --info:#1d4ed8;--infoBg:#dbeafe;--radius:18px;--radiusSm:12px;
  --shadow:0 1px 2px rgba(15,23,42,.05),0 8px 24px -12px rgba(15,23,42,.18);
  --shadowLg:0 24px 60px -20px rgba(15,23,42,.35);
  --ease:cubic-bezier(.22,.68,0,1);
}
@media (prefers-color-scheme:dark){:root{
  --bg:#0b1220;--bg2:#0f1a2e;--card:#111c31;--card2:#152239;--ink:#e8eef7;--soft:#94a3b8;
  --line:#22324d;--brand:#14b8a6;--brand2:#2dd4bf;--brandInk:#062a27;--accent:#fbbf24;
  --ok:#4ade80;--okBg:#103a23;--bad:#f87171;--badBg:#3b1416;--warn:#fbbf24;--warnBg:#3a2a08;
  --info:#93c5fd;--infoBg:#11264d;
  --shadow:0 1px 2px rgba(0,0,0,.35),0 10px 28px -14px rgba(0,0,0,.7);
  --shadowLg:0 24px 60px -20px rgba(0,0,0,.8);
}}
html,body{margin:0;padding:0;background:var(--bg);color:var(--ink);overflow-x:clip;max-width:100%;
  font-family:Vazirmatn,"Segoe UI",Tahoma,system-ui,sans-serif;line-height:1.75;font-size:15px;
  -webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility}
body{min-height:100vh;background:
  radial-gradient(1200px 400px at 100% -10%,rgba(20,184,166,.14),transparent 60%),
  radial-gradient(900px 400px at -10% 0%,rgba(15,118,110,.10),transparent 55%),var(--bg)}
body.modal-open{overflow:hidden}
#root{max-width:1060px;width:100%;min-width:0;margin:0 auto;min-height:100vh;display:flex;flex-direction:column;
  animation:appIn .35s var(--ease)}
@keyframes appIn{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
/* boot loader */
.boot{min-height:100vh;align-items:center;justify-content:center;gap:12px;display:flex;flex-direction:column}
.boot-logo{width:68px;height:68px;border-radius:22px;display:grid;place-items:center;font-weight:900;
  font-size:1.5rem;color:#fff;background:linear-gradient(135deg,#0f766e,#2dd4bf);box-shadow:var(--shadowLg);
  animation:pulse 1.6s ease-in-out infinite}
@keyframes pulse{0%,100%{transform:scale(1)}50%{transform:scale(1.06)}}
.boot-title{font-weight:900;font-size:1.3rem;letter-spacing:.5px}
.boot-sub{color:var(--soft);font-size:.85rem}
.boot-bar{width:180px;height:6px;border-radius:999px;background:var(--line);overflow:hidden}
.boot-bar span{display:block;height:100%;width:40%;border-radius:999px;background:linear-gradient(90deg,var(--brand),var(--brand2));
  animation:slide 1.2s ease-in-out infinite}
@keyframes slide{0%{transform:translateX(-120%)}100%{transform:translateX(320%)}}
/* header */
header{position:sticky;top:0;z-index:30;display:flex;align-items:center;gap:10px;
  padding:calc(10px + env(safe-area-inset-top)) 14px 10px;
  background:linear-gradient(135deg,rgba(15,118,110,.96),rgba(20,184,166,.92));
  color:#fff;box-shadow:0 4px 24px -8px rgba(15,118,110,.55);backdrop-filter:blur(10px);min-width:0}
header .brandmark{width:38px;height:38px;border-radius:12px;display:grid;place-items:center;font-weight:900;
  font-size:.9rem;background:rgba(255,255,255,.18);border:1px solid rgba(255,255,255,.28);flex:0 0 auto}
header h1{font-size:1.02rem;margin:0;flex:1 1 auto;min-width:0;font-weight:800;display:flex;flex-direction:column;line-height:1.4;overflow:hidden}
header h1 span{font-size:.72rem;font-weight:500;opacity:.85;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
header .back{background:rgba(255,255,255,.18);border:1px solid rgba(255,255,255,.25);color:#fff;border-radius:12px;
  width:38px;height:38px;min-width:38px;cursor:pointer;padding:0;flex:0 0 auto;transition:.2s var(--ease);
  display:inline-flex;align-items:center;justify-content:center}
header .back .ico{width:20px;height:20px}
header .back:hover{background:rgba(255,255,255,.28)}
header .chip{background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.25);border-radius:999px;
  padding:4px 10px;font-size:.72rem;font-weight:700;white-space:nowrap;flex:0 0 auto}
/* layout */
main{flex:1;padding:16px 14px calc(104px + env(safe-area-inset-bottom));width:100%;min-width:0;max-width:100%}
nav{position:fixed;bottom:0;left:0;right:0;z-index:25;background:color-mix(in srgb,var(--card) 90%,transparent);
  border-top:1px solid var(--line);padding-bottom:env(safe-area-inset-bottom);max-width:100vw;
  box-shadow:0 -8px 30px -18px rgba(15,23,42,.35);backdrop-filter:blur(14px)}
nav .inner{display:flex;max-width:1060px;margin:0 auto;overflow-x:auto;scrollbar-width:none;gap:2px;padding:4px 6px}
nav .inner::-webkit-scrollbar{display:none}
nav button{flex:1 1 0;min-width:56px;max-width:150px;background:none;border:0;color:var(--soft);padding:7px 4px 6px;font:inherit;
  font-size:.72rem;cursor:pointer;display:flex;flex-direction:column;align-items:center;gap:3px;border-radius:12px;
  transition:color .2s,background .2s,transform .15s;white-space:nowrap;overflow:hidden}
nav button .ic{display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;line-height:0}
nav button .ic .ico{width:20px;height:20px}
nav button>span:last-child{max-width:100%;overflow:hidden;text-overflow:ellipsis}
nav button:hover{color:var(--ink);background:var(--card2);box-shadow:none}
nav button.on{color:var(--brand);font-weight:800;background:color-mix(in srgb,var(--brand) 10%,transparent)}
/* cards */
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);padding:16px;
  margin-bottom:14px;box-shadow:var(--shadow);animation:rise .3s var(--ease) both}
@keyframes rise{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
.card h3{margin:0 0 8px;font-size:1.02rem;display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-weight:800}
.card h4{margin:12px 0 6px;font-size:.92rem;font-weight:700}
.muted{color:var(--soft);font-size:.84rem}
.small{font-size:.8rem}
.grow{flex:1;min-width:0}
.hero{background:linear-gradient(135deg,#0f766e,#14b8a6 55%,#0ea5e9);color:#fff;border:0;position:relative;overflow:hidden}
.hero::after{content:"";position:absolute;width:220px;height:220px;border-radius:50%;
  background:rgba(255,255,255,.12);top:-90px;left:-60px}
.hero h2{margin:0 0 6px;font-size:1.35rem;font-weight:900;position:relative;z-index:1}
.hero p{margin:0;opacity:.94;position:relative;z-index:1;font-size:.9rem}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}
.stat{background:var(--card2);border:1px solid var(--line);border-radius:14px;padding:12px;text-align:center;
  transition:transform .2s var(--ease),box-shadow .2s}
.stat:hover{transform:translateY(-2px);box-shadow:var(--shadow)}
.stat .n{font-size:1.35rem;font-weight:900;color:var(--brand);letter-spacing:.2px}
.stat .l{font-size:.76rem;color:var(--soft)}
/* buttons */
button,.btn{font:inherit;border-radius:var(--radiusSm);padding:10px 15px;border:0;background:var(--brand);color:var(--brandInk);
  cursor:pointer;font-weight:700;transition:transform .15s var(--ease),filter .2s,box-shadow .2s,background .2s,opacity .2s;
  display:inline-flex;align-items:center;justify-content:center;gap:6px}
button:hover{filter:brightness(1.07);box-shadow:0 8px 20px -10px color-mix(in srgb,var(--brand) 70%,transparent)}
button:active{transform:translateY(1px) scale(.99)}
button.alt{background:var(--card);color:var(--ink);border:1px solid var(--line)}
button.alt:hover{box-shadow:var(--shadow);background:var(--card2)}
button.ghost{background:transparent;color:var(--brand);border:1px dashed color-mix(in srgb,var(--brand) 45%,transparent)}
button.ok{background:var(--ok);color:#fff}
button.bad{background:var(--bad);color:#fff}
button.sm{padding:6px 10px;font-size:.8rem;border-radius:10px}
button.wide{width:100%}
button:disabled{opacity:.55;cursor:not-allowed;filter:none;box-shadow:none}
button.loading{position:relative}
button.loading>*{visibility:hidden}
button.loading::after{content:"";position:absolute;inset:0;margin:auto;width:14px;height:14px;border-radius:50%;border:2px solid currentColor;border-top-color:transparent;animation:spin .7s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
.btnrow{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
/* forms */
input,textarea,select{font:inherit;width:100%;margin:6px 0;border-radius:var(--radiusSm);padding:11px 13px;
  border:1px solid var(--line);background:var(--card);color:var(--ink);outline:none;transition:border-color .2s,box-shadow .2s}
input:focus,textarea:focus,select:focus{border-color:var(--brand2);box-shadow:0 0 0 4px color-mix(in srgb,var(--brand2) 20%,transparent)}
textarea{resize:vertical;min-height:70px}
label{font-size:.8rem;color:var(--soft);display:block;margin-top:10px;font-weight:600}
.row>input,.row>select,.row>.grow{flex:1;min-width:110px;margin:0}
/* tags */
.tag{display:inline-flex;align-items:center;gap:4px;border-radius:999px;padding:2px 10px;font-size:.75rem;font-weight:700;
  background:color-mix(in srgb,var(--brand) 12%,transparent);color:var(--brand);border:1px solid transparent}
.tag.ok{background:var(--okBg);color:var(--ok)}
.tag.warn{background:var(--warnBg);color:var(--warn)}
.tag.bad{background:var(--badBg);color:var(--bad)}
.tag.info{background:var(--infoBg);color:var(--info)}
/* items/lists */
.item{display:flex;align-items:center;gap:10px;padding:10px 12px;border:1px solid var(--line);border-radius:var(--radiusSm);
  margin:7px 0;background:var(--card);transition:border-color .2s,transform .2s,box-shadow .2s}
.item:hover{border-color:color-mix(in srgb,var(--brand) 35%,var(--line));box-shadow:var(--shadow)}
.item .nm{font-weight:700;font-size:.92rem}
.item .meta{font-size:.77rem;color:var(--soft)}
.iconbtn{background:transparent;border:1px solid var(--line);color:var(--ink);padding:7px 10px;border-radius:10px;font-size:.9rem}
.iconbtn:hover{background:var(--card2);box-shadow:none}
.list{display:flex;flex-direction:column;gap:6px}
.list .line{display:flex;justify-content:space-between;gap:10px;padding:9px 2px;border-bottom:1px dashed var(--line);font-size:.86rem;align-items:center}
.list .line:last-child{border:0}
.plus{color:var(--ok);font-weight:800}.minus{color:var(--bad);font-weight:800}
.center{text-align:center}
.empty{padding:28px 12px;text-align:center;color:var(--soft);display:flex;flex-direction:column;align-items:center;gap:8px}
.empty .big{font-size:2rem}
.skeleton{height:64px;border-radius:var(--radiusSm);margin:8px 0;
  background:linear-gradient(90deg,var(--card2),var(--line),var(--card2));background-size:200% 100%;animation:shimmer 1.2s infinite}
@keyframes shimmer{0%{background-position:200% 0}100%{background-position:-200% 0}}
.error-box{padding:18px;border-radius:var(--radiusSm);background:var(--badBg);color:var(--bad);border:1px solid color-mix(in srgb,var(--bad) 25%,transparent)}
/* tabs/chips */
.pilltabs{display:flex;gap:6px;overflow-x:auto;margin:0 0 12px;padding-bottom:2px;scrollbar-width:none}
.pilltabs::-webkit-scrollbar{display:none}
.pilltabs button{flex:0 0 auto;border-radius:999px;background:var(--card);color:var(--ink);border:1px solid var(--line);padding:6px 13px;font-size:.8rem}
.pilltabs button.on{background:var(--brand);color:var(--brandInk);border-color:transparent;box-shadow:0 8px 18px -10px var(--brand)}
/* plan table */
.ptable{width:100%;border-collapse:separate;border-spacing:0 8px;margin-top:6px}
.ptable th{font-size:.76rem;color:var(--soft);text-align:right;padding:0 10px;font-weight:700}
.ptable td{background:var(--card);border-top:1px solid var(--line);border-bottom:1px solid var(--line);padding:11px 10px;
  font-size:.86rem;vertical-align:middle}
.ptable tr td:first-child{border-right:1px solid var(--line);border-radius:0 var(--radiusSm) var(--radiusSm) 0}
.ptable tr td:last-child{border-left:1px solid var(--line);border-radius:var(--radiusSm) 0 0 var(--radiusSm)}
.ptable tbody tr{transition:transform .2s var(--ease)}
.ptable tbody tr:hover{transform:translateY(-1px)}
.ptable .plan-name{font-weight:800}
.ptable .actions{display:flex;gap:5px;flex-wrap:wrap}
@media (max-width:900px){
  .ptable thead{display:none}
  .ptable,.ptable tbody,.ptable tr,.ptable td{display:block;width:100%}
  .ptable{border-spacing:0}
  .ptable tr{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);margin-bottom:12px;
    padding:10px 12px;box-shadow:var(--shadow)}
  .ptable td{border:0!important;border-radius:0!important;padding:5px 0;background:transparent;display:flex;
    justify-content:space-between;gap:10px;align-items:center;text-align:left}
  .ptable td::before{content:attr(data-label);color:var(--soft);font-size:.76rem;font-weight:700;text-align:right}
  .ptable td.actions{justify-content:flex-start;flex-wrap:wrap;padding-top:8px;border-top:1px dashed var(--line)!important;margin-top:4px}
  .ptable td.actions::before{display:none}
}
/* session editor */
.session{border:1px solid var(--line);border-radius:var(--radius);padding:12px;margin:10px 0;background:var(--card2)}
.session .head{display:flex;gap:8px;align-items:center;margin-bottom:6px;justify-content:space-between}
.session .head h4{margin:0}
.checkout-row{display:flex;justify-content:space-between;gap:10px;padding:7px 0;border-bottom:1px dashed var(--line);font-size:.88rem}
.checkout-row:last-child{border:0}
.checkout-row.total{font-weight:900;font-size:1rem;color:var(--brand)}
/* modal */
.overlay{position:fixed;inset:0;z-index:80;background:rgba(2,6,23,.55);backdrop-filter:blur(4px);
  display:flex;align-items:center;justify-content:center;padding:16px;animation:fade .18s ease}
@keyframes fade{from{opacity:0}to{opacity:1}}
.sheet{background:var(--card);border:1px solid var(--line);border-radius:22px;box-shadow:var(--shadowLg);
  width:min(560px,100%);max-height:88vh;overflow:auto;padding:18px;animation:pop .24s var(--ease)}
@keyframes pop{from{opacity:0;transform:translateY(14px) scale(.97)}to{opacity:1;transform:none}}
.sheet h3{margin:0 0 8px;font-size:1.05rem;font-weight:900}
.sheet .close{float:left}
.preview-media{max-width:100%;max-height:46vh;border-radius:14px;display:block;margin:10px auto;background:#0001}
.preview-empty{padding:18px;border-radius:12px;background:var(--card2);color:var(--soft);text-align:center}
/* toast */
#toast{position:fixed;bottom:92px;right:50%;transform:translate(50%,20px);z-index:120;background:var(--ink);color:var(--bg);
  padding:10px 18px;border-radius:999px;font-size:.84rem;font-weight:700;opacity:0;pointer-events:none;transition:.25s var(--ease);
  box-shadow:var(--shadowLg);max-width:90vw;text-align:center}
#toast.show{opacity:1;transform:translate(50%,0)}
#toast.bad{background:var(--bad);color:#fff}
#toast.ok{background:var(--ok);color:#fff}
/* add exercise picker */
.picker-results{max-height:44vh;overflow:auto;margin-top:8px;padding-left:2px}
.catgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(96px,1fr));gap:6px}
.catgrid button{background:var(--card2);color:var(--ink);border:1px solid var(--line);font-size:.78rem;padding:7px 6px;font-weight:600}
.catgrid button.on{background:var(--brand);color:var(--brandInk);border-color:transparent}
.exrow{display:flex;align-items:center;gap:8px;padding:9px 10px;border:1px solid var(--line);border-radius:12px;margin:6px 0;
  background:var(--card);animation:rise .2s var(--ease) both}
.exrow .exname{font-weight:700;font-size:.9rem}
.exrow .exmeta{font-size:.74rem;color:var(--soft)}
.hr{height:1px;background:var(--line);margin:12px 0}
@media (min-width:860px){
  main{padding:22px 24px 110px}
  header{padding:14px 24px}
}
/* ---- icons + responsive layout system ---- */
.ico{width:18px;height:18px;flex:0 0 auto;display:inline-block;vertical-align:middle}
button .ico{width:16px;height:16px}
button.sm .ico{width:14px;height:14px}
.btn-label{min-width:0;overflow-wrap:anywhere}
.iclab{display:inline-flex;align-items:center;gap:6px;min-width:0;overflow-wrap:anywhere}
.iclab .ico{width:15px;height:15px;color:var(--soft)}
.checkout-row .iclab .ico{color:currentColor;opacity:.75}
.medialist{display:inline-flex;align-items:center;gap:3px;vertical-align:middle;color:var(--soft)}
.medialist .ico{width:14px;height:14px}
.card,.hero,.item,.session,.sheet,.stat,.exrow,.error-box,.empty,.line,.checkout-row{min-width:0;max-width:100%}
.card h3,.sheet h3{flex-wrap:wrap;line-height:1.5}
.card h3>.ico,.sheet h3>.ico{color:var(--brand);width:19px;height:19px}
.hero h2{font-size:clamp(1.15rem,4.4vw,1.35rem)}
.hero p{overflow-wrap:anywhere}
.empty .big{font-size:0;width:48px;height:48px;border-radius:50%;display:grid;place-items:center;
  background:var(--card2);color:var(--soft);border:1px solid var(--line)}
.empty .big .ico{width:22px;height:22px}
.stat .n{font-size:clamp(1.05rem,3.9vw,1.35rem);overflow-wrap:anywhere;line-height:1.5}
.stat-title{font-weight:800;font-size:.9rem;margin:2px 0}
.stat-ic{width:40px;height:40px;border-radius:12px;display:grid;place-items:center;margin:0 auto 6px;
  background:color-mix(in srgb,var(--brand) 10%,transparent);color:var(--brand)}
.stat-ic .ico{width:21px;height:21px}
.row>*,.btnrow>*,.item>*,.list .line>*,.session .head>*,.checkout-row>*,.sheet>*{min-width:0}
.row{max-width:100%}
.row>input,.row>select,.row>.grow,.row>label{flex:1 1 140px;min-width:0;max-width:100%}
button,.btn{max-width:100%;white-space:normal;text-align:center;line-height:1.5;min-width:0}
button.iconbtn{min-width:36px;min-height:36px;padding:7px}
input,textarea,select{max-width:100%;min-width:0}
label{overflow-wrap:anywhere}
.item{flex-wrap:wrap}
.item>.grow{flex:1 1 160px}
.exrow{flex-wrap:wrap}
.exrow>.grow{flex:1 1 150px}
.list .line{flex-wrap:wrap;align-items:flex-start}
.list .line>*{flex:1 1 auto}
.checkout-row{flex-wrap:wrap;align-items:flex-start}
.session .head{flex-wrap:wrap}
.sheet .close{float:none;margin:0}
.preview-media{width:auto;max-width:100%;height:auto;max-height:46vh}
.catgrid{grid-template-columns:repeat(auto-fill,minmax(88px,1fr))}
.catgrid button{overflow-wrap:anywhere;white-space:normal}
.ptable td,.ptable th{overflow-wrap:anywhere}
.ptable .actions button{flex:0 1 auto}
h1,h2,h3,h4,p,span,div,td,th,strong{overflow-wrap:anywhere}
@media (max-width:900px){
  .ptable td{align-items:flex-start}
  .ptable td>span{flex:1 1 auto;min-width:0;overflow-wrap:anywhere;text-align:left}
  .ptable td::before{flex:0 0 auto;max-width:45%}
  main{padding:14px 12px calc(98px + env(safe-area-inset-bottom))}
}
@media (max-width:400px){
  header{padding:calc(8px + env(safe-area-inset-top)) 10px 8px;gap:8px}
  header .chip{display:none}
  header .brandmark{width:34px;height:34px;font-size:.82rem}
  main{padding:12px 10px calc(94px + env(safe-area-inset-bottom))}
  .card{padding:13px;border-radius:16px}
  .grid{grid-template-columns:repeat(auto-fit,minmax(112px,1fr));gap:8px}
  .hero h2{font-size:1.12rem}
  .stat .n{font-size:1.1rem}
  .catgrid{grid-template-columns:repeat(auto-fill,minmax(74px,1fr))}
  .overlay{padding:8px}
  .sheet{padding:14px;border-radius:18px}
  nav button{min-width:52px;font-size:.68rem}
}
/* shop hierarchy: section headings are clearly not products */
.shop-section{margin:14px 0 4px}
.section-head{display:flex;align-items:center;gap:10px;padding:10px 4px 8px;margin-bottom:2px;border-bottom:1px solid var(--line, #dbe7e5)}
.section-head .section-ic{width:34px;height:34px;flex:0 0 34px;border-radius:11px;display:grid;place-items:center;background:var(--card2);color:var(--brand)}
.section-head h2{font-size:1.02rem;font-weight:800;margin:0;color:var(--ink);line-height:1.5}
.section-head p{margin:2px 0 0}
.product-list{display:grid;gap:10px}
.product-card{border:1px solid var(--line);border-radius:18px;padding:14px;background:var(--card);box-shadow:var(--shadow)}
.product-card .product-top{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap}
.product-card .product-title{font-size:1.02rem;font-weight:800;margin:0}
.product-card .product-desc{color:var(--soft);font-size:.8rem;margin:4px 0 0}
.product-card .product-buy{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-top:10px;justify-content:space-between}
.product-card .price{font-size:1.08rem;font-weight:900;color:var(--brand);white-space:nowrap}
.demo-banner{display:flex;gap:10px;align-items:flex-start;border:1px dashed var(--warn);background:var(--warnBg);color:var(--warn);border-radius:16px;padding:12px 14px;margin-bottom:10px}
.demo-banner .ic{flex:0 0 auto;display:grid;place-items:center}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
`);
try { document.adoptedStyleSheets = [css]; }
catch (_) { const s = document.createElement('style'); s.textContent = css; document.head.append(s); }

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
function confirmDialog({title = 'تأیید', text = '', confirmText = 'تأیید', cancelText = 'انصراف', danger = false} = {}) {
  return new Promise(resolve => {
    const done = v => { overlay.remove(); document.body.classList.remove('modal-open'); resolve(v); };
    const ok = el('button', {type: 'button', textContent: confirmText, className: danger ? 'bad' : 'ok'});
    ok.onclick = () => done(true);
    const cancel = el('button', {type: 'button', textContent: cancelText, className: 'alt'});
    cancel.onclick = () => done(false);
    const sheet = el('div', {className: 'sheet'}, T('h3', title), T('p', text, 'small muted'),
      el('div', {className: 'btnrow'}, ok, cancel));
    const overlay = el('div', {className: 'overlay'}, sheet);
    overlay.onclick = ev => { if (ev.target === overlay) done(false); };
    document.body.append(overlay); document.body.classList.add('modal-open');
  });
}
function openSheet(build) {
  const overlay = el('div', {className: 'overlay'});
  const sheet = el('div', {className: 'sheet'});
  const close = () => { overlay.remove(); document.body.classList.remove('modal-open'); };
  overlay.onclick = ev => { if (ev.target === overlay) close(); };
  sheet.append(el('div', {className: 'row', style: 'justify-content:space-between;margin-bottom:8px'},
    T('strong', ''), iconBtn('x', 'بستن', close, 'iconbtn sm close')));
  const body = el('div');
  sheet.append(body);
  overlay.append(sheet); document.body.append(overlay); document.body.classList.add('modal-open');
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
  if (!r.ok) throw new Error(data.error || 'خطا در ارتباط با سرور');
  return data;
}
async function apiBlob(path) {
  const r = await fetch('/api/' + path, {headers: {Authorization: 'tma ' + tg.initData}});
  if (!r.ok) throw new Error('دریافت رسانه ناموفق بود');
  return URL.createObjectURL(await r.blob());
}

/* ------------------------------------------------------------------ shell */
const TABS = {
  visitor: [['intro', 'معرفی', 'home'], ['shop', 'خرید', 'cart'], ['orders', 'سفارش‌ها', 'receipt'], ['referral', 'کد معرف', 'gift']],
  athlete: [['intro', 'Fit Coach', 'home']],
  coach: [['plans', 'برنامه‌ها', 'dumbbell'], ['new', 'برنامه‌ی جدید', 'plus'], ['wallet', 'کیف پول', 'wallet'], ['shop', 'خرید', 'cart'], ['account', 'حساب', 'user']],
  admin: [['dashboard', 'داشبورد', 'chart'], ['pay', 'پرداخت‌ها', 'card'], ['coaches', 'مربیان', 'users'], ['users', 'کاربران', 'user'], ['finance', 'مالی', 'wallet'], ['discounts', 'تخفیف‌ها', 'ticket'], ['products', 'محصولات', 'box'], ['exercises', 'حرکات', 'activity']],
};
const HOME = {visitor: 'intro', athlete: 'intro', coach: 'plans', admin: 'dashboard'};
const ROLE_LABEL = {coach: 'مربی', admin: 'مدیر', athlete: 'ورزشکار', visitor: 'کاربر'};
const roleKey = () => (TABS[me.role] ? me.role : 'visitor');

function render(frame) {
  const cur = stack[stack.length - 1];
  const main = el('main');
  main.append(SKELETON());
  const back = stack.length > 1
    ? el('button', {type: 'button', className: 'back', title: 'بازگشت', onclick: pop}, ico('arrow-right')) : null;
  if (back) back.setAttribute('aria-label', 'بازگشت');
  const tabs = TABS[roleKey()] || TABS.visitor;
  const navInner = el('div', {className: 'inner'}, ...tabs.map(([k, label, ic]) =>
    el('button', {type: 'button', className: k === tab ? 'on' : '', title: label, onclick: () => route(k)},
      el('span', {className: 'ic'}, ico(ic)), T('span', label))));
  const mark = el('div', {className: 'brandmark'}, 'FC');
  const h = el('h1', {}, cur.title, cur.subtitle ? T('span', cur.subtitle) : null);
  const chip = me ? el('span', {className: 'chip'}, ROLE_LABEL[me.role] || '') : null;
  root.replaceChildren(el('header', {}, back, mark, h, chip), main, el('nav', {}, navInner));
  (stack.length > 1 ? tg.BackButton.show.bind(tg.BackButton) : tg.BackButton.hide.bind(tg.BackButton))();
  window.scrollTo(0, 0);
  /* Build into a detached container. The skeleton is removed only after the page build finishes. */
  const mount = () => {
    const content = el('div', {className: 'page'});
    Promise.resolve().then(() => cur.build(content, frame)).then(() => {
      if (main.isConnected) main.replaceChildren(content);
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

/* ------------------------------------------------------------------ shared components */
function invoiceCard(i, opts = {}) {
  const lines = [
    T('p', `${i.plan}${i.who ? ' · ' + i.who : ''}`, 'muted small'),
  ];
  const breakdown = el('div', {className: 'list'},
    el('div', {className: 'checkout-row'}, T('span', 'قیمت اصلی'), T('span', money(i.original))),
    i.discount_amount ? el('div', {className: 'checkout-row'}, iclab('ticket', 'تخفیف'), T('span', '− ' + money(i.discount_amount))) : null,
    i.wallet_used ? el('div', {className: 'checkout-row'}, iclab('wallet', 'از کیف پول'), T('span', '− ' + money(i.wallet_used))) : null,
    el('div', {className: 'checkout-row total'}, T('span', 'قابل پرداخت'), T('span', money(i.amount))),
    i.referral_code ? el('div', {className: 'checkout-row'}, iclab('gift', 'کد معرف'), T('span', i.referral_code)) : null);
  const c = card(T('h3', `فاکتور #${i.id}`), ...lines, breakdown,
    el('div', {className: 'row'}, T('span', i.status, 'tag ' + STATUS_TAG(i.statusKey)),
      i.credits ? T('span', `${fa(i.credits)} اعتبار`, 'tag info') : null),
    T('p', `تاریخ: ${i.created}`, 'muted small'),
    i.reject_reason ? T('p', 'دلیل: ' + i.reject_reason, 'small') : null);
  const row = el('div', {className: 'btnrow'});
  if (i.open && !opts.noPay) row.append(btn('ادامه‌ی پرداخت', async () => {
    const s = await api('shop');
    show(PAGES.invoice({...i, card: s.card, card_owner: s.card_owner}), true);
  }));
  if (i.open) row.append(btn('لغو فاکتور', async () => {
    if (!await confirmDialog({title: 'لغو فاکتور', text: 'فاکتور لغو شود؟ سهم کیف پول برمی‌گردد و کد تخفیف مصرف نمی‌شود.', confirmText: 'بله، لغو'})) return;
    await api(`invoices/${i.id}/cancel`, 'POST'); toast('فاکتور لغو شد.', 'ok'); reload();
  }, 'alt'));
  if (opts.admin) {
    if (i.has_receipt) row.append(btn('مشاهده رسید', async () => {
      const url = await apiBlob(`admin/invoices/${i.id}/receipt`);
      openSheet(body => { body.append(el('img', {src: url, alt: 'رسید', className: 'preview-media'})); body.append(btn('بستن', () => location.reload(), 'alt', 'x')); });
    }, 'alt', 'image'));
    if (i.statusKey === 'RECEIPT_SENT') {
      row.append(btn('تأیید', async () => {
        if (!await confirmDialog({title: 'تأیید پرداخت', text: 'پرداخت تأیید شود؟ اعتبار/اشتراک و پاداش معرف فقط پس از این تأیید فعال می‌شود.', confirmText: 'تأیید'})) return;
        await api(`admin/payments/${i.id}/approve`, 'POST'); toast('پرداخت تأیید شد.', 'ok'); reload('pay');
      }, 'ok', 'check'));
      const reason = el('input', {placeholder: 'دلیل رد (اختیاری)'});
      c.append(reason, el('div', {className: 'btnrow'},
        btn('رد', async () => {
          if (!await confirmDialog({title: 'رد رسید', text: 'رسید رد شود؟ سهم کیف پول برمی‌گردد و کد تخفیف مصرف نمی‌شود.', confirmText: 'رد', danger: true})) return;
          await api(`admin/payments/${i.id}/reject`, 'POST', {reason: reason.value}); toast('رد شد.', 'ok'); reload('pay');
        }, 'bad', 'x')));
    }
    if (i.statusKey === 'APPROVED') row.append(btn('برگشت وجه', async () => {
      if (!await confirmDialog({title: 'برگشت وجه', text: 'فاکتور برگشت داده شود؟ مزایا، کد تخفیف و پاداش معرف به‌صورت سازگار پس گرفته می‌شوند.', confirmText: 'برگشت وجه', danger: true})) return;
      await api(`admin/invoices/${i.id}/reverse`, 'POST', {reason: 'برگشت توسط ادمین'});
      toast('برگشت وجه ثبت شد.', 'ok'); reload('pay');
    }, 'alt', 'refresh'));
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
  const file = el('input', {type: 'file', accept: 'image/jpeg,image/png'});
  const text = el('textarea', {placeholder: 'متن رسید / شماره پیگیری (اختیاری)', rows: 2, maxLength: 1000});
  const submit = btn('ارسال رسید برای بررسی', async () => {
    const f = new FormData();
    if (file.files[0]) f.append('image', file.files[0]);
    f.append('text', text.value);
    if (!file.files[0] && !text.value.trim()) throw new Error('عکس یا متن رسید را وارد کنید.');
    await api(`invoices/${inv.id}/receipt`, 'POST', f);
    toast('رسید ارسال شد. نتیجه در ربات اطلاع داده می‌شود.', 'ok');
    reload(me.role === 'coach' ? 'account' : 'orders');
  }, '', 'upload');
  m.append(c, card(T('h4', 'ارسال رسید'), file, text, submit,
    el('div', {className: 'btnrow'}, btn('لغو فاکتور', async () => {
      if (!await confirmDialog({title: 'لغو فاکتور', text: 'فاکتور لغو شود؟ سهم کیف پول برمی‌گردد.', confirmText: 'بله'})) return;
      await api(`invoices/${inv.id}/cancel`, 'POST'); reload('shop');
    }, 'alt', 'x'))));
}

function shopSection(icon, title, subtitle, productCards) {
  return el('section', {className: 'shop-section'},
    el('div', {className: 'section-head'},
      el('div', {className: 'section-ic'}, ico(icon)),
      el('div', {className: 'grow'}, T('h2', title), subtitle ? T('p', subtitle, 'muted small') : null)),
    el('div', {className: 'product-list'}, ...productCards));
}

function productCard({icon, title, desc, price, cta, onBuy}) {
  return el('div', {className: 'product-card'},
    el('div', {className: 'product-top'},
      el('div', {className: 'grow'}, el('div', {className: 'row'},
        el('span', {className: 'stat-ic'}, ico(icon)), T('h3', title, 'product-title')),
        desc ? T('p', desc, 'product-desc') : null)),
    el('div', {className: 'product-buy'},
      T('span', money(price), 'price'),
      btn(cta, onBuy, '', 'cart')));
}

async function buildShop(m) {
  const s = await api('shop');
  if (me.role === 'coach' || s.wallet > 0) {
    m.append(card(el('div', {className: 'row', style: 'justify-content:space-between'},
      el('div', {className: 'grow'}, T('span', 'موجودی کیف پول', 'muted small'), T('div', money(s.wallet), 'plan-name')),
      T('span', `اعتبار برنامه: ${fa((me.credits || {}).remaining || 0)}`, 'tag'))));
  }
  const openCheckout = (body, title, price) => show(PAGES.checkout({...body, title, price}), true);
  const subs = (s.subscriptions && s.subscriptions.length) ? s.subscriptions : [
    {plan: 'MONTHLY', title: 'اشتراک ماهانه', price: s.monthly, days: 30},
    {plan: 'YEARLY', title: 'اشتراک سالانه', price: s.yearly, days: 365},
  ];
  const subDesc = p => p.plan === 'YEARLY' ? '۳۶۵ روز دسترسی · ۱۵ اعتبار ساخت برنامه' : '۳۰ روز دسترسی · ۱۵ اعتبار ساخت برنامه';
  m.append(shopSection('star', 'اشتراک مربی', 'دسترسی به همه‌ی امکانات مربی؛ یکی از طرح‌ها را انتخاب کنید.',
    subs.map(p => productCard({icon: 'star', title: p.title, desc: subDesc(p), price: p.price, cta: 'خرید اشتراک',
      onBuy: () => openCheckout({plan: p.plan, product_id: p.id, use_wallet: true}, p.title, p.price)}))));
  m.append(shopSection('box', 'بسته‌های اعتبار', 'اعتبار جداگانه برای ساخت و ویرایش برنامه؛ بدون اشتراک هم قابل خرید است.',
    s.packages.map(p => productCard({icon: 'bolt', title: p.title, desc: `${fa(p.credits)} اعتبار ساخت برنامه`, price: p.price, cta: 'خرید بسته',
      onBuy: () => openCheckout({product_id: p.id, use_wallet: true}, p.title, p.price)}))));
  m.append(card(el('h3', {}, ico('info'), 'قواعد خرید و اعتبار'),
    T('p', s.rules, 'small'),
    T('p', s.walletRules, 'muted small'),
    T('p', s.referralRules, 'muted small'),
    T('p', s.retention, 'muted small')));
}

function buildCheckout(params) {
  const st = {...params, discount_code: '', referral_code: '', use_wallet: params.use_wallet !== false};
  let quote = null;
  return {
    title: 'تسویه‌ی خرید', tab: '', subtitle: params.title,
    build: async m => {
      const summary = card(T('h3', params.title),
        el('div', {className: 'list'},
          el('div', {className: 'checkout-row'}, T('span', 'قیمت اصلی'), T('span', money(params.price)))));
      const dcInput = el('input', {placeholder: 'کد تخفیف (اختیاری)', dir: 'ltr', maxLength: 24});
      const rfInput = el('input', {placeholder: 'کد معرف (اختیاری)', dir: 'ltr', maxLength: 24});
      const walletToggle = el('input', {type: 'checkbox', checked: st.use_wallet, style: 'width:auto;margin:0'});
      const walletRow = el('label', {style: 'display:flex;align-items:center;gap:8px;cursor:pointer'},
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
      walletToggle.onchange = () => { st.use_wallet = walletToggle.checked; };
      const payBtn = btn('ثبت سفارش و صدور فاکتور', async () => {
        if (!quote) await refreshQuote();
        if (!quote) throw new Error('لطفاً ابتدا خطاهای کدها را برطرف کنید.');
        st.discount_code = dcInput.value.trim();
        st.referral_code = rfInput.value.trim();
        st.use_wallet = walletToggle.checked;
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
      el('div', {className: 'row'}, el('input', {value: d.code, readOnly: true, dir: 'ltr', style: 'font-weight:900;letter-spacing:1px'}),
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
      el('div', {className: 'row'}, el('input', {value: me.personal_code, readOnly: true, dir: 'ltr', style: 'font-weight:900;letter-spacing:1px'}),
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
    let group = '';
    let searchTimer;
    const cats = el('div', {className: 'catgrid'});
    const input = el('input', {placeholder: 'جستجوی نام حرکت (اختیاری)'});
    const results = el('div', {className: 'picker-results'});
    const selectedWrap = el('div', {className: 'picker-selected'});
    const confirmBtn = btn('تأیید و ادامه', () => {}, 'wide', 'check');
    confirmBtn.disabled = true;
    function updateConfirm() {
      const n = selected.size;
      confirmBtn.disabled = n === 0;
      confirmBtn.textContent = n ? `تأیید ${fa(n)} حرکت و ادامه` : 'تأیید و ادامه';
    }
    function renderSelected() {
      selectedWrap.replaceChildren();
      if (!selected.size) {
        selectedWrap.append(T('p', 'هنوز حرکتی انتخاب نشده است.', 'muted small'));
        updateConfirm(); return;
      }
      selectedWrap.append(T('div', `حرکات انتخاب‌شده (${fa(selected.size)})`, 'nm small'));
      for (const ex of selected.values()) {
        const row = el('div', {className: 'item'},
          el('div', {className: 'grow'}, T('div', ex.name, 'nm'), T('div', `${ex.group}${ex.equipment ? ' · ' + ex.equipment : ''}`, 'exmeta')));
        row.append(iconBtn('x', 'حذف از انتخاب', () => { selected.delete(ex.id); renderSelected(); refreshPlusButtons(); }, 'iconbtn sm'));
        selectedWrap.append(row);
      }
      updateConfirm();
    }
    function refreshPlusButtons() {
      results.querySelectorAll('.picker-plus').forEach(b => {
        const id = b.getAttribute('data-id');
        const on = selected.has(id);
        b.textContent = '';
        // keep icon via class only; update title
        b.title = on ? 'انتخاب شده (برای حذف کلیک کنید)' : 'افزودن حرکت';
        b.classList.toggle('ok', on);
      });
    }
    function drawCats(active) {
      cats.replaceChildren(
        el('button', {type: 'button', className: active === '' ? 'on' : '', textContent: 'همه', onclick: () => { group = ''; drawCats(''); load(); }}),
        ...groups.map(g => el('button', {type: 'button', className: active === g ? 'on' : '', textContent: g,
          onclick: () => { group = g; drawCats(g); load(); }})));
    }
    async function load() {
      results.replaceChildren(SKELETON());
      try {
        const q = new URLSearchParams({limit: '40'});
        if (group) q.set('group', group);
        if (input.value.trim()) q.set('q', input.value.trim());
        const d = await api('exercises?' + q.toString());
        if (!groups.length && d.groups) { groups = d.groups; drawCats(group); }
        if (!d.items.length) { results.replaceChildren(EMPTY('حرکتی با این فیلتر پیدا نشد.', 'search')); return; }
        results.replaceChildren(...d.items.map(ex => {
          const isSelected = selected.has(ex.id);
          const row = el('div', {className: 'exrow'},
            el('div', {className: 'grow'}, el('div', {className: 'exname'}, el('span', {}, ex.name), (ex.media || []).length ? mediaIcons(ex.media) : null),
              T('div', `${ex.group}${ex.equipment ? ' · ' + ex.equipment : ''}`, 'exmeta')));
          if ((ex.media || []).length) row.append(iconBtn('eye', 'پیش‌نمایش حرکت', () => openExercisePreview(ex), 'iconbtn sm'));
          const plus = iconBtn(isSelected ? 'check' : 'plus', isSelected ? 'انتخاب شده' : 'افزودن حرکت', () => {
            if (selected.has(ex.id)) selected.delete(ex.id); else selected.set(ex.id, ex);
            plus.classList.toggle('ok', selected.has(ex.id));
            plus.title = selected.has(ex.id) ? 'انتخاب شده (برای حذف کلیک کنید)' : 'افزودن حرکت';
            renderSelected();
          }, 'iconbtn sm picker-plus');
          plus.setAttribute('data-id', ex.id);
          if (isSelected) plus.classList.add('ok');
          row.append(plus);
          return row;
        }));
      } catch (x) { results.replaceChildren(el('div', {className: 'error-box'}, x.message || String(x))); }
    }
    input.oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(load, 260); };
    confirmBtn.onclick = () => {
      if (!selected.size) return;
      onConfirm(Array.from(selected.values()));
      close();
    };
    body.append(T('h3', 'انتخاب حرکت از کتابخانه'), T('p', 'چند حرکت را پیاپی انتخاب کنید، سپس «تأیید» را بزنید.', 'muted small'),
      T('label', 'حرکات انتخاب‌شده'), selectedWrap,
      T('label', 'دسته‌بندی‌ها'), cats, input, results,
      el('div', {className: 'btnrow'}, confirmBtn));
    renderSelected();
    const first = await api('exercises?limit=1').catch(() => null);
    if (first && first.groups) { groups = first.groups; drawCats(group); }
    await load();
  });
}

/* ------------------------------------------------------------------ plan table / view / editor */
async function openPlanLinkModal(p, refresh) {
  openSheet(async (body, close) => {
    const d = await api(`plans/${p.id}`);
    const linkBox = el('div');
    body.append(el('div', {}, el('h3', {}, ico('link'), `لینک برنامه «${d.title}»`), T('p', me.linkRules || '', 'muted small'),
      d.until ? T('p', 'لینک فعال تا ' + d.until, 'tag ok') : T('p', 'لینکی ساخته نشده است.', 'muted small')));
    body.append(el('div', {className: 'btnrow'},
      btn('ساخت / نمایش لینک', async () => {
        if (!await confirmDialog({title: 'ساخت لینک', text: (me.linkRules || '') + '\nلینک همیشه آخرین نسخه‌ی ذخیره‌شده را نشان می‌دهد. ادامه می‌دهید؟', confirmText: 'ادامه'})) return;
        const {url, until} = await api(`plans/${p.id}/link`, 'POST');
        const input = el('input', {value: url, readOnly: true, dir: 'ltr'});
        linkBox.replaceChildren(card(T('h4', 'لینک آماده است'), T('p', 'فعال تا ' + until, 'muted small'), input,
          el('div', {className: 'btnrow'}, btn('کپی لینک', () => copyText(url, 'لینک کپی شد'), '', 'copy'),
            btn('ارسال در تلگرام', () => shareUrl(url), 'alt', 'link'),
            btn('لغو لینک', async () => {
              if (!await confirmDialog({title: 'لغو لینک', text: 'لینک لغو شود؟ صفحه‌ی ورزشکار دیگر باز نمی‌شود.', confirmText: 'لغو لینک', danger: true})) return;
              await api(`plans/${p.id}/link`, 'DELETE'); close(); refresh();
            }, 'bad', 'ban'))));
      }),
      d.has_link ? btn('لغو لینک', async () => {
        if (!await confirmDialog({title: 'لغو لینک', text: 'لینک لغو شود؟', confirmText: 'بله', danger: true})) return;
        await api(`plans/${p.id}/link`, 'DELETE'); close(); refresh();
      }, 'alt', 'ban') : null), linkBox);
  });
}
async function deletePlanFlow(p, refresh) {
  if (!await confirmDialog({title: 'حذف برنامه', text: 'برنامه و لینک آن همان لحظه حذف می‌شود، صفحه‌ی ورزشکار بسته می‌شود و اعتبار مصرف‌شده برنمی‌گردد. ادامه می‌دهید؟', confirmText: 'حذف کامل', danger: true})) return;
  await api(`plans/${p.id}`, 'DELETE'); toast('برنامه حذف شد.', 'ok'); refresh();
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
  if (kind === 'html' && !await confirmDialog({title: 'خروجی HTML', text: 'خروجی HTML شامل تصاویر حرکات است. ساخته شود؟', confirmText: 'بساز'})) return;
  await api(`plans/${p.id}/${kind}`, 'POST');
  toast(kind === 'txt' ? 'متن برنامه به چت ربات ارسال شد.' : 'فایل به چت ربات شما ارسال شد.', 'ok');
}

function planRowActions(p, refresh) {
  return el('div', {className: 'actions'},
    btn('مشاهده', () => show(PAGES.plan(p), true), 'sm alt', 'eye'),
    btn('ویرایش', () => openEditConfirm(p), 'sm', 'edit'),
    btn('کپی', () => openCopyFlow(p), 'sm alt', 'copy'),
    btn('لینک', () => openPlanLinkModal(p, refresh), 'sm alt', 'link'),
    btn('خروجی', () => show(PAGES.plan(p), true), 'sm alt', 'download'),
    btn('حذف', () => deletePlanFlow(p, refresh), 'sm bad', 'trash'));
}

function buildPlanEditor(initial = {}, mode = 'new', planId = null, editId = null) {
  const state = {
    title: initial.title || '', notes: initial.notes || '',
    athlete_name: initial.athlete_name || initial.athlete || '',
    athlete_weight: initial.athlete_weight || '', athlete_height: initial.athlete_height || '',
    athlete_notes: initial.athlete_notes || '', copy_from: mode === 'copy' ? planId : null,
    edit_id: editId || ('e' + Date.now().toString(36) + Math.random().toString(36).slice(2, 10)),
    sessions: (initial.sessionsData && initial.sessionsData.length ? initial.sessionsData : [{title: '', notes: '', items: []}])
      .map(s => ({title: s.title || '', notes: s.notes || '',
        items: (s.items || []).map(it => ({id: it.exercise_id, name: it.name, sets: it.sets ?? '', reps: it.reps ?? '',
          rest: it.rest ?? '', notes: it.notes ?? ''}))})),
  };
  return {
    title: mode === 'edit' ? 'ویرایش برنامه' : mode === 'copy' ? 'کپی برنامه برای ورزشکار جدید' : 'ساخت برنامه‌ی جدید',
    tab: 'plans',
    subtitle: mode === 'edit' ? 'ویرایش موفق = ۱ اعتبار' : `ذخیره = ۱ اعتبار · ${me.retention || ''}`,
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
      m.append(card(el('h3', {}, ico('clipboard'), 'مشخصات برنامه و ورزشکار'), T('label', 'نام برنامه'), title, T('label', 'نام ورزشکار (الزامی)'), an,
        el('div', {className: 'row'}, el('div', {className: 'grow'}, T('label', 'وزن'), aw), el('div', {className: 'grow'}, T('label', 'قد'), ah)),
        T('label', 'توضیحات ورزشکار / سابقه (اختیاری)'), anotes, T('label', 'توضیحات برنامه'), pnotes,
        T('p', mode === 'edit' ? 'ویرایش این برنامه ۱ اعتبار مصرف می‌کند؛ فقط پس از ذخیره‌ی موفق و یک بار.' :
          'هر برنامه به یک ورزشکار اختصاص دارد و ساخت یا کپی آن ۱ اعتبار مصرف می‌کند.', 'muted small')));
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
            if (!s.items.length) itemsWrap.append(T('p', 'هنوز حرکتی اضافه نشده است.', 'muted small'));
            s.items.forEach((it, ii) => {
              const sets = el('input', {placeholder: 'ست', inputMode: 'numeric', value: it.sets}); sets.oninput = () => it.sets = sets.value;
              const reps = el('input', {placeholder: 'تکرار', value: it.reps}); reps.oninput = () => it.reps = reps.value;
              const rest = el('input', {placeholder: 'استراحت (ثانیه)', inputMode: 'numeric', value: it.rest}); rest.oninput = () => it.rest = rest.value;
              const notes = el('input', {placeholder: 'توضیح حرکت (اختیاری)', value: it.notes}); notes.oninput = () => it.notes = notes.value;
              const row = el('div', {className: 'item'}, el('div', {className: 'grow'},
                T('div', `${fa(ii + 1)}. ${it.name}`, 'nm'),
                el('div', {className: 'row'}, sets, reps, rest), notes));
              row.append(iconBtn('trash', 'حذف حرکت', () => { s.items.splice(ii, 1); renderItems(); }, 'iconbtn'));
              itemsWrap.append(row);
            });
          };
          renderItems();
          const head = el('div', {className: 'head'}, T('h4', `جلسه ${fa(si + 1)}`),
            btn('افزودن حرکت', () => openExercisePicker(exs => {
              exs.forEach(ex => s.items.push({id: ex.id, name: ex.name, sets: '', reps: '', rest: '', notes: ''})); renderItems();
            }), 'sm', 'plus'));
          const box = el('div', {className: 'session'}, head, st, sn, itemsWrap);
          if (state.sessions.length > 1) {
            box.append(btn('حذف جلسه', () => { state.sessions.splice(si, 1); renderSessions(); }, 'sm bad', 'trash'));
          }
          sessionsWrap.append(box);
        });
      };
      renderSessions();
      m.append(sessionsWrap,
        btn('افزودن جلسه‌ی تمرین', () => { state.sessions.push({title: '', notes: '', items: []}); renderSessions(); }, 'alt', 'plus'));
      m.append(el('div', {className: 'btnrow'},
        btn(mode === 'edit' ? 'ذخیره‌ی تغییرات (۱ اعتبار)' : 'ذخیره‌ی برنامه (۱ اعتبار)', async () => {
          if (!state.athlete_name.trim()) throw new Error('نام ورزشکار را وارد کنید.');
          if (!state.title.trim()) throw new Error('نام برنامه را وارد کنید.');
          if (state.sessions.some(s => !s.items.length)) throw new Error('هر جلسه باید حداقل یک حرکت داشته باشد.');
          if (mode === 'edit') {
            if (!await confirmDialog({title: 'ذخیره‌ی ویرایش',
              text: `با ذخیره‌ی موفق، ۱ اعتبار از اعتبار باقی‌مانده (${fa((me.credits || {}).remaining || 0)}) مصرف می‌شود. ادامه می‌دهید؟`,
              confirmText: 'ذخیره کن (۱ اعتبار)'})) return;
          } else {
            if (!await confirmDialog({title: 'ذخیره‌ی برنامه',
              text: `${me.retention || ''}\nبا ذخیره‌ی موفق، ۱ اعتبار مصرف می‌شود. ادامه می‌دهید؟`, confirmText: 'ذخیره کن'})) return;
          }
          const body = {title: state.title, notes: state.notes, edit_id: state.edit_id,
            athlete: {name: state.athlete_name, weight: state.athlete_weight, height: state.athlete_height, notes: state.athlete_notes},
            sessions: state.sessions.map(s => ({title: s.title, notes: s.notes,
              items: s.items.map(it => ({id: it.id, sets: it.sets, reps: it.reps, rest: it.rest, notes: it.notes}))}))};
          const saved = mode === 'edit'
            ? await api(`plans/${planId}`, 'PUT', body)
            : await api('plans', 'POST', mode === 'copy' ? {...body, copy_from: planId} : body);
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
        el('div', {className: 'row'}, el('input', {value: me.personal_code || '', readOnly: true, dir: 'ltr', style: 'font-weight:900;letter-spacing:1px'}),
          btn('کپی کد', () => copyText(me.personal_code || '', 'کد شما کپی شد'), 'alt', 'copy'))));
      return;
    }
    m.append(card(el('div', {className: 'row', style: 'justify-content:space-between'},
      el('div', {className: 'grow'}, T('span', 'کد شخصی دائمی شما', 'muted small'), T('div', me.personal_code || '', 'plan-name')),
      btn('کپی کد', () => copyText(me.personal_code || '', 'کد شما کپی شد'), 'alt', 'copy'))));
    m.append(el('div', {className: 'card hero'}, T('h2', 'پلتفرم حرفه‌ای مربیگری Fit Coach'),
      T('p', 'برنامه‌ی تمرینی چندجلسه‌ای بسازید، با لینک اختصاصی و همیشه‌به‌روز بفرستید و خروجی PDF، Excel، TXT و HTML بگیرید.')));
    const feats = [
      ['dumbbell', 'ساخت و ویرایش برنامه', 'کتابخانه‌ی حرکات با دسته‌بندی و پیش‌نمایش واقعی GIF و ویدئو'],
      ['link', 'لینک پویا برای ورزشکار', 'بدون ثبت‌نام، همیشه آخرین نسخه‌ی ذخیره‌شده'],
      ['bolt', 'اعتبار ساخت برنامه', '۱۵ اعتبار در هر اشتراک + بسته‌های ۵/۱۰/۱۵ اعتباری'],
      ['wallet', 'کیف پول تومانی', 'پرداخت کامل یا بخشی از خرید، با برگشت خودکار در لغو یا رد'],
      ['gift', 'کد معرف و کد تخفیف', 'قابل استفاده‌ی هم‌زمان با کیف پول در تسویه‌ی خرید'],
      ['download', 'خروجی حرفه‌ای', 'PDF، Excel، TXT و HTML']];
    m.append(card(el('h3', {}, ico('star'), 'امکانات'), el('div', {className: 'grid'},
      ...feats.map(([ic, t, d]) => el('div', {className: 'stat'},
        el('div', {className: 'stat-ic'}, ico(ic)), T('div', t, 'stat-title'), T('div', d, 'l'))))));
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
    const q = el('input', {placeholder: 'جستجوی نام برنامه یا ورزشکار'});
    const list = el('div');
    const refresh = () => reload('plans');
    const draw = () => {
      const text = q.value.trim();
      const rows = text ? d.filter(p => (p.title + ' ' + (p.athlete || '')).includes(text)) : d;
      list.replaceChildren();
      if (!rows.length) {
        list.append(card(EMPTY('هنوز برنامه‌ای نساخته‌اید.', 'dumbbell', btn('ساخت اولین برنامه', () => route('new'), '', 'plus'))));
        return;
      }
      const tbody = el('tbody');
      rows.forEach(p => {
        const tr = el('tr', {},
          el('td', {'data-label': 'ورزشکار'}, el('span', {className: 'iclab'}, ico('user'), T('span', p.athlete || 'بدون ورزشکار'))),
          el('td', {'data-label': 'برنامه'}, T('span', p.title, 'plan-name')),
          el('td', {'data-label': 'آخرین به‌روزرسانی'}, T('span', p.updated || p.created)),
          el('td', {'data-label': 'جلسه‌ها'}, T('span', fa(p.sessions))),
          el('td', {'data-label': 'وضعیت'}, T('span', PLAN_STATUS[p.status] || p.status, 'tag ' + STATUS_TAG(p.status))),
          el('td', {'data-label': 'عملیات', className: 'actions'}));
        tr.lastChild.append(planRowActions(p, refresh));
        tbody.append(tr);
      });
      const table = el('table', {className: 'ptable'},
        el('thead', {}, el('tr', {}, ...['ورزشکار', 'برنامه', 'آخرین به‌روزرسانی', 'جلسه‌ها', 'وضعیت', 'عملیات']
          .map(h => el('th', {textContent: h})))),
        tbody);
      list.append(table);
    };
    q.oninput = draw; draw();
    m.append(card(el('div', {className: 'row', style: 'justify-content:space-between'},
      el('div', {className: 'row'}, T('span', `اعتبار باقی‌مانده: ${fa((me.credits || {}).remaining || 0)}`, 'tag'),
        T('span', `اشتراک: ${me.subscription || 'ندارد'}`, me.subscriptionActive ? 'tag ok' : 'tag bad')),
      btn('برنامه‌ی جدید', () => route('new'), '', 'plus')),
      T('p', 'هر ویرایش برنامه‌ی ذخیره‌شده ۱ اعتبار می‌خواهد و پیش از شروع تأیید گرفته می‌شود.', 'muted small')),
      q, list);
  }}),

  plan: p => ({title: p.title, tab: 'plans', subtitle: p.athlete || '', build: async (m, frame) => {
    const d = await api(`plans/${p.id}`);
    const refresh = () => reload('plans');
    const wrap = card(
      el('div', {className: 'row', style: 'justify-content:space-between'},
        el('h3', {}, ico('clipboard'), d.title),
        T('span', PLAN_STATUS[d.status] || d.status, 'tag ' + STATUS_TAG(d.status))),
      el('div', {className: 'row'},
        el('span', {className: 'tag'}, ico('user'), d.athlete_name || '—'),
        d.athlete_weight ? T('span', `وزن: ${d.athlete_weight}`, 'tag info') : null,
        d.athlete_height ? T('span', `قد: ${d.athlete_height}`, 'tag info') : null),
      d.athlete_notes ? T('p', d.athlete_notes, 'small') : null,
      d.notes ? T('p', d.notes, 'muted small') : null,
      d.retention ? el('p', {className: 'iclab muted small'}, ico('clock'), T('span', `ماندگاری برنامه تا ${d.retention}`)) : null,
      el('div', {className: 'btnrow'},
        btn('ویرایش برنامه', () => openEditConfirm(p), '', 'edit'),
        btn('کپی برای ورزشکار دیگر', () => openCopyFlow(p), 'alt', 'copy'),
        btn('لینک اشتراک', () => openPlanLinkModal(p, refresh), 'alt', 'link')),
      el('div', {className: 'btnrow'},
        ...['pdf', 'xlsx', 'txt', 'html'].map(k => btn(k.toUpperCase(), () => exportPlan(p, k), 'alt sm', 'download')),
        btn('حذف برنامه', () => deletePlanFlow(p, refresh), 'bad sm', 'trash')));
    m.append(wrap);
    d.sessionsData.forEach(s => {
      const c = card(T('h3', s.label || 'حرکات'), s.notes ? T('p', s.notes, 'muted small') : null);
      if (!s.items.length) c.append(T('p', 'بدون حرکت', 'muted small'));
      s.items.forEach(it => {
        const parts = [];
        if (it.sets) parts.push(`${fa(it.sets)} ست`);
        if (it.reps) parts.push(`${fa(it.reps)} تکرار`);
        if (it.rest) parts.push(`استراحت ${fa(it.rest)} ثانیه`);
        const row = el('div', {className: 'item'}, el('div', {className: 'grow'},
          el('div', {className: 'nm'}, el('span', {}, it.name), (it.media || []).length ? mediaIcons(it.media) : null),
          parts.length ? T('div', parts.join(' · '), 'meta') : null,
          it.notes ? T('div', it.notes, 'meta') : null));
        if (it.exercise_id && (it.media || []).length) row.append(iconBtn('eye', 'پیش‌نمایش حرکت', () => openExercisePreview({id: it.exercise_id}), 'iconbtn sm'));
        c.append(row);
      });
      m.append(c);
    });
  }}),

  new: () => buildPlanEditor({}, 'new'),

  /* ---------- coach: wallet / account ---------- */
  wallet: () => ({title: 'کیف پول و اعتبار', tab: 'wallet', build: async m => {
    const w = await api('wallet');
    m.append(card(el('h3', {}, ico('wallet'), 'موجودی کیف پول'), el('div', {className: 'stat', style: 'margin:8px 0'},
      T('div', money(w.balance), 'n'), T('div', 'قابل استفاده در خریدها', 'l')),
      T('p', 'در هر خرید می‌توانید هم‌زمان از کیف پول، کد تخفیف و کد معرف استفاده کنید. اگر موجودی کافی نباشد فقط باقی‌مانده را کارت‌به‌کارت می‌کنید.', 'muted small'),
      el('div', {className: 'btnrow'}, btn('خرید', () => route('shop'), '', 'cart'),
        btn('کد معرف', () => show(PAGES.referral(), true), 'alt', 'gift'))));
    const c = w.credits || {};
    m.append(card(el('h3', {}, ico('bolt'), 'اعتبار ساخت برنامه'),
      el('div', {className: 'grid'},
        el('div', {className: 'stat'}, T('div', fa(c.remaining), 'n'), T('div', 'باقی‌مانده', 'l')),
        el('div', {className: 'stat'}, T('div', fa(c.included), 'n'), T('div', 'از اشتراک', 'l')),
        el('div', {className: 'stat'}, T('div', fa(c.purchased), 'n'), T('div', 'بسته‌ی خریداری‌شده', 'l')),
        el('div', {className: 'stat'}, T('div', fa(c.demo || 0), 'n'), T('div', 'اعتبار آزمایشی', 'l')),
        el('div', {className: 'stat'}, T('div', fa(c.used), 'n'), T('div', 'مصرف‌شده', 'l'))),
      c.admin ? T('p', `تنظیم ادمین: ${fa(c.admin)}`, 'muted small') : null,
      T('p', w.creditRules, 'muted small')));
    const tx = card(el('h3', {}, ico('receipt'), 'تراکنش‌های کیف پول'));
    if (!w.transactions.length) tx.append(T('p', 'هنوز تراکنشی ندارید.', 'muted center'));
    w.transactions.forEach(t => tx.append(el('div', {className: 'line'},
      el('div', {className: 'grow'}, T('div', (t.amount > 0 ? '+' : '') + money(t.amount), t.amount > 0 ? 'plus' : 'minus'),
        T('div', `${KIND_LABEL[t.kind] || t.kind}${t.description ? ' · ' + t.description : ''}`, 'muted small')),
      el('div', {className: 'muted small'}, T('div', t.created), T('div', `${fa(t.before)} → ${fa(t.after)}`)))));
    m.append(tx);
    const ch = card(el('h3', {}, ico('clock'), 'تاریخچه‌ی اعتبار'));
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
      el('div', {className: 'row'}, el('input', {value: me.personal_code || '', readOnly: true, dir: 'ltr', style: 'font-weight:900;letter-spacing:1px'}),
        btn('کپی', () => copyText(me.personal_code || '', 'کد شخصی کپی شد'), 'alt', 'copy')),
      T('p', 'این کد هرگز تغییر نمی‌کند؛ هم شناسه‌ی شماست و هم کد معرف شما برای دیگران.', 'muted small'),
      T('label', 'نام نمایشی (برای ورزشکار و خروجی‌ها)'), name,
      btn('ذخیره‌ی نام نمایشی', async () => {
        await api('profile', 'POST', {display_name: name.value}); toast('نام ذخیره شد.', 'ok'); reload('account');
      })));
    m.append(card(el('h3', {}, ico('star'), 'اشتراک من'),
      el('p', {className: 'iclab'}, ico(me.subscriptionActive ? 'check' : 'ban'),
        T('span', me.subscriptionActive ? `${me.demoActive ? 'دوره‌ی آزمایشی' : 'اشتراک'} فعال تا ${me.subscription}` : (me.subscription ? `منقضی از ${me.subscription}` : 'هنوز اشتراکی ندارید.'))),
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
    rows.forEach(r => m.append(card(
      el('div', {className: 'row', style: 'justify-content:space-between'},
        T('strong', r.summary || r.type), T('span', r.created, 'muted small')),
      T('p', r.type, 'muted small'))));
  }}),

  /* ---------- admin ---------- */
  pay: () => ({title: 'رسیدهای در انتظار', tab: 'pay', subtitle: 'بررسی پرداخت‌ها', build: async m => {
    const rows = await api('admin/payments');
    if (!rows.length) m.append(card(EMPTY('رسیدی در انتظار بررسی نیست.', 'check')));
    rows.forEach(i => m.append(invoiceCard(i, {admin: true})));
    const recent = await api('admin/invoices');
    const rc = card(el('h3', {}, ico('receipt'), 'همه‌ی فاکتورها'));
    recent.slice(0, 30).forEach(i => rc.append(invoiceCard(i, {admin: true, noPay: true})));
    m.append(rc);
  }}),

  coaches: () => ({title: 'مدیریت مربیان', tab: 'coaches', build: async m => {
    const q = el('input', {placeholder: 'جستجوی نام یا نام کاربری'});
    const list = el('div');
    const load = async () => {
      const rows = await api('admin/coaches?q=' + encodeURIComponent(q.value));
      list.replaceChildren();
      if (!rows.length) list.append(card(EMPTY('مربی‌ای پیدا نشد.', 'users')));
      rows.forEach(c => list.append(card(
        el('div', {className: 'row', style: 'justify-content:space-between'},
          el('div', {className: 'grow'}, T('h3', c.name + (c.active ? '' : ' (غیرفعال)')),
            T('p', `اشتراک: ${c.until || 'ندارد'} · اعتبار: ${fa(c.credits)} · کیف پول: ${money(c.wallet)}`, 'muted small')),
          btn('مدیریت', () => show(PAGES.coachDetail(c), true), 'sm alt', 'sliders')))));
    };
    let timer; q.oninput = () => { clearTimeout(timer); timer = setTimeout(load, 280); };
    m.append(card(q), list); await load();
  }}),

  coachDetail: c => ({title: c.name, tab: 'coaches', build: async m => {
    const d = await api(`admin/coaches/${c.id}`);
    const reason = el('input', {placeholder: 'دلیل تنظیم دستی (الزامی برای کیف پول)'});
    const act = async body => { await api(`admin/coaches/${c.id}`, 'POST', body); toast('اعمال شد.', 'ok'); reload('coaches'); };
    m.append(card(el('h3', {}, ico(d.active ? 'user' : 'ban'), d.name + (d.active ? '' : ' — غیرفعال')),
      T('p', `@${d.username || '—'} · شناسه: ${d.tg}`, 'muted small'),
      T('p', `اشتراک: ${d.subscriptionActive ? 'فعال تا ' + d.until : (d.until ? 'منقضی از ' + d.until : 'ندارد')}`),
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
        const c = card(el('div', {className: 'row', style: 'justify-content:space-between'},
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
    m.append(card(el('h3', {}, ico('plus'), 'ساخت کد تخفیف جدید'),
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
    const list = el('div');
    rows.forEach(p => {
      const title = el('input', {value: p.title, maxLength: 120});
      const credits = el('input', {value: p.credits, inputMode: 'numeric'});
      const price = el('input', {value: p.price, inputMode: 'numeric'});
      list.append(card(el('div', {className: 'row', style: 'justify-content:space-between'},
        T('h3', `${p.code} ${p.active ? '' : '(غیرفعال)'}`), T('span', p.active ? 'فعال' : 'غیرفعال', 'tag ' + (p.active ? 'ok' : 'bad'))),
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
    m.append(card(el('h3', {}, ico('plus'), 'افزودن محصول جدید (مشترک با ربات)'),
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
      el('div', {className: 'row'}, el('input', {value: u.personal_code, readOnly: true, dir: 'ltr', style: 'font-weight:900;letter-spacing:1px'}),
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
    const stat = (label, value, sub = '') => card(el('div', {className: 'stat'}, T('div', String(value), 'n'), T('div', label, 'l')), sub ? T('p', sub, 'muted small') : null);
    m.append(el('div', {className: 'grid'},
      stat('مربیان کل', d.users.total_coaches),
      stat('اشتراک فعال', d.users.paid_active),
      stat('دوره‌ی آزمایشی', d.users.demo_active),
      stat('بدون دسترسی', d.users.no_access),
      stat('اشتراک منقضی', d.users.expired_subscriptions),
      stat('در حال انقضا', d.users.expiring_soon)));
    m.append(T('h3', 'مالی'));
    m.append(el('div', {className: 'grid'},
      stat('درآمد کل', money(d.finance.revenue_total)),
      stat('امروز', money(d.finance.revenue_today)),
      stat('این هفته', money(d.finance.revenue_week)),
      stat('این ماه', money(d.finance.revenue_month)),
      stat('پرداخت‌های در انتظار', d.finance.pending_payments),
      stat('پرداخت‌های تأییدشده', d.finance.confirmed_payments),
      stat('پرداخت‌های ردشده', d.finance.rejected_payments),
      stat('موجودی کل کیف پول‌ها', money(d.finance.wallet_total_balance))));
    m.append(T('h3', 'فعالیت پلتفرم'));
    m.append(el('div', {className: 'grid'},
      stat('برنامه‌های کل', d.activity.plans_created),
      stat('برنامه‌های ۳۰ روز اخیر', d.activity.plans_created_in_range),
      stat('لینک‌های آنلاین', d.activity.online_links),
      stat('خروجی‌های آفلاین', d.activity.offline_exports),
      stat('معرفی‌های موفق', d.activity.successful_referrals),
      stat('مربیان جدید', d.users.new_coaches)));
    m.append(T('p', 'موجودی کیف پول‌ها بدهی پلتفرم است، نه درآمد.', 'muted small'));
  }}),

  exercises: () => ({title: 'کتابخانه‌ی حرکات و رسانه', tab: 'exercises', build: async m => {
    const input = el('input', {placeholder: 'جستجوی حرکت'});
    const list = el('div');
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
            row.append(btn('مدیریت', () => show(PAGES.exerciseAdmin(ex), true), 'sm alt', 'sliders'));
            return row;
          }));
        if (!d.items.length) list.replaceChildren(card(EMPTY('حرکتی پیدا نشد.', 'search')));
      } catch (x) { list.replaceChildren(el('div', {className: 'error-box'}, x.message || String(x))); }
    };
    let timer; input.oninput = () => { clearTimeout(timer); timer = setTimeout(load, 280); };
    groupSel.onchange = () => { group = groupSel.value; load(); };
    const nt = el('input', {placeholder: 'نام حرکت جدید (فارسی)'});
    const ng = el('select', {}, ...(await api('admin/exercises?limit=1')).groups.map(g => el('option', {value: g, textContent: g})));
    m.append(card(el('h3', {}, ico('plus'), 'حرکت جدید'), nt, ng, btn('افزودن حرکت', async () => {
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
