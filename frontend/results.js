// Result bars shared by the big screen and the combined summary.
window.Results = (() => {
  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // One bar per choice; the most chosen (ties included) get a "มากที่สุด" tag. Returns rows by choice id.
  // skipEmpty leaves out choices nobody picked (long reason lists under each place).
  function renderBars(container, results, answered, skipEmpty = false) {
    const rows = new Map();
    if (results.question_type === "free_text") {
      for (const answer of results.free_text_answers) container.appendChild(el("div", "text-answer", answer));
      return rows;
    }
    const totalBase = Math.max(answered, 1);
    const most = Math.max(0, ...results.choice_counts.map((c) => c.count));
    results.choice_counts.forEach((item, i) => {
      if (skipEmpty && item.count === 0) return;
      const row = el("div", "bar-row");
      row.dataset.c = String(i + 1); // same colour and number as the choice on the phones
      const labelRow = el("div", "bar-label");
      const left = el("span", "");
      left.append(el("span", "choice-num", String(i + 1)), item.label);
      if (most > 0 && item.count === most) left.appendChild(el("span", "top-tag", "มากที่สุด"));
      const pct = Math.round((item.count / totalBase) * 100);
      labelRow.append(left, el("strong", "", `${item.count} คน · ${pct}%`));
      const track = el("div", "bar-track");
      const fill = el("div", "bar-fill");
      fill.style.width = `${Math.min(100, pct)}%`;
      track.appendChild(fill);
      row.append(labelRow, track);
      container.appendChild(row);
      rows.set(item.choice_id, row);
    });
    return rows;
  }

  const quoted = (labels) => labels.map((l) => `"${l}"`).join(" หรือ ");

  function followUpBox(f) {
    const box = el("div", "follow-up-results");
    box.appendChild(el("h3", "", `↳ ${f.text}`));
    const who = f.only_if_changed ? `คนที่ย้ายมา ${quoted(f.show_if_labels)}` : `คนที่เลือก ${quoted(f.show_if_labels)}`;
    if (f.small_group) {
      box.appendChild(el("p", "", `ถาม${who} · ตอบ ${f.answered_count} คน น้อยกว่า 3 คน จึงไม่แสดงตัวเลข เพื่อไม่ให้รู้ว่าใครตอบ`));
      return box;
    }
    box.appendChild(el("p", "", `จาก ${f.eligible_count} ${who} · ตอบ ${f.answered_count} คน`));
    renderBars(box, f.results, f.answered_count, true);
    return box;
  }

  // Main question bars, each follow-up placed right under the last choice that reveals it.
  function renderQuestionResults(container, results, answered, followUps) {
    const rows = renderBars(container, results, answered);
    const lastPlaced = new Map();
    for (const f of followUps || []) {
      if (f.eligible_count === 0) continue; // nobody was asked it
      const anchors = f.show_if.map((id) => rows.get(id)).filter(Boolean);
      const anchor = anchors[anchors.length - 1];
      const box = followUpBox(f);
      if (!anchor) {
        container.appendChild(box);
        continue;
      }
      (lastPlaced.get(anchor) || anchor).after(box);
      lastPlaced.set(anchor, box);
    }
  }

  return { el, renderBars, renderQuestionResults };
})();
