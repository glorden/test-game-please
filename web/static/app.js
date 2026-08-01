const GOODS = ["raw", "fuel", "metal", "food"];
const GOOD_LABELS = {raw: "Сырьё", fuel: "Топливо", metal: "Металл", food: "Еда"};
const GOOD_COLORS = {raw: "#9a9a9a", fuel: "#e0a030", metal: "#5a9fd4", food: "#6abf69"};
const CRISIS_TEXT = {healthy: "Всё стабильно", strained: "Напряжённо", crisis: "Кризис!"};

const GOOD_TOOLTIPS = {
  raw: "Сырьё добывают шахты. Нужно заводам (для топлива) и металлургии (для металла).",
  fuel: "Топливо делают заводы из сырья. Нужно металлургии, ферме, содержанию любого предприятия (1/такт каждому) и перевозкам грузов.",
  metal: "Металл делает металлургия из сырья и топлива. Столица государства тратит 40/такт на свои нужды.",
  food: "Еду делают фермы из топлива. Съедается населением вашего узла (0.02 на жителя за такт).",
};

const ENTERPRISE_LABELS = {mine: "Шахта", refinery: "Завод", metallurgy: "Металлургия", farm: "Ферма"};
const ENTERPRISE_TOOLTIPS = {
  mine: "Добывает сырьё без входных ресурсов. Мощность = сырья за такт при полной загрузке.",
  refinery: "Перерабатывает сырьё в топливо (1.2 сырья на 1 топливо). Мощность = топлива за такт при достатке сырья.",
  metallurgy: "Делает металл из сырья и топлива (1.2 сырья + 0.4 топлива на 1 металл). Мощность = металла за такт при достатке обоих входов.",
  farm: "Делает еду из топлива (0.25 топлива на 1 еду). Мощность = еды за такт при достатке топлива.",
};

let lastRenderedTick = -1;
let lastGaugesSig = null;
let lastEnterprisesSig = null;
let lastLeversSig = null;
let lastNeighborsSig = null;

function post(url, body) {
  return fetch(url, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body || {}),
  }).then((r) => r.json());
}

function refresh() {
  fetch("/api/state").then((r) => r.json()).then(render);
}

function render(data) {
  document.getElementById("node-name").textContent = `${data.player_node.id} (${data.player_node.name})`;
  document.getElementById("tick").textContent = data.tick;
  document.getElementById("score").textContent = data.score;
  document.getElementById("streak").textContent = data.streak;
  document.getElementById("best-streak").textContent = data.best_streak;
  document.getElementById("health").textContent = data.health;

  const banner = document.getElementById("crisis-banner");
  banner.className = "crisis-banner crisis-" + data.crisis_level;
  banner.textContent = CRISIS_TEXT[data.crisis_level];

  document.getElementById("btn-pause").textContent = data.paused ? "▶ Продолжить" : "⏸ Пауза";
  for (const s of [1, 2, 4]) {
    document.getElementById(`btn-speed-${s}`).classList.toggle("active", data.speed === s && !data.paused);
  }

  renderGauges(data.player_node);
  renderEnterprises(data.player_node);
  renderLevers(data.player_node);
  renderNeighbors(data.neighbors, data.player_node.storage_cap);

  if (data.tick !== lastRenderedTick) {
    renderToasts(data.recent_dispatches);
    lastRenderedTick = data.tick;
  }
}

function renderGauges(node) {
  const sig = JSON.stringify([node.storage, node.storage_cap, node.shortages, node.surpluses]);
  if (sig === lastGaugesSig) return;
  lastGaugesSig = sig;

  const el = document.getElementById("storage-gauges");
  el.innerHTML = "";
  for (const good of GOODS) {
    const qty = node.storage[good];
    const pct = Math.max(0, Math.min(100, (qty / node.storage_cap) * 100));
    const isShort = node.shortages.includes(good);
    const isSurplus = node.surpluses.includes(good);
    const wrap = document.createElement("div");
    wrap.innerHTML = `
      <div class="gauge-label" data-tip="${GOOD_TOOLTIPS[good]}">${GOOD_LABELS[good]} ${isShort ? "⚠" : ""}${isSurplus ? "▲" : ""}</div>
      <div class="gauge-track"><div class="gauge-fill" style="width:${pct}%;background:${GOOD_COLORS[good]}"></div></div>
      <div class="gauge-value" data-tip="Текущий запас / вместимость склада узла (storage_cap).">${qty.toFixed(1)} / ${node.storage_cap.toFixed(0)}</div>
    `;
    el.appendChild(wrap);
  }
}

function renderEnterprises(node) {
  const sig = JSON.stringify([node.enterprises, node.policy.enterprise_priority]);
  if (sig === lastEnterprisesSig) return;
  lastEnterprisesSig = sig;

  const el = document.getElementById("enterprise-list");
  el.innerHTML = "";
  const byId = Object.fromEntries(node.enterprises.map((e) => [e.id, e]));
  const order = (node.policy.enterprise_priority || node.enterprises.map((e) => e.id)).filter((id) => id in byId);

  if (order.length === 0) {
    el.innerHTML = "<div class='muted'>на этом узле нет предприятий</div>";
    return;
  }

  order.forEach((eid, i) => {
    const ent = byId[eid];
    const row = document.createElement("div");
    row.className = "enterprise-row";
    row.setAttribute("data-tip", ENTERPRISE_TOOLTIPS[ent.kind] || "");
    row.innerHTML = `
      <span>${i + 1}. ${ENTERPRISE_LABELS[ent.kind] || ent.kind} (мощность ${ent.capacity})</span>
      <button data-dir="up" ${i === 0 ? "disabled" : ""}>&uarr;</button>
      <button data-dir="down" ${i === order.length - 1 ? "disabled" : ""}>&darr;</button>
    `;
    const [upBtn, downBtn] = row.querySelectorAll("button");
    upBtn.onclick = () => movePriority(order.slice(), eid, "up");
    downBtn.onclick = () => movePriority(order.slice(), eid, "down");
    el.appendChild(row);
  });
}

function movePriority(order, id, dir) {
  const idx = order.indexOf(id);
  const swapWith = dir === "up" ? idx - 1 : idx + 1;
  if (swapWith < 0 || swapWith >= order.length) return;
  [order[idx], order[swapWith]] = [order[swapWith], order[idx]];
  post("/api/policy/priority", {ordered_ids: order}).then(refresh);
}

function renderLevers(node) {
  const sig = JSON.stringify([node.policy.hoard, node.policy.rush, node.shortages, node.surpluses]);
  if (sig === lastLeversSig) return;
  lastLeversSig = sig;

  const hoardEl = document.getElementById("hoard-buttons");
  hoardEl.innerHTML =
    "<div class='lever-label' data-tip=\"Товар не будет автоматически вывозиться соседям, даже если у вас избыток. " +
    "Имеет эффект только пока товар реально в избытке (выше 35% склада).\">Придержать (не вывозить автоматически):</div>";
  for (const good of GOODS) {
    const active = node.policy.hoard.includes(good);
    const noEffect = !node.surpluses.includes(good);
    const btn = document.createElement("button");
    btn.className = "lever-btn" + (active ? " active" : "");
    btn.textContent = GOOD_LABELS[good] + (noEffect && !active ? " (сейчас без эффекта)" : "");
    btn.setAttribute("data-tip", GOOD_TOOLTIPS[good]);
    btn.onclick = () => post("/api/policy/hoard", {good, hoard: !active}).then(refresh);
    hoardEl.appendChild(btn);
  }

  const rushEl = document.getElementById("rush-buttons");
  rushEl.innerHTML =
    "<div class='lever-label' data-tip=\"Ваш дефицит этого товара будет обслужен логистикой в первую очередь на следующем такте, " +
    "не по общей очереди «больше дефицит — раньше».\">Срочный запрос (обслужить в первую очередь):</div>";
  if (node.shortages.length === 0) {
    rushEl.innerHTML += "<span class='muted'>сейчас нет дефицита</span>";
  }
  for (const good of node.shortages) {
    const active = node.policy.rush.includes(good);
    const btn = document.createElement("button");
    btn.className = "lever-btn" + (active ? " active" : "");
    btn.textContent = GOOD_LABELS[good];
    btn.setAttribute("data-tip", GOOD_TOOLTIPS[good]);
    btn.onclick = () => post("/api/policy/rush", {good, rush: !active}).then(refresh);
    rushEl.appendChild(btn);
  }
}

function renderNeighbors(neighbors, cap) {
  const sig = JSON.stringify([neighbors, cap]);
  if (sig === lastNeighborsSig) return;
  lastNeighborsSig = sig;

  const el = document.getElementById("neighbor-list");
  el.innerHTML = "";
  for (const n of neighbors) {
    const bars = GOODS.map((g) => {
      const pct = Math.max(0, Math.min(100, (n.storage[g] / cap) * 100));
      return `<div class="mini-bar"><div style="width:${pct}%;background:${GOOD_COLORS[g]}"></div></div>`;
    }).join("");
    const shortTag = n.shortages.length
      ? `<span class="tag tag-short">деф: ${n.shortages.map((g) => GOOD_LABELS[g]).join(", ")}</span>`
      : "";
    const surplusTag = n.surpluses.length
      ? `<span class="tag tag-surplus">изб: ${n.surpluses.map((g) => GOOD_LABELS[g]).join(", ")}</span>`
      : "";
    const card = document.createElement("div");
    card.className = "neighbor-card";
    card.innerHTML = `
      <div class="neighbor-name" data-tip="Этот узел живёт сам по себе — вы им не управляете.${n.cross_border ? " 🌐 значит он в другом государстве." : ""}">${n.name} ${n.cross_border ? "🌐" : ""}</div>
      <div class="neighbor-meta" data-tip="Столько тактов идёт груз между вами и этим узлом.">до нас: ${n.transit_time} такт(ов)</div>
      <div data-tip="Его запасы сырья/топлива/металла/еды — тот же порядок и цвета, что у вас на складе.">${bars}</div>
      ${shortTag}${surplusTag}
    `;
    el.appendChild(card);
  }
}

function renderToasts(dispatches) {
  const el = document.getElementById("toast-feed");
  for (const d of dispatches) {
    const other = d.direction === "incoming" ? d.origin : d.destination;
    const sign = d.direction === "incoming" ? "+" : "-";
    const prep = d.direction === "incoming" ? "от" : "к";
    const toast = document.createElement("div");
    toast.className = "toast " + (d.direction === "incoming" ? "toast-in" : "toast-out");
    toast.textContent = `${sign}${d.qty.toFixed(1)} ${GOOD_LABELS[d.good]} ${prep} узла ${other}`;
    el.appendChild(toast);
    setTimeout(() => toast.remove(), 6000);
  }
}

document.getElementById("btn-pause").onclick = () => {
  fetch("/api/state")
    .then((r) => r.json())
    .then((data) => post("/api/control/pause", {paused: !data.paused}))
    .then(refresh);
};
for (const s of [1, 2, 4]) {
  document.getElementById(`btn-speed-${s}`).onclick = () => post("/api/control/speed", {speed: s}).then(refresh);
}
document.getElementById("btn-step").onclick = () => post("/api/control/step", {}).then(refresh);

refresh();
setInterval(refresh, 500);
