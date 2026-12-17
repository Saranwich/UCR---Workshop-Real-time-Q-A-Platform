// The little neighbourhood the characters walk around in: grass, a path joining the places, a building or garden
// for each place, trees and lamps around them, and the hazard of the question (a hot sun, or flood water that rises
// with the level). Everything is built from simple shapes; nothing here moves.
import * as THREE from "/assets/vendor/three/three.module.min.js";

const mats = new Map();
// One material per colour and look, shared by every shape that uses it.
function paint(color, extra = {}) {
  const key = `${color}|${JSON.stringify(extra)}`;
  if (!mats.has(key)) mats.set(key, new THREE.MeshStandardMaterial({ color, roughness: 0.85, metalness: 0, ...extra }));
  return mats.get(key);
}

function add(parent, geometry, material, x = 0, y = 0, z = 0, { cast = true, receive = true } = {}) {
  const m = new THREE.Mesh(geometry, material);
  m.position.set(x, y, z);
  m.castShadow = cast;
  m.receiveShadow = receive;
  parent.add(m);
  return m;
}

const boxAt = (parent, w, h, d, material, x, y, z, opts) => add(parent, new THREE.BoxGeometry(w, h, d), material, x, y, z, opts);

// A rounded slab lying on the ground, top at y = h.
function slab(w, d, h, r) {
  const s = new THREE.Shape();
  const x = -w / 2;
  const y = -d / 2;
  s.moveTo(x + r, y);
  s.lineTo(x + w - r, y);
  s.quadraticCurveTo(x + w, y, x + w, y + r);
  s.lineTo(x + w, y + d - r);
  s.quadraticCurveTo(x + w, y + d, x + w - r, y + d);
  s.lineTo(x + r, y + d);
  s.quadraticCurveTo(x, y + d, x, y + d - r);
  s.lineTo(x, y + r);
  s.quadraticCurveTo(x, y, x + r, y);
  const g = new THREE.ExtrudeGeometry(s, { depth: h, bevelEnabled: true, bevelSize: 0.05, bevelThickness: 0.04, bevelSegments: 2, curveSegments: 8 });
  g.rotateX(-Math.PI / 2);
  return g;
}

// A pitched roof over a w x d box, ridge along x.
function gable(w, d, h) {
  const s = new THREE.Shape();
  s.moveTo(-d / 2, 0);
  s.lineTo(d / 2, 0);
  s.lineTo(0, h);
  s.lineTo(-d / 2, 0);
  const g = new THREE.ExtrudeGeometry(s, { depth: w, bevelEnabled: false });
  g.translate(0, 0, -w / 2);
  g.rotateY(Math.PI / 2);
  return g;
}

function tree(parent, x, z, s = 1, leaf = "#5f9e5a") {
  add(parent, new THREE.CylinderGeometry(0.09 * s, 0.13 * s, 0.9 * s, 8), paint("#8a5a36"), x, 0.45 * s, z);
  add(parent, new THREE.IcosahedronGeometry(0.62 * s, 1), paint(leaf, { flatShading: true }), x, 1.25 * s, z);
  add(parent, new THREE.IcosahedronGeometry(0.42 * s, 1), paint(leaf, { flatShading: true }), x + 0.28 * s, 1.55 * s, z + 0.1 * s);
}

function bush(parent, x, z, s = 1) {
  add(parent, new THREE.IcosahedronGeometry(0.32 * s, 1), paint("#6fae63", { flatShading: true }), x, 0.22 * s, z).scale.set(1.3, 0.8, 1);
}

function flowers(parent, x, z, colours = ["#f28aa0", "#f6c945", "#ffffff"]) {
  colours.forEach((c, i) => {
    const a = (i / colours.length) * Math.PI * 2;
    add(parent, new THREE.SphereGeometry(0.07, 8, 6), paint(c), x + Math.cos(a) * 0.16, 0.12, z + Math.sin(a) * 0.16, { cast: false });
  });
}

function lamp(parent, x, z) {
  add(parent, new THREE.CylinderGeometry(0.04, 0.05, 1.5, 8), paint("#4c5660"), x, 0.75, z);
  add(parent, new THREE.SphereGeometry(0.12, 12, 8), paint("#fff3c4", { emissive: "#ffe9a0", emissiveIntensity: 0.6 }), x, 1.55, z);
}

function windowAt(parent, x, y, z, w = 0.42, h = 0.38) {
  boxAt(parent, w + 0.08, h + 0.08, 0.04, paint("#ffffff"), x, y, z, { cast: false });
  boxAt(parent, w, h, 0.05, paint("#9fd0ec", { roughness: 0.3 }), x, y, z + 0.01, { cast: false });
}

// What stands at the back of each place.
function house(g, accent) {
  boxAt(g, 2.4, 1.5, 1.8, paint("#f7f1e6"), 0, 0.75, 0);
  add(g, gable(2.7, 2.1, 1.0), paint(accent, { flatShading: true }), 0, 1.5, 0);
  boxAt(g, 0.3, 0.6, 0.3, paint("#b0675b"), 0.75, 2.05, -0.2);  // chimney
  boxAt(g, 0.5, 0.85, 0.06, paint("#8a5a36"), 0, 0.43, 0.92);
  windowAt(g, -0.75, 0.9, 0.92);
  windowAt(g, 0.75, 0.9, 0.92);
  for (let i = -3; i <= 3; i += 1) boxAt(g, 0.07, 0.4, 0.07, paint("#ffffff"), i * 0.45, 0.2, 1.55, { cast: false });
  boxAt(g, 2.8, 0.06, 0.05, paint("#ffffff"), 0, 0.32, 1.55, { cast: false });
}

function park(g, accent) {
  tree(g, -2.0, -0.1, 1.15);
  tree(g, 2.1, 0.1, 1.0, "#4f9150");
  tree(g, -0.9, -0.5, 0.8, "#6aa864");
  add(g, new THREE.CylinderGeometry(0.75, 0.75, 0.05, 28), paint("#7cc3e6", { roughness: 0.2 }), 1.0, 0.03, 0.6, { cast: false }).scale.set(1.3, 1, 0.8);
  boxAt(g, 1.3, 0.08, 0.42, paint(accent), 0.2, 0.42, 0.35);  // bench
  boxAt(g, 1.3, 0.36, 0.07, paint(accent), 0.2, 0.68, 0.15);
  for (const x of [-0.35, 0.75]) boxAt(g, 0.07, 0.42, 0.36, paint("#4c5660"), x, 0.21, 0.35);
  flowers(g, -2.4, 1.0);
  flowers(g, 2.5, 1.1, ["#c77dd9", "#ffffff", "#f6c945"]);
}

function centre(g, accent) {
  boxAt(g, 3.4, 1.9, 1.9, paint("#f4f0e8"), 0, 0.95, 0);
  boxAt(g, 3.6, 0.22, 2.1, paint(accent), 0, 1.98, 0);
  boxAt(g, 3.6, 0.1, 0.5, paint(accent), 0, 1.15, 1.15);  // awning over the door
  for (const x of [-1.6, 1.6]) boxAt(g, 0.1, 1.1, 0.1, paint("#ffffff"), x, 0.55, 1.35);
  boxAt(g, 0.9, 1.0, 0.06, paint("#a6d8f0", { roughness: 0.3 }), 0, 0.5, 0.96);
  for (const x of [-1.15, 1.15]) windowAt(g, x, 1.0, 0.96, 0.6, 0.45);
  boxAt(g, 0.5, 0.35, 0.3, paint("#d9dee2"), -1.1, 2.27, -0.3);  // air conditioner on the roof
  add(g, new THREE.CylinderGeometry(0.035, 0.035, 1.3, 8), paint("#7c858c"), 1.4, 2.7, 0);
  boxAt(g, 0.6, 0.38, 0.03, paint(accent), 1.72, 3.15, 0);
}

function shop(g, accent) {
  boxAt(g, 2.8, 1.7, 1.6, paint("#eef0f2"), -0.3, 0.85, 0);
  for (let i = 0; i < 7; i += 1) {
    boxAt(g, 0.4, 0.08, 0.7, paint(i % 2 ? "#ffffff" : accent), -1.5 + i * 0.4, 1.3, 1.1).rotation.x = 0.3;
  }
  boxAt(g, 2.2, 0.9, 0.05, paint("#a6d8f0", { roughness: 0.3 }), -0.3, 0.6, 0.81);
  boxAt(g, 1.6, 0.4, 0.06, paint(accent), -0.3, 1.95, 0.81);
  add(g, new THREE.CylinderGeometry(0.06, 0.06, 2.0, 8), paint("#7c858c"), 1.75, 1.0, 0.6);  // signpost
  boxAt(g, 1.1, 0.34, 0.06, paint(accent), 2.1, 1.75, 0.6).rotation.y = -0.25;
  boxAt(g, 1.0, 0.3, 0.06, paint(accent), 1.5, 1.35, 0.6).rotation.y = 0.3;
}

const PROPS = { home: house, park, center: centre, elsewhere: shop };

// Sky things are built at the origin; the view puts them at a spot on the screen above the map (skyItems).
function cloud(colour = "#ffffff") {
  const outer = new THREE.Group();  // the view sets this one's scale
  const g = new THREE.Group();
  outer.add(g);
  const m = new THREE.MeshBasicMaterial({ color: colour });
  for (const [dx, dy, r] of [[0, 0, 0.7], [0.75, -0.12, 0.55], [-0.72, -0.14, 0.5], [0.32, 0.32, 0.5], [-0.3, 0.22, 0.45]]) {
    add(g, new THREE.SphereGeometry(r, 16, 12), m, dx, dy, 0, { cast: false, receive: false });
  }
  g.scale.set(1.25, 0.8, 0.5);
  return outer;
}

function sunDisc(radius, colour, glowColour) {
  const g = new THREE.Group();
  add(g, new THREE.CircleGeometry(radius, 40), new THREE.MeshBasicMaterial({ color: colour }), 0, 0, 0.01, { cast: false, receive: false });
  add(g, new THREE.CircleGeometry(radius * 1.55, 40), new THREE.MeshBasicMaterial({ color: glowColour, transparent: true, opacity: 0.35 }), 0, 0, 0, { cast: false, receive: false });
  add(g, new THREE.CircleGeometry(radius * 2.3, 40), new THREE.MeshBasicMaterial({ color: glowColour, transparent: true, opacity: 0.15 }), 0, 0, -0.01, { cast: false, receive: false });
  return g;
}


// heat1 -> ["heat", 1]; anything else -> [null, 0]
function hazardOf(questionId) {
  const m = /_(heat|flood)(\d)$/.exec(questionId || "");
  return m ? [m[1], Number(m[2])] : [null, 0];
}

export const FLOOR = 0.1;  // top of a place's pad, where people stand
const FLOOD_HEIGHT = [0, 0.04, 0.08, 0.14, 0.19, 0.24];  // water over the grass at each flood level: over the pads from level 3

// Builds the neighbourhood for the given places (in order, centred at x positions) and returns the light setup for
// the hazard: { group, sky: [top, bottom], sunColor, sunIntensity }. The ground is an island with sky around it, so
// the far edge of the frame shows sky, clouds and the sun.
export function buildScenery({ places, xOf, span, padW, padD, colours, questionId }) {
  const group = new THREE.Group();
  const [hazard, level] = hazardOf(questionId);

  const grass = hazard === "heat" ? ["#bfd99a", "#cbd598", "#d6cf94"][Math.min(level, 3) - 1] : "#b9d9a3";
  const islandW = span + 6;
  const islandD = padD + 6.4;
  const islandZ = -0.4;
  add(group, slab(islandW, islandD, 0.7, 1.4), paint("#b38a63"), 0, -0.86, islandZ, { cast: false });
  add(group, slab(islandW + 0.02, islandD + 0.02, 0.1, 1.4), paint(grass), 0, -0.14, islandZ, { cast: false });

  // The path along the front, and a short one into each place.
  const pathZ = padD / 2 + 0.9;
  add(group, new THREE.BoxGeometry(span + 4, 0.04, 1.1), paint("#e9dcc0"), 0, 0.01, pathZ, { cast: false });
  places.forEach((p, i) => {
    const x = xOf.get(p.choice_id);
    add(group, new THREE.BoxGeometry(1.2, 0.04, 0.9), paint("#e9dcc0"), x, 0.012, padD / 2 + 0.2, { cast: false });
    const colour = new THREE.Color(colours[i]);
    const pad = add(group, slab(padW, padD, 0.06, 0.5), paint(`#${colour.clone().lerp(new THREE.Color("#ffffff"), 0.72).getHexString()}`), x, 0, 0, { cast: false });
    pad.position.y = 0;
    const rim = add(group, slab(padW + 0.24, padD + 0.24, 0.02, 0.6), paint(`#${colour.clone().lerp(new THREE.Color("#ffffff"), 0.35).getHexString()}`), x, 0, 0, { cast: false });
    rim.position.y = 0;
    const thing = new THREE.Group();
    (PROPS[p.choice_id] || shop)(thing, colours[i]);
    thing.position.set(x, FLOOR, -padD / 2 + 0.95);
    group.add(thing);
    if (i < places.length - 1) lamp(group, x + padW / 2 + 0.5, pathZ - 0.75);
  });

  // Trees and bushes around the edge, placed the same way every time.
  const edge = span / 2 + 1.6;
  for (const [x, z, s] of [[-edge, -1.5, 1.2], [-edge - 0.4, 1.0, 0.9], [edge, -1.2, 1.1], [edge + 0.3, 1.3, 0.85]]) tree(group, x, z, s);
  for (let x = -span / 2; x <= span / 2; x += 2.3) {
    tree(group, x + 0.6, -padD / 2 - 1.4, 0.75 + ((x * 7) % 3) * 0.12, (Math.round(x) % 2) ? "#5f9e5a" : "#6fae63");
  }
  for (const [x, z] of [[-edge + 0.6, pathZ + 1.2], [edge - 0.4, pathZ + 1.1], [0, pathZ + 1.3]]) bush(group, x, z);

  // [object, where on screen (-1..1 across, up), size]; the view places these once the camera is set.
  const skyItems = [[cloud(), [-0.72, 0.8], 1.3], [cloud(), [-0.18, 0.88], 0.9], [cloud(), [0.34, 0.78], 1.1]];

  let sky = ["#9fd3ef", "#e6f4fb"];
  let sunColor = "#fff6e5";
  let sunIntensity = 2.4;
  if (hazard === "heat") {
    // Hotter levels: a bigger, warmer sun and a hazier sky.
    sky = [["#9fd3ef", "#f4e8cf"], ["#a9d2e6", "#f7ddb5"], ["#b9cfd9", "#f6cf9c"]][Math.min(level, 3) - 1];
    sunColor = ["#fff1d6", "#ffe2b0", "#ffd28c"][Math.min(level, 3) - 1];
    sunIntensity = 2.6 + level * 0.25;
    skyItems.push([sunDisc(1, ["#ffd86b", "#ffc84f", "#ffb43a"][Math.min(level, 3) - 1], "#ffe7a0"), [0.8, 0.74], 0.9 + level * 0.3]);
  } else if (hazard === "flood") {
    sky = [["#a9c9dc", "#e3eef4"], ["#9fbccf", "#dde8ee"], ["#94b0c3", "#d6e1e8"], ["#8aa6ba", "#d0dbe2"], ["#809cb0", "#cbd5dc"]][Math.min(level, 5) - 1];
    sunColor = "#eef3f7";
    sunIntensity = 1.9;
    const water = add(group, new THREE.PlaneGeometry(islandW + 0.3, islandD + 0.3),
      new THREE.MeshStandardMaterial({ color: "#4f9cc9", transparent: true, opacity: 0.55, roughness: 0.15, metalness: 0.1 }),
      0, FLOOD_HEIGHT[Math.min(level, 5)], islandZ, { cast: false });
    water.rotation.x = -Math.PI / 2;
    // Grey clouds, more of them the higher the water; no sun.
    skyItems.length = 0;
    const grey = ["#f2f4f6", "#e3e8ec", "#d6dde2", "#cbd3d9", "#c1cad1"][Math.min(level, 5) - 1];
    [[-0.78, 0.8], [-0.42, 0.88], [-0.05, 0.78], [0.32, 0.86], [0.7, 0.8]].slice(0, 2 + level).forEach((at, i) => {
      skyItems.push([cloud(grey), at, 1.1 + (i % 2) * 0.35]);
    });
  } else {
    skyItems.push([sunDisc(1, "#ffe07a", "#fff1bf"), [0.8, 0.76], 1.0]);
  }
  for (const [obj] of skyItems) group.add(obj);
  return { group, sky, sunColor, sunIntensity, skyItems };
}

// A vertical gradient for the sky behind everything.
export function skyTexture([top, bottom]) {
  const canvas = document.createElement("canvas");
  canvas.width = 2;
  canvas.height = 256;
  const ctx = canvas.getContext("2d");
  const grad = ctx.createLinearGradient(0, 0, 0, 256);
  grad.addColorStop(0, top);
  grad.addColorStop(1, bottom);
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 2, 256);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}
