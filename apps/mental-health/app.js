const QUESTIONS = [
  {
    title: "Depuis quelques jours, comment décrirais-tu ton humeur ?",
    label: "Mon humeur",
    hint: "Tu peux simplement nommer ce qui est là, sans chercher à le corriger."
  },
  {
    title: "Qu’est-ce qui te demande le plus d’énergie au quotidien en ce moment ?",
    label: "Mon énergie",
    hint: "Pense aux petites choses comme aux grandes : commencer, décider, répondre, sortir…"
  },
  {
    title: "Comment se passent ton sommeil et tes temps de repos ?",
    label: "Mon repos",
    hint: "Qu’est-ce qui t’aide à récupérer, même un peu ? Qu’est-ce qui rend le repos difficile ?"
  },
  {
    title: "Y a-t-il des moments ou des activités qui t’apportent encore un peu d’intérêt ou de soulagement ?",
    label: "Ce qui me fait du bien",
    hint: "Un petit moment compte aussi. Tu peux décrire ce qui change alors pour toi."
  },
  {
    title: "Comment te sens-tu dans tes relations et dans ton lien aux autres ?",
    label: "Mes liens",
    hint: "Tu peux penser aux personnes auprès desquelles tu te sens libre, soutenu·e ou au contraire seul·e."
  },
  {
    title: "Quelles pensées sur toi-même reviennent souvent ces jours-ci ?",
    label: "Mon regard sur moi",
    hint: "Note ce que tu remarques, sans avoir à le juger ni à le résoudre maintenant."
  },
  {
    title: "Qu’est-ce qui te manque le plus ou te semble le plus difficile à satisfaire en ce moment ?",
    label: "Ce qui me manque",
    hint: "Les cartes peuvent t’aider à mettre un mot sur un besoin, même si tu hésites."
  },
  {
    title: "Quel petit soutien ou changement pourrait rendre les prochaines 24 heures un peu plus faciles ?",
    label: "Un prochain petit pas",
    hint: "Il n’est pas nécessaire d’avoir un grand plan. Une aide concrète ou un pas minuscule suffit."
  },
  {
    title: "Qu’est-ce qui occupe le plus tes pensées en ce moment ?",
    label: "Pensées du moment",
    hint: "Une préoccupation, une question, quelque chose que tu anticipes ou une pensée qui revient souvent… Tu peux simplement poser les mots qui te viennent, sans chercher à tout démêler."
  },
  {
    title: "De quoi aurais-tu le plus besoin aujourd’hui ?",
    label: "Besoins aujourd'hui",
    hint: "Cela peut être quelque chose de concret, comme du repos ou de l’aide, ou quelque chose de plus intérieur, comme de la sécurité, de la douceur ou de la clarté. Essaie de partir de ce qui te ferait du bien, là, aujourd’hui."
  }
];

const STORAGE_KEY = "reperes-carnet-besoins-v1";
const QUESTIONNAIRE_ID_KEY = "reperes-carnet-besoins-id-v1";
const root = document.getElementById("app");
let cards = [];
let state = freshState();
let activeQuestion = 0;
let view = "journey";
let libraryOpen = false;
let searchTerm = "";
let saveTimer = null;
let aiAnalysis = { status: "idle", result: "", error: "" };
let aiAnalysisRequest = 0;
let uploadStatus = { status: "idle", message: "" };

function freshState(id = 1) {
  return {
    version: 1,
    id,
    createdAt: null,
    lastUpdated: null,
    status: "in-progress",
    answers: QUESTIONS.map(() => ""),
    needs: QUESTIONS.map(() => []),
  };
}

function loadState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return freshState(getNextQuestionnaireId());
    const saved = JSON.parse(raw);
    if (!saved || !Array.isArray(saved.answers) || !Array.isArray(saved.needs)) return freshState(getNextQuestionnaireId());
    const id = Number.isInteger(saved.id) && saved.id > 0 ? saved.id : getNextQuestionnaireId();
    rememberQuestionnaireId(id);
    const next = freshState(id);
    next.answers = QUESTIONS.map((_, index) => typeof saved.answers[index] === "string" ? saved.answers[index] : "");
    next.needs = QUESTIONS.map((_, index) => Array.isArray(saved.needs[index]) ? saved.needs[index].filter(isValidNeed) : []);
    next.createdAt = saved.createdAt || saved.updatedAt || null;
    next.lastUpdated = saved.lastUpdated || saved.updatedAt || next.createdAt;
    next.status = saved.status === "completed" ? "completed" : "in-progress";
    return next;
  } catch {
    return freshState(getNextQuestionnaireId());
  }
}

function rememberQuestionnaireId(id) {
  try {
    const current = Number(localStorage.getItem(QUESTIONNAIRE_ID_KEY)) || 0;
    if (id > current) localStorage.setItem(QUESTIONNAIRE_ID_KEY, String(id));
  } catch { /* La session reste utilisable si le stockage est indisponible. */ }
}

function getNextQuestionnaireId() {
  try {
    const next = (Number(localStorage.getItem(QUESTIONNAIRE_ID_KEY)) || 0) + 1;
    localStorage.setItem(QUESTIONNAIRE_ID_KEY, String(next));
    return next;
  } catch {
    return (state?.id || 0) + 1;
  }
}

function isValidNeed(item) {
  return item && Number.isInteger(Number(item.cardId)) && typeof item.note === "string" && [1, 2, 3].includes(Number(item.level));
}

async function init() {
  try {
    const response = await fetch("data/cards.json");
    if (!response.ok) throw new Error("Le catalogue des cartes ne peut pas être chargé.");
    cards = await response.json();
    state = loadState();
    render();
  } catch (error) {
    root.innerHTML = `<section class="error-panel"><p class="eyebrow">Repères · carnet de besoins</p><h1>Le carnet n’a pas pu s’ouvrir.</h1><p>${escapeHtml(error.message)} Vérifie que tu as lancé l’application avec un petit serveur local, comme indiqué dans le fichier README.</p></section>`;
  }
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, char => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
}

function getCard(id) {
  return cards.find(card => card.id === Number(id));
}

function completedCount() {
  return QUESTIONS.reduce((total, _, index) => total + ((state.answers[index].trim() || state.needs[index].length) ? 1 : 0), 0);
}

function render() {
  if (!cards.length) return;
  root.innerHTML = view === "summary" ? renderSummary() : renderJourney();
}

function renderTopbar() {
  return `<header class="topbar">
    <a class="brand" href="#" data-action="home" aria-label="Repères, revenir au carnet">
      <span class="brand-mark" aria-hidden="true"><i></i><i></i><i></i></span>
      <span class="brand-name">REPÈRES<small>Carnet de besoins</small></span>
    </a>
    <div class="topbar-actions">
      <span class="save-state">Enregistré sur cet appareil</span>
      <button class="text-button" type="button" data-action="new-questionnaire">${icon("plus")} Nouveau questionnaire</button>
      <button class="text-button" type="button" data-action="complete" ${uploadStatus.status === "loading" || state.status === "completed" ? "disabled" : ""}>${uploadStatus.status === "loading" ? "Envoi…" : "Terminé"}</button>
      <button class="text-button" type="button" data-action="summary">${icon("book")} Voir la synthèse</button>
    </div>
  </header>`;
}

function renderJourney() {
  const question = QUESTIONS[activeQuestion];
  const progress = Math.round((completedCount() / QUESTIONS.length) * 100);
  return `${renderTopbar()}
    <main class="page-shell">
      <div class="page-heading">
        <div><p class="eyebrow">Un espace pour faire le point</p><h1>Explorer ce dont tu as besoin.</h1><p class="heading-copy">Prends les questions dans l’ordre qui te convient. Tu peux écrire, choisir des cartes, ou simplement passer.</p></div>
        <div class="progress-compact" aria-label="${completedCount()} question(s) explorée(s) sur ${QUESTIONS.length}">
          <div class="progress-copy"><span>Ta progression</span><strong>${completedCount()} / ${QUESTIONS.length}</strong></div>
          <div class="progress-track"><div class="progress-fill" style="width:${progress}%"></div></div>
        </div>
      </div>
      <div class="workspace">
        <aside class="sidebar" aria-label="Questions du carnet">
          <div class="sidebar-heading"><span>TON PARCOURS</span><span>${QUESTIONS.length} étapes</span></div>
          <nav class="question-nav">${QUESTIONS.map((item, index) => {
            const done = state.answers[index].trim() || state.needs[index].length;
            return `<button type="button" data-action="question" data-index="${index}" class="${index === activeQuestion ? "active " : ""}${done ? "done" : ""}" ${index === activeQuestion ? 'aria-current="step"' : ""}>
              <span class="question-index">${String(index + 1).padStart(2, "0")}</span><span class="nav-label">${escapeHtml(item.label)}</span>${done ? '<span class="nav-check" aria-label="complété">✓</span>' : ""}
            </button>`;
          }).join("")}</nav>
          <div class="sidebar-note">${icon("leaf")}<p>Tu peux faire une pause, revenir plus tard, ou laisser une question sans réponse.</p></div>
        </aside>
        <section class="stage" aria-labelledby="question-title">
          <div class="stage-topline"><span class="step-label">QUESTION <span>${String(activeQuestion + 1).padStart(2, "0")}</span> / ${String(QUESTIONS.length).padStart(2, "0")}</span><span class="optional-label">À ton rythme</span></div>
          <h2 id="question-title">${escapeHtml(question.title)}</h2>
          <p class="question-hint">${escapeHtml(question.hint)}</p>
          <label class="field-label" for="answer-field">Ce que j’aimerais noter</label>
          <textarea id="answer-field" class="answer-field" data-answer placeholder="Quelques mots suffisent. Tu peux aussi laisser cet espace vide…">${escapeHtml(state.answers[activeQuestion])}</textarea>
          <p class="field-helper">Ta réponse reste privée et enregistrée dans ce navigateur.</p>
          <div class="section-divider"></div>
          <div class="needs-header"><div><h3>Les besoins qui me parlent</h3><p>Choisis une ou plusieurs cartes pour cette question.</p></div><button class="text-button primary" type="button" data-action="open-library">${icon("plus")} Explorer les cartes</button></div>
          <div class="needs-list">${renderNeeds(activeQuestion)}</div>
          <div class="stage-footer">
            <button class="text-button ghost" type="button" data-action="previous" ${activeQuestion === 0 ? "disabled" : ""}>${icon("arrow-left")} Précédente</button>
            <div class="right-actions"><button class="text-button ghost" type="button" data-action="next">${activeQuestion === QUESTIONS.length - 1 ? "Terminer" : "Passer"} ${icon("arrow-right")}</button><button class="text-button primary" type="button" data-action="next">${activeQuestion === QUESTIONS.length - 1 ? "Voir ma synthèse" : "Continuer"} ${icon("arrow-right")}</button></div>
          </div>
          <p class="question-footnote"><strong>Un repère, pas un diagnostic.</strong> Ce carnet peut soutenir ta réflexion, mais ne remplace pas l’avis d’un·e professionnel·le de santé.</p>
        </section>
      </div>
    </main>${libraryOpen ? renderLibrary() : ""}`;
}

function renderNeeds(questionIndex) {
  const chosen = state.needs[questionIndex];
  if (!chosen.length) return `<div class="empty-needs"><span class="empty-needs-icon">${icon("spark")}</span><div><strong>Aucune carte choisie pour le moment</strong><p>Tu peux parcourir les cartes et garder celles qui font écho à ta réponse.</p></div></div>`;
  return chosen.map((item, index) => {
    const card = getCard(item.cardId);
    if (!card) return "";
    return `<article class="need-entry">
      <img class="need-thumb" src="${escapeHtml(card.image)}" alt="Carte ${escapeHtml(card.title)}" loading="lazy" />
      <div class="need-content">
        <div class="need-title-row"><div><p class="need-title">${escapeHtml(card.title)}</p><p class="need-related">${escapeHtml(card.related.join(" · "))}</p></div><button class="remove-need" type="button" data-action="remove-need" data-index="${index}" aria-label="Retirer ${escapeHtml(card.title)}">${icon("close")}</button></div>
        <div class="intensity-area"><span class="intensity-label">Ce besoin est présent :</span><div class="intensity-options" role="group" aria-label="Niveau du besoin ${escapeHtml(card.title)}">${[1, 2, 3].map(level => `<button type="button" class="intensity-button ${Number(item.level) === level ? "selected" : ""}" data-action="level" data-index="${index}" data-level="${level}" aria-pressed="${Number(item.level) === level}" aria-label="${["", "Un peu", "Moyen", "Beaucoup"][level]}"><span class="shade-dot level-${level}" aria-hidden="true"></span>${["", "Un peu", "Moyen", "Beaucoup"][level]}</button>`).join("")}</div></div>
        <label class="field-label" for="reason-${questionIndex}-${index}">Pourquoi ai-je choisi ce besoin ?</label><textarea id="reason-${questionIndex}-${index}" class="reason-field" data-need-note data-index="${index}" placeholder="Ce besoin me parle parce que…">${escapeHtml(item.note)}</textarea>
      </div>
    </article>`;
  }).join("");
}

function renderLibrary() {
  const normalized = searchTerm.trim().toLocaleLowerCase("fr");
  const visibleCount = cards.filter(card => `${card.title} ${card.related.join(" ")}`.toLocaleLowerCase("fr").includes(normalized)).length;
  const selectedIds = new Set(state.needs[activeQuestion].map(item => Number(item.cardId)));
  return `<div class="modal-backdrop" data-action="backdrop">
    <section class="library-modal" role="dialog" aria-modal="true" aria-labelledby="library-title">
      <div class="modal-header"><div><p class="eyebrow">Bibliothèque de cartes · question ${String(activeQuestion + 1).padStart(2, "0")}</p><h2 id="library-title">Quel besoin te parle ?</h2><p>Tu peux choisir plusieurs cartes. Les cartes originales s’ouvrent au clic sur leur image.</p></div><button class="icon-button" type="button" data-action="close-library" aria-label="Fermer">${icon("close")}</button></div>
      <div class="library-tools"><div class="search-wrap">${icon("search")}<input class="search-field" type="search" value="${escapeHtml(searchTerm)}" placeholder="Rechercher une carte ou un mot associé" aria-label="Rechercher parmi les cartes" data-search /></div><span class="results-count" data-results-count>${visibleCount} cartes</span></div>
      <div class="library-grid" data-library-grid>${cards.map(card => {
        const query = `${card.title} ${card.related.join(" ")}`.toLocaleLowerCase("fr");
        const added = selectedIds.has(card.id);
        return `<article class="card-tile" data-card-tile data-search-text="${escapeHtml(query)}">
          <a class="card-image-link" href="${escapeHtml(card.pdf)}" target="_blank" rel="noreferrer" title="Ouvrir le PDF original de ${escapeHtml(card.title)}"><img src="${escapeHtml(card.image)}" alt="${escapeHtml(card.title)}" loading="lazy" /></a>
          <div class="card-tile-content"><h3>${escapeHtml(card.title)}</h3><p>${escapeHtml(card.related.join(" · "))}</p><button class="add-card-button ${added ? "is-added" : ""}" type="button" data-action="add-need" data-card-id="${card.id}" ${added ? "disabled" : ""}>${added ? `${icon("check")} Ajoutée` : `${icon("plus")} Ajouter à cette question`}</button></div>
        </article>`;
      }).join("")}</div>
    </section>
  </div>`;
}

function renderSummary() {
  const selectedTotal = state.needs.reduce((total, list) => total + list.length, 0);
  return `${renderTopbar()}<main class="summary-page">
    <div class="summary-toolbar"><button class="text-button" type="button" data-action="back-to-questions">${icon("arrow-left")} Retour aux questions</button><div><button class="text-button" type="button" data-action="export">${icon("download")} Télécharger</button><button class="text-button" type="button" data-action="upload" ${uploadStatus.status === "loading" ? "disabled" : ""}>${uploadStatus.status === "loading" ? "Envoi…" : "Envoyer à l’ingestion"}</button><button class="text-button" type="button" data-action="print">${icon("print")} Imprimer</button></div></div>
    ${uploadStatus.message ? `<p class="upload-message ${uploadStatus.status === "error" ? "is-error" : "is-success"}" role="status">${escapeHtml(uploadStatus.message)}</p>` : ""}
    <section class="summary-card"><p class="eyebrow">Ton carnet · ${selectedTotal} besoin${selectedTotal > 1 ? "s" : ""} choisi${selectedTotal > 1 ? "s" : ""}</p><h1>Ma synthèse</h1><p class="summary-intro">Un aperçu de ce que tu as noté. Tu peux le modifier à tout moment en revenant aux questions.</p>
      ${QUESTIONS.map((question, index) => {
        const needs = state.needs[index];
        const answer = state.answers[index].trim();
        return `<section class="summary-question"><h2>${escapeHtml(question.title)}</h2>${answer ? `<p class="summary-answer">${escapeHtml(answer)}</p>` : ""}${needs.length ? `<div class="summary-needs">${needs.map(item => {
          const card = getCard(item.cardId);
          if (!card) return "";
          return `<article class="summary-need"><img src="${escapeHtml(card.image)}" alt="" loading="lazy" /><div><strong>${escapeHtml(card.title)} · ${["", "Un peu", "Moyen", "Beaucoup"][Number(item.level)]}</strong><span>${escapeHtml(card.related.join(" · "))}</span>${item.note.trim() ? `<p>${escapeHtml(item.note)}</p>` : ""}</div></article>`;
        }).join("")}</div>` : !answer ? `<div class="summary-empty">Aucune réponse ni carte choisie.</div>` : ""}</section>`;
      }).join("")}
      ${renderAiAnalysis()}
      <p class="summary-disclaimer">Cet outil accompagne une réflexion personnelle et ne pose pas de diagnostic. Si ce que tu traverses pèse sur ton quotidien, tu peux en parler à un·e professionnel·le de santé ou à une personne de confiance.</p>
    </section>
    <div class="summary-actions"><button class="text-button primary" type="button" data-action="back-to-questions">${icon("arrow-left")} Reprendre mon carnet</button><button class="text-button" type="button" data-action="new-questionnaire">${icon("plus")} Nouveau questionnaire</button></div>
  </main>`;
}

function renderAiAnalysis() {
  const hasContent = state.answers.some(answer => answer.trim()) || state.needs.some(needs => needs.length > 0);
  const loading = aiAnalysis.status === "loading";
  const buttonLabel = loading ? "Analyse en cours…" : aiAnalysis.result ? "Relancer l’analyse" : "Lancer l’analyse";
  return `<section class="ai-analysis" data-ai-analysis aria-labelledby="ai-analysis-title">
    <div class="ai-analysis-heading"><div><p class="eyebrow">Dans ton environnement local</p><h2 id="ai-analysis-title">Une lecture par IA</h2><p>Une mise en perspective bienveillante de tes réponses et des besoins choisis.</p></div><button class="text-button primary" type="button" data-action="analyze" ${!hasContent || loading ? "disabled" : ""}>${buttonLabel}</button></div>
    <p class="ai-analysis-privacy">Ton carnet est transmis au service local d’analyse et au modèle Ollama pour produire cette lecture. L’IA peut se tromper et ne pose pas de diagnostic. Le résultat reste dans cette page et n’est pas enregistré dans le carnet.</p>
    ${!hasContent ? '<p class="ai-analysis-message">Réponds à une question ou choisis une carte pour lancer l’analyse.</p>' : ""}
    ${loading ? '<p class="ai-analysis-message" role="status">L’analyse peut prendre un peu de temps, surtout au premier lancement du modèle.</p>' : ""}
    ${aiAnalysis.error ? `<p class="ai-analysis-error" role="alert">${escapeHtml(aiAnalysis.error)}</p>` : ""}
    ${aiAnalysis.result ? `<div class="ai-analysis-result" role="region" aria-label="Résultat de l’analyse">${escapeHtml(aiAnalysis.result)}</div>` : ""}
  </section>`;
}

function buildAnalysisPayload() {
  return {
    questions: QUESTIONS.map((question, index) => ({
      tag: String(index + 1).padStart(2, "0"),
      question: question.title,
      answer: state.answers[index].trim(),
      needs: state.needs[index].map(item => {
        const card = getCard(item.cardId);
        return card ? {
          title: card.title,
          related: card.related,
          level: ["", "Un peu", "Moyen", "Beaucoup"][Number(item.level)],
          reason: item.note.trim()
        } : null;
      }).filter(Boolean)
    })).filter(entry => entry.answer || entry.needs.length)
  };
}

async function analyzeJournal() {
  if (aiAnalysis.status === "loading") return;
  const payload = buildAnalysisPayload();
  if (!payload.questions.length) return;
  const requestId = ++aiAnalysisRequest;
  aiAnalysis = { status: "loading", result: "", error: "" };
  updateAiAnalysisPanel();
  try {
    const response = await fetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const result = await response.json().catch(() => ({}));
    if (requestId !== aiAnalysisRequest) return;
    if (!response.ok) throw new Error(result.error || "L’analyse n’a pas pu être réalisée.");
    if (typeof result.analysis !== "string" || !result.analysis.trim()) throw new Error("Ollama n’a pas renvoyé de texte d’analyse.");
    aiAnalysis = { status: "done", result: result.analysis.trim(), error: "" };
  } catch (error) {
    if (requestId !== aiAnalysisRequest) return;
    aiAnalysis = { status: "error", result: "", error: error.message || "Impossible de joindre le serveur local." };
  }
  updateAiAnalysisPanel();
}

function updateAiAnalysisPanel() {
  const panel = root.querySelector("[data-ai-analysis]");
  if (panel) panel.outerHTML = renderAiAnalysis();
}

function invalidateAiAnalysis() {
  aiAnalysisRequest++;
  aiAnalysis = { status: "idle", result: "", error: "" };
  updateAiAnalysisPanel();
}

function saveState() {
  touchState();
  persistState();
}

function persistState() {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(state)); } catch { /* Le carnet reste utilisable en mémoire si le stockage est indisponible. */ }
}

function touchState() {
  const now = new Date().toISOString();
  if (!state.createdAt) state.createdAt = now;
  state.lastUpdated = now;
  if (state.status === "completed") state.status = "in-progress";
}

function scheduleSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveState, 180);
}

function addNeed(cardId) {
  const list = state.needs[activeQuestion];
  if (!list.some(item => Number(item.cardId) === Number(cardId))) list.push({ cardId: Number(cardId), level: 1, note: "" });
  invalidateAiAnalysis();
  saveState();
  render();
}

function buildSummaryPayload() {
  return {
    application: "Repères — carnet de besoins",
    version: 1,
    id: state.id,
    createdAt: state.createdAt,
    lastupdated: state.lastUpdated || state.createdAt,
    status: state.status,
    questions: QUESTIONS.map((question, index) => ({
      tag: String(index + 1).padStart(2, "0"),
      question: question.title,
      answer: state.answers[index],
      needs: state.needs[index].map(item => {
        const card = getCard(item.cardId);
        return { title: card?.title || "", related: card?.related || [], level: Number(item.level), levelLabel: ["", "Un peu", "Moyen", "Beaucoup"][Number(item.level)], reason: item.note };
      })
    })),
    ...(aiAnalysis.result.trim() ? { analysis: aiAnalysis.result.trim() } : {})
  };
}

function downloadSummary() {
  const payload = buildSummaryPayload();
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `mon-carnet-besoins-${new Date().toISOString().slice(0, 10)}.json`;
  link.click();
  URL.revokeObjectURL(url);
}

async function uploadSummary() {
  if (uploadStatus.status === "loading") return;
  uploadStatus = { status: "loading", message: "" };
  render();
  try {
    const response = await fetch("/api/upload-mental-health", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildSummaryPayload())
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.error || `Erreur HTTP ${response.status}`);
    uploadStatus = { status: "success", message: "La synthèse a été envoyée à l’ingestion." };
  } catch (error) {
    uploadStatus = { status: "error", message: `Échec de l’envoi : ${error.message || "erreur réseau"}` };
  }
  render();
}

async function completeQuestionnaire() {
  if (uploadStatus.status === "loading" || state.status === "completed") return;
  clearTimeout(saveTimer);
  if (!state.createdAt) state.createdAt = new Date().toISOString();
  if (!state.lastUpdated) state.lastUpdated = state.createdAt;
  state.status = "completed";
  persistState();
  await uploadSummary();
}

async function startNewQuestionnaire() {
  if (state.status !== "completed" && window.confirm("Terminer le questionnaire en cours et l’envoyer à l’ingestion avant d’en commencer un nouveau ?")) {
    await completeQuestionnaire();
    if (uploadStatus.status !== "success") return;
  } else if (state.status !== "completed") {
    return;
  } else if (uploadStatus.status !== "success") {
    await uploadSummary();
    if (uploadStatus.status !== "success") return;
  }
  clearTimeout(saveTimer);
  state = freshState(getNextQuestionnaireId());
  activeQuestion = 0;
  view = "journey";
  uploadStatus = { status: "idle", message: "" };
  invalidateAiAnalysis();
  persistState();
  render();
  window.scrollTo(0, 0);
}

root.addEventListener("click", event => {
  const button = event.target.closest("[data-action]");
  if (!button) return;
  const action = button.dataset.action;
  if (action === "backdrop" && event.target !== button) return;
  switch (action) {
    case "home": event.preventDefault(); view = "journey"; libraryOpen = false; render(); break;
    case "question": activeQuestion = Number(button.dataset.index); libraryOpen = false; searchTerm = ""; render(); break;
    case "open-library": libraryOpen = true; searchTerm = ""; render(); break;
    case "close-library": case "backdrop": libraryOpen = false; render(); break;
    case "add-need": addNeed(button.dataset.cardId); break;
    case "remove-need": state.needs[activeQuestion].splice(Number(button.dataset.index), 1); invalidateAiAnalysis(); saveState(); render(); break;
    case "level": state.needs[activeQuestion][Number(button.dataset.index)].level = Number(button.dataset.level); invalidateAiAnalysis(); saveState(); render(); break;
    case "previous": if (activeQuestion > 0) activeQuestion--; render(); break;
    case "next": if (activeQuestion < QUESTIONS.length - 1) { activeQuestion++; libraryOpen = false; render(); } else { view = "summary"; libraryOpen = false; render(); } break;
    case "summary": view = "summary"; libraryOpen = false; render(); window.scrollTo(0, 0); break;
    case "back-to-questions": view = "journey"; render(); window.scrollTo(0, 0); break;
    case "export": downloadSummary(); break;
    case "upload": uploadSummary(); break;
    case "complete": completeQuestionnaire(); break;
    case "new-questionnaire": startNewQuestionnaire(); break;
    case "print": window.print(); break;
    case "analyze": analyzeJournal(); break;
  }
});

root.addEventListener("input", event => {
  const target = event.target;
  if (target.matches("[data-answer]")) {
    state.answers[activeQuestion] = target.value;
    invalidateAiAnalysis();
    scheduleSave();
    const navButton = root.querySelector(`.question-nav [data-index="${activeQuestion}"]`);
    if (navButton && target.value.trim() && !navButton.classList.contains("done")) {
      navButton.classList.add("done");
      navButton.insertAdjacentHTML("beforeend", '<span class="nav-check" aria-label="complété">✓</span>');
      updateProgress();
    } else if (navButton && !target.value.trim() && !state.needs[activeQuestion].length) {
      navButton.classList.remove("done");
      navButton.querySelector(".nav-check")?.remove();
      updateProgress();
    }
  }
  if (target.matches("[data-need-note]")) {
    state.needs[activeQuestion][Number(target.dataset.index)].note = target.value;
    invalidateAiAnalysis();
    scheduleSave();
  }
  if (target.matches("[data-search]")) {
    searchTerm = target.value;
    const query = searchTerm.trim().toLocaleLowerCase("fr");
    let count = 0;
    root.querySelectorAll("[data-card-tile]").forEach(tile => {
      const visible = tile.dataset.searchText.includes(query);
      tile.hidden = !visible;
      if (visible) count++;
    });
    const countLabel = root.querySelector("[data-results-count]");
    if (countLabel) countLabel.textContent = `${count} carte${count > 1 ? "s" : ""}`;
    const grid = root.querySelector("[data-library-grid]");
    const previous = grid?.querySelector(".no-results");
    if (count === 0 && grid && !previous) grid.insertAdjacentHTML("beforeend", '<p class="no-results">Aucune carte ne correspond à cette recherche.</p>');
    if (count > 0) previous?.remove();
  }
});

function updateProgress() {
  const count = completedCount();
  const label = root.querySelector(".progress-copy strong");
  const track = root.querySelector(".progress-fill");
  if (label) label.textContent = `${count} / ${QUESTIONS.length}`;
  if (track) track.style.width = `${Math.round((count / QUESTIONS.length) * 100)}%`;
}

document.addEventListener("keydown", event => {
  if (event.key === "Escape" && libraryOpen) { libraryOpen = false; render(); }
});

function icon(name) {
  const paths = {
    plus: '<path d="M12 5v14M5 12h14"/>',
    close: '<path d="m6 6 12 12M18 6 6 18"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    "arrow-left": '<path d="M19 12H5m7 7-7-7 7-7"/>',
    "arrow-right": '<path d="M5 12h14m-7-7 7 7-7 7"/>',
    book: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v17H6.5A2.5 2.5 0 0 1 4 17.5zm0 0v12M8 7h8m-8 4h8"/>',
    leaf: '<path d="M20 4c-8 0-14 3.5-14 10a6 6 0 0 0 6 6c6.5 0 8-8 8-16ZM4 21c2-5 6-8 11-11"/>',
    spark: '<path d="m12 3 1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3Zm7 12 .9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9L19 15Z"/>',
    search: '<circle cx="10.8" cy="10.8" r="6.3"/><path d="m16 16 4.2 4.2"/>',
    download: '<path d="M12 3v12m-5-5 5 5 5-5M5 17v4h14v-4"/>',
    print: '<path d="M7 8V3h10v5M7 17H5a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2m-10-3h10v7H7z"/>',
    trash: '<path d="M4 7h16M10 11v6m4-6v6M6 7l1 14h10l1-14M9 7V4h6v3"/>'
  };
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name] || ""}</svg>`;
}

init();
