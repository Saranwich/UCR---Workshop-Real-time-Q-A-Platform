(() => {
  const RECONNECT_DELAY_MS = 2000;
  const pathParts = window.location.pathname.split("/").filter(Boolean);
  // /combined?sessions=<id>,<id>: the end-of-session recap of several groups taken as one room.
  const COMBINED = pathParts[0] === "combined"
    ? (new URLSearchParams(window.location.search).get("sessions") || "").split(",").map((x) => x.trim()).filter(Boolean)
    : null;
  const sessionId = COMBINED ? "" : decodeURIComponent(pathParts[pathParts.length - 1] || "");
  // Where the recap reads from: this session, or the listed sessions together.
  function recapUrl(what, params = {}) {
    const query = new URLSearchParams(params);
    if (COMBINED) {
      query.set("sessions", COMBINED.join(","));
      return `/api/combined/${what}?${query}`;
    }
    const rest = query.toString();
    return `/api/sessions/${encodeURIComponent(sessionId)}/${what}${rest ? `?${rest}` : ""}`;
  }

  const titleEl = document.getElementById("title");
  const participantsCountEl = document.getElementById("participants-count");
  const wsStatusEl = document.getElementById("ws-status");

  const lobbyView = document.getElementById("lobby-view");
  const qrImg = document.getElementById("qr-img");
  const joinUrlEl = document.getElementById("join-url");
  const lobbyCountEl = document.getElementById("lobby-count");
  const lobbyPeopleEl = document.getElementById("lobby-people");

  const questionView = document.getElementById("question-view");
  const qProgressEl = document.getElementById("q-progress");
  const answeredStatEl = document.getElementById("answered-stat");
  const lockBadgeEl = document.getElementById("lock-badge");
  const qTextEl = document.getElementById("q-text");
  const qImgEl = document.getElementById("q-img");
  const resultsContainer = document.getElementById("results-container");

  const endedView = document.getElementById("ended-view");
  // /screen/<id>?view=agents: the recap by agent at any time (updates as questions are locked), not only at the end.
  const AGENT_VIEW = new URLSearchParams(window.location.search).get("view") === "agents";
  let summaryRun = 0;  // newest renderSummary call wins
  let thanked = false;  // the thank-you moment plays once per page
  const sceneView = document.getElementById("scene-view");
  const summaryContainer = document.getElementById("summary-container");

  const joinUrl = `${window.location.origin}/s/${encodeURIComponent(sessionId)}`;
  if (!COMBINED) qrImg.src = `/api/sessions/${encodeURIComponent(sessionId)}/qr.svg`;
  joinUrlEl.textContent = joinUrl;

  let ws = null;
  let reconnectTimer = null;

  // Waiting room: everyone who has joined, by character and name. New people pop in. Phones can change their
  // character before the start without telling the screen, so the list is also read again every few seconds.
  const LOBBY_POLL_MS = 4000;
  let lobbyTimer = null;
  let lobbyFetching = false;
  let lobbyAgain = false;  // a join came in while reading: read once more after
  let lobbyCount = -1;
  let portraitOf = null;  // avatar.js portrait(), once loaded
  const lobbyTiles = new Map();  // person key -> {li, avatar, nickname}

  async function loadLobby() {
    if (COMBINED) return;
    if (lobbyFetching) {
      lobbyAgain = true;
      return;
    }
    lobbyFetching = true;
    try {
      if (!portraitOf) portraitOf = (await import("/assets/avatar.js?v=20261218a")).portrait;
      const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/people`);
      if (res.ok) renderLobby(await res.json());
    } catch (err) {
      console.warn("lobby people", err);
    } finally {
      lobbyFetching = false;
    }
    if (lobbyAgain) {
      lobbyAgain = false;
      loadLobby();
    }
  }

  function renderLobby(people) {
    const first = lobbyTiles.size === 0;
    const seen = new Set();
    people.forEach((person, i) => {
      seen.add(person.key);
      let tile = lobbyTiles.get(person.key);
      if (!tile) {
        const li = document.createElement("li");
        li.className = "lobby-person pop";
        li.style.animationDelay = first ? `${Math.min(i, 30) * 40}ms` : "0ms";
        const img = document.createElement("img");
        img.alt = "";
        const name = document.createElement("span");
        li.append(img, name);
        lobbyPeopleEl.append(li);
        tile = { li, avatar: null, nickname: null };
        lobbyTiles.set(person.key, tile);
      }
      if (tile.avatar !== person.avatar) {
        tile.avatar = person.avatar;
        try {
          tile.li.querySelector("img").src = portraitOf(person.avatar);
        } catch (err) {
          tile.li.querySelector("img").hidden = true;  // no WebGL: names only
        }
      }
      if (tile.nickname !== person.nickname) {
        tile.nickname = person.nickname;
        const name = tile.li.querySelector("span");
        name.textContent = person.nickname || "ไม่ระบุชื่อ";
        name.classList.toggle("unnamed", !person.nickname);
      }
    });
    for (const [key, tile] of lobbyTiles) {
      if (!seen.has(key)) {
        tile.li.remove();
        lobbyTiles.delete(key);
      }
    }
    lobbyPeopleEl.classList.toggle("many", lobbyTiles.size > 20);  // a full room still fits on one screen
  }

  function lobbyActive(on) {
    if (on && !lobbyTimer) {
      loadLobby();
      lobbyTimer = window.setInterval(loadLobby, LOBBY_POLL_MS);
    } else if (!on && lobbyTimer) {
      window.clearInterval(lobbyTimer);
      lobbyTimer = null;
    }
  }

  function showOnly(view) {
    lobbyActive(view === lobbyView && !COMBINED);
    lobbyView.hidden = view !== lobbyView;
    questionView.hidden = view !== questionView;
    endedView.hidden = view !== endedView;
    document.body.classList.toggle("scene-mode", view === sceneView);
    if (view !== sceneView) sceneLink = null;
  }

  // Scene pages are loaded ahead, all at once, and never thrown away, so moving to a scene shows it at once.
  // Links to the same page (same origin and path) share one iframe when that page speaks the dashboard's
  // postMessage protocol (ucr:setState / ucr:state): the scene is switched in place instead of reloading.
  // A page that does not speak it gets one iframe per link.
  const UCR_PARAMS = { room: "room", scope: "scope", page: "page", why: "whyTab", heat: "heatLayer", flood: "floodBy" };
  const UCR_WAIT_MS = 4000;     // how long after loading a page may take to answer ucr:getState
  const pages = new Map();      // origin+path -> { frame, url (link it shows now), speaksUcr, decided, links }
  const ownFrames = new Map();  // full link -> iframe, for pages that do not speak the protocol
  let sceneLink = null;         // the scene on screen now (null when not on a scene)

  const pageKey = (url) => url.origin + url.pathname;

  function makeFrame(href) {
    const frame = document.createElement("iframe");
    frame.className = "scene-frame";
    frame.title = "ฉากจากทีมฉากทัศน์";
    frame.src = href;
    sceneView.append(frame);
    return frame;
  }

  window.addEventListener("message", (ev) => {
    if (!ev.data || ev.data.type !== "ucr:state") return;
    for (const page of pages.values()) {
      if (ev.source === page.frame.contentWindow && !page.speaksUcr) {
        page.speaksUcr = page.decided = true;
        showScene(sceneLink);  // the current scene may be waiting for this page
      }
    }
  });

  function addPage(url) {
    const page = { frame: makeFrame(url.href), url: url.href, speaksUcr: false, decided: false, links: new Set([url.href]) };
    pages.set(pageKey(url), page);
    page.frame.addEventListener("load", () => {
      page.frame.contentWindow.postMessage({ type: "ucr:getState" }, url.origin);
      setTimeout(() => {
        if (page.decided) return;
        page.decided = true;  // no answer: give each of its other links an iframe of its own
        for (const href of page.links) if (href !== page.url && !ownFrames.has(href)) ownFrames.set(href, makeFrame(href));
        showScene(sceneLink);
      }, UCR_WAIT_MS);
    }, { once: true });
  }

  function preload(links) {
    for (const link of links) {
      const url = new URL(link, window.location.origin);
      const page = pages.get(pageKey(url));
      if (!page) {
        addPage(url);
      } else if (!page.links.has(url.href)) {
        page.links.add(url.href);
        if (page.decided && !page.speaksUcr && !ownFrames.has(url.href)) ownFrames.set(url.href, makeFrame(url.href));
      }
    }
  }

  async function loadScenes() {
    const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/scenes`);
    if (res.ok) preload(await res.json());
  }

  function ucrState(url) {
    const state = { type: "ucr:setState" };
    for (const [param, field] of Object.entries(UCR_PARAMS)) {
      const value = url.searchParams.get(param);
      if (value !== null && value !== "") state[field] = /^\d+$/.test(value) ? Number(value) : value;
    }
    if (url.searchParams.has("controls")) state.controls = url.searchParams.get("controls") !== "0";
    return state;
  }

  // The iframe that shows this link, switching a shared page to it when needed.
  function frameFor(href) {
    if (ownFrames.has(href)) return ownFrames.get(href);
    const url = new URL(href);
    preload([href]);
    const page = pages.get(pageKey(url));
    if (page.url !== href) {
      if (page.speaksUcr) {
        page.frame.contentWindow.postMessage(ucrState(url), url.origin);
        page.url = href;
      } else if (page.decided) {
        ownFrames.set(href, makeFrame(href));  // linked after the page was found not to speak the protocol
        return ownFrames.get(href);
      }
      // Not decided yet: keep showing the shared page; showScene runs again once it is.
    }
    return page.frame;
  }

  function showScene(link) {
    sceneLink = link;
    if (!link) return;
    const current = frameFor(new URL(link, window.location.origin).href);
    for (const frame of sceneView.querySelectorAll(".scene-frame")) frame.classList.toggle("current", frame === current);
    showOnly(sceneView);
  }

  let currentQuestion = null;  // the question on screen, to show its choices while people answer
  let lockSeen = { id: null, locked: false };  // to notice the host locking the question on screen

  // Locking while the room watches: a large note over the screen for a moment, then the badge stays.
  function lockToast() {
    const toast = el("div", "lock-toast", "ปิดรับคำตอบแล้ว");
    toast.setAttribute("role", "status");
    document.body.appendChild(toast);
    window.setTimeout(() => toast.classList.add("out"), 2200);
    window.setTimeout(() => toast.remove(), 2800);
  }

  function renderSession(state) {
    titleEl.textContent = state.title;
    currentQuestion = state.current_question;

    if (AGENT_VIEW) {
      showOnly(endedView);
      endedView.querySelector("h2").textContent = "สรุปตาม Agent";
      renderSummary();
      return;
    }
    if (state.status === "LOBBY") {
      showOnly(lobbyView);
      return;
    }
    if (state.status === "ENDED") {
      showOnly(endedView);
      renderSummary();
      if (!thanked && window.Thanks) {
        thanked = true;
        window.Thanks.show({ title: "ขอบคุณทุกคนครับ", sub: "ที่มาร่วมกิจกรรมบ้านอยู่เย็นด้วยกันวันนี้", stay: 8000 });
      }
      return;
    }
    if (state.current_question && state.current_question.type === "scene") {
      showScene(state.current_question.scene_url);
      return;
    }
    if (state.current_question) {
      showOnly(questionView);
      qProgressEl.textContent = `ขั้นที่ ${state.current_question_index} / ${state.total_questions}`;
      // Open: answers are coming in. Locked: no more answers, this is the result.
      const locked = state.is_current_question_locked;
      const q = state.current_question;
      lockBadgeEl.hidden = false;
      lockBadgeEl.textContent = locked ? "ปิดรับคำตอบแล้ว" : "กำลังรับคำตอบ";
      lockBadgeEl.classList.toggle("open", !locked);
      if (locked && lockSeen.id === q.id && !lockSeen.locked) lockToast();
      lockSeen = { id: q.id, locked };
      qTextEl.textContent = state.current_question.text;

      if (state.current_question.image_url) {
        qImgEl.src = state.current_question.image_url;
        qImgEl.hidden = false;
      } else {
        qImgEl.hidden = true;
      }
    }
  }

  const { el, renderQuestionResults, renderByAgent } = window.Results;

  function renderStats(stats) {
    participantsCountEl.textContent = `เข้าร่วม ${stats.total_participants} คน`;
    lobbyCountEl.textContent = String(stats.total_participants);
    if (stats.total_participants !== lobbyCount) {
      lobbyCount = stats.total_participants;
      if (lobbyTimer) loadLobby();  // someone joined: show them now, not at the next poll
    }
    const hasFollowUps = (stats.follow_ups || []).length > 0 || stats.complete_count !== stats.answered_count;
    answeredStatEl.textContent = hasFollowUps
      ? `ตอบแล้ว ${stats.answered_count} / ${stats.total_participants} คน · ตอบครบรวมคำถามต่อ ${stats.complete_count} คน`
      : `ตอบแล้ว ${stats.answered_count} / ${stats.total_participants} คน`;

    renderRun += 1;
    agentNext = null;  // an older update still waiting is replaced by this one
    // A place question after the routine question is shown live (the server sends its results while people answer):
    // the 3D map fills up as answers come in.
    const live = !stats.revealed && stats.live;
    if (stats.current_question_id === null) {
      resultsContainer.replaceChildren();
      return;
    }
    if (!stats.revealed && !live) {
      resultsContainer.replaceChildren();
      // Results stay hidden while people answer so nobody follows the crowd; the room sees the choices
      // in the same colours and numbers as on their phones, and how many have answered.
      resultsContainer.appendChild(waitingView(stats));
      return;
    }
    let note = null;
    if (stats.changed_count !== null && stats.changed_count !== undefined && stats.compared_count > 0) {
      note = el("p", "changed-note");
      note.append("เปลี่ยนที่จากระดับก่อน ", el("strong", "", String(stats.changed_count)), ` จาก ${stats.compared_count} คน`);
    }
    if (stats.results && (stats.live || (stats.by_agent && stats.by_agent.length))) {
      // A question after the routine question: the map and its recap. The old view stays until the new one is ready,
      // so the screen does not blink with every answer.
      renderQuestionByAgent(stats, note);
      return;
    }
    resultsContainer.replaceChildren();
    if (note) resultsContainer.appendChild(note);
    if (stats.results) {
      renderQuestionResults(resultsContainer, stats.results, stats.answered_count, stats.follow_ups);
    }
  }

  const HOW_TO_ANSWER = {
    single_choice: "เลือก 1 ข้อบนมือถือ",
    multi_select: "เลือกได้หลายข้อบนมือถือ",
    free_text: "พิมพ์คำตอบบนมือถือ",
  };

  function waitingView(stats) {
    const wait = el("div", "waiting");
    const q = currentQuestion && currentQuestion.id === stats.current_question_id ? currentQuestion : null;
    if (q && q.choices && q.choices.length) {
      const grid = el("ol", "choice-grid");
      q.choices.forEach((choice, i) => {
        const item = el("li", "choice-card");
        item.dataset.c = String(i + 1);
        item.append(el("span", "choice-num", String(i + 1)), el("span", "", choice.label));
        grid.appendChild(item);
      });
      wait.appendChild(grid);
    }

    const total = stats.total_participants;
    const answered = stats.answered_count;
    const progress = el("div", "answer-progress");
    const count = el("p", "answer-count");
    if (total === 0) {
      count.textContent = "ยังไม่มีคนเข้าร่วม";
    } else {
      count.append(el("strong", "", String(answered)), ` จาก ${total} คนตอบแล้ว`);
    }
    const track = el("div", "answer-track");
    const fill = el("div", "answer-fill");
    fill.style.width = `${total ? Math.round((answered / total) * 100) : 0}%`;
    track.appendChild(fill);
    const hint = el("p", "answer-hint", `${(q && HOW_TO_ANSWER[q.type]) || "ตอบบนมือถือ"} · ผลจะขึ้นเมื่อผู้จัดปิดรับคำตอบ`);
    progress.append(count, track, hint);
    wait.appendChild(progress);
    return wait;
  }

  let renderRun = 0;          // bumped by every renderStats call
  let agentBusy = false;      // one fetch at a time; answers arriving meanwhile are folded into the next one
  let agentNext = null;

  // The 3D map is loaded the first time it is needed; without WebGL the screen keeps the cards below.
  let walkView = null;
  let walkLoading = null;
  function loadWalk() {
    if (!walkLoading) {
      walkLoading = import("/assets/walk3d.js?v=20261218a")
        .then((kit) => { walkView = kit.createWalk(); })
        .catch((err) => { console.warn("3D map unavailable, showing cards", err); });
    }
    return walkLoading;
  }

  async function renderQuestionByAgent(stats, note) {
    if (agentBusy) {
      agentNext = [stats, note];
      return;
    }
    agentBusy = true;
    try {
      await drawQuestionByAgent(stats, note, renderRun);
    } finally {
      agentBusy = false;
      if (agentNext) {
        const [s, n] = agentNext;
        agentNext = null;
        renderQuestionByAgent(s, n);
      }
    }
  }

  async function drawQuestionByAgent(stats, note, run) {
    // Something else was drawn since (another question, or a plain result): drop this one.
    const stale = () => run !== renderRun && !agentNext;
    const q = encodeURIComponent(stats.current_question_id);
    const base = `/api/sessions/${encodeURIComponent(sessionId)}`;
    const [res, walkRes] = await Promise.all([
      fetch(`${base}/agent-summary?question=${q}`),
      fetch(`${base}/walk?question=${q}`).catch(() => null),
      loadWalk(),
    ]);
    if (stale() || !res.ok) return;
    const data = await res.json();
    const walk = walkRes && walkRes.ok ? await walkRes.json() : null;
    if (stale()) return;
    const parts = note ? [note] : [];
    if (!data.levels.length) {
      resultsContainer.replaceChildren(...parts);
      return;
    }
    if (walkView && walk && walk.places.length) {
      // The map shows even before the first answer, filling up as people answer.
      const view = el("div", "q-walk");
      view.append(walkView.element, compactRecap(data, stats));
      resultsContainer.replaceChildren(...parts, view);
      walkView.show(walk);
      walkView.setReplayable(Boolean(stats.revealed));  // locked: the room can replay it person by person
    } else {
      resultsContainer.replaceChildren(...parts, questionAgentView(data, stats));
    }
  }

  // Under the map: everyone together, then one short line per agent type (most chosen place, top reason).
  function compactRecap(data, stats) {
    const colour = new Map(data.places.map((p, i) => [p.choice_id, String(i + 1)]));
    const placeName = new Map(data.places.map((p) => [p.choice_id, shortLabel(p.label)]));
    const wrap = el("div", "q-compact");

    const all = el("div", "q-agents-all");
    const allHead = el("div", "q-agents-all-head");
    allHead.append(el("strong", "", "ทุกคน"), el("span", "", `${stats.answered_count} คน`));
    const counts = Object.fromEntries(stats.results.choice_counts.map((c) => [c.choice_id, c.count]));
    all.append(allHead, stackedBar(data.places, counts, stats.answered_count, colour, placeName, 0));
    wrap.appendChild(all);

    const strip = el("div", "agent-strip");
    for (const g of data.agents) {
      const lv = g.levels[0];
      if (!lv || !lv.answered_count) continue;
      const cell = el("div", "agent-cell");
      cell.style.setProperty("--agent", AGENT_COLOR[g.choice_id] || "#8b97a1");
      const head = el("div", "agent-cell-head");
      head.append(el("span", "agent-card-chip", g.agent ? `Agent ${g.agent}` : "ไม่ระบุ"), el("span", "agent-cell-n", `${lv.answered_count} คน`));
      // Who this agent is, as the routine question put it; the shirts in the scene are this agent's colour.
      const who = el("p", "agent-cell-who", g.agent ? g.label : "ยังไม่ได้ตอบข้อกิจวัตร");
      cell.append(head, who, placeReasons(data.places, lv, colour, placeName, 3));
      strip.appendChild(cell);
    }
    wrap.appendChild(strip);
    return wrap;
  }

  // One question, after it is locked: a card per agent type (its most chosen place, every place with its count,
  // the reasons it gave), then everyone together at the bottom.
  function questionAgentView(data, stats) {
    const colour = new Map(data.places.map((p, i) => [p.choice_id, String(i + 1)]));
    const placeName = new Map(data.places.map((p) => [p.choice_id, shortLabel(p.label)]));
    const wrap = el("div", "q-agents");

    const grid = el("div", "agent-grid");
    for (const g of data.agents) {
      const lv = g.levels[0];
      if (!lv || !lv.answered_count) continue;
      const card = el("article", "agent-card q-agent-card");
      card.style.setProperty("--agent", AGENT_COLOR[g.choice_id] || "#8b97a1");
      const head = el("header", "agent-card-head");
      head.append(el("span", "agent-card-chip", g.agent ? `Agent ${g.agent}` : "ไม่ระบุ"),
        el("span", "q-agent-n", `${lv.answered_count} คน`), el("strong", "q-agent-label", g.label));

      const body = el("div", "q-agent-body");
      const top = el("div", "q-agent-top");
      top.appendChild(el("span", "q-agent-top-cap", lv.top.length > 1 ? "เลือกมากสุด (เท่ากัน)" : "เลือกมากสุด"));
      const topLine = el("div", "q-agent-top-line");
      const topName = el("strong", "q-agent-top-name", lv.top.map((id) => placeName.get(id)).join(" / "));
      if (lv.top.length > 1) topName.classList.add("tie");
      const most = lv.top.length ? lv.counts[lv.top[0]] : 0;
      topLine.append(topName, el("span", "q-agent-top-n", `${most}/${lv.answered_count} คน`));
      top.appendChild(topLine);
      body.append(top, rankBars(data.places, lv.counts, lv.answered_count, colour, placeName));
      card.append(head, body, reasonList(g.reasons, colour, placeName, g.reasoned ? `เหตุผล (จาก ${g.reasoned} คนที่ตอบ)` : "เหตุผล", "ไม่มีใครเลือกเหตุผลในข้อนี้", 5, g.reasoned));
      grid.appendChild(card);
    }
    wrap.appendChild(grid);

    const all = el("div", "q-agents-all");
    const allHead = el("div", "q-agents-all-head");
    allHead.append(el("strong", "", "ทุกคน"), el("span", "", `${stats.answered_count} คน`));
    const counts = Object.fromEntries(stats.results.choice_counts.map((c) => [c.choice_id, c.count]));
    // Every segment carries its place name; narrow ones grow just enough to fit it.
    all.append(allHead, stackedBar(data.places, counts, stats.answered_count, colour, placeName, 0));
    wrap.appendChild(all);
    return wrap;
  }

  // Places this group chose, most first: name, a thin bar of its share, the count.
  function rankBars(places, counts, total, colour, placeName) {
    const list = el("ol", "rank-bars");
    const chosen = places.filter((p) => counts[p.choice_id])
      .sort((a, b) => counts[b.choice_id] - counts[a.choice_id]);
    for (const p of chosen) {
      const n = counts[p.choice_id];
      const li = el("li", "");
      const track = el("span", "rank-track");
      const fill = el("span", "rank-fill");
      fill.dataset.c = colour.get(p.choice_id);
      fill.style.width = `${(100 * n) / Math.max(total, 1)}%`;
      track.appendChild(fill);
      li.append(el("span", "rank-name", placeName.get(p.choice_id)), track, el("strong", "", String(n)));
      list.appendChild(li);
    }
    return list;
  }

  function stackedBar(places, counts, total, colour, placeName, nameFrom) {
    const bar = el("div", "agent-bar");
    for (const p of places) {
      const n = counts[p.choice_id] || 0;
      if (!n) continue;
      const share = n / Math.max(total, 1);
      const seg = el("div", "agent-seg");
      seg.dataset.c = colour.get(p.choice_id);
      seg.style.flexBasis = `${share * 100}%`;
      seg.title = `${placeName.get(p.choice_id)}: ${n} คน`;
      seg.appendChild(el("span", "agent-seg-count", share >= nameFrom ? `${placeName.get(p.choice_id)} ${n}` : String(n)));
      bar.appendChild(seg);
    }
    if (!total) bar.appendChild(el("span", "agent-bar-empty", "ยังไม่มีคนตอบ"));
    return bar;
  }

  // "60% (3)": a share of a whole and the head count behind it.
  function share(n, total) {
    const out = el("span", "agent-share");
    out.append(el("strong", "agent-pct", pct(n, total)), ` (${n})`);
    return out;
  }

  // "60%": share of a whole, rounded; 0 when there is no whole.
  function pct(n, total) {
    return `${total ? Math.round((100 * n) / total) : 0}%`;
  }

  // One line per place this agent type chose, most chosen first: the place and its share, then why the people
  // there chose it (each reason's share of those who gave one), so every reason sits next to its own place.
  function placeReasons(places, lv, colour, placeName, limit) {
    const list = el("ol", "place-reasons");
    const chosen = places.filter((p) => lv.counts[p.choice_id])
      .sort((a, b) => lv.counts[b.choice_id] - lv.counts[a.choice_id]);
    for (const p of chosen.slice(0, limit)) {
      const id = p.choice_id;
      const li = el("li", "");
      const name = el("span", "place-reasons-name");
      name.dataset.c = colour.get(id);
      const here = lv.counts[id];
      name.append(placeName.get(id), " ", share(here, lv.answered_count));
      // Shares of everyone at this place, so "ไม่ใส่เหตุผล" (sent or skipped without one) is a share too.
      const why = el("span", "place-reasons-why");
      const reasons = (lv.reasons || {})[id] || [];
      const silent = here - ((lv.reasoned || {})[id] || 0);
      reasons.slice(0, 2).forEach((r, i) => {
        if (i) why.append(" · ");
        why.append(shortLabel(r.label), " ", share(r.count, here));
      });
      if (silent > 0) {
        if (reasons.length) why.append(" · ");
        const none = el("span", "none", "ไม่ใส่เหตุผล ");
        none.append(share(silent, here));
        why.append(none);
      }
      li.append(name, why);
      list.appendChild(li);
    }
    if (chosen.length > limit) list.appendChild(el("li", "place-reasons-more", `และอีก ${chosen.length - limit} ที่`));
    return list;
  }

  function reasonList(reasons, colour, placeName, title, empty, limit = REASONS_SHOWN, base = 0) {
    const box = el("div", "agent-reasons");
    box.appendChild(el("h4", "", title));
    if (!reasons.length) {
      box.appendChild(el("p", "agent-reasons-none", empty));
      return box;
    }
    // The model's factors, most named first; "(ร้อน / น้ำเข้า)" and the like are left off on screen.
    const list = el("ol", "");
    for (const r of reasons.slice(0, limit)) {
      const li = el("li", "");
      li.append(el("span", "agent-reason-text", shortLabel(r.label)), base ? share(r.count, base) : el("strong", "", `${r.count}`));
      list.appendChild(li);
    }
    box.appendChild(list);
    return box;
  }

  // "ไปที่อื่น (บอกได้)" -> "ที่อื่น"
  function shortLabel(label) {
    return label.replace(/\s*\([^)]*\)\s*$/, "").replace(/^ไป/, "");
  }

  const AGENT_COLOR = {
    out_work: "#2f7fd0",
    carer: "#e0607a",
    home_work: "#e8952f",
    elder_carer: "#8a63c9",
    other: "#25a383",
  };
  const REASONS_SHOWN = 5;

  // End of the session, when the set has the daily-routine question: one card per agent type with where its
  // people chose to be at each level, the most chosen place, and the reasons they gave.
  // byHazard: hazard name -> that hazard's agent-summary, for the reasons given under each hazard.
  function renderAgentSummary(data, byHazard = new Map()) {
    const note = document.querySelector("#ended-view > p");
    if (note) note.textContent = AGENT_VIEW ? "แต่ละกลุ่มเลือกอยู่ที่ไหนในแต่ละระดับ และเพราะอะไร · อัปเดตทุกครั้งที่ปิดรับคำตอบ" : "สรุปตาม Agent · แต่ละกลุ่มเลือกอยู่ที่ไหนในแต่ละระดับ และเพราะอะไร";
    const colour = new Map(data.places.map((p, i) => [p.choice_id, String(i + 1)]));
    const placeName = new Map(data.places.map((p) => [p.choice_id, shortLabel(p.label)]));

    const legend = el("div", "agent-legend");
    for (const p of data.places) {
      const item = el("span", "place-tag");
      item.dataset.c = colour.get(p.choice_id);
      item.append(placeName.get(p.choice_id));
      legend.appendChild(item);
    }

    const grid = el("div", "agent-grid");
    for (const g of data.agents) {
      const card = el("article", "agent-card");
      card.style.setProperty("--agent", AGENT_COLOR[g.choice_id] || "#8b97a1");
      const head = el("header", "agent-card-head");
      const who = el("div", "agent-card-who");
      who.append(el("strong", "", g.label), el("span", "", `${g.people} คน`));
      head.append(el("span", "agent-card-chip", g.agent ? `Agent ${g.agent}` : "ไม่ระบุ"), who);
      card.appendChild(head);

      // Heat and flood apart, each with its levels and the reasons given under it.
      const groups = new Map();
      data.levels.forEach((level, i) => {
        const hazard = HAZARDS.find((h) => level.hazard.startsWith(h.name));
        const key = hazard ? hazard.name : "";
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push([level, g.levels[i]]);
      });
      const split = groups.size > 1 || !groups.has("");
      for (const [hazard, rows] of groups) {
        const part = el("section", "agent-hazard");
        const known = HAZARDS.find((h) => h.name === hazard);
        if (known) part.dataset.hazard = known.key;
        if (split && hazard) part.appendChild(el("h4", "agent-hazard-name", hazard));
        part.appendChild(levelRows(rows, data, colour, placeName, split && hazard));
        const own = byHazard.get(hazard);
        const mine = own && own.agents.find((x) => x.choice_id === g.choice_id);
        if (split && hazard && own) {
          part.appendChild(reasonList(mine ? mine.reasons : [], colour, placeName, `เหตุผลที่ให้บ่อย (${hazard})`, "ยังไม่มีคนเลือกเหตุผล", REASONS_SHOWN, mine ? mine.reasoned : 0));
        }
        card.appendChild(part);
      }
      // No per-hazard reasons to hand (an older server, or levels of no known hazard): all reasons together.
      if (!split || ![...groups.keys()].every((h) => h && byHazard.has(h))) {
        card.appendChild(reasonList(g.reasons, colour, placeName, "เหตุผลที่ให้บ่อย", "ยังไม่มีคนเลือกเหตุผล", REASONS_SHOWN, g.reasoned));
      }
      grid.appendChild(card);
    }
    const keys = HAZARDS.filter((h) => data.levels.some((lv) => lv.hazard.startsWith(h.name)));
    if (keys.length > 1) {
      if (!keys.some((h) => h.key === cardsHazard)) cardsHazard = keys[0].key;
      grid.dataset.show = cardsHazard;
      // No map above to pick the hazard with: tabs of their own.
      if (!summaryContainer.querySelector(".hazard-recap")) {
        const tabs = el("div", "hazard-tabs agent-tabs");
        tabs.setAttribute("role", "tablist");
        for (const h of keys) {
          const b = el("button", "hazard-tab", h.tab);
          b.type = "button";
          b.dataset.key = h.key;
          b.setAttribute("role", "tab");
          b.setAttribute("aria-selected", String(h.key === cardsHazard));
          b.addEventListener("click", () => showCardsHazard(h.key));
          tabs.appendChild(b);
        }
        summaryContainer.appendChild(tabs);
      }
    }
    summaryContainer.append(legend, grid);
  }

  // One row per level: its name, where the agent type's people were (a bar split by place) and the most chosen place.
  function levelRows(rows, data, colour, placeName, underHazard) {
    const levels = el("div", "agent-levels");
    rows.forEach(([level, lv]) => {
      const row = el("div", "agent-level");
      const name = el("span", "agent-level-name");
      if (level.hazard) name.appendChild(el("small", "", underHazard ? `ระดับ ${level.hazard.split(" ").pop()}` : level.hazard));
      name.append(level.title);
      const bar = el("div", "agent-bar");
      for (const p of data.places) {
        const n = lv.counts[p.choice_id] || 0;
        if (!n) continue;
        const seg = el("div", "agent-seg");
        seg.dataset.c = colour.get(p.choice_id);
        seg.style.flexBasis = `${(n / Math.max(lv.answered_count, 1)) * 100}%`;
        seg.title = `${placeName.get(p.choice_id)}: ${n} คน`;
        seg.appendChild(el("span", "agent-seg-count", String(n)));
        bar.appendChild(seg);
      }
      if (!lv.answered_count) bar.appendChild(el("span", "agent-bar-empty", "ยังไม่มีคนตอบ"));
      const top = el("span", "agent-level-top", lv.top.length ? lv.top.map((id) => placeName.get(id)).join(" / ") : "–");
      if (lv.top.length === 1) top.dataset.c = colour.get(lv.top[0]);
      row.append(name, bar, top);
      levels.appendChild(row);
    });
    return levels;
  }

  // End of the session, one hazard at a time: the map plays its levels in turn (heat 1 → 3, flood 1 → 5), everyone
  // walking from where they were at the level before; under it, where the group was at each level and, per agent
  // type, the level most of them left home at and their top reason for that hazard.
  const HAZARDS = [
    { name: "ความร้อน", tab: "ความร้อน", key: "heat" },
    { name: "น้ำท่วม", tab: "น้ำท่วม", key: "flood" },
  ];
  // The hazard on show: the agent cards follow the tab picked above the map (or their own tabs when there is no map).
  let cardsHazard = "heat";
  function showCardsHazard(key) {
    cardsHazard = key;
    for (const grid of summaryContainer.querySelectorAll(".agent-grid")) grid.dataset.show = key;
    for (const b of summaryContainer.querySelectorAll(".agent-tabs .hazard-tab")) b.setAttribute("aria-selected", String(b.dataset.key === key));
  }
  const LEVEL_MS = 5200;  // autoplay: time on each level, enough for everyone to walk and the room to look
  let recapState = { hazard: 0, level: 0, playing: false, timer: 0, data: null, box: null };

  async function loadHazardRecap() {
    const hazards = await Promise.all(HAZARDS.map(async (h) => {
      const res = await fetch(recapUrl("agent-summary", { hazard: h.name })).catch(() => null);
      if (!res || !res.ok) return null;
      const data = await res.json();
      // An older server ignores ?hazard: keep only this hazard's levels.
      data.levels = data.levels.filter((lv) => lv.hazard.startsWith(h.name));
      if (!data.levels.length) return null;
      const walks = await Promise.all(data.levels.map((lv) =>
        fetch(recapUrl("walk", { question: lv.question_id })).then((r) => (r.ok ? r.json() : null)).catch(() => null)));
      if (walks.some((w) => !w || !w.places.length)) return null;
      return { ...h, data, walks };
    }));
    const ready = hazards.filter(Boolean);
    if (!ready.length) return null;
    await loadWalk();
    return walkView ? ready : null;
  }

  function showHazardRecap(hazards) {
    // Same answers as last time (the screen re-renders on every update): keep the recap where it was.
    const same = recapState.data && JSON.stringify(recapState.data) === JSON.stringify(hazards);
    if (same && recapState.box) {
      summaryContainer.appendChild(recapState.box);
      return;
    }
    window.clearInterval(recapState.timer);
    recapState = { hazard: 0, level: 0, playing: false, timer: 0, data: hazards, box: null };
    const box = el("section", "hazard-recap");
    recapState.box = box;
    box.setAttribute("aria-label", "สรุปทีละภัย");
    const bar = el("div", "hazard-bar");
    const tabs = el("div", "hazard-tabs");
    tabs.setAttribute("role", "tablist");
    const steps = el("div", "hazard-steps");
    const levelName = el("p", "hazard-level-name");
    levelName.setAttribute("aria-live", "polite");
    const button = (text, label, cls, action) => {
      const b = el("button", cls, text);
      b.type = "button";
      b.setAttribute("aria-label", label);
      b.addEventListener("click", action);
      return b;
    };
    const prev = button("‹", "ระดับก่อนหน้า", "hazard-nav", () => { stop(); go(recapState.level - 1); });
    const next = button("›", "ระดับถัดไป", "hazard-nav", () => { stop(); go(recapState.level + 1); });
    const play = button("เล่นทุกระดับ", "เล่นทุกระดับต่อกัน", "hazard-play", () => (recapState.playing ? stop() : start()));
    steps.append(prev, levelName, next, play);
    bar.append(tabs, steps);
    const strip = el("div", "hazard-levels");
    const agents = el("div", "hazard-agents");
    box.append(bar, walkView.element, strip, agents);
    summaryContainer.appendChild(box);
    walkView.setReplayable(false);

    const tabButtons = hazards.map((h, i) => {
      const b = button(`${h.tab} · ${h.data.levels.length} ระดับ`, `ดูสรุป${h.tab}`, "hazard-tab", () => { stop(); pick(i); });
      b.setAttribute("role", "tab");
      tabs.appendChild(b);
      return b;
    });

    function pick(i) {
      recapState.hazard = i;
      const h = hazards[i];
      showCardsHazard((HAZARDS.find((x) => x.name === h.name) || HAZARDS[0]).key);
      tabButtons.forEach((b, j) => b.setAttribute("aria-selected", String(j === i)));
      drawStrip(h);
      drawAgents(h);
      go(0, true);
    }

    function go(level, force = false) {
      const h = hazards[recapState.hazard];
      const n = h.data.levels.length;
      const k = Math.max(0, Math.min(n - 1, level));
      if (k === recapState.level && !force) return;
      recapState.level = k;
      const lv = h.data.levels[k];
      levelName.replaceChildren(el("span", "hazard-level-n", `ระดับ ${k + 1}/${n}`), el("strong", "", lv.title));
      prev.disabled = k === 0;
      next.disabled = k === n - 1;
      [...strip.children].forEach((c, j) => c.classList.toggle("on", j === k));
      walkView.show(h.walks[k]);
    }

    function start() {
      recapState.playing = true;
      play.textContent = "หยุด";
      play.classList.add("on");
      go(0, true);
      recapState.timer = window.setInterval(() => {
        if (endedView.hidden) {
          stop();
          return;
        }
        const n = hazards[recapState.hazard].data.levels.length;
        if (recapState.level >= n - 1) stop();
        else go(recapState.level + 1);
      }, LEVEL_MS);
    }

    function stop() {
      window.clearInterval(recapState.timer);
      recapState.playing = false;
      play.textContent = "เล่นทุกระดับ";
      play.classList.remove("on");
    }

    // One column per level: where everyone was, place by place.
    function drawStrip(h) {
      strip.style.setProperty("--n", String(h.data.levels.length));
      const colour = new Map(h.data.places.map((p, i) => [p.choice_id, String(i + 1)]));
      strip.replaceChildren(...h.data.levels.map((lv, k) => {
        const counts = new Map();
        let total = 0;
        for (const g of h.data.agents) {
          const at = g.levels.find((x) => x.question_id === lv.question_id);
          if (!at) continue;
          total += at.answered_count;
          for (const [cid, c] of Object.entries(at.counts)) counts.set(cid, (counts.get(cid) || 0) + c);
        }
        const cell = el("button", "hazard-level");
        cell.type = "button";
        cell.setAttribute("aria-label", `ไปที่ระดับ ${k + 1} ${lv.title}`);
        cell.addEventListener("click", () => { stop(); go(k); });
        const head = el("span", "hazard-level-head");
        head.append(el("b", "", String(k + 1)), el("span", "", lv.title));
        const stack = el("span", "hazard-stack");
        for (const p of h.data.places) {
          const c = counts.get(p.choice_id) || 0;
          if (!c) continue;
          const seg = el("span", "", String(c));
          seg.dataset.c = colour.get(p.choice_id);
          seg.style.flexGrow = String(c);
          seg.title = `${shortLabel(p.label)} ${c} คน`;
          stack.appendChild(seg);
        }
        if (!total) stack.appendChild(el("span", "hazard-stack-empty", "ไม่มีคนตอบ"));
        cell.append(head, stack);
        return cell;
      }));
      const legend = el("div", "hazard-legend");
      for (const p of h.data.places) {
        const item = el("span", "place-tag", shortLabel(p.label));
        item.dataset.c = colour.get(p.choice_id);
        legend.appendChild(item);
      }
      strip.appendChild(legend);
    }

    // Per agent type: the first level at which most of them were away from home, and their top reason.
    function drawAgents(h) {
      const home = (h.data.places.find((p) => p.choice_id === "home") || h.data.places[0] || {}).choice_id;
      agents.replaceChildren(...h.data.agents.filter((g) => g.levels.some((x) => x.answered_count)).map((g) => {
        const card = el("div", "hazard-agent");
        card.style.setProperty("--agent", AGENT_COLOR[g.choice_id] || "#8b97a1");
        const tag = el("span", "hazard-agent-tag", g.agent ? `Agent ${g.agent}` : "ไม่ระบุ");
        const name = el("span", "hazard-agent-name", g.label);
        const left = h.data.levels.findIndex((lv) => {
          const at = g.levels.find((x) => x.question_id === lv.question_id);
          return at && at.answered_count && (at.counts[home] || 0) * 2 < at.answered_count;
        });
        const when = el("span", "hazard-agent-when",
          left < 0 ? "ส่วนใหญ่อยู่บ้านทุกระดับ" : `ส่วนใหญ่ออกจากบ้านตั้งแต่ระดับ ${left + 1}`);
        const why = el("span", "hazard-agent-why", g.reasons.length
          ? `เหตุผลอันดับ 1 ${shortLabel(g.reasons[0].label)}${g.reasoned ? ` ${pct(g.reasons[0].count, g.reasoned)} (${g.reasons[0].count})` : ""}` : "ยังไม่มีเหตุผล");
        card.append(tag, name, when, why);
        return card;
      }));
    }

    pick(0);
  }

  // Arrow keys / a presenter clicker step the levels of the hazard on screen at the end of the session.
  document.addEventListener("keydown", (e) => {
    if (endedView.hidden || !summaryContainer.querySelector(".hazard-recap")) return;
    const box = summaryContainer.querySelector(".hazard-recap");
    const navs = box.querySelectorAll(".hazard-nav");
    if (["ArrowRight", "PageDown", " "].includes(e.key)) navs[1].click();
    else if (["ArrowLeft", "PageUp"].includes(e.key)) navs[0].click();
    else return;
    e.preventDefault();
  });

  async function renderSummary() {
    const run = ++summaryRun;
    const recap = AGENT_VIEW ? null : await loadHazardRecap();  // per-hazard replay, on the room's screen only
    if (run !== summaryRun) return;
    const [byAgent, ...hazardRes] = await Promise.all([
      fetch(recapUrl("agent-summary")),
      ...HAZARDS.map((h) => fetch(recapUrl("agent-summary", { hazard: h.name })).catch(() => null)),
    ]);
    if (run !== summaryRun) return;
    const byHazard = new Map();
    for (const [i, res] of hazardRes.entries()) {
      if (!res || !res.ok) continue;
      const one = await res.json();
      // An older server ignores ?hazard: only trust an answer that holds this hazard's levels alone.
      if (one.levels.every((lv) => lv.hazard.startsWith(HAZARDS[i].name))) byHazard.set(HAZARDS[i].name, one);
    }
    if (run !== summaryRun) return;
    if (byAgent.ok) {
      const data = await byAgent.json();
      if (run !== summaryRun) return;
      if (data.agents.length && data.levels.length) {
        summaryContainer.replaceChildren();
        if (recap) showHazardRecap(recap);
        renderAgentSummary(data, byHazard);
        if (COMBINED) participantsCountEl.textContent = `รวม ${data.agents.reduce((n, g) => n + g.people, 0)} คน`;
        const note = document.querySelector("#ended-view > p");
        if (recap && note) note.textContent = "ดูทีละภัย ทีละระดับ · กดเล่น หรือกดลูกศรซ้ายขวา · การ์ดด้านล่างคือสรุปตาม Agent ทุกระดับ";
        return;
      }
    }
    summaryContainer.replaceChildren();
    if (AGENT_VIEW || COMBINED) {
      const note = document.querySelector("#ended-view > p");
      if (note) note.textContent = "ยังไม่มีข้อหลังข้อ \"ตอนกลางวันทำอะไร\" ที่ปิดรับคำตอบแล้ว · ปิดรับคำตอบข้อไหน ข้อนั้นจะขึ้นที่นี่";
      return;
    }
    const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/summary`);
    if (!res.ok) return;
    const summary = await res.json();
    for (const q of summary.questions) {
      const section = el("section", "summary-question");
      section.append(el("h3", "", `ข้อ ${q.index}: ${q.text}`), el("p", "", `ตอบ ${q.answered_count} คน`));
      const results = el("div", "results");
      renderQuestionResults(results, q.results, q.answered_count, q.follow_ups);
      renderByAgent(results, q.by_agent, q.results.choice_counts);
      section.appendChild(results);
      summaryContainer.appendChild(section);
    }
  }

  function connect() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const url = `${proto}://${window.location.host}/ws/sessions/${encodeURIComponent(sessionId)}?role=screen`;
    ws = new WebSocket(url);
    ws.onopen = () => {
      wsStatusEl.hidden = true;  // connected: say nothing, the room only needs to know when it drops
    };
    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.event === "session_updated") {
        loadScenes();  // the lineup may have changed: load any new scene ahead
        renderSession(msg.data);
      } else if (msg.event === "stats_updated") {
        renderStats(msg.data);
      }
    };
    ws.onclose = (ev) => {
      if (ev.code === 4004) {
        wsStatusEl.textContent = "ไม่พบ session นี้";
        wsStatusEl.hidden = false;
        return;
      }
      wsStatusEl.textContent = "กำลังเชื่อมต่อใหม่";
      wsStatusEl.hidden = false;
      reconnectTimer = setTimeout(connect, RECONNECT_DELAY_MS);
    };
  }

  // Combined: no live connection; the group names on top, the recap below, refreshed now and then while groups finish.
  async function startCombined() {
    showOnly(endedView);
    endedView.querySelector("h2").textContent = "สรุปรวมทุกกลุ่ม";
    if (!COMBINED.length) {
      titleEl.textContent = "ยังไม่ได้เลือก session";
      return;
    }
    const states = await Promise.all(COMBINED.map((id) =>
      fetch(`/api/sessions/${encodeURIComponent(id)}`).then((r) => (r.ok ? r.json() : null)).catch(() => null)));
    const names = { lf: "หลังแฟลตร่วมพัฒนา", krt: "คนรักถิ่น", agency: "หน่วยงาน" };
    titleEl.textContent = states.map((st, i) => (st ? names[st.group_code] || st.title : `ไม่พบ ${COMBINED[i]}`)).join(" + ");
    await renderSummary();
    window.setInterval(() => {
      if (!document.hidden) renderSummary();
    }, 30000);
  }

  if (COMBINED) {
    startCombined();
  } else {
    loadScenes();
    connect();
  }
})();
