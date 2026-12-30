// Oblique floor coordinates shared by the artwork, hit targets and camera.
const point = (u, v) => [520 + 40 * (u - v), 84 + 19.5 * (u + v)];
const at = (u, v) => `translate(${point(u, v).join(" ")})`;
const axis = i => 1.05 + i * .99 + (i >= 5 ? 1 : 0);
const rows = [1.12, 1.86, 3.4, 4.14, 5.64, 6.38, 7.86, 8.6, 10.16, 10.90];
const center = (i,rack) => rack
  ? point(.78 + i%10*.97 + (i%10>=5?1.7:0), rows[Math.floor(i/10)])
  : point(axis(i % 10), axis(Math.floor(i / 10)));
const repeat = (n, draw) => Array.from({length:n}, (_, i) => draw(i)).join("");
const poly = (corners, fill, extra = "") =>
  `<polygon points="${corners.map(([u,v])=>point(u,v).join(",")).join(" ")}" fill="${fill}" ${extra}/>`;
const rect = (x,y,w,h,fill,extra) => poly([[x,y],[x+w,y],[x+w,y+h],[x,y+h]],fill,extra);
const use = (id,x,y) => `<use href="#${id}" transform="${at(x,y)}"/>`;

// Static geometry is instanced with <use>. Changing health only updates classes.
const parts = `
<defs>
  <linearGradient id="slab" x1="0" x2=".7" y2="1"><stop stop-color="#bacbda"/><stop offset="1" stop-color="#edf2f6"/></linearGradient>
  <linearGradient id="wall" x2="0" y2="1"><stop stop-color="#adc0d3"/><stop offset=".14" stop-color="#e0e9f1"/><stop offset="1" stop-color="#bfcfdf"/></linearGradient>
  <linearGradient id="windows" x2="0" y2="1"><stop stop-color="#6491b6"/><stop offset="1" stop-color="#c4e4f5"/></linearGradient>
  <pattern id="caution" width="12" height="8" patternUnits="userSpaceOnUse" patternTransform="skewX(-30)">
    <rect width="12" height="8" fill="#ffbf3d"/><rect width="5" height="8" fill="#33445c"/>
  </pattern>
  <g id="bay">
    <path d="M0 0V-65H80V0" fill="url(#wall)"/>
    ${repeat(10,i=>`<path d="M${i*8} 0v-64" stroke="#738da8" opacity=".26"/>`)}
    <path d="M0-50h80v25H0z" fill="#7894ae"/>
    <rect x="4" y="-48" width="72" height="21" fill="url(#windows)" stroke="#eef6fd" stroke-width="2"/>
    <path d="M4-38h72M22-48v21m18-21v21m18-21v21" stroke="#f2f8ff" stroke-width="1.4"/>
    <path d="M0-18H80M0-4H80" stroke="#7189a3" stroke-width="3"/>
    <path d="M0-19H80" stroke="#d9e5f0" stroke-width="1.6"/>
    <path d="M0 0v-66h5V0" fill="#6c85a1"/><path d="M5 0v-66" stroke="#ecf5ff" stroke-width="2.5"/>
    <path d="M0-60h80" stroke="#8ba2b9" stroke-width="4"/>
  </g>
  <g id="wall-half">
    <g transform="matrix(1 .4875 0 1 0 0)">${repeat(6,i=>`<use href="#bay" x="${i*80}"/>`)}
      <rect x="476" y="-66" width="6" height="67" fill="#6d859f"/>
      <rect x="477" y="-66" width="2.5" height="67" fill="#d5e1ef"/>
      <path d="M0-65H482" stroke="#57708d" stroke-width="6"/>
      <path d="M0-68H482l-7-6H-6Z" fill="#9eb3c8"/>
      <path d="M0-68H482" stroke="#deedf7" stroke-width="1.7"/>
    </g>
  </g>
  <linearGradient id="paint" x2=".25" y2="1">
    <stop stop-color="#ffe69b"/><stop offset=".22" stop-color="#ffc344"/>
    <stop offset=".7" stop-color="#f79913"/><stop offset="1" stop-color="#c4550e"/>
  </linearGradient>
  <g id="pivot">
    <circle r="5.6" fill="#673b1a"/>
    <circle cx="-.5" cy="-.6" r="5" fill="#ffc148"/>
    <circle r="3.6" fill="#304259"/>
    <circle cx="-.5" cy="-.4" r="2" fill="#94a9bf"/>
    <circle r="1" fill="#29394e"/>
  </g>
  <g id="arm">
    <path d="M-29 1L-6-13 30 1 8 15Z" fill="#47637c" opacity=".32"/>
    <path d="M-25-4l36 14 15-8v4L10 14-25 0Z" fill="#6f87a2"/>
    <path d="M-25-4l18-9L26 2 10 10Z" fill="#e3ebf3" stroke="#92a6ba"/>
    <path d="M-8-7l13-6 20 9L12 3Z" fill="#52657a" stroke="#eef6fa"/>
    <path d="M-3-7L12 0M1-9l15 7M5-11l15 7" stroke="#a2b4c4" stroke-width="2"/>
    <ellipse cx="-9" cy="-3" rx="11" ry="5.8" fill="#34475f"/>
    <path d="M-19-3v-6h20v6q-10 7-20 0" fill="url(#paint)" stroke="#9e500d" stroke-width=".8"/>
    <ellipse cx="-9" cy="-9" rx="10" ry="4" fill="#ffe09a" stroke="#c88218"/>
    <path d="M-14-8l1-10 10-2 1 12Z" fill="#39465b"/>
    <path d="M-13-11l-8-19 7-6 11 17-2 6Z" fill="url(#paint)" stroke="#aa5517" stroke-width="1.6"/>
    <path d="M-11-18l-6-12" stroke="#ffdb69" stroke-width="2"/>
    <path d="M-13-8C-25-12-24-20-21-30" stroke="#2d4057" fill="none" stroke-width="2"/>
    <use href="#pivot" x="-8" y="-15"/>
  </g>
  <g id="forearm">
    <path d="M-17-33q14-9 25 4" fill="none" stroke="#364457" stroke-width="2.2"/>
    <path d="M-17-37L3-33l7 5-1 5-25-5Z" fill="url(#paint)" stroke="#964711" stroke-width="1.3"/>
    <path d="M-14-36l17 4" stroke="#ffdf81" stroke-width="2"/>
    <path d="M-4-31l6 1" stroke="#7f501c" stroke-width="1.6"/>
    <use href="#pivot" x="-17" y="-32"/>
    <path d="M6-27l8 7-3 6-6-1-2-10Z" fill="#f49c18" stroke="#8a4713" stroke-width="1.3"/>
    <path d="M8-16l3 4m-3 5-2-4 8-4 3 4" fill="none" stroke="#243549" stroke-width="2.5"/>
    <circle cx="6" cy="-25" r="4.4" fill="#354963" stroke="#ffc35c" stroke-width="1.8"/>
    <circle cx="6" cy="-25" r="1.7" fill="#91acbe"/>
  </g>
  <g id="rack">
    <path d="M-23 2L-3-9 27 3 2 15Z" fill="#2d4f73" opacity=".38"/>
    <path d="M-22 0v-39L1-28v40Z" fill="#20344d" stroke="#0e213a" stroke-width="1.1"/>
    <path d="M1 12v-40l21-11V1Z" fill="#415b76" stroke="#1b334e" stroke-width="1.1"/>
    <path d="M-22-39L0-50 22-39 1-28Z" fill="#627d99" stroke="#a7c0d5" stroke-width="1.2"/>
    <g transform="matrix(1 .49 0 1 -20 -37)">
      <rect width="19" height="36" fill="#0c192d"/>
      ${repeat(6,i=>`<path d="M1 ${i*5.6+2}H18" stroke="#456381" stroke-width="2.4"/>
        <path d="M2 ${i*5.6+2}h9" stroke="#172d47" stroke-width="1.4"/>
        <path d="M14 ${i*5.6+2}h2.5" stroke="#67eaff" stroke-width="1.7"/>`)}
    </g>
    <g transform="matrix(1 -.5 0 1 3 -27)">
      <rect width="17" height="36" fill="#2a4059"/>
      ${repeat(5,i=>`<path d="M${i*3+2} 1v34" stroke="#1c314d" stroke-width="1.45"/>`)}
      <path d="M1 2h14" stroke="#6385a2" stroke-width="2"/>
    </g>
    <path d="M-13-40l10-5 13 6-10 5Z" fill="#3b5670"/>
    <path d="M-9-40l10 5m-6-7 10 5" stroke="#91afca" stroke-width="1.4"/>
  </g>
  <g id="cooler">
    <rect x="0" y="-67" width="80" height="67" fill="#92aac2" stroke="#5c7692"/>
    <rect x="4" y="-62" width="71" height="56" rx="2" fill="#d6e5ef"/>
    <rect x="7" y="-59" width="65" height="33" fill="#314c68"/>
    ${[24,55].map(x=>`<g transform="translate(${x},-42)">
      <circle r="14" fill="#162b43" stroke="#88a3be" stroke-width="1.8"/>
      ${repeat(7,i=>`<path transform="rotate(${i*360/7})" d="M0 0Q-9-14 1-12L5-9Z" fill="#6684a4"/>`)}
      <circle r="3" fill="#cddfe9"/></g>`).join("")}
    ${repeat(4,i=>`<path d="M8 ${-20+i*3}h64" stroke="#657e9b" stroke-width="1.6"/>`)}
    <path d="M2-2H77" stroke="#34deed" stroke-width="2"/>
  </g>
  <g id="cooling-wall" transform="matrix(1 .4875 0 1 0 0)">
    ${repeat(6,i=>`<use href="#cooler" x="${i*80}"/>`)}
    <path d="M0-67h480v-5H-8Z" fill="#4f6b88"/>
    <path d="M0-65h480" stroke="#bceafb" stroke-width="2"/>
  </g>
  <g id="rail">
    <path d="M0 0v-13m39 32v-13M0-8l39 19" stroke="#756128" stroke-width="2"/>
    <path d="M0-13L39 6M0-9l39 19" stroke="#ffc332" stroke-width="2.5"/>
    <path d="M0-14L39 5" stroke="#ffea87"/>
  </g>
  <g id="crate">
    <path d="M-13 1v-16l13-6 13 6V1L0 7Z" fill="#c1894c"/>
    <path d="M0 7V-9l13-6V1Z" fill="#ae6f36"/>
    <path d="M-13-15L0-21l13 6L0-9Z" fill="#ffdf9e"/>
    <path d="M-6 4v-16l13-6m0 22v-16l-13-6" stroke="#ffe6b5" stroke-width="2" fill="none"/>
  </g>
  <g id="lift">
    <path d="M-29 4L7 21 31 9-2-7Z" opacity=".23" fill="#354963"/>
    <path d="M-24 3v-13L-2-21l24 12V4L0 15Z" fill="#ec9c18"/>
    <path d="M-24-10L-2-21l24 12L0 2Z" fill="#ffda58"/>
    <path d="M0 15V2L22-9V4Z" fill="#d07513"/>
    <g fill="#2b3c50" stroke="#182c44"><ellipse cx="-15" cy="7" rx="5" ry="6"/><ellipse cx="-1" cy="13" rx="5" ry="6"/></g>
    <path d="M-9 4v-26l17-8v27L2-1" stroke="#394a5c" stroke-width="3" fill="#4b687e"/>
    <path d="M-9-23L9-31l12 6-17 9Z" fill="#f6b41e" stroke="#9c6d21"/>
    <path d="M4-16V5M21-25v25M9 8v-32M23 2v-33M9 8l17 9M23 2l17 9" stroke="#34455a" stroke-width="3"/>
  </g>
</defs>`;

function serverHall(site) {
  const stripes = [0.34, 2.63, 4.9, 7.1, 9.37, 11.66];
  return `
    ${rect(0,0,12,12,"#c8d9e7")}
    ${repeat(25,i=>rect(i*.5,0,.012,12,"#93acbf")+rect(0,i*.5,12,.012,"#93acbf"))}
    ${stripes.map(y=>rect(.05,y-.24,11.9,.48,"#8cc2dc")+
      rect(.05,y-.24,11.9,.05,"#e1f7ff")+rect(.05,y+.19,11.9,.05,"#e1f7ff")+
      repeat(24,i=>rect(.13+i*.49,y-.12,.31,.24,"#699dbd"))).join("")}
    ${rect(5.51,0,.98,12,"#9ebad1")}
    ${[5.53,6.4].map(x=>rect(x,0,.055,12,"#f3fcff")).join("")}
    ${repeat(11,i=>poly([[5.78,i+.6],[6,i+.4],[6.22,i+.6],[6,i+.52]],"#f6fbff"))}
    <g transform="translate(520 84)">
      <use href="#cooling-wall"/><use href="#cooling-wall" transform="scale(-1 1)"/>
      <g transform="matrix(1 .4875 0 1 160 78)">
        <rect y="-65" width="80" height="60" fill="#254663"/>
        <text x="40" y="-41" text-anchor="middle" fill="#83eaff" font-size="14" font-weight="700">HALL</text>
        <text x="40" y="-15" text-anchor="middle" fill="white" font-size="28" font-weight="700">0${site+1}</text>
      </g>
      <g transform="matrix(1 -.4875 0 1 -319 155.5)">
        <rect width="78" height="63" y="-65" fill="#456781"/>
        <rect width="64" height="57" y="-59" x="7" fill="#b2c9d9"/>
        <path d="M39-59V-2" stroke="#385169" stroke-width="2"/>
        <path d="M14-46H34M44-46H64" stroke="#355374" stroke-width="13"/>
        <path d="M28-64H50" stroke="#4cffd2" stroke-width="4"/>
      </g>
    </g>`;
}

function assemblyFloor(site) {
  const rail = repeat(12,i=>i===5||i===6?"":use("rail",i,12));
  const aisle = (y) => rect(0,y,12,1.06,"#9cadc0") +
    [0,1.06].map(k=>rect(0,y+k,12,.055,"#ffcf55")).join("") +
    repeat(20,i=>rect(.12+i*.6,y+.52,.3,.045,"#f9fafc"));
  const conveyor = x => rect(x-.25,.25,.5,11.5,"#3e5267") +
    repeat(88,i=>rect(x-.215,.3+i*.13,.43,.06,"#91a8bb")) +
    repeat(6,i=>rect(x-.18,1+i*1.75,.36,.44,"#f1f6fb",'stroke="#53687f" stroke-width="2"'));
  return `
    ${rect(0,0,12,12,"url(#slab)",'stroke="#8fa4bb" stroke-width="2"')}
    ${repeat(13,i=>rect(i,0,.016,12,"#acbed0")+rect(0,i,12,.016,"#acbed0"))}
    ${aisle(5.47)}${conveyor(6)}
    ${[.47,6.43].flatMap(u=>[.47,6.43].map(v=>rect(u,v,5.1,5.1,"#d4dfea",'stroke="#fff" stroke-width="2"'))).join("")}
    <g transform="translate(520 84)">
      <use href="#wall-half"/><use href="#wall-half" transform="scale(-1 1)"/>
      <g transform="matrix(1 -.4875 0 1 -279 136)">
        <rect width="78" height="55" y="-55" fill="#455d75"/>
        <rect width="70" height="48" y="-48" x="4" fill="#778ca2"/>
        ${repeat(8,i=>`<path d="M4 ${-i*6}h70" stroke="#516980" stroke-width="2"/>`)}
        <rect y="-6" width="78" height="6" fill="url(#caution)"/>
      </g>
      <g transform="matrix(1 .4875 0 1 206 100)">
        <rect y="-56" width="75" height="40" rx="1" fill="${site===0?"#49749e":"#626eab"}"/>
        <text x="37" y="-24" font-size="32" font-weight="800" fill="white" text-anchor="middle">0${site+1}</text>
      </g>
    </g>
    ${use("crate",.58,5.99)}${use("crate",.96,6.01)}${use("crate",.6,6.02)}
    <g id="forklift"><use href="#lift"/></g>
    ${use("crate",10.14,6)}${use("crate",10.56,6)}
    ${rail}<g transform="translate(1040 0) scale(-1 1)">${rail}</g>`;
}

export function building(site, rack) {
  return `${parts}
    <path d="M34 324L520 571 1006 324 520 100Z" fill="#d0dce8" opacity=".55"/>
    <path d="M39 318L520 552 1001 318v12L520 565 39 330Z" fill="#96abc2"/>
    <path d="M520 552L1001 318v12L520 565Z" fill="#6e86a0"/>
    ${rack ? serverHall(site) : assemblyFloor(site)}
    <g id="machines"></g>
    <g id="tag" pointer-events="none">
      <path d="M-53-69Q-53-76-46-76H46Q53-76 53-69V-49Q53-42 46-42H7L0-34-7-42H-46Q-53-42-53-49Z" fill="#184fd7" stroke="#fff" stroke-width="2"/>
      <text y="-53" text-anchor="middle" fill="white" font-size="18" font-weight="650"></text>
    </g>`;
}

export function machines(site, rack) {
  const order = Array.from({length:100}, (_, i)=>i).sort((a,b)=>center(a,rack)[1]-center(b,rack)[1]);
  return order.map(i=>{
    const n = site*100+i+1;
    const facing = Math.floor(i/10)%2===0 ? 1 : -1;
    const equipment = rack ? '<use href="#rack"/>' :
      `<g transform="scale(${facing*.82} .82)">
        <use href="#arm"/><use class="forearm" href="#forearm"/>
      </g>`;
    return `<g data-asset="${n}" role="button" transform="translate(${center(i,rack).join(" ")})">
      <title></title>
      <path class="tile" d="${rack ? 'M-25-39L0-52 25-39 25 2 0 15-25 2Z':'M-39 0L0-19 39 0 0 19Z'}"/>
      ${equipment}
      <circle cx="${rack ? 0 : -7*facing}" cy="${rack ? -39 : -12}" class="beacon" r="5.3"/>
    </g>`;
  }).join("");
}

export function floorPlan(svg, select) {
  const widths = [1040, 710, 485, 318];
  let rack = false, lastFrame = -1, siteIndex = -1, selected = -1, level = 0, x = 520, y = 287.5, drag;
  const button = id => document.getElementById(id);
  function camera() {
    const w = widths[level], h = w * 575 / 1040;
    x = Math.max(w/2, Math.min(1040 - w/2, x));
    y = Math.max(h/2, Math.min(575 - h/2, y));
    svg.setAttribute("viewBox", [x-w/2, y-h/2, w, h].join(" "));
    svg.classList.toggle("zoomed", level > 0);
    button("zoom-out").disabled = !level;
    button("zoom-in").disabled = level === widths.length-1;
  }
  function focus() {
    [x,y] = center(selected,rack);
    y -= 15;
    camera();
  }
  button("zoom-in").onclick = () => { level++; focus(); };
  button("zoom-out").onclick = () => { level--; camera(); };
  button("fit").onclick = () => { level=0; camera(); };
  svg.addEventListener("pointerdown", e=>{
    if (!level) return;
    drag = {x, y, px:e.clientX, py:e.clientY, moved:false};
  });
  svg.addEventListener("pointermove", e=>{
    if (!drag || !e.buttons) return;
    const dx = e.clientX-drag.px, dy = e.clientY-drag.py;
    if (Math.hypot(dx,dy) < 4) return;
    svg.setPointerCapture(e.pointerId);
    drag.moved = true;
    svg.classList.add("drag");
    const ratio = widths[level] / svg.getBoundingClientRect().width;
    x = drag.x - dx * ratio;
    y = drag.y - dy * ratio;
    camera();
  });
  svg.onpointerup = svg.onpointercancel = () => svg.classList.remove("drag");
  svg.addEventListener("click", e=>{
    const tile = e.target.closest(".station");
    if (tile && !drag?.moved) select(Number(tile.dataset.asset));
    drag = null;
  });
  svg.addEventListener("keydown", e=>{
    const offsets = {ArrowLeft:-1, ArrowRight:1, ArrowUp:-10, ArrowDown:10};
    if (!(e.key in offsets)) return;
    e.preventDefault();
    const next = selected + offsets[e.key];
    if (next >= 0 && next < 100) {
      select(siteIndex*100+next+1);
      svg.querySelector(`[data-asset="${siteIndex*100+next+1}"]`).focus();
    }
  });

  function draw(site, type) {
    rack = type === "rack";
    lastFrame = -1;
    siteIndex = site;
    level = 0;
    selected = -1;
    svg.innerHTML = building(siteIndex,rack);
    svg.querySelector("#machines").innerHTML = machines(siteIndex,rack);
  }
  return (data, site) => {
    if (siteIndex !== site) draw(site, data.sites[site].equipment);
    const next = data.asset - site*100 - 1;
    if (selected !== next) {
      selected = next;
      const tag = svg.querySelector("#tag");
      const [tx,ty] = center(next,rack);
      tag.setAttribute("transform",`translate(${tx} ${ty-(rack?21:10)})`);
      tag.querySelector("text").textContent = (rack?"RACK-":"BOT-") + String(data.asset).padStart(3,"0");
      focus();
    }
    const tagColor = {recovering:"#3273c4",unknown:"#66748a",healthy:"#184fd7",warning:"#ad6100",critical:"#ca3f38",stopped:"#4e5f75"};
    svg.querySelector("#tag path").setAttribute("fill",tagColor[data.status[data.asset-1]]);
    const now = matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : data.tick;
    if (!rack && lastFrame !== now) {
      const position = 3.5 + 1.8 * Math.sin(now / 11 + siteIndex);
      svg.querySelector("#forklift").setAttribute("transform", at(position,6));
    }
    for (const g of svg.querySelectorAll("[data-asset]")) {
      const m = Number(g.dataset.asset), s = data.status[m-1], chosen = data.asset === m;
      if (!rack && lastFrame !== now) {
        const angle = s==="stopped" ? 6 : -9 + 15 * Math.sin(now / 2.5 + m*2.39996);
        g.querySelector(".forearm").setAttribute("transform",`rotate(${angle} -17 -32)`);
      }
      const name = `station ${s}${chosen?" chosen":""}`;
      if (g.getAttribute("class") === name) continue;
      g.setAttribute("class", name);
      g.setAttribute("tabindex", chosen?0:-1);
      g.setAttribute("aria-pressed", chosen);
      const label = (rack?"Rack ":"Robot ")+m;
      g.setAttribute("aria-label", `${label}, ${s}`);
      g.querySelector("title").textContent = `${label} · ${s}`;
      g.querySelector(".beacon").setAttribute("r", s==="healthy"?5.3:8.8);
    }
    lastFrame = now;
  };
}
