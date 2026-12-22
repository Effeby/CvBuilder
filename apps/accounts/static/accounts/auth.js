const API = "/api/v1";
const tokenKey = "cv-studio-tokens";

function showMessage(element, message, isError = false) {
  if (!element) return;
  element.textContent = message;
  element.classList.toggle("is-error", isError);
  element.classList.toggle("is-success", !isError && Boolean(message));
}

async function readResponse(response) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const messages = Object.values(data).flat(Infinity).filter((value) => typeof value === "string");
    throw new Error(messages.join(" ") || "Une erreur est survenue. Veuillez réessayer.");
  }
  return data;
}

async function postJson(path, payload) {
  const response = await fetch(`${API}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return readResponse(response);
}

async function authenticatedJson(path, token, payload) {
  const response = await fetch(`${API}${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify(payload),
  });
  return readResponse(response);
}

async function authenticatedRequest(path, token, method, payload) {
  const response = await fetch(`${API}${path}`, {
    method,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
  return readResponse(response);
}

async function authenticatedForm(path, token, formData) {
  const response = await fetch(`${API}${path}`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: formData,
  });
  return readResponse(response);
}

function saveTokens(data) {
  sessionStorage.setItem(tokenKey, JSON.stringify({ access: data.access, refresh: data.refresh }));
}

function getTokens() {
  try {
    return JSON.parse(sessionStorage.getItem(tokenKey) || "null");
  } catch {
    sessionStorage.removeItem(tokenKey);
    return null;
  }
}

async function loadProfile() {
  const tokens = getTokens();
  if (!tokens || !tokens.access) {
    window.location.assign("/connexion/");
    return null;
  }

  let response = await fetch(`${API}/me/`, {
    headers: { Authorization: `Bearer ${tokens.access}` },
  });
  if (response.status === 401 && tokens.refresh) {
    try {
      const refreshed = await postJson("/auth/refresh/", { refresh: tokens.refresh });
      saveTokens(refreshed);
      response = await fetch(`${API}/me/`, {
        headers: { Authorization: `Bearer ${refreshed.access}` },
      });
    } catch {
      sessionStorage.removeItem(tokenKey);
      window.location.assign("/connexion/");
      return null;
    }
  }
  return readResponse(response);
}

async function displayCvPreview(cvId, title, token) {
  const response = await fetch(`${API}/cvs/${cvId}/preview/`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  const preview = await readResponse(response);
  const panel = document.querySelector("#preview-panel");
  document.querySelector("#preview-title").textContent = title;
  document.querySelector("#preview-frame").srcdoc = preview.html;
  panel.dataset.cvId = cvId;
  panel.hidden = false;
  panel.scrollIntoView({ behavior: "smooth", block: "start" });
}

function setupRegister() {
  const form = document.querySelector("#register-form");
  const message = document.querySelector("#form-message");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = new FormData(form);
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    showMessage(message, "Création de votre espace…");
    try {
      const data = await postJson("/auth/register/", {
        full_name: values.get("full_name"),
        email: values.get("email"),
        password: values.get("password"),
      });
      window.location.assign(`/verification/?email=${encodeURIComponent(data.email)}`);
    } catch (error) {
      showMessage(message, error.message, true);
      button.disabled = false;
    }
  });
}

function setupVerification() {
  const form = document.querySelector("#verify-form");
  const message = document.querySelector("#form-message");
  const email = document.querySelector("#email");
  const code = document.querySelector("#code");
  email.value = new URLSearchParams(window.location.search).get("email") || "";
  code.addEventListener("input", () => {
    code.value = code.value.replace(/\D/g, "").slice(0, 6);
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!form.reportValidity()) return;
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    showMessage(message, "Vérification en cours…");
    try {
      const data = await postJson("/auth/verify-email/", { email: email.value, code: code.value });
      saveTokens(data);
      window.location.assign("/");
    } catch (error) {
      showMessage(message, error.message, true);
      button.disabled = false;
    }
  });

  document.querySelector("#resend-code").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    if (!email.value) {
      showMessage(message, "Saisissez d’abord votre adresse e-mail.", true);
      email.focus();
      return;
    }
    button.disabled = true;
    try {
      const data = await postJson("/auth/resend-verification/", { email: email.value });
      showMessage(message, data.detail);
    } catch (error) {
      showMessage(message, error.message, true);
    } finally {
      button.disabled = false;
    }
  });
}

function setupLogin() {
  const form = document.querySelector("#login-form");
  const message = document.querySelector("#form-message");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = new FormData(form);
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    showMessage(message, "Connexion en cours…");
    try {
      const data = await postJson("/auth/login/", {
        email: values.get("email"),
        password: values.get("password"),
      });
      saveTokens(data);
      window.location.assign("/");
    } catch (error) {
      showMessage(message, `${error.message} Si votre compte n’est pas confirmé, vérifiez votre adresse e-mail.`, true);
      button.disabled = false;
    }
  });
}

function setupPasswordReset() {
  const requestForm = document.querySelector("#password-reset-request-form");
  const message = document.querySelector("#reset-message");

  requestForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = new FormData(requestForm);
    const button = requestForm.querySelector("button[type=submit]");
    button.disabled = true;
    showMessage(message, "Envoi du lien en cours…");
    try {
      const data = await postJson("/auth/password-reset/request/", {
        email: values.get("email"),
      });
      showMessage(message, data.detail);
      requestForm.hidden = true;
    } catch (error) {
      showMessage(message, error.message, true);
      button.disabled = false;
    }
  });
}

function setupPasswordResetConfirm() {
  const confirmForm = document.querySelector("#password-reset-confirm-form");
  const message = document.querySelector("#reset-message");
  const params = new URLSearchParams(window.location.search);
  const uid = params.get("reset_uid");
  const token = params.get("reset_token");
  const resetEmail = params.get("reset_email");

  if (!uid || !token) {
    confirmForm.hidden = true;
    showMessage(message, "Lien de réinitialisation invalide ou incomplet.", true);
    return;
  }

  confirmForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const password = document.querySelector("#new-password");
    const confirmation = document.querySelector("#confirm-password");
    if (password.value !== confirmation.value) {
      showMessage(message, "Les deux mots de passe ne correspondent pas.", true);
      confirmation.focus();
      return;
    }
    const button = confirmForm.querySelector("button[type=submit]");
    button.disabled = true;
    showMessage(message, "Réinitialisation en cours…");
    try {
      await postJson("/auth/password-reset/confirm/", {
        uid,
        token,
        reset_email: resetEmail || undefined,
        new_password: password.value,
      });
      confirmForm.hidden = true;
      showMessage(message, "Mot de passe réinitialisé. Redirection…", false);
      window.setTimeout(() => window.location.assign("/connexion/"), 900);
    } catch (error) {
      showMessage(message, error.message, true);
      button.disabled = false;
    }
  });
}

async function loadSavedCvs() {
  const tokens = getTokens();
  const list = document.querySelector("#saved-cv-list");
  const result = await authenticatedRequest("/cvs/", tokens.access, "GET");
  list.replaceChildren();
  if (!result.results || result.results.length === 0) {
    const empty = document.createElement("div");
    empty.className = "saved-cv-empty";
    empty.textContent = "Vous n’avez encore aucun CV enregistré.";
    list.append(empty);
    return;
  }

  for (const cv of result.results) {
    const card = document.createElement("article");
    card.className = "saved-cv-card";
    const preview = document.createElement("div");
    preview.className = "saved-cv-preview";
    const frame = document.createElement("iframe");
    frame.title = `Aperçu de ${cv.title}`;
    frame.sandbox = "";
    frame.onload = () => {
      const availableWidth = preview.clientWidth - 24;
      const scale = Math.min(availableWidth / 794, (preview.clientHeight - 12) / 1123);
      const left = (preview.clientWidth - 794 * scale) / 2;
      frame.style.left = `${left}px`;
      frame.style.top = "6px";
      frame.style.transform = `scale(${scale})`;
    };
    preview.append(frame);

    const body = document.createElement("div");
    body.className = "saved-cv-body";
    const title = document.createElement("h3");
    title.textContent = cv.title;
    title.title = cv.title;
    const meta = document.createElement("p");
    const updated = new Date(cv.updated_at);
    meta.textContent = `${cv.template_name || "Modèle"} · modifié le ${Number.isNaN(updated.getTime()) ? "" : updated.toLocaleDateString("fr-FR")}`;

    const actions = document.createElement("div");
    actions.className = "saved-cv-actions";
    const openButton = document.createElement("button");
    openButton.type = "button";
    openButton.className = "button button-primary";
    openButton.textContent = "Modifier";
    openButton.addEventListener("click", () => window.location.assign(`/cv/${cv.id}/`));

    const renameButton = document.createElement("button");
    renameButton.type = "button";
    renameButton.className = "button button-quiet";
    renameButton.textContent = "Renommer";
    renameButton.addEventListener("click", async () => {
      const nextTitle = window.prompt("Nouveau nom du CV", cv.title);
      if (nextTitle === null) return;
      const cleanTitle = nextTitle.trim();
      if (!cleanTitle) return;
      try {
        await authenticatedRequest(`/cvs/${cv.id}/`, tokens.access, "PATCH", {
          revision: cv.revision,
          title: cleanTitle,
        });
        await loadSavedCvs();
      } catch (error) {
        showMessage(document.querySelector("#home-message"), error.message, true);
      }
    });

    const deleteButton = document.createElement("button");
    deleteButton.type = "button";
    deleteButton.className = "button button-quiet";
    deleteButton.textContent = "Supprimer";
    deleteButton.title = "Déplacer dans la corbeille";
    deleteButton.addEventListener("click", async () => {
      if (!window.confirm(`Déplacer « ${cv.title} » dans la corbeille ?`)) return;
      try {
        const response = await fetch(`${API}/cvs/${cv.id}/`, {
          method: "DELETE",
          headers: { Authorization: `Bearer ${tokens.access}` },
        });
        if (!response.ok) await readResponse(response);
        await loadSavedCvs();
      } catch (error) {
        showMessage(document.querySelector("#home-message"), error.message, true);
      }
    });

    actions.append(openButton, renameButton, deleteButton);
    body.append(title, meta, actions);
    card.append(preview, body);
    list.append(card);

    authenticatedRequest(`/cvs/${cv.id}/preview/`, tokens.access, "GET")
      .then((previewResult) => { frame.srcdoc = previewResult.html; })
      .catch(() => {
        frame.remove();
        const placeholder = document.createElement("div");
        placeholder.className = "saved-cv-placeholder";
        placeholder.textContent = "CV";
        preview.append(placeholder);
      });
  }
}

async function setupHome() {
  const message = document.querySelector("#home-message");
  try {
    const user = await loadProfile();
    if (!user) return;
    document.querySelector("#user-name").textContent = user.full_name ? `, ${user.full_name}` : "";
    document.querySelector("#user-email").textContent = user.email;
    await loadSavedCvs();
  } catch (error) {
    showMessage(message, error.message, true);
  }

  document.querySelector("#logout-button").addEventListener("click", async () => {
    const tokens = getTokens();
    try {
      if (tokens && tokens.refresh) {
        let response = await fetch(`${API}/auth/logout/`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${tokens.access}`,
          },
          body: JSON.stringify({ refresh: tokens.refresh }),
        });
        if (response.status === 401) {
          const refreshed = await postJson("/auth/refresh/", { refresh: tokens.refresh });
          saveTokens(refreshed);
          response = await fetch(`${API}/auth/logout/`, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              Authorization: `Bearer ${refreshed.access}`,
            },
            body: JSON.stringify({ refresh: refreshed.refresh }),
          });
        }
        if (!response.ok) await readResponse(response);
      }
    } catch {
      // Local logout still proceeds if the API is temporarily unavailable.
    } finally {
      sessionStorage.removeItem(tokenKey);
      window.location.assign("/connexion/");
    }
  });
}

function setupCvImport(templates) {
  const form = document.querySelector("#cv-import-form");
  const message = document.querySelector("#import-message");
  const review = document.querySelector("#import-review");
  const titleField = document.querySelector("#import-cv-title");
  const templateField = document.querySelector("#import-template");
  const createButton = document.querySelector("#create-imported-cv");
  const fileField = document.querySelector("#cv-import-file");
  const nameField = document.querySelector("#import-name");
  const emailField = document.querySelector("#import-email");
  const phoneField = document.querySelector("#import-phone");
  const websiteField = document.querySelector("#import-website");
  const summaryField = document.querySelector("#import-summary");
  let extractedData = {};
  templateField.replaceChildren();
  for (const template of templates) {
    const option = document.createElement("option");
    option.value = template.id;
    option.textContent = template.name;
    templateField.append(option);
  }
  createButton.disabled = templates.length === 0;

  function currentImportData() {
    const data = JSON.parse(JSON.stringify(extractedData));
    data.basics = {
      ...(data.basics || {}),
      name: nameField.value.trim(),
      email: emailField.value.trim(),
      phone: phoneField.value.trim(),
      website: websiteField.value.trim(),
    };
    data.summary = summaryField.value.trim();
    return data;
  }

  async function refreshImportPreview() {
    if (!templateField.value) return;
    const previewFrame = document.querySelector("#import-preview-frame");
    try {
      const tokens = getTokens();
      const preview = await authenticatedJson("/cvs/import/render-preview/", tokens.access, {
        title: titleField.value.trim() || "CV importé",
        template_id: templateField.value,
        data: currentImportData(),
      });
      previewFrame.srcdoc = preview.html;
    } catch (error) {
      showMessage(message, error.message, true);
    }
  }

  templateField.addEventListener("change", refreshImportPreview);
  document.querySelector("#refresh-import-preview").addEventListener("click", refreshImportPreview);
  titleField.addEventListener("change", refreshImportPreview);
  for (const field of [nameField, emailField, phoneField, websiteField, summaryField]) {
    field.addEventListener("change", refreshImportPreview);
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!form.reportValidity()) return;
    review.hidden = true;
    createButton.disabled = true;
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    showMessage(message, "Analyse locale du PDF en cours…");
    try {
      const user = await loadProfile();
      if (!user) return;
      const tokens = getTokens();
      const result = await authenticatedForm(
        "/cvs/import/preview/",
        tokens.access,
        new FormData(form),
      );
      extractedData = JSON.parse(JSON.stringify(result.data));
      const basics = result.data.basics || {};
      const name = basics.name;
      titleField.value = name ? `CV de ${name}` : "CV importé";
      nameField.value = name || "";
      emailField.value = basics.email || "";
      phoneField.value = basics.phone || "";
      websiteField.value = basics.website || basics.linkedin || "";
      summaryField.value = result.data.summary || "";

      const warnings = document.querySelector("#import-warnings");
      warnings.replaceChildren();
      for (const warning of result.warnings) {
        const item = document.createElement("li");
        item.textContent = warning;
        warnings.append(item);
      }

      const sectionLabels = {
        experiences: "Expériences",
        education: "Formations",
        skills: "Compétences",
        languages: "Langues",
        certifications: "Certifications",
        projects: "Projets",
        interests: "Intérêts",
      };
      const sectionSummary = document.querySelector("#import-section-summary");
      sectionSummary.replaceChildren();
      for (const [section, label] of Object.entries(sectionLabels)) {
        const count = Array.isArray(result.data[section]) ? result.data[section].length : 0;
        const chip = document.createElement("div");
        chip.className = "import-section-chip";
        const heading = document.createElement("strong");
        heading.textContent = label;
        chip.append(heading, document.createTextNode(`${count} élément${count > 1 ? "s" : ""} détecté${count > 1 ? "s" : ""}`));
        sectionSummary.append(chip);
      }
      review.hidden = false;
      createButton.disabled = templates.length === 0;
      await refreshImportPreview();
      showMessage(
        message,
        templates.length
          ? "Extraction terminée. Vérifiez ou modifiez les données avant de confirmer."
          : "Extraction terminée, mais aucun modèle n’est disponible pour créer le CV.",
        templates.length === 0,
      );
      review.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (error) {
      showMessage(message, error.message, true);
    } finally {
      button.disabled = false;
    }
  });

  fileField.addEventListener("change", () => {
    review.hidden = true;
    createButton.disabled = true;
    showMessage(message, "");
  });

  createButton.addEventListener("click", async () => {
    if (!titleField.reportValidity() || !templateField.reportValidity()) return;
    const data = currentImportData();
    createButton.disabled = true;
    showMessage(message, "Création du CV…");
    try {
      const user = await loadProfile();
      if (!user) return;
      const tokens = getTokens();
      const created = await authenticatedJson("/cvs/", tokens.access, {
        title: titleField.value.trim(),
        template_id: templateField.value,
        source: "import",
        data,
      });
      window.location.assign(`/cv/${created.id}/`);
    } catch (error) {
      showMessage(message, error.message, true);
    } finally {
      createButton.disabled = false;
    }
  });
}

async function setupTemplates() {
  const message = document.querySelector("#home-message");
  try {
    const user = await loadProfile();
    if (!user) return;
    const tokens = getTokens();
    const response = await fetch(`${API}/templates/`, {
      headers: { Authorization: `Bearer ${tokens.access}` },
    });
    const templates = await readResponse(response);
    const categoriesResponse = await fetch(`${API}/templates/categories/`, {
      headers: { Authorization: `Bearer ${tokens.access}` },
    });
    const categories = await readResponse(categoriesResponse);
    const categoryList = document.querySelector("#template-categories");
    const allButton = document.createElement("button");
    allButton.type = "button";
    allButton.className = "template-category is-active";
    allButton.textContent = "Tous";
    allButton.dataset.category = "";
    categoryList.append(allButton);
    for (const category of categories) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "template-category";
      button.textContent = category.label;
      button.dataset.category = category.slug;
      categoryList.append(button);
    }

    function renderTemplates(filter = "") {
      const list = document.querySelector("#template-list");
      list.replaceChildren();
      const visibleTemplates = filter
        ? templates.filter((template) => template.tags.includes(filter))
        : templates;
      for (const template of visibleTemplates) {
        const card = document.createElement("article");
        card.className = "template-card";
        if (template.thumbnail_url) {
          const image = document.createElement("img");
          image.src = template.thumbnail_url;
          image.alt = `Aperçu du modèle ${template.name}`;
          image.className = "template-thumbnail";
          image.onerror = () => {
            const placeholder = document.createElement("div");
            placeholder.className = "template-placeholder";
            placeholder.setAttribute("aria-hidden", "true");
            placeholder.textContent = "cv";
            image.replaceWith(placeholder);
          };
          card.append(image);
        } else {
          const preview = document.createElement("div");
          preview.className = "template-placeholder";
          preview.setAttribute("aria-hidden", "true");
          preview.textContent = "cv";
          card.append(preview);
        }
        const title = document.createElement("h2");
        title.textContent = template.name;
        const description = document.createElement("p");
        description.textContent = template.description || "Un modèle professionnel pour valoriser votre parcours.";
        const createButton = document.createElement("button");
        createButton.type = "button";
        createButton.className = "button button-primary template-action";
        createButton.textContent = "Créer un CV";
        createButton.addEventListener("click", async () => {
          createButton.disabled = true;
          showMessage(message, "Création et préparation de l’aperçu…");
          try {
            const currentUser = await loadProfile();
            if (!currentUser) return;
            const currentTokens = getTokens();
            const created = await authenticatedJson("/cvs/", currentTokens.access, {
              title: `CV de ${currentUser.full_name || currentUser.email.split("@")[0]}`,
              template_id: template.id,
              data: {
                basics: {
                  name: currentUser.full_name || currentUser.email.split("@")[0],
                  title: "Mon profil professionnel",
                  email: currentUser.email,
                  location: "Abidjan",
                },
                summary: "Un aperçu de mon parcours professionnel, prêt à être personnalisé.",
                experiences: [{
                  role: "Mon expérience",
                  company: "Mon entreprise",
                  start: "2023",
                  current: true,
                  bullets: ["Une réalisation dont je suis fier."],
                }],
                skills: [{ group: "Compétences", items: ["Communication", "Organisation"] }],
              },
            });
            window.location.assign(`/cv/${created.id}/`);
          } catch (error) {
            showMessage(message, error.message, true);
          } finally {
            createButton.disabled = false;
          }
        });
        card.append(title, description, createButton);
        list.append(card);
      }
    }

    categoryList.addEventListener("click", (event) => {
      const button = event.target.closest(".template-category");
      if (!button) return;
      for (const item of categoryList.querySelectorAll(".template-category")) item.classList.remove("is-active");
      button.classList.add("is-active");
      renderTemplates(button.dataset.category);
    });
    renderTemplates();
    showMessage(message, templates.length ? "" : "Aucun modèle n’est disponible pour le moment.");
    setupCvImport(templates);

    document.querySelector("#download-pdf").addEventListener("click", async (event) => {
      const button = event.currentTarget;
      const panel = document.querySelector("#preview-panel");
      if (!panel.dataset.cvId) return;
      button.disabled = true;
      showMessage(message, "Préparation du PDF…");
      try {
        const currentUser = await loadProfile();
        if (!currentUser) return;
        const tokens = getTokens();
        const response = await fetch(`${API}/cvs/${panel.dataset.cvId}/pdf/`, {
          headers: { Authorization: `Bearer ${tokens.access}` },
        });
        if (!response.ok) await readResponse(response);
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement("a");
        link.href = url;
        link.download = "cv-studio.pdf";
        link.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
        showMessage(message, "Le téléchargement du PDF a commencé.");
      } catch (error) {
        showMessage(message, error.message, true);
      } finally {
        button.disabled = false;
      }
    });
  } catch (error) {
    showMessage(message, error.message, true);
  }
}

async function setupEditor() {
  const cvId = document.body.dataset.cvId;
  const message = document.querySelector("#editor-message");
  const status = document.querySelector("#save-status");
  let cv = null;

  try {
    const user = await loadProfile();
    if (!user) return;
    const tokens = getTokens();
    cv = await authenticatedRequest(`/cvs/${cvId}/`, tokens.access, "GET");
  } catch (error) {
    showMessage(message, error.message, true);
    status.textContent = "Non disponible";
    return;
  }

  document.querySelector("#cv-title").value = cv.title;
  const data = cv.data || {};
  const basics = data.basics || {};
  for (const field of [
    "first_name", "last_name", "name", "title", "birth_date", "email", "phone",
    "nationality", "address", "postal_code", "city", "civil_status",
    "driving_license", "website", "linkedin", "location",
  ]) {
    const input = document.querySelector(`#basics-${field}`);
    if (input) input.value = basics[field] || "";
  }

  document.querySelector("#section-summary").value = data.summary || "";

  const structuredConfig = {
    experiences: [
      ["role", "Intitulé du poste", "text"],
      ["company", "Entreprise", "text"],
      ["location", "Ville / pays", "text"],
      ["start", "Début (AAAA-MM)", "text"],
      ["end", "Fin (AAAA-MM)", "text"],
      ["bullets", "Réalisations (une par ligne)", "textarea"],
    ],
    education: [
      ["degree", "Diplôme", "text"],
      ["field", "Domaine d’étude", "text"],
      ["school", "Établissement", "text"],
      ["start", "Début (AAAA)", "text"],
      ["end", "Fin (AAAA)", "text"],
      ["description", "Description", "textarea"],
    ],
    skills: [
      ["group", "Catégorie", "text"],
      ["items", "Compétences (séparées par des virgules)", "textarea"],
    ],
    languages: [
      ["name", "Langue", "text"],
      ["level", "Niveau", "text"],
    ],
    projects: [
      ["name", "Nom du projet", "text"],
      ["description", "Description", "textarea"],
      ["url", "Lien", "url"],
    ],
    certifications: [
      ["name", "Certification", "text"],
      ["issuer", "Organisme", "text"],
      ["year", "Année (AAAA)", "text"],
    ],
    courses: [
      ["name", "Nom du cours", "text"],
      ["provider", "Organisme", "text"],
      ["start", "Début", "text"],
      ["end", "Fin", "text"],
      ["description", "Description", "textarea"],
    ],
  };

  function createField(card, key, labelText, type, value) {
    const label = document.createElement("label");
    label.textContent = labelText;
    const input = type === "textarea" ? document.createElement("textarea") : document.createElement("input");
    if (type !== "textarea") input.type = type === "url" ? "url" : "text";
    input.dataset.field = key;
    if (Array.isArray(value)) input.value = value.join("\n");
    else input.value = value || "";
    if (type === "textarea") input.classList.add("wide");
    label.append(input);
    card.append(label);
  }

  function renderStructuredSection(section, values) {
    const container = document.querySelector(`#section-${section}-editor`);
    container.replaceChildren();
    if (section === "interests") {
      for (const interest of values || []) addStructuredItem(section, { value: interest });
      if (!values || values.length === 0) addStructuredItem(section, { value: "" });
      return;
    }
    for (const value of values || []) addStructuredItem(section, value);
  }

  function addStructuredItem(section, value = {}) {
    const container = document.querySelector(`#section-${section}-editor`);
    const card = document.createElement("div");
    card.className = "structured-item";
    if (section === "interests") {
      createField(card, "value", "Centre d’intérêt", "text", value.value);
    } else {
      for (const [key, labelText, type] of structuredConfig[section]) {
        let fieldValue = value[key];
        if (key === "items" && Array.isArray(fieldValue)) fieldValue = fieldValue.join(", ");
        if (key === "bullets" && Array.isArray(fieldValue)) fieldValue = fieldValue.join("\n");
        createField(card, key, labelText, type, fieldValue);
      }
      if (section === "experiences") {
        const current = document.createElement("label");
        current.textContent = "Poste actuel";
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.dataset.field = "current";
        checkbox.checked = Boolean(value.current);
        current.append(checkbox);
        card.append(current);
      }
    }
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "button button-quiet remove-item";
    remove.textContent = "Supprimer";
    remove.addEventListener("click", () => card.remove());
    card.append(remove);
    container.append(card);
  }

  function collectStructuredSection(section) {
    const cards = document.querySelectorAll(`#section-${section}-editor .structured-item`);
    if (section === "interests") {
      return Array.from(cards).map((card) => card.querySelector('[data-field="value"]').value.trim()).filter(Boolean);
    }
    return Array.from(cards).map((card) => {
      const item = {};
      for (const [key, ,] of structuredConfig[section]) {
        const input = card.querySelector(`[data-field="${key}"]`);
        if (!input) continue;
        let fieldValue = input.value.trim();
        if (key === "items") item[key] = fieldValue ? fieldValue.split(",").map((value) => value.trim()).filter(Boolean) : [];
        else if (key === "bullets") item[key] = fieldValue ? fieldValue.split("\n").map((value) => value.trim()).filter(Boolean) : [];
        else item[key] = fieldValue;
      }
      const current = card.querySelector('[data-field="current"]');
      if (current) item.current = current.checked;
      return item;
    }).filter((item) => Object.values(item).some((value) => Array.isArray(value) ? value.length : String(value).trim()));
  }

  for (const section of Object.keys(structuredConfig).concat(["interests"])) {
    renderStructuredSection(section, section === "interests" ? data.interests : data[section]);
  }

  const schema = cv.template_id ? null : null;
  const font = document.querySelector("#setting-font");
  font.replaceChildren();
  for (const fontName of ["Inter", "Lato", "Merriweather"]) {
    const option = document.createElement("option");
    option.value = fontName;
    option.textContent = fontName;
    font.append(option);
  }
  const settings = cv.settings || {};
  document.querySelector("#setting-primary_color").value = /^#[0-9a-f]{6}$/i.test(settings.primary_color)
    ? settings.primary_color
    : "#1F3A5F";
  font.value = ["Inter", "Lato", "Merriweather"].includes(settings.font) ? settings.font : "Inter";
  const size = document.querySelector("#setting-font_size");
  size.value = settings.font_size || 11;
  document.querySelector("#font-size-output").value = `${size.value} pt`;
  size.addEventListener("input", () => {
    document.querySelector("#font-size-output").value = `${size.value} pt`;
  });

  for (const tab of document.querySelectorAll(".editor-tab")) {
    tab.addEventListener("click", () => {
      for (const item of document.querySelectorAll(".editor-tab")) item.classList.remove("is-active");
      for (const panel of document.querySelectorAll(".editor-tab-panel")) panel.hidden = true;
      tab.classList.add("is-active");
      document.querySelector(`[data-editor-panel="${tab.dataset.editorTab}"]`).hidden = false;
    });
  }

  for (const button of document.querySelectorAll(".add-section-item")) {
    button.addEventListener("click", () => addStructuredItem(button.dataset.section));
  }

  document.querySelector("#basics-photo").addEventListener("change", async (event) => {
    const file = event.target.files[0];
    if (!file) return;
    showMessage(message, "Téléversement de la photo…");
    const formData = new FormData();
    formData.append("photo", file);
    try {
      const result = await authenticatedForm(`/cvs/${cvId}/photo/`, getTokens().access, formData);
      cv = await authenticatedRequest(`/cvs/${cvId}/`, getTokens().access, "GET");
      showMessage(message, "Photo enregistrée.");
      await refreshPreview();
    } catch (error) {
      showMessage(message, error.message, true);
    } finally {
      event.target.value = "";
    }
  });

  document.querySelector("#basics-photo-remove").addEventListener("click", async () => {
    try {
      await authenticatedRequest(`/cvs/${cvId}/photo/`, getTokens().access, "DELETE");
      cv = await authenticatedRequest(`/cvs/${cvId}/`, getTokens().access, "GET");
      showMessage(message, "Photo supprimée.");
      await refreshPreview();
    } catch (error) {
      showMessage(message, error.message, true);
    }
  });

  function collectPayload() {
    const basicsValue = {};
    for (const field of [
      "first_name", "last_name", "name", "title", "birth_date", "email", "phone",
      "nationality", "address", "postal_code", "city", "civil_status",
      "driving_license", "website", "linkedin", "location",
    ]) {
      const input = document.querySelector(`#basics-${field}`);
      if (input) basicsValue[field] = input.value.trim();
    }
    if (basics.photo_asset_id) basicsValue.photo_asset_id = basics.photo_asset_id;

    const newData = { ...data, basics: basicsValue, summary: document.querySelector("#section-summary").value.trim() };
    for (const section of Object.keys(structuredConfig).concat(["interests"])) {
      newData[section] = collectStructuredSection(section);
    }
    return newData;
  }

  async function saveCv() {
    let newData;
    try {
      newData = collectPayload();
    } catch {
      showMessage(message, "Une section contient un JSON invalide.", true);
      return null;
    }
    const tokens = getTokens();
    const payload = {
      revision: cv.revision,
      title: document.querySelector("#cv-title").value.trim(),
      settings: {
        ...cv.settings,
        primary_color: document.querySelector("#setting-primary_color").value,
        font: document.querySelector("#setting-font").value,
        font_size: Number(document.querySelector("#setting-font_size").value),
      },
    };
    try {
      cv = await authenticatedRequest(`/cvs/${cvId}/`, tokens.access, "PATCH", payload);
      for (const [section, value] of Object.entries(newData)) {
        cv = await authenticatedRequest(
          `/cvs/${cvId}/sections/${section}/`,
          tokens.access,
          "PUT",
          { revision: cv.revision, value },
        );
      }
      status.textContent = "Toutes les modifications sont enregistrées";
      showMessage(message, "CV enregistré.");
      await refreshPreview();
      return cv;
    } catch (error) {
      showMessage(message, error.message, true);
      status.textContent = "Modification non enregistrée";
      return null;
    }
  }

  async function refreshPreview() {
    const tokens = getTokens();
    const preview = await authenticatedRequest(`/cvs/${cvId}/preview/`, tokens.access, "GET");
    document.querySelector("#editor-preview-frame").srcdoc = preview.html;
  }

  let liveSaveTimer = null;
  function scheduleLivePreview() {
    if (liveSaveTimer) window.clearTimeout(liveSaveTimer);
    status.textContent = "Prévisualisation…";
    liveSaveTimer = window.setTimeout(async () => {
      await saveCv();
      status.textContent = "Aperçu à jour";
    }, 700);
  }
  document.querySelector(".editor-panel").addEventListener("input", scheduleLivePreview);
  document.querySelector(".editor-panel").addEventListener("change", scheduleLivePreview);
  document.querySelector(".editor-panel").addEventListener("click", (event) => {
    if (event.target.closest(".add-section-item, .remove-item")) scheduleLivePreview();
  });

  document.querySelector("#editor-save").addEventListener("click", saveCv);
  document.querySelector("#editor-refresh").addEventListener("click", async () => {
    try {
      await saveCv();
      status.textContent = "Aperçu actualisé";
    } catch (error) {
      showMessage(message, error.message, true);
    }
  });
  document.querySelector("#editor-download").addEventListener("click", async () => {
    const savedCv = await saveCv();
    if (!savedCv) return;
    const tokens = getTokens();
    const response = await fetch(`${API}/cvs/${cvId}/pdf/`, {
      headers: { Authorization: `Bearer ${tokens.access}` },
    });
    if (!response.ok) {
      await readResponse(response);
      return;
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = `${cv.title || "cv"}.pdf`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  await refreshPreview();
  status.textContent = "Prêt";
}

const page = document.body.dataset.page;
if (page === "register") setupRegister();
if (page === "verify") setupVerification();
if (page === "login") setupLogin();
if (page === "password-reset") setupPasswordReset();
if (page === "password-reset-confirm") setupPasswordResetConfirm();
if (page === "home") setupHome();
if (page === "templates") setupTemplates();
if (page === "editor") setupEditor();
