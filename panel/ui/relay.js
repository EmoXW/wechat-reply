// All private chats -> one administrator. Every change saves atomically through the normal config API.
const relayUi = { rows: [], query: "", loading: false, busy: false, error: "", loadedAt: 0, account: "" };
const relaySettings = c => ({ enabled: false, owner: "", ...(c?.shared?.relay || {}) });
const relayPageActive = () => state.workspace === "relay" && state.view === "system";
const relayAccount = () => `${state.config?.transport || ""}:${state.config?.bound_account || ""}`;

function relaySettingsHtml(c) {
  if (!c || c.fetchError) return configErrorHtml(c);
  const r = relaySettings(c), disabled = relayUi.busy ? "disabled" : "";
  return pageHead("私聊中转", "所有好友的私聊转给管理员；管理员引用中转消息回复，助手再发回对应好友。群聊不参与。")
    + secHtml("全局开关", infoRow("开启私聊中转", switchHtml(r.enabled,
        `${disabled} ${!r.owner ? "disabled" : ""} onchange="saveRelaySettings({enabled:this.checked})"`,
        { title: "开启私聊中转" }), "先选择一个管理员。开启后，全部私聊由人工接管，不再由 AI 回复。"),
        "支持文字、图片、表情包、视频、文件和链接。请引用来源提示回复，语音暂不转发。")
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
    if (relayPageActive() && !relayUi.error) renderSystemTab();
    else if (relayPageActive()) relaySearch(relayUi.query);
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
    const res = await writeConfig("sys", { updates: Object.fromEntries(Object.entries(change).map(([key,value]) => [`relay.${key}`, value])) });
    applyConfigResult(res, { msg: "中转设置已保存" });
    renderWorkspaceStatus();
    await loadRelayInbox();
    renderSidebar();
  } catch (e) {
    toast("保存失败：" + e.message);
  } finally {
    relayUi.busy = false;
    renderWorkspaceStatus();
    if (relayPageActive()) renderSystemTab();
  }
}

const RELAY_STATES = { active: "中转中", paused: "已暂停", global_off: "全局已关闭", switching: "切换中", not_ready: "未配置管理员", stopped: "服务未运行", offline: "微信未连接" };
const relayStateHtml = status => stateHtml(status === "active" ? "ok" : status === "switching" ? "busy" : "idle", RELAY_STATES[status] || "待就绪");

async function loadRelayInbox() {
  const r = await api("/api/agent/relay/chats");
  state.relayChats = r.chats || [];
  if (state.config && r.mode) state.config.private_mode = r.mode;
}

function renderWorkspaceStatus() {
  const root = $("#workspaceStatus");
  if (!root) return;
  const c = state.config, r = relaySettings(c), mode = c?.private_mode || { effective: r.enabled, requested: r.enabled };
  const switching = !c?.bot_reload_error && Boolean(mode.switching || (c?.bot_running && mode.effective !== r.enabled));
  if (state.workspace !== "relay") {
    root.innerHTML = mode.effective || r.enabled || switching
      ? `<div class="workspace-notice" role="status">${UI_ICONS.route}<span>${switching
        ? "私聊模式切换中 · 正在等待当前轮次完成，新消息已暂存。群聊正常运行。"
        : "私聊中转已启用 · 私聊 AI 自动回复与后台任务已暂停，群聊不受影响。"}</span></div>` : "";
    return;
  }
  const admin = c?.chat_names?.[r.owner] || relayUi.rows.find(x => x.chat === r.owner)?.name || r.owner;
  const status = c?.bot_reload_error ? "设置尚未生效，请检查配置加载错误" : switching ? "正在切换，等待当前轮次完成" : !c?.bot_running ? "服务未运行，启动后按已保存设置生效"
    : !r.owner ? "请先在中转设置中选择管理员" : mode.effective ? "全局中转已开启" : "全局中转已关闭，私聊 AI 按原设置运行";
  root.innerHTML = `<div class="relay-workspace-bar"><div><strong>私聊中转${admin ? " · " + esc(admin) : ""}</strong><span role="status">${esc(status)}</span></div>
    ${switchHtml(r.enabled, `${switching || relayUi.busy || !r.owner ? "disabled" : ""} onchange="saveRelaySettings({enabled:this.checked})"`, { title:"全局私聊中转" })}</div>`;
}

async function setWorkspace(workspace) {
  if (!["ai", "relay"].includes(workspace) || state.workspace === workspace) {
    renderWorkspaceStatus(); return;
  }
  if (!(await confirmLeaveDirty())) return;
  state.workspacePositions[state.workspace] = { sel: state.sel, tab: state.tab };
  leavePage();
  const previous = state.workspacePositions[workspace] || {};
  Object.assign(state, { workspace, view: "chat", sel: previous.sel || null, shown: null, detail: null,
    tab: workspace === "relay" && !["chat", "config"].includes(previous.tab) ? "chat" : previous.tab || "chat", sysTab: "overview" });
  cv.data = null;
  renderWorkspaceStatus();
  await loadChats(false);
}

function relayChatConfigHtml(d) {
  const row = state.relayChats.find(c => c.chat === d.chat);
  if (!row) return pageHead("中转配置", "此会话尚未出现在中转工作台。");
  return pageHead("中转配置", "只控制此会话的人工中转，不改变 AI回复中的设置。")
    + secHtml("中转设置", infoRow("开启此会话中转", switchHtml(row.on,
      'onchange="toggleRelayChat(this)"', { title:"开启此会话中转" }), "全局开启且此开关开启时才会中转。暂停后仍记录消息，重新开启不补发暂停期间的消息。")
      + infoRow("当前状态", relayStateHtml(row.relay_state)))
    + secHtml("会话信息", infoRow("名称", esc(d.name)) + infoRow("微信 ID", `<span class="mono">${esc(d.chat)}</span>`));
}

async function toggleRelayChat(input) {
  const chat = state.detail?.chat;
  if (!chat) return;
  await flip(input, async enabled => {
    const res = await serializeWrite(() => api("/api/agent/relay/chat", { chat, enabled }));
    state.config = res.config;
    state.relayChats = res.relay.chats;
    syncToast(res, enabled ? "已开启此会话中转" : "已暂停此会话中转");
    renderSidebar(); renderWorkspaceStatus();
    if (state.workspace === "relay" && state.sel === chat && state.tab === "config") renderTab();
  });
}
