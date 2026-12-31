import {floorPlan} from "./floor.js?ui=4";

const UI_VERSION = 4;
const RELOAD = "Rotor has been updated. Reload this tab to open the current dashboard.";

const $ = id => document.getElementById(id);
const paths = {
  layers:"m3 7 9-5 9 5-9 5z M3 12l9 5 9-5 M3 17l9 5 9-5",
  pipe:"M3 3h6v6H3zM15 15h6v6h-6zM9 6h6q3 0 3 3v6M6 9v6q0 3 3 3h6",
  list:"M8 5h13M8 12h13M8 19h13M3 5h.5M3 12h.5M3 19h.5",
  pause:"M8 5v14M16 5v14",play:"M7 4v16l13-8Z",down:"m6 9 6 6 6-6",arrow:"M4 12h16m-6-6 6 6-6 6",
  plus:"M5 12h14M12 5v14",minus:"M5 12h14",fit:"M3 9V4h5M16 4h5v5M21 15v5h-5M8 20H3v-5",
  robot:"M3 21h12M5 21l1-4h6l1 4M7 17 3 8l4-3 5 11M6 5l10-2 1 4-8 3M16 7l3 4m-4 3 1-3 4-1 2 2",
  rack:"M4 3h16v5H4zM4 10h16v5H4zM4 17h16v4H4zM7 5.5h.5M7 12.5h.5M7 19h.5",
  cpu:"M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
  wave:"M2 12h4l3-9 5 18 3-9h5",
  thermometer:"M9 14V5a3 3 0 0 1 6 0v9a5 5 0 1 1-6 0ZM12 16v2M12 11v6",
  bolt:"M14 2 4 14h7l-1 8 10-12h-7Z", repair:"M14 6a5 5 0 0 0-5 6l-6 6 3 3 6-6a6 6 0 0 0 8-7l-4 4-4-4 4-4z",
  cube:"M12 2 2 7v10l10 5 10-5V7zM2 7l10 5 10-5M12 12v10",
  check:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM7 12l3.5 3.5 6-7",
  repeat:"M20 11a8 8 0 1 0-2 7M20 4v7h-7",
};
const icon = key => `<i><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${key==="pause"?3:1.8}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[key]}"/></svg></i>`;
document.querySelectorAll("[data-icon]").forEach(el=>el.outerHTML = icon(el.dataset.icon));
const statuses = ["healthy","recovering","warning","critical","stopped"];
const pad = (value, digits=2) => String(value).padStart(digits,"0");
const id = n => pad(n,3);
const label = s => s.charAt(0).toUpperCase() + s.slice(1);
const fmt = n => n.toLocaleString("en-US");
const clock = sec => [Math.floor(sec/3600), Math.floor(sec/60)%60, sec%60].map(v=>pad(v)).join(":");
const siteOf = asset => Math.floor((asset-1)/100);
const escape = text => String(text).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;");
let asset = 42, view = "floor", data, revision = 0, busy = false, pending = false;
const drawFloor = floorPlan($("factory"), selectAsset);

const isRack = n => data.sites[siteOf(n)].equipment === "rack";
const code = n => (isRack(n)?"RACK-":"BOT-")+id(n);

function automation() {
  const toggle = $("random");
  toggle.disabled = false;
  toggle.setAttribute("aria-checked", String(data.randomFaults));
  const active = Object.keys(data.faults).map(Number).sort((a,b)=>data.faults[a]-data.faults[b]);
  const html = active.length ? active.map(n=>{
    const status = data.status[n-1];
    const state = status==="healthy" ? "developing" : status;
    const city = data.sites[siteOf(n)].city;
    const name = city+" "+code(n)+" · "+state;
    return `<button data-jump="${n}" title="${name}" aria-label="${name}" class="alert-link ${state}">
      <span class="dot"></span>${city} ${code(n)}</button>`;
  }).join("") : `<span class="dim">${data.randomFaults?"Waiting for the next fault":"Manual injection only"}</span>`;
  if ($("active").dataset.last !== html) {
    $("active").innerHTML = html;
    $("active").dataset.last = html;
  }
}

function siteIcon(rack) {
  const drawing = rack ? `
    <path d="M6 12L20 5l18 8-14 7Z" fill="#89aed2"/>
    <path d="M6 12l18 8v20L6 32Z" fill="#24446a"/>
    <path d="M24 20l14-7v20l-14 7Z" fill="#446b95"/>
    <g stroke="#a0d6f3" stroke-width="1.7"><path d="M9 18l9 4m-9 1 9 4m-9 1 9 4"/></g>
    <path d="M21 22v2m0 3v2m0 3v2" stroke="#4afad0" stroke-width="2"/>
    <path d="M28 20v15m3-16v15m3-17v15" stroke="#274b72"/>
  ` : `
    <path d="M4 37h24l-2-7H7Z" fill="#54718e"/>
    <path d="M17 29L8 11l17-4 8 10" stroke="#ad5712" stroke-width="10" fill="none"/>
    <path d="M17 29L8 11l17-4 8 10" stroke="#ffab32" stroke-width="7" fill="none"/>
    <g stroke="#ffbd5a" fill="#344e6b" stroke-width="2">
      <circle cx="17" cy="26" r="7"/><circle cx="8" cy="11" r="5"/><circle cx="25" cy="7" r="4"/>
    </g>
    <path d="M32 15l3 5m-4 7-2-5 8-4 3 5" stroke="#344e6b" stroke-width="3" fill="none"/>
  `;
  return `<svg class="site-icon" viewBox="0 0 44 44" aria-hidden="true">${drawing}</svg>`;
}
function sites(active) {
  if (!$("sites").children.length) {
    $("sites").innerHTML = data.sites.map(({city,equipment},i)=>`<button class="site" data-site="${i}">${siteIcon(equipment==="rack")}
      <span><b>${city}</b><span class="site-type">${equipment==="rack"?"Data center":"Robotics plant"}</span><small></small></span></button>`).join("");
  }
  for (const button of $("sites").children) {
    const idx = +button.dataset.site;
    const group = data.status.slice(idx*100, idx*100+100);
    const top = statuses.findLast(s=>group.includes(s)) || "healthy";
    const count = group.filter(s=>s===top).length;
    const newlySelected = active === idx && !button.classList.contains("selected");
    button.classList.toggle("selected", active === idx);
    if (newlySelected && $("sites").scrollWidth > $("sites").clientWidth) {
      $("sites").scrollLeft = button.offsetLeft - ($("sites").clientWidth - button.offsetWidth)/2;
    }
    button.setAttribute("aria-pressed", active === idx);
    const incidentCount = Object.keys(data.faults).filter(n=>siteOf(n)===idx).length;
    const early = top==="healthy" && incidentCount>0;
    button.querySelector("small").innerHTML = early
      ? `<span class="dot developing"></span>${incidentCount} developing`
      : `<span class="dot ${top}"></span>${count} ${top}`;
  }
  const rack = isRack(asset);
  $("site-title").textContent = data.sites[active].city + (rack?" data center":" robotics plant");
  $("site-sub").textContent = rack?"10 rows · 100 server racks":"10 assembly lines · 100 robots";
  const group = data.status.slice(active*100,active*100+100);
  $("legend").innerHTML = statuses.map(s=>{
    const n = group.filter(status=>status===s).length;
    const target = group.indexOf(s);
    return `<button class="key" ${target === -1?'disabled':`data-jump="${active*100+target+1}"`}>
      <span class="dot ${s}"></span>${label(s)} <strong>${n}</strong></button>`;
  }).join("");
  if ($("asset").dataset.site !== String(active)) {
    $("asset").dataset.site = active;
    $("asset-name").textContent = rack?"Rack":"Robot";
    $("asset-icon").innerHTML = icon(rack?"rack":"robot");
    $("asset").setAttribute("aria-label", rack?"Select rack":"Select robot");
    $("asset").innerHTML = group.map((_,i)=>{
      const n = active*100+i+1;
      return `<option value="${n}">${id(n)}</option>`;
    }).join("");
  }
  $("asset").value = asset;
}

function chart(target, key, name, symbol, unit, decimals, lo, hi, rule) {
  $(target+"-name").innerHTML = icon(symbol)+name;
  $(target+"-unit").textContent = unit;
  $(target+"-value").textContent = data.history.at(-1)[key].toFixed(decimals);
  const svg = $(target+"-chart");
  svg.setAttribute("aria-label",name+" over the last 120 seconds");
  const x = t => 26 + (t-data.tick+120)*2.735;
  const y = value => 68 - 60*(value-lo)/(hi-lo);
  const grid = [lo,(lo+hi)/2,hi].map(v=>`<path stroke="#dfe6ef" stroke-dasharray="3 3" d="M26 ${y(v)}H354"/><text y="${y(v)+3.5}" x="0">${v}</text>`).join("");
  const ticks = [120,90,60,30,0].map(t=>`<text x="${x(data.tick-t)}" y="87" text-anchor="${t===0?'end':'middle'}">${t===0?'Now':'−'+t+'s'}</text>`).join("");
  const path = data.history.map((r,i)=>(i?"L":"M")+x(r.tick).toFixed(2)+" "+y(r[key]).toFixed(2)).join("");
  const last = data.history.at(-1), grad = key+"-fill";
  const line = rule ? ["warning","critical"].filter(k=>rule[k]<=hi).map(k=>
    `<path d="M26 ${y(rule[k])}H354" stroke="${k==="warning"?"#e49b34":"#d14c43"}" stroke-dasharray="5 4"><title>${label(k)} threshold · ${rule[k]} ${unit}</title></path>`).join(""):"";
  svg.innerHTML = `<defs><linearGradient id="${grad}" x2="0" y2="1">
      <stop stop-color="var(--series)" stop-opacity=".23"/><stop offset="1" stop-color="var(--series)" stop-opacity=".025"/>
    </linearGradient></defs>
    ${grid}${ticks}${line}
    <path fill="url(#${grad})" d="${path}V68H${x(data.history[0].tick)}Z"/>
    <path d="${path}" fill="none" stroke="var(--series)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
    <circle cx="${x(last.tick)}" cy="${y(last[key])}" r="3.6" fill="var(--series)" stroke="white" stroke-width="1.3"/>`;
}

function inspect() {
  const row = data.history.at(-1);
  const status = data.status[asset-1];
  const start = data.faults[asset];
  const rack = isRack(asset);
  const local = (asset - 1)%100;
  const line = Math.floor(local/10), slot = pad(local%10+1);
  $("line").textContent = rack ? `Row ${String.fromCharCode(65+line)} · Bay ${slot}` : `Line ${pad(line+1)} · Cell ${slot}`;
  $("status").className = "badge " + status;
  $("status").textContent = status;
  const recovery = data.recoveries[asset];
  $("incident").hidden = !start && !recovery;
  if (recovery) $("incident").textContent = recovery + " · Returning to service";
  if (start) {
    const warning = data.warningTick;
    const age = data.tick-start;
    const summary = warning ? `Warning at +${warning-start}s` : (rack?"Monitoring inlet temperature":"Monitoring vibration");
    const repair = data.autoRepairs[asset];
    const cause = label(data.causes[asset].replaceAll("_"," "));
    const detail = status === "stopped"
      ? (warning && data.stopTick > warning ? `${cause} · Warning ${data.stopTick - warning}s before shutdown.` : cause+" · Equipment stopped.")
      : `${cause} · +${age}s · ${summary}`;
    $("incident").textContent = repair ? detail+" · Repair starts in "+(repair-data.tick)+"s" : detail;
  }
  const outage = data.outageUntil?.[asset];
  if (outage) {
    const existing = data.causes[asset]==="power_loss" ? "" : " · "+$("incident").textContent;
    $("incident").textContent = "Site power out · Supply returns in "+(outage-data.tick)+"s"+existing;
  }
  const siteRepair = data.causes[asset]==="power_loss" && !!start;
  $("fault").disabled = !!recovery || siteRepair;
  $("fault").classList.toggle("repair",!!start);
  $("fault").innerHTML = siteRepair ? icon("bolt")+"Awaiting site power" : recovery ? icon("repair")+recovery : start ? icon("repair")+"Start repair"
                              : icon("bolt")+(rack?"Inject cooling fault":"Inject bearing fault");
  for (const el of document.querySelectorAll(".chart, #readings")) el.hidden = !row;
  $("waiting").hidden = !!row;
  if (!row) return;
  if (rack) {
    chart("first","temperature","Inlet temp","thermometer","°C",1,15,50,data.rule);
    chart("second","cpu_pct","CPU usage","cpu","%",1,0,100);
  } else {
    chart("first","vibration","Vibration","wave","mm/s",2,0,data.history.some(r=>r.vibration>6)?12:6,data.rule);
    chart("second","temperature","Joint temp","thermometer","°C",1,data.history.some(r=>r.temperature<40)?15:40,
          data.history.some(r=>r.temperature>80)?100:80);
  }
  const readings = [
    rack ? ["Fan speed",fmt(row.fan_rpm),"rpm"] : ["Servo speed",fmt(row.rpm),"rpm"],
    ["Power",row.power.toFixed(2),"kW"],
    rack ? ["Exhaust",row.exhaust_c.toFixed(1),"°C"] : ["Torque",row.torque.toFixed(1),"N·m"]
  ];
  $("readings").innerHTML = readings.map(([name,value,unit])=>
    `<div>${name}<strong>${value}</strong><span>${unit}</span></div>`).join("");
}

function updateEvents(target,rows) {
  const revision = String(rows[0]?.id || data.randomFaults);
  if ($(target).dataset.revision === revision) return;
  $(target).dataset.revision = revision;
  $(target).innerHTML = eventTable(rows);
}

function eventTable(rows) {
  if (!rows.length) return `<div class="empty">${icon("check")}${data.randomFaults?"Random faults are enabled. Incidents will appear here.":"No events yet. Turn on random faults or inject one manually."}</div>`;
  return `<div class="scroll"><table><thead><tr><th>Sim time</th><th>Site</th><th>Asset</th><th>Event</th><th>Detail</th></tr></thead>
    <tbody>${rows.map(r=>`<tr><td>${clock(r.tick)}</td><td>${data.sites[siteOf(r.asset)].city}</td>
      <td><button class="link" data-jump="${r.asset}">${code(r.asset)}</button></td>
      <td><span class="badge ${r.kind}">${r.kind}</span></td><td>${escape(r.message)}</td></tr>`).join("")}</tbody></table></div>`;
}

function pipeline() {
  const t = data.totals;
  const a = data.archive;
  $("window").textContent = "Run " + a.runId.slice(0,8) + " · Local storage · data/history";
  $("archived").textContent = fmt(a.rows);
  $("queued").textContent = fmt(a.pending);
  $("volume").textContent = a.bytes >= 1e9 ? (a.bytes/1e9).toFixed(2)+" GB" : (a.bytes/1e6).toFixed(2)+" MB";
  $("saved").textContent = data.archiveError ? "Archive delayed · Data retained locally" :
    data.archiving ? "Writing and verifying Parquet…" :
    `Saved to SQLite on arrival · Parquet every ${a.interval/60} simulated minutes`;
  $("coverage").textContent = a.through ? "Archived ticks "+fmt(a.first)+" – "+fmt(a.through) : "First archive pending";
  $("flush").textContent = data.archiving?"Archiving…":data.archiveError?"Retry archive":"Archive now";
  $("flush").disabled = data.archiving || (!a.backlog && !data.archiveError);
  $("unattended").disabled = false;
  $("unattended").setAttribute("aria-checked",String(data.unattended));
  $("delivery-window").textContent = `${fmt(t.batches)} batches · ${clock(t.first)} – ${clock(data.tick)} of simulated time`;
  const metrics = [
    ["Received", t.onTime+t.late+t.duplicates+t.invalid, "Raw packets, including retries"],
    ["Accepted", t.onTime+t.late, `${fmt(t.late)} late arrivals saved to history`],
    ["Duplicates", t.duplicates, "Ignored by asset and timestamp"],
    ["Quarantined", t.invalid, "Failed schema or range checks"]
  ];
  $("totals").innerHTML = metrics.map(([k,v,h])=>`<div class="total"><b>${k}</b><strong>${fmt(v)}</strong><p>${h}</p></div>`).join("");
  $("issues").innerHTML = data.issues.map(r=>{
    const packet = JSON.parse(r.payload);
    return `<tr><td>${clock(r.received)}</td><td>${packet?.asset >= 1 && packet.asset <= data.status.length ? code(packet.asset) : "—"}</td>
      <td><span class="badge ${r.reason}">${r.reason}</span></td><td>${escape(r.detail)}</td><td><code>${escape(r.payload)}</code></td></tr>`;
  }).join("");
}

function checkState(body) {
  if (body?.uiVersion!==UI_VERSION || !Array.isArray(body.sites) || body.perSite!==100 ||
      !Array.isArray(body.status) || body.status.length!==body.sites.length*body.perSite ||
      !body.sites[siteOf(asset)] || body.asset!==asset || !body.faults || !body.autoRepairs || !body.recoveries || !body.causes ||
      !Array.isArray(body.events) || (view==="floor" && !Array.isArray(body.history)) ||
      (view==="pipeline" && (!body.archive || !body.totals || !Array.isArray(body.issues)))) {
    throw Error(RELOAD);
  }
}

function render() {
  automation();
  const message = data.storageError || (data.archiveError && "Parquet write failed. Data is still in SQLite. "+data.archiveError);
  $("storage-alert").hidden = !message;
  $("storage-alert").textContent = message || "";
  $("clock").textContent = clock(data.tick);
  $("live").textContent = data.paused?"Paused":data.unattended?"Unattended":"Live";
  $("live").classList.toggle("paused",data.paused);
  $("pause").innerHTML = icon(data.paused?"play":"pause");
  $("pause").setAttribute("aria-label",data.paused?"Resume simulation":"Pause simulation");
  $("speed").value = data.speed;
  if (view==="floor") {
    sites(siteOf(asset));
    drawFloor(data,siteOf(asset));
    inspect();
    updateEvents("recent-list", data.events.slice(0,3));
  } else if (view==="pipeline") pipeline();
  else updateEvents("event-list", data.events);
}

function showError(error) {
  $("error").textContent = error.message || "Unable to reach the simulator.";
  $("error").hidden = false;
  $("live").textContent = "Offline";
  $("live").classList.add("paused");
}

async function refresh() {
  if (busy) return;
  const current = ++revision;
  try {
    const response = await fetch(`/api/state?asset=${asset}&view=${view}&ui=${UI_VERSION}`);
    const body = await response.json();
    if (current !== revision) return;
    if (!response.ok) throw Error(body.error);
    checkState(body);
    data = body;
    $("error").hidden = true;
    render();
  } catch (error) {
    if (current === revision) showError(error);
  }
}
async function command(action,value) {
  if (busy || !data) return;
  busy = true;
  revision++;
  try {
    const response = await fetch("/api/control",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({asset,action,value,ui:UI_VERSION})});
    if (!response.ok) throw Error((await response.json()).error);
  } catch (error) {
    showError(error);
  } finally {
    busy = false;
  }
  await refresh();
}
function changeView(next) {
  view = next;
  for (const b of document.querySelectorAll("[data-view]")) {
    b.classList.toggle("selected", b.dataset.view===view);
    $(b.dataset.view).hidden = b.dataset.view!==view;
  }
  refresh();
}
function selectAsset(n) {
  asset = n;
  changeView("floor");
}
$("sites").onclick = e=>{
  const b = e.target.closest("[data-site]");
  if (!b) return;
  const offset = +b.dataset.site*100;
  const group = data.status.slice(offset,offset+100);
  const top = statuses.findLast(s=>s!=="healthy" && group.includes(s));
  const target = group.indexOf(top);
  const affected = Object.keys(data.faults).find(n=>siteOf(n)===offset/100);
  selectAsset(target>=0 ? offset+target+1 : affected ? +affected : offset+(asset-1)%100+1);
};
document.addEventListener("click",e=>{
  const b = e.target.closest("[data-jump]");
  if (!b) return;
  selectAsset(+b.dataset.jump);
  window.scrollTo({top:0,behavior:"smooth"});
});
document.querySelectorAll("[data-view]").forEach(b=>b.onclick=()=>changeView(b.dataset.view));
$("view-all").onclick = () => changeView("events");
$("asset").onchange = e=>selectAsset(+e.target.value);
$("pause").onclick = ()=>command(data?.paused?"play":"pause");
$("speed").onchange = e=>command("speed",+e.target.value);
$("random").onclick = ()=>command("random", !data.randomFaults);
$("fault").onclick = ()=>command(data?.faults?.[asset]?"repair":"inject");
$("flush").onclick = ()=>command("archive");
$("unattended").onclick = ()=>command("unattended",!data.unattended);
$("replay").onclick = ()=>command("replay");
refresh();
setInterval(async()=>{
  if (document.hidden || pending) return;
  pending = true;
  await refresh();
  pending = false;
},500);
document.addEventListener("visibilitychange",()=>{ if(!document.hidden) refresh(); });
