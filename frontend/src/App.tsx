import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";
import type { Session } from "@supabase/supabase-js";
import { supabase } from "./lib/supabase";

type Page = "dashboard" | "signals" | "history" | "stats" | "profile" | "admin" | "rewards";
type Health = { ok?: boolean; database?: string; time?: string; mode?: string; service?: string };
type Market = { symbol: string; status?: string };
type Candle = { time: number | string; close: number };
type Analysis = { status: string; symbol: string; timeframe: string; side?: string; score?: number; confirmations?: number; groupsConfirmed?: number; reasons?: string[]; strategies?: {id:string;name:string;group:string;side:string;available:boolean;reason:string}[]; marketDataSource?: string; executionMode?: string };
type Signal = { id: string; symbol: string; side: "BUY"|"SELL"; entry: number; stop_loss: number; take_profit?: number; timeframe: string; score: number; status: string; created_at: string; result?: string; pnl_pct?: number };
type ToggleMap = { pocket:boolean; forex:boolean; futures:boolean; scalp:boolean; pro:boolean; classic:boolean };
const API = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/,"") || "https://javana-api.onrender.com/api";
const defaults: ToggleMap = { pocket:false, forex:true, futures:true, scalp:true, pro:true, classic:true };
const nav: {id:Page;icon:string;fa:string;en:string}[] = [
 {id:"profile",icon:"♙",fa:"پروفایل کاربری",en:"Profile"},
 {id:"stats",icon:"▥",fa:"آمار و گزارش‌ها",en:"Statistics"},
 {id:"dashboard",icon:"♛",fa:"داشبورد اصلی",en:"Dashboard"},
 {id:"history",icon:"◷",fa:"تاریخچه سیگنال",en:"Signal history"},
 {id:"rewards",icon:"🎁",fa:"جوایز ویژه",en:"Special rewards"}
];
const faDate = (value?: string) => value ? new Date(value).toLocaleString("fa-IR",{dateStyle:"short",timeStyle:"short"}) : "—";
const number = (v?:number|string|null,d=4) => v===undefined||v===null||!Number.isFinite(Number(v))?"—":Number(v).toLocaleString("en-US",{maximumFractionDigits:d});
function Robot(){return <div className="robot-scene" aria-label="JAVANA AI robot"><div className="world-grid"/><div className="orbit orbit-a"/><div className="orbit orbit-b"/><div className="robot-crown">♛</div><svg className="robot-svg" viewBox="0 0 280 320" role="img" aria-label="JAVANA armored AI robot"><defs><linearGradient id="armor" x1="0" x2="1" y1="0" y2="1"><stop stopColor="#f8ffff"/><stop offset=".25" stopColor="#6a8fb8"/><stop offset=".52" stopColor="#071b42"/><stop offset=".78" stopColor="#b4e7ff"/><stop offset="1" stopColor="#102a58"/></linearGradient><linearGradient id="visor" x1="0" x2="1"><stop stopColor="#030817"/><stop offset=".5" stopColor="#123b73"/><stop offset="1" stopColor="#010511"/></linearGradient><filter id="blueGlow"><feGaussianBlur stdDeviation="5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs><path d="M85 104 Q78 48 140 42 Q202 48 195 104 L214 160 L198 231 Q140 270 82 231 L66 160Z" fill="url(#armor)" stroke="#49cfff" strokeWidth="4"/><path d="M86 93 Q90 52 140 53 Q190 52 194 93 L183 157 Q140 184 97 157Z" fill="url(#visor)" stroke="#8bdfff" strokeWidth="5"/><path d="M105 116 L127 111 L139 117 M153 117 L165 111 L177 116" fill="none" stroke="#00dfff" strokeWidth="7" strokeLinecap="round" filter="url(#blueGlow)"/><path d="M129 143 Q140 153 151 143" fill="none" stroke="#2cbfff" strokeWidth="3"/><path d="M66 113 L45 137 L52 176 L77 168 M203 113 L225 137 L218 176 L193 168" fill="url(#armor)" stroke="#39cfff" strokeWidth="5"/><path d="M91 185 Q45 188 32 239 L55 280 L110 268 L125 217 M189 185 Q235 188 248 239 L225 280 L170 268 L155 217" fill="url(#armor)" stroke="#46caff" strokeWidth="5"/><path d="M89 194 Q140 216 191 194 L206 279 Q140 314 74 279Z" fill="url(#armor)" stroke="#75dcff" strokeWidth="5"/><path d="M111 222 L169 222 L178 265 L102 265Z" fill="#071632" stroke="#00cfff" strokeWidth="3"/><text x="140" y="248" fill="#ffdc79" textAnchor="middle" fontSize="14" fontWeight="bold">JAVANA</text><path d="M115 278 L140 290 L165 278" fill="none" stroke="#00d8ff" strokeWidth="5"/></svg><div className="robot-scan"><span>AI MARKET SCANNER</span><b>تحلیل زنده بازار</b><div className="scan-bars"><i/><i/><i/><i/><i/><i/></div></div></div>}
function App(){
 const [page,setPage]=useState<Page>("dashboard"),[lang,setLang]=useState<"fa"|"en">("fa"),[health,setHealth]=useState<Health|null>(null),[healthError,setHealthError]=useState(""),[marketFresh,setMarketFresh]=useState<"checking"|"live"|"stale"|"offline">("checking"),[lastMarketAt,setLastMarketAt]=useState<string>(""),[markets,setMarkets]=useState<Market[]>([]),[symbol,setSymbol]=useState("BTCUSDT"),[tf,setTf]=useState("5min"),[analysis,setAnalysis]=useState<Analysis|null>(null),[scanBusy,setScanBusy]=useState(false),[scanError,setScanError]=useState(""),[signals,setSignals]=useState<Signal[]>([]),[history,setHistory]=useState<Signal[]>([]),[toggles,setToggles]=useState<ToggleMap>(defaults),[toggleBusy,setToggleBusy]=useState(false),[session,setSession]=useState<Session|null>(null),[authOpen,setAuthOpen]=useState(true),[accessCode,setAccessCode]=useState(""),[authBusy,setAuthBusy]=useState(false),[authError,setAuthError]=useState(""),[toast,setToast]=useState(""),[selectedSignal,setSelectedSignal]=useState<Signal|null>(null),[strategies,setStrategies]=useState<{id:string;slug:string;name:string;enabled:boolean;timeframe:string}[]>([]),[performance,setPerformance]=useState({closed_trades:0,wins:0,losses:0,pnl_pct:0}),[todaySignalsCount,setTodaySignalsCount]=useState(0);
 const isFa=lang==="fa",t=(fa:string,en:string)=>isFa?fa:en;
 const configured=Boolean(supabase);
 const notify=(msg:string)=>{setToast(msg);window.setTimeout(()=>setToast(""),3500)};
 const loadHealth=useCallback(async()=>{
   try{const r=await fetch(`${API}/health`,{cache:"no-store"});const j=await r.json();setHealth(j);setHealthError(r.ok?"":j.error||"API health check failed");}
   catch(e){setHealth(null);setHealthError(e instanceof Error?e.message:"API unavailable");}
 },[]);
 const loadMarkets=useCallback(async()=>{
   try{const r=await fetch(`${API}/markets`,{cache:"no-store"});if(!r.ok)throw new Error("market list unavailable");const j=await r.json();const list:Market[]=j.markets??[];setMarkets(list);if(list.length&&!list.some(m=>m.symbol===symbol))setSymbol(list[0].symbol);
   }catch{setMarkets([]);}
 },[symbol]);
 const checkFreshness=useCallback(async()=>{
   try{
     const r=await fetch(`${API}/markets/${encodeURIComponent(symbol)}/candles?interval=1min`,{cache:"no-store"});
     if(!r.ok)throw new Error("market candles unavailable");
     const j=await r.json();const rows:Candle[]=j.candles??[];const rawTime=rows.length?Number(rows[rows.length-1].time):NaN;const latest=Number.isFinite(rawTime)?(rawTime<1e12?rawTime*1000:rawTime):NaN;
     if(!Number.isFinite(latest))throw new Error("No timestamp in market candles");
     const age=Math.max(0,Date.now()-latest);setLastMarketAt(new Date(latest).toISOString());setMarketFresh(age<=180000?"live":"stale");
   }catch{setMarketFresh("offline");}
 },[symbol]);
 const loadSignals=useCallback(async()=>{
   if(!supabase||!session?.user)return;
   const dayStart=new Date();dayStart.setHours(0,0,0,0);
   const [s,h,p,today]=await Promise.all([
     supabase.from("signals").select("id,symbol,side,entry,stop_loss,tp1,timeframe,score,status,created_at").eq("user_id",session.user.id).order("created_at",{ascending:false}).limit(8),
     supabase.from("signal_history").select("id,symbol,side,entry,stop_loss,tp1,timeframe,score,status,created_at,result,pnl_pct").eq("user_id",session.user.id).order("created_at",{ascending:false}).limit(100),
     supabase.rpc("get_user_performance"),
     supabase.from("signals").select("id",{count:"exact",head:true}).eq("user_id",session.user.id).gte("created_at",dayStart.toISOString())
   ]);
   if(!s.error)setSignals((s.data??[]).map((x:any)=>({...x,take_profit:x.tp1})));
   if(!h.error)setHistory((h.data??[]).map((x:any)=>({...x,take_profit:x.tp1})));
   if(!p.error&&p.data){const row=Array.isArray(p.data)?p.data[0]:p.data;if(row)setPerformance({closed_trades:Number(row.closed_trades||0),wins:Number(row.wins||0),losses:Number(row.losses||0),pnl_pct:Number(row.pnl_pct||0)});}
   if(!today.error)setTodaySignalsCount(today.count??0);
 },[session]);
 const loadSettings=useCallback(async()=>{
   if(!supabase||!session?.user)return;
   const {data,error}=await supabase.from("users_settings").select("value").eq("user_id",session.user.id).eq("key","dashboard").maybeSingle();
   if(!error&&data?.value)setToggles({...defaults,...data.value});
   let q=await supabase.from("strategies").select("id,slug,name,enabled,timeframe").eq("user_id",session.user.id).order("sort_order");
   if(!q.error&&!q.data?.length){
     const seed=[
       {user_id:session.user.id,slug:"scalp",name:"اسکالپ یک دقیقه",enabled:true,timeframe:"1min",sort_order:1},
       {user_id:session.user.id,slug:"pro",name:"تحلیل حرفه‌ای ده دقیقه",enabled:true,timeframe:"10min",sort_order:2},
       {user_id:session.user.id,slug:"classic",name:"استراتژی کلاسیک Forex",enabled:true,timeframe:"15min",sort_order:3}
     ];
     const inserted=await supabase.from("strategies").insert(seed);
     if(!inserted.error)q=await supabase.from("strategies").select("id,slug,name,enabled,timeframe").eq("user_id",session.user.id).order("sort_order");
   }
   if(!q.error)setStrategies(q.data??[]);
 },[session]);
 useEffect(()=>{void loadHealth();void loadMarkets();void checkFreshness();const id=window.setInterval(()=>{void loadHealth();void checkFreshness()},30000);return()=>window.clearInterval(id)},[loadHealth,loadMarkets,checkFreshness]);
 useEffect(()=>{if(!supabase)return;supabase.auth.getSession().then(({data})=>setSession(data.session));const {data:{subscription}}=supabase.auth.onAuthStateChange((_event,s)=>setSession(s));return()=>subscription.unsubscribe()},[]);
 useEffect(()=>{void loadSignals();void loadSettings()},[loadSignals,loadSettings]);
 useEffect(()=>{if(!session){setSignals([]);setHistory([]);setPerformance({closed_trades:0,wins:0,losses:0,pnl_pct:0});setTodaySignalsCount(0);setStrategies([]);setToggles(defaults);}},[session]);
 useEffect(()=>{const client=supabase;if(!client||!session?.user)return;const channel=client.channel("javana-user-live").on("postgres_changes",{event:"*",schema:"public",table:"signals",filter:`user_id=eq.${session.user.id}`},()=>void loadSignals()).on("postgres_changes",{event:"*",schema:"public",table:"signal_history",filter:`user_id=eq.${session.user.id}`},()=>void loadSignals()).subscribe();return()=>{void client.removeChannel(channel)}},[session,loadSignals]);
 async function scan(){if(!toggles.futures){setScanError(t("بازار فیوچرز خاموش است؛ ابتدا آن را روشن کنید.","Futures market is switched off. Enable it before scanning."));return;}setScanBusy(true);setScanError("");try{const r=await fetch(`${API}/analysis/${encodeURIComponent(symbol)}?timeframe=${tf}`,{cache:"no-store"});const j=await r.json();if(!r.ok)throw new Error(j.error||"Analysis request failed");setAnalysis(j);await checkFreshness();}catch(e){setAnalysis(null);setScanError(e instanceof Error?e.message:"Market scan failed");}finally{setScanBusy(false)}}
 async function saveToggle(key:keyof ToggleMap,value:boolean){
   if(!supabase||!session?.user){notify(t("برای ذخیره تنظیمات ابتدا وارد حساب شوید و اتصال Supabase را تنظیم کنید.","Sign in and configure Supabase to save settings."));return;}
   setToggleBusy(true);const next={...toggles,[key]:value};
   const {error}=await supabase.from("users_settings").upsert({user_id:session.user.id,key:"dashboard",value:next,updated_at:new Date().toISOString()},{onConflict:"user_id,key"});
   setToggleBusy(false);if(error){notify(error.message);return;}
   if(["scalp","pro","classic"].includes(key)){
     const strategyUpdate=await supabase.from("strategies").update({enabled:value,updated_at:new Date().toISOString()}).eq("user_id",session.user.id).eq("slug",key);
     if(strategyUpdate.error){notify(strategyUpdate.error.message);return;}
     setStrategies(v=>v.map(s=>s.slug===key?{...s,enabled:value}:s));
   }
   setToggles(next);notify(t("تنظیمات در دیتابیس ذخیره شد.","Settings saved to database."));
 }
 async function saveStrategy(id:string,enabled:boolean){
   if(!supabase||!session?.user){notify(t("برای ذخیره استراتژی وارد حساب شوید.","Sign in to save strategy settings."));return;}
   const {error}=await supabase.from("strategies").update({enabled,updated_at:new Date().toISOString()}).eq("id",id).eq("user_id",session.user.id);
   if(error){notify(error.message);return;}setStrategies(v=>v.map(s=>s.id===id?{...s,enabled}:s));
 }
 async function authenticate(){
   setAuthBusy(true);setAuthError("");
   try{
     const response=await fetch(`${API}/access/login`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({code:accessCode})});
     const body=await response.json().catch(()=>({}));
     if(!response.ok)throw new Error(body.error||"کد ورود معتبر نیست.");
     if(!supabase)throw new Error("اتصال Supabase تنظیم نشده است.");
     const auth=await supabase.auth.getSession();
     if(!auth.data.session){
       const anonymous=await supabase.auth.signInAnonymously();
       if(anonymous.error)throw new Error("کد درست است، اما ورود مهمان Supabase فعال نیست: "+anonymous.error.message);
       setSession(anonymous.data.session);
     }else setSession(auth.data.session);
     setAuthOpen(false);setAccessCode("");notify(t("ورود موفق بود.","Access granted."));
   }catch(e){setAuthError(e instanceof Error?e.message:"ورود ناموفق بود.");}
   finally{setAuthBusy(false);}
 }
 async function signOut(){if(!supabase)return;await supabase.auth.signOut();setSession(null);setSignals([]);setHistory([]);setPerformance({closed_trades:0,wins:0,losses:0,pnl_pct:0});setTodaySignalsCount(0);notify(t("خارج شدید.","Signed out."));}
 const winRate=performance.closed_trades?Math.round(performance.wins/performance.closed_trades*100):null;
 const totalPnl=performance.pnl_pct;
 const activeStrategies=strategies.filter(s=>s.enabled).length;
 const robotStatus=marketFresh==="live"?"آنلاین":marketFresh==="stale"?"داده قدیمی":marketFresh==="offline"?"آفلاین":"در حال بررسی";
 const marketLabel=marketFresh==="live"?t("داده بازار زنده است","LIVE MARKET DATA"):marketFresh==="stale"?t("داده بازار قدیمی است","STALE MARKET DATA"):marketFresh==="offline"?t("اتصال بازار قطع است","MARKET OFFLINE"):t("در حال بررسی بازار","CHECKING MARKET");
 const signalRows=page==="history"?history:signals;
 const currentNav=nav.find(n=>n.id===page)??{id:"admin" as Page,icon:"♜",fa:"پنل مدیریت",en:"Admin panel"};
 return <main className={`javana-app ${isFa?"rtl":"ltr"}`} dir={isFa?"rtl":"ltr"}>
  <div className="ambient ambient-one"/><div className="ambient ambient-two"/>
  <header className="topbar">
   <div className="top-left"><button className="lang-button" onClick={()=>setLang(isFa?"en":"fa")}>{isFa?"فارسی / EN":"EN / فارسی"}</button><span className={`market-pill ${marketFresh}`}><i/>{marketLabel}</span></div>
   <div className="crumb"><span>JAVANA</span><b>/ {currentNav[isFa?"fa":"en"]}</b></div>
  </header>
  <div className="mobile-brand"><span>♛</span><strong>JAVANA</strong><small>TRADER AI · SMART MARKET INTELLIGENCE</small></div>
  {page==="dashboard"&&<section className="hero-panel neon-frame">
   <div className="hero-copy"><span className="eyebrow">JAVANA · PROFESSIONAL V2</span><h1>SMART SIGNALS<br/><em>BIG DISCIPLINE</em></h1><p>{t("سامانه هوشمند تحلیل بازار و سیگنال آزمایشی","AI market intelligence and paper-signal system")}</p><div className="hero-live"><i className={marketFresh==="live"?"pulse":""}/><b>{robotStatus}</b><small>{t("آخرین داده بازار","Last market candle")}: {lastMarketAt?faDate(lastMarketAt):"—"}</small></div></div>
   <div className="hero-center"><Robot/></div>
   <div className="hero-side"><div className="side-stat gold"><small>{t("سیگنال‌های ثبت‌شده امروز","Signals recorded today")}</small><strong>{configured&&session?todaySignalsCount:"—"}</strong><span>{t("تعداد ثبت‌شده در حساب","Saved in your account")}</span><hr/><small>{t("فقط سیگنال معتبر","Validated signals only")}</small></div><div className="side-stat gold"><small>{t("وضعیت کلی ربات","Bot status")}</small><strong className={marketFresh==="live"?"green-text":"amber-text"}>{robotStatus}</strong><span>{t("وضعیت API بازار","Market API status")}: {marketFresh==="live"?"OK":"—"}</span><hr/><small>Paper Only · No live orders</small></div></div>
  </section>}
  {page==="dashboard"&&<section className="metric-grid">
   <article className="metric-card purple"><span className="metric-icon">🏆</span><small>{t("نرخ موفقیت واقعی","Verified win rate")}</small><strong>{winRate===null?"—":winRate+"%"}</strong><div className="progress"><i style={{width:(winRate??0)+"%"}}/></div><em>{t("فقط معاملات بسته‌شده","Closed trades only")}</em></article>
   <article className="metric-card green"><span className="metric-icon">▥</span><small>{t("سود و زیان ثبت‌شده","Recorded P&L")}</small><strong>{performance.closed_trades?((totalPnl>0?"+":"")+number(totalPnl,2)+"%"):"—"}</strong><div className="sparkline"><i/><i/><i/><i/><i/><i/><i/><i/></div><em>{t("محاسبه از نتایج واقعی","From recorded outcomes")}</em></article>
   <article className="metric-card blue"><span className="metric-icon">◷</span><small>{t("زمان پاسخ‌دهی","Response time")}</small><strong>{analysis?"< 1 min":"—"}</strong><em>{analysis?t("تحلیل اخیر تکمیل شد","Last analysis completed"):t("هنوز اندازه‌گیری نشده","Not measured yet")}</em></article>
   <article className="metric-card gold"><span className="metric-icon">⬡</span><small>{t("استراتژی‌های فعال","Active strategies")}</small><strong>{strategies.length?activeStrategies+"/"+strategies.length:"—"}</strong><em>{t("تنظیمات حساب کاربری","Your saved settings")}</em></article>
  </section>}
  {page==="dashboard"&&<section className="market-section neon-frame">
   <div className="section-head"><div><span className="section-icon">📡</span><div><h2>{t("مدیریت بازارها","MARKET CONTROL CENTER")}</h2><p>{t("کنترل مجزای هر بازار و مدیریت ارسال سیگنال‌ها","Independent market controls and signal settings")}</p></div></div><span className="section-kicker">MARKET CONTROL CENTER</span></div>
   <div className="market-grid">
    <MarketCard color="violet" icon="⬡" title={t("پکیج آپشن","OPTIONS")} subtitle="OPTIONS" enabled={toggles.pocket} busy={toggleBusy} onChange={v=>void saveToggle("pocket",v)} onSettings={()=>notify(t("تنظیمات آپشن پس از اتصال سرویس مربوطه فعال می‌شود.","Options settings require a connected provider."))}/>
    <MarketCard color="emerald" icon="€$" title={t("فارکس","FOREX")} subtitle="FOREX · FX" enabled={toggles.forex} busy={toggleBusy} onChange={v=>void saveToggle("forex",v)} onSettings={()=>notify(t("تنظیمات فارکس در پنل تنظیمات حساب قرار دارد.","Forex settings are in account settings."))}/>
    <MarketCard color="red" icon="₿" title={t("فیوچرز بایننس","BINANCE FUTURES")} subtitle="BINANCE · USDT-M" enabled={toggles.futures} busy={toggleBusy} onChange={v=>void saveToggle("futures",v)} onSettings={()=>notify(t("مدیریت ریسک فیوچرز در نسخه Paper Only است.","Futures risk controls are Paper Only."))}/>
   </div>
  </section>}
  {page==="dashboard"&&<section className="strategy-section neon-frame">
   <div className="section-head"><div><span className="section-icon">♛</span><div><h2>{t("استراتژی‌های فعال","ACTIVE STRATEGIES")}</h2><p>{t("کنترل و تنظیم استراتژی‌های تحلیل","Manage analysis strategies")}</p></div></div><button className="outline-gold" onClick={()=>setPage("profile")}>{t("مدیریت استراتژی‌ها","Manage strategies")} ›</button></div>
   <div className="strategy-layout"><div className="strategy-grid">
    <StrategyCard icon="◷" name={t("۱ دقیقه","1 MIN")} detail={t("اسکن سریع بازار","Fast market scan")} enabled={toggles.scalp} color="blue" onChange={v=>void saveToggle("scalp",v)}/>
    <StrategyCard icon="▥" name={t("۱۰ دقیقه","10 MIN")} detail={t("تحلیل حرفه‌ای","Professional analysis")} enabled={toggles.pro} color="green" onChange={v=>void saveToggle("pro",v)}/>
    <StrategyCard icon="◎" name="Forex" detail={t("استراتژی کلاسیک","Classic forex")} enabled={toggles.classic} color="blue" onChange={v=>void saveToggle("classic",v)}/>
   </div><div className="latest-card"><div className="latest-head"><b>{t("آخرین سیگنال‌ها","LATEST SIGNALS")}</b><span>LIVE</span></div>{signals.length?signals.slice(0,3).map(s=><button key={s.id} className="latest-row" onClick={()=>setSelectedSignal(s)}><b className={s.side==="BUY"?"buy":"sell"}>{s.side}</b><strong>{s.symbol}</strong><time>{new Date(s.created_at).toLocaleTimeString(isFa?"fa-IR":"en-GB",{hour:"2-digit",minute:"2-digit"})}</time></button>):<div className="empty-state">{t("هنوز سیگنال ثبت‌شده‌ای وجود ندارد","No saved signals yet")}</div>}<button className="text-link" onClick={()=>setPage("signals")}>{t("مشاهده همه","View all")} ←</button></div></div>
  </section>}
  {page==="dashboard"&&<div className="connection-strip"><span>💎</span><b>JAVANA <small>PRO V2</small></b><span className="connection-status"><i className={marketFresh==="live"?"pulse":""}/>{t("وضعیت داده بازار","MARKET DATA")}: {marketFresh==="live"?t("زنده","LIVE"):t("تأیید نشده","UNVERIFIED")}</span><span className="paper-label">🛡 PAPER ONLY</span><span className="brand-crown">♛</span></div>}
  {page==="dashboard"&&<section className="scan-panel neon-frame"><div><span className="section-kicker">AI MARKET SCANNER</span><h2>{t("اسکن و تحلیل بازار","Market scan & analysis")}</h2><p>{t("داده زنده بایننس؛ انتشار سیگنال فقط پس از عبور از فیلترهای اعتبارسنجی.","Live Binance data; no signal is published before validation gates pass.")}</p></div><div className="scan-controls"><label>{t("نماد","Symbol")}<select value={symbol} onChange={e=>setSymbol(e.target.value)}>{markets.map(m=><option key={m.symbol} value={m.symbol}>{m.symbol}</option>)}{!markets.length&&<option value={symbol}>{symbol}</option>}</select></label><label>{t("بازه زمانی","Timeframe")}<select value={tf} onChange={e=>setTf(e.target.value)}>{["1min","5min","15min","30min","1h","4h","1day"].map(x=><option key={x}>{x}</option>)}</select></label><button className="scan-button" disabled={scanBusy} onClick={()=>void scan()}>{scanBusy?t("در حال تحلیل…","SCANNING…"):t("شروع تحلیل","START ANALYSIS")} ↗</button></div>
   {scanError&&<div className="inline-error">{scanError}</div>}{analysis&&<div className="analysis-result"><b>{analysis.status}</b><span>{analysis.symbol} · {analysis.timeframe} · {analysis.side||"—"}</span><span>{t("امتیاز","Score")}: {analysis.score??"—"}/100</span><small>{analysis.reasons?.slice(0,2).join(" · ")}</small></div>}{healthError&&<div className="inline-error">{t("ارتباط API در دسترس نیست: ","API unavailable: ")+healthError}</div>}
  </section>}
  {page==="admin"&&session?.user.app_metadata?.role==="admin"&&<PagePanel title={t("پنل مدیریت","ADMIN CONTROL CENTER")} kicker="SECURE ADMIN AREA" description={t("نمای کلی داده‌های سیستم و رخدادهای ثبت‌شده؛ دسترسی بر اساس app_metadata امن.","System overview and audit events; access is gated by trusted app_metadata.")}><AdminOverview client={supabase} isFa={isFa}/></PagePanel>}
  {page==="admin"&&session?.user.app_metadata?.role!=="admin"&&<PagePanel title={t("دسترسی محدود است","ACCESS RESTRICTED")} kicker="ADMIN ONLY" description={t("این بخش فقط برای حساب‌هایی با نقش admin در app_metadata فعال است.","This area is restricted to accounts with admin role in app_metadata.")}><div className="empty-state large">{t("برای دسترسی مدیر، نقش را از سمت امن سرور تنظیم کنید؛ metadata قابل‌ویرایش کاربر پذیرفته نیست.","Grant admin through a trusted server-side app_metadata update. User-editable metadata is not accepted.")}</div></PagePanel>}
  {page==="rewards"&&<PagePanel title={t("جوایز ویژه","SPECIAL REWARDS")} kicker="JAVANA REWARDS" description={t("نمایش جوایز فقط پس از تعریف کمپین و اعتبارسنجی حساب انجام می‌شود.","Rewards appear only after a campaign is configured and the account is verified.")}><div className="empty-state large">{t("در حال حاضر کمپین جایزه فعالی ثبت نشده است.","There are no active reward campaigns at the moment.")}</div></PagePanel>}
  {page==="signals"&&<PagePanel title={t("سیگنال‌های زنده","LIVE SIGNALS")} kicker="LIVE SIGNAL MONITOR" description={t("فقط سیگنال‌هایی که واقعاً در حساب ذخیره شده‌اند نمایش داده می‌شوند.","Only signals actually saved to your account are shown.")}><SignalTable rows={signals} isFa={isFa} onSelect={setSelectedSignal}/></PagePanel>}
  {page==="history"&&<PagePanel title={t("تاریخچه سیگنال‌ها","SIGNAL HISTORY")} kicker="VERIFIED RECORDS" description={t("سوابق ثبت‌شده و نتایج بسته‌شده؛ بدون آمار ساختگی.","Saved records and closed outcomes; no synthetic statistics.")}><SignalTable rows={history} isFa={isFa} onSelect={setSelectedSignal}/></PagePanel>}
  {page==="stats"&&<PagePanel title={t("آمار و گزارش‌ها","PERFORMANCE ANALYTICS")} kicker="ACCOUNT PERFORMANCE" description={t("آمار فقط بر اساس نتایج ثبت‌شده در تاریخچه محاسبه می‌شود.","Metrics are calculated only from recorded history.")}><div className="report-grid"><ReportStat label={t("معاملات بسته‌شده","Closed trades")} value={String(performance.closed_trades)}/><ReportStat label={t("نرخ برد","Win rate")} value={winRate===null?"—":winRate+"%"}/><ReportStat label={t("سود/زیان تجمعی","Cumulative P&L")} value={performance.closed_trades?number(totalPnl,2)+"%":"—"}/><ReportStat label={t("سیگنال‌های امروز","Today's signals")} value={configured&&session?String(todaySignalsCount):"—"}/></div><p className="muted-note">{t("نتایج Paper Only معیار قطعی عملکرد در بازار واقعی نیستند.","Paper-only results are not proof of live-market performance.")}</p></PagePanel>}
  {page==="profile"&&<PagePanel title={t("پروفایل و تنظیمات","PROFILE & SETTINGS")} kicker="ACCOUNT CONTROL" description={t("مدیریت حساب، اتصال دیتابیس و استراتژی‌ها","Manage account, database connection and strategies")}><div className="profile-card"><div className="profile-avatar">♙</div><div><b>{session?.user.email||t("مهمان","Guest")}</b><small>{configured?(session?t("حساب متصل","Authenticated account"):t("برای همگام‌سازی وارد شوید","Sign in to sync")):t("Supabase پیکربندی نشده","Supabase not configured")}</small></div><button className="outline-gold" onClick={()=>session?void signOut():setAuthOpen(true)}>{session?t("خروج","Sign out"):t("ورود با کد","Enter access code")}</button>{session?.user.app_metadata?.role==="admin"&&<button className="outline-gold" onClick={()=>setPage("admin")}>{t("پنل مدیریت","Admin panel")}</button>}</div><h3 className="subheading">{t("کنترل بازارها","MARKET CONTROLS")}</h3><div className="settings-list">{(["pocket","forex","futures"] as const).map(k=><SettingSwitch key={k} title={k==="pocket"?t("پکیج آپشن","Options"):k==="forex"?"Forex":t("فیوچرز بایننس","Binance futures")} enabled={toggles[k]} onChange={v=>void saveToggle(k,v)}/>)}</div><h3 className="subheading">{t("استراتژی‌ها","STRATEGIES")}</h3><div className="settings-list">{(["scalp","pro","classic"] as const).map(k=><SettingSwitch key={k} title={k==="scalp"?t("اسکالپ یک دقیقه","1-minute scalp"):k==="pro"?t("تحلیل حرفه‌ای ده دقیقه","10-minute pro analysis"):t("فارکس کلاسیک","Classic forex")} enabled={toggles[k]} onChange={v=>void saveToggle(k,v)}/>)}</div><div className="account-meta"><span>API: {health?.ok?"CONNECTED":"UNAVAILABLE"}</span><span>DB: {health?.database||"UNKNOWN"}</span><span>Supabase: {configured?(session?"AUTHENTICATED":"CONFIGURED · SIGN IN"):"NOT CONFIGURED"}</span></div></PagePanel>}
  <footer className="app-footer">JAVANA AI TRADING SYSTEM · PROFESSIONAL V2 · PAPER ONLY · {t("بدون اجرای سفارش واقعی","NO LIVE ORDER EXECUTION")}</footer>
  <nav className="bottom-nav">{nav.map(n=><button key={n.id} className={page===n.id?"active":""} onClick={()=>setPage(n.id)}><span>{n.icon}</span><small>{n[isFa?"fa":"en"]}</small></button>)}</nav>
  {toast&&<div className="toast">{toast}</div>}
  {authOpen&&<div className="modal-backdrop" onClick={()=>{if(session)setAuthOpen(false)}}><div className="auth-modal" onClick={e=>e.stopPropagation()}>{session&&<button className="modal-close" onClick={()=>setAuthOpen(false)}>×</button>}<span className="section-kicker">JAVANA SECURE ACCESS</span><h2>{t("ورود به جاوانا","Enter JAVANA")}</h2><p>{t("کد دسترسی مشترک را وارد کنید.","Enter the shared access code.")}</p><label>{t("کد ورود","Access code")}<input type="password" inputMode="numeric" value={accessCode} onChange={e=>setAccessCode(e.target.value.replace(/\D/g,"").slice(0,8))} autoComplete="one-time-code" maxLength={8}/></label>{authError&&<div className="inline-error">{authError}</div>}<button className="scan-button" disabled={authBusy||accessCode.length!==8} onClick={()=>void authenticate()}>{authBusy?t("در حال بررسی…","Checking…"):t("ورود","Enter")}</button></div></div>}
  {selectedSignal&&<div className="modal-backdrop" onClick={()=>setSelectedSignal(null)}><div className="signal-modal" onClick={e=>e.stopPropagation()}><button className="modal-close" onClick={()=>setSelectedSignal(null)}>×</button><span className={`side-badge ${selectedSignal.side.toLowerCase()}`}>{selectedSignal.side}</span><h2>{selectedSignal.symbol}</h2><div className="detail-grid"><ReportStat label={t("ورود","Entry")} value={number(selectedSignal.entry,8)}/><ReportStat label="SL" value={number(selectedSignal.stop_loss,8)}/><ReportStat label="TP" value={number(selectedSignal.take_profit,8)}/><ReportStat label={t("قدرت","Score")} value={String(selectedSignal.score??"—")}/><ReportStat label={t("بازه زمانی","Timeframe")} value={selectedSignal.timeframe}/><ReportStat label={t("وضعیت","Status")} value={selectedSignal.status}/></div><small>{faDate(selectedSignal.created_at)}</small></div></div>}
 </main>
}
function MarketCard({color,icon,title,subtitle,enabled,busy,onChange,onSettings}:{color:string;icon:string;title:string;subtitle:string;enabled:boolean;busy:boolean;onChange:(v:boolean)=>void;onSettings:()=>void}){return <article className={`market-card ${color}`}><div className="market-card-head"><span>{icon}</span><div><b>{title}</b><small>{subtitle}</small></div></div><div className="market-toggle-row"><span>{enabled?"روشن":"خاموش"}</span><button disabled={busy} aria-label={title+" toggle"} aria-pressed={enabled} className={`switch ${enabled?"on":""}`} onClick={()=>onChange(!enabled)}><i/></button></div><button className="market-settings" onClick={onSettings}>تنظیمات <span>☷</span></button></article>}
function StrategyCard({icon,name,detail,enabled,color,onChange}:{icon:string;name:string;detail:string;enabled:boolean;color:string;onChange:(v:boolean)=>void}){return <article className={`strategy-card ${color}`}><span className="strategy-icon">{icon}</span><b>{name}</b><small>{detail}</small><button className={`active-chip ${enabled?"enabled":""}`} onClick={()=>onChange(!enabled)}>{enabled?"فعال":"غیرفعال"} <i>{enabled?"✓":"×"}</i></button></article>}
function PagePanel({title,kicker,description,children}:{title:string;kicker:string;description:string;children:ReactNode}){return <section className="page-panel neon-frame"><span className="section-kicker">{kicker}</span><h2>{title}</h2><p>{description}</p>{children}</section>}
function SignalTable({rows,isFa,onSelect}:{rows:Signal[];isFa:boolean;onSelect:(s:Signal)=>void}){if(!rows.length)return <div className="empty-state large">{isFa?"هنوز رکوردی در دیتابیس ثبت نشده است. پس از اتصال حساب و ثبت سیگنال معتبر، اطلاعات اینجا نمایش داده می‌شود.":"No records are stored yet. Connect your account and validated signals will appear here."}</div>;return <div className="table-scroll"><table className="signal-table"><thead><tr>{(isFa?["جهت","نماد","ورود","حد ضرر","حد سود","بازه","قدرت","وضعیت","زمان"]:["Side","Symbol","Entry","Stop loss","Take profit","TF","Score","Status","Time"]).map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>{rows.map(s=><tr key={s.id} onClick={()=>onSelect(s)}><td><b className={`side-badge ${s.side.toLowerCase()}`}>{s.side}</b></td><td>{s.symbol}</td><td>{number(s.entry,8)}</td><td>{number(s.stop_loss,8)}</td><td>{number(s.take_profit,8)}</td><td>{s.timeframe}</td><td>{s.score??"—"}</td><td>{s.status}</td><td>{new Date(s.created_at).toLocaleString(isFa?"fa-IR":"en-GB")}</td></tr>)}</tbody></table></div>}
function AdminOverview({client,isFa}:{client:typeof supabase;isFa:boolean}){const [summary,setSummary]=useState({profiles:0,signals:0,subscriptions:0,logs:[] as {id:number;level:string;event:string;created_at:string}[]});const [error,setError]=useState("");useEffect(()=>{let live=true;if(!client)return;void Promise.all([client.from("profiles").select("id",{count:"exact",head:true}),client.from("signals").select("id",{count:"exact",head:true}),client.from("subscriptions").select("id",{count:"exact",head:true}),client.from("system_logs").select("id,level,event,created_at").order("created_at",{ascending:false}).limit(12)]).then(([p,s,b,l])=>{if(!live)return;const failed=[p.error,s.error,b.error,l.error].find(Boolean);if(failed){setError(failed.message);return;}setSummary({profiles:p.count??0,signals:s.count??0,subscriptions:b.count??0,logs:l.data??[]});});return()=>{live=false}},[client]);return <><div className="report-grid"><ReportStat label={isFa?"کاربران":"Users"} value={String(summary.profiles)}/><ReportStat label={isFa?"سیگنال‌ها":"Signals"} value={String(summary.signals)}/><ReportStat label={isFa?"اشتراک‌ها":"Subscriptions"} value={String(summary.subscriptions)}/><ReportStat label={isFa?"رخدادهای اخیر":"Recent logs"} value={String(summary.logs.length)}/></div>{error&&<div className="inline-error">{error}</div>}<h3 className="subheading">{isFa?"گزارش رخدادهای سیستم":"SYSTEM AUDIT LOG"}</h3>{summary.logs.length?<div className="table-scroll"><table className="signal-table"><thead><tr><th>LEVEL</th><th>EVENT</th><th>TIME</th></tr></thead><tbody>{summary.logs.map(x=><tr key={x.id}><td>{x.level}</td><td>{x.event}</td><td>{new Date(x.created_at).toLocaleString(isFa?"fa-IR":"en-GB")}</td></tr>)}</tbody></table></div>:<div className="empty-state">{isFa?"هنوز رخدادی ثبت نشده است.":"No audit events recorded yet."}</div>}</>}
function ReportStat({label,value}:{label:string;value:string}){return <div className="report-stat"><small>{label}</small><b>{value}</b></div>}
function SettingSwitch({title,enabled,onChange}:{title:string;enabled:boolean;onChange:(v:boolean)=>void}){return <div className="setting-row"><b>{title}</b><button className={`switch ${enabled?"on":""}`} aria-pressed={enabled} onClick={()=>onChange(!enabled)}><i/></button></div>}
export default App;
