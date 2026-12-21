// Stats page. Every value from the API goes through textContent, never
// innerHTML: labels come from receipts read by OCR, they are untrusted.
"use strict";

const STORAGE = "splitticket.statsKey";
const $ = (id) => document.getElementById(id);

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = String(text);
  return node;
}

function money(cents, currency) {
  try {
    return new Intl.NumberFormat("fr-CA", { style: "currency", currency }).format(cents / 100);
  } catch {
    return (cents / 100).toFixed(2) + " " + currency;
  }
}

const number = (value) => new Intl.NumberFormat("fr-CA").format(value);

function tiles(items) {
  const box = el("div", "tiles");
  for (const [label, value] of items) {
    const tile = el("div", "tile");
    tile.append(el("div", "label", label), el("div", "value", value));
    box.append(tile);
  }
  return box;
}

// A table whose last numeric column is drawn as a bar: the bar is the chart,
// the row is its own table view.
function barTable(title, rows, columns, measure) {
  const section = el("section");
  section.append(el("h3", null, title));
  if (rows.length === 0) {
    section.append(el("p", "empty", "Rien pour l'instant."));
    return section;
  }
  const max = Math.max(...rows.map(measure), 1);
  const table = el("table");
  const head = el("tr");
  for (const column of columns) head.append(el("th", column.num ? "num" : null, column.label));
  head.append(el("th"));
  table.append(head);
  for (const row of rows) {
    const tr = el("tr");
    for (const column of columns) tr.append(el("td", column.num ? "num" : "name", column.value(row)));
    const cell = el("td", "bar");
    const track = el("div", "track");
    const fill = el("div", "fill");
    fill.style.width = Math.max(0, (measure(row) / max) * 100) + "%";
    track.append(fill);
    cell.append(track);
    tr.append(cell);
    table.append(tr);
  }
  section.append(table);
  return section;
}

// The biggest receipts, each with a delete button: a misread total (10 000 € at
// a random merchant) skews every figure on the page.
function receiptsTable(group) {
  const section = el("section");
  section.append(el("h3", null, "Plus gros tickets"));
  if (group.biggestReceipts.length === 0) {
    section.append(el("p", "empty", "Rien pour l'instant."));
    return section;
  }
  const table = el("table");
  const head = el("tr");
  for (const [label, num] of [["Magasin"], ["Date"], ["Lignes", true], ["Total", true]]) {
    head.append(el("th", num ? "num" : null, label));
  }
  head.append(el("th"));
  table.append(head);
  for (const receipt of group.biggestReceipts) {
    const tr = el("tr");
    const merchant = receipt.merchant || "(magasin inconnu)";
    const total = money(receipt.totalCents, group.currency);
    tr.append(
      el("td", "name", merchant),
      el("td", null, receipt.date || "—"),
      el("td", "num", number(receipt.lineCount)),
      el("td", "num", total)
    );
    const button = el("button", "danger", "Supprimer");
    button.type = "button";
    button.addEventListener("click", () =>
      removeReceipt(receipt.id, merchant + " · " + (receipt.date || "sans date") + " · " + total, button)
    );
    const cell = el("td", "num");
    cell.append(button);
    tr.append(cell);
    table.append(tr);
  }
  section.append(table);
  return section;
}

async function removeReceipt(id, description, button) {
  const question =
    "Supprimer définitivement ce ticket et sa photo ?\n\n" + description +
    "\n\nUne copie de la base est faite avant. Tricount n'est pas modifié.";
  if (!window.confirm(question)) return;
  const key = sessionStorage.getItem(STORAGE);
  if (!key) return showLogin();
  button.disabled = true;
  let response;
  try {
    response = await fetch("/v1/stats/receipts/" + encodeURIComponent(id), {
      method: "DELETE",
      headers: { "X-Stats-Key": key },
      cache: "no-store",
      credentials: "omit",
      referrerPolicy: "no-referrer",
    });
  } catch {
    button.disabled = false;
    window.alert("Serveur injoignable : rien n'a été supprimé.");
    return;
  }
  if (response.status === 401) return showLogin("Clé refusée.");
  if (!response.ok && response.status !== 404) {
    button.disabled = false;
    window.alert("Erreur " + response.status + " : rien n'a été supprimé.");
    return;
  }
  load(key);
}

function renderGroup(group) {
  const c = group.currency;
  const section = el("section");
  section.append(el("h2", null, group.title));
  const period =
    group.firstPurchase && group.lastPurchase ? group.firstPurchase + " → " + group.lastPurchase : "—";
  section.append(el("p", "meta", period));
  section.append(
    tiles([
      ["Tickets", number(group.receiptCount)],
      ["Articles lus", number(group.lineCount)],
      ["Dépensé", money(group.totalCents, c)],
      ["Non attribué", money(group.unassignedCents, c)],
    ])
  );
  section.append(
    barTable(
      "Consommation par personne",
      group.people,
      [
        { label: "Personne", value: (p) => p.name },
        { label: "Articles", num: true, value: (p) => number(p.items) },
        { label: "Montant", num: true, value: (p) => money(p.cents, c) },
      ],
      (p) => p.cents
    ),
    barTable(
      "Articles les plus achetés",
      group.topItems,
      [
        { label: "Article", value: (i) => i.label },
        { label: "Quantité", num: true, value: (i) => number(i.quantity) },
        { label: "Tickets", num: true, value: (i) => number(i.receipts) },
        { label: "Montant", num: true, value: (i) => money(i.cents, c) },
      ],
      (i) => i.quantity
    ),
    receiptsTable(group),
    barTable(
      "Magasins",
      group.merchants,
      [
        { label: "Magasin", value: (m) => m.name },
        { label: "Tickets", num: true, value: (m) => number(m.receipts) },
        { label: "Montant", num: true, value: (m) => money(m.cents, c) },
      ],
      (m) => m.cents
    ),
    barTable(
      "Dépenses par mois",
      group.months,
      [
        { label: "Mois", value: (m) => m.month },
        { label: "Montant", num: true, value: (m) => money(m.cents, c) },
      ],
      (m) => m.cents
    )
  );
  return section;
}

function showLogin(message) {
  sessionStorage.removeItem(STORAGE);
  $("groups").replaceChildren();
  $("note").hidden = true;
  $("logout").hidden = true;
  $("login").hidden = false;
  $("error").textContent = message || "";
  $("key").value = "";
}

async function load(key) {
  $("error").textContent = "";
  let response;
  try {
    response = await fetch("/v1/stats", {
      headers: { "X-Stats-Key": key },
      cache: "no-store",
      credentials: "omit",
      referrerPolicy: "no-referrer",
    });
  } catch {
    showLogin("Serveur injoignable.");
    return;
  }
  if (response.status === 401) return showLogin("Clé refusée.");
  if (!response.ok) return showLogin("Erreur " + response.status + ".");
  const data = await response.json();
  // sessionStorage: the key dies with the tab, it is never written to disk.
  sessionStorage.setItem(STORAGE, key);
  $("login").hidden = true;
  $("logout").hidden = false;
  $("note").hidden = false;
  const groups = data.groups.map(renderGroup);
  $("groups").replaceChildren(...(groups.length ? groups : [el("p", "empty", "Aucun groupe.")]));
}

$("login").addEventListener("submit", (event) => {
  event.preventDefault();
  load($("key").value.trim());
});
$("logout").addEventListener("click", () => showLogin());

const saved = sessionStorage.getItem(STORAGE);
if (saved) load(saved);
