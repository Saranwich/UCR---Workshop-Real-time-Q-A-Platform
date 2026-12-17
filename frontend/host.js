(() => {
  const PIN_STORAGE_KEY = "ucr_host_pin";
  const RECONNECT_DELAY_MS = 2000;

  const pinInput = document.getElementById("host-pin");
  const createForm = document.getElementById("create-form");
  const loadForm = document.getElementById("load-form");
  const errorMsg = document.getElementById("error-msg");
  const controlSection = document.getElementById("control-section");

  const titleDisplay = document.getElementById("title-display");
  const sidDisplay = document.getElementById("sid-display");
  const statusDisplay = document.getElementById("status-display");
  const wsStatus = document.getElementById("ws-status");
  const screenLink = document.getElementById("screen-link");
  const participantLink = document.getElementById("participant-link");

  const totalParticipants = document.getElementById("total-participants");
  const answeredCount = document.getElementById("answered-count");
  const completeCount = document.getElementById("complete-count");
  const completeBadge = document.getElementById("complete-badge");
  const followUpList = document.getElementById("follow-up-list");
  const questionProgress = document.getElementById("question-progress");
  const lockBadge = document.getElementById("lock-badge");
  const questionText = document.getElementById("question-text");
  const questionImg = document.getElementById("question-img");
  const resultsBox = document.getElementById("results-box");

  const btnStart = document.getElementById("btn-start");
  const btnPrev = document.getElementById("btn-prev");
  const btnLock = document.getElementById("btn-lock");
  const btnNext = document.getElementById("btn-next");
  const btnEnd = document.getElementById("btn-end");
  const btnReturn = document.getElementById("btn-return");
  const stepList = document.getElementById("step-list");
  const groupDisplay = document.getElementById("group-display");
  const GROUP_NAMES = { lf: "หลังแฟลตร่วมพัฒนา", krt: "คนรักถิ่น", agency: "หน่วยงาน" };

  let activeSessionId = null;
  let currentState = null;
  let steps = [];  // the lineup, from /steps
  let ws = null;
  let reconnectTimer = null;

  const savedPin = sessionStorage.getItem(PIN_STORAGE_KEY);
  if (savedPin) {
    pinInput.value = savedPin;
  }

  function showError(message) {
    errorMsg.textContent = message;
    errorMsg.hidden = false;
  }

  function clearError() {
    errorMsg.textContent = "";
    errorMsg.hidden = true;
  }

  function getPin() {
    const pin = pinInput.value.trim();
    if (pin) {
      sessionStorage.setItem(PIN_STORAGE_KEY, pin);
    }
    return pin;
  }

  async function hostFetch(path, method = "POST", body = null) {
    clearError();
    const headers = { "X-Host-Pin": getPin() };
    const options = { method, headers };
    if (body !== null) {
      headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    const res = await fetch(path, options);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showError(data.detail || `Request failed (${res.status})`);
      return null;
    }
    return data;
  }

  // Where to come back to after a jump, kept per session in this browser tab.
  const returnKey = (sid) => `ucr_return_${sid}`;

  function renderSteps() {
    const state = currentState;
    // A re-render (after a move, or a lineup update from the server) must not drop the keyboard focus on a handle.
    const focused = document.activeElement;
    const focusedId = focused && focused.classList.contains("drag-handle") ? focused.closest(".step-item").dataset.id : null;
    stepList.replaceChildren(...steps.map((step, position) => {
      const li = document.createElement("li");
      li.className = "step-item";
      li.draggable = true;
      li.dataset.id = step.id;

      const handle = document.createElement("button");
      handle.type = "button";
      handle.className = "drag-handle";
      handle.textContent = "⠿";
      handle.title = "ลากเพื่อย้าย หรือกดแล้วใช้ลูกศรขึ้นลง";
      handle.setAttribute("aria-label", `ย้ายขั้นที่ ${step.index}`);
      handle.addEventListener("keydown", (ev) => {
        const delta = ev.key === "ArrowUp" ? -1 : ev.key === "ArrowDown" ? 1 : 0;
        if (!delta || position + delta < 0 || position + delta >= steps.length) return;
        ev.preventDefault();
        const ids = steps.map((s) => s.id);
        ids.splice(position + delta, 0, ids.splice(position, 1)[0]);
        saveOrder(ids);
      });
      li.appendChild(handle);

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "step";
      btn.classList.toggle("current", state && step.id === state.current_question_id);
      btn.classList.toggle("locked", state && state.locked_question_ids.includes(step.id));
      btn.textContent = `${step.index}. ${step.type === "scene" ? "ฉาก" : "คำถาม"} · ${step.text}`;
      btn.disabled = !state || state.status !== "IN_PROGRESS" || step.id === state.current_question_id;
      btn.addEventListener("click", () => jumpTo(step.id));
      li.appendChild(btn);

      if (step.type === "scene") {
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "step-remove";
        remove.textContent = "ลบ";
        remove.title = step.scene_url || "";
        remove.setAttribute("aria-label", `ลบฉาก ${step.text}`);
        remove.disabled = !!(state && step.id === state.current_question_id);
        remove.addEventListener("click", () => removeScene(step.id));
        li.appendChild(remove);
      }
      return li;
    }));
    if (focusedId) {
      const handle = stepList.querySelector(`.step-item[data-id="${CSS.escape(focusedId)}"] .drag-handle`);
      if (handle) handle.focus();
    }

    const back = state && sessionStorage.getItem(returnKey(state.id));
    if (back && state.current_question_id === back) sessionStorage.removeItem(returnKey(state.id));
    const target = back && back !== state.current_question_id ? steps.find((s) => s.id === back) : null;
    btnReturn.hidden = !target || state.status !== "IN_PROGRESS";
    if (target) btnReturn.textContent = `กลับไปขั้นที่ค้างไว้: ${target.index}. ${target.text}`;
  }

  async function loadSteps(sessionId) {
    const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/steps`, { headers: { "X-Host-Pin": getPin() } });
    steps = res.ok ? await res.json() : [];
    renderSteps();
  }

  // Drag a step by its handle and drop it above or below another one.
  let draggedId = null;
  function dropSlot(ev) {
    const li = ev.target.closest && ev.target.closest(".step-item");
    if (!li || li.dataset.id === draggedId) return null;
    const box = li.getBoundingClientRect();
    return { li, after: ev.clientY > box.top + box.height / 2 };
  }
  function clearDropMarks() {
    for (const li of stepList.querySelectorAll(".drop-before, .drop-after")) li.classList.remove("drop-before", "drop-after");
  }
  stepList.addEventListener("dragstart", (ev) => {
    const li = ev.target.closest(".step-item");
    if (!li) return;
    draggedId = li.dataset.id;
    li.classList.add("dragging");
    ev.dataTransfer.effectAllowed = "move";
    ev.dataTransfer.setData("text/plain", draggedId);
  });
  stepList.addEventListener("dragover", (ev) => {
    if (!draggedId) return;
    ev.preventDefault();
    clearDropMarks();
    const slot = dropSlot(ev);
    if (slot) slot.li.classList.add(slot.after ? "drop-after" : "drop-before");
  });
  stepList.addEventListener("dragleave", (ev) => {
    if (!stepList.contains(ev.relatedTarget)) clearDropMarks();
  });
  stepList.addEventListener("drop", (ev) => {
    ev.preventDefault();
    const slot = dropSlot(ev);
    clearDropMarks();
    if (!slot || !draggedId) return;
    const ids = steps.map((s) => s.id).filter((id) => id !== draggedId);
    const at = ids.indexOf(slot.li.dataset.id) + (slot.after ? 1 : 0);
    ids.splice(at, 0, draggedId);
    saveOrder(ids);
  });
  stepList.addEventListener("dragend", () => {
    for (const li of stepList.querySelectorAll(".dragging")) li.classList.remove("dragging");
    clearDropMarks();
    draggedId = null;
  });

  async function saveOrder(ids) {
    if (!activeSessionId) return;
    const result = await hostFetch(`/api/sessions/${encodeURIComponent(activeSessionId)}/steps`, "PUT", { question_ids: ids });
    if (!result) return;
    steps = result;
    renderSteps();
  }

  async function removeScene(questionId) {
    if (!activeSessionId) return;
    const result = await hostFetch(`/api/sessions/${encodeURIComponent(activeSessionId)}/steps/${encodeURIComponent(questionId)}`, "DELETE");
    if (!result) return;
    steps = result;
    renderSteps();
  }

  document.getElementById("scene-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!activeSessionId) return;
    const text = document.getElementById("scene-text").value;
    const url = document.getElementById("scene-url").value;
    const result = await hostFetch(`/api/sessions/${encodeURIComponent(activeSessionId)}/steps/scene`, "POST", { text, url });
    if (!result) return;
    steps = result;
    renderSteps();
    ev.target.reset();
  });

  async function jumpTo(questionId) {
    if (!activeSessionId || !currentState) return;
    // Remember the step we leave only for the first jump, so a chain of jumps still returns to it.
    const key = returnKey(activeSessionId);
    if (!sessionStorage.getItem(key) && currentState.current_question_id) {
      sessionStorage.setItem(key, currentState.current_question_id);
    }
    const state = await hostFetch(`/api/sessions/${encodeURIComponent(activeSessionId)}/jump`, "POST", { question_id: questionId });
    if (state) renderSession(state);
  }

  // Remember the latest session of each group on this machine, to prefill the combined summary form.
  const COMBINED_GROUPS = ["lf", "krt", "agency"];
  const groupKey = (code) => `ucr_group_session_${code}`;
  for (const code of COMBINED_GROUPS) {
    document.getElementById(`combined-${code}`).value = localStorage.getItem(groupKey(code)) || "";
  }

  function renderSession(state) {
    currentState = state;
    if (state.group_code && localStorage.getItem(groupKey(state.group_code)) !== state.id) {
      localStorage.setItem(groupKey(state.group_code), state.id);
      document.getElementById(`combined-${state.group_code}`).value = state.id;
    }
    controlSection.hidden = false;
    groupDisplay.textContent = state.group_code ? `${GROUP_NAMES[state.group_code]} (${state.group_code})` : "ซ้อม";
    titleDisplay.textContent = state.title;
    sidDisplay.textContent = state.id;
    statusDisplay.textContent = state.status;
    screenLink.href = `/screen/${encodeURIComponent(state.id)}`;
    participantLink.href = `/s/${encodeURIComponent(state.id)}`;

    if (state.current_question_index !== null) {
      questionProgress.textContent = `${state.current_question_index} / ${state.total_questions}`;
    } else {
      questionProgress.textContent = `0 / ${state.total_questions}`;
    }

    lockBadge.hidden = !state.is_current_question_locked;

    if (state.status !== "IN_PROGRESS") {
      followUpList.hidden = true;
    }
    if (state.status === "LOBBY") {
      questionText.textContent = "Waiting in LOBBY. Click Start when ready.";
      questionImg.hidden = true;
    } else if (state.status === "ENDED") {
      questionText.textContent = "Session has ENDED.";
      questionImg.hidden = true;
    } else if (state.current_question && state.current_question.type === "scene") {
      questionText.textContent = `[ฉาก] ${state.current_question.text} — จอใหญ่เปิด ${state.current_question.scene_url}`;
      followUpList.hidden = true;
      questionImg.hidden = true;
    } else if (state.current_question) {
      questionText.textContent = `[${state.current_question.type}] ${state.current_question.text}`;
      const labels = new Map(state.current_question.choices.map((c) => [c.id, c.label]));
      followUpList.replaceChildren(...(state.current_question.follow_ups || []).map((f) => {
        const li = document.createElement("li");
        li.textContent = `คำถามต่อ: ${f.text} (ถามคนที่เลือก ${f.show_if.map((id) => `"${labels.get(id) || id}"`).join(" หรือ ")})`;
        return li;
      }));
      followUpList.hidden = followUpList.children.length === 0;
      if (state.current_question.image_url) {
        questionImg.src = state.current_question.image_url;
        questionImg.hidden = false;
      } else {
        questionImg.hidden = true;
      }
    }

    const inLobby = state.status === "LOBBY";
    const inProgress = state.status === "IN_PROGRESS";
    const isFirst = state.current_question_index === 1;
    const isLast = state.current_question_index === state.total_questions;

    btnStart.disabled = !inLobby;
    btnPrev.disabled = !inProgress || isFirst;
    btnNext.disabled = !inProgress || isLast;
    const isScene = !!(state.current_question && state.current_question.type === "scene");
    btnLock.disabled = !inProgress || state.is_current_question_locked || isScene;
    btnEnd.disabled = state.status === "ENDED";
    renderSteps();
  }

  function renderResults(container, results) {
    if (results.question_type === "free_text") {
      const heading = document.createElement("h4");
      heading.textContent = `คำตอบที่พิมพ์ (${results.free_text_answers.length})`;
      container.appendChild(heading);

      for (const ans of results.free_text_answers) {
        const div = document.createElement("div");
        div.className = "result-item";
        div.textContent = ans;
        container.appendChild(div);
      }
      return;
    }

    results.choice_counts.forEach((item, i) => {
      const div = document.createElement("div");
      div.className = "result-item";
      div.dataset.c = String(i + 1);
      const num = document.createElement("span");
      num.className = "choice-num";
      num.textContent = String(i + 1);
      div.append(num, `${item.label}: ${item.count}`);
      container.appendChild(div);
    });
  }

  function renderStats(stats) {
    refreshEndLock();
    totalParticipants.textContent = String(stats.total_participants);
    answeredCount.textContent = String(stats.answered_count);
    completeCount.textContent = `${stats.complete_count} / ${stats.total_participants}`;
    resultsBox.replaceChildren();

    // Everyone who joined answered the question and every follow-up it revealed: safe to press Next.
    const waiting = stats.total_participants - stats.complete_count;
    const onScene = !!(currentState && currentState.current_question && currentState.current_question.type === "scene");
    const active = stats.current_question_id !== null && !onScene;
    completeBadge.hidden = !active || stats.total_participants === 0;
    completeBadge.classList.toggle("done", stats.is_complete);
    completeBadge.textContent = stats.is_complete ? "ครบแล้ว กด Next ได้" : `ยังไม่ครบ ${waiting} คน`;
    btnNext.classList.toggle("ready", active && stats.is_complete);

    if (!stats.results) {
      return;
    }
    if (stats.changed_count !== null && stats.changed_count !== undefined) {
      const note = document.createElement("p");
      note.className = "changed-note";
      note.textContent = `เปลี่ยนที่จากระดับก่อน ${stats.changed_count} จาก ${stats.compared_count} คน (นับคนที่ตอบทั้งสองระดับ)`;
      resultsBox.appendChild(note);
    }
    renderResults(resultsBox, stats.results);

    for (const f of stats.follow_ups || []) {
      const box = document.createElement("div");
      box.className = "follow-up-results";
      const heading = document.createElement("h4");
      heading.textContent = `คำถามต่อ: ${f.text}`;
      const meta = document.createElement("p");
      meta.className = "meta";
      const who = f.only_if_changed ? "ถามคนที่ย้ายมา" : f.only_if_same ? "ถามคนที่อยู่ที่เดิม" : "ถามคนที่เลือก";
      meta.textContent = `${who} ${f.show_if_labels.map((l) => `"${l}"`).join(" หรือ ")} · ตอบแล้ว ${f.answered_count} / ${f.eligible_count} คน`;
      box.append(heading, meta);
      renderResults(box, f.results);
      resultsBox.appendChild(box);
    }
  }

  function connectWebSocket(sessionId) {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (ws) {
      ws.onclose = null;
      ws.close();
    }

    activeSessionId = sessionId;
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const url = `${proto}://${window.location.host}/ws/sessions/${encodeURIComponent(sessionId)}?role=host&pin=${encodeURIComponent(getPin())}`;
    wsStatus.textContent = "Connecting...";
    wsStatus.classList.remove("live");

    ws = new WebSocket(url);
    ws.onopen = () => {
      wsStatus.textContent = "Connected";
      wsStatus.classList.add("live");
    };
    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.event === "session_updated") {
        renderSession(msg.data);
        loadSteps(msg.data.id); // another host may have rearranged the lineup
      } else if (msg.event === "stats_updated") {
        renderStats(msg.data);
      }
    };
    ws.onclose = (ev) => {
      if (ev.code === 4001) {
        wsStatus.textContent = "Unauthorized (check Host PIN)";
        showError("WebSocket rejected: Invalid Host PIN");
        return;
      }
      if (ev.code === 4004) {
        wsStatus.textContent = "Session not found";
        showError("Session not found");
        return;
      }
      wsStatus.textContent = "Reconnecting...";
      wsStatus.classList.remove("live");
      reconnectTimer = setTimeout(() => {
        if (activeSessionId === sessionId) {
          connectWebSocket(sessionId);
        }
      }, RECONNECT_DELAY_MS);
    };
  }

  createForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const questionSetId = document.getElementById("question-set-id").value.trim();
    const title = document.getElementById("session-title").value.trim();
    const groupCode = document.getElementById("session-group").value || null;
    const state = await hostFetch("/api/sessions", "POST", {
      question_set_id: questionSetId,
      title,
      group_code: groupCode,
    });
    if (state) {
      renderSession(state);
      connectWebSocket(state.id);
      loadSteps(state.id);
    }
  });

  loadForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearError();
    const sid = document.getElementById("existing-session-id").value.trim();
    const res = await fetch(`/api/sessions/${encodeURIComponent(sid)}`);
    if (!res.ok) {
      showError(`Session '${sid}' not found`);
      return;
    }
    const state = await res.json();
    renderSession(state);
    connectWebSocket(state.id);
    loadSteps(state.id);
  });

  async function runAction(action) {
    if (!activeSessionId) {
      return;
    }
    const state = await hostFetch(`/api/sessions/${encodeURIComponent(activeSessionId)}/${action}`, "POST");
    if (state) {
      renderSession(state);
    }
  }

  btnStart.addEventListener("click", () => runAction("start"));
  btnPrev.addEventListener("click", () => runAction("prev"));
  btnLock.addEventListener("click", () => runAction("lock"));
  btnNext.addEventListener("click", () => runAction("next"));
  // End Session: once everyone has finished every question asked so far (and the room has reached them all) it ends
  // at once; before that the button looks locked and asks first, but the host can still end.
  const endDialog = document.getElementById("end-dialog");
  const endList = document.getElementById("end-list");
  let endCheck = null;
  async function fetchUnfinished() {
    if (!activeSessionId) return null;
    const res = await fetch(`/api/sessions/${encodeURIComponent(activeSessionId)}/unfinished`, { headers: { "X-Host-Pin": getPin() } })
      .catch(() => null);
    return res && res.ok ? res.json() : null;
  }
  const isOpen = (u) => !u || u.steps.length > 0 || u.not_asked > 0;
  function markEnd(u) {
    const locked = !!(currentState && currentState.status === "IN_PROGRESS") && isOpen(u);
    btnEnd.classList.toggle("locked", locked);
    btnEnd.title = locked ? "ยังมีคนตอบไม่ครบ กดแล้วจะเตือนก่อนจบ" : "";
  }
  function refreshEndLock() {
    if (endCheck || !currentState || currentState.status !== "IN_PROGRESS") return markEnd(null);
    endCheck = fetchUnfinished().then(markEnd).finally(() => { endCheck = null; });
  }
  btnEnd.addEventListener("click", async () => {
    if (!currentState || currentState.status !== "IN_PROGRESS") return runAction("end");
    const u = await fetchUnfinished();
    markEnd(u);
    if (!isOpen(u)) return runAction("end");
    const item = (text, n) => {
      const li = document.createElement("li");
      li.append(text, " ");
      if (n !== undefined) li.appendChild(Object.assign(document.createElement("b"), { textContent: `ยังไม่ครบ ${n} คน` }));
      return li;
    };
    endList.replaceChildren();
    if (!u) endList.appendChild(item("ตรวจไม่ได้ว่าทุกคนตอบครบหรือยัง"));
    else {
      for (const s of u.steps) endList.appendChild(item(`ข้อ ${s.index} · ${s.text.replace(/\s*\([^)]*\)\s*$/, "")}`, s.missing));
      if (u.not_asked) endList.appendChild(item(`ยังไม่ได้ถามอีก ${u.not_asked} ข้อ`));
    }
    endDialog.showModal();
  });
  document.getElementById("end-cancel").addEventListener("click", () => endDialog.close());
  document.getElementById("end-confirm").addEventListener("click", () => {
    endDialog.close();
    runAction("end");
  });

  // Model export: the zip comes back through fetch so the PIN stays in a header, never in a URL.
  document.getElementById("btn-export").addEventListener("click", async () => {
    clearError();
    const ids = COMBINED_GROUPS.map((code) => document.getElementById(`combined-${code}`).value.trim()).filter(Boolean);
    if (ids.length === 0) {
      showError("ใส่ Session ID อย่างน้อยหนึ่งกลุ่ม");
      return;
    }
    const res = await fetch(`/api/export?sessions=${ids.map(encodeURIComponent).join(",")}`, { headers: { "X-Host-Pin": getPin() } });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      showError(data.detail || `Export failed (${res.status})`);
      return;
    }
    const name = (res.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/);
    const url = URL.createObjectURL(await res.blob());
    const link = Object.assign(document.createElement("a"), { href: url, download: name ? name[1] : "ucr-export.zip" });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  document.getElementById("combined-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const ids = COMBINED_GROUPS.map((code) => document.getElementById(`combined-${code}`).value.trim()).filter(Boolean);
    if (ids.length === 0) {
      showError("ใส่ Session ID อย่างน้อยหนึ่งกลุ่ม");
      return;
    }
    window.open(`/combined?sessions=${ids.map(encodeURIComponent).join(",")}`, "_blank", "noopener");
  });

  btnReturn.addEventListener("click", () => {
    const back = activeSessionId && sessionStorage.getItem(returnKey(activeSessionId));
    if (back) jumpTo(back);
  });
})();
