// Thank-you moment when the session ends, on the big screen and on phones: the words rise in over a soft veil while
// paper bits in the places' colours burst up from both lower corners and drift down. Tap or click to close early;
// with reduced motion only the words fade in.
(() => {
  const COLOURS = ["#0072b2", "#e69f00", "#009e73", "#cc79a7", "#56b4e9", "#f0e442", "#d55e00"];
  const BURST_MS = 4200;

  function confetti(canvas) {
    const ctx = canvas.getContext("2d");
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const resize = () => {
      canvas.width = canvas.clientWidth * dpr;
      canvas.height = canvas.clientHeight * dpr;
    };
    resize();
    window.addEventListener("resize", resize);
    const w = () => canvas.width / dpr;
    const h = () => canvas.height / dpr;
    const small = w() < 600;
    const count = small ? 90 : 220;
    const bits = [];
    for (let i = 0; i < count; i += 1) {
      const left = i % 2 === 0;
      const angle = (left ? -1 : 1) * (0.25 + Math.random() * 0.45);  // from straight up towards the middle
      const speed = (small ? 9 : 15) + Math.random() * (small ? 7 : 11);
      bits.push({
        x: left ? w() * 0.04 : w() * 0.96,
        y: h() + 10,
        vx: -Math.sin(angle) * speed,
        vy: -Math.cos(angle) * speed,
        size: (small ? 6 : 9) + Math.random() * (small ? 6 : 9),
        colour: COLOURS[i % COLOURS.length],
        shape: i % 3,  // 0 strip, 1 round, 2 leaf
        spin: Math.random() * Math.PI,
        vspin: (Math.random() - 0.5) * 0.3,
        sway: Math.random() * Math.PI * 2,
        delay: Math.random() * 500,
      });
    }
    const start = performance.now();
    let frame = 0;
    const draw = (now) => {
      const t = now - start;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w(), h());
      let alive = false;
      for (const b of bits) {
        if (t < b.delay) {
          alive = true;
          continue;
        }
        b.vy += 0.28;                 // gravity
        b.vx *= 0.985;                // air
        b.vy = Math.min(b.vy, 3.2);   // paper falls slowly
        b.sway += 0.06;
        b.x += b.vx + Math.sin(b.sway) * 0.8;
        b.y += b.vy;
        b.spin += b.vspin;
        if (b.y < h() + 40) alive = true;
        const fade = t > BURST_MS ? Math.max(0, 1 - (t - BURST_MS) / 1200) : 1;
        ctx.save();
        ctx.globalAlpha = fade;
        ctx.translate(b.x, b.y);
        ctx.rotate(b.spin);
        ctx.scale(1, Math.abs(Math.cos(b.sway)) * 0.7 + 0.3);  // turning over in the air
        ctx.fillStyle = b.colour;
        if (b.shape === 0) ctx.fillRect(-b.size / 2, -b.size / 5, b.size, b.size / 2.5);
        else if (b.shape === 1) {
          ctx.beginPath();
          ctx.arc(0, 0, b.size / 3, 0, Math.PI * 2);
          ctx.fill();
        } else {
          ctx.beginPath();
          ctx.ellipse(0, 0, b.size / 2, b.size / 4.5, 0, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      }
      if (alive && t < BURST_MS + 1300) frame = requestAnimationFrame(draw);
      else ctx.clearRect(0, 0, w(), h());
    };
    frame = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", resize);
    };
  }

  // title, sub: the words; stay: how long before it fades by itself (ms), 0 to stay until tapped.
  function show({ title, sub = "", stay = 7000, logo = "/assets/brand/baan-yu-yen-logo.webp" }) {
    if (document.querySelector(".thanks")) return;
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const root = document.createElement("div");
    root.className = "thanks";
    root.setAttribute("role", "status");
    const canvas = document.createElement("canvas");
    canvas.className = "thanks-confetti";
    canvas.setAttribute("aria-hidden", "true");
    const card = document.createElement("div");
    card.className = "thanks-card";
    if (logo) {
      const img = document.createElement("img");
      img.src = logo;
      img.alt = "";
      img.className = "thanks-logo";
      card.appendChild(img);
    }
    const h = document.createElement("h2");
    h.textContent = title;
    card.appendChild(h);
    if (sub) {
      const p = document.createElement("p");
      p.textContent = sub;
      card.appendChild(p);
    }
    const hint = document.createElement("span");
    hint.className = "thanks-hint";
    hint.textContent = "แตะเพื่อปิด";
    card.appendChild(hint);
    root.append(canvas, card);
    document.body.appendChild(root);
    requestAnimationFrame(() => root.classList.add("in"));
    const stop = calm ? () => {} : confetti(canvas);
    let timer = 0;
    const close = () => {
      window.clearTimeout(timer);
      root.classList.remove("in");
      root.classList.add("out");
      window.setTimeout(() => {
        stop();
        root.remove();
      }, 600);
    };
    root.addEventListener("click", close);
    if (stay) timer = window.setTimeout(close, stay);
  }

  window.Thanks = { show };
})();
