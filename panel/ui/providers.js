// Custom provider lifecycle. Connection metadata and credentials use separate existing storage paths.
const providerUi = { busy: false };

function providerManageHtml(p) {
  return secHtml("自定义供应商", infoRow("连接设置", `<button type="button" class="ios-btn" data-provider="${esc(p.id)}"
      onclick="goSub('models', 'editprovider:' + this.dataset.provider)">编辑供应商</button>`, "修改显示名称、接口协议与服务地址。")
    + `<div class="set-row center-act danger" role="button" tabindex="0" data-provider="${esc(p.id)}"
        onclick="removeCustomProvider(this.dataset.provider)">删除供应商</div>`,
    "删除前需先切换所有引用它的模型；已保存的密钥会保留，可在凭据中单独移除。");
}

function providerFormHtml(p = null) {
  const id = p?.id || "", form = $("#providerForm");
  const typed = form?.dataset.provider === id && form.dataset.dirty === "1";
  const value = (field, fallback = "") => typed ? form.querySelector(`[name="${field}"]`)?.value ?? fallback : fallback;
  const current = { id: value("id", id), label: value("label", p?.label || ""),
    api: value("api", p?.api || "chat"), base_url: value("base_url", p?.base_url || ""), api_key: value("api_key") };
  const disabled = providerUi.busy ? "disabled" : "";
  const input = (name, placeholder, attrs = "") => `<input class="ios-field" name="${name}" aria-label="${esc(placeholder)}"
      value="${esc(current[name])}" placeholder="${esc(placeholder)}" ${attrs} ${disabled}>`;
  return `<form class="provider-form" id="providerForm" data-provider="${esc(id)}" data-dirty="${typed ? 1 : 0}"
      oninput="this.dataset.dirty='1'" onchange="this.dataset.dirty='1'" onsubmit="event.preventDefault();saveProviderForm()">
    ${secHtml("连接信息", [
      infoRow("显示名称", input("label", "例如：我的模型服务", 'maxlength="80" required'), "在供应商列表和模型选择中显示。"),
      infoRow("唯一标识", input("id", "例如：my_provider", `maxlength="64" ${p ? "readonly" : 'pattern="[A-Za-z][A-Za-z0-9_-]{0,63}" required'}`),
        p ? "创建后不可修改；显示名称可以随时修改。" : "以英文字母开头，可包含数字、下划线和连字符。"),
      infoRow("接口协议", `<select class="ios-field" name="api" aria-label="接口协议" ${disabled}>
          <option value="chat" ${current.api === "chat" ? "selected" : ""}>Chat Completions（OpenAI 兼容）</option>
          <option value="responses" ${current.api === "responses" ? "selected" : ""}>Responses API</option></select>`),
      infoRow("接口地址", input("base_url", "https://example.com/v1", 'type="url" required'),
        "填写 API 根地址，包含服务商要求的 /v1 等前缀；不要填写 /chat/completions 或 /responses。支持本地 HTTP 服务。"),
    ].join(""))}
    ${!p ? secHtml("凭据（可稍后填写）", infoRow("API Key", input("api_key", "留空则稍后配置", 'type="password" autocomplete="new-password"'),
      "密钥单独保存在本机，不写入供应商配置，也不会在保存结果中回显。")) : ""}
    <div class="set-help">保存后，在「回复（主力模型）」或其他用途中选择此供应商，点击「选择模型」获取并搜索型号，也可手动填写模型 ID。</div>
    <div style="display:flex;gap:10px;margin-top:18px">
      <button type="submit" class="ios-btn pri" ${disabled}>${providerUi.busy ? "正在保存…" : "保存供应商"}</button>
      <button type="button" class="ios-btn" onclick="closeSub()" ${disabled}>取消</button>
    </div>
  </form>`;
}

async function saveProviderForm() {
  const form = $("#providerForm");
  if (!form || providerUi.busy || !form.reportValidity()) return;
  const data = Object.fromEntries(new FormData(form));
  const key = (data.api_key || "").trim();
  const payload = { id: data.id.trim(), original_id: form.dataset.provider, label: data.label.trim(),
    api: data.api, base_url: data.base_url.trim() };
  const origin = state.sub;
  providerUi.busy = true;
  renderSystemTab();
  try {
    const res = await serializeWrite(async () => {
      const saved = await api("/api/agent/provider/save", payload);
      if (key) {
        const provider = saved.config?.models?.providers.find(p => p.id === saved.provider);
        try {
          const secret = await api("/api/agent/secret", { key: provider.key, value: key });
          saved.config = secret.config;
        } catch (e) { saved.credential_error = e.message; }
      }
      return saved;
    });
    const here = state.view === "system" && state.sysTab === "models" && state.sub === origin;
    if (here) {
      const current = $("#providerForm");
      if (current) current.dataset.dirty = "0";
      Object.assign(state, { sub: `provider:${res.provider}`, fold: null, subParent: null });
    }
    invalidateProviderCatalog(res.provider);
    applyConfigResult(res, { force: here, msg: payload.original_id ? "供应商已更新" : "供应商已添加" });
    if (res.credential_error) toast("供应商已保存，但 API Key 未保存：" + res.credential_error + "。请在凭据中重试。");
  } catch (e) {
    toast("保存失败：" + e.message);
  } finally {
    providerUi.busy = false;
    if (state.view === "system" && state.sysTab === "models") renderSystemTab();
  }
}

async function removeCustomProvider(id) {
  const p = state.config?.models?.providers.find(x => x.id === id);
  if (!p?.custom || providerUi.busy) return;
  if (!(await uiConfirm({ title: `删除「${p.label}」？`, body: "仅删除此供应商的连接配置。已保存的密钥会保留；正在使用的供应商无法删除。", okText: "删除", danger: true }))) return;
  providerUi.busy = true;
  try {
    const res = await serializeWrite(() => api("/api/agent/provider/remove", { id }));
    if (state.view === "system" && state.sysTab === "models") Object.assign(state, { sub: null, fold: null, subParent: null });
    invalidateProviderCatalog(id);
    applyConfigResult(res, { force: true, msg: "供应商已删除" });
  } catch (e) { toast("删除失败：" + e.message); }
  finally { providerUi.busy = false; }
}

// Saved-provider model discovery. No credentials or arbitrary URLs are sent by this UI.
const providerCatalogs = new Map(), providerCatalogRequests = new Map(), providerCatalogEpochs = new Map();
const providerById = id => state.config?.models?.providers?.find(p => p.id === id);
const providerCatalogSignature = p => JSON.stringify([p?.id, p?.api, p?.base_url, p?.key, p?.set, providerCatalogEpochs.get(p?.id) || 0]);
const providerCatalogFor = p => {
  const entry = providerCatalogs.get(p?.id);
  return entry?.signature === providerCatalogSignature(p) ? entry : null;
};

function invalidateProviderCatalog(id) {
  providerCatalogEpochs.set(id, (providerCatalogEpochs.get(id) || 0) + 1);
  providerCatalogs.delete(id);
  providerCatalogRequests.delete(id);
  if (modelPicker.open && modelPicker.provider === id) {
    modelPicker.seq++;
    Object.assign(modelPicker, { rows: [], loading: false, error: "供应商连接或凭据已更新，请刷新模型列表。" });
    renderModelPicker();
  }
}
function invalidateProviderCatalogForKey(key) {
  for (const p of state.config?.models?.providers || []) if (p.key === key) invalidateProviderCatalog(p.id);
}

async function requestProviderCatalog(id, refresh = false) {
  const p = providerById(id);
  if (!p) throw new Error("供应商已不存在，请刷新设置");
  const signature = providerCatalogSignature(p), pending = providerCatalogRequests.get(id);
  if (!refresh && pending?.signature === signature) return pending.promise;
  const promise = api("/api/agent/provider/models", { id, refresh }).then(result => {
    if (signature !== providerCatalogSignature(providerById(id))) throw new Error("连接设置已变化，请重新获取模型");
    const catalog = { ...result, signature };
    providerCatalogs.set(id, catalog);
    return catalog;
  }).finally(() => {
    if (providerCatalogRequests.get(id)?.promise === promise) providerCatalogRequests.delete(id);
    updateProviderCatalogViews();
  });
  providerCatalogRequests.set(id, { signature, promise });
  updateProviderCatalogViews();
  return promise;
}

function providerCatalogBody(p) {
  const loading = providerCatalogRequests.has(p.id), catalog = providerCatalogFor(p);
  const supported = ["chat", "responses"].includes(p.api);
  return infoRow("可选模型", `<span class="muted">${loading ? "正在获取…" : catalog ? `已获取 ${catalog.models.length} 个` : "尚未获取"}</span>`)
    + infoRow("模型列表", `<button type="button" class="ios-btn" data-provider="${esc(p.id)}" onclick="refreshProviderCatalog(this.dataset.provider)"
        ${loading || !supported ? "disabled" : ""}>${loading ? "正在获取…" : catalog ? "刷新模型列表" : "获取模型列表"}</button>`,
        supported ? "获取后，在模型用途中点击「选择模型」搜索并选用。" : "此供应商使用专用接口，可使用推荐型号或手动填写模型 ID。")
    + (catalog?.truncated ? `<div class="set-row"><div class="set-help">列表较大，仅返回部分型号；也可手动填写模型 ID。</div></div>` : "");
}
function providerCatalogSection(p) {
  return secHtml("模型列表", `<div data-provider-catalog="${esc(p.id)}">${providerCatalogBody(p)}</div>`,
    "列表由供应商提供；具体能力与可用性仍以所选用途的测试结果为准。");
}
function updateProviderCatalogViews() {
  for (const el of document.querySelectorAll("[data-provider-catalog]")) {
    const p = providerById(el.dataset.providerCatalog);
    if (p) el.innerHTML = providerCatalogBody(p);
  }
}
async function refreshProviderCatalog(id) {
  try {
    const data = await requestProviderCatalog(id, true);
    toast(data.models.length ? `已获取 ${data.models.length} 个模型，可在模型用途中搜索选择` : "供应商没有返回可选模型，仍可手动填写模型 ID");
  } catch (e) { toast("获取失败：" + e.message); }
}

const modelPicker = { open: false, seq: 0, provider: "", scope: "", path: "", chat: "", current: "", rows: [], query: "", error: "", loading: false, truncated: false, origin: null };
function modelPickerTarget() {
  if (modelPicker.scope === "chat" && state.detail?.chat !== modelPicker.chat) return null;
  return [...document.querySelectorAll('.cfg-field[data-type="model"]')].find(f =>
    f.dataset.scope === modelPicker.scope && f.dataset.path === modelPicker.path
    && f.querySelector(".mdl-src")?.value === modelPicker.provider) || null;
}

async function openProviderModelPicker(button) {
  const field = button.closest(".cfg-field"), id = field?.querySelector(".mdl-src")?.value;
  if (!field || !providerById(id)) return toast("请先选择供应商");
  Object.assign(modelPicker, { open: true, seq: modelPicker.seq + 1, provider: id, scope: field.dataset.scope,
    path: field.dataset.path, chat: state.detail?.chat || "", current: field.querySelector(".mdl-name")?.value || "",
    rows: [], query: "", error: "", loading: true, truncated: false, origin: button });
  let root = $("#modelPicker");
  if (!root) {
    root = document.createElement("div"); root.id = "modelPicker"; root.className = "pk-dim";
    bindDimClose(root, closeProviderModelPicker); document.body.appendChild(root);
  }
  root.innerHTML = `<div class="pk model-picker" role="dialog" aria-modal="true" aria-labelledby="modelPickerTitle">
    <div class="pk-hd"><span class="pk-title" id="modelPickerTitle">选择模型 · ${esc(providerById(id).label)}</span>
      <button type="button" class="pk-x" aria-label="关闭" onclick="closeProviderModelPicker()">${X_TINY_SVG}</button></div>
    <div class="pk-search"><input id="modelPickerSearch" class="ios-field" type="search" placeholder="搜索模型名称或 ID" aria-label="搜索模型"
       autocomplete="off" oninput="searchProviderModels(this.value)"></div>
    <div class="pk-list" id="modelPickerList" role="listbox" aria-label="可选模型"></div>
    <div class="pk-ft" id="modelPickerFooter"></div>
  </div>`;
  root.hidden = false;
  document.addEventListener("keydown", providerModelPickerKey);
  renderModelPicker(); $("#modelPickerSearch").focus();
  await reloadProviderModelPicker(false);
}

function closeProviderModelPicker(restore = true) {
  const root = $("#modelPicker"); if (root) root.hidden = true;
  modelPicker.open = false; modelPicker.seq++;
  document.removeEventListener("keydown", providerModelPickerKey);
  if (restore && modelPicker.origin?.isConnected) modelPicker.origin.focus();
}
function searchProviderModels(query) { modelPicker.query = query; renderModelPicker(); }
function filteredProviderModels() {
  const query = modelPicker.query.trim().toLowerCase();
  return query ? modelPicker.rows.filter(m => `${m.id} ${m.label}`.toLowerCase().includes(query)) : modelPicker.rows;
}
function renderModelPicker() {
  if (!modelPicker.open) return;
  const list = $("#modelPickerList"), footer = $("#modelPickerFooter");
  if (!list || !footer) return;
  const matches = filteredProviderModels();
  list.innerHTML = modelPicker.loading ? `<div class="empty">正在获取模型列表…</div>`
    : modelPicker.error ? `<div class="empty">${esc(modelPicker.error)}</div>`
    : !matches.length ? `<div class="empty">${modelPicker.query ? "没有匹配的模型，可修改关键词或手动填写" : "供应商没有返回可选模型，仍可手动填写模型 ID"}</div>`
    : matches.slice(0, 300).map(m => `<button type="button" class="pk-row model-option ${modelPicker.current === m.id ? "on" : ""}"
        role="option" aria-selected="${modelPicker.current === m.id}" data-model="${esc(m.id)}" onclick="chooseProviderModel(this.dataset.model)">
        <span class="pk-check" aria-hidden="true"></span><span class="pk-txt"><span class="pk-nm">${esc(m.label || m.id)}</span>
        ${m.label && m.label !== m.id ? `<span class="pk-sub">${esc(m.id)}</span>` : ""}</span></button>`).join("");
  const count = modelPicker.loading ? "" : matches.length > 300 ? `匹配 ${matches.length} 个，显示前 300 项，请继续搜索` : `共 ${matches.length} 个模型`;
  footer.innerHTML = `<button type="button" class="pk-link" onclick="manualProviderModel()">手动填写</button><span class="pk-sp"></span>
    <span class="model-count" aria-live="polite">${modelPicker.error ? "" : esc(count)}${modelPicker.truncated ? " · 列表未完整返回" : ""}</span>
    <button type="button" class="ios-btn" onclick="reloadProviderModelPicker(true)" ${modelPicker.loading ? "disabled" : ""}>刷新列表</button>`;
}

async function reloadProviderModelPicker(refresh = true) {
  if (!modelPicker.open) return;
  const seq = ++modelPicker.seq, id = modelPicker.provider;
  Object.assign(modelPicker, { loading: true, error: "" }); renderModelPicker();
  try {
    const catalog = await requestProviderCatalog(id, refresh);
    if (!modelPicker.open || seq !== modelPicker.seq) return;
    Object.assign(modelPicker, { rows: catalog.models, truncated: catalog.truncated });
  } catch (e) {
    if (!modelPicker.open || seq !== modelPicker.seq) return;
    modelPicker.error = e.message;
  } finally {
    if (modelPicker.open && seq === modelPicker.seq) { modelPicker.loading = false; renderModelPicker(); }
  }
}
async function chooseProviderModel(id) {
  if (!modelPicker.open || modelPicker.loading || modelPicker.error || !modelPicker.rows.some(m => m.id === id)) return;
  const field = modelPickerTarget();
  if (!field) { closeProviderModelPicker(); return toast("模型设置已变化，请重新打开选择列表"); }
  const input = field.querySelector(".mdl-name");
  input.value = id; input.style.width = inlineW(id, 10); field.dataset.dirty = "1";
  closeProviderModelPicker();
  await saveFields([field]);
}
function manualProviderModel() {
  const field = modelPickerTarget(); closeProviderModelPicker(false); field?.querySelector(".mdl-name")?.focus();
}
function providerModelPickerKey(e) {
  if (!modelPicker.open) return;
  if (e.key === "Escape") { e.preventDefault(); closeProviderModelPicker(); return; }
  if (e.key === "Tab") {
    const root = $("#modelPicker");
    const controls = [...(root?.querySelectorAll('button:not([disabled]), input:not([disabled])') || [])];
    const first = controls[0], last = controls[controls.length - 1];
    if (first && e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (last && !e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    return;
  }
  if (!["ArrowDown", "ArrowUp"].includes(e.key)) return;
  const options = [...document.querySelectorAll("#modelPickerList .model-option")];
  if (!options.length) return;
  const current = options.indexOf(document.activeElement);
  e.preventDefault(); options[Math.max(0, Math.min(options.length - 1, current + (e.key === "ArrowDown" ? 1 : -1)))].focus();
}
