const byId = id => document.getElementById(id);
const date = new Intl.DateTimeFormat("ru", { dateStyle: "short", timeStyle: "medium" });
const labels = {
  queued: "В очереди", running: "В работе", completed: "Завершено", failed: "Ошибка",
};
let token = "";
let timer;
let controller;

function status(id, message, state = "") {
  const element = byId(id);
  element.textContent = message;
  element.dataset.state = state;
}

function table(id, rows, empty, columns) {
  const body = byId(id);
  body.replaceChildren();
  if (!rows.length) {
    const cell = body.insertRow().insertCell();
    cell.colSpan = columns;
    cell.textContent = empty;
    return;
  }
  for (const values of rows) {
    const row = body.insertRow();
    for (const value of values) row.insertCell().textContent = value;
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
    job.id, job.kind, labels[job.status] ?? job.status, job.worker_id ?? "—", job.attempt,
  ]), "Очередь пока пуста", 5);
}

async function refresh() {
  clearTimeout(timer);
  controller?.abort();
  const request = new AbortController();
  controller = request;
  const timeout = setTimeout(() => request.abort(), 6000);
  try {
    const health = await fetch("/health", { cache: "no-store", signal: request.signal });
    if (!health.ok || !(await health.json()).ok) throw new Error("health");
    if (controller !== request) return;
    status("api", "Доступен", "good");
    status("connection", "API на связи", "good");
    byId("updated").textContent = "Проверено в " + new Date().toLocaleTimeString("ru-RU");
    if (!token) return;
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
      if (controller === request) render(data);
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
    byId("notice").textContent = "Последняя проверка завершилась ошибкой. Повторяем подключение.";
  } finally {
    clearTimeout(timeout);
    if (controller === request) timer = setTimeout(refresh, 3000);
  }
}

function disconnect(message = "") {
  token = "";
  byId("details").hidden = true;
  byId("login").hidden = false;
  byId("logout").hidden = true;
  byId("notice").textContent = message;
  status("db", "Требуется токен");
}

byId("login").addEventListener("submit", event => {
  event.preventDefault();
  const input = byId("token");
  token = input.value.trim();
  if (!token) return;
  input.value = "";
  byId("login").hidden = true;
  byId("logout").hidden = false;
  byId("notice").textContent = "";
  status("db", "Проверка…");
  refresh();
});
byId("logout").addEventListener("click", () => {
  disconnect();
  refresh();
});
refresh();
