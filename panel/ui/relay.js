// All private chats -> one administrator. Every change saves atomically through the normal config API.
const relayUi = { rows: [], query: "", loading: false, busy: false, error: "", loadedAt: 0, account: "" };
const relaySettings = c => ({ enabled: false, owner: "", ...(c?.shared?.relay || {}) });
const relayPageActive = () => state.view === "system" && state.sysTab === "relay";
const relayAccount = () => `${state.config?.transport || ""}:${state.config?.bound_account || ""}`;

function relaySettingsHtml(c) {
  if (!c || c.fetchError) return configErrorHtml(c);
  const r = relaySettings(c), disabled = relayUi.busy ? "disabled" : "";
  return pageHead("私聊中转", "所有好友的私聊转给管理员；管理员引用中转消息回复，助手再发回对应好友。群聊不参与。")
    + secHtml("全局开关", infoRow("开启私聊中转", switchHtml(r.enabled,
        `${disabled} ${!r.owner ? "disabled" : ""} onchange="saveRelaySettings({enabled:this.checked})"`,
        { title: "开启私聊中转" }), "先选择一个管理员。开启后，全部私聊由人工接管，不再由 AI 回复。"),
        "当前仅中转文字；图片、语音、视频和文件会提示附件未转发。")
    + secHtml("管理员账号（单选）", infoRow("接收全部私聊的账号",
        `<span class="muted">${esc((c.chat_names || {})[r.owner] || relayUi.rows.find(x => x.chat === r.owner)?.name || r.owner || "尚未选择")}</span>`)
        + infoRow("搜索联系人", `<input class="ios-field" type="search" aria-label="搜索管理员联系人" placeholder="昵称、备注或微信 ID"
            value="${esc(relayUi.query)}" oninput="relaySearch(this.value)">`)
        + `<div id="relayContactList">${relayContactListHtml(c)}</div>`,
        "选择后自动保存。只需选择管理员，不需要选择需要中转的好友。管理员也需要是助手的微信联系人。")
    + `<button type="button" class="ios-btn" onclick="loadRelayContacts(true)" ${relayUi.loading || relayUi.busy ? "disabled" : ""}>刷新通讯录</button>`;
}

function relayContactListHtml(c = state.config) {
  const r = relaySettings(c), q = relayUi.query.trim().toLowerCase();
  const rows = relayUi.account === relayAccount() ? [...relayUi.rows] : [];
  if (r.owner && !rows.some(x => x.chat === r.owner)) {
    rows.unshift({ chat: r.owner, name: c?.chat_names?.[r.owner] || r.owner, saved: true });
  }
  const matches = rows.filter(x => !q || `${x.name} ${x.chat}`.toLowerCase().includes(q));
  const status = relayUi.loading ? `<div class="empty">正在读取微信通讯录…</div>`
    : relayUi.error ? `<div class="empty">${esc(relayUi.error)}<br>请确认助手已登录微信，再刷新通讯录。</div>` : "";
  return status + (matches.map(x => `<label class="set-row">
      <span class="set-l"><span class="set-lbl"><span class="set-title">${esc(x.name)}</span>
        ${helpHtml(esc(x.chat) + (x.saved ? " · 当前已保存" : ""))}</span></span>
      <span class="set-ctl"><input type="radio" name="relayOwner" aria-label="${esc('设为管理员：' + x.name)}"
        value="${esc(x.chat)}" ${x.chat === r.owner ? "checked" : ""} ${relayUi.busy ? "disabled" : ""}
        onchange="saveRelaySettings({owner:this.value})"></span>
    </label>`).join("") || (!status ? `<div class="empty">${q ? "没有匹配的联系人" : "没有可选择的私聊联系人，请先登录微信并添加好友。"}</div>` : ""));
}

function relaySearch(value) {
  relayUi.query = value;
  const el = $("#relayContactList");
  if (el) el.innerHTML = relayContactListHtml();
}

async function loadRelayContacts(force = false) {
  if (relayUi.loading || (!force && relayUi.account === relayAccount() && Date.now() - relayUi.loadedAt < 60000)) return;
  const account = relayAccount();
  Object.assign(relayUi, { loading: true, error: "", account });
  if (relayPageActive()) { const el = $("#relayContactList"); if (el) el.innerHTML = relayContactListHtml(); }
  try {
    const d = await api("/api/agent/directory");
    if (account !== relayAccount()) return;
    if (d.error) throw new Error(d.error);
    const seen = new Set();
    relayUi.rows = (d.chats || []).filter(x => {
      if (!x.chat || x.is_group || x.relay_eligible === false || x.chat === state.config?.bound_account || seen.has(x.chat)) return false;
      seen.add(x.chat);
      return true;
    });
  } catch (e) {
    if (account === relayAccount()) { relayUi.rows = []; relayUi.error = e.message; }
  } finally {
    relayUi.loading = false;
    relayUi.loadedAt = account === relayAccount() ? Date.now() : 0;
    if (relayPageActive()) renderSystemTab();
  }
}

async function saveRelaySettings(change) {
  if (relayUi.busy) return;
  const r = { ...relaySettings(state.config), ...change };
  if (r.enabled && !r.owner) { toast("请先选择管理员"); return; }
  if (r.owner && r.owner === state.config?.bound_account) { toast("管理员不能是助手自己"); return; }
  relayUi.busy = true;
  if (relayPageActive()) renderSystemTab();
  try {
    const res = await writeConfig("sys", { updates: { relay: { enabled: r.enabled, owner: r.owner } } });
    applyConfigResult(res, { msg: "中转设置已保存" });
  } catch (e) {
    toast("保存失败：" + e.message);
  } finally {
    relayUi.busy = false;
    if (relayPageActive()) renderSystemTab();
  }
}
