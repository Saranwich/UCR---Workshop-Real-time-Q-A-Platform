(() => {
  const RECONNECT_DELAY_MS = 2000;
  const pathParts = window.location.pathname.split("/").filter(Boolean);
  const sessionId = decodeURIComponent(pathParts[pathParts.length - 1] || "");
  const storageKey = `ucr_pid_${sessionId}`;
  // This script's version (?v= on its own tag). A phone left open keeps running the version it loaded, so on
  // each new question it checks the page for a newer one and reloads (at most once a minute) to pick it up.
  const MY_VERSION = (document.currentScript && new URL(document.currentScript.src).searchParams.get("v")) || "";
  async function reloadIfUpdated() {
    if (!MY_VERSION) return false;
    try {
      const html = await (await fetch(window.location.pathname, { cache: "no-store" })).text();
      const found = html.match(/participant\.js\?v=([\w-]+)/);
      const last = Number(sessionStorage.getItem("ucr_reloaded_at") || 0);
      if (found && found[1] !== MY_VERSION && Date.now() - last > 60000) {
        sessionStorage.setItem("ucr_reloaded_at", String(Date.now()));
        window.location.reload();
        return true;
      }
    } catch (err) {
      console.warn("version check", err);
    }
    return false;
  }

  const sessionTitle = document.getElementById("session-title");
  const connStatus = document.getElementById("conn-status");

  const joinSection = document.getElementById("join-section");
  const joinForm = document.getElementById("join-form");
  const ageInput = document.getElementById("age-input");
  const nicknameInput = document.getElementById("nickname-input");
  const joinError = document.getElementById("join-error");

  const lobbySection = document.getElementById("lobby-section");
  const questionSection = document.getElementById("question-section");
  const endedSection = document.getElementById("ended-section");
  let thanked = false;  // the thank-you moment plays once per page
  const waitSection = document.getElementById("wait-section");
  const sceneSection = document.getElementById("scene-section");
  const sceneTitle = document.getElementById("scene-title");
  const btnBack = document.getElementById("btn-back");
  const btnEdit = document.getElementById("btn-edit");
  const waitTitle = document.getElementById("wait-title");
  const waitNote = document.getElementById("wait-note");
  const myAnswers = document.getElementById("my-answers");

  const qProgress = document.getElementById("q-progress");
  const qLockedBadge = document.getElementById("q-locked-badge");
  const qText = document.getElementById("q-text");
  const qImg = document.getElementById("q-img");
  const choicesContainer = document.getElementById("choices-container");
  const textContainer = document.getElementById("text-container");
  const textHint = document.getElementById("text-hint");
  const qPrevious = document.getElementById("q-previous");
  const freeTextInput = document.getElementById("free-text-input");
  const otherContainer = document.getElementById("other-container");
  const otherInput = document.getElementById("other-input");  // typed "อื่น ๆ" under a tick-many question
  const answerForm = document.getElementById("answer-form");
  const btnSubmit = document.getElementById("btn-submit");
  const btnClear = document.getElementById("btn-clear");
  const answerFeedback = document.getElementById("answer-feedback");
  const answerError = document.getElementById("answer-error");

  let participantId = localStorage.getItem(storageKey);
  let currentSession = null;
  let currentMyResponse = null;
  let renderedQuestionId = null;
  // Follow-ups: the current question plus the follow-ups this participant's answer reveals form one step.
  let followUpAnswers = new Map();  // follow-up question id -> my response
  let myPreviousChoiceIds = null;  // my answer to the previous level, for "why did you move?" follow-ups
  let myPrefill = {};  // typed follow-up id -> what I typed for it at the previous level, offered again
  let stepQuestionId = null;  // main question the step position below belongs to
  let stepIndex = 0;  // position in steps(); -1 = finished, waiting for the host
  let ws = null;
  let reconnectTimer = null;

  // Character on the phone (avatar.js, three.js). Only decoration: if it cannot load, nothing else changes.
  const avatarPick = document.getElementById("avatar-pick");
  const avatarPickName = document.getElementById("avatar-pick-name");
  const meCard = document.getElementById("me-card");
  const meName = document.getElementById("me-name");
  const meType = document.getElementById("me-type");
  const meChange = document.getElementById("me-change");
  const ROUTINE_SUFFIX = "_q1_routine";
  let avatarKit = null;  // the avatar.js module plus its view, once loaded
  let joinAvatarIndex = Math.floor(Math.random() * 6);
  let myAvatar = null;  // preset id saved on the server; null = picked from the participant id
  let myNickname = null;
  let myType = null;  // routine choice id = agent type

  function showOnly(section) {
    joinSection.hidden = section !== joinSection;
    lobbySection.hidden = section !== lobbySection;
    questionSection.hidden = section !== questionSection;
    waitSection.hidden = section !== waitSection;
    sceneSection.hidden = section !== sceneSection;
    endedSection.hidden = section !== endedSection;
    refreshAvatar();
  }

  function presetFor(id) {
    let hash = 0;
    for (const ch of id) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
    return avatarKit.PRESETS[hash % avatarKit.PRESETS.length].id;
  }

  function refreshAvatar(celebrate = false) {
    if (!avatarKit || !avatarPick || !meCard) return;  // no avatar, or an older page without its markup
    const { view, PRESETS, AGENT_STYLE } = avatarKit;
    const joining = !joinSection.hidden;
    avatarPick.hidden = !joining;
    meCard.hidden = joining || !participantId;
    if (joining) {
      const preset = PRESETS[joinAvatarIndex];
      view.mount(document.getElementById("avatar-stage-join"));
      view.setPreset(preset.id);
      view.setType(null);
      avatarPickName.textContent = preset.name;
    } else if (participantId) {
      const style = myType ? AGENT_STYLE[myType] : null;
      view.mount(document.getElementById("avatar-stage-me"));
      view.setPreset(myAvatar || presetFor(participantId));
      view.setType(myType, celebrate);
      meName.textContent = myNickname || "ตัวละครของเรา";
      if (meChange) meChange.hidden = !currentSession || currentSession.status !== "LOBBY";  // fixed once it starts
      if (style) {
        const agent = document.createElement("strong");
        agent.className = "me-agent";
        agent.textContent = `Agent ${style.n}`;
        meType.replaceChildren(agent, ` · ${style.label}`);
      } else {
        meType.textContent = "ตอบข้อ \"ตอนกลางวัน ปกติเราทำอะไร\" แล้วชุดจะเปลี่ยนสี";
      }
      meType.classList.toggle("has-type", Boolean(style));
      meType.style.setProperty("--type-color", style ? style.color : "transparent");
      if (celebrate && style) {
        meType.classList.remove("pop");
        void meType.offsetWidth;  // restart the animation
        meType.classList.add("pop");
      }
    }
  }

  window.addEventListener("load", () => {
    import("/assets/avatar.js?v=20261216c")
      .then((m) => {
        avatarKit = { PRESETS: m.PRESETS, AGENT_STYLE: m.AGENT_STYLE, view: m.createAvatar() };
        refreshAvatar();
      })
      .catch((err) => console.warn("Avatar off:", err));
  });

  function stepJoinAvatar(delta) {
    if (!avatarKit) return;
    const n = avatarKit.PRESETS.length;
    joinAvatarIndex = (joinAvatarIndex + delta + n) % n;
    refreshAvatar();
  }
  document.getElementById("avatar-prev")?.addEventListener("click", () => stepJoinAvatar(-1));
  document.getElementById("avatar-next")?.addEventListener("click", () => stepJoinAvatar(1));

  meChange?.addEventListener("click", async () => {
    if (!avatarKit || !participantId || !currentSession || currentSession.status !== "LOBBY") return;
    const ids = avatarKit.PRESETS.map((p) => p.id);
    const next = ids[(ids.indexOf(myAvatar || presetFor(participantId)) + 1) % ids.length];
    myAvatar = next;
    refreshAvatar();
    await fetch(
      `/api/sessions/${encodeURIComponent(sessionId)}/participants/${encodeURIComponent(participantId)}/avatar`,
      { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ avatar: next }) }
    ).catch(() => {});
  });

  // Same rule as the server: my answer is different from my answer to the previous level.
  function changedSincePrevious(picked) {
    if (!myPreviousChoiceIds) return false;
    return myPreviousChoiceIds.length !== picked.size || myPreviousChoiceIds.some((cid) => !picked.has(cid));
  }

  // The current question, then each follow-up whose show_if matches my saved answer
  // (and, for "why did you move?" follow-ups, only if I moved since the previous level).
  function steps() {
    const q = currentSession.current_question;
    const picked = new Set(currentMyResponse ? currentMyResponse.choice_ids : []);
    const revealed = (q.follow_ups || []).filter(
      (f) => f.show_if.some((cid) => picked.has(cid)) && (!f.only_if_changed || changedSincePrevious(picked))
        && (!f.only_if_same || (myPreviousChoiceIds !== null && !changedSincePrevious(picked))),
    );
    return [q, ...revealed];
  }

  // "{previous}" in a follow-up becomes where I was at the previous level, e.g. "เมื่อกี้อยู่บ้าน ตอนนี้…".
  function questionText(q) {
    if (!q.text.includes("{previous}")) return q.text;
    const labels = new Map((currentSession.current_question.choices || []).map((c) => [c.id, c.label.replace(/\s*\(.*\)$/, "")]));
    const previous = (myPreviousChoiceIds || []).map((cid) => labels.get(cid) || "").filter(Boolean).join(", ");
    return q.text.replace("{previous}", previous);
  }

  // A mover's reason worded for the place they left ("ที่สวนหย่อมร้อนจนนั่งไม่ไหว" rather than "ในบ้าน…").
  function choiceLabel(choice) {
    const from = myPreviousChoiceIds && myPreviousChoiceIds.length === 1 ? myPreviousChoiceIds[0] : null;
    return (from && choice.label_from && choice.label_from[from]) || choice.label;
  }

  function responseFor(question) {
    return question.id === currentSession.current_question.id ? currentMyResponse : followUpAnswers.get(question.id) || null;
  }

  // First unanswered question from `from` on; -1 when everything is answered and the step has follow-ups.
  function nextOpenStep(from) {
    const list = steps();
    for (let i = from; i < list.length; i += 1) {
      if (!responseFor(list[i])) return i;
    }
    return -1;
  }

  function showFeedback(text) {
    answerError.hidden = true;
    answerFeedback.textContent = text;
    answerFeedback.hidden = !text;
  }

  function showAnswerError(text) {
    answerFeedback.hidden = true;
    answerError.textContent = text;
    answerError.hidden = !text;
  }

  function applyLockState(locked) {
    qLockedBadge.hidden = !locked;
    btnSubmit.disabled = locked;
    btnClear.disabled = locked;
    freeTextInput.disabled = locked;
    otherInput.disabled = locked;
    for (const input of choicesContainer.querySelectorAll("input")) {
      input.disabled = locked;
    }
  }

  function renderStep(state) {
    if (stepQuestionId !== state.current_question.id) {
      stepQuestionId = state.current_question.id;
      // Back on a revealed question (the host jumped back): show my answer, read-only.
      stepIndex = nextOpenStep(0);
    }
    // Closed: nothing left to do here, look at the big screen.
    if (state.is_current_question_locked) stepIndex = -1;
    if (stepIndex === -1) {
      renderWait(state);
      showOnly(waitSection);
      return;
    }
    const list = steps();
    stepIndex = Math.min(stepIndex, list.length - 1);
    showOnly(questionSection);
    renderQuestion(state, list[stepIndex], responseFor(list[stepIndex]));
    updateSubmitLabel();
    btnBack.hidden = stepIndex === 0;
  }

  // After answering, or once the host closes the question: what I chose, and where to look next.
  function renderWait(state) {
    const locked = state.is_current_question_locked;
    waitTitle.textContent = locked ? "ปิดรับคำตอบแล้ว" : "ส่งคำตอบแล้ว";
    waitNote.textContent = locked ? "ดูสรุปที่จอใหญ่ได้เลย" : "รอเพื่อน ๆ ตอบให้ครบ แล้วดูสรุปที่จอใหญ่ด้วยกัน";
    btnEdit.hidden = locked;
    myAnswers.replaceChildren();
    const answered = steps().map((q) => [q, responseFor(q)]).filter(([, r]) => r);
    if (!answered.length) {
      myAnswers.appendChild(Object.assign(document.createElement("p"), { className: "my-answers-none", textContent: "ข้อนี้คุณไม่ได้ตอบ" }));
      return;
    }
    answered.forEach(([q, r], i) => {
      const block = document.createElement("div");
      block.className = "my-answer";
      const cap = document.createElement("span");
      cap.className = "my-answer-q";
      cap.textContent = i === 0 ? "คุณเลือก" : questionText(q).replace(/\s*\([^)]*\)\s*$/, "");
      block.appendChild(cap);
      if (q.type === "free_text") {
        const text = document.createElement("p");
        text.className = "my-answer-text";
        text.textContent = r.answer_text || "";
        block.appendChild(text);
      }
      const typedOther = q.type === "multi_select" && r.answer_text ? `อื่น ๆ: ${r.answer_text}` : "";
      for (const cid of r.choice_ids || []) {
        const index = q.choices.findIndex((c) => c.id === cid);
        if (index < 0) continue;
        const row = document.createElement("div");
        row.className = "my-answer-choice";
        row.dataset.c = String(index + 1);  // same colour and number as on the question and the big screen
        const num = document.createElement("span");
        num.className = "choice-num";
        num.textContent = String(index + 1);
        const label = document.createElement("span");
        label.textContent = choiceLabel(q.choices[index]);
        row.append(num, label);
        block.appendChild(row);
      }
      if (typedOther) {
        const text = document.createElement("p");
        text.className = "my-answer-text";
        text.textContent = typedOther;
        block.appendChild(text);
      }
      if (i > 0 && !(r.choice_ids || []).length && !r.answer_text) {
        const text = document.createElement("p");
        text.className = "my-answer-text";
        text.textContent = "ข้าม";
        block.appendChild(text);
      }
      myAnswers.appendChild(block);
    });
  }

  // Under the place question of a later level: where I said I was at the level before (not picked for me).
  function previousNote(q) {
    if (q.id !== currentSession.current_question.id || !myPreviousChoiceIds || !myPreviousChoiceIds.length) return "";
    const labels = myPreviousChoiceIds
      .map((cid) => (q.choices || []).find((c) => c.id === cid))
      .filter(Boolean)
      .map((c) => c.label.replace(/\s*\([^)]*\)\s*$/, ""));
    if (!labels.length) return "";
    const typed = (q.follow_ups || [])
      .filter((f) => f.type === "free_text" && f.show_if.some((cid) => myPreviousChoiceIds.includes(cid)))
      .map((f) => myPrefill[f.id])
      .find(Boolean);
    return `ระดับก่อนคุณเลือก: ${labels.join(", ")}${typed ? ` (${typed})` : ""}`;
  }

  function renderQuestion(state, q, myResponse) {
    qProgress.textContent = q.id === state.current_question.id
      ? `ขั้นที่ ${state.current_question_index} / ${state.total_questions}`
      : `คำถามต่อจากข้อ ${state.current_question_index}`;
    qText.textContent = questionText(q);
    const note = previousNote(q);
    qPrevious.textContent = note;
    qPrevious.hidden = !note;

    if (q.image_url) {
      qImg.src = q.image_url;
      qImg.hidden = false;
    } else {
      qImg.hidden = true;
    }

    const questionChanged = renderedQuestionId !== q.id;
    renderedQuestionId = q.id;

    if (questionChanged) {
      showFeedback("");
      showAnswerError("");
      choicesContainer.replaceChildren();

      otherContainer.hidden = q.type !== "multi_select";
      otherInput.value = q.type === "multi_select" && myResponse && myResponse.answer_text ? myResponse.answer_text : "";
      if (q.type === "free_text") {
        textContainer.hidden = false;
        // Not answered yet at this level: what I typed at the level before is there to keep or change.
        const offered = !myResponse && myPrefill[q.id] ? myPrefill[q.id] : "";
        freeTextInput.value = myResponse && myResponse.answer_text ? myResponse.answer_text : offered;
        textHint.hidden = !offered;
      } else {
        textContainer.hidden = true;
        const inputType = q.type === "single_choice" ? "radio" : "checkbox";
        const selectedSet = new Set(myResponse ? myResponse.choice_ids : []);

        q.choices.forEach((choice, i) => {
          const row = document.createElement("label");
          row.className = "choice-row";
          row.dataset.c = String(i + 1); // each choice keeps its own colour and number, same as on the big screen

          const input = document.createElement("input");
          input.type = inputType;
          input.name = "choice";
          input.value = choice.id;
          input.checked = selectedSet.has(choice.id);

          const num = document.createElement("span");
          num.className = "choice-num";
          num.textContent = String(i + 1);
          num.setAttribute("aria-hidden", "true");

          const span = document.createElement("span");
          span.className = "choice-label";
          span.textContent = choiceLabel(choice);

          row.appendChild(input);
          row.appendChild(num);
          row.appendChild(span);

          if (choice.image_url) {
            const img = document.createElement("img");
            img.src = choice.image_url;
            img.alt = choiceLabel(choice);
            row.appendChild(img);
          }

          choicesContainer.appendChild(row);
        });
      }
    }

    applyLockState(state.is_current_question_locked);
  }

  function renderSession(state, myResponse) {
    currentSession = state;
    currentMyResponse = myResponse;
    sessionTitle.textContent = state.title;

    if (state.status === "LOBBY") {
      renderedQuestionId = null;
      showOnly(lobbySection);
      return;
    }
    if (state.status === "ENDED") {
      renderedQuestionId = null;
      showOnly(endedSection);
      if (!thanked && window.Thanks) {
        thanked = true;
        window.Thanks.show({ title: "ขอบคุณครับ", sub: "ที่มาร่วมกิจกรรมด้วยกัน ดูสรุปที่จอใหญ่ได้เลย", stay: 6000 });
      }
      return;
    }
    if (state.current_question && state.current_question.type === "scene") {
      renderedQuestionId = null;
      stepQuestionId = state.current_question.id;
      sceneTitle.textContent = state.current_question.text;
      showOnly(sceneSection);
      return;
    }
    if (state.current_question) {
      renderStep(state);
    }
  }

  async function syncState() {
    if (!participantId) {
      showOnly(joinSection);
      return false;
    }
    const res = await fetch(
      `/api/sessions/${encodeURIComponent(sessionId)}/participants/${encodeURIComponent(participantId)}`
    );
    if (res.status === 404) {
      localStorage.removeItem(storageKey);
      participantId = null;
      showOnly(joinSection);
      return false;
    }
    if (!res.ok) {
      return false;
    }
    const data = await res.json();
    myAvatar = data.participant.avatar || null;
    myNickname = data.participant.nickname || null;
    myType = data.my_routine_choice_id || null;
    renderedQuestionId = null;
    stepQuestionId = null;
    followUpAnswers = new Map((data.my_follow_up_responses || []).map((r) => [r.question_id, r]));
    myPreviousChoiceIds = data.my_previous_choice_ids || null;
    myPrefill = data.my_prefill || {};
    renderSession(data.session, data.my_response);
    return true;
  }

  function connectWebSocket() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (ws) {
      ws.onclose = null;
      ws.close();
    }

    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const url = `${proto}://${window.location.host}/ws/sessions/${encodeURIComponent(sessionId)}?role=participant`;
    ws = new WebSocket(url);
    ws.onopen = () => {
      connStatus.hidden = true;  // connected: say nothing, only show when it drops
    };
    ws.onmessage = async (event) => {
      const msg = JSON.parse(event.data);
      if (msg.event === "session_updated") {
        const nextState = msg.data;
        const questionChanged =
          !currentSession || currentSession.current_question_id !== nextState.current_question_id;
        if (questionChanged && participantId && nextState.status === "IN_PROGRESS") {
          if (await reloadIfUpdated()) return;
          await syncState();
        } else {
          renderSession(nextState, currentMyResponse);
        }
      }
    };
    ws.onclose = () => {
      connStatus.textContent = "กำลังเชื่อมต่อใหม่";
      connStatus.hidden = false;
      reconnectTimer = setTimeout(async () => {
        if (participantId) {
          const ok = await syncState();
          if (ok) {
            connectWebSocket();
          }
        }
      }, RECONNECT_DELAY_MS);
    };
  }

  joinForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    joinError.hidden = true;
    const age = Number.parseInt(ageInput.value, 10);
    const nickname = nicknameInput.value.trim();
    const avatar = avatarKit ? avatarKit.PRESETS[joinAvatarIndex].id : undefined;

    const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/join`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ age, nickname, avatar }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      joinError.textContent = data.detail || `Join failed (${res.status})`;
      joinError.hidden = false;
      return;
    }
    participantId = data.participant_id;
    localStorage.setItem(storageKey, participantId);
    const ok = await syncState();
    if (ok) {
      connectWebSocket();
    }
  });

  function shownQuestion() {
    return steps()[stepIndex];
  }

  async function sendResponse(payload, feedbackText) {
    if (!participantId || !currentSession || !currentSession.current_question || stepIndex === -1) {
      return;
    }
    const q = shownQuestion();
    const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/responses`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        participant_id: participantId,
        question_id: q.id,
        ...payload,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showAnswerError(data.detail || `Submit failed (${res.status})`);
      return;
    }
    if (q.id === currentSession.current_question.id) {
      currentMyResponse = data.my_response;
      // The server drops follow-up answers the new answer no longer reveals; mirror that here.
      const revealed = new Set(steps().slice(1).map((f) => f.id));
      for (const id of [...followUpAnswers.keys()]) {
        if (!revealed.has(id)) followUpAnswers.delete(id);
      }
    } else if (data.my_response) {
      followUpAnswers.set(q.id, data.my_response);
    } else {
      followUpAnswers.delete(q.id);
    }
    if (q.id.endsWith(ROUTINE_SUFFIX)) {
      myType = data.my_response && data.my_response.choice_ids.length ? data.my_response.choice_ids[0] : null;
      refreshAvatar(true);
    }
    showFeedback(feedbackText);
    if (data.my_response) {
      // On to the very next step, answered or not: going back over answers ("แก้ไข") then passes through each
      // follow-up, a skipped one included, so it can be filled in.
      const next = stepIndex + 1 < steps().length ? stepIndex + 1 : -1;
      if (next !== stepIndex) {
        stepIndex = next;
        renderedQuestionId = null;
        renderStep(currentSession);
        if (stepIndex !== -1) showFeedback("บันทึกข้อก่อนแล้ว มีคำถามต่อข้อนี้");
      }
    }
  }

  btnBack.addEventListener("click", () => {
    stepIndex = Math.max(0, stepIndex - 1);
    renderedQuestionId = null;
    renderStep(currentSession);
  });

  btnEdit.addEventListener("click", () => {
    stepIndex = 0;
    renderedQuestionId = null;
    renderStep(currentSession);
  });

  // A follow-up ("why?", "where?") can be skipped: sent with nothing filled in, the button says so.
  function isEmptyFollowUp() {
    if (!currentSession || !currentSession.current_question || stepIndex < 1) return false;
    const q = shownQuestion();
    if (!q || q.id === currentSession.current_question.id) return false;
    if (q.type === "free_text") return !freeTextInput.value.trim();
    return !choicesContainer.querySelector("input:checked") && !(q.type === "multi_select" && otherInput.value.trim());
  }

  function updateSubmitLabel() {
    btnSubmit.textContent = isEmptyFollowUp() ? "ข้าม" : "ส่งคำตอบ";
  }
  for (const node of [choicesContainer, freeTextInput, otherInput]) {
    node.addEventListener("input", updateSubmitLabel);
    node.addEventListener("change", updateSubmitLabel);
  }

  answerForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!currentSession || !currentSession.current_question) {
      return;
    }
    const q = shownQuestion();
    if (isEmptyFollowUp()) {
      await sendResponse(q.type === "free_text" ? { answer_text: "", skip: true } : { choice_ids: [], skip: true }, "ข้ามแล้ว");
      return;
    }
    if (q.type === "free_text") {
      await sendResponse({ answer_text: freeTextInput.value }, "บันทึกคำตอบแล้ว");
      return;
    }
    const selected = Array.from(choicesContainer.querySelectorAll("input:checked")).map(
      (el) => el.value
    );
    const other = q.type === "multi_select" ? otherInput.value.trim() : "";
    const payload = other ? { choice_ids: selected, answer_text: other } : { choice_ids: selected };
    await sendResponse(payload, selected.length || other ? "บันทึกคำตอบแล้ว" : "ล้างคำตอบแล้ว");
  });

  btnClear.addEventListener("click", async () => {
    if (!currentSession || !currentSession.current_question) {
      return;
    }
    const q = shownQuestion();
    if (q.type === "free_text") {
      freeTextInput.value = "";
      await sendResponse({ answer_text: null }, "ล้างคำตอบแล้ว");
    } else {
      for (const input of choicesContainer.querySelectorAll("input")) {
        input.checked = false;
      }
      otherInput.value = "";
      await sendResponse({ choice_ids: [] }, "ล้างคำตอบแล้ว");
    }
  });

  (async () => {
    const ok = await syncState();
    if (ok) {
      connectWebSocket();
    }
  })();
})();
