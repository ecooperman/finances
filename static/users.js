// Users (users.html, administrator only): everyone with an account in Finances, and the one thing only this app can do:
// delete a removed person's data. Adding, removing and restoring people is the dashboard's Users page (linked from this page).
// The server refuses all of it to anyone else (403). An administrator manages WHO has an account here and never sees what
// anyone owns: everyone's data is private to them.

const activeEl = document.getElementById("active-users");
const removedEl = document.getElementById("removed-section");
const removedList = document.getElementById("removed-users");

const JSON_HEADERS = { "Content-Type": "application/json" };
const send = (path, method, body) =>
  Global.fetchJSON(`/api/users${path}`, { method, headers: JSON_HEADERS, body: body ? JSON.stringify(body) : undefined });

async function act(button, request, success) {
  button.disabled = true;
  try {
    await request();
    Global.showMessage(success, "success");
  } catch (err) {
    Global.showMessage(err.message, "error");
  }
  load();
}

function card(u) {
  const badges = [];
  if (u.is_admin) badges.push(Global.el("span", { class: "item-badge item-badge-accent", text: "Administrator" }));
  if (u.status === "removed") badges.push(Global.el("span", { class: "item-badge item-badge-muted", text: "Removed" }));
  const title = Global.el("div", {}, [Global.el("strong", { text: u.email + " " }), ...badges]);

  const actions = [];
  if (u.status === "removed") {
    const del = Global.el("button", { type: "button", class: "danger-btn", text: "Delete their data" });
    del.addEventListener("click", () => {
      if (!confirm(`Permanently delete everything ${u.email} owns?\n\nEvery item, transaction, fund, scenario and category of theirs is erased. This can't be undone. Their email stays here as removed.`)) return;
      act(del, () => send(`/${u.id}/data`, "DELETE"), `Deleted what ${u.email} owned.`);
    });
    actions.push(del);
  }
  return Global.el("div", { class: "request-card" }, [
    Global.el("div", { class: "request-info" }, [title]),
    Global.el("div", { class: "request-actions" }, actions),
  ]);
}

async function load() {
  let users;
  try {
    users = await Global.withLoading(activeEl, send("", "GET"));
  } catch (err) {
    activeEl.replaceChildren(Global.el("p", { class: "field-hint", text: err.message }));
    return;
  }
  const active = users.filter((u) => u.status === "active");
  const removed = users.filter((u) => u.status === "removed");
  activeEl.replaceChildren(
    ...(active.length ? active.map(card) : [Global.el("p", { class: "field-hint", text: "Nobody but you has access yet." })])
  );
  removedEl.classList.toggle("hidden", removed.length === 0);
  removedList.replaceChildren(...removed.map(card));
}

load();
