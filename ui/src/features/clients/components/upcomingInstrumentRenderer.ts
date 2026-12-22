import { GRAIN_COUNT, SETTLED_FRAME_BASE64 } from "./sandInversion";

type Point = [x: number, y: number];
type Vector = [x: number, y: number, z: number];
type CordPoint = { p: Vector; old: Vector };
type GlassAppearance = { outline: string; reflection: string; outlineWidth: number };
export type SandState = ReturnType<typeof sandState>;
export type InstrumentState = SandState & {
  udukkai: boolean; morph: number; contacts: [number, number];
  firstContacts: [number | null, number | null]; impact: number;
};
type InstrumentOptions = { reducedMotion?: boolean; onFrame?: (state: InstrumentState) => void };
export type UpcomingInstrumentRenderer = ReturnType<typeof createUpcomingInstrument>;

// Isolated renderer. No feed, client, app-session, storage or network access.
export const DURATION = 63;
const HOVER_EASE_SECONDS = .63;
const DRUM_RAMP_SECONDS = 4;
const DRUM_BRAKE_SECONDS = 3;
const DRUM_DURATION = DRUM_RAMP_SECONDS + DRUM_BRAKE_SECONDS;
const DRUM_RETURN_SECONDS = .20;
const PI = Math.PI, TAU = PI * 2;
const H = 65, R = 37.5, NECK = 1.35, GRAVITY = 620, V0 = 18;
const clamp = (x: number, a = 0, b = 1) => Math.max(a, Math.min(b, x));
const smooth = (x: number) => { x = clamp(x); return x*x*(3-2*x); };
const smoothIntegral = (x: number) => x*x*x*(1-x/2);
const mix = (a: number,b: number,t: number) => a+(b-a)*t;
const width = (y: number) => NECK+(R-NECK)*(.5-.5*Math.cos(PI*Math.pow(clamp(Math.abs(y)/H),1.13)));
const minY = (x: number) => Math.abs(x)<=NECK ? 0 : H*Math.pow(Math.acos(1-2*clamp((Math.abs(x)-NECK)/(R-NECK)))/PI,1/1.13);
const gauss = (x: number) => Math.exp(-x*x/180);
const dx = .25;
const columns = Array.from({length:300},(_,i)=>{ const x=-R+(i+.5)*dx; return [x,minY(x)]; });
const mass = columns.reduce((s,c)=>s+(H-c[1])*dx,0)*.72;
const rough = (x: number) => .11*Math.sin(x*3.1)+.06*Math.sin(x*5.3+.7);
const hash = (i: number) => { let z=Math.imul(i+12345,0x45d9f3b); z=Math.imul(z^(z>>>16),0x45d9f3b); return ((z^(z>>>16))>>>0)/4294967296; };
const lowerPoly: Point[] = [], vesselPoly: Point[] = [];
for(let y=0;y<=H;y++) lowerPoly.push([-width(y),y]);
for(let y=H;y>=0;y--) lowerPoly.push([width(y),y]);
const upperPoly: Point[] = lowerPoly.map(([x,y])=>[x,-y]);
for(let y=-H;y<=H;y++) vesselPoly.push([-width(y),y]);
for(let y=H;y>=-H;y--) vesselPoly.push([width(y),y]);
let seed: number[] | undefined, arrivalTable: number[] | undefined;

function getSeed(){
  if(seed)return seed;
  const data = Uint8Array.from(atob(SETTLED_FRAME_BASE64), char => char.charCodeAt(0));
  // Derive the starting pile's surface from a settled sample of simulated grains.
  const bins=Array.from({length:76},(_,i)=>{
    const x=i-37.5,ys=[];
    for(let j=0;j<GRAIN_COUNT;j++)if(Math.abs(40-data[j*2]/3.125-x)<2.0)ys.push(-data[j*2+1]/3.8);
    ys.sort((a,b)=>a-b);
    return ys.length?ys[Math.floor(ys.length*.10)]:-52;
  });
  seed=bins.map((_,i)=>{
    let s=0,w=0;for(let k=-3;k<=3;k++){const a=4-Math.abs(k);s+=bins[clamp(i+k,0,75)]*a;w+=a;}
    return clamp(s/w+52,-9,9);
  });
  return seed;
}
function seedAt(x: number){const a=getSeed(),i=clamp(x+37.5,0,75),j=Math.floor(i);return mix(a[j],a[Math.min(75,j+1)],i-j);}

// A mass-conserving cross-sectional bed. Offset is solved, not scaled visually.
export function sandSurface(q: number, upper: boolean, time = 0) {
  q=clamp(q);
  const slope=(.60-.17*smooth((q-.48)/.52))*smooth(q/.028);
  const dip=5.2*smooth(time/.85)*smooth(q/.16),irregularity=1-smooth(time/.80);
  // A rounded impact crown, slight unequal flank deposition, and a stable
  // repose slope. The final settled profile agrees with the flip generator.
  const activePile=Math.sin(PI*q),crown=3+4.8*activePile;
  const profile=(x: number)=>upper?dip*gauss(x)+irregularity*seedAt(x):
    slope*(Math.sqrt(x*x+crown*crown)-crown)*(1+.045*activePile*Math.tanh(x/9));
  const offsets=columns.map(c=>profile(c[0]));
  const area=(h: number)=>columns.reduce((a,c,i)=>a+Math.max(0,(upper?-c[1]:H)-Math.max(upper?-H:c[1],h+offsets[i]))*dx,0);
  let lo=-115,hi=115;
  for(let i=0;i<23;i++){const h=(lo+hi)/2;if(area(h)>q*mass)lo=h;else hi=h;}
  const h=(lo+hi)/2;
  return { h, at:(x: number)=>h+profile(x), area:area(h) };
}
const travel=(y: number)=>(Math.sqrt(V0*V0+2*GRAVITY*Math.max(0,y))-V0)/GRAVITY;
const distance=(t: number)=>V0*t+.5*GRAVITY*t*t;
const fallTime = (portion: number) => travel(clamp(sandSurface(portion, false).h, 0, H));
// The final grains leave the neck just early enough to land at the end of the pour.
const DRAIN_SECONDS = DURATION - fallTime(1);
function arrivals(){
  if(!arrivalTable){
    arrivalTable = Array.from({length:257}, (_, i) => {
      const portion = i / 256;
      return DRAIN_SECONDS * portion + fallTime(portion);
    });
  }
  return arrivalTable;
}
function landed(time: number){
  const table=arrivals();
  if(time<=table[0])return 0;if(time>=table[256])return 1;
  let a=0,b=256;while(b-a>1){const m=(a+b)>>1;if(table[m]<time)a=m;else b=m;}
  return (a+(time-table[a])/(table[b]-table[a]))/256;
}
export function sandState(seconds: number){
  seconds=clamp(seconds,0,DURATION);
  const released=clamp(seconds/DRAIN_SECONDS),lower=landed(seconds);
  return {seconds,upper:1-released,lower,stream:Math.max(0,released-lower),complete:seconds>=DURATION};
}

/** Create one canvas renderer per client-selection visit. Call destroy() on unmount. */
export function createUpcomingInstrument(canvas: HTMLCanvasElement, options: InstrumentOptions = {}) {
  const context = canvas.getContext("2d");
  if (!context) throw new Error("2D canvas is unavailable");
  const ctx = context;
  const reduced=!!options.reducedMotion;
  let disposed=false,raf=0,playing=!reduced,seconds=0,last=performance.now();
  let hovered=false,sandMotion=1,drumStarted=0,drumTimer: ReturnType<typeof setTimeout> | undefined;
  let active=false,morph=0,impact=0,drumRate=1;
  let glassAppearance = { outline: '#d5cdb39a', reflection: '#fff7df83', outlineWidth: .95 };
  const texture=document.createElement('canvas'); texture.width=300;texture.height=520;
  const tc=texture.getContext('2d');
  if (!tc) throw new Error("2D texture canvas is unavailable");
  // Fine, low-contrast stationary sand texture. No floating large dots.
  for(let i=0;i<15000;i++){
    const x=hash(i*5)*300,y=hash(i*5+1)*520,r=.23+hash(i*5+2)*.64;
    tc.fillStyle=i%4===0?'#ffe1a16b':i%3===0?'#5b3a1c53':'#e8b66c55';
    tc.beginPath();tc.ellipse(x,y,r,r*.74,hash(i*5+3)*PI,0,TAU);tc.fill();
  }
  function grad(x: number,y: number,x2: number,y2: number,stops: [number, string][]){const g=ctx.createLinearGradient(x,y,x2,y2);stops.forEach(([a,c])=>g.addColorStop(a,c));return g;}
  function ellipse(x: number,y: number,rx: number,ry: number,fill: string | CanvasGradient){ctx.beginPath();ctx.ellipse(x,y,rx,ry,0,0,TAU);ctx.fillStyle=fill;ctx.fill();}
  function line(p: Point[],c: string,w=1){if(!p.length)return;ctx.beginPath();ctx.moveTo(...p[0]);p.slice(1).forEach(v=>ctx.lineTo(...v));ctx.strokeStyle=c;ctx.lineWidth=w;ctx.lineJoin='round';ctx.lineCap='round';ctx.stroke();}
  function path(p: Point[]){ctx.beginPath();if(p.length){ctx.moveTo(...p[0]);p.slice(1).forEach(v=>ctx.lineTo(...v));ctx.closePath();}}
  function poly(p: Point[],c: string){path(p);ctx.fillStyle=c;ctx.fill();}
  function rect(x: number,y: number,w: number,h: number,r: number,c: string | CanvasGradient){ctx.beginPath();ctx.roundRect(x,y,w,h,r);ctx.fillStyle=c;ctx.fill();}
  function vessel(){path(vesselPoly);}
  function sandMaterial(){
    ctx.fillStyle=grad(-38,0,38,0,[[0,'#845323'],[.14,'#b9823d'],[.42,'#d3a257'],[.54,'#cf9c50'],[.78,'#b47c34'],[1,'#825323']]);
    ctx.fillRect(-40,-66,80,132);ctx.drawImage(texture,-40,-65,80,130);
  }
  function bed(s: ReturnType<typeof sandSurface>,upper: boolean,q: number){
    if(q<.000001)return;
    const p: Point[] = [];for(let x=-39;x<=39;x+=.4)p.push([x,s.at(x)+rough(x)]);
    p.push([39,upper?0:H],[-39,upper?0:H]);
    ctx.save();path(upper?upperPoly:lowerPoly);ctx.clip();path(p);ctx.save();ctx.clip();sandMaterial();ctx.restore();
    // A granular free surface, not a bright geometric outline.
    line(p.slice(0,-2),'#eec78644',.24);ctx.restore();
  }
  function stream(s: SandState,low: ReturnType<typeof sandSurface>){
    if (s.complete) return;
    const {seconds:time}=s,emit=DRAIN_SECONDS,land=clamp(low.at(0),1,H);
    const bottom=Math.min(land,distance(time));
    const start=time<=emit?-4:distance(time-emit);
    if(start>=bottom||bottom<=0)return;
    const radius=(y: number)=> y<0?width(y):Math.max(.48,NECK*Math.pow(V0/Math.sqrt(V0*V0+2*GRAVITY*y),.5));
    // Connected core extending into the neck; taper follows gravity-induced acceleration.
    const p: Point[] = [];
    for(let y=start;y<bottom;y+=.36)p.push([-radius(y),y]);p.push([-radius(bottom),bottom]);
    for(let y=bottom;y>start;y-=.36)p.push([radius(y),y]);p.push([radius(start),start]);
    ctx.save();vessel();ctx.clip();path(p);ctx.clip();
    ctx.fillStyle=grad(-NECK,0,NECK,0,[[0,'#af7937'],[.22,'#c3934c'],[.48,'#d4a359'],[.72,'#cf9d52'],[1,'#af7937']]);
    ctx.fillRect(-3,start,6,bottom-start+.08);
    // Micro-grains remain embedded within the flowing body. No lateral oscillation.
    const rate=190,n=Math.floor(Math.min(emit,time)*rate);
    for(let i=Math.max(0,n-96);i<=n;i++){
      const age=time-(i+hash(i*7)*.6)/rate;if(age<0||age>.48)continue;
      const y=distance(age);if(y<start||y>=bottom)continue;
      const x=(hash(i*7+1)-.5)*radius(y)*1.50;
      ellipse(x,y,.07+hash(i*7+2)*.10,.10+hash(i*7+3)*.10,i%3===0?'#f8da9377':'#85522252');
    }
    ctx.restore();
    // Tiny grains sliding down the impact mound, drawn over a stable bed.
    if(s.lower>.005){
      ctx.save();vessel();ctx.clip();
      const n=Math.floor(time*13);
      for(let i=Math.max(0,n-5);i<=n;i++){
        const age=time-i/13;if(age<0||age>.29)continue;
        const x=(hash(i*11)>.5?1:-1)*(.4+5*age+34*age*age),y=low.at(x)+rough(x)-.13;
        if(y>=H-.25||y<minY(x)+.2)continue;
        ellipse(x,y,.13+hash(i*11+2)*.10,.14,'#ebc27b');
      }
      ctx.restore();
    }
  }
  function hourglass(sec: number,m: number){
    const s=sandState(sec);
    ctx.save();ctx.globalAlpha*=1-m;ctx.rotate(PI/2*m);ctx.scale(1.07,1.07);
    const brass=grad(-44,0,44,0,[[0,'#604322'],[.11,'#98703b'],[.26,'#e9ce98'],[.35,'#d5b27b'],[.46,'#ac8246'],[.68,'#76552e'],[.87,'#d8b77e'],[1,'#604322']]);
    vessel();ctx.fillStyle=grad(-38,0,38,0,[[0,'#dce9e023'],[.20,'#e2e9df08'],[.6,'#e9ddc008'],[1,'#dce9df20']]);ctx.fill();
    const up=sandSurface(s.upper,true,s.seconds),low=sandSurface(s.lower,false);
    // Draw the stream under the upper bed, so the neck joins seamlessly.
    bed(low,false,s.lower);stream(s,low);bed(up,true,s.upper);
    vessel();ctx.fillStyle=grad(-38,0,38,0,[[0,'#dbe4d82e'],[.12,'#eff4e11a'],[.27,'#edf2de03'],[.5,'#f8f0d009'],[.8,'#e2e8d603'],[.93,'#e3e7d722'],[1,'#d8e2d63e']]);ctx.fill();
    ctx.strokeStyle=glassAppearance.outline;ctx.lineWidth=glassAppearance.outlineWidth;ctx.stroke();
    for(const side of [-1,1]){
      const light=(1-side)/2;
      ctx.save();ctx.globalAlpha*=.18+.82*light;
      for(const end of [-1,1]){const p: Point[] = [];for(let y=13;y<=61;y+=1.5)p.push([side*(width(y)-2.2),end*y]);line(p,glassAppearance.reflection,1.15);}
      ctx.restore();
    }
    for(const y of [-1,1]){
      const top=y<0?-74:64;rect(-43,top,86,10,2,brass);rect(-40,y<0?-77:74,80,3,1,'#ac8957');
      line([[-39,top+1],[39,top+1]],'#f2d49b',.8);line([[-39,top+8],[39,top+8]],'#634822',.7);
    }
    ctx.restore();
  }

  // Two-cord constraint solver.
  const L = 45, DR = 31, W = 11, N = 9, seg = 6.5, dt = 1 / 480;
  let t = 0, angle = 0, chains: CordPoint[][] = [], hits: [number, number] = [0, 0], lastHit = [-10, -10], warm = false, acc = 0, first: [number | null, number | null] = [null, null];
  const world = (p: Vector, a: number): Vector => [p[0] * Math.cos(a) + p[2] * Math.sin(a), p[1], -p[0] * Math.sin(a) + p[2] * Math.cos(a)], local = (p: Vector, a: number) => world(p, -a), rad = (x: number) => W + (DR - W) * Math.pow(Math.min(1, Math.abs(x) / L), 1.5);
  function physics(strength = 1) { t += dt; const oldAngle = angle; angle = 1.55 * Math.sin(t * TAU * 4.5) * strength; for (let k = 0; k < 2; k++) {
      const ch = chains[k], sign = k ? 1 : -1, anchor = world([0, 0, sign * (W + 1)], angle), length = seg * (k ? 1.025 : 1);
      ch[0].p = anchor;
      for (let j = 1; j <= N; j++) {
          const o = ch[j], p = o.p, v = p.map((x, i) => (x - o.old[i]) * .998);
          o.old = [...p];
          o.p = [p[0] + v[0], p[1] + v[1] + 650 * dt * dt, p[2] + v[2]];
      }
      for (let it = 0; it < 12; it++) {
          ch[0].p = anchor;
          for (let j = 1; j <= N; j++) {
              const p = ch[j - 1].p, q = ch[j].p, d = q.map((x, i) => x - p[i]), dist = Math.hypot(...d) || 1, err = (dist - length) / dist, w = j === 1 ? 0 : j === N ? .85 : .5;
              for (let i = 0; i < 3; i++) {
                  p[i] += d[i] * err * w;
                  q[i] -= d[i] * err * (1 - w);
              }
          }
          for (let j = 1; j <= N; j++) {
              const o = ch[j], p = local(o.p, angle), r = j === N ? 3.2 : .8, ax = Math.abs(p[0]), rho = Math.hypot(p[1], p[2]), rr = rad(p[0]) + r;
              if (ax > L + r || rho > rr)
                  continue;
              const ex = L + r - ax, er = rr - rho, side = p[0] < 0 ? 0 : 1, sg = side ? 1 : -1;
              if (ex < er) {
                  const prev = local(o.old, oldAngle), speed = sg * (prev[0] - p[0]) / dt;
                  if (j === N && rho < DR + 1 && sg * prev[0] > L - 1 && speed > 30 && t - lastHit[side] > .048) {
                      lastHit[side] = t;
                      if (!warm) {
                          hits[side]++;
                          if (first[side] === null)
                              first[side] = Math.round(t * 1000);
                      }
                  }
                  p[0] = sg * (L + r);
              }
              else {
                  if (rho < .0001)
                      p[2] = sign * rr;
                  else {
                      p[1] *= rr / rho;
                      p[2] *= rr / rho;
                  }
              }
              o.p = world(p, angle);
          }
      }
  } }
  function startDrum() {
    t = 0; angle = 0; hits = [0, 0]; first = [null, null]; acc = 0;
    chains = [-1, 1].map(s => Array.from({ length: N + 1 }, (_, i): CordPoint => {
      const p: Vector = [0, i * seg * (s === 1 ? .82 : .60), s * (W + 1 + i * seg * (s === 1 ? .57 : .80))];
      return { p, old: [...p] };
    }));
    // Settle the cords with the drum stationary before the first visible frame.
    warm = true;
    for (let i = 0; i < 96; i++) physics(0);
    warm = false;
    t = 0;
    lastHit = [-10, -10];
  }
  function project(p: Vector): { xy: Point; z: number; s: number } { const x = .94 * p[0] + .30 * p[2], y = .96 * p[1] + .20 * p[2] - .09 * p[0], z = .91 * p[2] - .30 * p[0] - .20 * p[1], s = 1.4 * 370 / (370 - z); return { xy: [x * s, y * s], z, s }; }
  const steps = [-45, -43, -40, -34, -26, -18, -10, -5, 0, 5, 10, 18, 26, 34, 40, 43, 45], K = 24, rgb = (base: number[], f: number) => 'rgb(' + base.map(c => Math.round(clamp(c * f, 0, 255))).join(',') + ')';
  function drum(m: number) { if (!chains.length)
      return; ctx.save(); ctx.globalAlpha = m; ctx.rotate(-PI / 2 * (1 - m)); const faces: {z: number; draw: () => void}[] = []; function queue(points: Vector[], draw: (points: ReturnType<typeof project>[]) => void) { const p = points.map(project); faces.push({ z: p.reduce((s, v) => s + v.z, 0) / p.length, draw: () => draw(p) }); } const rp = (x: number, i: number, r: number) => world([x, Math.cos(i * TAU / K) * r, Math.sin(i * TAU / K) * r], angle), meshR = (x: number) => Math.abs(x) > 39 ? DR - (45 - Math.abs(x)) * .12 : rad(x); for (let n = 0; n < steps.length - 1; n++) {
      const a = steps[n], b = steps[n + 1];
      for (let j = 0; j < K; j++) {
          const q = [rp(a, j, meshR(a)), rp(b, j, meshR(b)), rp(b, j + 1, meshR(b)), rp(a, j + 1, meshR(a))], normal = world([0, Math.cos((j + .5) * TAU / K), Math.sin((j + .5) * TAU / K)], angle), light = clamp(.72 + .30 * (-normal[1] + normal[2] * .5), .35, 1.18), base = Math.abs((a + b) / 2) > 40 ? [195, 150, 81] : Math.abs((a + b) / 2) < 6 ? [110, 69, 37] : [151, 90, 45];
          queue(q, p => poly(p.map(v => v.xy), rgb(base, light * (1 + .045 * Math.sin(n * 2.1 + j * .8)))));
      }
  } for (const s of [-1, 1]) {
      const side = s > 0 ? 1 : 0, n = world([s, 0, 0], angle), f = clamp(.82 + n[2] * .19 - n[1] * .12, .57, 1.13), flash = clamp(1 - (t - lastHit[side]) / .09), center = world([s * 45.1, 0, 0], angle);
      for (let j = 0; j < K; j++) {
          const a = rp(s * 45.2, j, DR), b = rp(s * 45.2, j + 1, DR), a2 = rp(s * 45.4, j, DR - 3), b2 = rp(s * 45.4, j + 1, DR - 3);
          queue([a, b, b2, a2], p => poly(p.map(v => v.xy), rgb([204, 161, 97], f)));
          queue([center, a2, b2], p => poly(p.map(v => v.xy), rgb([211, 189, 149], f * (.97 + flash * .24))));
          queue([rp(s * 45.6, j, DR - 6), rp(s * 45.6, j + 1, DR - 6)], p => line(p.map(v => v.xy), '#8e704967', .7));
      }
  } for (let j = 0; j < K; j += 3)
      for (const s of [-1, 1]) {
          const ps = [5, 10, 18, 26, 34, 40].map((x, i) => rp(x * s, j + i * .30, meshR(x) + 1));
          for (let i = 0; i < ps.length - 1; i++)
              queue([ps[i], ps[i + 1]], p => { line(p.map(v => v.xy), '#58351d', 2.4); line(p.map(v => v.xy), '#d9b57e', 1.15); });
      } for (const ch of chains) {
      for (let j = 0; j < N; j++)
          queue([ch[j].p, ch[j + 1].p], p => { line(p.map(v => v.xy), '#3c2b1e', 2.5); line(p.map(v => v.xy), '#d9b887', 1.25); });
      queue([ch[N].p], p => { const { xy: [x, y], s } = p[0], r = 3.5 * s, g = ctx.createRadialGradient(x - r * .35, y - r * .4, .2, x, y, r); g.addColorStop(0, '#f1d299'); g.addColorStop(.45, '#bd894a'); g.addColorStop(1, '#66411e'); ellipse(x, y, r, r, g); });
  } faces.sort((a, b) => a.z - b.z).forEach(f => f.draw()); ctx.restore(); }

  const state=(): InstrumentState=>({...sandState(seconds),udukkai:active,morph,contacts:[...hits],firstContacts:[...first],impact});
  function render(){
    if(disposed)return;
    ctx.setTransform(canvas.width/260,0,0,canvas.height/216,0,0);ctx.clearRect(0,0,260,216);ctx.save();ctx.translate(130,105);
    const halo=ctx.createRadialGradient(0,0,10,0,0,105);halo.addColorStop(0,'#e8b75d12');halo.addColorStop(1,'#e8b75d00');ellipse(0,0,105,101,halo);
    ellipse(0,88,42,2.1,'#00000028');
    if(morph<.999)hourglass(seconds,morph);
    if(morph>.001)drum(morph);
    ctx.restore();
    impact=active&&!reduced?clamp(1-(t-Math.max(...lastHit))/.10):0;
    options.onFrame?.(state());
  }
  function updateTime(now: number) {
    const elapsed = Math.max(0, (now-last)/1000);
    last = Math.max(last, now);
    if (playing && !active && seconds < DURATION) {
      const target = hovered ? 0 : 1;
      const next = clamp(sandMotion + (hovered ? -elapsed : elapsed)/HOVER_EASE_SECONDS);
      const easingTime = Math.abs(next-sandMotion)*HOVER_EASE_SECONDS;
      // Integrate the eased playback rate so a pause lands at the same point at any frame rate.
      const advance = HOVER_EASE_SECONDS*Math.abs(smoothIntegral(next)-smoothIntegral(sandMotion))
        + Math.max(0, elapsed-easingTime)*target;
      seconds = clamp(seconds+advance, 0, DURATION);
      sandMotion = next;
    }
    return Math.min(elapsed, .05);
  }
  function frame(now: number) {
    raf = 0;
    if (disposed) return;
    const step = updateTime(now);
    if (active && !reduced) {
      const drumSeconds = (now-drumStarted)/1000;
      if (drumSeconds >= DRUM_DURATION) {
        active = false;
        morph = 0;
      } else {
        const remaining = DRUM_DURATION-drumSeconds;
        const speed = smooth(Math.min(drumSeconds/DRUM_RAMP_SECONDS, remaining/DRUM_BRAKE_SECONDS));
        morph = Math.min(1, morph+step*11, smooth(remaining/DRUM_RETURN_SECONDS));
        acc += step*drumRate*speed;
        while (acc >= dt) { physics(); acc -= dt; }
      }
    } else if (!active && !reduced) {
      morph = Math.max(0, morph-step*8);
    }
    render();
    if ((playing && !active && seconds < DURATION && (!hovered || sandMotion > 0))
        || (active && !reduced) || Math.abs(morph-Number(active)) > .001) {
      raf = requestAnimationFrame(frame);
    }
  }
  function wake(){if(!disposed&&!raf)raf=requestAnimationFrame(frame);}
  function playUdukkai() {
    if (disposed || active) return;
    updateTime(performance.now());
    startDrum();
    drumStarted = performance.now();
    last = drumStarted;
    sandMotion = 0;
    active = true;
    morph = reduced ? 1 : .72;
    if (reduced) drumTimer = setTimeout(returnToHourglass, DRUM_DURATION*1000);
    render();
    wake();
  }
  function returnToHourglass() {
    if (disposed || !active) return;
    updateTime(performance.now());
    clearTimeout(drumTimer);
    active = false;
    if (reduced) morph = 0;
    render();
    wake();
  }
  function setHovered(value: boolean){if(!disposed&&hovered!==value){updateTime(performance.now());hovered=value;wake();}}
  function seek(s: number){seconds=clamp(s,0,DURATION);last=performance.now();render();wake();}
  function setPlaying(p: boolean){updateTime(performance.now());playing=!!p;render();wake();}
  function restart(){clearTimeout(drumTimer);active=false;morph=0;hits=[0,0];first=[null,null];seconds=0;sandMotion=Number(!hovered);last=performance.now();playing=!reduced;render();wake();}
  function setDrumRate(r: number){drumRate=clamp(r,.25,1);}
  function setGlassAppearance(appearance: GlassAppearance) {
    glassAppearance = appearance;
    render();
  }
  function destroy(){disposed=true;clearTimeout(drumTimer);if(raf)cancelAnimationFrame(raf);raf=0;}
  arrivals();getSeed();last=performance.now();
  render();wake();
  return {playUdukkai,returnToHourglass,setHovered,restart,seek,setPlaying,setDrumRate,setGlassAppearance,getState:state,destroy};
}
