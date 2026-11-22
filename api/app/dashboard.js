const byId = id => document.getElementById(id);
const date = new Intl.DateTimeFormat("ru", { dateStyle: "short", timeStyle: "medium" });
const labels = {
  queued: "В очереди", running: "В работе", completed: "Завершено", failed: "Ошибка",
};
const tokenKey = "rebootcore.dashboard.token";
let token = "";
try {
  token = sessionStorage.getItem(tokenKey) ?? "";
} catch {
  // Restricted browser contexts can still sign in for the current page.
}
let timer;
let controller;
let previousCpu;
let jobRequest;
let selectedJob;
const decimal = new Intl.NumberFormat("ru", { maximumFractionDigits: 1 });

function status(id, message, state = "") {
  const element = byId(id);
  element.textContent = message;
  element.dataset.state = state;
}

function table(id, rows, empty, columns) {
  const body = byId(id);
  const focusedJob = body.contains(document.activeElement) && document.activeElement.dataset.jobId;
  body.replaceChildren();
  if (!rows.length) {
    const cell = body.insertRow().insertCell();
    cell.colSpan = columns;
    cell.textContent = empty;
    return;
  }
  for (const values of rows) {
    const row = body.insertRow();
    for (const value of values) row.insertCell().append(value);
  }
  if (focusedJob) focusJob(focusedJob);
}

function focusJob(id) {
  const buttons = byId("job-rows").querySelectorAll("button");
  const button = Array.from(buttons).find(item => item.dataset.jobId === id);
  button?.focus({ preventScroll: true });
}

function jobButton(id) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "job-link";
  button.dataset.jobId = id;
  button.textContent = id;
  button.addEventListener("click", () => openJob(id));
  return button;
}

async function openJob(id) {
  jobRequest?.abort();
  const request = new AbortController();
  jobRequest = request;
  selectedJob = id;
  const dialog = byId("job-dialog");
  const content = byId("job-detail");
  const message = byId("job-message");
  content.hidden = true;
  message.textContent = "Загружаем задание…";
  dialog.showModal();
  const timeout = setTimeout(() => request.abort(), 6000);
  try {
    const response = await fetch("/jobs/" + encodeURIComponent(id), {
      headers: { Authorization: "Bearer " + token }, cache: "no-store", signal: request.signal,
    });
    if (jobRequest !== request || !dialog.open) return;
    if (response.status === 401) {
      disconnect("API отклонил токен. Проверьте значение в .env.");
      return;
    }
    if (response.status === 404) {
      message.textContent = "Задание не найдено.";
      return;
    }
    if (!response.ok) throw new Error("job detail");
    const job = await response.json();
    if (jobRequest !== request || !dialog.open) return;
    const metadata = byId("job-metadata");
    metadata.replaceChildren();
    for (const [label, value] of [
      ["ID", job.id], ["Тип", job.kind], ["Статус", labels[job.status] ?? job.status],
      ["Создано", date.format(new Date(job.created_at))], ["Воркер", job.worker_id ?? "—"],
      ["Попытка", job.attempt],
    ]) {
      const term = document.createElement("dt");
      const description = document.createElement("dd");
      term.textContent = label;
      description.textContent = value;
      metadata.append(term, description);
    }
    byId("job-result").textContent = job.result === null
      ? "Результат пока отсутствует."
      : JSON.stringify(job.result, null, 2);
    message.textContent = "";
    content.hidden = false;
  } catch {
    if (jobRequest === request && dialog.open) message.textContent = "Не удалось загрузить задание.";
  } finally {
    clearTimeout(timeout);
  }
}

function render(data) {
  byId("version").textContent = `v${data.version} · обновление каждые 3 секунды`;
  status("db", data.database_ok ? "Доступна" : "Недоступна", data.database_ok ? "good" : "bad");
  byId("details").hidden = !data.database_ok;
  byId("notice").textContent = data.database_ok ? "" : "Данные очереди и воркеров временно недоступны.";
  if (!data.database_ok) return;
  byId("counts").replaceChildren(...Object.entries(labels).map(([key, label]) => {
    const card = document.createElement("article");
    const name = document.createElement("small");
    const value = document.createElement("strong");
    name.textContent = label;
    value.textContent = data.counts[key] ?? 0;
    card.append(name, value);
    return card;
  }));
  const observed = Date.parse(data.observed_at);
  table("worker-rows", data.workers.map(worker => [
    worker.id, observed - Date.parse(worker.last_seen) <= 20000 ? "На связи" : "Нет сигнала",
    date.format(new Date(worker.last_seen)),
  ]), "Воркеры ещё не зарегистрированы", 3);
  table("job-rows", data.jobs.map(job => [
    jobButton(job.id), job.kind, labels[job.status] ?? job.status, job.worker_id ?? "—", String(job.attempt),
  ]), "Очередь пока пуста", 5);
}

function gib(bytes) {
  return decimal.format(bytes / 1024 ** 3) + " ГиБ";
}

function resourceCard(id, percent, note) {
  const gauge = byId(id + "-gauge");
  const value = Number.isFinite(percent) ? Math.max(0, Math.min(100, percent)) : null;
  if (value === null) {
    gauge.removeAttribute("aria-valuenow");
    gauge.setAttribute("aria-hidden", "true");
  } else {
    gauge.style.setProperty("--gauge-angle", `${-135 + value * 2.7}deg`);
    gauge.setAttribute("aria-valuenow", value.toFixed(1));
    gauge.removeAttribute("aria-hidden");
  }
  byId(id + "-value").textContent = value === null ? "—" : decimal.format(value) + " %";
  byId(id + "-note").textContent = note;
}

function renderResources(data) {
  byId("resources").hidden = false;
  const cpu = data?.cpu;
  let cpuPercent = null;
  if (cpu && previousCpu) {
    const total = cpu.total - previousCpu.total;
    const busy = cpu.busy - previousCpu.busy;
    if (total > 0 && busy >= 0 && busy <= total) cpuPercent = 100 * busy / total;
  }
  previousCpu = cpu;
  resourceCard("cpu", cpuPercent, cpu ? (cpuPercent === null ? "Сбор данных…" : "За последний интервал") : "Нет данных");

  const memory = data?.memory;
  const used = memory ? memory.total - memory.available : 0;
  resourceCard("memory", memory?.total ? 100 * used / memory.total : null,
    memory ? `${gib(used)} из ${gib(memory.total)}` : "Нет данных");

  const disk = data?.filesystem;
  resourceCard("disk", disk?.total ? 100 * disk.used / disk.total : null,
    disk ? `Свободно ${gib(disk.available)} из ${gib(disk.total)}` : "Нет данных");
}

async function refreshResources(request, currentToken) {
  try {
    const response = await fetch("/dashboard/resources", {
      headers: { Authorization: "Bearer " + currentToken }, cache: "no-store", signal: request.signal,
    });
    if (response.status === 401) return;
    if (!response.ok) throw new Error("resources");
    const data = await response.json();
    if (controller === request && token === currentToken) renderResources(data);
  } catch {
    if (controller === request && token === currentToken) renderResources(null);
  }
}

async function refresh() {
  clearTimeout(timer);
  controller?.abort();
  const request = new AbortController();
  controller = request;
  const timeout = setTimeout(() => request.abort(), 6000);
  let resources;
  try {
    const health = await fetch("/health", { cache: "no-store", signal: request.signal });
    if (!health.ok || !(await health.json()).ok) throw new Error("health");
    if (controller !== request) return;
    status("api", "Доступен", "good");
    status("connection", "API на связи", "good");
    byId("updated").textContent = "Проверено в " + new Date().toLocaleTimeString("ru-RU");
    if (!token) return;
    resources = refreshResources(request, token);
    try {
      const response = await fetch("/dashboard/status", {
        headers: { Authorization: "Bearer " + token }, cache: "no-store", signal: request.signal,
      });
      if (controller !== request) return;
      if (response.status === 401) {
        disconnect("API отклонил токен. Проверьте значение в .env.");
        return;
      }
      if (!response.ok) throw new Error("status");
      const data = await response.json();
      if (controller === request) {
        saveToken();
        render(data);
      }
    } catch {
      if (controller !== request) return;
      status("db", "Нет данных", "bad");
      byId("details").hidden = true;
      byId("notice").textContent = "Не удалось обновить данные сервисов.";
    }
  } catch {
    if (controller !== request) return;
    status("api", "Недоступен", "bad");
    status("connection", "Нет связи с API", "bad");
    status("db", token ? "Нет данных" : "Требуется токен");
    byId("details").hidden = true;
    if (token) renderResources(null);
    byId("notice").textContent = "Последняя проверка завершилась ошибкой. Повторяем подключение.";
  } finally {
    await resources;
    clearTimeout(timeout);
    if (controller === request) timer = setTimeout(refresh, 3000);
  }
}

function saveToken() {
  try {
    if (token) sessionStorage.setItem(tokenKey, token);
    else sessionStorage.removeItem(tokenKey);
  } catch {
    // The in-memory token remains usable if storage is unavailable.
  }
}

function updateLogin() {
  byId("login").hidden = Boolean(token);
  byId("logout").hidden = !token;
  status("db", token ? "Проверка…" : "Требуется токен");
}

function disconnect(message = "") {
  token = "";
  saveToken();
  previousCpu = undefined;
  byId("resources").hidden = true;
  byId("details").hidden = true;
  byId("job-dialog").close();
  byId("notice").textContent = message;
  updateLogin();
}

byId("job-dialog").addEventListener("close", () => {
  jobRequest?.abort();
  jobRequest = undefined;
  if (selectedJob && token) focusJob(selectedJob);
  selectedJob = undefined;
});

byId("login").addEventListener("submit", event => {
  event.preventDefault();
  const input = byId("token");
  token = input.value.trim();
  if (!token) return;
  input.value = "";
  byId("notice").textContent = "";
  updateLogin();
  refresh();
});
byId("logout").addEventListener("click", () => {
  disconnect();
  refresh();
});
updateLogin();
refresh();
