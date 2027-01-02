// A struck coin (or the Platinum medal) as a real 3D object, drawn from one picture per design: trophies/spin/<id>.webp holds the
// slope in x and y, the tarnish and the height, a quarter each (scripts/make_trophy_art.py). The metal is applied here, so one picture serves every level.
import * as T from '../vendor/three/build/three.module.js';

const METAL = { // bright metal, tarnish (linear color)
  bronze: [[.47, .215, .105], [.040, .020, .012]], silver: [[.80, .79, .77], [.045, .043, .040]],
  gold: [[.93, .66, .235], [.060, .034, .012]], platinum: [[.80, .87, .95], [.022, .032, .055]],
};
const ENAMEL = { service: [.014, .024, .010], accuracy: [.006, .026, .030], completion: [.040, .026, .006], craft: [.045, .006, .006],
  discipline: [.014, .015, .018], season: [.024, .010, .034], limited: [.004, .004, .005], back: [.005, .012, .040] };
const S = 1024, clamp = x => Math.max(0, Math.min(1, x)), step = (a, b, x) => { const t = clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); };
const srgb = Uint8Array.from({ length: 4097 }, (_, i) => { const x = i / 4096; return Math.round(255 * (x <= .0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - .055)); });

const maps = new Map();
function loadMap(id) { // keeps the back and the last few designs: each is several megabytes
  if (maps.has(id)) { const m = maps.get(id); maps.delete(id); maps.set(id, m); }
  for (const k of maps.keys()) { if (maps.size < 5) break; if (k !== 'back' && k !== id) maps.delete(k); }
  if (!maps.has(id)) maps.set(id, (async () => {
    const im = new Image(); im.src = `trophies/spin/${id}.webp`; await im.decode();
    const c = new OffscreenCanvas(2 * S, 2 * S), g = c.getContext('2d', { willReadFrequently: true }), n = im.naturalWidth / 2; g.imageSmoothingQuality = 'high';
    // the files are smaller than the working size, so the date struck on the back stays sharp; a quarter at a time keeps the edges clean
    for (const x of [0, 1]) for (const y of [0, 1]) g.drawImage(im, x * n, y * n, n, n, x * S, y * S, S, S);
    const d = g.getImageData(0, 0, 2 * S, 2 * S).data, out = [0, 1, 2, 3].map(() => new Uint8Array(S * S));
    for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) for (let q = 0; q < 4; q++) out[q][y * S + x] = d[4 * ((y + (q >> 1) * S) * 2 * S + x + (q & 1) * S)];
    return out;
  })().catch(e => { maps.delete(id); throw e; }));   // a failed load is tried again the next time
  return maps.get(id);
}

// raised lettering for the back, as a height picture
function lettering(lines) {
  const c = new OffscreenCanvas(S, S), g = c.getContext('2d', { willReadFrequently: true });
  g.fillStyle = '#fff'; g.textAlign = 'center'; g.textBaseline = 'middle';
  lines.forEach(([t, y, size]) => { g.font = `700 ${size}px "Times New Roman", Times, serif`; g.letterSpacing = size * .07 + 'px'; g.fillText(t, S / 2, y, 560); });
  const d = g.getImageData(0, 0, S, S).data, a = new Float32Array(S * S);
  for (let i = 0; i < a.length; i++) a[i] = d[4 * i + 3] / 255;
  return a;
}

function tex(px, color) {
  const t = new T.DataTexture(px, S, S); t.colorSpace = color ? T.SRGBColorSpace : T.NoColorSpace;
  t.generateMipmaps = true; t.minFilter = T.LinearMipmapLinearFilter; t.magFilter = T.LinearFilter; t.anisotropy = 8; t.needsUpdate = true; return t;
}

function surface([nx, ny, wear, height], metal, enamel, letters, medal) {
  const [hi, lo] = METAL[metal], C = new Uint8Array(4 * S * S), N = new Uint8Array(4 * S * S), R = new Uint8Array(4 * S * S);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const i = y * S + x, o = 4 * ((S - 1 - y) * S + x), r = Math.hypot((x + .5) / S * 2 - 1, (y + .5) / S * 2 - 1);
    let w = wear[i] / 255, a = nx[i] / 127.5 - 1, b = ny[i] / 127.5 - 1, e = 0;
    if (letters && x && y && x < S - 1 && y < S - 1) {
      w += (.08 - w) * letters[i]; a -= (letters[i + 1] - letters[i - 1]) * .55; b += (letters[i + S] - letters[i - S]) * .55;
    }
    if (!medal) e = r > .745 && r < .918 ? 1 - step(-.0095, -.004, height[i] / 255 * .22 - .06) : 0;
    else if (r < .65 && w > .8) e = .8;
    const z = Math.sqrt(Math.max(.05, 1 - a * a - b * b)), l = Math.hypot(a, b, z);
    for (let k = 0; k < 3; k++) C[o + k] = srgb[Math.round(4096 * clamp((hi[k] + (lo[k] - hi[k]) * w) * (1 - e) + enamel[k] * e))];
    N[o] = 127.5 + 127.5 * a / l; N[o + 1] = 127.5 + 127.5 * b / l; N[o + 2] = 127.5 + 127.5 * z / l;
    R[o + 1] = 255 * (e ? .28 : .27 + .30 * w); R[o + 2] = 255 * (1 - e);
    C[o + 3] = N[o + 3] = R[o + 3] = 255;
  }
  const orm = tex(R);
  return new T.MeshStandardMaterial({ map: tex(C, true), normalMap: tex(N), roughnessMap: orm, metalnessMap: orm, roughness: 1, metalness: 1 });
}

// a soft copy of the height for the shape itself: steep steps would tear the mesh into teeth (the fine detail is in the slopes)
function soften(h, n = 5) {
  let a = Float32Array.from(h, v => v / 255);
  for (let pass = 0; pass < 2; pass++) for (const d of [1, S]) {
    const b = new Float32Array(S * S);
    for (let y = 0; y < S; y++) { let sum = 0; for (let k = -n; k < S + n; k++) {
      const at = q => a[d === 1 ? y * S + q : q * S + y];
      if (k + n < S) sum += at(k + n); if (k - n - 1 >= 0 && k - n - 1 < S) sum -= at(k - n - 1);
      if (k >= 0 && k < S) b[d === 1 ? y * S + k : k * S + y] = sum / (Math.min(S - 1, k + n) - Math.max(0, k - n) + 1);
    } }
    a = b;
  }
  return a;
}

// a round face whose points follow the relief, so the design has real depth as it turns
function face(height, radius, lo, span, rings = 220, seg = 540) {
  height = soften(height);
  const p = [], n = [], u = [], f = [];
  for (let i = 0; i <= rings; i++) for (let j = 0; j <= seg; j++) {
    const r = radius * i / rings, t = j / seg * 2 * Math.PI, x = r * Math.cos(t), y = r * Math.sin(t);
    const q = Math.min(S - 1, Math.floor((1 - y) / 2 * S)) * S + Math.min(S - 1, Math.floor((x + 1) / 2 * S));
    p.push(x, y, height[q] * span + lo); n.push(0, 0, 1); u.push((x + 1) / 2, (y + 1) / 2);
    if (i && j) { const a = i * (seg + 1) + j, b = a - seg - 1; f.push(b - 1, a - 1, a, b - 1, a, b); }
  }
  const g = new T.BufferGeometry(); g.setIndex(f);
  g.setAttribute('position', new T.Float32BufferAttribute(p, 3)); g.setAttribute('normal', new T.Float32BufferAttribute(n, 3)); g.setAttribute('uv', new T.Float32BufferAttribute(u, 2));
  return g;
}

const THICK = .17;
function reededEdge() {
  const seg = 1080, prof = [[.984, .03, 0], [.994, .026, 0], [1, .012, 0], [1, -.002, 0], [.996, -.012, 1], [.996, -THICK + .012, 1], [1, -THICK + .002, 0], [1, -THICK - .012, 0], [.994, -THICK - .026, 0], [.984, -THICK - .03, 0]];
  const p = [], f = [];
  prof.forEach(([r, z, k], i) => { for (let j = 0; j <= seg; j++) {
    const t = j / seg * 2 * Math.PI, q = r - .012 * k * (1 - Math.abs(Math.sin(t * 90)) ** .7); p.push(q * Math.cos(t), q * Math.sin(t), z);
    if (i && j) { const a = i * (seg + 1) + j, b = a - seg - 1; f.push(b - 1, a - 1, a, b - 1, a, b); }
  } });
  const g = new T.BufferGeometry(); g.setIndex(f); g.setAttribute('position', new T.Float32BufferAttribute(p, 3)); g.computeVertexNormals(); return g;
}
const plain = (m, r = .34) => new T.MeshStandardMaterial({ color: new T.Color(...METAL[m][0]), metalness: 1, roughness: r, side: T.DoubleSide });

async function coin({ id, metal, group, dots, back }) {
  const [a, b] = await Promise.all([loadMap(id), loadMap('back')]), g = new T.Group();
  g.add(new T.Mesh(face(a[3], .985, -.06, .22), surface(a, metal, ENAMEL[group] || ENAMEL.service)));
  const rear = new T.Mesh(face(b[3], .985, -.06, .22), surface(b, metal, ENAMEL[group] || ENAMEL.back, lettering(back)));
  rear.rotation.y = Math.PI; rear.position.z = -THICK; g.add(rear, new T.Mesh(reededEdge(), plain(metal)));
  const ball = new T.SphereGeometry(.0175, 20, 12), pm = plain(metal, .25);
  for (const s of [-1, 1]) for (let i = 0; i < dots; i++) {
    const t = s * Math.PI / 2 + (i - (dots - 1) / 2) * .075, m = new T.Mesh(ball, pm); m.position.set(.83 * Math.sin(t), .83 * Math.cos(t), -.012); g.add(m);
  }
  g.children.forEach(m => { m.position.z += THICK / 2; }); return g;
}

async function medal({ metal, back }) {
  const [a, b, pts, rib] = await Promise.all([loadMap('platinum'), loadMap('back'), fetch('trophies/spin/platinum.json').then(r => r.json()), new T.TextureLoader().loadAsync('trophies/spin/platinum-ribbon.webp')]);
  const g = new T.Group(), shape = new T.Shape(pts.map(p => new T.Vector2(...p))), deep = .05;
  const flat = new T.ShapeGeometry(shape), p = flat.attributes.position, u = flat.attributes.uv;
  for (let i = 0; i < p.count; i++) u.setXY(i, (p.getX(i) + 1) / 2, (p.getY(i) + 1) / 2);
  const mat = surface(a, metal, ENAMEL.back, null, true), star = new T.Mesh(flat, mat); star.position.z = deep / 2 + .002;
  const disc = new T.Mesh(face(a[3], .77, 0, .12), mat); disc.position.z = deep / 2 + .003;
  const body = new T.Mesh(new T.ExtrudeGeometry(shape, { depth: deep, bevelEnabled: false }), plain(metal, .42)); body.position.z = -deep / 2;
  rib.colorSpace = T.SRGBColorSpace; const k = 1 / 450;
  const band = new T.Mesh(new T.PlaneGeometry(1024 * k, 150 * k), new T.MeshBasicMaterial({ map: rib, transparent: true, side: T.DoubleSide, toneMapped: false }));
  band.position.set(0, (574 - 75) * k, 0); const rear = new T.Mesh(face(b[3], .985, -.06, .22), surface(b, metal, ENAMEL.back, lettering(back)));
  rear.scale.setScalar(.70); rear.rotation.y = Math.PI; rear.position.z = -deep / 2 - .045; g.add(body, star, disc, band, rear); g.scale.setScalar(.86); g.position.y = -.07;
  const o = new T.Group(); o.add(g); return o;
}

function studio(renderer) { // what the metal reflects: a dark room with a few soft lights
  const s = new T.Scene(), card = (w, h, x, y, z, v) => { const m = new T.Mesh(new T.PlaneGeometry(w, h), new T.MeshBasicMaterial({ color: new T.Color(v, v, v), side: T.DoubleSide })); m.position.set(x, y, z); m.lookAt(0, 0, 0); s.add(m); };
  s.add(new T.Mesh(new T.SphereGeometry(20, 32, 16), new T.MeshBasicMaterial({ color: new T.Color(.10, .10, .105), side: T.BackSide })));
  card(7, 6, -6, 6, 5, 6); card(3, 9, 9, 1, 4, 1.6); card(12, 3, 0, -8, 3, .7); card(6, 6, 2, 3, 10, .55); card(8, 6, 5, 6, -6, 3); card(5, 8, -8, 0, -5, 1.5);
  const p = new T.PMREMGenerator(renderer), t = p.fromScene(s, .03).texture; p.dispose(); return t;
}

export function viewer(canvas) {
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches || document.documentElement.dataset.motion === 'reduce';
  const r = new T.WebGLRenderer({ canvas, antialias: true, alpha: true }); r.setPixelRatio(Math.min(2, devicePixelRatio));
  r.toneMapping = T.ACESFilmicToneMapping; r.toneMappingExposure = 1.05;
  const scene = new T.Scene(), cam = new T.PerspectiveCamera(24, 1, .1, 50); cam.position.z = 5.7; scene.environment = studio(r);
  const key = new T.DirectionalLight(0xfff6ea, 2.6); key.position.set(-3.4, 3.2, 2.2); scene.add(key);
  const pivot = new T.Group(); scene.add(pivot);
  let yaw = 0, pitch = 0, vy = 0, goal = null, grow = 1, drag = null, idle = 0, on = false, obj = null, last = 0, seq = 0;
  const size = () => { const w = canvas.clientWidth, h = canvas.clientHeight; if (w && h && (canvas.width !== Math.round(w * r.getPixelRatio()) || canvas.height !== Math.round(h * r.getPixelRatio()))) { r.setSize(w, h, false); cam.aspect = w / h; cam.position.z = 5.7 / Math.min(1, w / h); cam.updateProjectionMatrix(); } };
  const clear = () => { if (!obj) return; pivot.remove(obj); obj.traverse(m => { if (!m.isMesh) return; m.geometry.dispose(); for (const k of ['map', 'normalMap', 'roughnessMap']) m.material[k]?.dispose(); m.material.dispose(); }); obj = null; };
  function frame(t) {
    if (!on) return; requestAnimationFrame(frame); size();
    const dt = Math.min(.05, (t - last) / 1000); last = t; idle += dt;
    if (!drag) {
      if (goal != null) { yaw += (goal - yaw) * Math.min(1, dt * 7); if (Math.abs(goal - yaw) < .004) { yaw = goal; goal = null; idle = 0; } }
      else { yaw += vy * dt; vy *= Math.exp(-dt * 1.8); if (!still && idle > 2.2) yaw += dt * .55 * Math.min(1, (idle - 2.2) / 1.5); }
      pitch *= Math.exp(-dt * 1.2);
    }
    grow += (1 - grow) * Math.min(1, dt * 7); pivot.scale.setScalar(grow); pivot.rotation.set(pitch + .10, yaw, 0, 'XYZ'); r.render(scene, cam);
  }
  canvas.addEventListener('pointerdown', e => { drag = [e.clientX, e.clientY]; goal = null; vy = 0; canvas.setPointerCapture(e.pointerId); });
  canvas.addEventListener('pointermove', e => { if (!drag) return; const dx = (e.clientX - drag[0]) * .011, dy = (e.clientY - drag[1]) * .008; drag = [e.clientX, e.clientY]; yaw += dx; pitch = Math.max(-.9, Math.min(.9, pitch + dy)); vy = vy * .6 + dx * 60 * .4; idle = 0; });
  for (const k of ['pointerup', 'pointercancel']) canvas.addEventListener(k, () => { drag = null; idle = 0; });
  canvas.addEventListener('keydown', e => { if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { goal = (goal ?? yaw) + (e.key === 'ArrowLeft' ? -.5 : .5); e.preventDefault(); } });
  return {
    async show(spec, { spin = true } = {}) {
      const n = ++seq, made = await (spec.id === 'platinum' ? medal(spec) : coin(spec)); if (n !== seq) return;
      clear(); obj = made; pivot.add(obj); idle = 0; vy = 0;
      if (spin) { goal = still ? null : 0; yaw = still ? 0 : -Math.PI * 2.6; pitch = still ? 0 : .35; grow = still ? 1 : .35; }
      if (!on) { on = true; last = performance.now(); requestAnimationFrame(frame); }
    },
    flip() { const half = Math.round((goal ?? yaw) / Math.PI) + 1; if (still) { yaw = half * Math.PI; goal = null; } else goal = half * Math.PI; idle = 0; },
    turn(a) { yaw = a; goal = null; vy = 0; idle = -1e9; }, stop() { on = false; seq++; clear(); },
  };
}
