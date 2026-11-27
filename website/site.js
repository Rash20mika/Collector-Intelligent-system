const loginView = document.querySelector("#loginView");
const dashboardView = document.querySelector("#dashboardView");
const loginForm = document.querySelector("#loginForm");
const registrationForm = document.querySelector("#registrationForm");
const paRegistrationForm = document.querySelector("#paRegistrationForm");
const publicRegistrationForm = document.querySelector("#publicRegistrationForm");
const loginMessage = document.querySelector("#loginMessage");
const loginSetupNote = document.querySelector("#loginSetupNote");
const logoutButton = document.querySelector("#logoutButton");
const chatMessages = document.querySelector("#chatMessages");
const chatForm = document.querySelector("#chatForm");
const chatQuestion = document.querySelector("#chatQuestion");
const sendQuestion = document.querySelector("#sendQuestion");
const districtPicker = document.querySelector("#districtPicker");
const selectedDistrict = { value: "" };
const chatHistory = [];
let currentRole = "collector";
let paSiteAvailable = false;
let collectorRegistrationAvailable = false;
let paRegistrationAvailable = false;
let publicRegistrationAvailable = false;
let currentCollectorProfile = null;
let currentPaProfile = null;
let currentPublicProfile = null;
const makkalMitraHistory = [];
let makkalMitraGeneration = 0;
let makkalMitraBusy = false;
let makkalMitraRecorder = null;
let makkalMitraVoiceStream = null;
let makkalMitraRecordedChunks = [];
let makkalMitraVoiceCancelled = false;
let paRequestRefreshTimer = null;
let assistantEvaluationRefreshTimer = null;
let editingTaskId = null;
let mediaRecorder = null;
let recordedChunks = [];
let publicIssueMediaRecorder = null;
let publicIssueRecordedChunks = [];
let publicIssueVoiceBusy = false;
let mapFeatures = [];
let mapProject = null;
let mapDistrictData = new Map();
let districtCounts = new Map();

const INCIDENT_CATEGORY_STYLES = [
  { categories: ["flood_rain"], label: "Flood / Waterlogging", color: "#2196F3" },
  { categories: ["fire"], label: "Fire incidents", color: "#F44336" },
  { categories: ["road_accident"], label: "Road accidents", color: "#FF9800" },
  { categories: ["health"], label: "Medical emergencies / Disease outbreaks", color: "#9C27B0" },
  { categories: ["landslide"], label: "Landslides / Soil erosion", color: "#795548" },
  { categories: ["water_supply"], label: "Drought / Water scarcity", color: "#FFEB3B" },
  { categories: ["infrastructure"], label: "Infrastructure damage", color: "#607D8B" },
  { categories: ["crime_law", "protest"], label: "Law and order / Public safety", color: "#E91E63" },
  { categories: ["agriculture"], label: "Agricultural issues / Crop damage", color: "#4CAF50" },
  { categories: ["cyclone"], label: "Cyclone / Severe weather impact", color: "#00BCD4" },
  { categories: ["other"], label: "Other incidents", color: "#9E9E9E" },
];
const INCIDENT_CATEGORY_STYLE_BY_ID = new Map(
  INCIDENT_CATEGORY_STYLES.flatMap((style) =>
    style.categories.map((category) => [category, style]),
  ),
);
const INCIDENT_CATEGORY_CHART_LABELS = new Map([
  ["flood_rain", "Flood / waterlogging"],
  ["fire", "Fire"],
  ["road_accident", "Road accident"],
  ["health", "Health / disease"],
  ["landslide", "Landslide"],
  ["water_supply", "Water supply / scarcity"],
  ["infrastructure", "Infrastructure"],
  ["crime_law", "Crime / law and order"],
  ["protest", "Protest"],
  ["agriculture", "Agriculture / crop damage"],
  ["cyclone", "Cyclone / severe weather"],
  ["other", "Other incidents"],
]);
const INCIDENT_CATEGORY_CHART_COLOR_OVERRIDES = {
  water_supply: "#D6A300",
  protest: "#AD1457",
};
const PUBLIC_ISSUE_CATEGORY_COLORS = {
  education: "#5277a5",
  roads: "#d18a3d",
  water: "#2b9c9b",
  drainage: "#7161a8",
  health: "#bf5a55",
  electricity: "#88713d",
  other: "#8793a2",
};
const PUBLIC_ISSUE_CATEGORY_LABELS = {
  education: "Education Department",
  roads: "Roads Department",
  water: "Water Department",
  drainage: "Drainage Department",
  health: "Health Department",
  electricity: "Electricity Department",
  other: "Other Department",
};
const PUBLIC_ISSUE_CATEGORY_RULES = [
  ["drainage", /\b(drain|drainage|sewer|sewage|stormwater|wastewater)\b/i],
  ["water", /\b(water|drinking water|pipeline|tap|tanker)\b/i],
  ["roads", /\b(road|pothole|street|pavement|bridge|footpath|traffic)\b/i],
  ["education", /\b(school|college|education|student|teacher|classroom)\b/i],
  ["health", /\b(health|hospital|clinic|medical|disease|medicine)\b/i],
  ["electricity", /\b(electricity|electric|power|transformer|streetlight|street light)\b/i],
];

function applyCategoryColor(element, category) {
  const style = INCIDENT_CATEGORY_STYLE_BY_ID.get(category) ||
    INCIDENT_CATEGORY_STYLE_BY_ID.get("other");
  element.style.setProperty("--category-color", style.color);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    ...options,
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(options.headers || {}),
    },
  });
  let payload = {};
  try {
    payload = await response.json();
  } catch {
    if (!response.ok) throw new Error(`Request failed (${response.status}).`);
  }
  if (!response.ok) {
    if (response.status === 401) showLogin();
    throw new Error(payload.error || `Request failed (${response.status}).`);
  }
  return payload;
}

function showLogin() {
  setWorkspaceSidebarOpen(false);
  setMakkalMitraOpen(false);
  if (makkalMitraRecorder?.state === "recording") {
    makkalMitraVoiceCancelled = true;
    makkalMitraRecorder.stop();
  }
  makkalMitraVoiceStream?.getTracks().forEach((track) => track.stop());
  resetMakkalMitraConversation();
  loginView.hidden = false;
  dashboardView.hidden = true;
  logoutButton.hidden = true;
  document.querySelector("#makkalMitraLauncher").hidden = true;
  if (paRequestRefreshTimer !== null) {
    window.clearInterval(paRequestRefreshTimer);
    paRequestRefreshTimer = null;
  }
  document.querySelector("#signInPanel").hidden = false;
  document.querySelector("#registrationPanel").hidden = true;
  document.querySelector("#paRegistrationPanel").hidden = true;
  document.querySelector("#publicRegistrationPanel").hidden = true;
}

function showDashboard() {
  loginView.hidden = true;
  dashboardView.hidden = false;
  logoutButton.hidden = false;
  document.querySelector("#makkalMitraLauncher").hidden = false;
  document.querySelector("#currentDate").textContent = new Intl.DateTimeFormat("en-IN", {
    dateStyle: "long",
    timeZone: "Asia/Kolkata",
  }).format(new Date());
}

function setWorkspaceSidebarOpen(isOpen, restoreFocus = false) {
  const sidebar = document.querySelector("#siteSidebar");
  const toggle = document.querySelector("#workspaceMenuButton");
  sidebar.hidden = !isOpen;
  document.querySelector("#sidebarBackdrop").hidden = !isOpen;
  toggle.setAttribute("aria-expanded", String(isOpen));
  toggle.setAttribute("aria-label", isOpen ? "Close workspace menu" : "Open workspace menu");
  if (isOpen) {
    document.querySelector("#collectorSiteButton").focus();
  } else if (restoreFocus && !toggle.hidden) {
    toggle.focus();
  }
}

function setMakkalMitraOpen(isOpen, restoreFocus = false) {
  const panel = document.querySelector("#makkalMitraPanel");
  const launcher = document.querySelector("#makkalMitraLauncher");
  panel.hidden = !isOpen;
  launcher.setAttribute("aria-expanded", String(isOpen));
  launcher.setAttribute(
    "aria-label",
    isOpen ? "Close Makkal Mitra assistant" : "Open Makkal Mitra assistant",
  );
  if (isOpen) document.querySelector("#makkalMitraQuestion").focus();
  else if (restoreFocus && !launcher.hidden) launcher.focus();
}

function resetMakkalMitraConversation() {
  makkalMitraGeneration += 1;
  makkalMitraBusy = false;
  makkalMitraHistory.length = 0;
  document.querySelector("#makkalMitraMessages").replaceChildren(
    makeText(
      "Vanakkam! Ask about the portal or tell me which page to open. You can type or use voice in English or Tamil. I can navigate and answer questions, but I will not submit or change records.",
      "makkal-mitra-welcome",
    ),
  );
  setNotice(document.querySelector("#makkalMitraStatus"), "", false);
}

function showCollectorWorkspacePage(pageId, focusSelector) {
  const pageIds = [
    "collectorAssistantPage",
    "collectorMinutesPage",
    "collectorPublicIssuesPage",
  ];
  document.querySelector("#collectorWorkspace").hidden = true;
  for (const id of pageIds) {
    document.querySelector(`#${id}`).hidden = id !== pageId;
  }
  document.querySelector(focusSelector).focus();
  if (pageId === "collectorAssistantPage") {
    void loadAssistantEvaluationMetrics();
  }
}

async function showSite(site) {
  const canOpenPaSite = currentRole === "pa";
  if (site === "pa" && !canOpenPaSite) {
    setNotice(
      document.querySelector("#sidebarAccessNote"),
      paSiteAvailable
        ? "Sign out and use the PA account to open the PA site."
        : "Configure DATABASE_URL in .env to enable PA account registration.",
    );
    return;
  }
  setWorkspaceSidebarOpen(false, true);
  const paSelected = site === "pa";
  document.querySelector("#collectorWorkspace").hidden = paSelected;
  document.querySelector("#publicWorkspace").hidden = true;
  document.querySelector("#collectorAssistantPage").hidden = true;
  document.querySelector("#collectorMinutesPage").hidden = true;
  document.querySelector("#collectorPublicIssuesPage").hidden = true;
  document.querySelector("#paWorkspace").hidden = !paSelected;
  document.querySelector("#paHome").hidden = false;
  document.querySelector("#paMeetingUploadPage").hidden = true;
  document.querySelector("#collectorSiteButton").classList.toggle("is-active", !paSelected);
  document.querySelector("#paSiteButton").classList.toggle("is-active", paSelected);
  document.querySelector("#collectorSiteButton").setAttribute("aria-current", String(!paSelected));
  document.querySelector("#paSiteButton").setAttribute("aria-current", String(paSelected));
  setNotice(document.querySelector("#sidebarAccessNote"), "", false);
  const taskLoad = loadTasks();
  if (!paSelected) {
    const collectorLoads = [taskLoad, loadCollectorWorkspace()];
    if (currentCollectorProfile) collectorLoads.push(loadPaRequests());
    await Promise.all(collectorLoads);
  }
  else await taskLoad;
}

function getMakkalMitraNavigationAction(question) {
  const canNavigate = /\b(?:open|show|go to|navigate to|take me to|visit|bring up)\b/i.test(question)
    || /(?:திற|காட்டு|செல்|போ)/.test(question);
  if (!canNavigate) return null;
  if (/\b(?:public\s+(?:issue|issues|complaint|complaints|report|reports)|issue\s+(?:page|form|reporting))\b/i.test(question)
    || /(?:பொது\s*புகார்|பொது\s*பிரச்சனை|பொது\s*பிரச்சினை)/.test(question)) {
    return "issues";
  }
  if (/\b(?:meeting|minutes|meeting records|meeting minutes)\b/i.test(question)
    || /(?:கூட்ட.*குறிப்பு|கூட்ட.*நிமிடம்)/.test(question)) {
    return "minutes";
  }
  if (/\b(?:intelligent assistant|ai assistant|assistant page)\b/i.test(question)
    || /(?:உதவியாளர்)/.test(question)) {
    return "assistant";
  }
  if (/\b(?:tasks?|schedule|task board)\b/i.test(question)
    || /(?:பணிகள்|அட்டவணை)/.test(question)) {
    return "tasks";
  }
  if (/\b(?:dashboard|home|overview)\b/i.test(question)
    || /(?:முகப்பு|டாஷ்போர்டு)/.test(question)) {
    return "home";
  }
  return null;
}

async function navigateMakkalMitra(action) {
  if (action === "issues") {
    if (currentRole === "public") {
      document.querySelector("#publicIssueArea").focus();
      document.querySelector("#publicIssueArea").scrollIntoView({ behavior: "smooth", block: "center" });
      return "Opened your public issue form. Review your details before submitting.";
    }
    if (currentRole === "collector") {
      showCollectorWorkspacePage(
        "collectorPublicIssuesPage",
        "#collectorPublicIssuesPageHeading",
      );
      await loadCollectorPublicIssues();
      return "Opened the Collector public issues page.";
    }
    return "The public issues page is available to public residents and Collectors, not PA accounts.";
  }
  if (action === "minutes") {
    if (currentRole === "collector") {
      showCollectorWorkspacePage("collectorMinutesPage", "#collectorMinutesHeading");
      document.querySelector("#meetingQueryDate").focus();
      return "Opened the meeting minutes search page.";
    }
    if (currentRole === "pa") {
      document.querySelector("#openMeetingUpload").click();
      return "Opened the PA meeting minutes upload page.";
    }
    return "Meeting minutes are available in the Collector and PA workspaces.";
  }
  if (action === "assistant") {
    if (currentRole === "collector") {
      showCollectorWorkspacePage(
        "collectorAssistantPage",
        "#collectorAssistantPageHeading",
      );
      return "Opened the Collector Intelligent Assistant page.";
    }
    return "The Intelligent Assistant page is available in the Collector workspace. You can still ask me questions here.";
  }
  if (action === "tasks") {
    if (currentRole === "pa") {
      await showSite("pa");
      document.querySelector("#taskDate").focus();
      return "Opened the PA task board.";
    }
    if (currentRole === "collector") {
      await showSite("collector");
      document.querySelector("#todayTasksHeading").focus();
      return "Opened the Collector dashboard and task board.";
    }
    return "The task board is available to Collectors and PAs.";
  }
  if (action === "home") {
    if (currentRole === "public") {
      document.querySelector("#publicHeading").focus();
    } else {
      await showSite(currentRole === "pa" ? "pa" : "collector");
    }
    return "Opened your workspace home page.";
  }
  return "I can open available pages or answer questions about the application.";
}

function appendMakkalMitraText(role, text) {
  const messages = document.querySelector("#makkalMitraMessages");
  messages.querySelector(".makkal-mitra-welcome")?.remove();
  const message = document.createElement("article");
  message.className = `chat-message chat-message-${role}`;
  message.append(makeText(role === "assistant" ? "Makkal Mitra" : "You", "chat-message-label"));
  const content = document.createElement("div");
  content.className = "chat-message-content";
  renderMessageText(content, text);
  message.append(content);
  messages.append(message);
  messages.scrollTop = messages.scrollHeight;
}

function appendMakkalMitraResponse(response) {
  const messages = document.querySelector("#makkalMitraMessages");
  messages.querySelector(".makkal-mitra-welcome")?.remove();
  const message = document.createElement("article");
  message.className = "chat-message chat-message-assistant";
  message.append(makeText("Makkal Mitra", "chat-message-label"));
  const content = document.createElement("div");
  content.className = "chat-message-content";
  message.append(content);
  renderStructuredChatMessage(message, response);
  messages.append(message);
  messages.scrollTop = messages.scrollHeight;
}

async function submitMakkalMitraQuestion(question) {
  const normalized = String(question || "").trim();
  if (!normalized || makkalMitraBusy) return;
  const generation = makkalMitraGeneration;
  makkalMitraBusy = true;
  document.querySelector("#makkalMitraSend").disabled = true;
  document.querySelector("#makkalMitraVoice").disabled = true;
  document.querySelector("#makkalMitraQuestion").value = "";
  appendMakkalMitraText("user", normalized);
  const history = makkalMitraHistory.slice(-6);
  makkalMitraHistory.push({ role: "user", content: normalized });
  setNotice(document.querySelector("#makkalMitraStatus"), "Working on your request…");
  try {
    const navigationAction = getMakkalMitraNavigationAction(normalized);
    if (navigationAction) {
      const result = await navigateMakkalMitra(navigationAction);
      if (generation !== makkalMitraGeneration) return;
      appendMakkalMitraText("assistant", result);
      makkalMitraHistory.push({ role: "assistant", content: result });
    } else {
      const response = await api("/api/makkal-mitra", {
        method: "POST",
        body: JSON.stringify({
          question: normalized,
          district: selectedDistrict.value
            || currentPublicProfile?.district
            || currentCollectorProfile?.city
            || currentPaProfile?.city
            || null,
          history,
        }),
      });
      if (generation !== makkalMitraGeneration) return;
      appendMakkalMitraResponse(response);
      makkalMitraHistory.push({
        role: "assistant",
        content: [response.summary, response.answer].filter(Boolean).join("\n"),
      });
    }
    if (makkalMitraHistory.length > 12) {
      makkalMitraHistory.splice(0, makkalMitraHistory.length - 12);
    }
    setNotice(document.querySelector("#makkalMitraStatus"), "", false);
  } catch (error) {
    if (generation === makkalMitraGeneration) {
      appendMakkalMitraText("assistant", `I couldn't complete that request: ${error.message}`);
    }
    setNotice(document.querySelector("#makkalMitraStatus"), "", false);
  } finally {
    if (generation === makkalMitraGeneration) {
      makkalMitraBusy = false;
      document.querySelector("#makkalMitraSend").disabled = false;
      document.querySelector("#makkalMitraVoice").disabled = false;
      document.querySelector("#makkalMitraQuestion").focus();
    }
  }
}

function configureSiteNavigation(session) {
  currentRole = session.role || "collector";
  currentCollectorProfile = session.collector_profile || null;
  currentPaProfile = session.pa_profile || null;
  currentPublicProfile = session.public_profile || null;
  renderDistrictIncidentKpis();
  if (paRequestRefreshTimer !== null) {
    window.clearInterval(paRequestRefreshTimer);
    paRequestRefreshTimer = null;
  }
  paSiteAvailable = Boolean(session.pa_site_available);
  const canOpenPaSite = currentRole === "pa";
  const isPublicUser = currentRole === "public";
  document.querySelector(".portal-layout").classList.toggle("public-portal-layout", isPublicUser);
  document.querySelector("#workspaceMenuButton").hidden = isPublicUser;
  setWorkspaceSidebarOpen(false);
  document.querySelector("#signedInRole").textContent = isPublicUser
    ? "Public User"
    : canOpenPaSite ? "Personal Assistant (PA)" : "Collector";
  document.querySelector("#collectorSiteButton").hidden = isPublicUser;
  document.querySelector("#paSiteButton").hidden = isPublicUser;
  document.querySelector("#paSiteButton").disabled = !canOpenPaSite;
  document.querySelector("#paSiteLock").hidden = canOpenPaSite;
  document.querySelector("#paSiteDescription").textContent = canOpenPaSite
    ? "Tasks and meeting records"
    : paSiteAvailable ? "Sign in with the PA account" : "PA account not configured";
  const greeting = document.querySelector("#collectorGreeting");
  if (currentRole === "collector") {
    greeting.textContent = currentCollectorProfile
      ? `Welcome, ${currentCollectorProfile.full_name} · Collector for ${currentCollectorProfile.city}`
      : "District intelligence overview";
    greeting.hidden = false;
  } else {
    greeting.textContent = "";
    greeting.hidden = true;
  }
  if (isPublicUser && currentPublicProfile) {
    document.querySelector("#publicHeading").textContent =
      `Welcome, ${currentPublicProfile.full_name}`;
    document.querySelector("#publicDistrictSummary").textContent =
      `Your reports are routed to ${currentPublicProfile.district} district.`;
    document.querySelector("#publicIssueArea").value = currentPublicProfile.area || "";
  }
  document.querySelector("#paApprovalCard").hidden =
    currentRole !== "collector" || !currentCollectorProfile;
  if (currentCollectorProfile) {
    document.querySelector("#paApprovalDistrict").textContent =
      `Pending requests for ${currentCollectorProfile.city}`;
  }
  if (currentRole === "collector" && currentCollectorProfile) {
    paRequestRefreshTimer = window.setInterval(() => {
      if (!dashboardView.hidden && !document.querySelector("#collectorWorkspace").hidden) {
        loadPaRequests();
      }
    }, 30000);
  }
  const latestMeetingDate = new Intl.DateTimeFormat("en-CA", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    timeZone: "Asia/Kolkata",
  }).format(new Date());
  document.querySelector("#meetingUploadDate").max = latestMeetingDate;
  document.querySelector("#meetingQueryDate").max = latestMeetingDate;
}

function configureRegistration(session) {
  collectorRegistrationAvailable = Boolean(session.collector_registration_available);
  paRegistrationAvailable = Boolean(session.pa_registration_available);
  publicRegistrationAvailable = Boolean(session.public_registration_available);
  for (const selector of ["#collectorCity", "#paCity", "#publicDistrict"]) {
    const cityPicker = document.querySelector(selector);
    cityPicker.replaceChildren(new Option("Choose a Tamil Nadu district", ""));
    for (const city of session.collector_cities || []) {
      cityPicker.add(new Option(city, city));
    }
  }
  document.querySelector("#registerButton").disabled = !collectorRegistrationAvailable;
  document.querySelector("#paRegisterButton").disabled = !paRegistrationAvailable;
  document.querySelector("#publicRegisterButton").disabled = !publicRegistrationAvailable;
  document.querySelector("#registrationSetupNote").hidden = collectorRegistrationAvailable;
  document.querySelector("#paRegistrationSetupNote").hidden = paRegistrationAvailable;
  document.querySelector("#publicRegistrationSetupNote").hidden = publicRegistrationAvailable;
}

function setNotice(element, message, visible = true) {
  element.textContent = message;
  element.hidden = !visible;
}

function displayNumber(value) {
  return value === null || value === undefined
    ? "Data unavailable"
    : new Intl.NumberFormat("en-IN").format(value);
}

function formatIst(value, options = {}) {
  if (!value) return "Date unavailable";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Date unavailable";
  return new Intl.DateTimeFormat("en-IN", {
    dateStyle: options.dateStyle || "medium",
    ...(options.timeStyle ? { timeStyle: options.timeStyle } : {}),
    timeZone: "Asia/Kolkata",
  }).format(date);
}

function formatTaskDate(value, short = false) {
  const date = new Date(`${value}T12:00:00+05:30`);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-IN", short
    ? { weekday: "short", day: "numeric", month: "short", timeZone: "Asia/Kolkata" }
    : { weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: "Asia/Kolkata" }
  ).format(date);
}

function taskRow(task, options = {}) {
  const row = document.createElement(options.pa ? "div" : "label");
  row.className = `today-task-row${task.is_complete ? " is-complete" : ""}`;
  if (options.pa) row.className = "pa-task-row";
  const copy = document.createElement("span");
  copy.className = options.pa ? "pa-task-copy" : "task-row-text";
  const text = document.createElement("span");
  text.className = "task-row-text";
  text.textContent = task.task_text;
  copy.append(text);

  if (options.pa) {
    const status = document.createElement("span");
    status.className = `pa-task-status${task.is_complete ? " is-complete" : ""}`;
    status.textContent = task.is_complete ? "Completed by Collector" : "Pending";
    copy.append(status);
    const actions = document.createElement("span");
    actions.className = "pa-task-actions";
    const edit = document.createElement("button");
    edit.className = "task-action-button";
    edit.type = "button";
    edit.textContent = "Edit";
    edit.setAttribute("aria-label", `Edit task: ${task.task_text}`);
    edit.addEventListener("click", () => beginTaskEdit(task));
    const remove = document.createElement("button");
    remove.className = "task-action-button is-delete";
    remove.type = "button";
    remove.textContent = "Delete";
    remove.setAttribute("aria-label", `Delete task: ${task.task_text}`);
    remove.addEventListener("click", () => deleteTask(task));
    actions.append(edit, remove);
    row.append(copy, actions);
    return row;
  }

  const checkbox = document.createElement("input");
  checkbox.type = "checkbox";
  checkbox.checked = task.is_complete;
  checkbox.setAttribute("aria-label", `Mark task complete: ${task.task_text}`);
  checkbox.addEventListener("change", () => setTaskCompletion(task, checkbox.checked));
  row.append(checkbox, copy);
  return row;
}

function renderTodayTasks(tasks, today) {
  document.querySelector("#todayTaskDate").textContent = formatTaskDate(today);
  const todaysTasks = tasks.filter((task) => task.task_date === today);
  const completed = todaysTasks.filter((task) => task.is_complete).length;
  document.querySelector("#todayTaskCount").textContent =
    todaysTasks.length ? `${completed}/${todaysTasks.length} complete` : "0 tasks today";
  const list = document.querySelector("#todayTaskList");
  list.replaceChildren();
  if (!todaysTasks.length) {
    list.append(makeText("No tasks assigned for today.", "today-task-empty"));
    return;
  }
  for (const task of todaysTasks) list.append(taskRow(task));
}

function renderCollectorWeek(tasks, today) {
  const upcoming = tasks.filter((task) => task.task_date > today);
  document.querySelector("#weekTaskRange").textContent =
    `${formatTaskDate(today, true)} – ${formatTaskDate(document.querySelector("#taskDate").max || today, true)}`;
  const container = document.querySelector("#collectorWeekTaskList");
  container.replaceChildren();
  if (!upcoming.length) {
    container.append(makeText("No upcoming tasks assigned for this week.", "week-task-empty"));
    return;
  }
  const byDate = groupTasksByDate(upcoming);
  for (const [taskDate, dayTasks] of byDate) {
    const day = document.createElement("section");
    day.className = "week-task-day";
    const heading = document.createElement("div");
    heading.className = "week-task-day-heading";
    heading.append(
      makeText(formatTaskDate(taskDate, true), "week-task-day-name"),
      makeText(`${dayTasks.length} task${dayTasks.length === 1 ? "" : "s"}`, "week-task-day-count"),
    );
    day.append(heading);
    for (const task of dayTasks) {
      const item = makeText(task.task_text, "task-row-text");
      if (task.is_complete) item.classList.add("is-complete");
      day.append(item);
    }
    container.append(day);
  }
}

function groupTasksByDate(tasks) {
  const dates = new Map();
  for (const task of tasks) {
    if (!dates.has(task.task_date)) dates.set(task.task_date, []);
    dates.get(task.task_date).push(task);
  }
  return [...dates.entries()].sort(([left], [right]) => left.localeCompare(right));
}

function renderPaTasks(tasks, today, weekEnd) {
  const board = document.querySelector("#paTaskBoard");
  board.replaceChildren();
  document.querySelector("#paWeekTaskCount").textContent =
    `${tasks.length} task${tasks.length === 1 ? "" : "s"} assigned`;
  document.querySelector("#paTaskWindow").textContent =
    `${formatTaskDate(today, true)} – ${formatTaskDate(weekEnd, true)}`;
  const grouped = new Map(groupTasksByDate(tasks));
  const end = new Date(`${weekEnd}T00:00:00Z`);
  for (const cursor = new Date(`${today}T00:00:00Z`); cursor <= end; cursor.setUTCDate(cursor.getUTCDate() + 1)) {
    const taskDate = cursor.toISOString().slice(0, 10);
    const dayTasks = grouped.get(taskDate) || [];
    const day = document.createElement("section");
    day.className = "pa-task-day";
    const heading = document.createElement("div");
    heading.className = "pa-task-day-heading";
    heading.append(
      makeText(formatTaskDate(taskDate), "pa-task-date"),
      makeText(taskDate === today ? "Today" : `${dayTasks.length} task${dayTasks.length === 1 ? "" : "s"}`, "pa-day-count"),
    );
    const list = document.createElement("div");
    list.className = "pa-task-day-list";
    if (!dayTasks.length) {
      list.append(makeText("No tasks scheduled.", "pa-task-empty"));
    } else {
      for (const task of dayTasks) list.append(taskRow(task, { pa: true }));
    }
    day.append(heading, list);
    board.append(day);
  }
}

async function loadTasks() {
  try {
    const data = await api("/api/tasks");
    const dateInput = document.querySelector("#taskDate");
    dateInput.min = data.today;
    dateInput.max = data.week_end;
    if (!dateInput.value || dateInput.value < data.today || dateInput.value > data.week_end) {
      dateInput.value = data.today;
    }
    renderTodayTasks(data.tasks || [], data.today);
    renderCollectorWeek(data.tasks || [], data.today);
    renderPaTasks(data.tasks || [], data.today, data.week_end);
    setNotice(document.querySelector("#taskPageError"), "", false);
  } catch (error) {
    document.querySelector("#todayTaskList").replaceChildren(
      makeText(`Tasks could not be loaded: ${error.message}`, "today-task-empty"),
    );
    document.querySelector("#paTaskBoard").replaceChildren(
      makeText(`Tasks could not be loaded: ${error.message}`, "empty-state"),
    );
  }
}

function renderPaRequests(requests) {
  const list = document.querySelector("#paApprovalList");
  list.replaceChildren();
  document.querySelector("#paApprovalHeading").textContent =
    `PA registration requests${requests.length ? ` (${requests.length})` : ""}`;
  if (!requests.length) {
    list.append(makeText("No pending PA registration requests.", "empty-note"));
    return;
  }
  for (const request of requests) {
    const item = document.createElement("article");
    item.className = "pa-approval-request";
    const details = document.createElement("div");
    details.className = "pa-approval-details";
    details.append(
      makeText(request.full_name, "pa-approval-name"),
      makeText(request.email, "pa-approval-contact"),
      makeText(request.phone, "pa-approval-contact"),
    );
    const actions = document.createElement("div");
    actions.className = "pa-approval-actions";
    const approveButton = document.createElement("button");
    approveButton.type = "button";
    approveButton.className = "button button-primary";
    approveButton.textContent = "Accept";
    approveButton.addEventListener("click", () => decidePaRequest(request, "approved"));
    const rejectButton = document.createElement("button");
    rejectButton.type = "button";
    rejectButton.className = "button button-secondary pa-request-reject";
    rejectButton.textContent = "Reject";
    rejectButton.addEventListener("click", () => decidePaRequest(request, "rejected"));
    actions.append(approveButton, rejectButton);
    item.append(details, actions);
    list.append(item);
  }
}

async function loadPaRequests() {
  if (currentRole !== "collector" || !currentCollectorProfile) return;
  const card = document.querySelector("#paApprovalCard");
  card.hidden = false;
  try {
    const data = await api("/api/pa-requests");
    renderPaRequests(data.requests || []);
    setNotice(document.querySelector("#paApprovalMessage"), "", false);
  } catch (error) {
    setNotice(document.querySelector("#paApprovalMessage"), error.message);
  }
}

function renderPublicIssueKpis(data) {
  const categories = data.category_counts || [];
  const pie = document.querySelector("#publicIssuePie");
  const legend = document.querySelector("#publicIssueLegend");
  const total = categories.reduce((sum, item) => sum + item.count, 0);
  let position = 0;
  const slices = [];
  legend.replaceChildren();
  for (const item of categories.filter((entry) => entry.count > 0)) {
    const color = PUBLIC_ISSUE_CATEGORY_COLORS[item.category] || PUBLIC_ISSUE_CATEGORY_COLORS.other;
    const nextPosition = position + (item.count / (total || 1)) * 100;
    slices.push(`${color} ${position}% ${nextPosition}%`);
    position = nextPosition;
    const legendItem = document.createElement("li");
    const swatch = document.createElement("span");
    swatch.className = "public-issue-legend-swatch";
    swatch.style.setProperty("--issue-category-color", color);
    const label = makeText(item.label, "public-issue-legend-label");
    legendItem.append(swatch, label, makeText(displayNumber(item.count), "public-issue-legend-count"));
    legend.append(legendItem);
  }
  pie.style.background = slices.length
    ? `conic-gradient(${slices.join(", ")})`
    : "#e8edf3";
  pie.setAttribute(
    "aria-label",
    total
      ? categories.map((item) => `${item.label}: ${item.count}`).join(", ")
      : "No open issues",
  );
  if (!categories.some((item) => item.count > 0)) {
    const emptyCategory = document.createElement("li");
    emptyCategory.className = "empty-note";
    emptyCategory.textContent = "No open category totals.";
    legend.append(emptyCategory);
  }
  document.querySelector("#publicIssueOpenCount").textContent =
    displayNumber(data.open_count || 0);
}

function renderCollectorPublicIssues(data) {
  document.querySelector("#collectorPublicIssuesDistrict").textContent =
    `Open reports for ${data.district} district`;
  renderPublicIssueKpis(data);
  const list = document.querySelector("#collectorPublicIssueList");
  list.replaceChildren();
  if (!data.issues?.length) {
    list.append(makeText("No open public issues in this district.", "empty-state"));
    return;
  }
  for (const issue of data.issues) {
    const card = document.createElement("article");
    card.className = "public-issue-item";
    const heading = document.createElement("div");
    heading.className = "public-issue-item-heading";
    heading.append(
      makeText(issue.category_label, "public-issue-category"),
      makeText(issue.area_name, "public-issue-area"),
      makeText(
        `${displayNumber(issue.report_count)} resident report${issue.report_count === 1 ? "" : "s"}`,
        "public-issue-report-count",
      ),
    );
    card.append(
      heading,
      makeText(
        `AI department suggestion: ${issue.department || "Not yet assigned"}`,
        "public-issue-department",
      ),
      makeText(issue.description, "public-issue-description"),
    );
    appendPublicIssueEnglishTranslation(
      card,
      issue.english_description,
      issue.description,
    );
    const extraReports = (issue.reports || []).slice(1);
    if (extraReports.length) {
      const details = document.createElement("details");
      details.className = "public-issue-more-details";
      const summary = document.createElement("summary");
      summary.className = "public-issue-details-summary";
      summary.textContent =
        `${extraReports.length} additional report detail${extraReports.length === 1 ? "" : "s"}`;
      details.append(summary);
      const reportList = document.createElement("ul");
      for (const report of extraReports) {
        const reportItem = document.createElement("li");
        reportItem.className = "public-issue-details-text";
        const details = typeof report === "string" ? report : report.details;
        const englishDetails = typeof report === "string" ? "" : report.english_details;
        reportItem.textContent = details || "";
        appendPublicIssueEnglishTranslation(reportItem, englishDetails, details);
        reportList.append(reportItem);
      }
      details.append(reportList);
      card.append(details);
    }
    const actions = document.createElement("label");
    actions.className = "public-issue-resolution";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.setAttribute("aria-label", `Mark ${issue.category_label} issue in ${issue.area_name} resolved`);
    checkbox.addEventListener("change", () => resolvePublicIssue(issue, checkbox));
    const resolutionText = document.createElement("span");
    resolutionText.className = "public-issue-resolution-label";
    resolutionText.textContent = "Mark resolved";
    actions.append(checkbox, resolutionText);
    card.append(actions);
    list.append(card);
  }
}

function appendPublicIssueEnglishTranslation(container, translation, original) {
  const englishDescription = String(translation || "").trim();
  if (!englishDescription || englishDescription === String(original || "").trim()) return;
  container.append(
    makeText(`English translation: ${englishDescription}`, "public-issue-translation"),
  );
}

function updatePublicIssueCategoryPreview() {
  const description = document.querySelector("#publicIssueDescription").value.trim();
  const preview = document.querySelector("#publicIssueCategoryPreview");
  if (!description) {
    preview.textContent = "";
    preview.hidden = true;
    return;
  }
  preview.textContent =
    "AI will translate Tamil text and suggest a responsible department when you submit this report.";
  preview.hidden = false;
}

async function loadCollectorPublicIssues() {
  if (currentRole !== "collector" || !currentCollectorProfile) return;
  const list = document.querySelector("#collectorPublicIssueList");
  try {
    const data = await api("/api/public-issues");
    renderCollectorPublicIssues(data);
    setNotice(document.querySelector("#collectorPublicIssuesError"), "", false);
  } catch (error) {
    list.replaceChildren(makeText("District public issues could not be loaded.", "empty-state"));
    setNotice(document.querySelector("#collectorPublicIssuesError"), error.message);
  }
}

async function loadPublicUserIssues() {
  const list = document.querySelector("#publicUserIssueList");
  try {
    const data = await api("/api/public-issues");
    list.replaceChildren();
    if (!data.issues?.length) {
      list.append(makeText("You have not reported any issues yet.", "empty-state"));
      return;
    }
    for (const issue of data.issues) {
      const card = document.createElement("article");
      card.className = `public-issue-item public-user-issue-item${issue.status === "resolved" ? " is-resolved" : ""}`;
      const heading = document.createElement("div");
      heading.className = "public-issue-item-heading";
      heading.append(
        makeText(issue.category_label, "public-issue-category"),
        makeText(issue.area_name, "public-issue-area"),
        makeText(issue.status === "resolved" ? "Resolved" : "Open", "public-issue-status"),
      );
      card.append(
        heading,
        makeText(
          `AI department suggestion: ${issue.department || "Not yet assigned"}`,
          "public-issue-department",
        ),
        makeText(issue.your_details, "public-issue-description"),
      );
      appendPublicIssueEnglishTranslation(
        card,
        issue.your_english_details,
        issue.your_details,
      );
      const reportedAt = issue.reported_at ? `Reported ${formatIst(issue.reported_at)}` : "";
      if (reportedAt) card.append(makeText(reportedAt, "public-issue-reported-at"));
      list.append(card);
    }
  } catch (error) {
    list.replaceChildren(makeText(`Your reports could not be loaded: ${error.message}`, "empty-state"));
  }
}

async function resolvePublicIssue(issue, checkbox) {
  checkbox.disabled = true;
  try {
    await api(`/api/public-issues/${issue.id}`, {
      method: "PATCH",
      body: JSON.stringify({ is_resolved: true }),
    });
    await loadCollectorPublicIssues();
  } catch (error) {
    setNotice(document.querySelector("#collectorPublicIssuesError"), error.message);
    checkbox.checked = false;
    checkbox.disabled = false;
  }
}

async function decidePaRequest(request, decision) {
  if (decision === "rejected" && !window.confirm(`Reject ${request.full_name}'s PA access request?`)) {
    return;
  }
  setNotice(document.querySelector("#paApprovalMessage"), "", false);
  try {
    await api(`/api/pa-requests/${request.id}`, {
      method: "PATCH",
      body: JSON.stringify({ decision }),
    });
    await loadPaRequests();
    setNotice(
      document.querySelector("#paApprovalMessage"),
      decision === "approved"
        ? `${request.full_name} can now sign in as a PA.`
        : `${request.full_name}'s request was rejected.`,
    );
  } catch (error) {
    setNotice(document.querySelector("#paApprovalMessage"), error.message);
  }
}

async function setTaskCompletion(task, isComplete) {
  try {
    await api(`/api/tasks/${task.id}`, {
      method: "PATCH",
      body: JSON.stringify({ is_complete: isComplete }),
    });
    await loadTasks();
  } catch (error) {
    setNotice(document.querySelector("#taskPageError"), error.message);
    await loadTasks();
  }
}

function beginTaskEdit(task) {
  editingTaskId = task.id;
  document.querySelector("#taskDate").value = task.task_date;
  document.querySelector("#taskText").value = task.task_text;
  document.querySelector("#taskEditorHeading").textContent = "Edit task";
  document.querySelector("#saveTaskButton").textContent = "Save task changes";
  document.querySelector("#cancelTaskEdit").hidden = false;
  document.querySelector("#taskEditorHeading").scrollIntoView({ behavior: "smooth", block: "center" });
}

function cancelTaskEdit() {
  editingTaskId = null;
  document.querySelector("#taskForm").reset();
  document.querySelector("#taskDate").value = document.querySelector("#taskDate").min;
  document.querySelector("#taskEditorHeading").textContent = "Add a task";
  document.querySelector("#saveTaskButton").textContent = "Add to Collector's board";
  document.querySelector("#cancelTaskEdit").hidden = true;
  document.querySelector("#taskFormMessage").textContent = "";
}

async function deleteTask(task) {
  if (!window.confirm(`Remove this task from the Collector's board?\n\n${task.task_text}`)) return;
  try {
    await api(`/api/tasks/${task.id}`, { method: "DELETE", body: "{}" });
    if (editingTaskId === task.id) cancelTaskEdit();
    await loadTasks();
  } catch (error) {
    setNotice(document.querySelector("#taskPageError"), error.message);
  }
}

async function loadCollectorWorkspace() {
  await Promise.allSettled([
    loadDashboard(),
    loadIncidentMapData(),
    loadBoundaries(),
    loadIndexStatus(),
  ]);
}

async function loadAssistantEvaluationMetrics({ latestAnswer = false } = {}) {
  const count = document.querySelector("#evaluationCount");
  const grid = document.querySelector(".evaluation-grid");
  const accuracy = document.querySelector("#evaluationAccuracy");
  const relevance = document.querySelector("#evaluationRelevance");
  const hallucination = document.querySelector("#evaluationHallucination");
  const precision = document.querySelector("#evaluationPrecision");
  const recall = document.querySelector("#evaluationRecall");
  const note = document.querySelector("#evaluationNote");
  if (latestAnswer) {
    count.textContent = "Updating metrics for the latest answer…";
    grid.setAttribute("aria-busy", "true");
  }
  try {
    const data = await api("/api/assistant/evaluations");
    const formatScore = (value) => (
      Number.isFinite(Number(value)) && value !== null
        ? `${Number(value).toFixed(1)}%`
        : "—"
    );
    accuracy.textContent = formatScore(data.accuracy);
    relevance.textContent = formatScore(data.relevance);
    hallucination.textContent = (
      data.hallucinationRate === null ? "N/A" : formatScore(data.hallucinationRate)
    );
    precision.textContent = (
      data.precision === null ? "N/A" : formatScore(data.precision)
    );
    recall.textContent = data.recall === null ? "N/A" : formatScore(data.recall);
    count.textContent =
      `${data.evaluatedAnswers} evaluated in the past ${data.windowDays} days`;
    const activity = [];
    if (data.pendingAnswers) activity.push(`${data.pendingAnswers} pending`);
    if (data.failedAnswers) activity.push(`${data.failedAnswers} not scored`);
    if (activity.length) count.textContent += ` · ${activity.join(" · ")}`;
    if (data.evaluatedAnswers === 0) {
      note.textContent =
        "No completed evaluations in this period yet. New Collector assistant answers are evaluated automatically. Scores are estimates from the configured Groq model against retrieved evidence, not human-verified ground truth; recall also counts omitted evidence-backed facts. Question and answer text are not stored with the metrics.";
    } else {
      note.textContent =
        `Hallucination rate counts unsupported or contradicted factual claims (${data.unsupportedClaims} of ${data.factualClaims}). Precision uses supported claims over all factual answer claims; recall uses supported claims over supported plus omitted evidence-backed facts. Recall currently includes ${data.recallEvaluatedAnswers} evaluations with omission counts; older evaluations cannot provide recall. These are estimates from the configured Groq model, not human-verified ground truth. Question and answer text are not stored with the metrics.`;
    }
    if (assistantEvaluationRefreshTimer) {
      window.clearTimeout(assistantEvaluationRefreshTimer);
      assistantEvaluationRefreshTimer = null;
    }
    if (data.pendingAnswers > 0) {
      assistantEvaluationRefreshTimer = window.setTimeout(
        loadAssistantEvaluationMetrics,
        5000,
      );
    }
  } catch (error) {
    accuracy.textContent = "—";
    relevance.textContent = "—";
    hallucination.textContent = "—";
    precision.textContent = "—";
    recall.textContent = "—";
    count.textContent = "Evaluation metrics unavailable";
    note.textContent = error.message;
  } finally {
    if (latestAnswer) grid.removeAttribute("aria-busy");
  }
}

function renderDistrictIncidentKpis() {
  const district = currentCollectorProfile?.city || "";
  const districtData = district ? mapDistrictData.get(district) : null;
  const totalElement = document.querySelector("#metricReported");
  const heading = document.querySelector("#incidentCategoryHeading");
  const pie = document.querySelector("#incidentCategoryPie");
  const legend = document.querySelector("#incidentCategoryLegend");
  const categoryDataReady = mapDistrictData.size > 0;

  heading.textContent = district ? `${district} incident categories` : "District categories";
  legend.replaceChildren();

  if (!district) {
    totalElement.textContent = "—";
    pie.style.background = "#e8edf3";
    pie.setAttribute("aria-label", "Collector district is unavailable");
    appendIncidentCategoryEmpty(legend, "Collector district is unavailable.");
    return;
  }
  if (!categoryDataReady) {
    totalElement.textContent = "—";
    pie.style.background = "#e8edf3";
    pie.setAttribute("aria-label", `Loading incident categories for ${district}`);
    appendIncidentCategoryEmpty(legend, "Loading incident data…");
    return;
  }
  if (!districtData) {
    totalElement.textContent = "—";
    pie.style.background = "#e8edf3";
    pie.setAttribute("aria-label", `No incident data returned for ${district}`);
    appendIncidentCategoryEmpty(legend, "District incident data is unavailable.");
    return;
  }

  const incidents = Array.isArray(districtData.incidents) ? districtData.incidents : [];
  const parsedTotal = Number(districtData.totalCount);
  const total = Number.isFinite(parsedTotal) ? parsedTotal : incidents.length;
  totalElement.textContent = displayNumber(total);

  const categoryCounts = new Map();
  for (const incident of incidents) {
    const category = String(incident.category || "other").toLowerCase();
    const displayCategory = INCIDENT_CATEGORY_CHART_LABELS.has(category) ? category : "other";
    const style = INCIDENT_CATEGORY_STYLE_BY_ID.get(displayCategory) ||
      INCIDENT_CATEGORY_STYLE_BY_ID.get("other");
    const label = INCIDENT_CATEGORY_CHART_LABELS.get(displayCategory);
    const color = INCIDENT_CATEGORY_CHART_COLOR_OVERRIDES[displayCategory] || style.color;
    const item = categoryCounts.get(displayCategory) || { label, color, count: 0 };
    item.count += 1;
    categoryCounts.set(displayCategory, item);
  }

  const categories = [...categoryCounts.entries()]
    .map(([category, item]) => ({ category, ...item }))
    .sort((left, right) => right.count - left.count || left.label.localeCompare(right.label));
  const categorizedTotal = categories.reduce((sum, item) => sum + item.count, 0);
  let position = 0;
  const slices = categories.map((item) => {
    const end = position + (item.count / categorizedTotal) * 100;
    const slice = `${item.color} ${position}% ${end}%`;
    position = end;
    const row = document.createElement("li");
    const swatch = document.createElement("span");
    swatch.className = "incident-category-swatch";
    swatch.style.backgroundColor = item.color;
    row.append(
      swatch,
      makeText(item.label, "incident-category-label"),
      makeText(displayNumber(item.count), "incident-category-count"),
    );
    legend.append(row);
    return slice;
  });
  pie.style.background = slices.length ? `conic-gradient(${slices.join(", ")})` : "#e8edf3";
  pie.setAttribute(
    "aria-label",
    categories.length
      ? `${district} incident categories in the past 7 days: ${categories.map((item) => `${item.label}: ${item.count}`).join(", ")}`
      : `No reported incidents in ${district} in the past 7 days`,
  );
  if (!categories.length) {
    appendIncidentCategoryEmpty(legend, "No incidents reported in the past 7 days.");
  }
}

function appendIncidentCategoryEmpty(legend, message) {
  const empty = document.createElement("li");
  empty.className = "metric-category-empty";
  empty.textContent = message;
  legend.append(empty);
}

function titleCase(value) {
  return String(value || "")
    .replaceAll("_", " ")
    .replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

function renderDistrictIncidentChart() {
  const chart = document.querySelector("#districtIncidentChart");
  const districtEntries = [...districtCounts.entries()];
  const entries = districtEntries.filter(([, count]) => count > 0).sort(
    ([leftName, leftCount], [rightName, rightCount]) =>
      rightCount - leftCount || leftName.localeCompare(rightName),
  );
  const total = districtEntries.reduce((sum, [, count]) => sum + count, 0);
  document.querySelector("#districtIncidentTotal").textContent =
    districtEntries.length ? displayNumber(total) : "—";
  document.querySelector("#districtIncidentTotalCaption").textContent =
    districtEntries.length
      ? `${entries.length} of ${districtEntries.length} districts with reports`
      : "Map counts unavailable";

  if (!districtEntries.length || !entries.length) {
    const empty = document.createElement("li");
    empty.className = "empty-state";
    empty.textContent = districtEntries.length
      ? "No districts have reported incidents in the past 7 days."
      : "District incident counts are not available.";
    chart.replaceChildren(empty);
    return;
  }

  const maxCount = Math.max(1, ...entries.map(([, count]) => count));
  const rows = entries.map(([district, count]) => {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "district-count-bar";
    button.dataset.district = district;
    const incidentLabel = count === 1 ? "incident" : "incidents";
    button.setAttribute(
      "aria-label",
      `${district}: ${count} ${incidentLabel} in the past 7 days. Select to view this district on the map.`,
    );
    button.setAttribute("aria-pressed", String(selectedDistrict.value === district));

    const name = document.createElement("span");
    name.className = "district-count-name";
    name.textContent = district;

    const track = document.createElement("span");
    track.className = "district-count-track";
    track.setAttribute("aria-hidden", "true");
    const fill = document.createElement("span");
    fill.className = "district-count-fill";
    fill.style.width = `${(count / maxCount) * 100}%`;
    track.append(fill);

    const value = document.createElement("strong");
    value.className = "district-count-value";
    value.textContent = displayNumber(count);
    button.append(name, track, value);
    button.addEventListener("click", () => {
      void selectDistrict(district);
      document.querySelector("#districts").scrollIntoView({ behavior: "smooth", block: "start" });
    });
    item.append(button);
    return item;
  });
  chart.replaceChildren(...rows);
}

function updateDistrictIncidentChartSelection() {
  document.querySelectorAll(".district-count-bar").forEach((button) => {
    const selected = button.dataset.district === selectedDistrict.value;
    button.classList.toggle("is-selected", selected);
    button.setAttribute("aria-pressed", String(selected));
  });
}

function renderDashboard(data) {
  const freshness = data.freshness;
  document.querySelector("#metricFreshness").textContent =
    freshness ? formatIst(freshness, { dateStyle: "short", timeStyle: "short" }) : "Unknown";
  if (data.tngis_error) {
    setNotice(
      document.querySelector("#pageError"),
      `TNGIS accident metrics could not be refreshed: ${data.tngis_error}`,
    );
  }
  document.querySelector("#lastUpdated").textContent =
    `Dashboard loaded ${formatIst(new Date().toISOString(), { timeStyle: "short" })}`;
  updateMapSelection();
}

function getDistrictRings(feature) {
  if (feature.geometry?.type === "Polygon") return feature.geometry.coordinates || [];
  if (feature.geometry?.type === "MultiPolygon") return (feature.geometry.coordinates || []).flat();
  return [];
}

function renderMap(features) {
  const map = document.querySelector("#districtMap");
  const loading = document.querySelector("#mapLoading");
  map.replaceChildren();
  if (!features.length) {
    loading.textContent = "District boundary data is not available.";
    return;
  }

  const positions = [];
  for (const feature of features) {
    for (const ring of getDistrictRings(feature)) {
      for (const point of ring) {
        if (Array.isArray(point) && Number.isFinite(point[0]) && Number.isFinite(point[1])) {
          positions.push(point);
        }
      }
    }
  }
  if (!positions.length) {
    loading.textContent = "The district boundary data could not be drawn.";
    return;
  }
  const bounds = {
    minX: Infinity,
    maxX: -Infinity,
    minY: Infinity,
    maxY: -Infinity,
  };
  for (const [longitude, latitude] of positions) {
    bounds.minX = Math.min(bounds.minX, longitude);
    bounds.maxX = Math.max(bounds.maxX, longitude);
    bounds.minY = Math.min(bounds.minY, latitude);
    bounds.maxY = Math.max(bounds.maxY, latitude);
  }
  const margin = 28;
  const scale = Math.min(
    (640 - margin * 2) / Math.max(bounds.maxX - bounds.minX, 0.001),
    (700 - margin * 2) / Math.max(bounds.maxY - bounds.minY, 0.001),
  );
  const width = (bounds.maxX - bounds.minX) * scale;
  const height = (bounds.maxY - bounds.minY) * scale;
  const offsetX = (640 - width) / 2;
  const offsetY = (700 - height) / 2;
  const project = ([longitude, latitude]) => [
    offsetX + (longitude - bounds.minX) * scale,
    offsetY + (bounds.maxY - latitude) * scale,
  ];
  mapProject = project;

  for (const feature of features) {
    const district = feature.properties?.district;
    if (!district) continue;
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    const commands = [];
    for (const ring of getDistrictRings(feature)) {
      if (!ring.length) continue;
      const points = ring.map(project);
      commands.push(
        `M${points[0][0].toFixed(2)},${points[0][1].toFixed(2)}`,
        ...points.slice(1).map(([x, y]) => `L${x.toFixed(2)},${y.toFixed(2)}`),
        "Z",
      );
    }
    path.setAttribute("d", commands.join(" "));
    path.setAttribute("class", "district-shape");
    path.setAttribute("data-district", district);
    path.setAttribute("tabindex", "0");
    path.setAttribute("role", "button");
    path.setAttribute("aria-label", `${district}, ${districtCounts.get(district) || 0} reports in the past 7 days`);
    const title = document.createElementNS("http://www.w3.org/2000/svg", "title");
    title.textContent = `${district} · ${districtCounts.get(district) || 0} reported records`;
    path.append(title);
    path.addEventListener("click", () => selectDistrict(district));
    path.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        selectDistrict(district);
      }
    });
    map.append(path);
  }
  loading.hidden = true;
  updateMapSelection();
  updateMapCategoryColors();
  zoomMapToDistrict(selectedDistrict.value);
  renderMapMarkers();
}

function updateMapCategoryColors() {
  for (const shape of document.querySelectorAll(".district-shape")) {
    const district = shape.getAttribute("data-district");
    const districtData = mapDistrictData.get(district);
    const dominantCategory = districtData?.dominantCategory;
    const style = INCIDENT_CATEGORY_STYLE_BY_ID.get(dominantCategory) ||
      INCIDENT_CATEGORY_STYLE_BY_ID.get("other");
    shape.style.setProperty("--district-fill", dominantCategory ? style.color : "#E8EDF3");
    const reportCount = districtData?.totalCount || 0;
    const categoryLabel = dominantCategory
      ? INCIDENT_CATEGORY_STYLE_BY_ID.get(dominantCategory)?.label || "Other incidents"
      : "no category-coded reports";
    const description = `${district} · ${reportCount} reports in the past 7 days · ${categoryLabel}`;
    shape.setAttribute("aria-label", description);
    const title = shape.querySelector("title");
    if (title) title.textContent = description;
  }
}

function renderMapCategoryLegend() {
  const legend = document.querySelector("#mapCategoryLegend");
  legend.replaceChildren(...INCIDENT_CATEGORY_STYLES.map(({ label, color }) => {
    const item = document.createElement("li");
    item.className = "map-category-item";
    const swatch = document.createElement("span");
    swatch.className = "map-category-swatch";
    swatch.style.backgroundColor = color;
    swatch.setAttribute("aria-hidden", "true");
    const text = document.createElement("span");
    text.textContent = label;
    item.append(swatch, text);
    return item;
  }));
}

function updateMapSelection() {
  document.querySelectorAll(".district-shape").forEach((shape) => {
    const selected = shape.getAttribute("data-district") === selectedDistrict.value;
    shape.classList.toggle("is-selected", selected);
    shape.setAttribute("aria-pressed", String(selected));
  });
  updateDistrictIncidentChartSelection();
}

async function loadBoundaries() {
  const sourceLabel = document.querySelector("#mapSource");
  try {
    const data = await api("/api/boundaries");
    mapFeatures = data.features || [];
    renderMap(mapFeatures);
    sourceLabel.textContent = data.source || "Configured boundary source";
    const vintage = data.vintages?.length
      ? ` Feature vintage: ${data.vintages.join(", ")}.`
      : " Feature vintage not specified by the source.";
    document.querySelector("#mapDisclaimer").textContent =
      `${data.source || "Community boundary source"}.${vintage} Incident counts include dated, deduplicated reports published in the past 7 days. Reports and boundaries are unverified; verify before official decisions.`;
  } catch (error) {
    sourceLabel.textContent = "Boundary data unavailable";
    document.querySelector("#mapLoading").textContent = error.message;
    setNotice(document.querySelector("#pageError"), `District map could not be loaded: ${error.message}`);
  }
}

function applyIncidentMapData(data) {
  const districtEntries = Object.entries(data.districts || {});
  mapDistrictData = new Map(districtEntries);
  districtCounts = new Map(
    districtEntries.map(([name, district]) => [name, Number(district.totalCount) || 0]),
  );
  renderDistrictIncidentKpis();
  renderDistrictIncidentChart();
  const placeholder = districtPicker.querySelector('option[value=""]');
  districtPicker.replaceChildren(placeholder);
  for (const [name, district] of districtEntries) {
    const option = document.createElement("option");
    option.value = name;
    option.textContent = `${name} · ${district.totalCount || 0}`;
    districtPicker.append(option);
  }
  const updated = document.querySelector("#mapLastUpdated");
  updated.textContent = data.lastUpdated
    ? `Last updated ${formatIst(data.lastUpdated, { dateStyle: "short", timeStyle: "short" })}`
    : "Last updated: —";
  updateMapCategoryColors();
  renderMapMarkers();
  if (selectedDistrict.value) void selectDistrict(selectedDistrict.value);
}

async function loadIncidentMapData() {
  try {
    applyIncidentMapData(await api("/api/incidents"));
  } catch (error) {
    document.querySelector("#mapLastUpdated").textContent = "Last updated unavailable";
    setNotice(document.querySelector("#pageError"), `Incident map data could not be loaded: ${error.message}`);
  }
}

function zoomMapToDistrict(district) {
  const map = document.querySelector("#districtMap");
  if (!district) {
    map.setAttribute("viewBox", "0 0 640 700");
    return;
  }
  const shape = map.querySelector(
    `.district-shape[data-district="${CSS.escape(district)}"]`,
  );
  if (!shape) return;
  const bounds = shape.getBBox();
  const width = Math.max(bounds.width * 1.8, 92);
  const height = width * (700 / 640);
  const centerX = bounds.x + bounds.width / 2;
  const centerY = bounds.y + bounds.height / 2;
  map.setAttribute(
    "viewBox",
    `${centerX - width / 2} ${centerY - height / 2} ${width} ${height}`,
  );
}

function showMapIncidentPopup(incident) {
  const popup = document.querySelector("#mapIncidentPopup");
  document.querySelector("#mapIncidentPopupTitle").textContent = incident.title || "Incident report";
  document.querySelector("#mapIncidentPopupCategory").textContent =
    INCIDENT_CATEGORY_STYLE_BY_ID.get(incident.category)?.label ||
    titleCase(incident.category);
  document.querySelector("#mapIncidentPopupPlace").textContent =
    `Place: ${incident.placeName || "Not specified"} · Source: ${incident.source || "Google News"}`;
  const link = document.querySelector("#mapIncidentPopupSource");
  if (typeof incident.url === "string" && incident.url.startsWith("https://")) {
    link.href = incident.url;
    link.hidden = false;
  } else {
    link.removeAttribute("href");
    link.hidden = true;
  }
  popup.hidden = false;
}

function renderMapMarkers() {
  const map = document.querySelector("#districtMap");
  map.querySelector(".incident-markers")?.remove();
  const district = selectedDistrict.value;
  const data = mapDistrictData.get(district);
  if (!district || !data || !mapProject) return;

  const markers = svgElement("g", {
    class: "incident-markers",
    "aria-label": `${data.incidents.length} incident markers in ${district}`,
  });
  for (const incident of data.incidents) {
    if (
      incident.lat === null || incident.lat === undefined
      || incident.lon === null || incident.lon === undefined
      || !Number.isFinite(Number(incident.lat))
      || !Number.isFinite(Number(incident.lon))
    ) continue;
    const [x, y] = mapProject([Number(incident.lon), Number(incident.lat)]);
    const marker = svgElement("g", {
      class: "incident-marker",
      tabindex: "0",
      role: "button",
      "aria-label": `${incident.title}, ${titleCase(incident.category)}, ${incident.placeName}`,
    });
    marker.append(svgElement("circle", { cx: x, cy: y, r: 5 }));
    const title = svgElement("title");
    title.textContent = `${incident.title} · ${incident.placeName}`;
    marker.append(title);
    marker.addEventListener("click", () => showMapIncidentPopup(incident));
    marker.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        showMapIncidentPopup(incident);
      }
    });
    markers.append(marker);
  }
  map.append(markers);
}

function renderMapIncident(incident) {
  return renderIncident({
    title: incident.title,
    category: incident.category,
    published_at: incident.publishedAt,
    description: `Place: ${incident.placeName || "Not specified"}`,
    sources: [{
      source_name: incident.source,
      source_url: incident.url,
      published_at: incident.publishedAt,
    }],
  });
}

function closeMapIncidentPopup() {
  document.querySelector("#mapIncidentPopup").hidden = true;
}

document.querySelector("#closeMapIncidentPopup").addEventListener(
  "click",
  closeMapIncidentPopup,
);

async function selectDistrict(district) {
  selectedDistrict.value = district || "";
  districtPicker.value = selectedDistrict.value;
  updateMapSelection();
  zoomMapToDistrict(selectedDistrict.value);
  closeMapIncidentPopup();
  renderMapMarkers();
  const title = document.querySelector("#districtDetailTitle");
  const count = document.querySelector("#districtIncidentCount");
  const summary = document.querySelector("#districtDetailSummary");
  const categories = document.querySelector("#districtCategories");
  const incidentList = document.querySelector("#incidentList");
  const incidentListTitle = document.querySelector("#incidentListTitle");
  const askButton = document.querySelector("#askAboutDistrict");

  if (!district) {
    title.textContent = "Select a district";
    count.textContent = "—";
    summary.textContent = "Choose a district on the map or from the list to see reported information.";
    categories.replaceChildren(makeText("Select a district to view categories.", "empty-note"));
    incidentListTitle.textContent = "District incident reports";
    incidentList.replaceChildren(makeText("Select a district to view its reported incidents.", "empty-state"));
    askButton.disabled = true;
    updateChatDistrictContext();
    return;
  }

  title.textContent = district;
  count.textContent = "Loading…";
  summary.textContent = "The configured feeds do not provide verified active status or severity.";
  categories.replaceChildren();
  incidentListTitle.textContent = `${district} · reports from the past 7 days`;
  incidentList.replaceChildren(makeText("Loading incident reports…", "empty-state"));
  askButton.disabled = false;
  updateChatDistrictContext();

  try {
    const incidents = mapDistrictData.get(district)?.incidents || [];
    count.textContent = new Intl.NumberFormat("en-IN").format(incidents.length);
    if (!incidents.length) {
      summary.textContent =
        "No matching reports were found in the past 7 days. This does not mean no incidents occurred.";
      categories.replaceChildren(makeText("No reports in the past 7 days.", "empty-note"));
      incidentList.replaceChildren(makeText(
        "No reports were found in the past 7 days. This does not mean no incidents occurred.",
        "empty-state",
      ));
      return;
    }
    const categoryNames = [...new Set(incidents.map((record) => titleCase(record.category)))];
    summary.textContent = `${incidents.length} deduplicated reports from the past 7 days. These are unverified reports, not a complete incident register.`;
    for (const category of categoryNames) {
      const tag = makeText(category, "category-tag");
      applyCategoryColor(tag, category.replaceAll(" ", "_").toLowerCase());
      categories.append(tag);
    }
    incidentList.replaceChildren(...incidents.slice(0, 10).map(renderMapIncident));
  } catch (error) {
    count.textContent = "Unavailable";
    incidentList.replaceChildren(makeText(error.message, "empty-state"));
  }
}

function makeText(text, className) {
  const element = document.createElement("p");
  element.className = className;
  element.textContent = text;
  return element;
}

function renderIncident(record) {
  const article = document.createElement("article");
  article.className = "incident-row";
  const header = document.createElement("div");
  header.className = "incident-row-header";
  const title = document.createElement("h4");
  title.textContent = record.title || "Untitled report";
  const date = document.createElement("time");
  date.textContent = formatIst(record.published_at, { dateStyle: "medium", timeStyle: "short" });
  header.append(title, date);
  const category = makeText(titleCase(record.category), "incident-category");
  applyCategoryColor(category, record.category);
  article.append(header, category);
  if (record.description) {
    const description = makeText(record.description, "incident-description");
    article.append(description);
  }
  const status = makeText(
    "Verification: unverified news/web report · status and severity unavailable",
    "incident-caveat",
  );
  article.append(status);
  const sourceList = document.createElement("div");
  sourceList.className = "incident-sources";
  for (const source of record.sources || []) {
    if (!source.source_url || !source.source_url.startsWith("https://")) continue;
    const link = document.createElement("a");
    link.href = source.source_url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = `${source.source_name || "Source"} · ${formatIst(source.published_at, { dateStyle: "short" })}`;
    sourceList.append(link);
  }
  if (sourceList.childElementCount) article.append(sourceList);
  return article;
}

function updateChatDistrictContext() {
  const context = selectedDistrict.value || "Tamil Nadu statewide";
  document.querySelector("#chatDistrictContext").textContent = context;
  document.querySelector("#clearDistrictContext").hidden = !selectedDistrict.value;
}

function appendSourceSection(message, sources) {
  const validSources = (sources || []).filter((source) =>
    typeof source.url === "string" && source.url.startsWith("https://"),
  );
  if (!validSources.length) return;
  const sourceSection = document.createElement("div");
  sourceSection.className = "answer-sources";
  sourceSection.append(makeText("Sources cited", "answer-sources-heading"));
  for (const source of validSources) {
    const link = document.createElement("a");
    link.href = source.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    const citation = /^\d+$/.test(String(source.citation_id || ""))
      ? `[${source.citation_id}] `
      : "";
    link.textContent = `${citation}${source.name} · ${source.evidence_level}`;
    sourceSection.append(link);
  }
  message.append(sourceSection);
}

function appendChatMessage(role, text, sources = []) {
  document.querySelector(".assistant-welcome")?.remove();
  const message = document.createElement("article");
  message.className = `chat-message chat-message-${role}`;
  const label = makeText(role === "assistant" ? "District intelligence assistant" : "You", "chat-message-label");
  const content = document.createElement("div");
  content.className = "chat-message-content";
  renderMessageText(content, text);
  message.append(label, content);
  appendSourceSection(message, sources);
  chatMessages.append(message);
  chatMessages.scrollTop = chatMessages.scrollHeight;
  return message;
}

function svgElement(name, attributes = {}) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(attributes)) {
    element.setAttribute(key, String(value));
  }
  return element;
}

function addSvgText(svg, x, y, value, className = "") {
  const text = svgElement("text", { x, y, class: className });
  text.textContent = value;
  svg.append(text);
  return text;
}

function createChartShell(visual, title, description) {
  visual.setAttribute("role", "group");
  visual.setAttribute("aria-label", description);
  const heading = makeText(title, "response-chart-title");
  visual.append(heading);
  return heading;
}

function renderBarChart(visual, data) {
  const labels = (data.labels || []).slice(0, 12);
  const values = (data.values || []).slice(0, labels.length).map(Number);
  if (!labels.length || values.some((value) => !Number.isFinite(value))) return false;
  createChartShell(visual, data.series_label || "Reported incidents", "Bar chart of reported incident counts");
  const svg = svgElement("svg", {
    viewBox: "0 0 640 290",
    class: "response-chart-svg",
    role: "img",
    "aria-label": "Reported incident counts by category or district",
  });
  const maxValue = Math.max(...values, 1);
  const chartLeft = 44;
  const chartTop = 22;
  const chartHeight = 195;
  const usableWidth = 570;
  const groupWidth = usableWidth / labels.length;
  const barWidth = Math.min(42, groupWidth * 0.62);
  svg.append(svgElement("line", { x1: chartLeft, y1: chartTop + chartHeight, x2: 620, y2: chartTop + chartHeight, class: "chart-axis" }));
  labels.forEach((label, index) => {
    const barHeight = (values[index] / maxValue) * (chartHeight - 14);
    const x = chartLeft + index * groupWidth + (groupWidth - barWidth) / 2;
    const y = chartTop + chartHeight - barHeight;
    const rect = svgElement("rect", {
      x, y, width: barWidth, height: barHeight, rx: 5,
      class: "response-bar",
      tabindex: 0,
    });
    const tooltip = svgElement("title");
    tooltip.textContent = `${label}: ${values[index]}`;
    rect.append(tooltip);
    svg.append(rect);
    addSvgText(svg, x + barWidth / 2, y - 5, String(values[index]), "chart-value");
    const labelText = addSvgText(svg, x + barWidth / 2, chartTop + chartHeight + 20, label.replaceAll("_", " "), "chart-label");
    labelText.setAttribute("transform", `rotate(-25 ${x + barWidth / 2} ${chartTop + chartHeight + 20})`);
  });
  visual.append(svg);
  return true;
}

function categoryColor(category) {
  return INCIDENT_CATEGORY_STYLE_BY_ID.get(category)?.color || "#9E9E9E";
}

function renderDonutChart(visual, data) {
  const items = (data.labels || []).slice(0, 10).map((label, index) => ({
    label,
    value: Number(data.values?.[index]),
  })).filter((item) => Number.isFinite(item.value) && item.value >= 0);
  const total = items.reduce((sum, item) => sum + item.value, 0);
  if (!items.length || total <= 0) return false;
  createChartShell(visual, "Incident category distribution", "Donut chart of reported incident categories");
  const svg = svgElement("svg", {
    viewBox: "0 0 260 220",
    class: "response-donut-svg",
    role: "img",
    "aria-label": "Incident category share",
  });
  const centerX = 130;
  const centerY = 108;
  const radius = 72;
  const circumference = 2 * Math.PI * radius;
  let offset = 0;
  for (const item of items) {
    const length = item.value / total * circumference;
    const segment = svgElement("circle", {
      cx: centerX, cy: centerY, r: radius, fill: "none",
      stroke: categoryColor(item.label), "stroke-width": 26,
      "stroke-dasharray": `${length} ${circumference - length}`,
      "stroke-dashoffset": -offset,
      class: "donut-segment",
      tabindex: 0,
    });
    const tooltip = svgElement("title");
    tooltip.textContent = `${item.label.replaceAll("_", " ")}: ${item.value} (${Math.round(item.value / total * 100)}%)`;
    segment.append(tooltip);
    svg.append(segment);
    offset += length;
  }
  addSvgText(svg, centerX, centerY - 2, String(total), "donut-total");
  addSvgText(svg, centerX, centerY + 17, "reports", "donut-caption");
  visual.append(svg);
  const legend = document.createElement("ul");
  legend.className = "response-chart-legend";
  for (const item of items) {
    const entry = document.createElement("li");
    const swatch = document.createElement("span");
    swatch.className = "chart-legend-swatch";
    swatch.style.backgroundColor = categoryColor(item.label);
    const label = document.createElement("span");
    label.textContent = `${titleCase(item.label)} · ${item.value}`;
    entry.append(swatch, label);
    legend.append(entry);
  }
  visual.append(legend);
  return true;
}

function renderLineChart(visual, data) {
  const points = (data.points || []).filter((point) =>
    point.date && Number.isFinite(Number(point.value)),
  );
  if (points.length < 2) return false;
  createChartShell(visual, "Reported incident trend", "Line chart of reported incidents over time");
  const svg = svgElement("svg", {
    viewBox: "0 0 640 280",
    class: "response-chart-svg",
    role: "img",
    "aria-label": "Daily reported incident counts",
  });
  const xStart = 50;
  const xEnd = 610;
  const yStart = 25;
  const yEnd = 220;
  const maxValue = Math.max(...points.map((point) => Number(point.value)), 1);
  const coords = points.map((point, index) => ({
    ...point,
    x: xStart + index * (xEnd - xStart) / (points.length - 1),
    y: yEnd - Number(point.value) / maxValue * (yEnd - yStart),
  }));
  for (let tick = 0; tick <= 4; tick += 1) {
    const y = yEnd - tick * (yEnd - yStart) / 4;
    svg.append(svgElement("line", { x1: xStart, y1: y, x2: xEnd, y2: y, class: "chart-gridline" }));
  }
  svg.append(svgElement("polyline", {
    points: coords.map((point) => `${point.x},${point.y}`).join(" "),
    class: "response-line",
  }));
  coords.forEach((point, index) => {
    const circle = svgElement("circle", { cx: point.x, cy: point.y, r: 4, class: "response-line-point", tabindex: 0 });
    const tooltip = svgElement("title");
    tooltip.textContent = `${formatIst(point.date, { dateStyle: "medium" })}: ${point.value} incidents`;
    circle.append(tooltip);
    svg.append(circle);
    if (index === 0 || index === coords.length - 1 || index % Math.ceil(coords.length / 5) === 0) {
      addSvgText(svg, point.x, 248, formatIst(point.date, { dateStyle: "short" }), "chart-label");
    }
  });
  visual.append(svg);
  return true;
}

function renderResponseMap(visual, data) {
  const sourceMap = document.querySelector("#districtMap");
  const mapDistricts = data.districts || [];
  if (!mapDistricts.length) return false;
  createChartShell(visual, "Reported areas by district", "District map highlighting matching reported incident areas");
  const affected = new Map(mapDistricts.map((item) => [item.district, item]));
  if (sourceMap?.querySelector(".district-shape")) {
    const map = sourceMap.cloneNode(true);
    map.removeAttribute("id");
    map.classList.add("response-district-map");
    for (const shape of map.querySelectorAll(".district-shape")) {
      const district = shape.getAttribute("data-district");
      shape.classList.remove("is-selected");
      shape.addEventListener("click", () => selectDistrict(district));
      shape.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          selectDistrict(district);
        }
      });
      const report = affected.get(district);
      if (!report) {
        shape.style.setProperty("--district-fill", "#E8EDF3");
        shape.style.opacity = "0.28";
        continue;
      }
      const dominantCategory = Object.entries(report.categories || {})
        .sort((left, right) => right[1] - left[1] || left[0].localeCompare(right[0]))[0]?.[0];
      shape.style.setProperty("--district-fill", categoryColor(dominantCategory));
      shape.style.opacity = "1";
      shape.setAttribute("aria-label", `${district}: ${report.count} matching reported incident(s)`);
      const title = shape.querySelector("title");
      if (title) title.textContent = `${district} · ${report.count} matching reported incident(s)`;
    }
    visual.append(map);
  } else {
    visual.append(makeText("District boundaries are unavailable; matching districts are listed below.", "response-visual-note"));
  }
  const list = document.createElement("ul");
  list.className = "response-map-districts";
  for (const report of mapDistricts.slice(0, 12)) {
    const item = makeText(`${report.district} · ${report.count}`, "response-map-district");
    list.append(item);
  }
  visual.append(list);
  const categoryLegend = document.querySelector("#mapCategoryLegend")?.cloneNode(true);
  if (categoryLegend?.childElementCount) {
    categoryLegend.removeAttribute("id");
    categoryLegend.classList.add("response-map-category-legend");
    visual.append(categoryLegend);
  }
  const note = makeText("District-level reported records only; exact incident coordinates and active status are not available.", "response-visual-note");
  visual.append(note);
  return true;
}

function renderIncidentDetails(record) {
  const item = document.createElement("li");
  item.className = "response-timeline-item";
  const time = document.createElement("time");
  if (record.published_at) {
    time.dateTime = record.published_at;
    time.textContent = formatIst(record.published_at, { dateStyle: "medium", timeStyle: "short" });
  } else {
    time.textContent = "Date not available";
  }
  const title = makeText(record.title || "Untitled incident report", "response-record-title");
  const details = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = `${record.district} · ${titleCase(record.category)} · ${record.severity}`;
  details.append(summary);
  if (record.description) details.append(makeText(record.description, "response-record-description"));
  item.append(time, title, details);
  return item;
}

function renderTimeline(visual, data) {
  const records = data.records || [];
  if (!records.length) return false;
  createChartShell(visual, "Incident timeline", "Timeline of retrieved incident records");
  const timeline = document.createElement("ol");
  timeline.className = "response-timeline";
  for (const record of records.slice(0, 30)) timeline.append(renderIncidentDetails(record));
  visual.append(timeline);
  return true;
}

function renderResponseTable(visual, data) {
  const records = data.records || [];
  if (!records.length) return false;
  createChartShell(visual, "Incident records", "Table of retrieved incident records");
  const wrapper = document.createElement("div");
  wrapper.className = "response-table-wrap";
  const table = document.createElement("table");
  const headers = ["Incident", "District", "Category", "Date", "Status", "Severity"];
  const head = document.createElement("thead");
  const headerRow = document.createElement("tr");
  for (const value of headers) {
    const cell = document.createElement("th");
    cell.scope = "col";
    cell.textContent = value;
    headerRow.append(cell);
  }
  head.append(headerRow);
  const body = document.createElement("tbody");
  for (const record of records.slice(0, 30)) {
    const row = document.createElement("tr");
    const values = [
      record.title,
      record.district,
      titleCase(record.category),
      record.published_at ? formatIst(record.published_at, { dateStyle: "medium" }) : "Not dated",
      record.status,
      record.severity,
    ];
    for (let index = 0; index < values.length; index += 1) {
      const cell = document.createElement("td");
      cell.textContent = values[index] || "—";
      if (index === 4) {
        cell.className = `response-status response-status-${String(record.status).toLowerCase().replaceAll(/[^a-z0-9]+/g, "-")}`;
      } else if (index === 5) {
        cell.className = `response-severity response-severity-${String(record.severity).toLowerCase()}`;
      }
      row.append(cell);
    }
    body.append(row);
  }
  table.append(head, body);
  wrapper.append(table);
  visual.append(wrapper);
  if (data.truncated) {
    visual.append(makeText("Showing the 30 most recent records.", "response-visual-note"));
  }
  return true;
}

function renderResponseVisualization(message, response) {
  if (response.response_type === "text" || !response.visualization_data) return;
  const visual = document.createElement("section");
  visual.className = `chat-response-visual chat-response-${response.response_type}`;
  visual.setAttribute("aria-label", response.title || "Response visualization");
  const data = response.visualization_data;
  let rendered = true;
  if (response.response_type === "kpi_cards") {
    const grid = document.createElement("div");
    grid.className = "response-kpi-grid";
    for (const metric of data.metrics || []) {
      const card = document.createElement("article");
      card.className = "response-kpi-card";
      card.append(makeText(metric.label, "response-kpi-label"));
      card.append(makeText(new Intl.NumberFormat("en-IN").format(metric.value), "response-kpi-value"));
      grid.append(card);
    }
    visual.append(grid);
  } else if (response.response_type === "bar_chart") {
    rendered = renderBarChart(visual, data);
  } else if (response.response_type === "donut_chart") {
    rendered = renderDonutChart(visual, data);
  } else if (response.response_type === "line_chart") {
    rendered = renderLineChart(visual, data);
  } else if (response.response_type === "district_map") {
    rendered = renderResponseMap(visual, data);
  } else if (response.response_type === "timeline") {
    rendered = renderTimeline(visual, data);
  } else if (response.response_type === "table") {
    rendered = renderResponseTable(visual, data);
  }
  if (!rendered) return;
  const note = [data.scope && `Scope: ${data.scope}`, data.record_basis]
    .filter(Boolean)
    .join(" · ");
  if (note) visual.append(makeText(note, "response-visual-note"));
  message.append(visual);
}

function renderStructuredChatMessage(message, response) {
  const content = message.querySelector(".chat-message-content");
  content.replaceChildren();
  if (response.title) {
    content.append(makeText(response.title, "chat-answer-heading"));
  }
  if (response.summary) {
    content.append(makeText("Direct answer", "response-section-heading"));
    const summary = document.createElement("div");
    summary.className = "chat-answer-summary";
    renderMessageText(summary, response.summary);
    content.append(summary);
  }
  if (response.answer) {
    content.append(makeText("Explanation", "response-section-heading"));
    renderMessageText(content, response.answer);
  }
  if (!response.answer && !response.summary) {
    content.append(makeText("No answer was returned.", "chat-answer-paragraph"));
  }
  renderResponseVisualization(message, response);
  if (response.key_observations?.length) {
    const section = document.createElement("section");
    section.className = "response-observations";
    section.append(makeText("Key points", "response-section-heading"));
    const list = document.createElement("ul");
    for (const observation of response.key_observations) {
      list.append(makeText(observation, "response-observation"));
    }
    section.append(list);
    message.append(section);
  }
  if (response.priority_alerts?.length) {
    const section = document.createElement("section");
    section.className = "response-alerts";
    section.append(makeText("Verified priority alerts", "response-section-heading"));
    const list = document.createElement("ul");
    for (const alert of response.priority_alerts) {
      list.append(makeText(alert, "response-alert"));
    }
    section.append(list);
    message.append(section);
  }
  if (response.retrieval_notice) {
    message.append(makeText(response.retrieval_notice, "response-retrieval-notice"));
  }
  if (response.last_updated) {
    const updated = makeText(
      `Evidence timestamp: ${formatIst(response.last_updated, { dateStyle: "medium", timeStyle: "short" })}`,
      "response-last-updated",
    );
    message.append(updated);
  }
  appendSourceSection(message, response.sources);
}

function appendInlineFormatting(container, value) {
  const pattern = /\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\((https:\/\/[^)\s]+)\)/g;
  let cursor = 0;
  for (const match of value.matchAll(pattern)) {
    const index = match.index ?? 0;
    if (index > cursor) container.append(document.createTextNode(value.slice(cursor, index)));
    if (match[1]) {
      const strong = document.createElement("strong");
      strong.textContent = match[1];
      container.append(strong);
    } else if (match[2]) {
      const code = document.createElement("code");
      code.textContent = match[2];
      container.append(code);
    } else {
      let safeUrl = false;
      try {
        const parsed = new URL(match[4]);
        safeUrl = parsed.protocol === "https:" && !parsed.username && !parsed.password;
      } catch {
        safeUrl = false;
      }
      if (safeUrl) {
        const link = document.createElement("a");
        link.href = match[4];
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = match[3];
        container.append(link);
      } else {
        container.append(document.createTextNode(match[0]));
      }
    }
    cursor = index + match[0].length;
  }
  if (cursor < value.length) container.append(document.createTextNode(value.slice(cursor)));
}

function renderMessageText(container, value) {
  let activeList = null;
  for (const line of String(value).split(/\r?\n/)) {
    const bullet = line.match(/^\s*[-*]\s+(.+)$/);
    const numbered = line.match(/^\s*\d+[.)]\s+(.+)$/);
    if (bullet || numbered) {
      const listType = bullet ? "ul" : "ol";
      if (!activeList || activeList.tagName.toLowerCase() !== listType) {
        activeList = document.createElement(listType);
        container.append(activeList);
      }
      const item = document.createElement("li");
      appendInlineFormatting(item, (bullet || numbered)[1]);
      activeList.append(item);
      continue;
    }
    activeList = null;
    const heading = line.match(/^#{1,3}\s+(.+)$/);
    const paragraph = document.createElement(heading ? "h4" : "p");
    paragraph.className = heading ? "chat-answer-heading" : "chat-answer-paragraph";
    appendInlineFormatting(paragraph, heading ? heading[1] : line);
    container.append(paragraph);
  }
}

async function askQuestion(question) {
  const trimmed = question.trim();
  if (!trimmed) return;
  appendChatMessage("user", trimmed);
  chatHistory.push({ role: "user", content: trimmed });
  const loading = appendChatMessage("assistant", "Reviewing available evidence…");
  sendQuestion.disabled = true;
  try {
    const links = document.querySelector("#userLinks").value
      .split(/\r?\n/)
      .map((item) => item.trim())
      .filter(Boolean);
    const response = await api("/api/chat", {
      method: "POST",
      body: JSON.stringify({
        question: trimmed,
        district: selectedDistrict.value || null,
        response_style: document.querySelector("#responseStyle").value,
        links,
        history: chatHistory.slice(-6, -1),
      }),
    });
    if (response.response_type) {
      renderStructuredChatMessage(loading, response);
    } else {
      const answerContent = loading.querySelector(".chat-message-content");
      answerContent.replaceChildren();
      renderMessageText(answerContent, response.answer || "No answer was returned.");
      appendSourceSection(loading, response.sources);
    }
    chatHistory.push({ role: "assistant", content: response.answer });
    document.querySelector("#userLinks").value = "";
    await loadAssistantEvaluationMetrics({ latestAnswer: true });
  } catch (error) {
    loading.querySelector(".chat-message-content").textContent = error.message;
    loading.classList.add("chat-message-error");
    chatHistory.pop();
  } finally {
    sendQuestion.disabled = false;
    chatQuestion.focus();
  }
}

async function loadIndexStatus() {
  const data = await api("/api/index");
  const summary = document.querySelector("#indexSummary");
  const rebuild = document.querySelector("#rebuildIndexButton");
  if (data.passages) {
    summary.textContent =
      `${new Intl.NumberFormat("en-IN").format(data.passages)} passages · ${data.mode} · built ${formatIst(data.built_at)}`;
  } else {
    summary.textContent = "Not built yet. Rebuild to crawl enabled approved sources.";
  }
  rebuild.disabled = data.running;
  rebuild.textContent = data.running ? "Index build in progress…" : "Rebuild local index";
  if (data.error) setNotice(document.querySelector("#indexMessage"), data.error);
  else if (data.running) setNotice(document.querySelector("#indexMessage"), data.lines?.join(" · ") || "Crawling approved sources…");
  else if (data.report) setNotice(
    document.querySelector("#indexMessage"),
    `Last build: ${data.report.total_chunks} passages from ${data.report.total_pages} pages.`,
  );
  else setNotice(document.querySelector("#indexMessage"), "", false);
  if (data.running) window.setTimeout(loadIndexStatus, 5000);
}

async function loadDashboard() {
  try {
    const data = await api("/api/dashboard");
    renderDashboard(data);
    return data;
  } catch (error) {
    setNotice(document.querySelector("#pageError"), `Dashboard data could not be loaded: ${error.message}`);
    return null;
  }
}

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = document.querySelector("#loginButton");
  button.disabled = true;
  setNotice(loginMessage, "", false);
  try {
    const session = await api("/api/login", {
      method: "POST",
      body: JSON.stringify({
        username: document.querySelector("#username").value,
        password: document.querySelector("#password").value,
      }),
    });
    loginForm.reset();
    await enterDashboard(session);
  } catch (error) {
    setNotice(loginMessage, error.message);
  } finally {
    button.disabled = false;
  }
});

document.querySelector("#showRegistration").addEventListener("click", () => {
  document.querySelector("#signInPanel").hidden = true;
  document.querySelector("#paRegistrationPanel").hidden = true;
  document.querySelector("#publicRegistrationPanel").hidden = true;
  document.querySelector("#registrationPanel").hidden = false;
  document.querySelector("#collectorFullName").focus();
});

document.querySelector("#showSignIn").addEventListener("click", () => {
  document.querySelector("#registrationPanel").hidden = true;
  document.querySelector("#paRegistrationPanel").hidden = true;
  document.querySelector("#publicRegistrationPanel").hidden = true;
  document.querySelector("#signInPanel").hidden = false;
  document.querySelector("#username").focus();
});

document.querySelector("#showPaRegistration").addEventListener("click", () => {
  document.querySelector("#signInPanel").hidden = true;
  document.querySelector("#registrationPanel").hidden = true;
  document.querySelector("#publicRegistrationPanel").hidden = true;
  document.querySelector("#paRegistrationPanel").hidden = false;
  document.querySelector("#paFullName").focus();
});

document.querySelector("#showSignInFromPa").addEventListener("click", () => {
  document.querySelector("#paRegistrationPanel").hidden = true;
  document.querySelector("#registrationPanel").hidden = true;
  document.querySelector("#publicRegistrationPanel").hidden = true;
  document.querySelector("#signInPanel").hidden = false;
  document.querySelector("#username").focus();
});

document.querySelector("#showPublicRegistration").addEventListener("click", () => {
  document.querySelector("#signInPanel").hidden = true;
  document.querySelector("#registrationPanel").hidden = true;
  document.querySelector("#paRegistrationPanel").hidden = true;
  document.querySelector("#publicRegistrationPanel").hidden = false;
  document.querySelector("#publicFullName").focus();
});

document.querySelector("#showSignInFromPublic").addEventListener("click", () => {
  document.querySelector("#publicRegistrationPanel").hidden = true;
  document.querySelector("#registrationPanel").hidden = true;
  document.querySelector("#paRegistrationPanel").hidden = true;
  document.querySelector("#signInPanel").hidden = false;
  document.querySelector("#username").focus();
});

registrationForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!collectorRegistrationAvailable) return;
  const button = document.querySelector("#registerButton");
  button.disabled = true;
  setNotice(document.querySelector("#registrationMessage"), "", false);
  try {
    const session = await api("/api/register", {
      method: "POST",
      body: JSON.stringify({
        full_name: document.querySelector("#collectorFullName").value,
        email: document.querySelector("#collectorEmail").value,
        phone: document.querySelector("#collectorPhone").value,
        city: document.querySelector("#collectorCity").value,
        password: document.querySelector("#collectorPassword").value,
        password_confirmation: document.querySelector("#collectorPasswordConfirmation").value,
      }),
    });
    registrationForm.reset();
    await enterDashboard(session);
  } catch (error) {
    setNotice(document.querySelector("#registrationMessage"), error.message);
  } finally {
    button.disabled = !collectorRegistrationAvailable;
  }
});

publicRegistrationForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!publicRegistrationAvailable) return;
  const button = document.querySelector("#publicRegisterButton");
  button.disabled = true;
  setNotice(document.querySelector("#publicRegistrationMessage"), "", false);
  try {
    const session = await api("/api/register-public", {
      method: "POST",
      body: JSON.stringify({
        full_name: document.querySelector("#publicFullName").value,
        age: Number(document.querySelector("#publicAge").value),
        email: document.querySelector("#publicEmail").value,
        phone: document.querySelector("#publicPhone").value,
        district: document.querySelector("#publicDistrict").value,
        area: document.querySelector("#publicArea").value,
        password: document.querySelector("#publicPassword").value,
        password_confirmation: document.querySelector("#publicPasswordConfirmation").value,
      }),
    });
    publicRegistrationForm.reset();
    await enterDashboard(session);
  } catch (error) {
    setNotice(document.querySelector("#publicRegistrationMessage"), error.message);
  } finally {
    button.disabled = !publicRegistrationAvailable;
  }
});

paRegistrationForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!paRegistrationAvailable) return;
  const button = document.querySelector("#paRegisterButton");
  button.disabled = true;
  setNotice(document.querySelector("#paRegistrationMessage"), "", false);
  try {
    const result = await api("/api/register-pa", {
      method: "POST",
      body: JSON.stringify({
        full_name: document.querySelector("#paFullName").value,
        email: document.querySelector("#paEmail").value,
        phone: document.querySelector("#paPhone").value,
        city: document.querySelector("#paCity").value,
        password: document.querySelector("#paPassword").value,
        password_confirmation: document.querySelector("#paPasswordConfirmation").value,
      }),
    });
    paRegistrationForm.reset();
    setNotice(document.querySelector("#paRegistrationMessage"), result.message);
  } catch (error) {
    setNotice(document.querySelector("#paRegistrationMessage"), error.message);
  } finally {
    button.disabled = !paRegistrationAvailable;
  }
});

async function enterDashboard(session) {
  showDashboard();
  configureSiteNavigation(session);
  document.querySelector("#collectorWorkspace").hidden = true;
  document.querySelector("#collectorAssistantPage").hidden = true;
  document.querySelector("#collectorMinutesPage").hidden = true;
  document.querySelector("#collectorPublicIssuesPage").hidden = true;
  document.querySelector("#paWorkspace").hidden = true;
  renderMapCategoryLegend();
  setNotice(document.querySelector("#pageError"), "", false);
  if (currentRole === "public") {
    document.querySelector("#publicWorkspace").hidden = false;
    await loadPublicUserIssues();
  } else {
    await showSite(currentRole === "pa" ? "pa" : "collector");
  }
}

logoutButton.addEventListener("click", async () => {
  try {
    await api("/api/logout", { method: "POST", body: "{}" });
  } finally {
    showLogin();
  }
});

document.querySelector("#collectorSiteButton").addEventListener("click", () => showSite("collector"));
document.querySelector("#paSiteButton").addEventListener("click", () => showSite("pa"));
document.querySelector("#makkalMitraLauncher").addEventListener("click", () => {
  const isOpening = document.querySelector("#makkalMitraPanel").hidden;
  setMakkalMitraOpen(isOpening, !isOpening);
});
document.querySelector("#makkalMitraClose").addEventListener("click", () => {
  setMakkalMitraOpen(false, true);
});
document.querySelector("#makkalMitraForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  await submitMakkalMitraQuestion(
    document.querySelector("#makkalMitraQuestion").value,
  );
});
document.querySelector("#makkalMitraVoice").addEventListener("click", (event) => {
  void recordMakkalMitraVoiceCommand(event.currentTarget);
});
document.querySelector("#workspaceMenuButton").addEventListener("click", () => {
  const isOpening = document.querySelector("#siteSidebar").hidden;
  setWorkspaceSidebarOpen(isOpening, !isOpening);
});
document.querySelector("#closeWorkspaceMenu").addEventListener("click", () => {
  setWorkspaceSidebarOpen(false, true);
});
document.querySelector("#sidebarBackdrop").addEventListener("click", () => {
  setWorkspaceSidebarOpen(false, true);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !document.querySelector("#siteSidebar").hidden) {
    setWorkspaceSidebarOpen(false, true);
  }
  if (event.key === "Escape" && !document.querySelector("#makkalMitraPanel").hidden) {
    setMakkalMitraOpen(false, true);
  }
});
document.querySelector("#refreshPaRequests").addEventListener("click", loadPaRequests);
document.querySelector("#refreshPublicIssues").addEventListener("click", loadPublicUserIssues);
document.querySelector("#refreshCollectorPublicIssues").addEventListener("click", loadCollectorPublicIssues);
document.querySelector("#openCollectorPublicIssues").addEventListener("click", async () => {
  showCollectorWorkspacePage(
    "collectorPublicIssuesPage",
    "#collectorPublicIssuesPageHeading",
  );
  await loadCollectorPublicIssues();
});

document.querySelector("#openCollectorAssistant").addEventListener("click", () => {
  showCollectorWorkspacePage(
    "collectorAssistantPage",
    "#collectorAssistantPageHeading",
  );
});
document.querySelector("#openCollectorAssistantFromNav").addEventListener("click", () => {
  showCollectorWorkspacePage(
    "collectorAssistantPage",
    "#collectorAssistantPageHeading",
  );
});

document.querySelector("#publicIssueForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (publicIssueVoiceBusy) {
    setNotice(
      document.querySelector("#publicIssueVoiceMessage"),
      "Wait for the voice recording or transcription to finish before submitting.",
    );
    return;
  }
  setPublicIssueVoiceBusy(true);
  setNotice(document.querySelector("#publicIssueError"), "", false);
  setNotice(document.querySelector("#publicIssueMessage"), "", false);
  setNotice(document.querySelector("#publicIssueFormMessage"), "", false);
  try {
    const response = await api("/api/public-issues", {
      method: "POST",
      body: JSON.stringify({
        area_name: document.querySelector("#publicIssueArea").value,
        description: document.querySelector("#publicIssueDescription").value,
      }),
    });
    if (
      !response.issue
      || typeof response.issue.category_label !== "string"
      || typeof response.issue.district !== "string"
      || typeof response.issue.department !== "string"
      || typeof response.issue.english_description !== "string"
    ) {
      await loadPublicUserIssues();
      throw new Error("The report response was incomplete. Check Your Reports before submitting again.");
    }
    const submittedDescription = document.querySelector("#publicIssueDescription").value.trim();
    const successMessage =
      `Your report was saved for ${response.issue.district}. `
      + `AI department suggestion: ${response.issue.department}.`;
    const translatedDescription = response.issue.english_description.trim();
    const translationNote = translatedDescription !== submittedDescription
      ? ` English translation: ${translatedDescription}`
      : "";
    document.querySelector("#publicIssueDescription").value = "";
    updatePublicIssueCategoryPreview();
    setNotice(
      document.querySelector("#publicIssueMessage"),
      `${successMessage}${translationNote} Reports for the same open issue, area, and department are grouped together.`,
    );
    await loadPublicUserIssues();
  } catch (error) {
    setNotice(document.querySelector("#publicIssueError"), error.message);
  } finally {
    setPublicIssueVoiceBusy(false);
  }
});

document.querySelector("#publicIssueDescription").addEventListener(
  "input",
  updatePublicIssueCategoryPreview,
);

function setPublicIssueVoiceBusy(busy) {
  publicIssueVoiceBusy = busy;
  document.querySelector("#submitPublicIssue").disabled = busy;
  document.querySelector("#publicIssueAudioUpload").disabled = busy;
  document.querySelector("#publicIssueRecordButton").disabled = busy;
}

async function requestAudioTranscription(file) {
  if (file.size > 25_000_000) {
    throw new Error("Audio must be no larger than 25 MB.");
  }
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let offset = 0; offset < bytes.length; offset += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
  }
  return api("/api/transcribe", {
    method: "POST",
    body: JSON.stringify({
      audio_base64: btoa(binary),
      filename: file.name || "recording.webm",
      content_type: file.type || "audio/webm",
    }),
  });
}

async function recordMakkalMitraVoiceCommand(button) {
  const status = document.querySelector("#makkalMitraStatus");
  if (makkalMitraRecorder?.state === "recording") {
    button.disabled = true;
    button.textContent = "Transcribing…";
    makkalMitraRecorder.stop();
    return;
  }
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    setNotice(status, "Voice recording is not supported in this browser.");
    return;
  }
  const generation = makkalMitraGeneration;
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    makkalMitraVoiceStream = stream;
    makkalMitraVoiceCancelled = false;
    makkalMitraRecordedChunks = [];
    const recorder = new MediaRecorder(stream);
    makkalMitraRecorder = recorder;
    recorder.addEventListener("dataavailable", (event) => {
      if (event.data.size) makkalMitraRecordedChunks.push(event.data);
    });
    recorder.addEventListener("stop", async () => {
      stream.getTracks().forEach((track) => track.stop());
      makkalMitraVoiceStream = null;
      if (makkalMitraVoiceCancelled || generation !== makkalMitraGeneration) {
        button.textContent = "Speak";
        button.disabled = false;
        return;
      }
      const blob = new Blob(makkalMitraRecordedChunks, {
        type: recorder.mimeType || "audio/webm",
      });
      if (!blob.size) {
        setNotice(status, "No audio was recorded. Try again.");
        button.textContent = "Speak";
        button.disabled = false;
        document.querySelector("#makkalMitraSend").disabled = false;
        return;
      }
      setNotice(status, "Transcribing English or Tamil speech…");
      try {
        const file = new File([blob], "makkal-mitra-command.webm", {
          type: blob.type,
        });
        const result = await requestAudioTranscription(file);
        if (generation !== makkalMitraGeneration) return;
        const transcript = String(result.transcript || "").trim();
        if (!transcript) throw new Error("No speech was recognised. Try again.");
        await submitMakkalMitraQuestion(transcript);
      } catch (error) {
        if (generation === makkalMitraGeneration) {
          setNotice(status, `Voice request failed: ${error.message}`);
        }
      } finally {
        if (generation === makkalMitraGeneration) {
          button.textContent = "Speak";
          button.disabled = false;
          document.querySelector("#makkalMitraSend").disabled = false;
        }
      }
    }, { once: true });
    recorder.start();
    document.querySelector("#makkalMitraSend").disabled = true;
    button.textContent = "Stop and send";
    setNotice(status, "Listening… select Stop and send when finished.");
  } catch (error) {
    stream?.getTracks().forEach((track) => track.stop());
    makkalMitraVoiceStream = null;
    setNotice(status, `Microphone unavailable: ${error.message}`);
    button.textContent = "Speak";
    button.disabled = false;
  }
}

async function transcribePublicIssueFile(file) {
  const message = document.querySelector("#publicIssueVoiceMessage");
  if (!file) return;
  setPublicIssueVoiceBusy(true);
  setNotice(message, "Transcribing audio…");
  try {
    const result = await requestAudioTranscription(file);
    const transcript = String(result.transcript || "").trim();
    if (!transcript) {
      throw new Error("No speech was recognised. Try a clearer or longer recording.");
    }
    const description = document.querySelector("#publicIssueDescription");
    const currentText = description.value.trim();
    const combinedText = [currentText, transcript].filter(Boolean).join("\n");
    if (combinedText.length > 5000) {
      setNotice(
        message,
        "Transcript exceeds the 5,000-character description limit. Shorten it before adding it.",
      );
      return;
    }
    description.value = combinedText;
    updatePublicIssueCategoryPreview();
    setNotice(message, "Transcript added. Review and edit the description before submitting.");
  } catch (error) {
    setNotice(message, `Transcription failed: ${error.message}`);
  } finally {
    setPublicIssueVoiceBusy(false);
  }
}

document.querySelector("#publicIssueAudioUpload").addEventListener("change", (event) => {
  const [file] = event.currentTarget.files || [];
  if (file) transcribePublicIssueFile(file);
  event.currentTarget.value = "";
});

document.querySelector("#publicIssueRecordButton").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const message = document.querySelector("#publicIssueVoiceMessage");
  if (publicIssueMediaRecorder?.state === "recording") {
    button.disabled = true;
    button.textContent = "Transcribing…";
    button.classList.remove("is-recording");
    publicIssueMediaRecorder.stop();
    return;
  }
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    setNotice(message, "Microphone recording is not supported in this browser. Upload an audio file instead.");
    return;
  }
  setPublicIssueVoiceBusy(true);
  button.disabled = true;
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    publicIssueRecordedChunks = [];
    const recorder = new MediaRecorder(stream);
    publicIssueMediaRecorder = recorder;
    recorder.addEventListener("dataavailable", (recordingEvent) => {
      if (recordingEvent.data.size) publicIssueRecordedChunks.push(recordingEvent.data);
    });
    recorder.addEventListener("stop", async () => {
      stream.getTracks().forEach((track) => track.stop());
      const blob = new Blob(publicIssueRecordedChunks, {
        type: recorder.mimeType || "audio/webm",
      });
      if (!blob.size) {
        setNotice(message, "The recording was empty. Try recording again.");
        setPublicIssueVoiceBusy(false);
      } else {
        await transcribePublicIssueFile(
          new File([blob], "public-issue-recording.webm", { type: blob.type }),
        );
      }
      button.disabled = false;
      button.textContent = "Record voice";
    }, { once: true });
    recorder.start();
    button.disabled = false;
    button.textContent = "Stop and transcribe";
    button.classList.add("is-recording");
    setNotice(message, "Recording… select “Stop and transcribe” when finished.");
  } catch (error) {
    stream?.getTracks().forEach((track) => track.stop());
    setPublicIssueVoiceBusy(false);
    button.disabled = false;
    setNotice(message, `Microphone unavailable: ${error.message}`);
  }
});

document.querySelector("#openMeetingMinutes").addEventListener("click", () => {
  showCollectorWorkspacePage("collectorMinutesPage", "#collectorMinutesHeading");
  document.querySelector("#meetingQueryDate").focus();
});

document.querySelector("#backToCollector").addEventListener("click", () => showSite("collector"));
document.querySelector("#backFromCollectorPublicIssues").addEventListener("click", () => showSite("collector"));
document.querySelector("#backFromCollectorAssistant").addEventListener("click", () => showSite("collector"));

document.querySelector("#openMeetingUpload").addEventListener("click", () => {
  document.querySelector("#paHome").hidden = true;
  document.querySelector("#paMeetingUploadPage").hidden = false;
  document.querySelector("#meetingUploadDate").focus();
});

document.querySelector("#backToPaWorkspace").addEventListener("click", () => {
  document.querySelector("#paMeetingUploadPage").hidden = true;
  document.querySelector("#paHome").hidden = false;
});

document.querySelector("#meetingUploadForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const submitButton = document.querySelector("#uploadMeetingMinutes");
  setNotice(document.querySelector("#meetingUploadError"), "", false);
  setNotice(document.querySelector("#meetingUploadSuccess"), "", false);
  submitButton.disabled = true;
  try {
    const result = await api("/api/meeting-minutes/upload", {
      method: "POST",
      body: JSON.stringify({
        meeting_date: document.querySelector("#meetingUploadDate").value,
        department: document.querySelector("#meetingDepartment").value,
        information: document.querySelector("#meetingInformation").value,
      }),
    });
    document.querySelector("#meetingUploadForm").reset();
    setNotice(
      document.querySelector("#meetingUploadSuccess"),
      `Uploaded ${result.department} meeting information for ${formatTaskDate(result.meeting_date)}. The Collector can now search these notes.`,
    );
  } catch (error) {
    setNotice(document.querySelector("#meetingUploadError"), error.message);
  } finally {
    submitButton.disabled = false;
  }
});

function appendMeetingChatMessage(role, text, references = []) {
  const messages = document.querySelector("#meetingChatMessages");
  messages.querySelector(".empty-state")?.remove();
  const message = document.createElement("article");
  message.className = `chat-message chat-message-${role}`;
  const label = document.createElement("p");
  label.className = "chat-message-label";
  label.textContent = role === "assistant" ? "Meeting minutes assistant" : "Collector";
  const content = document.createElement("div");
  content.className = "chat-message-content";
  content.textContent = text;
  message.append(label, content);
  if (references.length) {
    const referenceNote = document.createElement("p");
    referenceNote.className = "meeting-reference-note";
    referenceNote.textContent = `Retrieved from: ${references.map(
      (reference) => `${reference.department} · ${formatTaskDate(reference.meeting_date)}`,
    ).join("; ")}`;
    message.append(referenceNote);
  }
  messages.append(message);
  messages.scrollTop = messages.scrollHeight;
  return message;
}

document.querySelector("#meetingChatForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const meetingDate = document.querySelector("#meetingQueryDate").value;
  const question = document.querySelector("#meetingQuestion").value.trim();
  if (!meetingDate || !question) return;
  setNotice(document.querySelector("#meetingChatError"), "", false);
  document.querySelector("#meetingChatStatus").textContent = "Searching uploaded meeting notes…";
  appendMeetingChatMessage("user", `${formatTaskDate(meetingDate)}\n${question}`);
  const responseMessage = appendMeetingChatMessage("assistant", "Reviewing the meeting notes…");
  const submitButton = document.querySelector("#askMeetingQuestion");
  submitButton.disabled = true;
  try {
    const result = await api("/api/meeting-minutes/chat", {
      method: "POST",
      body: JSON.stringify({ meeting_date: meetingDate, question }),
    });
    responseMessage.querySelector(".chat-message-content").textContent = result.answer;
    if (result.references?.length) {
      const referenceNote = document.createElement("p");
      referenceNote.className = "meeting-reference-note";
      referenceNote.textContent = `Retrieved from: ${result.references.map(
        (reference) => `${reference.department} · ${formatTaskDate(reference.meeting_date)}`,
      ).join("; ")}`;
      responseMessage.append(referenceNote);
    }
    document.querySelector("#meetingQuestion").value = "";
  } catch (error) {
    responseMessage.classList.add("chat-message-error");
    responseMessage.querySelector(".chat-message-content").textContent = error.message;
    setNotice(document.querySelector("#meetingChatError"), error.message);
  } finally {
    document.querySelector("#meetingChatStatus").textContent = "";
    submitButton.disabled = false;
    document.querySelector("#meetingQuestion").focus();
  }
});

document.querySelector("#taskForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const task = {
    task_date: document.querySelector("#taskDate").value,
    task_text: document.querySelector("#taskText").value,
  };
  const submitButton = document.querySelector("#saveTaskButton");
  submitButton.disabled = true;
  document.querySelector("#taskFormMessage").textContent = "";
  try {
    if (editingTaskId) {
      await api(`/api/tasks/${editingTaskId}`, {
        method: "PATCH",
        body: JSON.stringify(task),
      });
    } else {
      await api("/api/tasks", {
        method: "POST",
        body: JSON.stringify(task),
      });
    }
    cancelTaskEdit();
    await loadTasks();
  } catch (error) {
    document.querySelector("#taskFormMessage").textContent = error.message;
  } finally {
    submitButton.disabled = false;
  }
});

document.querySelector("#cancelTaskEdit").addEventListener("click", cancelTaskEdit);

districtPicker.addEventListener("change", () => selectDistrict(districtPicker.value));
document.querySelector("#clearDistrictContext").addEventListener("click", () => selectDistrict(""));
document.querySelector("#askAboutDistrict").addEventListener("click", () => {
  showCollectorWorkspacePage(
    "collectorAssistantPage",
    "#collectorAssistantPageHeading",
  );
  chatQuestion.focus();
});

chatForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = chatQuestion.value;
  if (!question.trim()) return;
  chatQuestion.value = "";
  await askQuestion(question);
});

document.querySelector("#toggleLinks").addEventListener("click", (event) => {
  const panel = document.querySelector("#linksPanel");
  panel.hidden = !panel.hidden;
  event.currentTarget.setAttribute("aria-expanded", String(!panel.hidden));
  if (!panel.hidden) document.querySelector("#userLinks").focus();
});

document.querySelector("#refreshButton").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const label = button.querySelector(".refresh-button-label");
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  label.textContent = "Refreshing incident data…";
  setNotice(document.querySelector("#refreshMessage"), "Searching Google News RSS in English and Tamil for the past 7 days…");
  try {
    const result = await api("/api/incidents/refresh", { method: "POST", body: "{}" });
    applyIncidentMapData(result);
    if (result.refresh?.geocodingWarnings?.length) {
      setNotice(
        document.querySelector("#pageError"),
        `Some incident locations could not be geocoded: ${result.refresh.geocodingWarnings.join(" · ")}`,
      );
    } else {
      setNotice(document.querySelector("#pageError"), "", false);
    }
    const summary = `Refresh complete. ${displayNumber(result.refresh?.uniqueIncidents || 0)} unique incident(s) across ${displayNumber(result.refresh?.feedsQueried || 0)} English and Tamil feeds.`;
    setNotice(document.querySelector("#refreshMessage"), summary);
  } catch (error) {
    setNotice(document.querySelector("#refreshMessage"), `Refresh failed: ${error.message}`);
  } finally {
    button.disabled = false;
    button.setAttribute("aria-busy", "false");
    label.textContent = "Refresh incident data";
  }
});

document.querySelector("#rebuildIndexButton").addEventListener("click", async () => {
  try {
    const result = await api("/api/index/rebuild", { method: "POST", body: "{}" });
    setNotice(document.querySelector("#indexMessage"), result.message);
    await loadIndexStatus();
  } catch (error) {
    setNotice(document.querySelector("#indexMessage"), error.message);
  }
});

async function transcribeFile(file) {
  const message = document.querySelector("#voiceMessage");
  if (!file) return;
  setNotice(message, "Transcribing audio…");
  try {
    const result = await requestAudioTranscription(file);
    setNotice(message, `Recognised: ${result.transcript}`);
    chatQuestion.value = result.transcript;
    await askQuestion(result.transcript);
    chatQuestion.value = "";
  } catch (error) {
    setNotice(message, `Transcription failed: ${error.message}`);
  }
}

document.querySelector("#audioUpload").addEventListener("change", (event) => {
  const [file] = event.currentTarget.files || [];
  if (file) transcribeFile(file);
  event.currentTarget.value = "";
});

document.querySelector("#recordButton").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const message = document.querySelector("#voiceMessage");
  if (mediaRecorder?.state === "recording") {
    mediaRecorder.stop();
    button.textContent = "Start recording";
    button.classList.remove("is-recording");
    return;
  }
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    setNotice(message, "Microphone recording is not supported in this browser. Upload an audio file instead.");
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    recordedChunks = [];
    mediaRecorder = new MediaRecorder(stream);
    mediaRecorder.addEventListener("dataavailable", (recordingEvent) => {
      if (recordingEvent.data.size) recordedChunks.push(recordingEvent.data);
    });
    mediaRecorder.addEventListener("stop", async () => {
      stream.getTracks().forEach((track) => track.stop());
      const blob = new Blob(recordedChunks, { type: mediaRecorder.mimeType || "audio/webm" });
      await transcribeFile(new File([blob], "voice-question.webm", { type: blob.type }));
    }, { once: true });
    mediaRecorder.start();
    button.textContent = "Stop and transcribe";
    button.classList.add("is-recording");
    setNotice(message, "Recording… select “Stop and transcribe” when finished.");
  } catch (error) {
    setNotice(message, `Microphone unavailable: ${error.message}`);
  }
});

async function initialise() {
  try {
    const session = await api("/api/session");
    configureRegistration(session);
    loginSetupNote.hidden = session.login_configured;
    if (session.authenticated) await enterDashboard(session);
    else showLogin();
  } catch (error) {
    setNotice(loginMessage, `Website service is unavailable: ${error.message}`);
    showLogin();
  }
}

initialise();
