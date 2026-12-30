// Dashboard: loads /api/summary and draws the charts with Chart.js 4.4.1 (MIT).
(function () {
  const script = document.currentScript;
  const summaryUrl = script.dataset.summaryUrl;
  const editUrl = script.dataset.editUrl;        // ends in /0/edit
  const month = document.getElementById("stats").dataset.month;
  const rm = (v) => "RM " + Number(v).toLocaleString("en-MY", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  function el(tag, attrs, text) {
    const node = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => node.setAttribute(k, v));
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function render(data) {
    document.getElementById("stat-spent").textContent = rm(data.month_total);
    document.getElementById("stat-budget").textContent = data.budget_total > 0 ? rm(data.budget_total) : "Not set";
    document.getElementById("stat-receipts").textContent = data.receipt_count;

    // Charts are optional: if Chart.js fails to load, the numbers, budgets and
    // recent expenses below still render.
    try {
      if (typeof Chart === "undefined") throw new Error("Chart.js not loaded");
      new Chart(document.getElementById("monthlyChart"), {
        type: "bar",
        data: {
          labels: data.monthly.map((m) => m.month),
          datasets: [{ label: "Spent (RM)", data: data.monthly.map((m) => m.total), backgroundColor: "#0f766e", borderRadius: 6 }],
        },
        options: { maintainAspectRatio: false, plugins: { legend: { display: false },
          tooltip: { callbacks: { label: (c) => rm(c.parsed.y) } } }, scales: { y: { beginAtZero: true } } },
      });

      if (data.by_category.length) {
        new Chart(document.getElementById("categoryChart"), {
          type: "doughnut",
          data: {
            labels: data.by_category.map((c) => c.name),
            datasets: [{ data: data.by_category.map((c) => c.total), backgroundColor: data.by_category.map((c) => c.color) }],
          },
          options: { maintainAspectRatio: false, cutout: "62%", plugins: { legend: { position: "bottom" },
            tooltip: { callbacks: { label: (c) => c.label + ": " + rm(c.parsed) } } } },
        });
      } else {
        document.getElementById("categoryChart").parentElement.hidden = true;
        document.getElementById("category-empty").hidden = false;
      }
    } catch (err) {
      ["monthlyChart", "categoryChart"].forEach((id) => {
        const box = document.getElementById(id).parentElement;
        box.replaceChildren(el("p", { class: "muted empty" }, "Charts could not be loaded. The totals below are still correct."));
        box.style.height = "auto";
      });
    }

    const budgetList = document.getElementById("budget-list");
    if (!data.budgets.length) document.getElementById("budget-empty").hidden = false;
    data.budgets.forEach((b) => {
      const pct = b.limit > 0 ? (b.spent / b.limit) * 100 : 0;
      const row = el("div", { class: "budget-row" });
      const head = el("div", { class: "budget-head" });
      head.append(el("span", {}, b.name), el("span", { class: pct > 100 ? "over" : "muted" }, rm(b.spent) + " / " + rm(b.limit)));
      const bar = el("div", { class: "bar" });
      const fill = el("div", { class: "bar-fill" + (pct > 100 ? " over" : pct > 80 ? " warn" : "") });
      fill.style.width = Math.min(pct, 100) + "%";
      bar.append(fill);
      row.append(head, bar);
      budgetList.append(row);
    });

    const recent = document.getElementById("recent-list");
    if (!data.recent.length) document.getElementById("recent-empty").hidden = false;
    data.recent.forEach((e) => {
      const li = el("li");
      const a = el("a", { href: editUrl.replace("/0/", "/" + e.id + "/"), class: "list-row" });
      const left = el("span");
      left.append(el("span", { class: "dot", style: "background:" + e.color }), el("strong", {}, e.merchant),
        el("span", { class: "muted small" }, " · " + e.category + " · " + e.date + (e.has_receipt ? " · 🧾" : "")));
      a.append(left, el("span", { class: "amount" }, rm(e.amount)));
      li.append(a);
      recent.append(li);
    });
  }

  fetch(summaryUrl + "?month=" + encodeURIComponent(month), { credentials: "same-origin" })
    .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(render)
    .catch(() => {
      document.getElementById("stat-spent").textContent = "Could not load";
    });
})();
