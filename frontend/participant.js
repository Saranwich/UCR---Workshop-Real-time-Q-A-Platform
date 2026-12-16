(() => {
  const RECONNECT_DELAY_MS = 2000;
  const pathParts = window.location.pathname.split("/").filter(Boolean);
  const sessionId = decodeURIComponent(pathParts[pathParts.length - 1] || "");
  const storageKey = `ucr_pid_${sessionId}`;

  const sessionTitle = document.getElementById("session-title");
  const connStatus = document.getElementById("conn-status");

  const joinSection = document.getElementById("join-section");
  const joinForm = document.getElementById("join-form");
  const ageInput = document.getElementById("age-input");
  const joinError = document.getElementById("join-error");

  const lobbySection = document.getElementById("lobby-section");
  const questionSection = document.getElementById("question-section");
  const endedSection = document.getElementById("ended-section");
  const waitSection = document.getElementById("wait-section");
  const sceneSection = document.getElementById("scene-section");
  const sceneTitle = document.getElementById("scene-title");
  const btnBack = document.getElementById("btn-back");
  const btnEdit = document.getElementById("btn-edit");

  const qProgress = document.getElementById("q-progress");
  const qLockedBadge = document.getElementById("q-locked-badge");
  const qText = document.getElementById("q-text");
  const qImg = document.getElementById("q-img");
  const choicesContainer = document.getElementById("choices-container");
  const textContainer = document.getElementById("text-container");
  const freeTextInput = document.getElementById("free-text-input");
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
  let stepQuestionId = null;  // main question the step position below belongs to
  let stepIndex = 0;  // position in steps(); -1 = finished, waiting for the host
  let ws = null;
  let reconnectTimer = null;

  function showOnly(section) {
    joinSection.hidden = section !== joinSection;
    lobbySection.hidden = section !== lobbySection;
    questionSection.hidden = section !== questionSection;
    waitSection.hidden = section !== waitSection;
    sceneSection.hidden = section !== sceneSection;
    endedSection.hidden = section !== endedSection;
  }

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
      (f) => f.show_if.some((cid) => picked.has(cid)) && (!f.only_if_changed || changedSincePrevious(picked)),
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

  function responseFor(question) {
    return question.id === currentSession.current_question.id ? currentMyResponse : followUpAnswers.get(question.id) || null;
  }

  // First unanswered question from `from` on; -1 when everything is answered and the step has follow-ups.
  function nextOpenStep(from) {
    const list = steps();
    for (let i = from; i < list.length; i += 1) {
      if (!responseFor(list[i])) return i;
    }
    const hasFollowUps = (currentSession.current_question.follow_ups || []).length > 0;
    return hasFollowUps ? -1 : Math.min(from, list.length - 1);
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
    for (const input of choicesContainer.querySelectorAll("input")) {
      input.disabled = locked;
    }
  }

  function renderStep(state) {
    if (stepQuestionId !== state.current_question.id) {
      stepQuestionId = state.current_question.id;
      // Back on a revealed question (the host jumped back): show my answer, read-only.
      stepIndex = state.is_current_question_locked ? 0 : nextOpenStep(0);
    }
    if (stepIndex === -1) {
      showOnly(waitSection);
      btnEdit.disabled = state.is_current_question_locked;
      return;
    }
    const list = steps();
    stepIndex = Math.min(stepIndex, list.length - 1);
    showOnly(questionSection);
    renderQuestion(state, list[stepIndex], responseFor(list[stepIndex]));
    btnBack.hidden = stepIndex === 0;
  }

  function renderQuestion(state, q, myResponse) {
    qProgress.textContent = q.id === state.current_question.id
      ? `ขั้นที่ ${state.current_question_index} / ${state.total_questions}`
      : `คำถามต่อจากข้อ ${state.current_question_index}`;
    qText.textContent = questionText(q);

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

      if (q.type === "free_text") {
        textContainer.hidden = false;
        freeTextInput.value = myResponse && myResponse.answer_text ? myResponse.answer_text : "";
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
          span.textContent = choice.label;

          row.appendChild(input);
          row.appendChild(num);
          row.appendChild(span);

          if (choice.image_url) {
            const img = document.createElement("img");
            img.src = choice.image_url;
            img.alt = choice.label;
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
    renderedQuestionId = null;
    stepQuestionId = null;
    followUpAnswers = new Map((data.my_follow_up_responses || []).map((r) => [r.question_id, r]));
    myPreviousChoiceIds = data.my_previous_choice_ids || null;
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
    connStatus.textContent = "กำลังเชื่อมต่อ";
    connStatus.classList.remove("live");

    ws = new WebSocket(url);
    ws.onopen = () => {
      connStatus.textContent = "ออนไลน์";
      connStatus.classList.add("live");
    };
    ws.onmessage = async (event) => {
      const msg = JSON.parse(event.data);
      if (msg.event === "session_updated") {
        const nextState = msg.data;
        const questionChanged =
          !currentSession || currentSession.current_question_id !== nextState.current_question_id;
        if (questionChanged && participantId && nextState.status === "IN_PROGRESS") {
          await syncState();
        } else {
          renderSession(nextState, currentMyResponse);
        }
      }
    };
    ws.onclose = () => {
      connStatus.textContent = "กำลังเชื่อมต่อใหม่";
      connStatus.classList.remove("live");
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

    const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}/join`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ age }),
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
    showFeedback(feedbackText);
    if (data.my_response) {
      const next = nextOpenStep(stepIndex + 1);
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

  answerForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!currentSession || !currentSession.current_question) {
      return;
    }
    const q = shownQuestion();
    if (q.type === "free_text") {
      await sendResponse({ answer_text: freeTextInput.value }, "บันทึกคำตอบแล้ว");
      return;
    }
    const selected = Array.from(choicesContainer.querySelectorAll("input:checked")).map(
      (el) => el.value
    );
    await sendResponse({ choice_ids: selected }, selected.length ? "บันทึกคำตอบแล้ว" : "ล้างคำตอบแล้ว");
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
