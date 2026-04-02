/**
 * Calls the FastAPI review API and renders score, issues, and history.
 */

const API_BASE = "";

function el(id) {
  return document.getElementById(id);
}

function severityClass(sev) {
  if (sev === "error") return "error";
  if (sev === "info") return "info";
  return "";
}

function renderScore(data) {
  const wrap = el("score-wrap");
  const score = data.score;
  let cls = "";
  if (score < 50) cls = "low";
  else if (score < 75) cls = "mid";
  wrap.className = "";
  wrap.innerHTML = `<div class="score ${cls}">${score}</div><div class="meta">Quality score (0–100)</div>`;
  const br = data.score_breakdown;
  if (br) {
    wrap.innerHTML += `<div class="meta">Penalties — nesting: ${br.nesting_penalty.toFixed(
      1
    )}, long functions: ${br.long_function_penalty.toFixed(1)}, warnings: ${br.warning_penalty.toFixed(
      1
    )}, smells: ${br.smell_penalty.toFixed(1)}</div>`;
  }
}

function renderComplexity(data) {
  const c = data.complexity_estimate;
  const w = el("complexity-wrap");
  if (!c) {
    w.textContent = "";
    return;
  }
  w.innerHTML = `<strong>${c.label}</strong> — ${c.description}`;
}

function renderIssues(issues) {
  const wrap = el("issues-wrap");
  if (!issues || issues.length === 0) {
    wrap.className = "empty";
    wrap.textContent = "No issues detected.";
    return;
  }
  wrap.className = "";
  wrap.innerHTML = issues
    .map(
      (i) =>
        `<div class="issue ${severityClass(i.severity)}"><div class="cat">${escapeHtml(
          i.category || ""
        )}</div><div>${escapeHtml(i.message || "")}</div>${
          i.line ? `<div class="meta">Line ${i.line}</div>` : ""
        }</div>`
    )
    .join("");
}

function renderSuggestions(list) {
  const ul = el("suggestions-wrap");
  if (!list || list.length === 0) {
    ul.className = "empty";
    ul.innerHTML = "";
    ul.textContent = "No suggestions.";
    return;
  }
  ul.className = "";
  ul.innerHTML = list.map((s) => `<li>${escapeHtml(s)}</li>`).join("");
}

function escapeHtml(s) {
  const d = document.createElement("div");
  d.textContent = s;
  return d.innerHTML;
}

async function analyze() {
  const code = el("code-input").value;
  const res = await fetch(`${API_BASE}/analyze-code`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    alert("Analysis failed: " + (err.detail?.message || res.statusText));
    return;
  }
  const data = await res.json();
  renderScore(data);
  renderComplexity(data);
  renderIssues(data.issues);
  renderSuggestions(data.suggestions);
  loadHistory();
}

async function loadHistory() {
  const list = el("history-list");
  try {
    const res = await fetch(`${API_BASE}/analysis-history?limit=20`);
    if (!res.ok) throw new Error(res.statusText);
    const rows = await res.json();
    if (!rows.length) {
      list.className = "empty";
      list.textContent = "No saved analyses yet.";
      return;
    }
    list.className = "";
    list.innerHTML = rows
      .map(
        (r) =>
          `<div class="hist-item" data-id="${r.id}"><strong>#${r.id}</strong> score ${r.score} — ${escapeHtml(
            r.code_preview
          )}<div class="meta">${escapeHtml(r.created_at)}</div></div>`
      )
      .join("");
  } catch (e) {
    list.className = "empty";
    list.textContent = "Could not load history.";
  }
}

el("btn-analyze").addEventListener("click", analyze);
el("btn-clear").addEventListener("click", () => {
  el("code-input").value = "";
});
el("file-input").addEventListener("change", (ev) => {
  const f = ev.target.files && ev.target.files[0];
  if (!f) return;
  const reader = new FileReader();
  reader.onload = () => {
    el("code-input").value = reader.result;
  };
  reader.readAsText(f);
});

loadHistory();
