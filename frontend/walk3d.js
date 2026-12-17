// Big screen, after a place question is locked: everyone's character on a little map of the places, walking from
// where they were at the previous level to where they chose now. Those who moved say why in a bubble over their head.
// One WebGL canvas for the page, kept between questions. It only draws while something moves.
import * as THREE from "/assets/vendor/three/three.module.min.js";
import { AGENT_STYLE, buildCharacter, dispose } from "/assets/avatar.js?v=20261216c";
import { FLOOR, buildScenery, skyTexture } from "/assets/walk-scenery.js?v=20261217b";

const PLACE_COLOURS = ["#0072b2", "#e69f00", "#009e73", "#cc79a7", "#d55e00", "#56b4e9", "#7b52ab"];  // theme.css [data-c]
const NO_AGENT_SHIRT = "#c3ccd4";
const SCALE = 0.5;
const PAD_W = 8.2;
const PAD_D = 5.2;
const GAP = 1.0;
const STEP = 1.4;         // space between two people standing together, room for their names
const SPEED = 3.4;         // walking, units per second
const START_MS = 700;      // a beat after the view appears before anyone sets off
const STAGGER_MS = 80;     // between two people setting off; shorter for a big room so all leave within SET_OFF_MS
const SET_OFF_MS = 2500;
const NAMES_UP_TO = 40;    // past this many people the names would cover the map: characters only
const BUBBLE_MS = 4500;     // one bubble per place at a time, the next person's after this

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// "ไปที่อื่น (บอกได้)" -> "ที่อื่น"
const shortLabel = (label) => label.replace(/\s*\([^)]*\)\s*$/, "").replace(/^ไป/, "");
// Under the feet: "อยู่บ้าน" -> "จากบ้าน", "นั่งสวนหย่อม" -> "จากสวนหย่อม"
const fromLabel = (label) => `จาก${shortLabel(label).replace(/^(อยู่|นั่ง)/, "")}`;

function paint(color, extra = {}) {
  return new THREE.MeshStandardMaterial({ color, roughness: 0.85, metalness: 0, ...extra });
}

// Where person i of n stands on a place's pad, rows from the back, centred.
// A crowd (more than CROWD in one place) stands closer together and only the people who moved keep their names.
const CROWD = 15;
function slot(i, n) {
  const step = n > CROWD ? 0.72 : STEP;
  const cols = Math.max(1, Math.min(n, Math.floor((PAD_W - 0.5) / step)));
  const rows = Math.ceil(n / cols);
  const stepZ = rows > 1 ? Math.min(2.6, (PAD_D - 2.6) / (rows - 1)) : step;  // rows far enough apart for two-line labels
  const row = Math.floor(i / cols);
  const inRow = row === rows - 1 ? n - row * cols : cols;
  const col = i % cols;
  return [(col - (inRow - 1) / 2) * step, -0.4 + row * stepZ];
}

export function createWalk() {
  const root = el("div", "walk-stage");
  const renderer = new THREE.WebGLRenderer({ antialias: true });  // throws without WebGL: the screen keeps its cards
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  root.appendChild(renderer.domElement);
  const overlay = el("div", "walk-overlay");
  root.appendChild(overlay);

  const scene = new THREE.Scene();
  scene.add(new THREE.HemisphereLight(0xffffff, 0xa9b89a, 1.5));
  const sun = new THREE.DirectionalLight(0xffffff, 2.4);
  sun.position.set(-8, 14, 10);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  sun.shadow.bias = -0.0005;
  sun.shadow.normalBias = 0.02;
  scene.add(sun, sun.target);
  let scenery = null;
  let skyItems = [];
  const camera = new THREE.PerspectiveCamera(26, 2, 0.1, 400);

  const world = new THREE.Group();
  scene.add(world);
  const shirts = new Map();  // agent choice id -> shared outfit material
  let zones = [];            // {id, x, label, count}
  let people = [];           // {key, char, from, to, startAt, dur, moved, place, startPlace, name, bubble, arrived}
  const byKey = new Map();   // person key -> the same objects as in people
  let stageKey = "";         // question and places the stage was built for
  let stagePlaces = "";      // place ids of that stage: the next level with the same ones keeps the characters
  let xOf = new Map();       // place id -> x of its pad
  let span = PAD_W;
  let signature = "";
  let shownAt = 0;
  let frame = 0;
  let bubbleTimer = 0;
  let bubbleRound = 0;
  let bubblesStarted = false;

  const v = new THREE.Vector3();
  function toScreen(x, y, z) {
    v.set(x, y, z).project(camera);
    return [(v.x * 0.5 + 0.5) * root.clientWidth, (-v.y * 0.5 + 0.5) * root.clientHeight];
  }
  function place(node, x, y, z) {
    const [sx, sy] = toScreen(x, y, z);
    node.style.transform = `translate(${sx.toFixed(1)}px, ${sy.toFixed(1)}px)`;
  }

  // Zoom and pan on top of the fitted view: zoom 1 is the whole map; pan is in screen pixels.
  let zoom = 1;
  let panX = 0;
  let panY = 0;
  let baseOY = 0;  // the fitted view's vertical slide, in pixels at zoom 1
  const MAX_ZOOM = 4;

  function applyView() {
    const w = root.clientWidth;
    const h = root.clientHeight;
    if (!w || !h) return;
    zoom = Math.min(MAX_ZOOM, Math.max(1, zoom));
    // Keep the frame inside the fitted picture: at zoom 1 there is nowhere to pan.
    const limX = ((zoom - 1) * w) / 2;
    const limY = ((zoom - 1) * h) / 2;
    panX = Math.min(limX, Math.max(-limX, panX));
    panY = Math.min(limY, Math.max(-limY, panY));
    camera.zoom = zoom;
    camera.setViewOffset(w, h, panX, baseOY * zoom + panY, w, h);
    root.classList.toggle("zoomed", zoom > 1.001);
  }

  // Zoom to z keeping the point under (cx, cy) (pixels from the stage's top left) where it is.
  function zoomAt(cx, cy, z) {
    const next = Math.min(MAX_ZOOM, Math.max(1, z));
    const x = cx - root.clientWidth / 2;
    const y = cy - root.clientHeight / 2;
    const ox = panX;
    const oy = baseOY * zoom + panY;
    panX = (next * (x + ox)) / zoom - x;
    panY = (next * (y + oy)) / zoom - y - baseOY * next;
    zoom = next;
    redrawView();
  }

  function redrawView() {
    applyView();
    if (!frame) {
      renderer.render(scene, camera);
      updateOverlay();
    }
  }

  function fitCamera() {
    const w = root.clientWidth;
    const h = root.clientHeight;
    if (!w || !h) return false;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    // Move the camera in until the map (front corners, the place names over the buildings) just fits the frame.
    const elevation = 0.62;  // radians above the ground: low enough to see the sky over the map
    const target = new THREE.Vector3(0, 0.6, 0.2);
    // Front: the front edge of the island. Back: the place names over the buildings.
    const corners = [[-span / 2, -0.8, PAD_D / 2 + 3.0], [span / 2, -0.8, PAD_D / 2 + 3.0], [-span / 2, 4.0, -PAD_D / 2], [span / 2, 4.0, -PAD_D / 2]];
    const SKY = 0.45;  // the top of the frame, from SKY up, is left for the sky
    const BOTTOM = -0.94;
    let minY = 0;
    const fits = (d) => {
      camera.position.set(0, target.y + Math.sin(elevation) * d, target.z + Math.cos(elevation) * d);
      camera.lookAt(target);
      camera.zoom = 1;
      camera.clearViewOffset();
      camera.updateMatrixWorld();
      let maxY = -Infinity;
      minY = Infinity;
      let maxX = 0;
      for (const [x, y, z] of corners) {
        v.set(x, y, z).project(camera);
        maxX = Math.max(maxX, Math.abs(v.x));
        minY = Math.min(minY, v.y);
        maxY = Math.max(maxY, v.y);
      }
      return maxX < 0.95 && maxY - minY < SKY - BOTTOM;
    };
    let lo = 5;
    let hi = 200;
    for (let i = 0; i < 24; i += 1) {
      const mid = (lo + hi) / 2;
      if (fits(mid)) hi = mid; else lo = mid;
    }
    fits(hi);
    // Slide the picture up or down so the map's front edge sits at the bottom of the frame.
    baseOY = ((BOTTOM - minY) * h) / 2;
    camera.setViewOffset(w, h, 0, baseOY, w, h);
    // Sun and clouds: far behind everything, at their spot on the screen, the same size on screen at any distance.
    const far = camera.position.distanceTo(target) * 1.8;
    for (const [obj, [sx, sy], size] of skyItems) {
      v.set(sx, sy, 0.5).unproject(camera).sub(camera.position).normalize();
      obj.position.copy(camera.position).addScaledVector(v, far);
      obj.quaternion.copy(camera.quaternion);
      obj.scale.setScalar((far / 30) * size);
    }
    applyView();
    return true;
  }

  function clear() {
    window.clearInterval(bubbleTimer);
    for (const p of people) dispose(p.char, p.shirt);
    if (scenery) {
      scenery.traverse((o) => { if (o.isMesh) o.geometry.dispose(); });  // materials are shared, kept for next time
      scene.remove(scenery);
      scenery = null;
    }
    for (const child of [...world.children]) {
      child.traverse((o) => {
        if (o.isMesh) {
          o.geometry.dispose();
          if (![...shirts.values()].includes(o.material)) o.material.dispose();
        }
      });
      world.remove(child);
    }
    overlay.replaceChildren();
    hovered = null;
    tip.hidden = true;
    zones = [];
    people = [];
    byKey.clear();
  }

  function shirtFor(agent) {
    const key = agent || "";
    if (!shirts.has(key)) shirts.set(key, paint((AGENT_STYLE[agent] && AGENT_STYLE[agent].color) || NO_AGENT_SHIRT, { roughness: 0.7 }));
    return shirts.get(key);
  }

  // The map for a question: scenery and the place names. People come and go on it in syncPeople. With keep (the
  // next level of the same hazard, same places) only the scenery changes: everyone stays where they stand and
  // walks on from there, instead of the map starting over.
  function buildStage(data, keep = false) {
    if (keep) {
      if (stepping) endReplay(false);
      scenery.traverse((o) => { if (o.isMesh) o.geometry.dispose(); });
      scene.remove(scenery);
      scenery = null;
      for (const z of zones) z.label.remove();
      zones = [];
    } else {
      clear();
      zoom = 1;
      panX = 0;
      panY = 0;
    }
    const n = data.places.length;
    span = n * PAD_W + (n - 1) * GAP;
    xOf = new Map();
    data.places.forEach((p, i) => xOf.set(p.choice_id, -span / 2 + PAD_W / 2 + i * (PAD_W + GAP)));
    const built = buildScenery({
      places: data.places, xOf, span, padW: PAD_W, padD: PAD_D, questionId: data.question_id,
      colours: data.places.map((_, i) => PLACE_COLOURS[i % PLACE_COLOURS.length]),
    });
    scenery = built.group;
    skyItems = built.skyItems;
    scene.add(scenery);
    if (scene.background) scene.background.dispose();
    scene.background = skyTexture(built.sky);
    sun.color.set(built.sunColor);
    sun.intensity = built.sunIntensity;
    const reach = span / 2 + 4;
    Object.assign(sun.shadow.camera, { left: -reach, right: reach, top: reach, bottom: -reach, near: 1, far: 60 });
    sun.shadow.camera.updateProjectionMatrix();
    data.places.forEach((p, i) => {
      const label = el("div", "walk-place");
      label.dataset.c = String(i + 1);
      const count = el("strong", "", "0");
      label.append(el("span", "", shortLabel(p.label)), count);
      overlay.appendChild(label);
      zones.push({ id: p.choice_id, x: xOf.get(p.choice_id), label, count });
    });
    if (keep) return;
    shownAt = performance.now();
    stepping = false;
    stepOrder = [];
    stepAt = -1;
    caption.hidden = true;
    ring.visible = false;
  }

  // Everyone on the map as the data says. The first time, all of them set off together; after that (answers coming
  // in live) only those who are new or changed their answer walk, and the rest shuffle into their new spots.
  function syncPeople(data, first) {
    window.clearInterval(bubbleTimer);  // bubbles are rebuilt below and start again once everyone has arrived
    const clock = performance.now() - shownAt;
    const byFrom = new Map();
    const byTo = new Map();
    for (const p of data.people) {
      if (!byFrom.has(p.from_place)) byFrom.set(p.from_place, []);
      byFrom.get(p.from_place).push(p);
      if (!byTo.has(p.to_place)) byTo.set(p.to_place, []);
      byTo.get(p.to_place).push(p);
    }
    const spot = (groups, placeId, person) => {
      const list = groups.get(placeId);
      const [dx, dz] = slot(list.indexOf(person), list.length);
      return new THREE.Vector3((xOf.get(placeId) ?? 0) + dx, FLOOR, dz);
    };

    // Gone (answer cleared, or left): off the map.
    const keys = new Set(data.people.map((p) => p.key));
    for (const [key, p] of byKey) {
      if (keys.has(key)) continue;
      dispose(p.char, p.shirt);
      world.remove(p.char);
      if (p.name) p.name.remove();
      if (p.bubble) p.bubble.remove();
      byKey.delete(key);
    }

    // A hazard's first level (heat1, flood1) has no level before it. Older servers do not send first_level.
    const firstLevel = data.first_level ?? /_(heat|flood)1$/.test(data.question_id || "");
    const walkers = data.people.filter((p) => p.from_place !== p.to_place && (first || !byKey.has(p.key))).length;
    const stagger = Math.min(STAGGER_MS, SET_OFF_MS / Math.max(1, walkers));
    const setOff = first ? START_MS : clock + 150;
    let order = 0;
    for (const p of data.people) {
      const moved = p.from_place !== p.to_place;
      const to = spot(byTo, p.to_place, p);
      const look = `${p.avatar}|${p.agent}`;
      let person = byKey.get(p.key);
      if (person && person.look !== look) {
        dispose(person.char, person.shirt);
        world.remove(person.char);
        person = null;
      }
      if (!person) {
        const shirt = shirtFor(p.agent);
        const char = buildCharacter(p.avatar, shirt, { simple: true });
        char.scale.setScalar(SCALE);
        char.traverse((o) => { if (o.isMesh) o.castShadow = true; });
        // Those who stay stand in their final spot from the start; the others walk from where they were before.
        const from = moved ? spot(byFrom, p.from_place, p) : to.clone();
        char.position.copy(from);
        world.add(char);
        person = {
          key: p.key, look, char, shirt, from, to, place: p.to_place, startPlace: moved ? p.from_place : p.to_place,
          arrived: !moved, startAt: setOff + (moved ? order++ : 0) * stagger, dur: 0,
          armL: char.getObjectByName("armL"), armR: char.getObjectByName("armR"),
        };
        byKey.set(p.key, person);
      } else if (person.to.distanceTo(to) > 0.01) {
        // Changed answer, or others came and went: walk from where they stand now to the new spot.
        person.startPlace = person.arrived ? person.place : person.startPlace;
        person.from = person.char.position.clone();
        person.from.y = FLOOR;
        person.to = to;
        person.place = p.to_place;
        person.arrived = false;
        person.startAt = clock + 100;
      }
      person.to = to;
      person.place = p.to_place;
      person.moved = moved;
      person.info = p;
      person.prevSpot = spot(byFrom, p.from_place, p);
      person.toSpot = to;  // where they stood at the previous level, for the replay
      if (!person.arrived) person.dur = Math.min(3500, Math.max(700, (person.from.distanceTo(person.to) / SPEED) * 1000));  // far walks go faster

      // Name and where they came from under the feet, why they moved over the head: rebuilt each time, since how
      // crowded a place is decides whether names fit.
      if (person.name) person.name.remove();
      if (person.bubble) person.bubble.remove();
      person.name = null;
      person.bubble = null;
      const crowded = byTo.get(p.to_place).length > CROWD;
      if (p.nickname && data.people.length <= NAMES_UP_TO && (!crowded || moved)) {
        const name = el("div", "walk-name");
        name.append(el("b", "", p.nickname));
        if (p.answered === false) {
          name.classList.add("not-yet");
          name.append(el("span", "walk-from stayed", "ยังไม่ตอบ"));
        } else if (p.pending) {
          name.append(el("span", "walk-from pending", "กำลังบอกเหตุผล…"));
        } else if (!firstLevel) {
          const from = data.places.find((q) => q.choice_id === p.from_place);
          const where = el("span", moved ? "walk-from" : "walk-from stayed", moved ? fromLabel(from ? from.label : "") : "ที่เดิม");
          if (moved && from) where.dataset.c = String(data.places.indexOf(from) + 1);
          name.append(where);
        }
        overlay.appendChild(name);
        person.name = name;
      }
      const reasons = reasonsOf(p);
      if (reasons.length) {
        person.bubble = el("div", "walk-bubble", reasons.join(" · "));
        overlay.appendChild(person.bubble);
      }
    }
    people = [...byKey.values()];
    if (hovered && !people.includes(hovered)) hovered = null;
    drawTip();
    stageInfo = { places: data.places, firstLevel };
    if (stepping) endReplay(false);  // answers changed under the replay: show everyone as they are now
    bubblesStarted = false;  // bubbles start again once everyone has arrived
    refreshReplay();
  }

  // Point at (or tap) a character: who they are and every reason they gave, over their head.
  const reasonsOf = (p) => (p.reasons && p.reasons.length ? p.reasons : p.reason ? [p.reason] : []);
  const tip = el("div", "walk-tip");
  tip.hidden = true;
  tip.setAttribute("role", "status");
  let hovered = null;
  const raycaster = new THREE.Raycaster();
  const pointerNdc = new THREE.Vector2();

  function personAt(clientX, clientY) {
    const r = renderer.domElement.getBoundingClientRect();
    if (!r.width || !r.height) return null;
    pointerNdc.set(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1);
    raycaster.setFromCamera(pointerNdc, camera);
    const owner = new Map(people.map((p) => [p.char, p]));
    const hit = raycaster.intersectObjects(people.map((p) => p.char), true)[0];
    for (let o = hit && hit.object; o; o = o.parent) if (owner.has(o)) return owner.get(o);
    return null;
  }

  function drawTip() {
    tip.hidden = !hovered;
    root.classList.toggle("pointing", Boolean(hovered));
    for (const p of people) if (p.bubble) p.bubble.classList.toggle("covered", p === hovered);
    if (!hovered) return;
    const info = hovered.info || {};
    const reasons = reasonsOf(info);
    tip.replaceChildren(el("b", "", info.nickname || "ไม่ระบุชื่อ"));
    const here = stageInfo.places.find((q) => q.choice_id === info.to_place);
    if (here) tip.appendChild(el("span", "walk-tip-place", shortLabel(here.label)));
    if (info.answered === false) tip.appendChild(el("p", "walk-tip-none", "ยังไม่ตอบข้อนี้"));
    else if (info.pending) tip.appendChild(el("p", "walk-tip-none", "กำลังบอกเหตุผล…"));
    else if (!reasons.length) tip.appendChild(el("p", "walk-tip-none", "ไม่ใส่เหตุผล"));
    else {
      const list = el("ul", "");
      for (const r of reasons) list.appendChild(el("li", "", r));
      tip.appendChild(list);
    }
    updateOverlay();
  }

  function setHover(p) {
    if (p === hovered) return;
    hovered = p;
    drawTip();
  }

  // Replay, after the question is locked: everyone back where they were at the previous level, then one person at
  // a time (next / previous, on screen or with the arrow keys or a presenter clicker) walks to where they chose,
  // with who they are, where from and why in a caption.
  let replayable = false;
  let stepping = false;
  let stepOrder = [];
  let stepAt = -1;
  let stageInfo = { places: [], firstLevel: false };
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.55, 0.78, 40), new THREE.MeshBasicMaterial({ color: "#e8590c" }));
  ring.rotation.x = -Math.PI / 2;
  ring.visible = false;
  scene.add(ring);
  const caption = el("div", "walk-caption");
  caption.hidden = true;
  const replayBar = el("div", "walk-replay");
  const replayButton = (text, label, action) => {
    const b = el("button", "", text);
    b.type = "button";
    b.setAttribute("aria-label", label);
    b.addEventListener("click", action);
    replayBar.appendChild(b);
    return b;
  };
  const startBtn = replayButton("ดูทีละคน", "ย้อนดูทีละคน", () => startReplay());
  const prevBtn = replayButton("‹ ก่อนหน้า", "คนก่อนหน้า", () => stepBack());
  const nextBtn = replayButton("ถัดไป ›", "คนถัดไป", () => stepNext());
  const allBtn = replayButton("ดูทั้งหมด", "ให้ทุกคนเดินไปพร้อมกัน", () => endReplay(true));
  nextBtn.classList.add("primary");

  const placeName = (id) => {
    const p = stageInfo.places.find((q) => q.choice_id === id);
    return p ? shortLabel(p.label) : "";
  };

  function refreshReplay() {
    const can = replayable && people.length > 0;
    replayBar.hidden = !can;
    startBtn.hidden = stepping;
    for (const b of [prevBtn, nextBtn, allBtn]) b.hidden = !stepping;
    prevBtn.disabled = stepAt < 0;
    nextBtn.disabled = stepAt >= stepOrder.length - 1;
  }

  function showCaption() {
    const p = stepOrder[stepAt];
    caption.hidden = !p;
    ring.visible = Boolean(p);
    for (const q of people) if (q.bubble) q.bubble.classList.toggle("on", q === p);
    // Names: the one walking now stands out; "from" lines show only for those already shown.
    const shown = new Set(stepOrder.slice(0, stepAt + 1));
    for (const q of people) {
      if (!q.name) continue;
      q.name.classList.toggle("current", q === p);
      q.name.classList.toggle("done", !stepping || shown.has(q));
    }
    root.classList.toggle("stepping", stepping);
    if (!p) return;
    const info = p.info;
    const style = AGENT_STYLE[info.agent];
    const head = el("div", "walk-caption-head");
    const who = el("strong", "", info.nickname || "ไม่ระบุชื่อ");
    head.append(el("span", "walk-caption-n", `${stepAt + 1} / ${stepOrder.length}`), who);
    if (style) {
      const chip = el("span", "walk-caption-agent", `Agent ${style.n}`);
      chip.style.background = style.color;
      head.appendChild(chip);
    }
    let move;
    if (stageInfo.firstLevel) move = `เลือก${placeName(info.to_place)}`;
    else if (info.from_place !== info.to_place) move = `${placeName(info.from_place)} → ${placeName(info.to_place)}`;
    else move = `อยู่ที่เดิม · ${placeName(info.to_place)}`;
    head.appendChild(el("span", "walk-caption-move", move));
    if (info.reason) head.appendChild(el("span", "walk-caption-why", `“${info.reason}”`));
    caption.replaceChildren(head);
  }

  function walk(p, target, delay = 0) {
    p.held = false;
    p.from = p.char.position.clone();
    p.from.y = FLOOR;
    p.to = target.clone();
    p.arrived = false;
    p.startAt = performance.now() - shownAt + delay;
    p.dur = Math.min(3500, Math.max(700, (p.from.distanceTo(p.to) / SPEED) * 1000));
    if (!frame) frame = requestAnimationFrame(tick);
  }

  function startReplay() {
    if (!replayable || !people.length) return;
    const index = (id) => stageInfo.places.findIndex((q) => q.choice_id === id);
    // Those who moved first, by where they went, then those who stayed.
    stepOrder = people.filter((p) => p.info.answered !== false).sort((a, b) => {
      const ma = a.info.from_place !== a.info.to_place ? 0 : 1;
      const mb = b.info.from_place !== b.info.to_place ? 0 : 1;
      return ma - mb || index(a.info.to_place) - index(b.info.to_place) || index(a.info.from_place) - index(b.info.from_place);
    });
    window.clearInterval(bubbleTimer);
    bubblesStarted = true;  // the replay shows one bubble at a time
    for (const p of people) {
      p.char.position.copy(p.prevSpot);
      p.char.rotation.y = 0;
      p.held = true;
      p.arrived = false;
      p.startPlace = p.info.from_place;
      p.place = p.info.to_place;
    }
    stepping = true;
    stepAt = -1;
    showCaption();
    refreshReplay();
    redrawView();
  }

  function stepNext() {
    if (!stepping) {
      startReplay();
      return;
    }
    if (stepAt >= stepOrder.length - 1) return;
    stepAt += 1;
    const p = stepOrder[stepAt];
    walk(p, p.toSpot || p.to);
    showCaption();
    refreshReplay();
  }

  function stepBack() {
    if (!stepping || stepAt < 0) return;
    const p = stepOrder[stepAt];
    p.char.position.copy(p.prevSpot);
    p.char.rotation.y = 0;
    p.held = true;
    p.arrived = false;
    stepAt -= 1;
    showCaption();
    refreshReplay();
    redrawView();
  }

  // Everyone not shown yet walks now, and the screen goes back to its usual look.
  function endReplay(animate) {
    if (!stepping) return;
    stepping = false;
    let order = 0;
    for (const p of people) {
      if (!p.held) continue;
      if (animate) walk(p, p.toSpot || p.to, order++ * 60);
      else {
        p.held = false;
        p.char.position.copy(p.toSpot || p.to);
        p.arrived = true;
      }
    }
    stepOrder = [];
    stepAt = -1;
    showCaption();
    bubblesStarted = false;
    refreshReplay();
    if (!frame) frame = requestAnimationFrame(tick);
  }

  document.addEventListener("keydown", (e) => {
    if (!root.isConnected || !replayable || e.target.closest("input, textarea, select")) return;
    if (["ArrowRight", "PageDown", " "].includes(e.key)) stepNext();
    else if (["ArrowLeft", "PageUp"].includes(e.key)) stepBack();
    else if (["Escape", "End"].includes(e.key)) endReplay(true);
    else return;
    e.preventDefault();
  });

  function updateOverlay() {
    for (const z of zones) {
      place(z.label, z.x, 3.7, -PAD_D / 2 + 0.95);
      const here = people.filter((p) => p.info && p.info.answered !== false && (p.arrived ? p.place : p.startPlace) === z.id).length;
      z.count.textContent = String(here);
    }
    for (const p of people) {
      if (p.name) place(p.name, p.char.position.x, -0.05, p.char.position.z + 0.25);
      if (p.bubble) place(p.bubble, p.char.position.x, 2.5 * SCALE + 0.15, p.char.position.z);
    }
    if (hovered) place(tip, hovered.char.position.x, 2.5 * SCALE + 0.15, hovered.char.position.z);
    const current = stepping ? stepOrder[stepAt] : null;
    if (current) ring.position.set(current.char.position.x, FLOOR + 0.015, current.char.position.z);
  }

  // Bubbles a few at a time, taken across the places in turn so they do not pile up in one spot.
  function showBubbles() {
    const talking = people.filter((p) => p.bubble);
    const byPlace = new Map();
    for (const p of talking) {
      if (!byPlace.has(p.place)) byPlace.set(p.place, []);
      byPlace.get(p.place).push(p);
    }
    const rounds = Math.max(1, ...[...byPlace.values()].map((list) => list.length));
    const turn = () => {
      const now = new Set([...byPlace.values()].map((list) => list[bubbleRound % list.length]));
      for (const p of talking) if (p.bubble) p.bubble.classList.toggle("on", now.has(p));
      bubbleRound += 1;
    };
    window.clearInterval(bubbleTimer);
    bubbleRound = 0;
    turn();
    if (rounds > 1) bubbleTimer = window.setInterval(turn, BUBBLE_MS);
  }

  function tick(now) {
    frame = 0;
    if (!root.isConnected) return;  // off screen: pick up again from show()
    const t = now - shownAt;
    let moving = false;
    for (const p of people) {
      if (p.arrived || p.held) continue;
      const k = (t - p.startAt) / p.dur;
      if (k <= 0) {
        moving = true;
        continue;
      }
      if (k >= 1) {
        p.char.position.copy(p.to);
        p.char.rotation.y = 0;
        if (p.armL) p.armL.rotation.x = 0;
        if (p.armR) p.armR.rotation.x = 0;
        p.arrived = true;
        continue;
      }
      moving = true;
      const e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      p.char.position.lerpVectors(p.from, p.to, e);
      p.char.position.y = FLOOR + Math.abs(Math.sin(k * p.dur * 0.012)) * 0.12;
      p.char.rotation.y = Math.atan2(p.to.x - p.from.x, p.to.z - p.from.z);
      const swing = Math.sin(k * p.dur * 0.012) * 0.7;
      if (p.armL) p.armL.rotation.x = swing;
      if (p.armR) p.armR.rotation.x = -swing;
    }
    renderer.render(scene, camera);
    updateOverlay();
    if (moving) {
      frame = requestAnimationFrame(tick);
    } else if (!bubblesStarted) {
      bubblesStarted = true;
      showBubbles();
    }
  }

  function redraw() {
    if (!fitCamera()) return;
    renderer.render(scene, camera);
    updateOverlay();
  }

  // Wheel or pinch to zoom, drag to move around, double click (or the reset button) for the whole map again.
  root.addEventListener("wheel", (e) => {
    e.preventDefault();
    const r = root.getBoundingClientRect();
    zoomAt(e.clientX - r.left, e.clientY - r.top, zoom * Math.exp(-e.deltaY * 0.0015));
  }, { passive: false });
  const pointers = new Map();
  let pinch = 0;
  let downAt = null;  // where a press started: a press that hardly moves is a tap on a character
  root.addEventListener("pointerdown", (e) => {
    if (e.target.closest(".walk-zoom, .walk-replay")) return;
    root.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, [e.clientX, e.clientY]);
    downAt = pointers.size === 1 ? [e.clientX, e.clientY] : null;
    pinch = 0;
  });
  root.addEventListener("pointermove", (e) => {
    const last = pointers.get(e.pointerId);
    if (!last) {
      if (e.pointerType === "mouse" && !e.target.closest(".walk-zoom, .walk-replay")) setHover(personAt(e.clientX, e.clientY));
      return;
    }
    pointers.set(e.pointerId, [e.clientX, e.clientY]);
    if (pointers.size === 2) {
      const [[ax, ay], [bx, by]] = [...pointers.values()];
      const d = Math.hypot(ax - bx, ay - by);
      const r = root.getBoundingClientRect();
      if (pinch) zoomAt((ax + bx) / 2 - r.left, (ay + by) / 2 - r.top, zoom * (d / pinch));
      pinch = d;
      return;
    }
    panX -= e.clientX - last[0];
    panY -= e.clientY - last[1];
    redrawView();
  });
  const release = (e) => {
    pointers.delete(e.pointerId);
    pinch = 0;
    if (e.type === "pointerup" && downAt && Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) < 6) {
      const p = personAt(e.clientX, e.clientY);
      setHover(p === hovered && e.pointerType !== "mouse" ? null : p);  // tap again to close
    }
    downAt = null;
  };
  root.addEventListener("pointerleave", (e) => {
    if (e.pointerType === "mouse" && !pointers.size) setHover(null);
  });
  root.addEventListener("pointerup", release);
  root.addEventListener("pointercancel", release);
  const resetView = () => {
    zoom = 1;
    panX = 0;
    panY = 0;
    redrawView();
  };
  root.addEventListener("dblclick", (e) => {
    if (!e.target.closest(".walk-zoom, .walk-replay")) resetView();
  });
  const controls = el("div", "walk-zoom");
  const button = (text, label, action) => {
    const b = el("button", "", text);
    b.type = "button";
    b.setAttribute("aria-label", label);
    b.addEventListener("click", action);
    controls.appendChild(b);
    return b;
  };
  const centre = () => [root.clientWidth / 2, root.clientHeight / 2];
  button("+", "ซูมเข้า", () => zoomAt(...centre(), zoom * 1.5));
  button("−", "ซูมออก", () => zoomAt(...centre(), zoom / 1.5));
  button("ทั้งหมด", "ดูทั้งแผนที่", resetView).classList.add("walk-zoom-all");
  root.appendChild(controls);
  overlay.after(tip);
  root.append(caption, replayBar);

  new ResizeObserver(() => {
    if (!frame) redraw();
  }).observe(root);

  // The map draws only when something changes. The browser may take its GPU context back while the tab sits in the
  // background or the machine sleeps, which leaves the canvas blank: draw again once the context is restored and
  // whenever the tab is shown again. A context the browser never gives back: reload the page (it rebuilds from the
  // server) rather than leave the room looking at an empty map.
  const canvas = renderer.domElement;
  const contextLost = () => renderer.getContext().isContextLost();
  canvas.addEventListener("webglcontextlost", (e) => e.preventDefault());  // asks the browser to restore it
  canvas.addEventListener("webglcontextrestored", () => {
    if (root.isConnected && !frame) redraw();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden || !root.isConnected) return;
    if (!frame) redraw();
    if (contextLost()) window.setTimeout(() => { if (contextLost() && !document.hidden) window.location.reload(); }, 4000);
  });

  return {
    element: root,
    // After the question is locked the room can replay it person by person.
    setReplayable(on) {
      if (replayable === on) return;
      replayable = on;
      if (!on) endReplay(false);
      refreshReplay();
    },
    // Same data again (the screen re-renders on every update): keep going where it was instead of replaying.
    show(data) {
      const next = JSON.stringify(data);
      if (next !== signature) {
        signature = next;
        const key = JSON.stringify([data.question_id, data.places.map((p) => p.choice_id)]);
        const changed = key !== stageKey;
        // Next level of the same hazard (same places, not a first level): the characters stay and walk on.
        const firstLevel = data.first_level ?? /_(heat|flood)1$/.test(data.question_id || "");
        const placesKey = JSON.stringify(data.places.map((p) => p.choice_id));
        const keep = changed && !firstLevel && scenery !== null && placesKey === stagePlaces && byKey.size > 0;
        const fresh = changed && !keep;
        if (changed) {
          stageKey = key;
          stagePlaces = placesKey;
          buildStage(data, keep);
        }
        syncPeople(data, fresh);
      }
      fitCamera();
      if (!frame) frame = requestAnimationFrame(tick);
    },
  };
}
