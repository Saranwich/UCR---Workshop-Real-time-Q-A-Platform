// The participant's character on their phone: a small three.js figure in one of six presets. Its outfit is grey
// until they answer the daily-routine question, then takes the colour of their agent type.
// One WebGL canvas for the whole page; it moves between the join form and the card at the top.
// It animates for a few seconds after a change or a tap, then stops, so it does not drain the battery.
import * as THREE from "/assets/vendor/three/three.module.min.js";

export const PRESETS = [
  { id: "short", name: "ผมสั้น" },
  { id: "bun", name: "ผมมวย" },
  { id: "long", name: "ผมยาว" },
  { id: "cap", name: "หมวกแก๊ป" },
  { id: "hat", name: "หมวกสาน" },
  { id: "glasses", name: "ใส่แว่น" },
];

// Keyed by the routine question's choice ids; labels match AGENT_TYPES in app/services/export_service.py.
// n = the choice's number on the question (choice 1 = Agent 1).
export const AGENT_STYLE = {
  out_work: { n: 1, color: "#2f7fd0", label: "คนทั่วไป ทำงานนอกบ้าน" },
  carer: { n: 2, color: "#e0607a", label: "มีกลุ่มเปราะบางในบ้าน ต้องมีคนอยู่บ้านทั้งวัน" },
  home_work: { n: 3, color: "#e8952f", label: "หัวหน้าครัวเรือน ทำงานอยู่บ้าน" },
  elder_carer: { n: 4, color: "#8a63c9", label: "ผู้สูงวัยดูแลผู้ป่วยติดเตียง (เปราะบางซ้ำซ้อน)" },
  other: { n: 5, color: "#25a383", label: "อื่น ๆ" },
};

const NEUTRAL = new THREE.Color("#d3d9de");
const LOOKS = {
  short: { skin: 0xf0c8a0, hair: 0x2b2420 },
  bun: { skin: 0xe9b98f, hair: 0xbcb8b3 },
  long: { skin: 0xf3d0ae, hair: 0x3a2a22 },
  cap: { skin: 0xc98d62, hair: 0x1f1a17, cap: 0xf4efe2 },
  hat: { skin: 0xd9a274, hair: 0x2b2420, hat: 0xd8b46a },
  glasses: { skin: 0xe8bf98, hair: 0xe6e3de },
};
const HEAD_Y = 1.62;
const HEAD_R = 0.6;
const IDLE_MS = 7000;

function paint(color, extra = {}) {
  return new THREE.MeshStandardMaterial({ color, roughness: 0.7, metalness: 0, ...extra });
}

function mesh(parent, geometry, material, x = 0, y = 0, z = 0) {
  const m = new THREE.Mesh(geometry, material);
  m.position.set(x, y, z);
  parent.add(m);
  return m;
}

// Place a face part on the head sphere: u turns right/left from the front, v up/down from the eye line (radians).
function onHead(parent, geometry, material, u, v, lift = 0) {
  const normal = new THREE.Vector3(Math.sin(u) * Math.cos(v), Math.sin(v), Math.cos(u) * Math.cos(v));
  const m = mesh(parent, geometry, material);
  m.position.set(0, HEAD_Y, 0).addScaledVector(normal, HEAD_R + lift);
  m.lookAt(m.position.clone().add(normal));
  return m;
}

function hairCap(parent, material, coverBack = 1.95) {
  // Top of the head, stopping above the eyes, and a back piece that comes down past the ears.
  mesh(parent, new THREE.SphereGeometry(HEAD_R + 0.03, 32, 16, 0, Math.PI * 2, 0, 1.12), material, 0, HEAD_Y, 0);
  mesh(parent, new THREE.SphereGeometry(HEAD_R + 0.025, 32, 16, Math.PI, Math.PI, 0, coverBack), material, 0, HEAD_Y, 0);
}

// simple: for a crowd on the big screen, leave off the small face details and use fewer segments.
export function buildCharacter(presetId, shirt, { simple = false } = {}) {
  const look = LOOKS[presetId] || LOOKS.short;
  const seg = (n) => (simple ? Math.max(8, Math.round(n / 2)) : n);
  const g = new THREE.Group();
  const skin = paint(look.skin, { roughness: 0.8 });
  const hair = paint(look.hair, { roughness: 0.9 });
  const pants = paint(0x3b4452);
  const dark = paint(0x2a2322, { roughness: 0.4 });

  // Body: short legs, round shirt, arms in the shirt colour, big head (chibi proportions).
  for (const side of [-1, 1]) {
    mesh(g, new THREE.CapsuleGeometry(0.13, 0.22, 4, 12), pants, side * 0.17, 0.3, 0);
    mesh(g, new THREE.SphereGeometry(0.15, 16, 10), paint(0x2f343b), side * 0.17, 0.09, 0.05).scale.set(1, 0.6, 1.4);
    const arm = mesh(g, new THREE.CapsuleGeometry(0.11, 0.36, 4, 12), shirt, side * 0.5, 0.86, 0);
    arm.rotation.z = side * 0.28;
    arm.name = side < 0 ? "armL" : "armR";
    mesh(g, new THREE.SphereGeometry(0.12, 16, 10), skin, side * 0.6, 0.56, 0.02);
    if (!simple) mesh(g, new THREE.SphereGeometry(0.12, 16, 10), skin, side * HEAD_R, HEAD_Y - 0.02, 0);  // ears
  }
  mesh(g, new THREE.CapsuleGeometry(0.4, 0.3, 8, seg(24)), shirt, 0, 0.86, 0).scale.set(1, 1, 0.85);
  if (!simple) mesh(g, new THREE.TorusGeometry(0.19, 0.045, 8, 24), paint(0xffffff, { roughness: 0.9 }), 0, 1.22, 0.04).rotation.x = Math.PI / 2;
  mesh(g, new THREE.SphereGeometry(HEAD_R, seg(40), seg(28)), skin, 0, HEAD_Y, 0);

  // Face.
  for (const side of [-1, 1]) {
    onHead(g, new THREE.SphereGeometry(0.075, seg(16), seg(12)), dark, side * 0.33, 0.0, -0.025).scale.set(1, 1.3, 0.5);
    if (simple) continue;
    onHead(g, new THREE.SphereGeometry(0.024, 8, 6), paint(0xffffff, { roughness: 0.2 }), side * 0.33 + 0.04, 0.06, 0.02);
    onHead(g, new THREE.CircleGeometry(0.085, 20), new THREE.MeshBasicMaterial({ color: 0xff8fa3, transparent: true, opacity: 0.45 }),
      side * 0.58, -0.16, 0.004);
  }
  onHead(g, new THREE.TorusGeometry(0.085, 0.022, 8, 20, Math.PI), dark, 0, -0.24, 0).rotateZ(Math.PI);

  // Hair and hats.
  if (presetId === "long") {
    hairCap(g, hair, 2.3);
    mesh(g, new THREE.CapsuleGeometry(0.42, 0.45, 8, 20), hair, 0, 1.2, -0.3).scale.set(1.2, 1, 0.45);
  } else {
    hairCap(g, hair);
  }
  if (presetId === "bun") {
    mesh(g, new THREE.SphereGeometry(0.24, 20, 14), hair, 0, HEAD_Y + 0.58, -0.22);
  }
  if (presetId === "cap") {
    const capColor = paint(look.cap);
    mesh(g, new THREE.SphereGeometry(HEAD_R + 0.06, 32, 16, 0, Math.PI * 2, 0, 1.05), capColor, 0, HEAD_Y, 0);
    const brim = mesh(g, new THREE.CylinderGeometry(0.4, 0.4, 0.05, 32), paint(0x2f7f6f), 0, HEAD_Y + 0.3, 0.6);
    brim.scale.set(1, 1, 0.8);
    brim.rotation.x = 0.28;
    mesh(g, new THREE.SphereGeometry(0.05, 10, 8), capColor, 0, HEAD_Y + HEAD_R + 0.06, 0);
  }
  if (presetId === "hat") {
    const straw = paint(look.hat, { flatShading: true, roughness: 0.95 });
    mesh(g, new THREE.ConeGeometry(1.0, 0.5, 24), straw, 0, HEAD_Y + 0.6, 0);
    mesh(g, new THREE.TorusGeometry(0.55, 0.03, 6, 32), paint(0x8a5a2b), 0, HEAD_Y + 0.37, 0).rotation.x = Math.PI / 2;
  }
  if (presetId === "glasses") {
    const frame = paint(0x34302d, { roughness: 0.4 });
    for (const side of [-1, 1]) {
      onHead(g, new THREE.TorusGeometry(0.13, 0.022, 8, 28), frame, side * 0.33, 0.0, 0.05);
    }
    onHead(g, new THREE.BoxGeometry(0.16, 0.025, 0.025), frame, 0, 0.03, 0.06);
  }

  const shadow = mesh(g, new THREE.CircleGeometry(0.7, 32), new THREE.MeshBasicMaterial({ color: 0x0b2a40, transparent: true, opacity: 0.12 }));
  shadow.rotation.x = -Math.PI / 2;
  shadow.position.y = 0.005;
  shadow.name = "shadow";
  return g;
}

export function dispose(group, keep) {
  group.traverse((o) => {
    if (!o.isMesh) return;
    o.geometry.dispose();
    if (o.material !== keep) o.material.dispose();
  });
}

const ease = (p) => (p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2);

export function createAvatar() {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });  // throws without WebGL
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setClearColor(0x000000, 0);
  const canvas = renderer.domElement;

  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffffff, 0xaebdc8, 1.7));
  const sun = new THREE.DirectionalLight(0xffffff, 1.7);
  sun.position.set(2, 4, 3);
  scene.add(sun);
  const camera = new THREE.PerspectiveCamera(28, 1, 0.1, 50);
  camera.position.set(0, 1.35, 5.7);
  camera.lookAt(0, 1.2, 0);

  const shirt = paint(NEUTRAL.clone(), { roughness: 0.6 });
  let presetId = null;
  let typeId = null;
  let character = null;
  let host = null;
  let frame = 0;
  let idleUntil = 0;
  let hop = null;  // {start, from, to} while celebrating a new agent type
  const observer = new ResizeObserver(() => resize());

  function resize() {
    if (!host) return;
    const w = host.clientWidth;
    const h = host.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderer.render(scene, camera);
  }

  function tick(now) {
    frame = 0;
    if (!character) return;
    const t = now / 1000;
    character.position.y = 0.03 * Math.sin(t * 2.4);
    character.rotation.y = 0.32 * Math.sin(t * 0.7);
    character.getObjectByName("armL").rotation.z = -0.28 - 0.08 * Math.sin(t * 2.4);
    character.getObjectByName("armR").rotation.z = 0.28 + 0.08 * Math.sin(t * 2.4);
    if (hop) {
      const p = Math.min(1, (now - hop.start) / 1300);
      character.position.y += 0.55 * Math.sin(Math.PI * Math.min(1, p * 1.4));
      character.rotation.y += Math.PI * 2 * ease(p);
      character.getObjectByName("armL").rotation.z = -0.28 - 1.9 * Math.sin(Math.PI * p);
      character.getObjectByName("armR").rotation.z = 0.28 + 1.9 * Math.sin(Math.PI * p);
      shirt.color.copy(hop.from).lerp(hop.to, ease(Math.min(1, p * 1.6)));
      if (p >= 1) hop = null;
    }
    character.getObjectByName("shadow").position.y = 0.005 - character.position.y;
    renderer.render(scene, camera);
    if ((now < idleUntil || hop) && !document.hidden) frame = requestAnimationFrame(tick);
  }

  function play(ms = IDLE_MS) {
    idleUntil = performance.now() + ms;
    if (!frame) frame = requestAnimationFrame(tick);
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) play(2000);
  });
  canvas.addEventListener("click", () => play());

  return {
    canvas,
    mount(el) {
      if (host === el) return;
      if (host) observer.unobserve(host);
      host = el;
      el.appendChild(canvas);
      observer.observe(el);
      resize();
      play();
    },
    setPreset(id) {
      if (id === presetId) return;
      presetId = id;
      if (character) {
        scene.remove(character);
        dispose(character, shirt);
      }
      character = buildCharacter(id, shirt);
      scene.add(character);
      play();
    },
    // celebrate = hop, spin and fade into the new colour (when the answer was just given).
    setType(id, celebrate = false) {
      if (id === typeId) return;
      typeId = id;
      const to = id && AGENT_STYLE[id] ? new THREE.Color(AGENT_STYLE[id].color) : NEUTRAL.clone();
      if (celebrate && character) {
        hop = { start: performance.now(), from: shirt.color.clone(), to };
        play();
      } else {
        hop = null;
        shirt.color.copy(to);
        play(1500);
      }
    },
    play,
  };
}

// A still picture of a preset in the grey outfit (the big screen's waiting room, before anyone has an agent type).
// One shared renderer draws each preset once; the result is a PNG data URL.
let portraitRenderer = null;
const portraitCache = new Map();
export function portrait(presetId, size = 192) {
  if (portraitCache.has(presetId)) return portraitCache.get(presetId);
  if (!portraitRenderer) {
    portraitRenderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
    portraitRenderer.setClearColor(0x000000, 0);
  }
  portraitRenderer.setPixelRatio(1);
  portraitRenderer.setSize(size, size, false);
  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffffff, 0xaebdc8, 1.7));
  const sun = new THREE.DirectionalLight(0xffffff, 1.7);
  sun.position.set(2, 4, 3);
  scene.add(sun);
  const camera = new THREE.PerspectiveCamera(28, 1, 0.1, 50);
  camera.position.set(0, 1.35, 5.4);
  camera.lookAt(0, 1.2, 0);
  const shirt = paint(NEUTRAL.clone(), { roughness: 0.6 });
  const character = buildCharacter(presetId, shirt);
  character.rotation.y = 0.25;
  scene.add(character);
  portraitRenderer.render(scene, camera);
  const url = portraitRenderer.domElement.toDataURL("image/png");
  dispose(character);
  portraitCache.set(presetId, url);
  return url;
}
