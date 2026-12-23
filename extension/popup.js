function refresh() {
  chrome.runtime.sendMessage({ type: "get_status" }, (res) => {
    const badge = document.getElementById("statusBadge");
    const info = document.getElementById("tabInfo");
    if (!res) return;
    badge.textContent = res.connected ? "CONNECTED" : "OFFLINE";
    badge.className = "badge " + (res.connected ? "on" : "off");
    info.textContent = res.tabTitle ? `${res.tabTitle}\n${res.tabUrl}` : "No web tab active";
  });
}

document.getElementById("reconnectBtn").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "reconnect" }, () => {
    setTimeout(refresh, 500);
  });
});

refresh();
