const api = typeof browser !== "undefined" ? browser : chrome;
const pill = document.getElementById("statusPill");
const autoCatch = document.getElementById("autoCatch");
const catGrid = document.getElementById("catGrid");
const histList = document.getElementById("histList");
const sendBtn = document.getElementById("sendPageBtn");
const reconnectBtn = document.getElementById("reconnectBtn");
const msg = document.getElementById("msg");

const CATS = ["Video", "Audio", "Programs", "Documents", "Compressed", "Images", "General"];

function renderCategories(map) {
  catGrid.innerHTML = "";
  CATS.forEach((cat) => {
    const lbl = document.createElement("label");
    const chk = document.createElement("input");
    chk.type = "checkbox";
    chk.checked = map[cat] !== false;
    chk.addEventListener("change", () => {
      api.runtime.sendMessage({
        type: "ADM_SAVE_SETTINGS",
        patch: { interceptCategories: { [cat]: chk.checked } }
      });
    });
    lbl.appendChild(chk);
    lbl.appendChild(document.createTextNode(cat));
    catGrid.appendChild(lbl);
  });
}

function setEmptyHistoryMessage(text) {
  histList.textContent = "";
  const div = document.createElement("div");
  div.style.color = "#94a3b8";
  div.textContent = text;
  histList.appendChild(div);
}

function refreshStatus() {
  pill.textContent = "Checking...";
  pill.className = "pill";
  api.runtime.sendMessage({ type: "ADM_PING" }, (resp) => {
    if (resp && resp.ok) {
      pill.textContent = "Connected";
      pill.classList.add("ok");
      const st = resp.state || {};
      autoCatch.checked = st.interceptionEnabled !== false;
      renderCategories(st.interceptCategories || {});
      loadHistory();
    } else {
      pill.textContent = "Disconnected";
      pill.classList.add("err");
      const st = (resp && resp.state) || {};
      autoCatch.checked = st.interceptionEnabled !== false;
      renderCategories(st.interceptCategories || {});
      setEmptyHistoryMessage("Open Azhar Download Manager to sync history.");
    }
  });
}

function loadHistory() {
  api.runtime.sendMessage({ type: "ADM_HISTORY" }, (resp) => {
    const items = (resp && resp.items) || [];
    if (!items.length) {
      setEmptyHistoryMessage("No downloads yet.");
      return;
    }
    histList.textContent = "";
    items.slice(0, 8).forEach((it) => {
      const row = document.createElement("div");
      row.className = "hist-item";
      const stText = it.status === "Downloading" ? `${it.percent}%` : String(it.status || "");

      const nameSpan = document.createElement("span");
      nameSpan.className = "hist-name";
      const fname = String(it.filename || "");
      nameSpan.title = fname;
      nameSpan.textContent = fname;

      const stSpan = document.createElement("span");
      stSpan.className = "hist-st";
      stSpan.textContent = stText;

      row.appendChild(nameSpan);
      row.appendChild(stSpan);
      histList.appendChild(row);
    });
  });
}

autoCatch.addEventListener("change", () => {
  api.runtime.sendMessage({
    type: "ADM_SAVE_SETTINGS",
    patch: { interceptionEnabled: autoCatch.checked }
  });
});

reconnectBtn.addEventListener("click", refreshStatus);

sendBtn.addEventListener("click", async () => {
  const tabs = await api.tabs.query({ active: true, currentWindow: true });
  const tab = tabs && tabs[0];
  if (!tab || !tab.url) return;
  msg.textContent = "Sending...";
  api.runtime.sendMessage(
    { type: "ADM_SEND_URL", url: tab.url, referer: tab.url },
    (resp) => {
      msg.textContent = resp && resp.ok ? "Sent to Azhar Download Manager!" : "Please open Azhar DM first.";
    }
  );
});

refreshStatus();
