const state = {
  mode: "project",
  q: "",
  topic: "",
  type: "",
  version: "",
  category: "",
  favorite: false,
  showZh: true,
  selectedKey: null,
  selectedItem: null,
  listItems: [],
  facetRequestVersion: 0,
  listRequestVersion: 0,
  detailRequestVersion: 0,
  modeRequestVersion: 0,
  statusTimer: null,
};

const elements = Object.fromEntries([
  ["search", "#searchInput"], ["clearSearch", "#clearSearch"], ["topic", "#topicFilter"],
  ["type", "#typeFilter"], ["version", "#versionFilter"], ["category", "#categoryFilter"],
  ["favoriteOnly", "#favoriteOnly"], ["showZh", "#showZh"], ["showZhRow", "#showZhRow"],
  ["projectFilters", "#projectFilters"], ["assetFilters", "#assetFilters"], ["reload", "#reloadButton"],
  ["count", "#resultCount"], ["resultLabel", "#resultLabel"], ["listEyebrow", "#listEyebrow"],
  ["listTitle", "#listTitle"], ["list", "#assetList"], ["empty", "#emptyState"],
  ["detail", "#detailView"], ["detailMeta", "#detailMeta"], ["detailTitle", "#detailTitle"],
  ["detailPath", "#detailPath"], ["favoriteButton", "#favoriteButton"], ["copyButton", "#copyButton"],
  ["tags", "#tagList"], ["projectFields", "#projectFields"], ["useCase", "#useCase"],
  ["inputTemplate", "#inputTemplate"], ["expectedOutput", "#expectedOutput"],
  ["qualityChecks", "#qualityChecks"], ["translationPanel", "#translationPanel"],
  ["detailZhTitle", "#detailZhTitle"], ["detailZhSummary", "#detailZhSummary"],
  ["detailTranslationMeta", "#detailTranslationMeta"], ["rating", "#ratingInput"],
  ["notes", "#notesInput"], ["save", "#savePersonalButton"], ["saveStatus", "#saveStatus"],
  ["bodyLabel", "#bodyLabel"], ["body", "#bodyPreview"],
].map(([key, selector]) => [key, document.querySelector(selector)]));

function debounce(callback, wait = 220) {
  let timer;
  return (...args) => { clearTimeout(timer); timer = setTimeout(() => callback(...args), wait); };
}

async function request(path, options = {}) {
  const response = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function clearListInteractionError() {
  elements.list.querySelector(".interaction-error")?.remove();
}

function showInteractionError() {
  clearTimeout(state.statusTimer);
  if (state.selectedItem && !elements.detail.classList.contains("hidden")) {
    elements.saveStatus.textContent = "操作失败，请稍后重试";
    state.statusTimer = setTimeout(() => { elements.saveStatus.textContent = ""; }, 3000);
    return;
  }
  const error = node("div", undefined, "empty-state interaction-error");
  error.append(node("h2", "操作失败"), node("p", "请稍后重试。"));
  elements.list.replaceChildren(error);
}

function runPostBoot(action) {
  Promise.resolve().then(action).catch(showInteractionError);
}

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined && text !== null) element.textContent = String(text);
  return element;
}

function fillSelect(select, items, placeholder) {
  select.replaceChildren(node("option", placeholder));
  select.firstElementChild.value = "";
  items.forEach((item) => {
    const option = node("option", `${item.value || "未分类"} (${item.count})`);
    option.value = item.value || "";
    select.append(option);
  });
}

function queryString() {
  const params = new URLSearchParams({ limit: "80" });
  if (state.q) params.set("q", state.q);
  if (state.favorite) params.set("favorite", "1");
  if (state.mode === "project" && state.topic) params.set("topic", state.topic);
  if (state.mode === "assets") {
    if (state.type) params.set("type", state.type);
    if (state.version) params.set("version", state.version);
    if (state.category) params.set("category", state.category);
  }
  return params;
}

function endpointForMode(mode) {
  return mode === "project" ? "/api/project-prompts" : "/api/assets";
}

function createListSnapshot() {
  return {
    mode: state.mode,
    endpoint: endpointForMode(state.mode),
    query: queryString().toString(),
    version: ++state.listRequestVersion,
  };
}

function isCurrentListSnapshot(snapshot) {
  return snapshot.version === state.listRequestVersion
    && snapshot.mode === state.mode
    && snapshot.endpoint === endpointForMode(state.mode)
    && snapshot.query === queryString().toString();
}

async function loadFacets() {
  const mode = state.mode;
  const version = ++state.facetRequestVersion;
  if (mode === "project") {
    const facets = await request("/api/project-prompts/facets");
    if (version !== state.facetRequestVersion || mode !== state.mode) return;
    fillSelect(elements.topic, facets.topics || [], "全部专题");
    elements.topic.value = state.topic;
    return;
  }
  const facets = await request("/api/facets");
  if (version !== state.facetRequestVersion || mode !== state.mode) return;
  fillSelect(elements.type, facets.types || [], "全部类型");
  fillSelect(elements.version, facets.versions || [], "全部版本");
  fillSelect(elements.category, facets.categories || [], "全部分类");
  elements.type.value = state.type;
  elements.version.value = state.version;
  elements.category.value = state.category;
}

function makePill(text) { return node("span", text, "pill"); }

function renderList(items) {
  clearListInteractionError();
  elements.list.replaceChildren();
  if (!items.length) {
    const empty = node("div", undefined, "empty-state");
    empty.append(node("h2", "没有匹配结果"), node("p", "调整搜索词或筛选条件后重试。"));
    elements.list.append(empty);
    return;
  }
  items.forEach((item) => {
    const key = state.mode === "project" ? item.slug : String(item.id);
    const card = node("button", undefined, `asset-card${key === state.selectedKey ? " active" : ""}`);
    card.type = "button";
    const meta = node("div", undefined, "card-meta");
    if (state.mode === "project") meta.append(makePill(item.topic));
    else {
      meta.append(makePill(item.asset_type), makePill(item.version || "root"));
      if (item.category) meta.append(makePill(item.category));
    }
    if (item.favorite) meta.append(makePill("收藏"));
    if (item.rating) meta.append(makePill(`${item.rating}/5`));
    const title = state.mode === "assets" && state.showZh && item.zh_title ? item.zh_title : item.title;
    const summary = state.mode === "project" ? item.summary : (state.showZh && item.zh_summary ? item.zh_summary : item.excerpt || item.source_path);
    card.append(meta, node("h3", title));
    if (state.mode === "assets" && state.showZh && item.zh_title) card.append(node("p", item.title, "zh-line"));
    card.append(node("p", summary));
    card.addEventListener("click", () => runPostBoot(() => selectItem(key)));
    elements.list.append(card);
  });
}

async function loadItems(selectFirst = true) {
  const snapshot = createListSnapshot();
  const data = await request(`${snapshot.endpoint}?${snapshot.query}`);
  if (!isCurrentListSnapshot(snapshot)) return;
  state.listItems = data.items || [];
  elements.count.textContent = data.total || 0;
  renderList(state.listItems);
  if (selectFirst && state.listItems.length && !state.selectedKey) {
    const firstKey = snapshot.mode === "project" ? state.listItems[0].slug : String(state.listItems[0].id);
    await selectItem(firstKey);
  }
}

async function selectItem(key) {
  const selectedKey = String(key);
  const mode = state.mode;
  const endpoint = endpointForMode(mode);
  const version = ++state.detailRequestVersion;
  state.selectedKey = selectedKey;
  renderList(state.listItems);
  const item = await request(`${endpoint}/${encodeURIComponent(selectedKey)}`);
  if (version !== state.detailRequestVersion
    || mode !== state.mode
    || endpoint !== endpointForMode(state.mode)
    || selectedKey !== state.selectedKey) return;
  state.selectedItem = item;
  renderDetail(item);
  request(`${endpoint}/${encodeURIComponent(selectedKey)}/view`, { method: "POST", body: "{}" }).catch(showInteractionError);
}

function renderTags(values) {
  elements.tags.replaceChildren();
  values.filter(Boolean).forEach((value) => elements.tags.append(node("span", value, "tag")));
}

function renderDetail(item) {
  const project = state.mode === "project";
  elements.empty.classList.add("hidden");
  elements.detail.classList.remove("hidden");
  elements.detailMeta.textContent = project ? item.topic : `${item.asset_type} / ${item.version || "root"} / ${item.body_format}`;
  elements.detailTitle.textContent = item.title || "未命名提示词";
  elements.detailPath.textContent = project ? "项目专用提示词卡" : (item.source_path || "");
  elements.favoriteButton.textContent = item.favorite ? "★" : "☆";
  elements.favoriteButton.classList.toggle("is-favorite", Boolean(item.favorite));
  elements.rating.value = item.rating || "";
  elements.notes.value = item.user_notes || "";
  elements.body.textContent = project ? (item.prompt_body || "") : (item.body || "");
  elements.bodyLabel.textContent = project ? "提示词正文" : "英文原文";
  renderTags(project ? [item.topic] : (item.tags || []));

  elements.projectFields.classList.toggle("hidden", !project);
  elements.translationPanel.classList.toggle("hidden", project || !state.showZh);
  if (project) {
    elements.useCase.textContent = item.use_case || "待补充";
    elements.inputTemplate.textContent = item.input_template || "待填资料由任务实际情况决定。";
    elements.expectedOutput.textContent = item.expected_output || "待补充";
    elements.qualityChecks.textContent = item.quality_checks || "待补充";
  } else {
    elements.detailZhTitle.textContent = item.zh_title || "暂无中文标题";
    elements.detailZhSummary.textContent = item.zh_summary || "暂无中文摘要";
    elements.detailTranslationMeta.textContent = item.translation_source ? `中文辅助来源：${item.translation_source}` : "中文辅助来源：本地规则";
  }
}

async function savePersonal(overrides = {}) {
  if (!state.selectedItem) return;
  const favorite = Object.hasOwn(overrides, "favorite") ? overrides.favorite : Boolean(state.selectedItem.favorite);
  const payload = { favorite, rating: elements.rating.value, user_notes: elements.notes.value };
  const endpoint = state.mode === "project" ? "/api/project-prompts" : "/api/assets";
  await request(`${endpoint}/${encodeURIComponent(state.selectedKey)}/personal`, { method: "POST", body: JSON.stringify(payload) });
  elements.saveStatus.textContent = "已保存";
  setTimeout(() => { elements.saveStatus.textContent = ""; }, 1400);
  await selectItem(state.selectedKey);
}

async function copyPrompt() {
  if (!state.selectedItem) return;
  const content = state.mode === "project"
    ? `${state.selectedItem.prompt_body || ""}\n\n【待填资料】\n${state.selectedItem.input_template || ""}`
    : (state.selectedItem.body || "");
  await navigator.clipboard.writeText(content);
  elements.copyButton.textContent = "已复制";
  setTimeout(() => { elements.copyButton.textContent = "复制提示词"; }, 1200);
}

function updateModeChrome() {
  const project = state.mode === "project";
  elements.projectFilters.classList.toggle("hidden", !project);
  elements.assetFilters.classList.toggle("hidden", project);
  elements.showZhRow.classList.toggle("hidden", project);
  elements.resultLabel.textContent = project ? "张项目卡" : "条原始资产";
  elements.listEyebrow.textContent = project ? "PROJECT LIBRARY" : "MYSHELF ASSETS";
  elements.listTitle.textContent = project ? "项目专用提示词" : "原始素材";
}

async function switchMode(mode) {
  const modeVersion = ++state.modeRequestVersion;
  state.facetRequestVersion += 1;
  state.listRequestVersion += 1;
  state.detailRequestVersion += 1;
  state.mode = mode;
  state.selectedKey = null;
  state.selectedItem = null;
  updateModeChrome();
  await loadFacets();
  if (modeVersion !== state.modeRequestVersion || mode !== state.mode) return;
  await loadItems();
}

function refreshAfterFilter() {
  state.listRequestVersion += 1;
  state.detailRequestVersion += 1;
  state.selectedKey = null;
  state.selectedItem = null;
  return loadItems();
}

elements.search.addEventListener("input", debounce(() => {
  state.q = elements.search.value.trim();
  runPostBoot(refreshAfterFilter);
}));
elements.clearSearch.addEventListener("click", () => {
  elements.search.value = "";
  state.q = "";
  runPostBoot(refreshAfterFilter);
});
elements.topic.addEventListener("change", () => {
  state.topic = elements.topic.value;
  runPostBoot(refreshAfterFilter);
});
elements.type.addEventListener("change", () => {
  state.type = elements.type.value;
  runPostBoot(refreshAfterFilter);
});
elements.version.addEventListener("change", () => {
  state.version = elements.version.value;
  runPostBoot(refreshAfterFilter);
});
elements.category.addEventListener("change", () => {
  state.category = elements.category.value;
  runPostBoot(refreshAfterFilter);
});
elements.favoriteOnly.addEventListener("change", () => {
  state.favorite = elements.favoriteOnly.checked;
  runPostBoot(refreshAfterFilter);
});
elements.showZh.addEventListener("change", () => { state.showZh = elements.showZh.checked; renderList(state.listItems); if (state.selectedItem) renderDetail(state.selectedItem); });
elements.reload.addEventListener("click", () => runPostBoot(async () => { await loadFacets(); await loadItems(false); }));
elements.favoriteButton.addEventListener("click", () => runPostBoot(() => savePersonal({ favorite: !state.selectedItem?.favorite })));
elements.copyButton.addEventListener("click", () => runPostBoot(copyPrompt));
elements.save.addEventListener("click", () => runPostBoot(savePersonal));
document.querySelectorAll('input[name="libraryMode"]').forEach((input) => input.addEventListener("change", () => runPostBoot(() => switchMode(input.value))));

async function boot() {
  try { updateModeChrome(); await loadFacets(); await loadItems(); }
  catch (error) {
    elements.list.replaceChildren(node("div", undefined, "empty-state"));
    elements.list.firstElementChild.append(node("h2", "加载失败"), node("p", error.message));
  }
}

boot();
