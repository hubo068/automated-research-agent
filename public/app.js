const icons = {
  brand: '<path d="M8 3h8M10 3v6l-5 8a2.5 2.5 0 0 0 2 4h10a2.5 2.5 0 0 0 2-4l-5-8V3M8.5 14h7M10 17h.01M14 17h.01"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  chevron: '<path d="m9 18 6-6-6-6"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  play: '<path d="m8 5 12 7-12 7z"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
  download: '<path d="M12 3v12m-4-4 4 4 4-4M5 16v4h14v-4"/>',
  upload: '<path d="M12 16V4m-4 4 4-4 4 4M5 16v4h14v-4"/>',
  settings: '<path d="M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z"/><path d="M4.5 8.1 3.7 9.5l1.6 2.5-1.6 2.5.8 1.4 3-.1 1.5.8 1.5 2.7h2.8l1.5-2.7 1.5-.8 3 .1.8-1.4-1.6-2.5 1.6-2.5-.8-1.4-3 .1-1.5-.8-1.5-2.7h-2.8L9 7.4l-1.5.8z"/>',
  activity: '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
  decision: '<path d="M12 3 2.5 20h19zM12 9v4m0 3.3v.2"/>',
  complete: '<circle cx="12" cy="12" r="8.5"/><path d="m8.5 12 2.5 2.5 4.5-5"/>',
  chart: '<path d="M4 4v16h16M7 15l4-5 3 2 5-6"/>',
  terminal: '<rect x="3.5" y="5" width="17" height="14" rx="2"/><path d="m7 9 3 3-3 3m5 0h5"/>',
  spark: '<path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z"/>',
  chat: '<path d="M6 19v-3H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-8l-5 3zM7 8h10m-10 4h6"/>',
  files: '<path d="M7 4h8l4 4v12H7zM15 4v5h4M10 12h6m-6 4h6M4 16V7"/>',
  plan: '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8 9h.01m0 3h.01m0 3h.01m3-6h5m-5 3h5m-5 3h5"/>',
  pause: '<path d="M9 5v14m6-14v14"/>',
  user: '<circle cx="12" cy="8" r="3"/><path d="M5 20v-2a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v2"/>',
  users: '<circle cx="9" cy="8" r="3"/><path d="M3 20v-2a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v2m1-15a3 3 0 0 1 0 6m1 3a4 4 0 0 1 4 4v2"/>',
  up: '<path d="M12 20V4m-5 5 5-5 5 5"/>',
  down: '<path d="M12 4v16m-5-5 5 5 5-5"/>',
  trash: '<path d="M4 7h16m-13 0 1 13h8l1-13M9 7V4h6v3m-5 4v5m4-5v5"/>',
  pencil: '<path d="m13 6 5 5M4 20l4.5-1 11-11a1.4 1.4 0 0 0 0-2l-1.5-1.5a1.4 1.4 0 0 0-2 0l-11 11L4 20Z"/>',
  logout: '<path d="M10 5H5v14h5m3-11 4 4-4 4m-4-4h12"/>',
  refresh: '<path d="M20 7v5h-5m5 0a8 8 0 1 0-2.4 5.7"/>',
  lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
};

const statusLabels = { queued: '排队中', planning: '规划中', running: '实验中', decision: '待决策', direction: '待选研究点', guided_error: '研究已暂停', completed: '已完成', stopped: '已停止', failed: '失败' };
const modeLabels = { demo: '演示数据', local: '本机运行', ssh: '远程 SSH' };
const activeStatuses = ['queued', 'planning', 'running'];
const connectionStatusLabels = { unconfigured: '未配置', checking: '检查中', connected: '已连通', attention: '需检查', failed: '连接失败', unknown: '待检查' };
const aiServiceDialogIds = ['ai-service-dialog', 'delete-ai-service-dialog', 'task-ai-service-dialog'];
const evaluationLabels = { metrics: '实验指标评估', open: '开放式探索', literature: '文献结果比较' };
const journalLabels = { unlooked: '待查找', searching: '查找中', verified: '已核验', needs_review: '需人工核验', error: '查找失败' };
const profileFields = ['titleEnglish', 'baseline', 'dataset', 'protocol', 'hypotheses', 'constraints', 'authors', 'affiliations', 'correspondingEmail', 'availability', 'ethics', 'funding', 'conflicts', 'figureNotes'];
const authorshipProfileFields = new Set(['authors', 'affiliations', 'correspondingEmail']);
const researcherFields = ['name', 'title', 'email', 'organization', 'organizationAddress', 'orcid'];
const $ = (id) => document.getElementById(id);
const sidebarViewport = window.matchMedia('(max-width: 620px)');
const sidebarPreferenceKey = 'research-platform-sidebar-collapsed';
const decisionChatWidthKey = 'research-platform-decision-chat-width';
const decisionChatSplitViewport = window.matchMedia('(min-width: 1080px)');
const researchFormBody = document.querySelector('#task-form .research-form-body');
const researchNavItems = Array.from(document.querySelectorAll('#task-form .research-nav [data-section]'), button => ({
  button, section: $(button.dataset.section),
}));
const view = { tasks: [], taskScope: 'active', taskSelections: {}, settings: {}, connections: {}, current: null, detail: null, activeCount: 0, initialized: false, online: null };
const session = { checking: true, unavailable: false, configured: false, authenticated: false, username: '', role: '', features: {} };
const sections = new Map();
const scrollPaused = new Set();
const selectedSeries = new Map();
const guidedChoiceDrafts = new Map();
const experimentStageSelections = new Map();
const githubLookups = new Map();
const guidedRecoveryState = new Map();
const aiServiceChecks = new Map();
const decisionChats = new Map();
const busy = new Set();
const gpuEditableStatuses = ['queued', 'direction', 'stopped', 'guided_error', 'decision'];
const enqueueTimeoutMs = 15000;
const decisionChatTimeoutMs = 195000;
const resultAnalysisMessage = '请根据本轮实验证据详细分析观测结果、结论边界和局限，并按优先级建议下一轮验证。';
const paperFileLimit = 8 * 1024 * 1024;
const paperSourceLimit = 6;
let guidedFiles = [];
let paperDragDepth = 0;
const timeFormat = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
const auditTimeFormat = new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
const numberFormat = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 5 });
let pollTimer;
let requestSequence = 0;
let toastTimer;
let authEpoch = 0;
let statusEpoch = 0;
let directoryState = null;
let authorEditor = null;
let auditLogState = null;
let decisionChatEditor = null;
let decisionChatWidth = null;

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (character) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[character]);
}

function svg(name) {
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name] || ''}</svg>`;
}

function icon(name, classes = '') {
  return `<span data-icon="${name}" class="${classes}">${svg(name)}</span>`;
}

function setSection(id, html) {
  if (sections.get(id) === html) return false;
  const container = $(id);
  if (!container) return false;
  const previous = document.activeElement;
  const focused = container.contains(previous) ? previous.dataset : {};
  const focusedId = container.contains(previous) ? previous.id : '';
  container.innerHTML = html;
  sections.set(id, html);
  if (focused.action) {
    const replacement = [...container.querySelectorAll('[data-action]')].find((entry) => entry.dataset.action === focused.action && entry.dataset.id === focused.id && entry.dataset.option === focused.option);
    replacement?.focus({ preventScroll: true });
  } else if (focusedId) {
    $(focusedId)?.focus({ preventScroll: true });
  }
  return true;
}

function asNumber(value) {
  if (value === null || value === undefined || value === '') return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function timeLabel(value) {
  const date = new Date(value || '');
  return Number.isNaN(date.getTime()) ? '' : timeFormat.format(date);
}

function numberLabel(value) {
  return numberFormat.format(value);
}

function showToast(message, error = false) {
  const toast = $('toast');
  toast.textContent = message;
  toast.classList.toggle('error', error);
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.hidden = true; }, error ? 8000 : 3800);
}

async function request(path, data, needsSession = true, timeoutMs = 0) {
  const epoch = authEpoch;
  const options = data === undefined ? { cache: 'no-store' } : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
  };
  const controller = timeoutMs ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
  if (controller) options.signal = controller.signal;
  let response;
  let payload;
  try {
    response = await fetch(path, options);
    payload = await response.json().catch(() => ({}));
    if (controller?.signal.aborted) throw new Error('request timed out');
  } catch (error) {
    if (!controller?.signal.aborted) throw error;
    const timeout = new Error('平台请求超时，结果暂未确认。请先刷新任务状态再试。');
    timeout.timedOut = true;
    throw timeout;
  } finally {
    if (timer !== null) clearTimeout(timer);
  }
  if (needsSession && epoch !== authEpoch) throw new Error('平台会话已更新。');
  if (needsSession && response.status === 401 && session.authenticated) {
    applySession({ configured: true, authenticated: false });
    void checkSession();
  }
  if (response.status === 404 && (!payload.error || /^找不到此(?:操作|资源)。?$/.test(payload.error))
      && (path === '/api/researchers' || path.startsWith('/api/researchers/') || path.endsWith('/authors'))) {
    throw new Error('当前后台尚未加载研究者功能，请重启自动化科研平台后再试。');
  }
  if (!response.ok) {
    const error = new Error(payload.error || `请求失败（${response.status}）`);
    error.status = response.status;
    throw error;
  }
  return payload;
}

function syncSidebarToggle() {
  const classes = document.body.classList;
  const open = sidebarViewport.matches ? classes.contains('sidebar-open') : !classes.contains('sidebar-collapsed');
  const toggle = $('toggle-sidebar');
  toggle.setAttribute('aria-expanded', String(open));
  toggle.title = open ? '收起任务栏' : '展开任务栏';
  toggle.setAttribute('aria-label', toggle.title);
}

function setMobileSidebar(open) {
  const classes = document.body.classList;
  const sidebar = $('task-sidebar');
  const restoreFocus = classes.contains('sidebar-open') && !open && sidebar.contains(document.activeElement);
  classes.toggle('sidebar-open', open);
  syncSidebarToggle();
  if (open) {
    const entry = sidebar.querySelector('[aria-current="true"]') || sidebar.querySelector('button');
    entry.focus({ preventScroll: true });
  } else if (restoreFocus) {
    $('toggle-sidebar').focus({ preventScroll: true });
  }
}

function toggleTaskSidebar() {
  const classes = document.body.classList;
  if (sidebarViewport.matches) {
    setMobileSidebar(!classes.contains('sidebar-open'));
    return;
  }
  const collapsed = classes.toggle('sidebar-collapsed');
  try {
    localStorage.setItem(sidebarPreferenceKey, String(collapsed));
  } catch {
    // The current tab can still toggle the sidebar when browser storage is unavailable.
  }
  syncSidebarToggle();
  if (view.detail) drawChart(view.detail);
}

function resetWorkspace() {
  clearTimeout(pollTimer);
  clearTimeout(toastTimer);
  requestSequence += 1;
  Object.assign(view, { tasks: [], taskScope: 'active', taskSelections: {}, settings: {}, connections: {}, current: null, detail: null, activeCount: 0, initialized: false, online: null });
  sections.clear();
  scrollPaused.clear();
  selectedSeries.clear();
  guidedChoiceDrafts.clear();
  experimentStageSelections.clear();
  githubLookups.clear();
  guidedRecoveryState.clear();
  aiServiceChecks.clear();
  closeTaskDecisionChat();
  renderDecisionChatLauncher(null);
  decisionChats.clear();
  busy.clear();
  closeTopDisclosures();
  for (const id of ['task-list', 'stats', 'workspace', 'service-connections', 'researcher-list',
    'author-candidates', 'author-order', 'corresponding-researcher', 'ai-services-list', 'github-status', 'gpu-inventory-list']) $(id).replaceChildren();
  for (const dialog of document.querySelectorAll('dialog[open]')) dialog.close();
  for (const id of ['task-form', 'settings-form', 'journal-form', 'benchmarks-form', 'guided-evaluation-form', 'profile-form', 'reproduction-form',
    'researcher-form', 'researcher-delete-form', 'authors-form', 'ai-service-form', 'delete-ai-service-form', 'task-ai-service-form', 'task-gpu-form', 'task-delete-form', 'experiment-intervention-form']) {
    const form = $(id);
    form.reset();
    form.removeAttribute('data-task-id');
    form.removeAttribute('data-researcher-id');
    form.removeAttribute('data-service-id');
    if (aiServiceDialogIds.includes(form.closest('dialog')?.id)) {
      form.removeAttribute('aria-busy');
      for (const button of form.querySelectorAll('button')) button.disabled = false;
    }
  }
  directoryState = null;
  authorEditor = null;
  clearAuditLog();
  announceGuidedActivity('');
  $('researcher-delete-name').textContent = '';
  $('task-delete-name').textContent = '';
  $('task-delete-path').textContent = '';
  delete $('task-delete-form').dataset.projectPath;
  $('authors-task-name').textContent = '';
  $('delete-ai-service-name').textContent = '';
  $('task-ai-service-title-detail').textContent = '';
  $('task-gpu-name').textContent = '';
  for (const id of ['task-form', 'task-gpu-form']) {
    const select = $(id).elements.gpuDevice;
    select.replaceChildren();
    delete select.dataset.options;
  }
  $('settings-form').querySelector('[type="submit"]').disabled = false;
  for (const id of ['task-form', 'task-ai-service-form']) {
    const select = $(id).elements.aiServiceId;
    select.replaceChildren();
    delete select.dataset.options;
  }
  resetTaskRows();
  for (const id of ['guided-metric-editor', 'guided-literature-editor']) $(id).querySelector('[data-rows]').replaceChildren();
  setTaskFormPending(false);
  $('benchmarks-form').querySelector('[data-rows]').replaceChildren();
  $('profile-fields').replaceChildren();
  $('draft-content').value = '';
  $('draft-subtitle').textContent = '';
  $('draft-dialog').removeAttribute('data-task-name');
  $('breadcrumb-current').textContent = '研究总览';
  $('task-count').textContent = '0';
  $('queue-status').textContent = '';
  $('toast').hidden = true;
  $('toast').textContent = '';
  setMobileSidebar(false);
}

function renderSession() {
  $('platform-shell').hidden = !session.authenticated;
  $('auth-view').hidden = session.authenticated;
  const account = $('account-name');
  account.textContent = session.username;
  account.title = session.username;
  account.parentElement.setAttribute('aria-label', session.role === 'admin' ? '管理员 ' + session.username : session.username);
  if (session.authenticated) return;

  $('auth-form').hidden = session.checking || session.unavailable;
  $('auth-submit').disabled = session.checking || session.unavailable;
  $('auth-retry').hidden = !session.unavailable;
  if (session.checking || session.unavailable) {
    $('auth-title').textContent = '准备登录';
    $('auth-help').textContent = session.unavailable ? '暂时无法连接平台，请重试。' : '正在检查平台连接。';
    return;
  }

  const firstRun = !session.configured;
  const form = $('auth-form');
  $('auth-title').textContent = firstRun ? '设置管理员账号' : '登录平台';
  $('auth-help').textContent = firstRun ? '首次使用请设置用户名和至少 8 位的密码。' : '使用平台账号进入研究工作区。';
  $('auth-submit').textContent = firstRun ? '创建账号并登录' : '登录';
  $('auth-confirm-field').hidden = !firstRun;
  form.elements.confirmation.required = firstRun;
  form.elements.password.autocomplete = firstRun ? 'new-password' : 'current-password';
  form.elements.username.minLength = firstRun ? 2 : 0;
  form.elements.password.minLength = firstRun ? 8 : 0;
}

function applySession(result) {
  const wasAuthenticated = session.authenticated;
  const authenticated = result.authenticated === true;
  const username = authenticated ? result.username || '' : '';
  if (wasAuthenticated !== authenticated || session.username !== username) authEpoch += 1;
  Object.assign(session, {
    checking: false, unavailable: false, configured: result.configured === true,
    authenticated, username, role: authenticated ? result.role || '' : '',
    features: result.features || (authenticated ? session.features : {}),
  });
  if (wasAuthenticated && !authenticated) resetWorkspace();
  $('auth-form').reset();
  $('auth-error').hidden = true;
  renderSession();
  if (authenticated && !wasAuthenticated) {
    render();
    void refresh();
  } else if (!authenticated) {
    $('auth-form').elements.username.focus({ preventScroll: true });
  }
}

async function checkSession() {
  const status = ++statusEpoch;
  session.checking = true;
  session.unavailable = false;
  renderSession();
  try {
    const result = await request('/api/auth/status', undefined, false);
    if (status === statusEpoch) applySession(result);
  } catch {
    if (status !== statusEpoch) return;
    session.checking = false;
    session.unavailable = true;
    renderSession();
  }
}

async function logout() {
  if (!session.authenticated) return;
  const button = $('logout-button');
  button.disabled = true;
  try {
    const result = await request('/api/auth/logout', {}, false);
    applySession({ configured: true, ...result, authenticated: false });
  } finally {
    button.disabled = false;
  }
}

function tasksInScope(scope) {
  return view.tasks.filter((task) => Boolean(task.archivedAt) === (scope === 'archived'));
}

async function openTaskScope(scope) {
  if (!session.features.taskLifecycle || scope === view.taskScope || !['active', 'archived'].includes(scope)) return;
  view.taskSelections[view.taskScope] = view.current;
  view.taskScope = scope;
  const tasks = tasksInScope(scope);
  view.detail = tasks.find((task) => task.id === view.taskSelections[scope]) || tasks[0] || null;
  view.current = view.detail?.id || null;
  render();
  await refresh();
}

function selectCreatedTask(taskId) {
  if (view.taskScope === 'archived') view.taskSelections.archived = view.current;
  view.taskScope = 'active';
  view.current = taskId;
}

async function refresh() {
  if (!session.authenticated) return;
  const sequence = ++requestSequence;
  const desired = view.current;
  try {
    const suffix = desired ? `?taskId=${encodeURIComponent(desired)}` : '';
    const data = await request(`/api/state${suffix}`, undefined, true, enqueueTimeoutMs);
    if (sequence !== requestSequence) return;
    view.tasks = Array.isArray(data.tasks) ? data.tasks : [];
    view.settings = data.settings || {};
    view.connections = data.connections || {};
    view.activeCount = data.activeCount;
    view.initialized = true;
    view.online = true;
    const scoped = tasksInScope(view.taskScope);
    const related = scoped.find((task) => task.id === desired);
    if (!related && scoped.length) {
      view.current = scoped[0].id;
      view.detail = scoped[0];
      render();
      await refresh();
      return;
    }
    view.current = related?.id || null;
    view.detail = related || null;
    if (related && (guidedRecoveryState.get(related.id)?.acknowledged || !guidedRecoveryStage(related))) {
      guidedRecoveryState.delete(related.id);
    }
    render();
  } catch (error) {
    if (sequence !== requestSequence) return;
    view.online = false;
    render();
  } finally {
    if (sequence === requestSequence && session.authenticated) {
      clearTimeout(pollTimer);
      pollTimer = setTimeout(refresh, 1200);
    }
  }
}

function render() {
  renderConnections();
  renderDecisionChat(view.detail);
  renderDecisionChatLauncher(view.detail);
  if ($('settings-dialog').open) {
    renderAiServiceSettings();
    renderGithubSettings();
    syncCodeSpace();
  }
  if ($('task-dialog').open) {
    syncNewTaskAiService();
    syncNewTaskGpu();
  }
  const taskScope = $('task-scope');
  taskScope.hidden = !session.features.taskLifecycle;
  for (const button of taskScope.querySelectorAll('button')) {
    button.setAttribute('aria-pressed', String(button.dataset.option === view.taskScope));
  }
  const active = tasksInScope('active');
  const archived = view.taskScope === 'archived';
  const scoped = archived ? tasksInScope('archived') : active;
  $('task-count').textContent = scoped.length;
  const queue = $('queue-status');
  const queued = active.filter((task) => task.status === 'queued').length;
  queue.hidden = !view.initialized;
  queue.textContent = `并行 ${view.activeCount || 0}/${view.settings.maxParallel || 1} · 排队 ${queued}`;
  $('breadcrumb-current').textContent = view.detail?.title || (archived ? '已归档' : '研究总览');
  setSection('task-list', scoped.length ? scoped.map((task) => {
    const current = task.id === view.current;
    const status = statusLabels[task.status] || task.status;
    return `<button type="button" class="task-link" data-action="select" data-id="${esc(task.id)}" data-status="${esc(task.status)}" aria-current="${current}"><span class="status-dot"></span><span class="task-link-name" title="${esc(task.title)}">${esc(task.title)}</span><span class="task-link-status">${esc(status)}</span></button>`;
  }).join('') : `<p class="task-list-empty">${archived ? '暂无已归档任务' : '暂无未归档任务'}</p>`);

  const stats = [
    ['进行中', active.filter((task) => ['planning', 'running'].includes(task.status)).length, 'activity'],
    ['待决策', active.filter((task) => ['decision', 'direction'].includes(task.status)).length, 'decision'],
    ['已完成', active.filter((task) => task.status === 'completed').length, 'complete'],
  ];
  setSection('stats', stats.map(([label, value, symbol]) => `<article class="stat"><div><strong class="stat-value">${value}</strong><span class="stat-label">${label}</span></div>${icon(symbol, 'stat-icon')}</article>`).join(''));

  if (!view.detail) {
    announceGuidedActivity('');
    if (archived) {
      setSection('workspace', `<section class="panel empty-project">${icon('files', 'empty-icon')}<h2>暂无已归档任务</h2><button class="button secondary" type="button" data-action="task-scope" data-option="active">查看未归档任务</button></section>`);
      return;
    }
    const message = view.initialized ? '提供参考文献生成研究方向，或手动配置实验。' : '正在读取研究任务。';
    setSection('workspace', `<section class="panel empty-project">${icon('brand', 'empty-icon')}<h2>${view.initialized ? '开始一项研究' : '连接自动化科研平台'}</h2><p>${message}</p>${view.initialized ? `<div class="actions"><button class="button primary" type="button" data-action="new">${icon('plus')}新建研究</button><button class="button secondary" type="button" data-action="demo">${icon('play')}体验演示</button></div>` : ''}</section>`);
    return;
  }

  const task = view.detail;
  const workbench = usesExperimentWorkspace(task);
  const frame = workbench
    ? `<section id="hero-slot" data-task="${esc(task.id)}"></section><div id="experiment-navigation-slot"></div><div id="protocol-slot"></div><div id="decision-slot"></div><div id="guided-slot"></div><div class="experiment-run-details" id="experiment-run-details"><div id="execution-plan-slot"></div><div id="result-slot"></div><div id="chart-slot"></div></div><div id="log-slot"></div><details class="experiment-records"><summary>研究资料与稿件</summary><div class="details"><div class="details-column"><div id="summary-slot"></div><div id="evaluation-slot"></div><div id="plan-slot"></div></div><div class="details-column"><div id="journal-slot"></div><div id="package-slot"></div><div id="reference-slot"></div></div></div></details>`
    : `<section id="hero-slot" data-task="${esc(task.id)}"></section><div id="reproduction-slot"></div><div id="protocol-slot"></div><div id="decision-slot"></div><div id="execution-plan-slot"></div><div id="result-slot"></div><div id="guided-slot"></div><div class="details"><div class="details-column"><div id="chart-slot"></div><div id="evaluation-slot"></div><div id="log-slot"></div></div><div class="details-column"><div id="summary-slot"></div><div id="journal-slot"></div><div id="package-slot"></div><div id="plan-slot"></div><div id="reference-slot"></div></div></div>`;
  if (setSection('workspace', frame)) {
    for (const key of ['hero-slot', 'experiment-navigation-slot', 'reproduction-slot', 'protocol-slot', 'decision-slot', 'execution-plan-slot', 'result-slot', 'guided-slot', 'chart-slot', 'evaluation-slot', 'log-slot', 'summary-slot', 'journal-slot', 'package-slot', 'plan-slot', 'reference-slot']) sections.delete(key);
  }
  if (workbench) $('experiment-run-details').hidden = selectedExperimentStage(task) !== 'runtime';
  renderHero(task);
  renderReproduction(task);
  if (renderProtocol(task)) setSection('decision-slot', '');
  else renderDecision(task);
  renderExecutionPlan(task);
  renderExperimentResult(task);
  renderGuided(task);
  renderChart(task);
  renderEvaluation(task);
  renderLogs(task);
  setSection('summary-slot', panel('实时总结', 'spark', `<p class="summary-copy">${esc(task.summary || '等待第一批实验记录。')}</p>`, task.updatedAt ? `<span class="short-info">${esc(timeLabel(task.updatedAt))}</span>` : ''));
  renderPlan(task);
  renderReferences(task);
  renderJournal(task);
  renderPackage(task);
}

function closeTopDisclosures(except = null) {
  for (const panel of document.querySelectorAll('.top-disclosure[open]')) {
    if (!panel.contains(except)) panel.open = false;
  }
}

function renderConnections() {
  const local = view.online ? { label: '本地服务', status: 'connected', stateLabel: '已连接' }
    : view.online === false ? { label: '本地服务', status: 'failed', stateLabel: '重连中' }
      : { label: '本地服务', status: 'checking', stateLabel: '连接中' };
  const remote = [['ssh', '实验服务器'], ['ai', '大模型 API']].map(([key, label]) => {
    const connection = view.connections[key] || {};
    const status = Object.hasOwn(connectionStatusLabels, connection.status) ? connection.status : 'unknown';
    return { label, status, stateLabel: connectionStatusLabels[status], message: connection.message, checkedAt: connection.checkedAt };
  });
  const checking = busy.has('connections');
  const alerts = remote.filter((row) => ['attention', 'failed'].includes(row.status));
  const caption = local.status === 'failed' ? '本地服务重连中'
    : alerts.length ? `${alerts.map((row) => row.label).join('、')}待检查` : '连接状态';
  const trigger = $('connection-menu-toggle');
  trigger.title = caption;
  trigger.dataset.health = local.status !== 'connected' ? local.status
    : alerts.length ? 'attention' : checking || remote.some((row) => row.status === 'checking') ? 'checking' : 'connected';
  const summary = $('connection-summary-text');
  if (summary.textContent !== caption) summary.textContent = caption;

  const rows = [local, ...remote].map((row) => {
    const checkedAt = timeLabel(row.checkedAt);
    const notes = [row.message, checkedAt && `上次检查 ${checkedAt}`].filter(Boolean).join(' · ');
    return `<li class="service-connection"><div class="service-line"><span class="service-name">${esc(row.label)}</span><span class="service-state" data-health="${row.status}"><span class="status-dot" aria-hidden="true"></span>${esc(row.stateLabel)}</span></div>${notes ? `<p>${esc(notes)}</p>` : ''}</li>`;
  }).join('');
  setSection('service-connections', rows);
  $('refresh-connections').disabled = checking;
  $('refresh-connections-label').textContent = checking ? '正在检查…' : '重新检查';
}

async function checkConnections() {
  if (busy.has('connections')) return;
  const epoch = authEpoch;
  busy.add('connections');
  renderConnections();
  try {
    const result = await request('/api/connections/check', {}, true, enqueueTimeoutMs);
    if (epoch === authEpoch && result?.connections) view.connections = result.connections;
  } finally {
    if (epoch === authEpoch && session.authenticated) {
      await refresh();
      if (epoch === authEpoch) {
        busy.delete('connections');
        renderConnections();
      }
    }
  }
}

function panel(title, symbol, content, action = '') {
  return `<section class="panel"><header class="panel-head"><div>${icon(symbol)}<h3>${title}</h3></div>${action}</header><div class="panel-content">${content}</div></section>`;
}

function taskLifecycleActions(task) {
  if (!session.features.taskLifecycle || task.canManageLifecycle !== true) return '';
  const disabled = busy.has('task-lifecycle') ? ' disabled' : '';
  const remove = `<button type="button" class="button secondary task-delete-action" data-action="delete-task" aria-haspopup="dialog"${disabled}>永久删除</button>`;
  if (task.archivedAt) {
    return `<button type="button" class="button secondary" data-action="restore-task"${disabled}>恢复任务</button>${remove}`;
  }
  const open = $('hero-slot')?.querySelector('.task-lifecycle-menu')?.open ? ' open' : '';
  return `<details class="task-lifecycle-menu"${open}><summary id="task-management-toggle" class="button secondary">管理任务</summary><div class="task-lifecycle-actions"><button type="button" class="button secondary" data-action="archive-task"${disabled}>归档任务</button>${remove}</div></details>`;
}

function renderHero(task) {
  const archived = Boolean(task.archivedAt);
  const status = statusLabels[task.status] || task.status;
  const progress = asNumber(task.progress);
  const percent = progress === null ? null : Math.round(Math.max(0, Math.min(progress, 100)));
  const active = !archived && (activeStatuses.includes(task.status) || ['decision', 'direction', 'guided_error'].includes(task.status));
  const indefinite = !archived && activeStatuses.includes(task.status) && percent === null;
  const progressText = percent === null ? (active ? '等待进度值' : '—') : `${percent}%`;
  const draftLabel = task.draft ? '查看草稿' : '论文草稿';
  const draftButton = task.draft || (!archived && task.status === 'completed') ? `<button type="button" class="button secondary" data-action="draft" ${busy.has('draft') ? 'disabled' : ''}>${icon('files')}${draftLabel}</button>` : '';
  const submission = packageResult(task);
  let packageButton = '';
  if (task.status === 'completed') {
    packageButton = submission?.ready
      ? packageDownloadLink(task, submission, 'primary')
      : !archived ? `<button type="button" class="button primary" data-action="package" ${busy.has('package') ? 'disabled' : ''}>${icon('files')}${busy.has('package') ? '正在构建…' : '构建投稿包'}</button>` : '';
  }
  const stopButton = active ? `<button type="button" class="button secondary" data-action="stop" ${busy.has('stop') ? 'disabled' : ''}>${icon('stop')}停止</button>` : '';
  const budget = asNumber(task.budgetMinutes);
  const budgetLabel = budget === null ? '' : `<span class="badge">每轮实验预算 ${numberLabel(budget)} 分钟</span>`;
  const logButton = `<button type="button" class="button secondary" data-action="audit-log">${icon('terminal')}研究日志</button>`;
  const serviceBadge = taskAiServiceBadge(task);
  const gpuBadge = taskGpuBadge(task);
  const archivedBadge = archived ? '<span class="badge badge-archived">已归档</span>' : '';
  setSection('hero-slot', `<article class="panel hero"><div class="hero-top"><div><div class="badge-row">${archivedBadge}<span class="badge badge-${esc(task.status)}"><span class="status-dot"></span>${esc(status)}</span><span class="badge">${esc(modeLabels[task.mode] || task.mode)}</span>${budgetLabel}${serviceBadge}${gpuBadge}</div><h2>${esc(task.title)}</h2><p class="hero-goal">${esc(task.goal)}</p></div><div class="hero-actions">${packageButton}${draftButton}${logButton}${stopButton}${taskLifecycleActions(task)}</div></div><div class="hero-progress"><div class="progress-label"><span>${esc(task.phase || '研究进度')}</span><span class="progress-value">${progressText}</span></div><div class="progress-track${indefinite ? ' indeterminate' : ''}" role="progressbar" aria-label="研究进度" ${percent === null ? '' : `aria-valuenow="${percent}"`}><span class="progress-fill" ${indefinite ? '' : `style="width:${percent || 0}%"`}></span></div></div></article>`);
}

function renderProtocol(task) {
  const g = task.guided;
  const state = g?.experimentProtocol;
  const manage = g?.canManageProtocol && !task.archivedAt;
  const pending = g?.protocolPending && !task.archivedAt && ['decision', 'guided_error'].includes(task.status);
  const refreshButton = manage ? `<button type="button" class="button secondary" data-action="prepare-protocol">${state ? '重新补全协议' : '补全实验协议'}</button>` : '';
  if (!pending) {
    const frozen = state?.status === 'frozen';
    const entries = frozen ? [...Object.entries(state.parameters), ...Object.entries(state.models)] : [];
    const summary = frozen ? `<details class="protocol-summary"><summary>实验协议 · ${g.protocolCurrent ? '已冻结' : '需复核'} · ${esc(state.hash.slice(0, 12))}</summary>
      <dl>${entries.map(([key, value]) => `<dt>${esc(key)}</dt><dd>${esc(typeof value === 'string' ? value : JSON.stringify(value))}</dd>`).join('')}</dl>
      <p>确认时间 ${esc(timeLabel(state.confirmedAt))} · 修改协议后须重新审核代码。</p>${refreshButton}</details>` : '';
    setSection('protocol-slot', summary);
    return false;
  }
  if (!manage && g.stage !== 'protocol_review') {
    setSection('protocol-slot', '');
    return false;
  }
  if (state?.status !== 'review' || !g.protocolCurrent) {
    const labels = guidedList(g.inputRequirements?.requirements).filter(r => ['protocol', 'model'].includes(r.role)
      && (!r.routeId || r.routeId === g.evaluationRoute?.id)).map(r => r.label);
    setSection('protocol-slot', `<section class="decision-panel"><h3>${icon('plan')}实验协议待核对</h3>
      <p>${state ? '研究条件或待确认项已变化，原有决定已保留供复核。' : 'Agent 将核对旧任务的配置、文献依据和模型别名。待核对项包括'}
      ${esc(labels.join('、'))}</p><div>${refreshButton}</div></section>`);
    return true;
  }
  const fields = state.rows.map((row, index) => `<div class="protocol-field">
    <label for="protocol-${index}">${esc(row.title)} <code>${esc(row.key)}</code></label>
    <p>${esc(row.detail)}</p>
    <textarea id="protocol-${index}" required maxlength="2000" rows="3" data-protocol-field="${esc(row.key)}" placeholder="请输入确认值或具体的执行规则">${esc(row.draftValue ?? row.value)}</textarea>
    <small>${esc(row.source)}${row.quote ? ' · “' + esc(row.quote) + '”' : ''}</small><p>${esc(row.impact)}</p>
  </div>`).join('');
  const models = state.bindings.map((row, slot) => `<div class="protocol-field protocol-model" data-protocol-model="${esc(row.alias)}">
    <strong>模型别名 · ${esc(row.alias)}</strong><p>${esc(row.detail)}</p>
    ${row.interfaceLabel ? `<p>确认后核验 · ${esc(row.interfaceLabel)}</p>` : ''}
    <div class="model-suggestions">${guidedList(row.recommendations).map((item, index) => `
      <article class="model-suggestion">
        <strong>${index === 0 ? '首选' : '候选 ' + (index + 1)} · ${esc(item.repoId)}</strong>
        <code title="${esc(item.revision)}">${esc(item.revision || '版本待核实')}</code>
        <small>${esc(item.sources.join(' · '))}</small>
        <p>${esc(item.verification)}${item.local ? '，优先复用' : ''}</p>
        ${item.reason ? `<p>Agent 建议 · ${esc(item.reason)}</p>` : ''}
        <button type="button" class="button secondary" data-action="select-protocol-model" data-choice="${index}">采用此候选</button>
      </article>`).join('')}</div>
    <small data-selection-hint>${row.recommendations ? esc(row.reason) : '旧版草案可点击「查找并推荐模型」，已填写的研究参数会保留。'}</small>
    <datalist id="protocol-model-options-${slot}">${[...new Set(guidedList(row.recommendations).map(m => m.repoId))].map(id => `<option value="${esc(id)}"></option>`).join('')}</datalist>
    <label>模型仓库<input data-protocol-repo list="protocol-model-options-${slot}" value="${esc(row.repoId)}" maxlength="193" required placeholder="组织/模型名"></label>
    <label>固定版本<input data-protocol-pin value="${esc(row.revision)}" pattern="[0-9a-f]{40}" maxlength="40" placeholder="留空仅适用于暂无固定版本的仓库"></label>
    <small>无指定版本时，首次核验将锁定仓库提交。核验通过后才可运行。</small>
  </div>`).join('');
  setSection('protocol-slot', `<section class="protocol-panel panel" aria-label="确认实验协议">
    <h3>${icon('plan')}确认实验协议</h3><p>${state.rows.length} 项研究参数 · ${state.bindings.length} 个模型映射 · ${esc(state.model || '手动核对')}</p>
    <p>建议值可修改。请核对引文是否支持这些取值，尤其是数据划分、评分和预算。确认后仅对当前任务生效。</p>
    ${state.warning ? `<p class="protocol-warning">${esc(state.warning)}</p>` : ''}
    ${state.selectionWarning ? `<p class="protocol-warning">${esc(state.selectionWarning)}</p>` : ''}
    <form id="protocol-form" data-task="${esc(task.id)}" data-id="${esc(state.id)}">
      <div class="protocol-fields">${fields}</div>
      ${state.bindings.length ? `<div class="protocol-actions"><button type="button" class="button secondary" data-action="recommend-protocol" ${manage ? '' : 'disabled'}>查找并推荐模型</button><small>只更新模型候选，保留上方的研究参数。</small></div>
      <div class="protocol-fields">${models}</div>` : ''}
      <div class="protocol-actions"><button type="button" class="button primary" data-action="confirm-protocol" ${manage ? '' : 'disabled'}>确认并冻结协议，生成代码送审</button>${refreshButton}</div>
      <small>不会立即运行实验。核验失败时会保留研究记录和原代码。</small>
    </form></section>`);
  return true;
}

document.addEventListener('change', event => {
  if (!event.target.matches?.('[data-protocol-repo]')) return;
  const field = event.target.closest('[data-protocol-model]');
  const state = view.detail?.guided?.experimentProtocol;
  const row = state?.bindings.find(m => m.alias === field.dataset.protocolModel);
  const repo = event.target.value.trim();
  const choices = guidedList(row?.recommendations).filter(m => m.repoId === repo);
  const pins = choices.length ? choices.map(m => m.revision) : state?.options.find(m => m.repoId === repo)?.pins;
  field.querySelector('[data-protocol-pin]').value = pins?.length === 1 ? pins[0] : '';
  field.querySelector('[data-selection-hint]').textContent = '请核对仓库和固定版本，确认后会再次验证。';
});

function selectProtocolModel(button) {
  const field = button.closest('[data-protocol-model]');
  const state = view.detail?.guided?.experimentProtocol;
  if (!field || state?.status !== 'review' || state.id !== $('protocol-form')?.dataset.id) return;
  const row = state.bindings.find(item => item.alias === field.dataset.protocolModel);
  const choice = row?.recommendations?.[Number(button.dataset.choice)];
  if (!choice) return;
  field.querySelector('[data-protocol-repo]').value = choice.repoId;
  field.querySelector('[data-protocol-pin]').value = choice.revision;
  field.querySelector('[data-selection-hint]').textContent = '已填入 ' + choice.repoId + '，确认协议后才会绑定。';
}

async function submitProtocol(task, confirm, recommend = false) {
  if (!task?.guided?.canManageProtocol) return;
  const key = 'protocol:' + task.id;
  if (busy.has(key)) return;
  let body = { action: 'prepare' };
  const form = $('protocol-form');
  if (recommend) {
    if (!form || form.dataset.task !== task.id) return;
    body = { action: 'recommend', id: form.dataset.id,
      values: Object.fromEntries([...form.querySelectorAll('[data-protocol-field]')].map(e => [e.dataset.protocolField, e.value])) };
  } else if (confirm) {
    if (!form || form.dataset.task !== task.id || !form.reportValidity()) return;
    body = { action: 'confirm', id: form.dataset.id, confirmed: true,
      values: Object.fromEntries([...form.querySelectorAll('[data-protocol-field]')].map(e => [e.dataset.protocolField, e.value.trim()])),
      models: Object.fromEntries([...form.querySelectorAll('[data-protocol-model]')].map(e => [e.dataset.protocolModel, {
        repoId: e.querySelector('[data-protocol-repo]').value.trim(), revision: e.querySelector('[data-protocol-pin]').value.trim()
      }])) };
  } else if (form && !window.confirm('重新补全会替换尚未确认的草案，是否继续？')) return;
  const epoch = authEpoch;
  busy.add(key);
  try {
    await request(`/api/tasks/${encodeURIComponent(task.id)}/protocol`, body, true, enqueueTimeoutMs);
    if (epoch !== authEpoch) return;
    experimentStageSelections.delete(task.id);
    await refresh();
    showToast(recommend ? '正在核对历史与共享模型' : confirm ? '协议已冻结，准备生成代码送审' : '已安排 Agent 核对实验协议');
  } finally {
    busy.delete(key);
  }
}

function renderDecision(task) {
  const decision = task.decision;
  if (!decision?.question || task.status !== 'decision' || (task.guided?.canManageBaseline || task.guided?.canReviewCandidate)) {
    setSection('decision-slot', '');
    return;
  }
  if (task.archivedAt) {
    setSection('decision-slot', `<section class="decision-panel"><h3>${icon('decision')}研究决策记录</h3><p>${esc(decision.question)}</p></section>`);
    return;
  }
  let options = Array.isArray(decision.options) ? decision.options : [];
  if (task.guided?.stage === 'data_error' && guidedList(task.guided.missingResources).some(
    row => ['events', 'data'].includes(row.kind) && !row.decision)) {
    options = options.map(option => option.id === 'revise' ? { ...option, label: '重新规划依赖并继续',
      description: '复核已有输入，补齐实验中生成的步骤，保留已确认的研究方案。' } : option);
  }
  const commandField = !task.guided && task.mode !== 'demo' && options.some((option) => option.id === 'revise') ? '<label class="revision-label">下一轮实验命令（可选）<input id="revised-command" maxlength="10000" placeholder="留空时用原命令继续验证"></label>' : '';
  const routes = guidedList(task.guided?.inputRequirements?.routes);
  const previousRoute = $('evaluation-route-select');
  const selectedRoute = previousRoute?.dataset.taskId === task.id ? previousRoute.value : task.guided?.evaluationRoute?.id || '';
  const routeField = routes.length ? `<label class="revision-label">本轮评测路线<select id="evaluation-route-select" data-task-id="${esc(task.id)}"${busy.has('decide') ? ' disabled' : ''}><option value="">选择评测路线</option>${routes.map(({ id, label }) => `<option value="${esc(id)}"${id === selectedRoute ? ' selected' : ''}>${esc(label)}</option>`).join('')}</select></label>` : '';
  const sourceHelp = task.guided?.stage === 'data_error' ? '核对来源后重新准备输入' : '补齐实验所需的文件或目录';
  const editSources = task.guided?.canEditDatasetSources
    ? `<button type="button" class="button secondary decision-option" data-action="edit-dataset-sources"${busy.has('decide') ? ' disabled' : ''}>补充或更换数据来源<small>${sourceHelp}</small></button>` : '';
  const preparation = task.guided?.dataPreparation;
  const preparationTimedOut = task.guided?.stage === 'data_error' &&
    (preparation?.timedOut || preparation?.message === '准备数据与模型时已用完本轮运行预算。');
  const editPreparationLimit = preparationTimedOut
    ? `<button type="button" class="button secondary decision-option" data-action="settings">调整数据与模型准备时限</button>` : '';
  const commandText = $('revised-command')?.value;
  const repairOption = task.guided ? repairAction(task, 'investigate', '补充取证并续跑', true)
    || repairAction(task, 'start', '诊断修复并续跑', true) : '';
  const changed = setSection('decision-slot', `<section class="decision-panel" aria-label="待研究人员决策"><h3>${icon('decision')}需要研究决策</h3><p>${esc(decision.question)}</p>${commandField}${routeField}<div class="decision-options">${repairOption}${editSources}${editPreparationLimit}${options.map((option) => `<button type="button" class="button secondary decision-option" data-action="decide" data-option="${esc(option.id)}" ${busy.has('decide') ? 'disabled' : ''}>${esc(option.label)}${option.description ? `<small>${esc(option.description)}</small>` : ''}</button>`).join('')}</div></section>`);
  if (changed && $('revised-command') && typeof commandText === 'string') $('revised-command').value = commandText;
}

const executionStages = [
  ['freeze', '冻结输入'], ['run', '运行实验'], ['report', '生成报告'],
];
const executionStageStates = {
  pending: '待运行', running: '运行中', completed: '已完成', reused: '已复用', failed: '失败',
};

const reproductionEvidenceStatus = {
  verified: '已核实', inferred: '有依据推断', conflict: '来源冲突', unknown: '未知',
};
const reproductionImpact = { low: '低影响', high: '高影响', protocol: '实验协议' };

function reproductionValue(value) {
  return value == null ? '' : typeof value === 'string' ? value : JSON.stringify(value);
}

function reproductionInput(value) {
  return value == null ? '' : JSON.stringify(value);
}

function reproductionReadValue(text) {
  const value = text.trim();
  if (!value) return undefined;
  try { return JSON.parse(value); }
  catch { return value; }
}

function reproductionLines(text) {
  return String(text || '').split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
}

function reproductionButton(action, label, options = {}) {
  const { id = '', variant = 'secondary', disabled = false, option = '' } = options;
  return `<button type="button" class="button ${variant}" data-action="reproduction-${action}" data-id="${esc(id)}" data-option="${esc(option)}"${disabled ? ' disabled' : ''}>${esc(label)}</button>`;
}

function reproductionParameter(parameter, decision, editable) {
  const { id, label, stage, impact, status, value } = parameter;
  const evidence = guidedList(parameter.evidence).map((source) => {
    const location = source.locator || source.kind || '来源';
    return `<li><strong>${esc(location)}</strong>${source.kind && source.kind !== location ? ` <small>${esc(source.kind)}</small>` : ''}${source.value != null ? ` · ${esc(reproductionValue(source.value))}` : ''}${source.excerpt ? `<p>${esc(source.excerpt)}</p>` : ''}</li>`;
  }).join('');
  const candidates = guidedList(parameter.candidates).map((candidate) =>
    `<li><code>${esc(reproductionValue(candidate.value))}</code>${candidate.reason ? ` · ${esc(candidate.reason)}` : ''}</li>`).join('');
  return `<article class="reproduction-parameter">
    <div class="reproduction-row-head"><div><strong>${esc(label || id)}</strong> <code>${esc(id)}</code>${stage ? `<small> · ${esc(stage)}</small>` : ''}</div><div class="badge-row"><span class="badge${status === 'conflict' || status === 'unknown' ? ' badge-decision' : ''}">${esc(reproductionEvidenceStatus[status] || status)}</span><span class="badge">${esc(reproductionImpact[impact] || impact)}</span></div></div>
    ${value != null ? `<p class="short-info">证据记录值 <code>${esc(reproductionValue(value))}</code>${parameter.unit ? ` ${esc(parameter.unit)}` : ''}</p>` : ''}
    ${decision ? `<p class="short-info">人工裁决 <code>${esc(reproductionValue(decision.value))}</code> · ${esc(decision.reason)}${decision.vary ? ' · 已允许比较候选' : ''}</p>` : ''}
    ${candidates ? `<ul class="submission-list" aria-label="合理候选">${candidates}</ul>` : ''}
    ${evidence ? `<details class="guided-details" data-reproduction-fold="parameter-${esc(id)}"><summary>来源证据</summary><ul class="submission-list">${evidence}</ul></details>` : ''}
    ${editable ? `<div class="experiment-stage-actions">${reproductionButton('edit-parameter', '编辑证据', { id })}${reproductionButton('decide', '人工裁决', { id })}</div>` : ''}
  </article>`;
}

function reproductionSources(state) {
  const { materials } = state;
  const sources = guidedList(materials?.sources).map((source) => {
    if (typeof source === 'string') return `<li>${esc(source)}</li>`;
    const label = source.title || source.locator || source.path || source.source || source.kind || '来源';
    const uri = source.url || source.source;
    return `<li>${outboundLink(uri, label) || esc(label)}${source.location && source.location !== label ? ` · ${esc(source.location)}` : ''}${source.message ? `<p>${esc(source.message)}</p>` : ''}</li>`;
  }).join('');
  const warnings = [...guidedList(materials?.warnings), ...guidedList(state.analysisNotes)].map((warning) => `<li>${esc(guidedText(warning))}</li>`).join('');
  if (!sources && !warnings) return '';
  return `<details class="guided-details" data-reproduction-fold="sources"><summary>已查证的资料与缺项</summary>${sources ? `<ul class="submission-list">${sources}</ul>` : ''}${warnings ? `<ul class="submission-list reproduction-warnings">${warnings}</ul>` : ''}</details>`;
}

function reproductionTrials(results, plan, direction) {
  const rows = guidedList(results);
  if (!rows.length) return '';
  const trials = new Map(guidedList(plan?.trials).map((trial) => [trial.id, trial]));
  return `<div class="reproduction-table-wrap" tabindex="0" role="region" aria-label="实验指标明细"><table class="reproduction-table"><thead><tr><th scope="col">配置</th><th scope="col">种子</th><th scope="col">论文方法</th><th scope="col">基线</th><th scope="col">相对改善</th></tr></thead><tbody>${rows.map((row) => {
    const trial = trials.get(row.trialId);
    const config = trial?.config && Object.keys(trial.config).length ? Object.entries(trial.config).map(([key, value]) => `${key}=${reproductionValue(value)}`).join(' · ') : (trial?.caseId || row.trialId);
    const delta = direction === 'min' ? row.baseline - row.method : row.method - row.baseline;
    return `<tr><th scope="row">${esc(config)}</th><td>${esc(trial?.seed ?? row.seed ?? '—')}</td><td>${esc(numberLabel(row.method))}</td><td>${esc(numberLabel(row.baseline))}</td><td>${esc(numberLabel(delta))}</td></tr>`;
  }).join('')}</tbody></table></div>`;
}

function reproductionReport(report) {
  if (!report) return '';
  const agreement = { not_specified: '未提供论文报告值', pending: '待完整对照', within_tolerance: '在容差内', outside_tolerance: '超出容差' };
  const conclusions = { pending: '证据待补齐', supports_advantage: '所测设定支持相对优势', advantage_not_observed: '所测设定未观察到所需优势', sensitive: '结论随参数设定变化' };
  const scope = { github_entry: '基于指定 GitHub 提交', independent_implementation: '按公开论文独立实现', original_conditions_verified: '原实验条件已核实' };
  const cases = guidedList(report.cases).map((row) => {
    const config = Object.entries(row.config || {}).map(([key, value]) => `${key}=${reproductionValue(value)}`).join(' · ') || row.id;
    const uncertainty = row.deltaStdDev == null ? '' : ` · 标准差 ${numberLabel(row.deltaStdDev)}`;
    const range = guidedList(row.deltaRange).length ? ` · 范围 ${row.deltaRange.map(numberLabel).join(' 至 ')}` : '';
    const paperGap = row.paperGap == null ? '' : ` · 与论文报告值的差 ${numberLabel(row.paperGap)}`;
    return `<li><strong>${esc(config)}</strong><p>配对次数 ${esc(row.n)}${row.n ? ` · 方法均值 ${esc(numberLabel(row.methodMean))} · 基线均值 ${esc(numberLabel(row.baselineMean))} · 平均相对改善 ${esc(numberLabel(row.meanDelta))}${esc(uncertainty)}${esc(range)}${esc(paperGap)}` : ''}</p></li>`;
  }).join('');
  const assumptions = guidedList(report.assumptions).map((entry) => `<li><code>${esc(entry.id)}</code> = ${esc(reproductionValue(entry.value))}${entry.reason ? ` · ${esc(entry.reason)}` : ''}</li>`).join('');
  return `<section class="reproduction-report" aria-label="复现报告"><h5>复现报告</h5>${guidedFacts([
    ['执行完成度', `${report.completed} / ${report.planned}`], ['证据范围', scope[report.evidenceScope] || report.evidenceScope],
    ['主配置的数值核对', agreement[report.numericAgreement] || report.numericAgreement], ['相对基线', conclusions[report.conclusion] || report.conclusion],
    ['优势方向', report.directionFlip ? '部分配置下方向翻转' : ''],
  ])}${cases ? `<ul class="submission-list" aria-label="配置效果汇总">${cases}</ul>` : ''}${assumptions ? `<h5>复现条件中的假设</h5><ul class="submission-list">${assumptions}</ul>` : ''}</section>`;
}

function renderReproduction(task) {
  const state = task.reproduction;
  const slot = $('reproduction-slot');
  if (!slot || !state) return;
  const submitting = busy.has(`reproduction:${task.id}`);
  const editable = !task.archivedAt && !activeStatuses.includes(task.status) && !submitting;
  const parameters = guidedList(state.parameters);
  const suggestions = guidedList(state.suggestedParameters);
  const trials = guidedList(state.plan?.trials);
  const validation = guidedList(state.validationResults);
  const formal = guidedList(state.formalResults);
  const readyToFreeze = trials.length > 0 && validation.length === trials.length;
  const repo = state.mode === 'github' && state.repository ? outboundLink(state.repository, 'GitHub 仓库') : '';
  const reference = state.referenceValue ?? state.publishedValue;
  const decisions = new Map(Object.entries(state.decisions || {}));
  const binding = state.frozen?.binding || state.inputBinding;
  const inputs = guidedList(binding?.files).map((item) => `<li><strong>${esc(item.path)}</strong> · ${esc(reproductionAssetPhases[item.phase] || item.phase)}<p><code>${esc(item.sha256)}</code></p></li>`).join('');
  const history = guidedList(state.history).map((item) => `<li><strong>${item.frozen ? '已冻结方案' : '验证方案'}</strong><p><code>${esc(item.plan?.sha256)}</code></p><p>验证 ${guidedList(item.validationResults).length} 次 · 正式评估 ${guidedList(item.formalResults).length} 次</p></li>`).join('');
  const expanded = new Set([...slot.querySelectorAll('[data-reproduction-fold][open]')].map((item) => item.dataset.reproductionFold));
  const body = `<div class="reproduction-stack">
    <div class="badge-row"><span class="badge">${state.mode === 'github' ? '有 GitHub 仓库' : '只有论文'}</span><span class="badge">${esc(state.metric || '')}</span>${state.frozen ? '<span class="badge badge-completed">方案已冻结</span>' : ''}</div>
    ${guidedFacts([['论文来源', state.source], ['复现目标', state.target], ['提交', state.revision], ['论文报告值', reference], ['数值容差', state.tolerance], ['最小实际效应', state.minEffect]])}
    ${repo ? `<div>${repo}</div>` : ''}${reproductionSources(state)}
    ${state.error ? `<p class="experiment-stage-note" data-state="attention" role="status">${esc(guidedText(state.error))}</p>` : ''}
    <section class="reproduction-section" aria-label="参数查证">
      <div class="reproduction-row-head"><h4>参数查证</h4>${editable ? `<div class="experiment-stage-actions">${reproductionButton('analyse', '查证资料')}${reproductionButton('add-parameter', '添加参数证据')}</div>` : ''}</div>
      ${parameters.length ? parameters.map((parameter) => reproductionParameter(parameter, decisions.get(parameter.id), editable)).join('') : `<p class="short-info">查证论文、补充材料${state.mode === 'github' ? '和固定提交中的实验配置' : ''}，记录发现的参数与证据缺口。</p>`}
      ${suggestions.length && editable ? `<details class="guided-details" data-reproduction-fold="suggestions"><summary>查看 AI 建议</summary><ul class="submission-list">${suggestions.map((item) => `<li><strong>${esc(item.label || item.id)}</strong> · ${esc(reproductionEvidenceStatus[item.status] || item.status)} ${reproductionButton('edit-parameter', '审核建议', { id: item.id, option: 'suggestion' })}</li>`).join('')}</ul></details>` : ''}
    </section>
    <section class="reproduction-section" aria-label="实验入口">
      <div class="reproduction-row-head"><h4>实验入口</h4>${editable ? `<div class="experiment-stage-actions">${reproductionButton('adapter', state.adapter ? '编辑已确认入口' : '确认运行入口')}${state.suggestedAdapter ? reproductionButton('adapter', '审核 AI 草稿', { option: 'suggestion' }) : ''}</div>` : ''}</div>
      ${state.adapter ? `<details class="guided-details" data-reproduction-fold="adapter"><summary>查看入口与声明的文件</summary>${guidedFacts([['入口 SHA-256', state.adapter.sha256], ['仓库文件', state.adapter.repoFiles], ['数据绑定', guidedList(state.adapter.assets).map((asset) => `${asset.name} (${reproductionAssetPhases[asset.phase] || asset.phase}) · ${asset.url}`)]])}<pre class="guided-code"><code>${esc(state.adapter.source)}</code></pre></details>` : '<p class="short-info">确认返回论文方法与基线指标的运行入口。</p>'}
      ${binding ? `<details class="guided-details" data-reproduction-fold="binding"><summary>实际输入与环境</summary>${guidedFacts([['环境', binding.runtime]])}${inputs ? `<ul class="submission-list">${inputs}</ul>` : ''}</details>` : ''}
    </section>
    <section class="reproduction-section" aria-label="敏感性分析">
      <div class="reproduction-row-head"><h4>敏感性分析</h4>${editable ? reproductionButton('plan', state.plan ? '编辑实验计划' : '配置实验计划') : ''}</div>
      ${state.plan ? guidedFacts([['划分', state.plan.split], ['种子', guidedList(state.plan.seeds).join('、')], ['配置数', guidedList(state.plan.cases).length], ['总试验', `${state.plan.plannedRuns} / ${state.plan.maxRuns}`]]) : '<p class="short-info">为候选配置指定交互项、随机种子和试验上限。</p>'}
      ${readyToFreeze && state.validationReport?.conclusion === 'sensitive' ? '<p class="experiment-stage-note" data-state="attention">验证结果随参数设定变化。冻结前请记录如何解释这一差异。</p>' : ''}
      ${editable && state.plan && state.adapter && !state.frozen ? `<div class="experiment-stage-actions">${reproductionButton('run', '运行验证实验', { option: 'validation', variant: 'primary', disabled: validation.length > 0 })}${reproductionButton('freeze', '冻结正式方案', { disabled: !readyToFreeze })}</div>` : ''}
      ${reproductionTrials(validation, state.plan, state.direction)}
    </section>
    <section class="reproduction-section" aria-label="正式评估">
      <div class="reproduction-row-head"><h4>正式评估</h4>${editable && state.frozen && !formal.length ? reproductionButton('run', '运行正式评估', { option: 'formal', variant: 'primary' }) : ''}</div>
      ${state.frozen ? guidedFacts([['冻结清单', state.frozen.sha256 || state.frozen.digest || state.frozen.hash], ['复核理由', state.frozen.reviewReason]]) : '<p class="short-info">完成验证并冻结方案后，运行预定的正式评估。</p>'}
      ${reproductionTrials(formal, state.plan, state.direction)}
      ${reproductionReport(state.report)}
    </section>
    ${history ? `<details class="guided-details" data-reproduction-fold="history"><summary>以往的方案与结果</summary><ul class="submission-list">${history}</ul></details>` : ''}
  </div>`;
  if (setSection('reproduction-slot', panel('论文复现', 'files', body))) {
    for (const item of slot.querySelectorAll('[data-reproduction-fold]')) item.open = expanded.has(item.dataset.reproductionFold);
  }
}

const reproductionStages = {
  data: '数据', preprocessing: '预处理', algorithm: '算法', training: '训练', evaluation: '评估', environment: '环境',
};
const reproductionSourceKinds = {
  paper: '论文正文', supplement: '补充材料', erratum: '勘误', author: '作者确认', config: '实验配置',
  run_log: '运行日志', split_file: '划分文件', repository_code: '仓库代码', citation: '被引文献',
  dependency: '依赖文档', third_party: '第三方实现', other: '其他',
};
const reproductionAssetPhases = { shared: '两个阶段共享', validation: '仅验证', formal: '仅正式评估' };

function reproductionOptions(choices, selected) {
  return Object.entries(choices).map(([id, label]) => `<option value="${esc(id)}"${id === selected ? ' selected' : ''}>${esc(label)}</option>`).join('');
}

function reproductionEditorRow(kind, item = {}) {
  const remove = reproductionButton('remove-row', '移除');
  let fields;
  if (kind === 'candidate') {
    fields = `<div class="form-grid"><label>候选值<input name="value" maxlength="505" required value="${esc(reproductionInput(item.value))}"></label><label>选择依据<input name="reason" maxlength="1000" required value="${esc(item.reason)}"></label></div>`;
  } else if (kind === 'source') {
    fields = `<div class="form-grid">
      <label>证据类型<select name="kind">${reproductionOptions(reproductionSourceKinds, item.kind || 'paper')}</select></label>
      <label>适用范围<select name="scope">${reproductionOptions({ target: '目标实验', related: '相关实验或参考' }, item.scope || 'target')}</select></label>
      <label>位置<input name="locator" maxlength="1000" required placeholder="页码、表格或 commit 与路径" value="${esc(item.locator)}"></label>
      <label>该处记录的值<input name="value" maxlength="505" value="${esc(reproductionInput(item.value))}"></label></div>
      <label>原文摘录或配置片段<textarea name="excerpt" maxlength="2000" rows="2" required>${esc(item.excerpt)}</textarea></label>`;
  } else {
    fields = `<div class="form-grid">
      <label>文件名<input name="name" maxlength="160" required placeholder="test.csv" value="${esc(item.name)}"></label>
      <label>可用阶段<select name="phase">${reproductionOptions(reproductionAssetPhases, item.phase || 'shared')}</select></label>
      <label>公开下载地址<input name="url" type="url" maxlength="1500" required value="${esc(item.url)}"></label>
      <label>SHA-256（可选）<input name="sha256" maxlength="64" pattern="[a-fA-F0-9]{64}" spellcheck="false" value="${esc(item.sha256)}"></label>
      </div>`;
  }
  return `<div class="reproduction-editor-row" data-reproduction-row="${kind}">${fields}<div class="experiment-stage-actions">${remove}</div></div>`;
}

function reproductionRowEditor(kind, title, rows) {
  return `<fieldset class="research-section reproduction-editor-list"><legend>${title}</legend><div data-reproduction-rows="${kind}">${guidedList(rows).map((item) => reproductionEditorRow(kind, item)).join('')}</div>${reproductionButton('add-row', `添加${title}`, { option: kind })}</fieldset>`;
}

function reproductionParameterEditor(parameter) {
  const existing = Boolean(parameter.id);
  return `<div class="form-grid">
    <label>参数标识<input name="parameterId" maxlength="80" pattern="[A-Za-z0-9][A-Za-z0-9_.\\-]*" required ${existing ? 'readonly' : ''} value="${esc(parameter.id)}" placeholder="batch_size"></label>
    <label>参数名称<input name="label" maxlength="120" required value="${esc(parameter.label)}"></label>
    <label>生效阶段<select name="stage">${reproductionOptions(reproductionStages, parameter.stage || 'algorithm')}</select></label>
    <label>影响<select name="impact">${reproductionOptions(reproductionImpact, parameter.impact || 'high')}</select></label>
    <label>核实状态<select name="status">${reproductionOptions(reproductionEvidenceStatus, parameter.status || 'unknown')}</select></label>
    <label>单位（可选）<input name="unit" maxlength="100" value="${esc(parameter.unit)}"></label>
    <label>记录值（可选）<input name="value" maxlength="505" value="${esc(reproductionInput(parameter.value))}"></label>
  </div>
  <p class="field-help">数值和布尔值可直接填写。需保留为文本的数字请加双引号。</p>
  ${reproductionRowEditor('source', '来源证据', parameter.evidence)}
  ${reproductionRowEditor('candidate', '合理候选', parameter.candidates)}`;
}

function reproductionAdapterEditor(state, suggestion) {
  const adapter = state.adapter || {};
  const source = suggestion ? state.suggestedAdapter : adapter.source;
  const files = reproductionRepositoryFiles(state);
  return `<label>Python 入口<textarea name="source" rows="15" maxlength="60000" required spellcheck="false" class="reproduction-code-input" placeholder="def run_trial(config, seed, split, phase):">${esc(source)}</textarea></label>
    ${state.mode === 'github' ? `<label>固定提交中的仓库文件（每行一个）<textarea name="repoFiles" rows="4" maxlength="8000" required spellcheck="false" placeholder="例如 src/model.py">${esc(guidedList(files).join('\n'))}</textarea></label>` : ''}
    ${reproductionRowEditor('asset', '数据文件', adapter.assets)}`;
}

function reproductionRepositoryFiles(state) {
  return guidedList(state.adapter?.repoFiles?.length ? state.adapter.repoFiles : state.materials?.repoFiles);
}

function openReproductionEditor(task, action, id, option) {
  const state = task.reproduction;
  const form = $('reproduction-form');
  let title;
  let note;
  let fields;
  let submit = '保存';
  if (action === 'add-parameter' || action === 'edit-parameter') {
    const pool = option === 'suggestion' ? state.suggestedParameters : state.parameters;
    const parameter = guidedList(pool).find((item) => item.id === id) || {};
    title = action === 'add-parameter' ? '添加参数证据' : '编辑参数证据';
    note = '按目标实验核对来源。只有记录到目标实验的直接证据，才将参数标为已核实。';
    fields = reproductionParameterEditor(parameter);
    action = 'evidence';
  } else if (action === 'decide') {
    const parameter = guidedList(state.parameters).find((item) => item.id === id);
    if (!parameter) return;
    const decision = state.decisions?.[id];
    const candidates = guidedList(parameter.candidates);
    const first = decision?.value ?? parameter.value ?? candidates[0]?.value;
    title = `裁决参数 · ${parameter.label || id}`;
    note = parameter.impact === 'protocol' ? '确认本任务采用的实验协议，并写明证据或选择依据。' : '选择主配置采用的值，记录依据，并决定是否比较其他候选。';
    fields = `<label>主配置采用值<input name="value" maxlength="505" required value="${esc(reproductionInput(first))}"></label>
      ${candidates.length ? `<div class="experiment-stage-actions">${candidates.map(({ value }) => reproductionButton('choose-value', reproductionValue(value), { option: reproductionInput(value) })).join('')}</div>` : ''}
      <label>裁决依据<textarea name="reason" rows="4" maxlength="1500" required>${esc(decision?.reason)}</textarea></label>
      ${parameter.impact !== 'protocol' && candidates.length ? `<label class="reproduction-checkbox"><input name="vary" type="checkbox"${decision?.vary ? ' checked' : ''}>在同一协议内比较其他合理候选</label>` : ''}`;
  } else if (action === 'plan') {
    const plan = state.plan || {};
    title = '配置敏感性分析';
    note = '计划包含主配置、单因素候选和已指定的交互。运行预算同时覆盖验证和正式评估。';
    fields = `<div class="form-grid">
      <label>划分标识<input name="split" maxlength="150" placeholder="例如 fixed-v1" required value="${esc(plan.split)}"></label>
      <label>随机种子（以逗号分隔）<input name="seeds" maxlength="180" required value="${esc(guidedList(plan.seeds).join(', ') || '0, 1, 2')}"></label>
      <label>总试验上限<input name="maxRuns" type="number" min="2" max="96" step="1" required value="${esc(plan.maxRuns ?? 48)}"></label></div>
      <label>交互项（可选，每行一对）<textarea name="interactions" rows="4" maxlength="2000" placeholder="aggregation, batch_size">${esc(guidedList(plan.interactions).map((pair) => pair.join(', ')).join('\n'))}</textarea></label>`;
  } else if (action === 'adapter') {
    title = '确认实验入口';
    note = '审阅后，运行器会在本机调用 run_trial(config, seed, split, phase)。函数须返回 method 和 baseline 两个数值。仓库文件位于 repo/，数据文件位于 assets/。';
    fields = reproductionAdapterEditor(state, option === 'suggestion');
    submit = '确认并保存入口';
  } else if (action === 'analyse') {
    title = '查证 GitHub 与论文';
    note = '可指定固定提交中的文件，优先核对实验配置、启动代码和评估入口。';
    fields = `<label>需要核对的仓库文件（每行一个）<textarea name="repoFiles" rows="5" maxlength="8000" spellcheck="false" placeholder="例如 configs/paper.yaml">${esc(reproductionRepositoryFiles(state).join('\n'))}</textarea></label>`;
    submit = '开始查证';
  } else if (action === 'freeze') {
    const sensitive = state.validationReport?.conclusion === 'sensitive';
    title = '冻结正式评估方案';
    note = '冻结将记录当前证据、验证结果、实验入口和计划的版本。';
    fields = `<label>${sensitive ? '敏感性结果的人工裁决依据' : '复核备注（可选）'}<textarea name="reviewReason" rows="4" maxlength="1500"${sensitive ? ' required' : ''}></textarea></label>`;
    submit = '冻结方案';
  } else return;
  const editing = ['evidence', 'decide', 'plan', 'adapter'].includes(action);
  form.dataset.taskId = task.id;
  form.dataset.actionName = action;
  form.dataset.parameterId = id;
  $('reproduction-dialog-title').textContent = title;
  $('reproduction-dialog-help').textContent = editing && state.plan ? `${note} 修改后需要按新方案重新验证。` : note;
  $('reproduction-editor').innerHTML = fields;
  $('reproduction-submit').textContent = submit;
  $('reproduction-remove').hidden = action !== 'evidence' || !id || option === 'suggestion';
  $('reproduction-error').hidden = true;
  $('reproduction-dialog').showModal();
}

function reproductionRowData(form, kind) {
  return [...form.querySelectorAll(`[data-reproduction-row="${kind}"]`)].map((row) =>
    Object.fromEntries([...row.querySelectorAll('[name]')].map((input) => [input.name, input.value.trim()])));
}

function reproductionEditorData(form, data, state) {
  const action = form.dataset.actionName;
  if (action === 'evidence') {
    const fields = (name) => form.querySelector(`[name="${name}"]`).value.trim();
    const parameter = {
      id: fields('parameterId'), label: fields('label'), stage: fields('stage'), impact: fields('impact'), status: fields('status'), unit: fields('unit'),
      value: reproductionReadValue(fields('value')),
      evidence: reproductionRowData(form, 'source').map(({ value, ...entry }) => ({ ...entry, value: reproductionReadValue(value) })),
      candidates: reproductionRowData(form, 'candidate').map(({ value, ...entry }) => ({ ...entry, value: reproductionReadValue(value) })),
    };
    const existing = guidedList(state.parameters);
    const index = existing.findIndex(({ id }) => parameter.id === id);
    if (!form.dataset.parameterId && index !== -1) throw new Error('该参数标识已存在，请编辑已有记录。');
    const parameters = index === -1 ? [...existing, parameter] : existing.map((entry, row) => row === index ? parameter : entry);
    return { action, parameters };
  }
  if (action === 'decide') return { action, id: form.dataset.parameterId, value: reproductionReadValue(data.value), reason: data.reason.trim(), vary: data.vary === 'on' };
  if (action === 'plan') {
    const values = data.seeds.trim().split(/[,，\s]+/).filter(Boolean);
    if (!values.every((value) => /^\d+$/.test(value))) throw new Error('随机种子须为非负整数。');
    const seeds = values.map(Number);
    const interactions = reproductionLines(data.interactions).map((line) => line.split(/[,，×\s]+/).filter(Boolean));
    return { action, split: data.split.trim(), seeds, maxRuns: Number(data.maxRuns), interactions };
  }
  if (action === 'adapter') return { action, source: data.source, repoFiles: reproductionLines(data.repoFiles), assets: reproductionRowData(form, 'asset') };
  if (action === 'analyse') return { action, repoFiles: reproductionLines(data.repoFiles) };
  return { action, reviewReason: data.reviewReason?.trim() };
}

async function changeReproduction(task, body) {
  const key = `reproduction:${task.id}`;
  if (busy.has(key) || task.archivedAt || activeStatuses.includes(task.status)) return;
  const epoch = authEpoch;
  busy.add(key);
  renderReproduction(task);
  try {
    await request(`/api/tasks/${encodeURIComponent(task.id)}/reproduction`, body, true, enqueueTimeoutMs);
    if (epoch !== authEpoch) return;
    await refresh();
    showToast({ analyse: '资料查证已提交', run: '实验运行已提交', freeze: '正式评估方案已冻结' }[body.action] || '复现记录已保存');
  } finally {
    if (epoch === authEpoch) {
      busy.delete(key);
      if (view.detail?.id === task.id) renderReproduction(view.detail);
    }
  }
}

async function reproductionAction(task, button) {
  const action = button.dataset.action.slice('reproduction-'.length);
  const { id, option } = button.dataset;
  if (action === 'choose-value') {
    $('reproduction-form').elements.value.value = option;
  } else if (action === 'remove-row') {
    button.closest('[data-reproduction-row]')?.remove();
  } else if (action === 'add-row') {
    const list = $('reproduction-editor').querySelector(`[data-reproduction-rows="${option}"]`);
    list.insertAdjacentHTML('beforeend', reproductionEditorRow(option));
    list.lastElementChild.querySelector('input, select, textarea')?.focus();
  } else if (task?.reproduction && !task.archivedAt && !activeStatuses.includes(task.status)) {
    if (action === 'run') await changeReproduction(task, { action, phase: option });
    else if (action === 'analyse' && task.reproduction.mode === 'paper') await changeReproduction(task, { action });
    else openReproductionEditor(task, action, id, option);
  }
}

function renderExecutionPlan(task) {
  const guided = task.guided;
  const plan = guided?.executionPlan;
  const records = guidedList(guided?.executionSteps);
  if (!plan && !guided?.canEditExecutionPlan && !records.length) {
    setSection('execution-plan-slot', '');
    return;
  }
  const staged = plan?.mode === 'staged' || records.some(({ step }) => step === 'freeze' || step === 'report');
  const steps = (staged ? executionStages : executionStages.slice(1, 2)).map(([step, label]) => {
    const record = records.find((entry) => entry.step === step);
    const state = Object.hasOwn(executionStageStates, record?.state) ? record.state : 'pending';
    const code = asNumber(record?.exitCode);
    const status = state === 'failed' && code !== null ? `${executionStageStates[state]} · 退出码 ${numberLabel(code)}` : executionStageStates[state];
    return `<li data-state="${state}"><span>${label}${staged ? ` <code>${step}</code>` : ''}</span><strong>${status}</strong></li>`;
  }).join('');
  const action = !task.archivedAt && guided.canEditExecutionPlan
    ? `<button type="button" class="button secondary" data-action="edit-execution-plan" aria-haspopup="dialog"${busy.has('decide') ? ' disabled' : ''}>${plan ? '编辑运行计划' : '配置运行计划'}</button>` : '';
  const unconfigured = !plan && !records.length;
  const mappings = guidedList(plan?.inputs).map(({ parameter, alias, pointer }) =>
    `<div><dt><code>${esc(parameter)}</code></dt><dd><code>${esc(alias)}${pointer ? `#${esc(pointer)}` : ''}</code></dd></div>`).join('');
  const help = guided.executionPlanHint === 'staged'
    ? '入口要求指定运行步骤。可在运行计划中配置 freeze、run 和 report。'
    : '可配置入口参数、数据别名和运行步骤。';
  const content = unconfigured ? `<p class="short-info">${help}</p>`
    : `<ol class="execution-step-list" aria-label="本轮执行步骤">${steps}</ol>${mappings ? `<dl class="execution-input-list" aria-label="输入映射">${mappings}</dl>` : ''}`;
  setSection('execution-plan-slot', panel('实验运行计划', 'plan', content, action));
}

function experimentNumber(value) {
  if (Math.abs(value) > 0 && Math.abs(value) < 0.00001) return value.toExponential(5);
  return value.toLocaleString('zh-CN', { maximumSignificantDigits: 12 });
}

function experimentResultTable(metrics) {
  if (!metrics.length) return '';
  const rows = metrics.map((row) => {
    const value = asNumber(row.value);
    const target = asNumber(row.target);
    const step = asNumber(row.step);
    const count = asNumber(row.observationCount);
    const direction = row.direction === 'min' ? '≤ ' : row.direction === 'max' ? '≥ ' : '';
    const threshold = target === null ? '未设置' : direction + experimentNumber(target);
    const gap = target === null || value === null || row.met !== false ? 0 : Math.abs(value - target);
    let verdict = '未设置目标';
    if (value === null) verdict = '待测量';
    else if (row.met === true) verdict = '达标';
    else if (row.met === false) verdict = gap ? `未达标 · 差 ${experimentNumber(gap)}` : '未达标';
    return `<tr><th scope="row">${esc(row.name)}</th><td>${value === null ? '未上报' : experimentNumber(value)}</td><td>${threshold}</td><td>${verdict}</td><td>${step === null ? '—' : numberLabel(step)}</td><td>${count === null ? '—' : numberLabel(count)}</td></tr>`;
  }).join('');
  return `<div class="table-wrap" role="region" aria-label="本轮指标记录" tabindex="0"><table class="evidence-table result-metrics"><thead><tr><th scope="col">指标</th><th scope="col">末次值</th><th scope="col">目标</th><th scope="col">判定</th><th scope="col">末次步骤</th><th scope="col">上报次数</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function resultAnalysisSections(analysis) {
  const sections = [
    ['observations', '观测结果'], ['interpretation', '结果解读'],
    ['limitations', '局限与证据缺口'], ['nextSteps', '下一轮验证建议'],
  ];
  return sections.map(([key, label]) => {
    const items = guidedList(analysis?.[key]).filter((item) => typeof item === 'string' && item.trim());
    if (!items.length) return '';
    const list = key === 'nextSteps' ? 'ol' : 'ul';
    return `<section><h4>${label}</h4><${list}>${items.map((item) => `<li>${esc(item)}</li>`).join('')}</${list}></section>`;
  }).join('');
}

function renderExperimentResult(task) {
  const result = task.guided?.experimentResult;
  if (!result) {
    setSection('result-slot', '');
    return;
  }
  const code = asNumber(result.exitCode);
  const count = asNumber(result.metricCount) ?? 0;
  const exitLabel = code === null ? '未记录退出码' : code === 0 ? '正常退出 · 0' : `非零退出 · ${numberLabel(code)}`;
  const execution = result.executionReached === false ? `未进入实验执行 · ${code === null ? '未记录退出码' : `退出码 ${numberLabel(code)}`}` : exitLabel;
  const metrics = guidedList(result.metrics);
  const partial = count > 0 && ((code !== null && code !== 0) || result.executionReached === false);
  const notes = [result.outcomeReason];
  if (count === 0) notes.push('本轮没有上报可用于评估的指标。');
  else if (partial) notes.push('以下仅为本轮已上报的部分记录，实验尚无完整结果。');
  else if (result.evaluationReason !== result.outcomeReason) notes.push(result.evaluationReason);
  const duration = asNumber(result.durationSeconds);
  const elapsed = duration === null ? '' : `<div><dt>本轮用时</dt><dd>${numberLabel(duration)} 秒</dd></div>`;
  const meta = `<dl class="experiment-result-meta"><div><dt>实验轮次</dt><dd>第 ${numberLabel(result.attempt)} 轮</dd></div><div><dt>执行结果</dt><dd>${esc(execution)}</dd></div><div><dt>已上报指标</dt><dd>${numberLabel(count)} 项</dd></div>${elapsed}</dl>`;
  const messages = guidedList(task.guided.decisionChat);
  const saved = task.guided.experimentAnalysis;
  const latest = saved?.resultAnalysis?.attempt === result.attempt ? saved
    : [...messages].reverse().find((message) => message.role === 'assistant' && message.resultAnalysis?.attempt === result.attempt);
  const report = latest ? `<section class="experiment-ai-report"><h3>AI 实验分析</h3><p class="result-analysis-summary">${esc(latest.text)}</p><div class="result-analysis-sections">${resultAnalysisSections(latest.resultAnalysis)}</div></section>` : '';
  const pending = task.guided.decisionChatPending || decisionChats.get(task.id)?.pending;
  const label = latest ? '重新分析本轮实验结果' : '分析本轮实验结果';
  const action = !task.archivedAt && task.guided.canAnalyzeExperiment ? `<button type="button" class="button secondary" data-action="analyze-experiment-result"${pending || busy.has('decide') ? ' disabled' : ''}>${pending ? '等待 AI 回复…' : label}</button>` : '';
  const noteHtml = notes.filter(Boolean).map((note) => `<p class="submission-note">${esc(note)}</p>`).join('');
  setSection('result-slot', panel('本轮实验结果', 'chart', `${meta}${noteHtml}${experimentResultTable(metrics)}${report}`, action));
}

function decisionChatSuggestions(task, messages) {
  const changes = new Map();
  if (!task.guided?.canEditDatasetSources || !task.guided.canDiscussDecision || busy.has('decide')) return changes;
  const latest = messages.at(-1);
  if (latest?.role !== 'assistant') return changes;
  const current = new Map(guidedList(task.guided.datasets).map(({ name, source }) => [name, source]));
  for (const { name, source } of guidedList(latest.datasetSuggestions)) {
    if (current.has(name) && source !== current.get(name) && typeof source === 'string' && /^(\/|https:\/\/)/i.test(source)) {
      changes.set(name, source);
    }
  }
  return changes;
}

function canUseResearchChat(task) {
  return Boolean(task?.guided && !task.archivedAt && (task.guided.canResearchChat ?? task.guided.canDiscussDecision));
}

function renderDecisionChatLauncher(task) {
  const launcher = $('task-research-chat');
  launcher.hidden = !task?.guided;
  const open = Boolean(task && decisionChatEditor?.taskId === task.id && decisionChatEditor.dialog.open);
  const pending = Boolean(task && (decisionChats.get(task.id)?.pending || task.guided?.decisionChatPending));
  launcher.setAttribute('aria-expanded', String(open));
  launcher.setAttribute('aria-label', pending ? '研究对话，正在回复' : '研究对话');
  launcher.classList.toggle('chat-reply-pending', pending);
}

function decisionChatFileSearch(search) {
  const statuses = { complete: '已完成', partial: '部分完成', failed: '失败' };
  if (!search || typeof search.status !== 'string' || !Object.hasOwn(statuses, search.status) || typeof search.root !== 'string') return '';
  const isPath = (path) => typeof path === 'string' && path.startsWith('/');
  const candidateLabels = { dataset: '数据集候选', model: '模型候选', file: '文件候选' };
  const inventoryLabels = { directory: '目录', file: '文件', link: '符号链接' };
  const candidates = guidedList(search.candidates).filter((item) => typeof item?.kind === 'string' && Object.hasOwn(candidateLabels, item.kind) && isPath(item.path)).slice(0, 12);
  const inventory = guidedList(search.inventory).filter((item) => typeof item?.kind === 'string' && Object.hasOwn(inventoryLabels, item.kind) && isPath(item.path)).slice(0, 12);
  const rendered = new Set(candidates.map((item) => item.path));
  const paths = guidedList(search.paths).filter((path) => isPath(path) && !rendered.has(path)).slice(0, 12);
  const note = typeof search.message === 'string' && search.message ? `<p>${esc(search.message)}</p>` : '';
  const groups = Object.entries(candidateLabels).map(([kind, label]) => {
    const items = candidates.filter((item) => item.kind === kind);
    if (!items.length) return '';
    const rows = items.map((item) => {
      const signals = guidedList(item.signals).filter((value) => typeof value === 'string').slice(0, 4);
      const description = [item.nameMatched ? '名称匹配' : '', ...signals].filter(Boolean);
      return `<li><code>${esc(item.path)}</code>${description.length ? ` <span class="short-info">${esc(description.join(' · '))}</span>` : ''}</li>`;
    }).join('');
    return `<details open><summary>${label}（${items.length}）</summary><ul>${rows}</ul></details>`;
  }).join('');
  const matches = paths.length ? `<details${paths.length === 1 ? ' open' : ''}><summary>匹配路径（${paths.length}）</summary><ul>${paths.map((path) => `<li><code>${esc(path)}</code></li>`).join('')}</ul></details>` : '';
  const overview = inventory.length ? `<details${candidates.length || paths.length ? '' : ' open'}><summary>目录概览（${inventory.length}）</summary><ul>${inventory.map((item) => `<li><code>${esc(item.path)}</code> <span class="short-info">${inventoryLabels[item.kind]}</span></li>`).join('')}</ul></details>` : '';
  return `<section class="decision-chat-search" aria-label="远程文件搜索"><h3>远程文件搜索 <span>${statuses[search.status]}</span></h3><p>目录 <code>${esc(search.root)}</code></p>${note}${groups}${matches}${overview}</section>`;
}

function decisionChatProposal(proposal, actionable) {
  const statuses = { pending: '待确认', applied: '已提交', dismissed: '已忽略', stale: '已失效' };
  if (typeof proposal?.label !== 'string' || typeof proposal.id !== 'string'
      || !Object.hasOwn(statuses, proposal.status)) return '';
  const buttons = actionable && proposal.status === 'pending'
    ? `<div class="decision-chat-action-buttons"><button type="button" class="button primary" data-action="apply-chat-proposal" data-id="${esc(proposal.id)}">确认执行</button><button type="button" class="button secondary" data-action="dismiss-chat-proposal" data-id="${esc(proposal.id)}">忽略</button></div>` : '';
  return `<section class="decision-chat-proposal" aria-label="建议操作"><div><strong>${esc(proposal.label)}</strong><span class="short-info">${statuses[proposal.status]}</span></div>${proposal.detail ? `<p>${esc(proposal.detail)}</p>` : ''}${buttons}</section>`;
}

function decisionChatCommands(task, pending, stopPending) {
  const guided = task.guided;
  const reproduction = guided.baselineReproduction?.status;
  const commands = { stop: '停止任务', resume: '继续当前步骤',
    start_baseline: ['optional', 'skipped'].includes(reproduction) ? '开始文献方法重现' : '重试文献方法重现',
    skip_baseline: '直接实现新方法', regenerate_candidate: '重新生成新方法代码', run_experiment: '运行实验' };
  const routes = guidedList(guided.inputRequirements?.routes);
  if (!routes.length || routes.some((route) => route.id === guided.evaluationRoute?.id)) {
    commands.prepare_resources = '自动准备并继续';
  }
  return guidedList(guided.decisionChatActions).filter((action) => Object.hasOwn(commands, action)).map((action) => {
    const command = commands[action];
    const disabled = action === 'stop' ? stopPending : pending;
    return `<button type="button" class="button secondary" data-action="decision-chat-command" data-command="${esc(command)}"${disabled ? ' disabled' : ''}>${esc(command)}</button>`;
  }).join('');
}

function renderDecisionChat(task) {
  const editor = decisionChatEditor;
  if (!editor?.dialog.open) return;
  if (task?.id !== editor.taskId) {
    closeTaskDecisionChat();
    return;
  }
  const state = decisionChats.get(task.id);
  const writable = canUseResearchChat(task);
  const pending = state.pending || task.guided?.decisionChatPending;
  const awaiting = pending || state.stopPending || busy.has('decide');
  const phase = task.phase || statusLabels[task.status] || '等待任务状态';
  const percent = asNumber(task.progress);
  const live = [view.online ? '' : '上次状态', phase,
    percent === null ? '' : `${Math.round(Math.max(0, Math.min(percent, 100)))}%`].filter(Boolean).join(' · ');
  if (editor.phase.textContent !== live) editor.phase.textContent = live;
  const messages = guidedList(task.guided?.decisionChat);
  const changes = awaiting ? new Map() : decisionChatSuggestions(task, messages);
  const activeProposal = messages.findLast((message) => message.role === 'assistant' && message.actionProposal?.status === 'pending');
  const transcript = messages.length ? `<ol class="decision-chat-messages">${messages.map((message) => {
    const { role, text, time, resultAnalysis, fileSearch, actionProposal, taskAction } = message;
    const researcher = role === 'user';
    const stamp = timeLabel(time);
    const analysis = !researcher && resultAnalysis;
    const attempt = analysis ? `<span class="short-info">第 ${numberLabel(analysis.attempt)} 轮实验分析</span>` : '';
    const detail = analysis ? resultAnalysisSections(analysis) : '';
    const evidence = role === 'assistant' ? decisionChatFileSearch(fileSearch) : '';
    const proposal = role === 'assistant' ? decisionChatProposal(actionProposal, writable && !awaiting && message === activeProposal) : '';
    const author = researcher ? '研究者' : taskAction ? '平台' : 'AI';
    return `<li class="decision-chat-message${researcher ? ' decision-chat-researcher' : ''}"><header><strong>${author}</strong>${attempt}${stamp ? `<time datetime="${esc(time)}">${esc(stamp)}</time>` : ''}</header><p>${esc(text)}</p>${detail ? `<div class="result-analysis-sections">${detail}</div>` : ''}${evidence}${proposal}</li>`;
  }).join('')}</ol>` : '<p class="decision-chat-empty">可以询问当前进度、讨论实验结果，或提出下一步操作。</p>';
  const review = changes.size ? `<section class="decision-chat-paths"><h3>AI 建议的数据来源</h3><dl>${[...changes].map(([name, source]) => `<div><dt>${esc(name)}</dt><dd>${esc(source)}</dd></div>`).join('')}</dl><button type="button" class="button secondary" data-action="review-decision-data-sources">核对数据来源</button></section>` : '';
  const html = transcript + review;
  if (html !== editor.rendered) {
    const history = editor.history;
    const before = history.scrollTop;
    const follow = editor.rendered === null || history.scrollHeight - history.clientHeight - before < 48;
    editor.rendered = html;
    history.innerHTML = html;
    history.scrollTop = follow ? history.scrollHeight : before;
  }
  editor.label.hidden = !writable;
  editor.send.parentElement.hidden = !writable;
  editor.send.disabled = awaiting || !writable || !state.draft.trim();
  editor.progress.disabled = state.statusPending || !writable;
  editor.input.readOnly = Boolean(awaiting);
  const commands = writable ? decisionChatCommands(task, awaiting, state.stopPending || busy.has('stop')) : '';
  editor.commands.hidden = !commands;
  if (editor.commandList !== commands) {
    editor.commandList = commands;
    editor.commands.lastElementChild.innerHTML = commands;
  }
  if (editor.input.value !== state.draft) editor.input.value = state.draft;
  const status = task.archivedAt ? '任务已归档，可查看已有对话。' : state.stopPending ? '正在请求停止任务…'
    : state.statusPending ? '正在读取进度…' : pending ? '正在回复…' : !writable ? '当前可查看已有对话。' : '';
  if (editor.status.textContent !== status) editor.status.textContent = status;
  editor.status.hidden = !status;
  if (editor.error.textContent !== state.error) editor.error.textContent = state.error;
  editor.error.hidden = !state.error;
  editor.retryAnalysis.hidden = !state.failedAnalysis || awaiting || !task.guided?.canAnalyzeExperiment;
}

function renderDecisionChatUpdate(task) {
  renderDecisionChat(task);
  renderDecisionChatLauncher(task);
  renderExperimentResult(task);
}

async function sendDecisionChat(taskId, state, payload, keepDraft = false) {
  const current = view.detail;
  const resultsMode = payload.mode === 'results';
  const statusRequest = payload.action === 'status';
  const stopRequest = !resultsMode && payload.message === '停止任务';
  const activeKey = statusRequest ? 'statusPending' : stopRequest ? 'stopPending' : 'pending';
  if ((!payload.message && !payload.action) || state[activeKey] || current?.id !== taskId
      || !(resultsMode ? current.guided?.canAnalyzeExperiment : canUseResearchChat(current))) return;
  if (!statusRequest && !stopRequest && (current.guided?.decisionChatPending || state.stopPending || busy.has('decide'))) return;
  const epoch = authEpoch;
  const submittedDraft = state.draft;
  state[activeKey] = true;
  state.error = '';
  if (!statusRequest && !stopRequest) state.failedAnalysis = false;
  renderDecisionChatUpdate(current);
  try {
    const timeout = statusRequest || stopRequest || payload.action ? enqueueTimeoutMs : decisionChatTimeoutMs;
    const result = await request(`/api/tasks/${encodeURIComponent(taskId)}/decision-chat`, payload, true, timeout);
    if (epoch !== authEpoch) return;
    const reply = guidedList(result.messages).at(-1);
    if (reply?.role !== 'assistant') throw new Error('未收到完整的对话记录，请刷新任务后再试。');
    const latest = view.detail;
    if (latest?.id === taskId && latest.guided) {
      const savedReply = guidedList(latest.guided.decisionChat).at(-1);
      if (!savedReply || Date.parse(savedReply.time) <= Date.parse(reply.time)) {
        latest.guided.decisionChat = result.messages;
        if (!statusRequest && !stopRequest) latest.guided.decisionChatPending = false;
      }
      const savedAnalysis = latest.guided.experimentAnalysis;
      if (resultsMode && reply.resultAnalysis && reply.resultAnalysis.attempt === latest.guided.experimentResult?.attempt
          && (!savedAnalysis || Date.parse(savedAnalysis.time) <= Date.parse(reply.time))) {
        latest.guided.experimentAnalysis = reply;
      }
    }
    if (!resultsMode && (payload.message || statusRequest) && !keepDraft && state.draft === submittedDraft) state.draft = '';
  } catch (error) {
    if (epoch === authEpoch) {
      state.error = error.message;
      if (!statusRequest && !stopRequest) state.failedAnalysis = resultsMode;
    }
  } finally {
    if (epoch === authEpoch) {
      state[activeKey] = false;
      if (view.detail?.id === taskId) renderDecisionChatUpdate(view.detail);
      void refresh();
    }
  }
}

function installDecisionChatResizer(dialog) {
  const handle = dialog.querySelector('.decision-chat-resize');
  const host = dialog.parentElement;
  const minWidth = 320;
  const maxWidth = () => Math.max(minWidth, decisionChatSplitViewport.matches
    ? host.clientWidth - 376
    : document.documentElement.clientWidth - 24);
  try {
    if (decisionChatWidth === null) {
      const stored = Number(localStorage.getItem(decisionChatWidthKey));
      if (Number.isInteger(stored) && stored >= minWidth) decisionChatWidth = stored;
    }
  } catch {
    // The current tab keeps its width when browser storage is unavailable.
  }
  if (decisionChatWidth !== null) host.style.setProperty('--decision-chat-user-width', `${decisionChatWidth}px`);

  function saveWidth() {
    try {
      localStorage.setItem(decisionChatWidthKey, String(decisionChatWidth));
    } catch {
      // The width remains available in the current tab.
    }
  }
  const currentWidth = () => Math.round(dialog.getBoundingClientRect().width);
  function resizeTo(width) {
    const next = Math.min(maxWidth(), Math.max(minWidth, Math.round(width)));
    if (next === currentWidth()) return false;
    decisionChatWidth = next;
    host.style.setProperty('--decision-chat-user-width', `${next}px`);
    return true;
  }

  let drag = null;
  handle.addEventListener('pointerdown', (event) => {
    if (event.button !== 0 || !event.isPrimary || drag) return;
    handle.setPointerCapture(event.pointerId);
    drag = { id: event.pointerId, x: event.clientX, width: currentWidth(), changed: false };
    dialog.classList.add('is-resizing');
    handle.focus({ preventScroll: true });
    event.preventDefault();
  });
  handle.addEventListener('pointermove', (event) => {
    if (drag?.id !== event.pointerId) return;
    if (resizeTo(drag.width + drag.x - event.clientX)) drag.changed = true;
  });
  function finishDrag(event) {
    if (!drag || (event && drag.id !== event.pointerId)) return;
    if (drag.changed) saveWidth();
    drag = null;
    dialog.classList.remove('is-resizing');
  }
  for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) {
    handle.addEventListener(type, finishDrag);
  }
  handle.addEventListener('keydown', (event) => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const step = event.shiftKey ? 80 : 24;
    const next = event.key === 'Home' ? minWidth : event.key === 'End' ? maxWidth()
      : currentWidth() + (event.key === 'ArrowLeft' ? step : -step);
    if (resizeTo(next)) saveWidth();
  });
  let measuredWidth;
  const observer = new ResizeObserver(() => {
    const width = currentWidth();
    handle.setAttribute('aria-valuemin', String(minWidth));
    handle.setAttribute('aria-valuemax', String(maxWidth()));
    handle.setAttribute('aria-valuenow', String(Math.max(minWidth, width)));
    if (width !== measuredWidth && view.detail) drawChart(view.detail);
    measuredWidth = width;
  });
  observer.observe(dialog);
  observer.observe(host);
  return () => {
    finishDrag();
    observer.disconnect();
  };
}

function closeTaskDecisionChat(restoreFocus = false) {
  const editor = decisionChatEditor;
  if (!editor) return;
  decisionChatEditor = null;
  editor.stopResizing();
  editor.dialog.close();
  editor.dialog.remove();
  renderDecisionChatLauncher(view.detail);
  if (restoreFocus && view.detail?.id === editor.taskId) {
    const opener = editor.opener?.isConnected && !editor.opener.disabled ? editor.opener
      : $('task-research-chat');
    opener?.focus({ preventScroll: true });
  }
}

function openTaskDecisionChat(task, opener) {
  if (!task.guided) return;
  if (decisionChatEditor?.taskId === task.id && decisionChatEditor.dialog.open) {
    decisionChatEditor.collapse.focus({ preventScroll: true });
    return;
  }
  closeTaskDecisionChat();
  let state = decisionChats.get(task.id);
  if (!state) {
    state = { draft: '', pending: false, statusPending: false, stopPending: false, error: '', failedAnalysis: false };
    decisionChats.set(task.id, state);
  }
  const dialog = document.createElement('dialog');
  dialog.id = 'task-research-chat-dialog';
  dialog.className = 'decision-chat-dialog';
  dialog.setAttribute('aria-labelledby', 'task-decision-chat-title');
  dialog.innerHTML = `<div class="decision-chat-resize" role="separator" aria-orientation="vertical" aria-label="调整研究对话宽度"
    aria-controls="task-research-chat-content" tabindex="0" title="左右拖动调整宽度"></div>
  <form id="task-research-chat-content" method="post">
    <header class="dialog-head"><div><h2 id="task-decision-chat-title">研究对话</h2><p title="${esc(task.title)}">${esc(task.title)}</p></div><button type="button" class="button secondary" data-action="close-decision-chat">收起</button></header>
    <div class="decision-chat-progress"><span>当前阶段</span><strong data-chat-phase></strong></div>
    <div class="dialog-body decision-chat-history" aria-label="对话记录" role="region" tabindex="0"></div>
    <div class="decision-chat-composer">
      <p class="short-info" role="status" aria-live="polite" hidden></p>
      <p class="form-error" role="alert" hidden></p>
      <button type="button" class="button secondary decision-chat-retry" data-action="analyze-experiment-result" hidden>重试结果分析</button>
      <details class="decision-chat-commands" hidden><summary>任务指令</summary><div></div></details>
      <label>消息<textarea name="message" rows="3" maxlength="4000" placeholder="例如，当前卡在哪一步？请在共享资产目录找已有模型。" required></textarea></label>
    </div>
    <footer class="dialog-foot"><button type="button" class="button secondary" data-action="decision-chat-progress">询问进度</button><button type="submit" class="button primary">发送</button></footer>
  </form>`;
  $('platform-shell').querySelector('.main').append(dialog);
  const form = dialog.querySelector('form');
  const input = form.elements.message;
  const editor = {
    dialog, taskId: task.id, input, opener, rendered: null,
    stopResizing: installDecisionChatResizer(dialog),
    collapse: dialog.querySelector('[data-action="close-decision-chat"]'),
    label: input.closest('label'),
    send: form.querySelector('[type="submit"]'),
    history: dialog.querySelector('.decision-chat-history'),
    phase: dialog.querySelector('[data-chat-phase]'),
    progress: dialog.querySelector('[data-action="decision-chat-progress"]'),
    commands: dialog.querySelector('.decision-chat-commands'),
    status: dialog.querySelector('[role="status"]'),
    error: dialog.querySelector('[role="alert"]'),
    retryAnalysis: dialog.querySelector('.decision-chat-retry'),
  };
  decisionChatEditor = editor;
  dialog.addEventListener('close', () => {
    if (decisionChatEditor === editor) closeTaskDecisionChat();
  }, { once: true });
  dialog.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape' || event.isComposing) return;
    event.preventDefault();
    closeTaskDecisionChat(true);
  });
  input.addEventListener('input', () => {
    state.draft = input.value;
    editor.send.disabled = input.readOnly || !state.draft.trim();
  });
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    state.draft = input.value;
    const message = state.draft.trim();
    return sendDecisionChat(task.id, state, message === '查看进度' ? { action: 'status' } : { message });
  });
  dialog.show();
  renderDecisionChat(task);
  renderDecisionChatLauncher(task);
  if (!editor.label.hidden && !editor.input.readOnly) input.focus({ preventScroll: true });
}

function analyzeExperimentResult(task, opener) {
  if (!task.guided?.canAnalyzeExperiment) return;
  openTaskDecisionChat(task, opener);
  const state = decisionChats.get(task.id);
  if (decisionChatEditor?.taskId === task.id && state) return sendDecisionChat(task.id, state, { mode: 'results', message: resultAnalysisMessage });
}

function reviewDecisionChatSources(task) {
  const editor = decisionChatEditor;
  if (editor?.taskId !== task.id || decisionChats.get(task.id)?.pending || task.guided?.decisionChatPending) return;
  const changes = decisionChatSuggestions(task, guidedList(task.guided?.decisionChat));
  if (!changes.size) return;
  closeTaskDecisionChat();
  openTaskDatasetSources(task, changes);
}

function openTaskDatasetSources(task, suggested = new Map(), requiredAlias = '') {
  if (!task.guided?.canEditDatasetSources || busy.has('decide') || $('task-dataset-sources-dialog')) return;
  const datasets = task.guided.datasets;
  const preparing = task.guided.stage === 'data_error';
  const retryLabel = preparing ? '保存并重新准备' : '保存并继续验证';
  const dialog = document.createElement('dialog');
  dialog.id = 'task-dataset-sources-dialog';
  dialog.className = 'editing-dialog';
  dialog.setAttribute('aria-labelledby', 'task-dataset-sources-title');
  const fields = datasets.map(({ name, source }, index) => `<div class="selected-source-row">
    <label>${esc(name)}<input name="source-${index}" value="${esc(suggested.get(name) || source)}" maxlength="1600" placeholder="https://… 或 /data/…" spellcheck="false" required></label>
    <button type="button" class="button secondary" data-remove-source="${index}" aria-label="移除 ${esc(name)}">移除</button>
  </div>`).join('');
  const help = suggested.size ? '已带入对话建议，请核对数据集、任务类型和评测划分。' : '填写公开 HTTPS 直链，或实验服务器上文件或目录的 Linux 绝对路径。';
  const additions = `<section class="manual-dataset-panel" aria-label="新增实验输入">
    <div class="github-dataset-heading"><h4>新增实验输入</h4><button type="button" class="button secondary" data-add-source>添加文件或目录</button></div>
    <div class="manual-dataset-rows" data-added-sources></div>
  </section>`;
  const regenerateOption = task.guided.design
    ? '<label class="check-label"><input type="checkbox" name="regenerate">继续验证时按已确认的输入重新生成实验代码</label>' : '';
  dialog.innerHTML = `<form id="task-dataset-sources-form" method="post">
    <header class="dialog-head"><div><h2 id="task-dataset-sources-title">补充或更换数据来源</h2><p>${help}平台会先复用实验服务器上的文件，再下载和上传缺失的数据。</p></div></header>
    <div class="dialog-body">
      <section class="manual-dataset-panel" aria-label="已选数据来源">
        <div class="github-dataset-heading"><h4>已选数据来源</h4><span data-source-count aria-live="polite"></span></div>
        <p>保存后仅移除本任务的绑定，不会删除服务器文件或共享缓存。请至少保留一个数据来源。</p>
        ${fields}
        <p data-mapping-warning role="status" hidden></p>
      </section>
      ${additions}${regenerateOption}<p id="task-dataset-sources-error" class="form-error" role="alert" hidden></p>
    </div>
    <footer class="dialog-foot"><button type="button" class="button secondary" data-action="close">取消</button><button type="submit" class="button secondary">仅保存</button><button type="submit" class="button primary" value="retry">${retryLabel}</button></footer>
  </form>`;
  document.body.append(dialog);
  const submitButton = dialog.querySelector('button[type="submit"]');
  const retryButton = dialog.querySelector('button[value="retry"]');
  const cancelButton = dialog.querySelector('[data-action="close"]');
  const addButton = dialog.querySelector('[data-add-source]');
  const addedSources = dialog.querySelector('[data-added-sources]');
  const removed = new Set();
  const plan = task.guided.executionPlan || {};
  const mapped = new Set([...guidedList(plan.inputs).map((item) => item.alias), plan.oasisConfig]);
  const updateSelection = () => {
    const count = datasets.length - removed.size + addedSources.children.length;
    addButton.disabled = count >= datasetSelectionLimit;
    dialog.querySelector('[data-source-count]').textContent = `共 ${count}/${datasetSelectionLimit} 项 · 待移除 ${removed.size} 项`;
    const affected = [...removed].map((index) => datasets[index].name).filter((name) => mapped.has(name));
    const warning = dialog.querySelector('[data-mapping-warning]');
    warning.hidden = !affected.length;
    warning.textContent = affected.length ? `运行计划正在使用「${affected.join('、')}」。移除后将清除对应的输入映射。要保留映射，请沿用原别名更换地址。` : '';
    $('task-dataset-sources-error').hidden = true;
  };
  for (const button of dialog.querySelectorAll('[data-remove-source]')) {
    const index = Number(button.dataset.removeSource);
    const row = button.closest('.selected-source-row');
    button.addEventListener('click', () => {
      if (removed.has(index)) removed.delete(index);
      else removed.add(index);
      const pending = removed.has(index);
      row.classList.toggle('pending-removal', pending);
      row.querySelector('input').disabled = pending;
      button.textContent = pending ? '撤销移除' : '移除';
      button.setAttribute('aria-label', `${button.textContent} ${datasets[index].name}`);
      updateSelection();
    });
  }
  addButton.addEventListener('click', () => {
    const row = document.createElement('div');
    row.className = 'manual-dataset-row';
    row.innerHTML = '<label>数据地址<input data-addition-source maxlength="1600" placeholder="https://… 或 /data/…" spellcheck="false"></label><label>数据别名（可选）<input data-addition-name maxlength="64" placeholder="留空自动生成" spellcheck="false"></label><button type="button" class="button secondary">移除</button>';
    row.querySelector('button').addEventListener('click', () => { row.remove(); updateSelection(); });
    addedSources.append(row);
    updateSelection();
    row.querySelector('input').focus();
  });
  updateSelection();
  dialog.addEventListener('cancel', (event) => { if (submitButton.disabled) event.preventDefault(); });
  dialog.addEventListener('close', () => dialog.remove());
  handleForm('task-dataset-sources-form', 'task-dataset-sources-error', async (_form, data, submitter) => {
    const retry = submitter === retryButton;
    const regenerate = retry && data.regenerate === 'on';
    const removals = [...removed].map((index) => ({ name: datasets[index].name, currentSource: datasets[index].source }));
    const kept = datasets.flatMap(({ name, source }, index) => removed.has(index) ? []
      : [{ name, currentSource: source, source: data[`source-${index}`].trim() }]);
    const changes = kept.filter(({ currentSource, source }) => currentSource !== source);
    const additions = normalizeManualDatasets(Array.from(addedSources.children, (row) => ({
      name: row.querySelector('[data-addition-name]').value,
      source: row.querySelector('[data-addition-source]').value,
    })), kept.map(({ name }) => name));
    if (removals.length && !kept.length && !additions.length) throw new Error('请先添加替代的数据来源，或撤销移除，至少保留一项。');
    if (kept.length + additions.length > datasetSelectionLimit) throw new Error('已选数据来源合计最多 16 条。');
    if (!changes.length && !additions.length && !removals.length && !regenerate) {
      if (retry) throw new Error('请先补充、更换或移除数据来源。');
      dialog.close();
      return;
    }
    cancelButton.disabled = true;
    retryButton.disabled = true;
    dialog.querySelector('.dialog-body').inert = true;
    try {
      await request(`/api/tasks/${encodeURIComponent(task.id)}/dataset-sources`, { changes, additions, removals, retry, regenerate });
      dialog.close();
      await refresh();
      showToast(regenerate ? '已安排按当前输入重新生成实验代码' : !retry ? '数据来源已更新'
        : preparing ? '数据来源已更新，已提交数据与模型准备' : '数据来源已更新，已提交继续验证');
    } finally {
      dialog.querySelector('.dialog-body').inert = false;
      cancelButton.disabled = false;
      retryButton.disabled = false;
    }
  });
  dialog.showModal();
  if (requiredAlias) {
    const existing = datasets.findIndex((row) => row.name === requiredAlias);
    if (existing >= 0) dialog.querySelector(`input[name="source-${existing}"]`).focus();
    else if (!addButton.disabled) {
      addButton.click();
      addedSources.querySelector('[data-addition-name]').value = requiredAlias;
    }
  }
  if (suggested.size) {
    const index = datasets.findIndex(({ name }) => suggested.has(name));
    dialog.querySelector(`input[name="source-${index}"]`)?.focus({ preventScroll: true });
  }
}

function openTaskExecutionPlan(task) {
  if (!task.guided?.canEditExecutionPlan || busy.has('decide') || $('task-execution-plan-dialog')) return;
  const plan = task.guided.executionPlan || {};
  const reviewOnly = task.guided.canReviewCandidate === true;
  const ignored = new Set(guidedList(task.guided.ignoredDatasetAliases));
  const ready = new Set([...guidedList(task.guided.datasets).filter(({ name }) => !ignored.has(name)).map(({ name }) => name),
    ...guidedList(task.guided.automaticResources).filter(({ state }) => state === 'ready').map(({ id }) => id)]);
  const route = task.guided.evaluationRoute?.id;
  const pending = reviewOnly ? guidedList(task.guided.inputRequirements?.requirements)
    .filter(({ alias, routeId }) => alias && (!routeId || routeId === route)).map(({ alias }) => alias) : [];
  const aliases = [...new Set([...ready, ...pending])];
  const aliasOptions = (selected, label) => `<option value="">${label}</option>${aliases.map((alias) =>
    `<option value="${esc(alias)}"${alias === selected ? ' selected' : ''}>${esc(alias)}${ready.has(alias) ? '' : '（待准备）'}</option>`).join('')}`;
  const mappingRow = ({ parameter = '', alias = '', pointer = '' } = {}) => `<div class="execution-mapping-row" data-plan-mapping>
    <label>参数名<input data-mapping="parameter" value="${esc(parameter)}" maxlength="64" placeholder="例如 annotations" spellcheck="false" required></label>
    <label>数据别名<select data-mapping="alias" required>${aliasOptions(alias, '选择数据别名')}</select></label>
    <label>JSON 指针（可选）<input data-mapping="pointer" value="${esc(pointer)}" maxlength="1000" placeholder="例如 /records" spellcheck="false"></label>
    <button type="button" class="button secondary" data-remove-mapping aria-label="移除这条输入映射">移除</button>
  </div>`;
  const modes = [['single', '单次入口'], ['staged', '冻结 → 运行 → 报告']];
  const mode = plan.mode || task.guided.executionPlanHint || 'single';
  const stageFields = executionStages.map(([step, label]) => `<label${step === 'run' ? '' : ' data-staged-only'}><span>${label} <code>${step}</code></span><textarea name="args-${step}" rows="3" maxlength="4128" spellcheck="false">${esc(guidedList(plan.arguments?.[step]).join('\n'))}</textarea></label>`).join('');
  const dialog = document.createElement('dialog');
  dialog.id = 'task-execution-plan-dialog';
  dialog.className = 'editing-dialog execution-plan-dialog';
  dialog.setAttribute('aria-labelledby', 'task-execution-plan-title');
  dialog.innerHTML = `<form id="task-execution-plan-form" method="post">
    <header class="dialog-head"><div><h2 id="task-execution-plan-title">实验运行计划</h2><p>保存前检查入口参数。继续验证时复用同一计划中已完成的步骤。</p></div></header>
    <div class="dialog-body">
      <label>运行模式<select name="mode">${modes.map(([key, label]) => `<option value="${key}"${mode === key ? ' selected' : ''}>${label}</option>`).join('')}</select></label>
      <fieldset><legend>输入映射</legend>
        <p class="field-help">按实验入口要求，将参数名映射到已授权的数据别名。指针以 / 开头，用于选取 JSON 文件内部的内容。</p>
        <div class="execution-mapping-list">${guidedList(plan.inputs).map(mappingRow).join('')}</div>
        <div><button type="button" class="button secondary" data-add-mapping${aliases.length ? '' : ' disabled'}>${icon('plus')}添加映射</button></div>
      </fieldset>
      <label>OASIS 配置别名（可选）<select name="oasisConfig">${aliasOptions(plan.oasisConfig, '不传入配置文件')}</select></label>
      <fieldset data-staged-only><legend>冻结清单（可选）</legend>
        <div class="form-grid">
          <label>清单在输出目录中的相对路径<input name="manifestPath" value="${esc(plan.manifestPath)}" maxlength="240" placeholder="例如 manifest.json" spellcheck="false"></label>
          <label>哈希的 JSON 指针<input name="manifestHashPointer" value="${esc(plan.manifestHashPointer)}" maxlength="1000" placeholder="例如 /manifest_hash" spellcheck="false"></label>
        </div>
        <p class="field-help">配置清单路径后可将清单哈希传给后续步骤。留空指针时使用文件的 SHA-256。</p>
      </fieldset>
      <details class="guided-details execution-stage-arguments"><summary>其他入口参数（可选）</summary>
        <p class="field-help">每行填写一个选项或值。数据目录、输出目录和已配置的输入由平台传入。</p>
        <div class="execution-argument-fields">${stageFields}</div>
      </details>
      <p id="task-execution-plan-error" class="form-error" role="alert" hidden></p>
    </div>
    <footer class="dialog-foot">
      <button type="button" class="button secondary" data-action="close">取消</button>
      ${reviewOnly ? '<button type="submit" class="button primary" value="save">保存运行计划</button>' : `<button type="submit" class="button secondary" value="save">仅保存</button>
      <button type="submit" class="button secondary" value="restart" data-staged-only>从冻结步骤重跑</button>
      <button type="submit" class="button primary" value="retry">保存并继续验证</button>`}
    </footer>
  </form>`;
  document.body.append(dialog);
  const form = $('task-execution-plan-form');
  const modeField = form.elements.namedItem('mode');
  const mappingList = form.querySelector('.execution-mapping-list');
  const addMapping = form.querySelector('[data-add-mapping]');
  const stagedControls = form.querySelectorAll('[data-staged-only]');
  const footerButtons = form.querySelectorAll('.dialog-foot button');
  let submitting = false;
  const sync = () => {
    const staged = modeField.value === 'staged';
    for (const control of stagedControls) control.hidden = !staged;
    addMapping.disabled = !aliases.length || mappingList.children.length >= 32;
  };
  modeField.addEventListener('change', sync);
  addMapping.addEventListener('click', () => {
    if (submitting || addMapping.disabled) return;
    mappingList.insertAdjacentHTML('beforeend', mappingRow());
    mappingList.lastElementChild.querySelector('[data-mapping="parameter"]').focus();
    sync();
  });
  mappingList.addEventListener('click', (event) => {
    const remove = event.target.closest('[data-remove-mapping]');
    if (!remove || submitting) return;
    remove.closest('[data-plan-mapping]').remove();
    sync();
    addMapping.focus();
  });
  dialog.addEventListener('cancel', (event) => { if (submitting) event.preventDefault(); });
  dialog.addEventListener('close', () => dialog.remove());
  handleForm('task-execution-plan-form', 'task-execution-plan-error', async (_form, data, submitter) => {
    if (submitting) return;
    const staged = data.mode === 'staged';
    const selectedStages = staged ? executionStages : executionStages.slice(1, 2);
    const inputs = [...mappingList.children].map((row) => Object.fromEntries(
      Array.from(row.querySelectorAll('[data-mapping]'), (field) => [
        field.dataset.mapping, field.dataset.mapping === 'pointer' ? field.value : field.value.trim(),
      ]),
    ));
    const argumentsByStage = Object.fromEntries(selectedStages.map(([step]) => [
      step, String(data[`args-${step}`] || '').split(/\r?\n/).filter((token) => token.length > 0),
    ]));
    const updated = {
      mode: data.mode, inputs, arguments: argumentsByStage, oasisConfig: data.oasisConfig,
      manifestPath: staged ? data.manifestPath.trim() : '',
      manifestHashPointer: staged ? data.manifestHashPointer : '',
    };
    const retry = submitter?.value === 'retry' || submitter?.value === 'restart';
    const restart = submitter?.value === 'restart';
    submitting = true;
    for (const button of footerButtons) button.disabled = true;
    try {
      await request(`/api/tasks/${encodeURIComponent(task.id)}/execution-plan`, { plan: updated, retry, restart }, true, enqueueTimeoutMs);
      dialog.close();
      await refresh();
      showToast(retry ? '运行计划已保存，任务已提交' : '运行计划已保存');
    } finally {
      submitting = false;
      for (const button of footerButtons) button.disabled = false;
    }
  });
  sync();
  dialog.showModal();
}

const guidedStageLabels = {
  literature: '检索与分析文献', choose: '选择研究点', data: '准备数据与模型', baseline: '重现文献方法',
  baseline_error: '文献方法重现待处理', baseline_review: '文献方法重现待处理', design: '实现新方法',
  protocol_review: '核对实验协议', candidate_review: '等待审核新方法代码', deploy: '部署实验代码',
  run: '运行实验', finished: '研究流程结束', literature_error: '文献分析待继续', data_error: '数据与模型准备待重试', design_error: '新方法实现待继续',
};
const experimentStages = {
  data: ['数据与模型准备', 'files'],
  baseline: ['文献方法重现', 'plan'],
  candidate: ['新方法实现', 'spark'],
  runtime: ['实验运行', 'play'],
};

function usesExperimentWorkspace(task) {
  return Boolean(task.guided?.selectedDirectionId || task.guided?.design);
}

function activeExperimentStage(task) {
  const guided = task.guided;
  const stage = task.status === 'stopped' && guided.resumeStage ? guided.resumeStage : guided.stage;
  if (['baseline', 'baseline_error', 'baseline_review'].includes(stage)) return 'baseline';
  if (['design', 'design_error', 'candidate_review', 'protocol_review'].includes(stage)) return 'candidate';
  if (stage === 'deploy' || stage === 'run' || (stage === 'finished' && (guided.design || guided.experimentResult?.executionReached))) {
    return 'runtime';
  }
  return 'data';
}

function selectedExperimentStage(task) {
  const active = activeExperimentStage(task);
  const selection = experimentStageSelections.get(task.id);
  return selection?.active === active ? selection.key : active;
}

function experimentStageState(task, key, active) {
  const guided = task.guided;
  if (key === 'baseline') {
    const result = guided.baselineReproduction;
    const stages = {
      optional: ['attention', '可选择'], pending: ['pending', '待重现'], running: ['active', '正在重现'],
      ready: ['ready', result?.mode === 'independent' ? '独立实现就绪' : '源码已核验'],
      needs_confirmation: ['attention', '待确认配置'], failed: ['attention', '待处理'],
      skipped: ['muted', '已跳过'], stopped: ['attention', '已暂停'],
    };
    const status = result?.status;
    return Object.hasOwn(stages, status) ? stages[status] : ['muted', guided.workflowVersion ? '待重现' : '未单独记录'];
  }
  if (key === 'data') {
    const states = { ready: ['ready', '已准备'], running: ['active', '准备中'], failed: ['attention', '待处理'],
      queued: ['active', '排队中'], stopped: ['attention', '已暂停'] };
    const status = guided.dataPreparation?.status;
    return Object.hasOwn(states, status) ? states[status] : ['pending', guided.design ? '未单独记录' : '待准备'];
  }
  if (key === 'candidate') {
    if (guided.stage === 'candidate_review') return ['attention', '待审核'];
    const implementation = guided.candidateImplementation?.status;
    if (implementation === 'failed' || implementation === 'stopped') return ['attention', '待继续'];
    if (implementation === 'running' || implementation === 'queued') return ['active', implementation === 'queued' ? '排队中' : '实现中'];
    if (guided.stage === 'design_error' || (active === key && task.status === 'stopped')) return ['attention', '待继续'];
    if (active === key && activeStatuses.includes(task.status)) return ['active', task.status === 'queued' ? '排队中' : '实现中'];
    return guided.design ? ['ready', '已有代码'] : ['pending', '待实现'];
  }
  if (task.status === 'completed') return ['ready', '已完成'];
  if (active === key && activeStatuses.includes(task.status)) return ['active', task.status === 'queued' ? '排队中' : '执行中'];
  if (guided.experimentResult?.executionReached === false) return ['pending', '未启动'];
  if (active === key && ['decision', 'stopped', 'failed'].includes(task.status)) return ['attention', '待处理'];
  return ['pending', '待运行'];
}

function renderExperimentNavigation(task) {
  const active = activeExperimentStage(task);
  const selected = selectedExperimentStage(task);
  const stages = Object.entries(experimentStages).map(([key, [label, symbol]]) => {
    const [state, caption] = experimentStageState(task, key, active);
    return `<li><button type="button" class="experiment-stage-tab" id="experiment-tab-${key}" data-action="experiment-stage" data-option="${key}" data-state="${state}" aria-pressed="${selected === key}"${active === key ? ' aria-current="step"' : ''} aria-controls="experiment-stage-detail">${icon(symbol)}<span><strong>${label}</strong><small>${caption}</small></span></button></li>`;
  }).join('');
  const headingAction = active !== selected
    ? '<button type="button" class="button secondary" data-action="experiment-stage">回到当前阶段</button>'
    : `<span class="short-info">当前阶段 · ${experimentStages[active][0]}</span>`;
  setSection('experiment-navigation-slot', `<section class="panel experiment-navigation" aria-label="实验工作台"><header class="panel-head"><div>${icon('plan')}<h3>实验工作台</h3></div>${headingAction}</header><nav aria-label="实验阶段"><ul>${stages}</ul></nav></section>`);
}
const paperProgressLabels = {
  pending: '等待分析', reading: '读取资料', analysing: '提取证据', done: '已分析', unavailable: '资料不足',
  retrying: '重试中', paused: '已暂停',
};

function guidedRecoveryStage(task) {
  const guided = task.guided;
  if (!guided) return '';
  if (task.status === 'stopped') return ['literature', 'choose', 'data', 'design'].includes(guided.resumeStage) ? guided.resumeStage : '';
  if (task.status !== 'guided_error') return '';
  return ({ literature_error: 'literature', design_error: 'design' })[guided.stage] || '';
}

function guidedList(value) {
  return Array.isArray(value) ? value : [];
}

function guidedText(value) {
  if (Array.isArray(value)) return value.map(guidedText).filter(Boolean).join('\n');
  if (value && typeof value === 'object') return Object.entries(value).map(([key, item]) => `${key} ${guidedText(item)}`).join('\n');
  return value === null || value === undefined ? '' : String(value);
}

function guidedFacts(entries) {
  const facts = entries.map(([label, value]) => [label, guidedText(value)]).filter(([, text]) => text);
  return facts.length ? `<dl class="reference-facts">${facts.map(([label, text]) => `<div><dt>${esc(label)}</dt><dd>${esc(text)}</dd></div>`).join('')}</dl>` : '';
}

function guidedFold(key, title, content) {
  return `<details class="guided-details" data-guided-fold="${esc(key)}"><summary>${esc(title)}</summary>${content}</details>`;
}

function guidedDeployment(task) {
  const guided = task.guided;
  const explicit = guided.remotePath || guided.deploymentPath || guided.deployment?.path || guided.remoteDirectory;
  if (explicit) return guidedText(explicit);
  const pattern = /(?:远程工作目录|远程实验目录|远程部署目录|部署目录|实验目录)\s*[：:]\s*(\/[^\r\n]+)/;
  for (const log of [...(task.logs || [])].reverse()) {
    const match = String(log.message || '').match(pattern);
    if (match) return match[1].trim();
  }
  return '';
}

function guidedServerDirectories(task) {
  const guided = task.guided;
  const run = guidedText(guided.remotePath);
  const legacyProject = (run || guidedDeployment(task)).match(/^(.*\/research-[a-f0-9]{32})\/attempt-\d+-[a-f0-9]+$/)?.[1];
  const directories = [
    ['project', '任务项目目录', guided.remoteProjectPath || legacyProject, 'data-primary-directory'],
    ['run', '本轮实验目录', run],
    ['output', '实验输出目录', guided.remoteOutputPath],
  ].filter(([, , path]) => typeof path === 'string' && path.startsWith('/'));
  const content = directories.length
    ? `<dl>${directories.map(([kind, label, path, primary]) => `<div data-server-directory${primary ? ` ${primary}` : ''}><dt>${label}</dt><dd><code>${esc(path)}</code><button type="button" class="button secondary" data-action="copy-server-directory" data-option="${kind}" aria-label="复制${label}">复制</button></dd></div>`).join('')}</dl>`
    : '<p>任务项目目录将在平台首次连接实验服务器并创建目录后显示。</p>';
  return `<section class="guided-server-directories" aria-label="实验服务器目录"><h4>实验服务器目录</h4>${content}</section>`;
}

function guidedMediaVerification(check, evidence) {
  const statuses = { verified: '视频核验通过', missing: '视频未匹配', mismatch: '视频与标注不符', ambiguous: '视频目录待确认', incomplete: '视频核验未完成' };
  const count = Number.isInteger(check.matched) && Number.isInteger(check.total) && check.total > 0
    ? ` · ${numberLabel(check.matched)}/${numberLabel(check.total)} 个视频通过核验` : '';
  const paths = Number.isInteger(check.matchedPaths) && Number.isInteger(check.total) && check.total > 0
    ? ` · 路径匹配 ${numberLabel(check.matchedPaths)}/${numberLabel(check.total)}` : '';
  const detail = check.detail || evidence;
  const cutoff = check.timePolicy === 'clip-at-video-end' && check.clampedVideos > 0
    ? ` · ${numberLabel(check.clampedVideos)} 项采用实际片尾，原标注保留` : '';
  const file = check.shape === 'file';
  const label = file ? '核验文件路径' : '核验目录路径';
  const path = typeof check.path === 'string' && check.path.startsWith('/')
    ? `<dl><div data-server-directory><dt>${label}</dt><dd><code>${esc(check.path)}</code><button type="button" class="button secondary" data-action="copy-server-directory" data-id="${esc(check.alias)}" data-option="${file ? 'media-file' : 'media-directory'}" aria-label="复制${label}">复制</button></dd></div></dl>` : '';
  return `<br>${esc(statuses[check.status] || '视频核验待处理')}${count}${paths}${cutoff}${detail ? `<br>${esc(detail)}` : ''}${path}`;
}

function dependencyDiagram(guided, scope) {
  const plan = guided.dependencyPlan;
  if (!plan || scope === 'baseline') return '';
  const progress = guided.dependencyProgress || {};
  const pilot = progress['@pilot'];
  const states = { passed: '已通过', failed: '未通过', running: '正在执行', built: '已生成并核验',
    reused: '已复用并核验', initialized: '已初始化' };
  const stage = { freeze: '冻结', run: '运行', report: '报告' };
  const badge = row => `<span class="dep-status" data-status="${esc(row?.status || '')}">${esc(states[row?.status] || '待执行')}${row?.count ? ' · ' + esc(row.count) + ' 条' : ''}</span>`;
  const aliases = rows => rows.map(name => `<code>${esc(name)}</code>`).join(' ');
  const edges = guidedList(plan.nodes).map(node => {
    const state = node.delivery === 'state';
    return `<li>
      <div class="dep-path"><span>${aliases(guidedList(node.inputs)) || '独立初始化'}</span><span aria-label="生成">→</span><code>${esc(node.alias)}</code></div>
      <div class="dep-title"><strong>${esc(node.label)}</strong>${badge(progress[node.alias])}</div>
      <small>第 ${esc(node.level)} 层 · ${esc(stage[node.stage])} · ${state ? '内存状态，按组初始化' : node.manifest ? '冻结清单' : '派生文件'}</small>
      <p>${esc(node.method)}</p>${state ? '' : `<code>${esc(node.output)}</code>`}
    </li>`;
  }).join('');
  const inputs = guidedList(plan.external).map(row => row.alias);
  const pending = guidedList(guided.missingResources).filter(row => row.dependencyIssue).length;
  return `<section class="dependency-diagram" aria-label="实验依赖图">
    <div class="dep-title"><strong>小样本预实验</strong>${badge(pilot)}</div>
    <p>正式运行前检查最多 ${esc(plan.pilot.groups)} 组、${esc(plan.pilot.samples)} 个样本。预实验指标不计入研究结果。</p>
    <details${scope === 'runtime' ? '' : ' open'}><summary>实验依赖图 · ${guidedList(plan.nodes).length} 个已规划步骤${pending ? ' · ' + pending + ' 个待核对' : ''}</summary>
      ${inputs.length ? `<div class="dep-inputs">外部输入　${aliases(inputs)}</div>` : ''}
      ${edges ? `<ol>${edges}</ol>` : pending ? '<p>内部步骤仍在等待校验，详见本面板的缺项记录。</p>' : '<p>直接使用外部输入。</p>'}
    </details></section>`;
}

function guidedResourceSummary(guided, scope = '') {
  const labels = { data: '数据', video: '视频与帧', model: '模型', baseline: '原始基线', scorer: '评测实现', code: '程序', config: '配置', events: '事件记录', labels: '独立标注', generator: '生成器', unknown: '其他资源' };
  const runtimeKinds = new Set(['model', 'scorer', 'code', 'generator']);
  const inScope = (kind) => scope === 'data' && kind === 'model' ? !guidedList(guided.modelAssets).length : scope === 'baseline' ? kind === 'baseline'
    : scope === 'runtime' ? runtimeKinds.has(kind) : scope !== 'data' || kind !== 'baseline' && !runtimeKinds.has(kind);
  const title = { baseline: '文献方法资源', runtime: '运行依赖', data: '自动准备的数据资源' }[scope] || '自动准备的实验资源';
  const route = guided.evaluationRoute;
  const requirements = guidedList(guided.inputRequirements?.requirements)
    .filter((row) => inScope(row.role) && (!route || !row.routeId || row.routeId === route.id));
  const listed = new Set([...guidedList(guided.automaticResources), ...guidedList(guided.missingResources)].map(({ requirementId }) => requirementId));
  const checks = inScope('video') ? guidedList(guided.mediaVerification) : [];
  const renderedChecks = new Set();
  const findCheck = (row, alias = '') => {
    const check = checks.find((candidate) => !renderedChecks.has(candidate) &&
      (candidate.requirementId && row.requirementId ? candidate.requirementId === row.requirementId
        : (alias && candidate.alias === alias) || (candidate.label && candidate.label === row.label)));
    if (check) renderedChecks.add(check);
    return check;
  };
  const automatic = guidedList(guided.automaticResources).filter((row) => inScope(row.kind)).map((row) => {
    const check = row.kind === 'video' && findCheck(row, row.id);
    const ready = row.state === 'ready';
    const origin = typeof row.source === 'string' && /^https:\/\/(github\.com|huggingface\.co)\//.test(row.source) ? row.source : '';
    const verified = !check && Number.isInteger(row.verifiedVideos) ? ` · 已核验 ${numberLabel(row.verifiedVideos)} 个视频的引用与时间` : '';
    const detail = ready ? `已绑定${verified} · 复用 ${numberLabel(row.reusedFiles)} 文件 · 下载 ${numberLabel(row.downloadedFiles)} 文件` : '已核实来源 · 待准备';
    const name = esc(row.label || row.id);
    const binding = ready ? `<br><code>${esc(row.id)}</code>${check?.path !== row.serverPath ? ` · <code>${esc(row.catalogPath || row.serverPath)}</code>` : ''}` : '';
    return `<li><strong>${name}</strong> · ${esc(labels[row.kind] || row.kind)} · ${detail}${origin ? ` · ${outboundLink(origin, '固定版本')}` : ''}${binding}${check ? guidedMediaVerification(check) : ''}</li>`;
  });
  const missing = guidedList(guided.missingResources).filter((row) => inScope(row.kind)).map((row) => {
    const check = row.kind === 'video' && findCheck(row);
    const status = check ? guidedMediaVerification(check, row.evidence)
      : ` · ${esc(row.status || '待核实来源或版本')}${row.evidence ? `<br>${esc(row.evidence)}` : ''}`;
    const advice = row.action ? `<br>${esc(row.action)}` : '';
    const bind = row.decision === 'annotation' && row.alias && guided.canEditDatasetSources
      ? `<br><button type="button" class="button secondary" data-action="bind-annotation" data-id="${esc(row.alias)}">补充标注 · ${esc(row.alias)}</button>` : '';
    const subject = row.dependencyIssue ? `内部步骤 · <code>${esc(row.alias)}</code>${row.stage ? ' · ' + esc(row.stage) : ''}` : esc(labels[row.kind] || row.kind);
    return `<li><strong>${esc(row.label)}</strong> · ${subject}${status}${advice}${bind}</li>`;
  });
  const waiting = requirements.filter(({ id }) => !listed.has(id)).map((row) => {
    if (row.alias && guided.verifiedAnnotationInputs?.[row.id] === row.alias) {
      return `<li><strong>${esc(row.label)}</strong> · 已选标注 · 文件摘要与完整视频引用清单已核实</li>`;
    }
    const check = row.role === 'video' && findCheck({ ...row, requirementId: row.id }, row.alias);
    const status = check ? guidedMediaVerification(check, row.detail) : ` · 待准备<br>${esc(row.detail)}`;
    return `<li><strong>${esc(row.label)}</strong> · ${esc(labels[row.role] || row.role)} · ${esc(row.routeLabel || '公共输入')}${status}</li>`;
  });
  const otherChecks = checks.filter((check) => !renderedChecks.has(check)).map((check) =>
    `<li><strong>${esc(check.label || check.alias)}</strong>${guidedMediaVerification(check)}</li>`);
  const diagram = dependencyDiagram(guided, scope);
  const outputs = guidedList(guided.derivedArtifacts).filter((row) => !diagram && inScope(row.kind)).map((row) =>
    `<li><strong>${esc(row.label)}</strong> · 由实验代码生成<br>输入 ${esc(guidedList(row.inputs).join('、'))} · 输出 <code>${esc(row.output)}</code><br>${esc(row.method)}</li>`);
  const suggestions = !scope || scope === 'data' ? guidedList(guided.resourceSuggestions).map((row) =>
    `<li>${outboundLink(row.source, row.repoId)} · ${esc(row.origin)}</li>`) : [];
  const references = suggestions.length ? `<details><summary>其他数据来源 · 仅供参考（${suggestions.length}）</summary>
    <p>这些链接未授权，平台不会自动下载。需要使用时，请在「补充或更换数据来源」中添加具体文件或服务器目录。</p>
    <ul class="submission-list">${suggestions.join('')}</ul></details>` : '';
  const entries = [...automatic, ...outputs, ...missing, ...waiting, ...otherChecks];
  const routeNote = route && (!scope || scope === 'data') ? `<p>本轮评测路线　${esc(route.label)}</p>` : '';
  return entries.length || routeNote || references || diagram
    ? `<section class="guided-server-directories" aria-label="${title}"><h4>${title}</h4>${routeNote}${entries.length ? `<ul class="submission-list">${entries.join('')}</ul>` : ''}${diagram}${references}</section>` : '';
}

function guidedDatasetInspection(guided) {
  const rows = guidedList(guided.datasetInspection);
  if (!rows.length) return '';
  const statuses = { complete: '已核验', partial: '已读取部分信息', invalid: '格式校验失败', unreadable: '读取失败' };
  const entries = rows.map((row) => {
    const format = row.format ? ` · ${esc(row.format)}` : '';
    const contents = row.structure || guidedList(row.members).length
      ? `<pre class="dataset-inspection-detail">${esc(JSON.stringify({structure: row.structure, members: row.members}, null, 2))}</pre>` : '';
    return `<li><strong>${esc(row.name)}</strong>${format} · ${esc(statuses[row.status] || row.status)}${row.message ? `<br>${esc(row.message)}` : ''}${contents}</li>`;
  }).join('');
  return guidedFold('dataset-inspection', '数据集核验与分析记录', `<ul class="submission-list">${entries}</ul>`);
}

async function copyServerDirectory(button) {
  const node = button.closest('[data-server-directory]')?.querySelector('code');
  if (!node) return;
  const label = button.dataset.option === 'media-file' ? '文件路径' : '目录路径';
  try {
    await navigator.clipboard.writeText(node.textContent);
    showToast(`${label}已复制`);
  } catch {
    if (!node.isConnected) return;
    const selection = window.getSelection();
    if (!selection) return;
    const range = document.createRange();
    range.selectNodeContents(node);
    selection.removeAllRanges();
    selection.addRange(range);
    showToast(`已选中${label}，可按 Ctrl+C 复制`);
  }
}

function guidedMilestones(task) {
  const guided = task.guided;
  const current = guidedRecoveryStage(task) || guided.stage;
  const trackData = Boolean(guided.dataPreparation) || ['literature', 'literature_error', 'choose', 'data', 'data_error'].includes(current);
  const stages = [['literature', '文献检索与分析'], ['choose', '选择研究点'], ...(trackData ? [['data', '数据与模型准备']] : []), ['design', '实验设计'], ['deploy', '部署与运行']];
  const stage = ({ literature_error: 'literature', data_error: 'data', design_error: 'design', run: 'deploy',
    finished: guided.design ? 'deploy' : trackData ? 'data' : guidedList(guided.directions).length ? 'choose' : 'literature' })[current] || current;
  const step = Math.max(0, stages.findIndex(([name]) => name === stage));
  const finished = guided.stage === 'finished' && task.status === 'completed';
  return `<ol class="guided-stages${trackData ? ' guided-stages-with-data' : ''}" aria-label="文献驱动研究阶段">${stages.map(([, label], index) => `<li data-state="${index < step || finished ? 'passed' : ''}"${index === step && !finished ? ' aria-current="step"' : ''}>${label}</li>`).join('')}</ol>`;
}

function announceGuidedActivity(text) {
  const area = $('guided-activity-announcement');
  if (area.textContent !== text) area.textContent = text;
}

function guidedActivity(task) {
  const stage = task.guided.stage;
  const preparation = stage === 'data' ? task.guided.dataPreparation || {} : null;
  if (!['literature', 'data', 'baseline', 'design', 'deploy', 'run'].includes(stage) || !['queued', 'planning', 'running'].includes(task.status)) {
    announceGuidedActivity('');
    return '';
  }
  const activity = task.activity || {};
  const stopping = task.phase === '正在停止';
  const active = view.online && ['planning', 'running'].includes(task.status) && !stopping;
  const queued = task.status === 'queued';
  const label = stopping || queued ? (task.phase || '等待执行') : (activity.label || task.phase || guidedStageLabels[stage]);
  const paper = stage === 'literature' ? guidedList(task.guided.papers).find((entry) => ['reading', 'analysing'].includes(entry.status)) : null;
  const paperTitle = paper?.title || paper?.filename;
  const baseDetail = !view.online ? '连接恢复后会刷新状态。'
    : queued ? '排队中，等待可用的执行位置。'
    : stopping ? '' : preparation?.message && preparation.message !== label ? preparation.message
    : paperTitle && !label.includes(paperTitle) ? `当前文献　${paperTitle}`
    : paper?.message && paper.message !== label ? paper.message
    : activity.kind === 'model' && !label.includes('等待') ? '正在等待大模型 API 响应。' : '';
  const retry = task.guided.retry || {};
  const attempt = asNumber(retry.attempt);
  const limit = asNumber(retry.maxAttempts);
  const nextTime = timeLabel(retry.nextAt);
  const retryCount = attempt !== null && attempt > 0 ? (limit > 0 ? `自动重试 ${attempt}/${limit}` : `自动重试第 ${attempt} 次`) : '';
  const retryDetails = active ? [retryCount, nextTime ? `计划于 ${nextTime} 重试` : '', retry.reason].filter(Boolean).join(' · ') : '';
  const preparationHours = asNumber(preparation?.budgetHours);
  const preparationLimit = active && preparationHours > 0 ? `数据与模型准备时限 ${numberLabel(preparationHours)} 小时。` : '';
  const detail = [baseDetail, retryDetails, preparationLimit].filter(Boolean).join(' ');
  const startedAt = preparation?.startedAt || activity.startedAt;
  const start = startedAt ? new Date(startedAt).getTime() : NaN;
  const timer = active && Number.isFinite(start) ? `<span id="guided-activity-elapsed" class="guided-live-elapsed" data-started-at="${start}" aria-hidden="true"></span>` : '';
  announceGuidedActivity(detail ? `${label}。${detail}` : label);
  return `<div class="guided-live-status" data-state="${active ? 'active' : 'static'}"><span class="guided-live-mark" aria-hidden="true"></span><div class="guided-live-message"><strong>${esc(label)}</strong>${detail ? `<small>${esc(detail)}</small>` : ''}</div>${timer}</div>`;
}

function updateGuidedElapsed() {
  const timer = $('guided-activity-elapsed');
  if (!timer) return;
  const startedAt = Number(timer.dataset.startedAt);
  if (!Number.isFinite(startedAt)) return;
  const elapsed = Math.max(0, Math.floor((Date.now() - startedAt) / 1000));
  const hours = Math.floor(elapsed / 3600);
  const minutes = Math.floor(elapsed / 60) % 60;
  const clock = hours ? `${hours} 小时 ${minutes} 分 ${elapsed % 60} 秒` : minutes ? `${minutes} 分 ${elapsed % 60} 秒` : `${elapsed} 秒`;
  const label = `已用时 ${clock}`;
  if (timer.textContent !== label) timer.textContent = label;
}

function guidedAnalysisLog(task) {
  if (!guidedRecoveryStage(task) && (!['literature', 'design'].includes(task.guided.stage) || !['queued', 'planning'].includes(task.status))) return '';
  const live = Array.isArray(task.logs) ? task.logs.filter((line) => line.message).slice(-6) : [];
  const rows = live.map((line) => `<li class="guided-analysis-line"><time>${esc(timeLabel(line.time))}</time><span class="guided-analysis-source">${esc(auditSourceLabel(line.source))}</span><span class="log-message">${esc(line.message)}</span></li>`).join('');
  const feed = rows ? `<ol id="guided-analysis-log-list" class="guided-analysis-list" tabindex="0" aria-label="近期分析日志">${rows}</ol>`
    : '<p class="short-info">暂无已记录的分析日志。</p>';
  return `<section class="guided-analysis-feed" aria-label="分析日志"><div class="guided-analysis-header"><h4>分析日志</h4><button type="button" class="button secondary" data-action="audit-log">${icon('files')}查看完整日志</button></div>${feed}</section>`;
}

function guidedPaperFacts(item) {
  const sourceLabel = { uploaded_pdf: 'PDF 提取文本', uploaded_text: '上传的文本', provided_excerpt: '研究者提供的摘录',
    doi_abstract: 'DOI 索引中的摘要', doi_metadata: 'DOI 书目信息', arxiv_abstract: 'arXiv 摘要', web_abstract: '公开页面摘要' }[item.sourceType];
  return guidedFacts([
    ['资料范围', sourceLabel], ['基线方法', item.baselines], ['核心评测指标', item.metrics], ['数据集', item.datasets],
    ['方法', item.methods], ['设备', item.equipment], ['评估协议', item.protocol], ['局限', item.limitations], ['依据', item.evidence],
  ]);
}

function guidedPaperBadge(paper) {
  const state = paperProgressLabels[paper.status] || paper.status || '等待分析';
  const tone = ['unavailable', 'retrying', 'paused'].includes(paper.status) ? ' badge-decision' : paper.status === 'done' ? ' badge-completed'
    : ['reading', 'analysing'].includes(paper.status) ? ' badge-planning' : '';
  return `<span class="badge${tone}">${esc(state)}</span>`;
}

function savedGuidedPaper(papers, candidate) {
  return papers.find((paper) => paper.id === candidate.id || (candidate.url && paper.url === candidate.url));
}

function guidedPapers(guided, ranked) {
  const papers = guidedList(guided.papers);
  const analyses = guidedList(guided.analyses);
  const submitted = papers.filter((paper) => paper.origin !== 'discovered');
  const visible = new Set(ranked.map((candidate) => savedGuidedPaper(papers, candidate)?.id || candidate.id));
  const paperRow = (paper, index) => {
    const title = paper.title || paper.filename || `文献 ${index + 1}`;
    const link = outboundLink(paper.url, title) || esc(title);
    return `<li class="guided-paper"><strong>${link}</strong>${guidedPaperBadge(paper)}${paper.message ? `<p class="short-info">${esc(paper.message)}</p>` : ''}</li>`;
  };
  const results = analyses.filter((item) => !visible.has(item.paperId)).map((item, index) => {
    const title = item.title || papers.find((paper) => paper.id === item.paperId)?.title || `文献分析 ${index + 1}`;
    return guidedFold(`paper-${item.paperId || index}`, title, guidedPaperFacts(item) || '<p class="short-info">当前资料没有可展示的实验细节。</p>');
  }).join('');
  const submittedRows = submitted.length ? `<ul class="guided-paper-list">${submitted.map(paperRow).join('')}</ul>`
    : '<p class="short-info">正在整理文献记录。</p>';
  return `<div class="guided-activity"><h4>研究者提交的论文</h4>${submittedRows}${results ? `<h4>已提取的实验依据</h4>${results}` : ''}</div>`;
}

function guidedRankedPapers(guided) {
  const discovery = guided.literatureDiscovery || {};
  const previous = guidedList(guided.papers).filter((paper) => paper.origin === 'discovered');
  const refreshed = discovery.results;
  const useRefresh = Array.isArray(refreshed) && (refreshed.length || ['empty', 'ready'].includes(discovery.status));
  const order = (paper) => Number.isInteger(paper.discovery?.rank) ? paper.discovery.rank : Number.MAX_SAFE_INTEGER;
  return (useRefresh ? refreshed : previous).filter((paper) => paper?.title)
    .sort((first, second) => order(first) - order(second)).slice(0, 5);
}

function regeneratingGuidedDirections(task) {
  return busy.has(`guided-directions-regenerate:${task.id}`) || task.guided?.directionRegeneration?.status === 'running';
}

function guidedRelatedLiterature(task, ranked) {
  const guided = task.guided;
  const discovery = guided.literatureDiscovery;
  const usable = guided.canRefreshRelatedLiterature && !task.archivedAt;
  const choosing = !task.archivedAt && task.status === 'direction' && guided.stage === 'choose' && !guided.selectedDirectionId;
  const regenerating = regeneratingGuidedDirections(task);
  const regeneration = choosing ? guided.directionRegeneration : null;
  const canRegenerate = choosing && guided.canRegenerateDirections;
  const hasRefreshResults = guidedList(discovery?.results).length > 0 && ['ready', 'partial'].includes(discovery?.status);
  if (!discovery && !ranked.length && !usable && !choosing) return '';
  const refreshing = busy.has(`guided-literature-discovery:${task.id}`) || discovery?.status === 'searching';
  const savedPapers = guidedList(guided.papers);
  const byId = new Map(guidedList(guided.analyses).map((item) => [item.paperId, item]));
  const warnings = guidedList(discovery?.warnings).filter((warning) => typeof warning === 'string' && warning.trim());
  const searchAction = usable || refreshing || choosing ? `<button type="button" class="button secondary" data-action="refresh-related-literature"${!usable || refreshing || regenerating ? ' disabled' : ''}>${icon('refresh')}${refreshing ? '正在检索…' : '重新检索'}</button>` : '';
  const regenerateAction = choosing && (canRegenerate || regenerating || hasRefreshResults)
    ? `<button type="button" class="button primary" data-action="regenerate-guided-directions"${!canRegenerate || refreshing || regenerating || busy.has(`guided-direction:${task.id}`) ? ' disabled' : ''}>${icon('spark')}${regenerating ? '正在生成研究点…' : '重新生成研究点'}</button>` : '';
  const regenerationStatus = regenerating ? 'running' : regeneration?.status;
  const regenerationMessages = {
    running: '正在分析新检索的论文，生成完成后可以选点。',
    ready: '研究点已更新，请查看新的候选。',
    error: '重新生成未完成，原研究点仍可选择。',
    paused: '重新生成已暂停，原研究点仍可选择。',
  };
  const regenerationNote = choosing && Object.hasOwn(regenerationMessages, regenerationStatus)
    ? `<p id="guided-direction-regeneration-status" class="${regenerationStatus === 'error' ? 'form-error' : 'short-info'}" role="${regenerationStatus === 'error' ? 'alert' : 'status'}" tabindex="-1">${esc((regeneration?.status === regenerationStatus && regeneration.message) || regenerationMessages[regenerationStatus])}${regenerationStatus === 'ready' ? ' <a href="#guided-direction-title">查看研究点</a>' : ''}</p>` : '';
  const rows = ranked.map((paper, index) => {
    const title = outboundLink(paper.url, paper.title) || esc(paper.title);
    const found = paper.discovery || {};
    const authors = guidedList(paper.authors).filter((author) => typeof author === 'string' && author.trim());
    const authorLine = authors.length > 4 ? `${authors.slice(0, 4).join('、')} 等` : authors.join('、');
    const providers = guidedList(found.providers).join(' / ') || found.provider;
    const metadata = [authorLine, paper.year, providers].filter(Boolean).join(' · ');
    const terms = guidedList(found.matchedTerms).join('、');
    const reason = terms ? `匹配主题 ${terms}` : found.query ? `检索词 ${found.query}` : '';
    const saved = savedGuidedPaper(savedPapers, paper);
    const analysed = byId.get(saved?.id || paper.id);
    const detail = analysed ? guidedPaperFacts(analysed) : '';
    const status = saved ? guidedPaperBadge(saved) : '';
    return `<li class="guided-related-paper">
      <span class="guided-related-rank" aria-hidden="true">${index + 1}</span>
      <div class="guided-related-copy">
        <div class="guided-related-paper-heading"><h5>${title}</h5>${status}</div>
        ${metadata ? `<p class="short-info">${esc(metadata)}</p>` : ''}
        ${paper.abstract ? `<p class="guided-related-abstract">${esc(paper.abstract)}</p>` : ''}
        ${reason ? `<p class="short-info">${esc(reason)}</p>` : ''}
        ${detail ? guidedFold(`paper-${analysed.paperId}`, '已提取的实验依据', detail) : ''}
      </div>
    </li>`;
  }).join('');
  let note = '';
  if (refreshing) note = ranked.length ? '正在检索相关研究，先展示上次结果。' : '正在根据已提交的论文检索相关研究。';
  else if (discovery?.status === 'paused') note = ranked.length ? '检索已暂停，当前展示上次结果。' : discovery.message;
  else if (discovery?.status === 'unavailable') note = ranked.length ? '本次检索来源暂不可用，当前展示上次结果。' : discovery.message;
  else if (ranked.length && ranked.length < 5) {
    const shortfall = discovery?.status === 'partial' ? '部分检索来源暂未返回可核查结果。' : '';
    note = `当前只找到 ${ranked.length} 篇符合相关性筛选条件的论文。${shortfall}`;
  }
  else if (!ranked.length) note = discovery?.message || '该任务还没有保存的相关论文。';
  const searchWarnings = warnings.length ? guidedFold('literature-discovery-warnings', '检索记录',
    `<ul class="experiment-material-warnings">${warnings.map((warning) => `<li class="experiment-stage-note" data-state="attention">${esc(warning)}</li>`).join('')}</ul>`) : '';
  const lookupPending = choosing && !usable && !refreshing && !regenerating
    && Object.values(guided.datasetDiscovery || {}).some((lookup) => lookup?.status === 'searching');
  return `<section id="guided-related-literature" class="guided-related-literature" aria-labelledby="guided-related-title">
    <div class="guided-related-heading"><h4 id="guided-related-title">最相关论文 TOP 5</h4>${searchAction || regenerateAction ? `<div class="guided-related-actions">${searchAction}${regenerateAction}</div>` : ''}</div>
    ${note ? `<p class="short-info guided-literature-status" role="status">${esc(note)}</p>` : ''}
    ${lookupPending ? '<p class="short-info" role="status">正在查找数据来源，结束后可操作相关论文。</p>' : ''}
    ${regenerationNote}
    ${rows ? `<ol class="guided-related-list" role="list">${rows}</ol>` : ''}
    ${searchWarnings}
  </section>`;
}

function guidedChoiceDraft(task) {
  if (!guidedChoiceDrafts.has(task.id)) {
    const manual = guidedList(task.guided.datasets).map(({ name, source }) => ({ name, source }));
    guidedChoiceDrafts.set(task.id, {
      directionId: '', baselinePaperId: '', notes: '', manual: manual.length ? manual : [{ name: '', source: '' }],
      suggestions: new Map(), error: '',
    });
  }
  const draft = guidedChoiceDrafts.get(task.id);
  const directionIds = new Set(guidedList(task.guided.directions).map((direction) => direction.id));
  if (draft.directionId && !directionIds.has(draft.directionId)) {
    Object.assign(draft, { directionId: '', baselinePaperId: '', error: '' });
  }
  for (const id of draft.suggestions.keys()) {
    if (id && !directionIds.has(id)) draft.suggestions.delete(id);
  }
  return draft;
}

const datasetSelectionLimit = 16;

function nameFromDatasetSource(source) {
  let pathname = source;
  try { pathname = new URL(source).pathname; } catch { /* Linux path */ }
  const tail = pathname.split('/').filter(Boolean).at(-1) || 'dataset';
  let decoded = tail;
  try { decoded = decodeURIComponent(tail); } catch { /* Keep undecodable basename. */ }
  return decoded.replace(/[^a-zA-Z0-9._-]+/g, '-').replace(/^[^a-zA-Z0-9]+/, '').slice(0, 64) || 'dataset';
}

function normalizeManualDatasets(rows, reservedNames = []) {
  const usedNames = new Set(reservedNames.map((name) => name.toLowerCase()));
  const usedSources = new Set();
  const inputs = rows.map(({ name, source }) => ({ name: name.trim(), source: source.trim() })).filter((row) => row.name || row.source);
  for (const { name } of inputs) {
    if (!name) continue;
    if (!/^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$/.test(name)) throw new Error('数据别名须以英文字母或数字开头，可用字母、数字、点、短横线和下划线，最长 64 个字符。');
    if (usedNames.has(name.toLowerCase())) throw new Error(`数据别名「${name}」不能重复。`);
    usedNames.add(name.toLowerCase());
  }
  return inputs.map(({ name, source }) => {
    const original = name || nameFromDatasetSource(source);
    if (!source) throw new Error(`请填写数据「${original}」的 HTTPS 地址或 Linux 绝对路径。`);
    if (usedSources.has(source)) throw new Error('同一个手动数据来源只需填写一次。');
    usedSources.add(source);
    let alias = original;
    if (!name) {
      for (let suffix = 2; usedNames.has(alias.toLowerCase()); suffix += 1) {
        const ending = '-' + suffix;
        const extensionPos = original.lastIndexOf('.');
        const extension = extensionPos > 0 && original.length - extensionPos < 12 ? original.slice(extensionPos) : '';
        const stem = extension ? original.slice(0, extensionPos) : original;
        alias = stem.slice(0, 64 - ending.length - extension.length) + ending + extension;
      }
      usedNames.add(alias.toLowerCase());
    }
    return validateDataset(alias, source);
  });
}

function selectedSuggestions(draft, directionId) {
  if (!draft.suggestions.has(directionId)) draft.suggestions.set(directionId, new Set());
  return draft.suggestions.get(directionId);
}

function githubAddress(value, repositoryOnly = false) {
  try {
    const url = new URL(value);
    const hosts = repositoryOnly ? ['github.com'] : ['github.com', 'raw.githubusercontent.com'];
    if (url.protocol === 'https:' && hosts.includes(url.hostname) && !url.username && !url.password) return url.href;
  } catch {
    // Only links from the validated result are shown.
  }
  return '';
}

function githubLookupKey(taskId, directionId) {
  return `${taskId}:${directionId}`;
}

function githubLookupState(task, directionId) {
  const local = githubLookups.get(githubLookupKey(task.id, directionId));
  return task.guided.datasetDiscovery?.[directionId] || local?.lookup || {};
}

function githubFiles(lookup) {
  const files = new Map();
  for (const candidate of guidedList(lookup.candidates)) {
    for (const file of guidedList(candidate.files)) {
      if (file?.id && file.name && githubAddress(file.source)) files.set(file.id, file);
    }
  }
  return files;
}

async function searchGithubDatasets(task, directionId, again = false) {
  const key = githubLookupKey(task.id, directionId);
  const state = githubLookups.get(key) || {};
  if (state.pending || !directionId || !session.features.githubDatasetSuggestions || regeneratingGuidedDirections(task)) return;
  const epoch = authEpoch;
  githubLookups.set(key, state);
  state.pending = true;
  state.error = '';
  render();
  try {
    const body = again ? { directionId, refresh: true } : { directionId };
    const result = await request(`/api/tasks/${encodeURIComponent(task.id)}/dataset-suggestions`, body, true, enqueueTimeoutMs);
    if (epoch !== authEpoch) return;
    if (result.lookup) {
      state.lookup = result.lookup;
      if (view.detail?.id === task.id && view.detail.guided) {
        const saved = view.detail.guided.datasetDiscovery || {};
        view.detail.guided.datasetDiscovery = { ...saved, [directionId]: result.lookup };
      }
    }
    void refresh();
  } catch (error) {
    if (epoch !== authEpoch) return;
    state.error = error.status === 404 ? '当前后台尚未提供 GitHub 数据建议，可手动填写数据来源。'
      : error instanceof TypeError ? '连接暂时中断，可重试或手动填写数据来源。' : error.message;
  } finally {
    if (epoch === authEpoch) {
      state.pending = false;
      if (session.authenticated) render();
    }
  }
}

function scheduleGithubDatasets(task, directionId) {
  if (!view.online || task.status !== 'direction' || !session.features.githubDatasetSuggestions || !directionId) return;
  const key = githubLookupKey(task.id, directionId);
  if (task.guided.datasetDiscovery?.[directionId] || githubLookups.has(key)) return;
  githubLookups.set(key, {});
  queueMicrotask(() => {
    if (session.authenticated && view.detail?.id === task.id && view.detail.guided?.stage === 'choose'
        && !regeneratingGuidedDirections(view.detail)) {
      void searchGithubDatasets(view.detail, directionId);
    } else if (githubLookups.get(key) && !githubLookups.get(key).pending) githubLookups.delete(key);
  });
}

function guidedDirectionText(direction) {
  const keywords = Array.isArray(direction.keywords) ? direction.keywords.map(guidedText)
    : guidedText(direction.keywords).split(/[、，,；;\n]+/);
  const references = guidedList(direction.references).filter((reference) => reference?.title).map((reference) => {
    const origin = { submitted: '研究者提交', discovered: '检索补充' }[reference.origin];
    return origin ? `${reference.title}（${origin}）` : reference.title;
  });
  return [
    ['初步论文题目', direction.paperTitle], [references.length > 1 ? '综合参考' : '主要参考', references.length ? references : direction.referencePaperTitle],
    ['研究缺口', direction.researchGap || direction.gap],
    ['关键词', direction.keywords], ['拟验证的创新点', direction.novelty],
    ['可行性', direction.feasibility], ['数据可得性', direction.dataReadiness?.availability],
    ['实验中生成', direction.dataReadiness?.derive], ['标注成本', direction.dataReadiness?.annotationCost],
    ['备选方案', direction.dataReadiness?.fallback], ['实验', direction.experiment],
  ].map(([label, value]) => {
    const text = guidedText(value);
    if (!text.trim()) return '';
    const content = label === '关键词'
      ? `<span class="guided-keywords">${keywords.map((keyword) => keyword.trim()).filter(Boolean).map((keyword) => `<span class="guided-keyword">${esc(keyword)}</span>`).join('')}</span>`
      : `<span class="guided-direction-value">${esc(text)}</span>`;
    return `<span class="guided-direction-fact"><b>${label}</b>${content}</span>`;
  }).join('');
}

function githubSuggestionPicker(task, direction, draft, pending) {
  const directionId = direction.id;
  const lookup = githubLookupState(task, directionId);
  const local = githubLookups.get(githubLookupKey(task.id, directionId)) || {};
  const selected = selectedSuggestions(draft, directionId);
  const files = githubFiles(lookup);
  const canSearch = session.features.githubDatasetSuggestions === true;
  const searching = local.pending || lookup.status === 'searching';
  const canSelect = canSearch && !pending && draft.directionId === directionId;
  const message = !canSearch ? '当前后台未提供 GitHub 建议，可直接手动添加数据来源。'
    : local.error || lookup.message || (searching ? '正在 GitHub 查找相关公开数据…' : '准备查找该方向的公开数据。');
  const repos = guidedList(lookup.candidates).map((candidate) => {
    const repository = githubAddress(candidate.repositoryUrl, true);
    const heading = repository ? outboundLink(repository, candidate.title || candidate.repository) : esc(candidate.title || candidate.repository);
    const meta = [candidate.repository, candidate.repositoryLicense ? `仓库许可证 ${candidate.repositoryLicense}` : ''].filter(Boolean).map(esc).join(' · ');
    const rows = guidedList(candidate.files).filter((file) => files.has(file.id)).map((file) => {
      const size = asNumber(file.size);
      const source = githubAddress(file.source);
      const button = `<label class="github-file-check"><input type="checkbox" id="github-dataset-${esc(file.id)}" data-github-file="${esc(file.id)}" data-github-direction="${esc(directionId)}"${selected.has(file.id) ? ' checked' : ''}${canSelect ? '' : ' disabled'}><span>${esc(file.name)}</span></label>`;
      return `<li class="github-dataset-file"><div>${button}${outboundLink(source, file.source)}</div>${size !== null && size >= 0 ? `<span class="field-help">${fileSizeLabel(size)}</span>` : ''}</li>`;
    }).join('');
    return `<article class="github-dataset-repo"><h5>${heading}</h5>${meta ? `<p class="field-help">${meta}</p>` : ''}${candidate.description ? `<p class="short-info">${esc(candidate.description)}</p>` : ''}${rows ? `<ul>${rows}</ul>` : '<p class="field-help">该仓库没有可选择的数据文件。</p>'}</article>`;
  }).join('');
  const stale = [...selected].some((id) => !canSearch || !files.has(id));
  const staleNotice = stale && lookup.status !== 'searching' ? `<p class="field-help github-stale">部分已选文件不在当前结果中。<button type="button" class="button secondary" data-action="resolve-github-selection"${pending ? ' disabled' : ''}>移除失效选择</button></p>` : '';
  return `<section class="github-dataset-panel" aria-label="GitHub 公开数据建议"><div class="github-dataset-heading"><div><h4>GitHub 公开数据建议</h4><p class="field-help">当前方向　${esc(direction.title)}${draft.directionId ? '' : ' · 选择方向后可勾选文件'}</p></div><button type="button" class="button secondary" data-action="retry-github-datasets" data-id="${esc(directionId)}"${pending || searching || !canSearch ? ' disabled' : ''}>${icon('refresh')}${searching ? '查找中…' : lookup.status || local.error ? '重新搜索' : '查找 GitHub'}</button></div><p class="field-help github-lookup-status" role="status">${esc(message)}</p>${repos ? `<div class="github-dataset-repos" id="github-dataset-result-list" data-direction="${esc(directionId)}" tabindex="0" role="region" aria-label="GitHub 数据候选列表">${repos}</div>` : lookup.status === 'ready' ? '<p class="short-info">暂未发现可用数据。可以换一个方向或手动输入地址。</p>' : ''}${staleNotice}</section>`;
}

function manualDatasetFields(draft, pending) {
  const disabled = pending ? ' disabled' : '';
  return `<section class="manual-dataset-panel" aria-label="补充数据来源"><div class="github-dataset-heading"><div><h4>补充数据来源</h4><p class="field-help">可填写公开 HTTPS 下载链接或实验服务器上已有数据的 Linux 绝对路径。</p></div><button type="button" class="button secondary" data-action="add-manual-dataset"${pending || draft.manual.length >= datasetSelectionLimit ? ' disabled' : ''}>${icon('plus')}添加一条</button></div><div class="manual-dataset-rows">${draft.manual.map((entry, index) => `<div class="manual-dataset-row"><label>数据地址<input id="guided-manual-source-${index}" data-manual-index="${index}" data-manual-field="source" value="${esc(entry.source)}" maxlength="1500" placeholder="https://… 或 /data/…"${disabled}></label><label>数据别名（可选）<input id="guided-manual-name-${index}" data-manual-index="${index}" data-manual-field="name" value="${esc(entry.name)}" maxlength="64" placeholder="留空自动生成"${disabled}></label><button type="button" class="button secondary" data-action="remove-manual-dataset" data-id="${index}" aria-label="移除第 ${index + 1} 条数据来源"${disabled}>移除</button></div>`).join('')}</div></section>`;
}

function updateGuidedSourceSummary(draft) {
  const target = $('guided-source-summary');
  if (!target) return;
  const manual = draft.manual.filter((entry) => entry.source.trim()).length;
  const selected = selectedSuggestions(draft, draft.directionId).size;
  const summary = manual || selected ? `已选择 ${selected} 项 GitHub 文件，已填写 ${manual} 条手动来源。`
    : '请勾选 GitHub 数据文件，或填写自己的数据地址。';
  if (target.textContent !== summary) target.textContent = summary;
}

function guidedBaselinePicker(guided, direction, draft, disabled) {
  const analyses = new Map(guidedList(guided.analyses).filter((item) => item?.paperId).map((item) => [item.paperId, item]));
  const referenced = new Set([direction.referencePaperId, ...guidedList(direction.referencePaperIds),
    ...guidedList(direction.references).map((item) => item?.paperId)]);
  const eligible = guidedList(guided.papers).filter((paper) => paper?.id && analyses.has(paper.id)
    && !['unavailable', 'failed', 'paused'].includes(paper.status));
  const options = eligible.slice().sort((left, right) => Number(referenced.has(right.id)) - Number(referenced.has(left.id))).map((paper) => {
    const title = paper.title || analyses.get(paper.id)?.title || paper.filename || paper.id;
    const hint = referenced.has(paper.id) ? '本研究点参考 · ' : '';
    return `<option value="${esc(paper.id)}"${paper.id === draft.baselinePaperId ? ' selected' : ''}>${esc(hint + title)}</option>`;
  }).join('');
  const hint = !draft.directionId ? '选择研究点后可以指定一篇已分析论文。'
    : eligible.length ? '数据就绪后将重现所选论文的方法。跳过时直接准备新方法代码。' : '当前没有可选的已分析论文，可跳过并继续。';
  return `<div class="guided-baseline-picker"><label for="guided-baseline-paper">文献方法复现（可选）</label><select id="guided-baseline-paper" name="baselinePaperId" aria-describedby="guided-baseline-hint"${disabled || !draft.directionId ? ' disabled' : ''}><option value="">跳过文献方法复现</option>${options}</select><p id="guided-baseline-hint" class="field-help">${hint}</p></div>`;
}

function guidedDirectionForm(task) {
  const directions = guidedList(task.guided.directions).filter((direction) => direction.id);
  if (!directions.length) return '<p class="short-info">等待候选研究点。</p>';
  const draft = guidedChoiceDraft(task);
  const viewed = directions.find((direction) => direction.id === draft.directionId) || directions[0];
  const regenerating = regeneratingGuidedDirections(task);
  if (!regenerating) scheduleGithubDatasets(task, viewed.id);
  const pending = regenerating || busy.has(`guided-direction:${task.id}`);
  const disabled = pending || busy.has(`conda-environments:${task.id}`) || busy.has(`conda-environment:${task.id}`) ? ' disabled' : '';
  const destination = guidedSshAddress(view.settings);
  const target = destination
    ? `<p class="field-help">执行目标 <code class="guided-path">${esc(destination)}</code></p>`
    : '<p class="field-help guided-missing">请先在运行设置中配置远程实验服务器。</p>';
  const choices = directions.map((direction) => `<label class="guided-direction"><input type="radio" id="guided-direction-${esc(direction.id)}" name="directionId" value="${esc(direction.id)}" required${direction.id === draft.directionId ? ' checked' : ''}${disabled}><span class="guided-direction-copy"><strong>${esc(direction.title)}</strong>${guidedDirectionText(direction)}</span></label>`).join('');
  const coverage = directions.find((direction) => direction.coverageNote)?.coverageNote;
  const submitLabel = regenerating ? '正在生成研究点…' : pending ? '正在确认…' : '确认研究点并准备数据';
  return `<form class="guided-choose" method="post" data-guided-choose="${esc(task.id)}" aria-busy="${pending}"><div class="guided-choose-foot"><h4 id="guided-direction-title" tabindex="-1">选定一个研究点</h4><button type="button" class="button secondary" data-action="set-guided-evaluation"${disabled}>设置评估标准</button></div>${coverage ? `<p class="field-help">${esc(coverage)}</p>` : ''}<div class="guided-direction-list">${choices}</div>${guidedBaselinePicker(task.guided, viewed, draft, disabled)}${githubSuggestionPicker(task, viewed, draft, pending)}${manualDatasetFields(draft, pending)}<p id="guided-source-summary" class="field-help" role="status"></p><div class="guided-notes"><label>补充说明（可选）<textarea id="guided-direction-notes" name="notes" rows="3" maxlength="12000"${disabled}>${esc(draft.notes)}</textarea></label></div>${target}${guidedCondaPanel(task)}${draft.error ? `<p class="form-error" role="alert">${esc(draft.error)}</p>` : ''}<div class="guided-choose-foot"><p class="field-help">确认后，平台先复用实验服务器上的数据，再下载、校验和上传缺失文件。</p><button type="submit" class="button primary guided-primary-action"${disabled}>${submitLabel}</button></div></form>`;
}

function guidedCondaPanel(task) {
  const guided = task.guided;
  const environment = guided.environment || {};
  const manageable = guided.canManageCondaEnvironment && !task.archivedAt;
  const recorded = Array.isArray(environment.condaEnvironments);
  const selectedPrefix = guided.selectedCondaPrefix || '';
  const selectionMatches = guided.selectedCondaMatchesTarget !== false;
  if (!manageable && !recorded && !selectedPrefix) return '';
  const checking = busy.has(`conda-environments:${task.id}`);
  const choosing = busy.has(`conda-environment:${task.id}`);
  const disabled = checking || choosing || busy.has(`guided-direction:${task.id}`) || regeneratingGuidedDirections(task) ? ' disabled' : '';
  const matchesTarget = guided.condaInventoryMatchesTarget === true;
  const rows = guidedList(environment.condaEnvironments).filter((row) => typeof row?.prefix === 'string' && row.prefix.startsWith('/'));
  const items = rows.map((row) => {
    const versions = Object.entries(row.packages || {}).filter(([, value]) => typeof value === 'string' && value)
      .map(([name, value]) => `<li>${esc(name === 'torch' ? 'PyTorch' : name)} ${esc(value)}</li>`);
    if (row.compatible === true && !row.packages?.torch) versions.unshift('<li>未检测到 PyTorch</li>');
    const select = manageable && matchesTarget && row.compatible === true
      ? `<button type="button" class="button secondary" data-action="select-conda-environment" data-id="${esc(row.prefix)}"${disabled}>使用此环境</button>` : '';
    const state = selectionMatches && row.prefix === selectedPrefix ? '<span class="badge badge-completed">已选</span>'
      : row.compatible === true ? select : '<span class="badge badge-decision">Python 环境不可选</span>';
    return `<li class="conda-environment-row"><div><strong>${esc(row.name || row.prefix)}</strong><p class="short-info"><code>${esc(row.prefix)}</code> · ${esc(row.pythonVersion ? `Python ${row.pythonVersion}` : 'Python 版本未核实')}</p>${versions.length ? `<ul class="conda-package-versions" aria-label="已安装的包">${versions.join('')}</ul>` : ''}</div>${state}</li>`;
  }).join('');
  const selected = rows.find((row) => row.prefix === selectedPrefix);
  const current = selectedPrefix ? `${selectionMatches ? '已选' : '需重新确认'} <code>${esc(selected?.name || selectedPrefix)}</code>` : '当前使用默认 Python';
  const defaultAction = manageable && selectedPrefix
    ? `<button type="button" class="button secondary" data-action="select-conda-environment" data-id=""${disabled}>恢复默认 Python</button>` : '';
  const scanAction = manageable
    ? `<button type="button" class="button secondary" data-action="scan-conda-environments"${disabled}>${icon('refresh')}${checking ? '正在扫描…' : recorded ? '重新扫描' : '扫描现有环境'}</button>` : '';
  const checkedAt = new Date(environment.condaCheckedAt || '');
  const checked = !Number.isNaN(checkedAt.getTime());
  const status = [
    recorded && !matchesTarget ? (manageable ? '服务器设置已变更，请重新扫描后再选择。' : '这份清单来自之前的服务器设置。') : '',
    environment.condaInventoryPartial ? '本次仅核对了部分环境。' : '',
    recorded && !rows.length ? '未检测到 Conda 环境。' : '',
  ].filter(Boolean).join(' ');
  return `<section class="guided-conda-panel" aria-label="Conda 环境"><div class="guided-conda-head"><div><h4>Conda 环境</h4><p class="short-info">${current}${choosing ? ' · 正在保存…' : ''}</p></div><div class="detail-actions">${defaultAction}${scanAction}</div></div>${status ? `<p class="field-help" role="status">${status}</p>` : ''}${items ? `<ul id="guided-conda-list" class="guided-conda-list" aria-label="扫描到的 Conda 环境" tabindex="0">${items}</ul>` : ''}${checked ? `<p class="field-help">扫描时间 ${esc(auditTimeFormat.format(checkedAt))}</p>` : ''}</section>`;
}

async function changeTaskCondaEnvironment(task, prefix) {
  const selecting = prefix !== undefined;
  const action = selecting ? 'conda-environment' : 'conda-environments';
  const key = `${action}:${task.id}`;
  if (!task.guided?.canManageCondaEnvironment || task.archivedAt || busy.has(`conda-environments:${task.id}`)
      || busy.has(`conda-environment:${task.id}`) || busy.has(`guided-direction:${task.id}`) || regeneratingGuidedDirections(task)) return;
  const epoch = authEpoch;
  busy.add(key);
  renderGuided(task);
  try {
    await request(`/api/tasks/${encodeURIComponent(task.id)}/${action}`, selecting ? { prefix } : {}, true, 60000);
    if (epoch !== authEpoch) return;
    await refresh();
    if (epoch === authEpoch && selecting && view.detail?.id === task.id) showToast(prefix ? '已设置本任务的 Conda 环境' : '已恢复默认 Python');
  } catch (error) {
    if (epoch === authEpoch && view.detail?.id === task.id) showToast(error.message, true);
  } finally {
    if (epoch === authEpoch) {
      busy.delete(key);
      if (view.detail?.id === task.id && session.authenticated) renderGuided(view.detail);
    }
  }
}

function guidedResources(task, scope = 'all') {
  const guided = task.guided;
  const environment = guided.environment || {};
  const labels = { notes: '说明', cpu: 'CPU', cpuModel: 'CPU 型号', cpuCount: 'CPU 核数', gpu: 'GPU', gpus: 'GPU',
    python: 'Python', pythonVersion: 'Python', memory: '内存', memoryGiB: '内存（GiB）', ram: '内存', platform: '系统',
    pythonExecutable: 'Python 路径', pythonPrefix: '环境目录', pythonEnvironment: '环境类型',
    message: '检查说明', venvAvailable: 'Python 虚拟环境', pipAvailable: 'pip 可用' };
  const pythonEnvironments = { venv: '虚拟环境', conda: 'Conda 环境', system: '基础解释器' };
  const environmentFacts = Object.entries(environment).filter(([key]) => !['verified', 'diskSpace', 'diskCheckedAt', 'condaEnvironments', 'condaCheckedAt', 'condaInventoryPartial'].includes(key)).map(([key, value]) =>
    [labels[key] || key, key === 'pythonEnvironment' ? pythonEnvironments[value] || value : value]);
  const diskLabels = { code: '代码目录磁盘空间', assets: '资产目录磁盘空间' };
  const disks = guidedList(environment.diskSpace).filter((row) => Object.hasOwn(diskLabels, row?.kind) && typeof row.path === 'string'
    && Number.isFinite(row.freeBytes) && Number.isFinite(row.totalBytes) && row.freeBytes >= 0 && row.totalBytes > 0 && row.freeBytes <= row.totalBytes);
  if (environment.verified) {
    const checkedAt = new Date(environment.diskCheckedAt || '');
    const checked = !Number.isNaN(checkedAt.getTime());
    for (const disk of disks) environmentFacts.push([diskLabels[disk.kind], `${fileSizeLabel(disk.freeBytes)} 可用 / ${fileSizeLabel(disk.totalBytes)} 总量\n${disk.path}`]);
    if (!disks.length) environmentFacts.push(['磁盘空间', checked ? '未读取到目录容量' : '暂无记录']);
    if (checked) environmentFacts.push(['磁盘检查时间', auditTimeFormat.format(checkedAt)]);
  }
  const facts = guidedFacts(environmentFacts);
  const checking = busy.has(`environment-space:${task.id}`);
  const diskAction = environment.verified && guided.canRefreshDiskSpace && !task.archivedAt
    ? `<div class="detail-actions guided-disk-actions"><button type="button" class="button secondary" data-action="refresh-environment-space"${checking ? ' disabled' : ''}>${icon('refresh')}${checking ? '正在刷新…' : '刷新磁盘空间'}</button></div>` : '';
  const conda = guided.stage === 'choose' && !task.archivedAt ? '' : guidedCondaPanel(task);
  const ignored = new Set(guidedList(guided.ignoredDatasetAliases));
  const authorized = guidedFacts(guidedList(guided.datasets).filter(({ name }) => !ignored.has(name)).map(({ name, source }) => [name, source]));
  const provenance = guidedList(guided.githubDatasets).map((file) => {
    const repository = githubAddress(file.repositoryUrl, true);
    const source = githubAddress(file.source);
    return `<li><strong>${esc(file.name)}</strong> · ${repository ? outboundLink(repository, file.repository || 'GitHub') : esc(file.repository)}${source ? `<br>${outboundLink(source, file.source)}` : ''}</li>`;
  }).join('');
  const environmentView = facts || diskAction || conda
    ? guidedFold('environment', environment.verified ? '已核实的实验环境' : '实验环境与备注', facts + diskAction + conda) : '';
  const sourceView = (authorized ? guidedFold('authorized-data', '已授权数据来源', authorized) : '')
    + (provenance ? guidedFold('github-provenance', '最初选用的 GitHub 数据', `<ul class="submission-list">${provenance}</ul>`) : '');
  return (scope !== 'data' ? environmentView : '') + (scope !== 'environment' ? sourceView : '');
}

async function refreshEnvironmentSpace(task) {
  const key = `environment-space:${task.id}`;
  if (!task.guided?.canRefreshDiskSpace || task.archivedAt || busy.has(key)) return;
  const epoch = authEpoch;
  busy.add(key);
  renderGuided(task);
  try {
    const result = await request(`/api/tasks/${encodeURIComponent(task.id)}/environment-space`, {}, true, 45000);
    if (epoch !== authEpoch) return;
    if (view.detail?.id === task.id && view.detail.guided?.environment) {
      Object.assign(view.detail.guided.environment, { diskSpace: result.diskSpace, diskCheckedAt: result.diskCheckedAt });
      showToast(guidedList(result.diskSpace).length ? '磁盘空间已刷新' : '未读取到目录容量，请核对远程目录');
    }
    await refresh();
  } catch (error) {
    if (epoch === authEpoch && view.detail?.id === task.id) showToast(error.message, true);
  } finally {
    if (epoch === authEpoch) {
      busy.delete(key);
      if (view.detail?.id === task.id && session.authenticated) renderGuided(view.detail);
    }
  }
}

function guidedSshAddress(target) {
  if (!target?.remoteHost || !target.remoteUser) return '';
  return `${target.remoteUser}@${target.remoteHost}${target.remotePort ? ':' + target.remotePort : ''}`;
}

function guidedTarget(task) {
  const target = task.guided.target;
  const ssh = guidedSshAddress(target);
  return ssh ? guidedFold('ssh-target', '已确认的 SSH 目标', guidedFacts([['SSH', ssh], ['基础代码目录', target.codeDir]])) : '';
}

function guidedDesign(task, { workspace = false } = {}) {
  const guided = task.guided;
  const selected = guidedList(guided.directions).find((direction) => direction.id === guided.selectedDirectionId);
  const design = guided.design;
  const preview = guidedList(design?.files).filter((file) => typeof file?.path === 'string').map((file) => {
    const canEdit = workspace && guided.canReviewCandidate && !task.archivedAt && file.path.toLowerCase() !== 'baseline.py' && file.path.endsWith('.py');
    const edit = canEdit ? `<div class="experiment-file-actions"><button type="button" class="button secondary" data-action="edit-candidate-code" data-id="${esc(file.path)}" aria-haspopup="dialog"${busy.has(`candidate-intervention:${task.id}`) ? ' disabled' : ''}>${icon('pencil')}编辑文件</button></div>` : '';
    return guidedFold(`file-${file.path}`, file.path, `${edit}<pre class="guided-code"><code>${esc(file.content)}</code></pre>`);
  }).join('');
  const detail = selected ? `<div class="guided-direction-copy"><strong>${esc(selected.title)}</strong>${guidedDirectionText(selected)}</div>${guided.notes ? guidedFacts([['研究人员备注', guided.notes]]) : ''}` : '';
  const summary = design ? `<h4>实现文件</h4>${design.summary ? `<p class="short-info">${esc(guidedText(design.summary))}</p>` : ''}${guidedFacts([['依赖', design.requirements]])}${preview}` : '';
  const archive = `${detail}${summary}${workspace ? '' : guidedTarget(task) + guidedResources(task)}`;
  return archive ? `<div class="guided-archive">${archive}</div>` : '';
}

function modelAssetList(task) {
  const guided = task.guided;
  const rows = guidedList(guided.modelAssets);
  const pending = guided.protocolPending && guided.canManageProtocol && !task.archivedAt;
  const canPrepare = guided.canPrepareModels && !pending && !task.archivedAt;
  const disabled = busy.has('models-intervention:' + task.id) ? ' disabled' : '';
  const components = { weights: '权重', config: '配置', processor: '处理器', tokenizer: '分词器', checkpoint: '检查点' };
  const actions = pending ? `<p>请先在实验协议中确认模型和版本。</p><button type="button" class="button secondary" data-action="show-protocol">查看协议与模型推荐</button>` : canPrepare ? `<div class="experiment-stage-actions">
    <button type="button" class="button secondary" data-action="models-lookup"${disabled}>重新查找</button>
    ${rows.some(row => row.status !== 'ready' && !row.issue && row.repoId?.includes('/') && !row.repoId.startsWith('/')) ? `<button type="button" class="button primary" data-action="models-download"${disabled}>下载缺失模型</button>` : ''}
    <button type="button" class="button secondary" data-action="models-verify"${disabled}>重新核验</button></div>` : '';
  const list = rows.map(row => {
    const [state, caption] = ({ ready: ['ready', '已就绪'], blocked: ['attention', '待处理'],
      downloading: ['active', '准备中'], checking: ['active', '核验中'] })[row.status] || ['pending', '待核验'];
    const parts = guidedList(row.components).map(key => components[key] || key);
    const facts = [guidedList(row.aliases).join('、'), row.origin, row.revision || row.requested,
      typeof row.autoDownload === 'boolean' ? (row.autoDownload ? '允许下载' : '仅本地核验') : '',
      Number.isFinite(row.bytes) ? fileSizeLabel(row.bytes) : '',
      Number.isFinite(row.requiredBytes) ? '需补齐 ' + fileSizeLabel(row.requiredBytes) : '',
      Number.isFinite(row.freeBytes) ? '准备时可用 ' + fileSizeLabel(row.freeBytes) : '',
      Number.isInteger(row.reusedFiles) ? `复用 ${row.reusedFiles} 个文件，下载 ${row.downloadedFiles} 个` : ''].filter(Boolean);
    const path = row.catalogPath || row.serverPath || row.manualPath;
    const link = /^https:\/\/huggingface\.co\//.test(row.source || '') ? outboundLink(row.source, '查看固定版本') : '';
    return `<li><header><strong>${esc(row.repoId)}</strong><span class="experiment-stage-badge" data-state="${state}">${caption}</span></header>
      <div>${esc([...guidedList(row.roles), ...parts].join(' · '))}</div>
      ${facts.length ? `<div>${esc(facts.join(' · '))} ${link}</div>` : ''}
      ${path ? `<code>${esc(path)}</code>` : ''}
      <small>${esc(guidedList(row.evidence).join(' · '))}</small>
      ${row.status === 'downloading' ? `<progress aria-label="已处理模型文件" value="${Number(row.completedFiles)}" max="${Number(row.totalFiles)}"></progress> ${Number(row.completedFiles)} / ${Number(row.totalFiles)} 个文件` : ''}
      ${row.status === 'downloading' && row.fileBytes > 0 ? '<progress aria-label="当前模型文件传输进度" max="' + Number(row.fileBytes) + '" value="' + Number(row.transferredBytes) + '"></progress>' : ''}
      <p class="experiment-stage-note" data-state="${state}">${esc(row.message || '')} ${row.reasonCode ? '<code>' + esc(row.reasonCode) + '</code>' : ''}</p>
      ${canPrepare && (!row.issue || row.canResolve) ? `<button type="button" class="button secondary" data-action="model-path" data-id="${esc(row.key)}"${disabled}>${row.canResolve ? '指定仓库或路径' : '指定服务器路径'}</button>` : ''}
    </li>`;
  }).join('');
  const empty = guided.dataPreparation?.modelTotal === 0
    ? '当前未识别到必需的外部模型。代码生成和保存后会再次核对。'
    : '待核对研究方案和实验代码中的模型依赖。';
  return `<section class="model-assets" aria-label="实验模型"><strong>实验模型</strong>
    ${list ? `<ul>${list}</ul>` : `<p class="short-info">${empty}</p>`}${actions}</section>`;
}

function openModelPath(task, key) {
  const row = guidedList(task.guided?.modelAssets).find(m => m.key === key);
  if (!task.guided?.canPrepareModels || !row) return;
  const form = $('model-path-form');
  form.dataset.task = task.id;
  form.dataset.key = key;
  form.elements.path.value = row.manualPath || (row.canResolve ? '' : row.catalogPath || row.serverPath || '');
  $('model-repo-field').hidden = !row.canResolve;
  form.elements.repoId.value = row.repositoryAlias && !row.manualPath ? row.repoId : '';
  $('model-path-name').textContent = row.repoId;
  $('model-path-error').textContent = '';
  $('model-path-dialog').showModal();
}

$('model-path-form').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  if (form.dataset.task !== view.detail?.id) return;
  try {
    if (await interveneExperiment(view.detail, 'models', { action: 'bind', key: form.dataset.key, path: form.elements.path.value.trim(), repoId: form.elements.repoId.value.trim() })) {
      $('model-path-dialog').close();
    }
  } catch (error) {
    $('model-path-error').textContent = error.message;
  }
});

function experimentPreparation(task) {
  const guided = task.guided;
  const result = guided.dataPreparation;
  const total = asNumber(result?.total);
  const seconds = asNumber(result?.durationSeconds);
  const budget = asNumber(result?.budgetHours);
  const dataFacts = guidedFacts([
    ['选定数据', total === null ? '' : `${numberLabel(total)} 项`],
    ['已核验模型', Number.isInteger(result?.modelTotal) ? `${result.modelReady} / ${result.modelTotal} 项` : '待核验'],
    ['准备耗时', seconds === null ? '' : `${numberLabel(seconds)} 秒`],
    ['准备时限', budget === null ? '' : `${numberLabel(budget)} 小时`],
  ]);
  const note = result?.status === 'ready' ? '数据已准备，模型核验结果见下方清单。'
    : result?.message && (result.status === 'stopped' || !task.decision?.question) ? result.message : '';
  const source = !task.archivedAt && guided.canEditDatasetSources && (task.status !== 'decision' || guided.canManageBaseline || guided.canReviewCandidate)
    ? '<button type="button" class="button secondary" data-action="edit-dataset-sources">补充或更换数据来源</button>' : '';
  return `${note ? `<p class="experiment-stage-note">${esc(note)}</p>` : ''}${dataFacts}${source}${modelAssetList(task)}${guidedDatasetInspection(guided)}${guidedResourceSummary(guided, 'data')}${guidedResources(task, 'data')}`;
}

const baselineSettingLabels = { threshold: '阈值', model: '模型版本', configuration: '实现配置' };
const baselineSkippableStatuses = ['failed', 'stopped', 'needs_confirmation'];
const baselineOptionLabels = { server: '服务器可复用', public: '公开版本 · 待准备', trial: '联调建议' };

function baselineAssumptions(result) {
  return result?.status === 'needs_confirmation' ? guidedList(result.assumptions).filter((item) => typeof item?.id === 'string' && item.id) : [];
}

function baselineSettingLabel(kind) {
  return Object.hasOwn(baselineSettingLabels, kind) ? baselineSettingLabels[kind] : baselineSettingLabels.configuration;
}

function baselineOptions(item, fieldId = '') {
  const valid = (value) => item.kind === 'threshold' ? Number.isFinite(value) : typeof value === 'string' && Boolean(value.trim());
  const options = guidedList(item.options).filter((option) => option && valid(option.value));
  if (!options.length && valid(item.suggested)) options.push({ value: item.suggested, availability: 'trial' });
  if (!options.length) return '';
  const rows = options.map((option) => {
    const value = String(option.value);
    const label = guidedText(option.label).trim() || value;
    const title = item.kind === 'threshold' && label !== value ? `${value} · ${label}` : label;
    const availability = Object.hasOwn(baselineOptionLabels, option.availability) ? baselineOptionLabels[option.availability] : '';
    const source = typeof option.source === 'string' && option.source ? outboundLink(option.source, '来源') || esc(option.source) : '';
    const path = option.availability === 'server' && label !== value ? `<small>${esc(value)}</small>` : '';
    const select = fieldId ? `<button type="button" class="button secondary" data-action="choose-baseline-option" data-field="${esc(fieldId)}" data-option="${esc(value)}" aria-label="选用 ${esc(title)}">选用</button>` : '';
    return `<li><div class="experiment-setting-option-info"><div class="experiment-setting-option-heading"><strong>${esc(title)}</strong>${availability ? `<span class="experiment-stage-badge" data-state="${option.availability === 'server' ? 'ready' : 'neutral'}">${availability}</span>` : ''}</div>${option.detail ? `<p>${esc(option.detail)}</p>` : ''}${path}${option.revision ? `<small>版本 ${esc(option.revision)}</small>` : ''}${source ? `<small>${source}</small>` : ''}</div>${select}</li>`;
  }).join('');
  return `<ul class="experiment-setting-options" aria-label="候选配置">${rows}</ul>`;
}

function baselinePublishedSettings(result) {
  const rows = guidedList(result.publishedSettings).filter((item) => item?.label && guidedText(item.value)).map((item) => {
    const location = Number.isInteger(item.page) && item.page > 0 ? `第 ${item.page} 页` : '来源';
    const source = item.source ? outboundLink(item.source, location) || esc(item.source) : '';
    return `<li><div class="experiment-evidence-heading"><strong>${esc(item.label)}</strong><span>${esc(guidedText(item.value))}</span></div>${item.detail ? `<p>${esc(item.detail)}</p>` : ''}${source ? `<small>${source}</small>` : ''}</li>`;
  }).join('');
  return rows ? `<section class="experiment-baseline-evidence"><h4>论文明确的配置</h4><ul class="experiment-evidence-list">${rows}</ul></section>` : '';
}

function baselineConfirmedSettings(result) {
  const rows = guidedList(result.confirmedSettings).filter((item) => item?.id).map((item) => {
    const option = item.option;
    const source = typeof option?.source === 'string' && option.source ? outboundLink(option.source, '来源') || esc(option.source) : '';
    return `<li><div class="experiment-evidence-heading"><strong>${esc(item.label || item.id)}</strong><small>${baselineSettingLabel(item.kind)}</small></div><p>${esc(guidedText(item.value))}</p>${option?.detail ? `<p>${esc(option.detail)}</p>` : ''}${source ? `<small>${source}</small>` : ''}</li>`;
  }).join('');
  return rows ? `<section class="experiment-baseline-evidence"><h4>研究者已确认的配置</h4><ul class="experiment-evidence-list">${rows}</ul></section>` : '';
}

function baselineConfirmationFields(assumptions) {
  return assumptions.map((item, index) => {
    const id = `baseline-setting-${index}`;
    const type = item.kind === 'threshold' ? 'type="number" step="any"' : 'type="text" maxlength="500"';
    return `<div class="experiment-setting-field"><label for="${id}">${esc(item.label || item.id)} <small>${baselineSettingLabel(item.kind)}</small></label><input id="${id}" name="baseline-value-${esc(item.id)}" ${type} autocomplete="off" required${item.detail ? ` aria-describedby="${id}-help"` : ''}>${item.detail ? `<div id="${id}-help" class="experiment-setting-help"><p>${esc(item.detail)}</p></div>` : ''}${baselineOptions(item, id)}</div>`;
  }).join('');
}

function baselineConfirmation(result, data, finishedAt) {
  const assumptions = baselineAssumptions(result);
  if (!assumptions.length || (finishedAt && finishedAt !== result.finishedAt)) {
    throw new Error('待确认配置已更新，请关闭对话框后重新打开。');
  }
  const values = assumptions.map((item) => {
    const value = (data[`baseline-value-${item.id}`] || '').trim();
    if (!value) throw new Error(`请填写 ${item.label || item.id}。`);
    if (item.kind !== 'threshold') return { id: item.id, value };
    const number = Number(value);
    if (!Number.isFinite(number)) throw new Error(`请为 ${item.label || item.id} 输入有效数字。`);
    return { id: item.id, value: number };
  });
  return { action: 'confirm', values, ...(finishedAt ? { finishedAt } : {}) };
}

function baselineMaterials(result) {
  const materialLabels = { paper: '论文正文', supplement: '补充材料', repository: '作者源码仓库' };
  const statusLabels = { read: '已读取', verified: '已核实', unavailable: '未取得', unverified: '待核实' };
  const materials = guidedList(result.materials).filter(Boolean).map((material) => {
    const kind = Object.hasOwn(materialLabels, material.kind) ? materialLabels[material.kind] : '参考资料';
    const status = Object.hasOwn(statusLabels, material.status) ? statusLabels[material.status] : '待核实';
    const state = ['read', 'verified'].includes(material.status) ? 'ready' : 'attention';
    const source = guidedText(material.source);
    const title = guidedText(material.title) || source || kind;
    const link = source ? outboundLink(source, title) : '';
    return `<li><div class="experiment-evidence-heading"><strong>${link || esc(title)}</strong><span class="experiment-stage-badge" data-state="${state}">${status}</span></div><small>${kind}${material.revision ? ` · 版本 ${esc(material.revision)}` : ''}</small>${material.detail ? `<p>${esc(material.detail)}</p>` : ''}</li>`;
  }).join('');
  const warnings = guidedList(result.materialWarnings).filter((warning) => typeof warning === 'string' && warning.trim())
    .map((warning) => `<li class="experiment-stage-note" data-state="attention">${esc(warning)}</li>`).join('');
  return materials || warnings ? `<section class="experiment-baseline-evidence"><h4>资料核对</h4>${materials ? `<ul class="experiment-evidence-list">${materials}</ul>` : ''}${warnings ? `<ul class="experiment-material-warnings">${warnings}</ul>` : ''}</section>` : '';
}

function experimentBaseline(task) {
  const guided = task.guided;
  const result = guided.baselineReproduction;
  const selection = guided.baselineSelection;
  const selectedPaperId = result?.paperId || selection?.paperId;
  const selectedPaper = guidedList(guided.papers).find((paper) => paper.id === selectedPaperId);
  const selectedTitle = selectedPaper?.title || guidedList(guided.analyses).find((item) => item.paperId === selectedPaperId)?.title;
  const selectedFact = selectedTitle ? `<p class="experiment-source"><strong>复现目标</strong> ${outboundLink(selectedPaper?.url, selectedTitle) || esc(selectedTitle)}</p>` : '';
  if (!result) {
    const pendingNote = selection?.mode === 'reproduce' ? '数据就绪后将准备复现所选论文的方法。' : selection?.mode === 'skip' ? '已选择跳过文献方法复现。'
      : guided.workflowVersion ? '数据与模型准备完成后，可以选择重现文献方法或直接实现新方法。' : '此任务的历史记录未单独核验文献方法源码。';
    return `${selectedFact}<p class="experiment-stage-note">${pendingNote}</p>${guidedResourceSummary(guided, 'baseline')}`;
  }
  const source = typeof result.source === 'string' && result.source ? outboundLink(result.source, result.source) : '';
  const sourceText = typeof result.source === 'string' ? result.source : '';
  const attempt = asNumber(result.attempt);
  const note = result.message ? `<p class="experiment-stage-note" data-state="${['failed', 'needs_confirmation', 'optional'].includes(result.status) ? 'attention' : 'neutral'}">${esc(result.message)}</p>` : '';
  const mode = ({ official: '作者发布的源码', independent: '依据论文独立实现' })[result.mode];
  const sourceLabel = result.mode === 'independent' || (result.mode === 'official' && result.status !== 'ready') ? '重现依据' : '代码来源';
  const provenance = source ? `<p class="experiment-source"><strong>${sourceLabel}</strong> ${source}</p>` : '';
  const facts = guidedFacts([
    ['重现方式', typeof mode === 'string' ? mode : ''],
    [sourceLabel, source ? '' : sourceText],
    ['固定版本', result.revision],
    ['接口约定', result.contract],
    ['依赖', guidedList(result.requirements).join('、')],
    ['记录轮次', attempt === null ? '' : `第 ${numberLabel(attempt)} 轮`],
    ['原失败记录', result.failure !== result.message ? result.failure : ''],
    ['研究者说明', result.researcherNote],
  ]);
  const files = guidedList(result.files).filter((file) => typeof file?.path === 'string').map((file) =>
    guidedFold(`baseline-${file.path}`, file.path, `<pre class="guided-code"><code>${esc(file.content)}</code></pre>`)).join('');
  const busyAction = busy.has(`baseline-intervention:${task.id}`);
  const disabled = busyAction ? ' disabled' : '';
  const assumptions = baselineAssumptions(result);
  const confirm = assumptions.length
    ? `<button type="button" class="button primary" data-action="confirm-paper-baseline" aria-haspopup="dialog"${disabled}>确认配置并继续</button>` : '';
  const skip = baselineSkippableStatuses.includes(result.status)
    ? `<button type="button" class="button secondary" data-action="skip-paper-baseline" aria-haspopup="dialog"${disabled}>直接实现新方法</button>` : '';
  const actionButtons = result.status === 'optional'
    ? `<button type="button" class="button primary" data-action="start-paper-baseline"${disabled}>开始文献方法重现</button><button type="button" class="button secondary" data-action="skip-paper-baseline"${disabled}>直接实现新方法</button>`
    : `${confirm}<button type="button" class="button ${confirm ? 'secondary' : 'primary'}" data-action="retry-paper-baseline"${disabled}>${icon('refresh')}重试文献方法重现</button><button type="button" class="button secondary" data-action="edit-paper-baseline" aria-haspopup="dialog"${disabled}>${icon('pencil')}${result.status === 'ready' ? '替换基线源码' : '补充基线源码'}</button>${skip}`;
  const actions = !task.archivedAt && guided.canManageBaseline
    ? `<div class="experiment-stage-actions">${actionButtons}</div>` : '';
  const pending = assumptions.map((item) => `<li><div class="experiment-evidence-heading"><strong>${esc(item.label || item.id)}</strong><small>${baselineSettingLabel(item.kind)}</small></div>${item.detail ? `<p>${esc(item.detail)}</p>` : ''}${baselineOptions(item)}</li>`).join('');
  const settings = pending ? `<section class="experiment-baseline-evidence"><h4>待确认配置</h4><ul class="experiment-evidence-list">${pending}</ul></section>` : '';
  const ready = result.status === 'ready' ? '<p class="short-info">此阶段记录源码与接口核验。指标以实际运行结果为准。</p>' : '';
  return `${selectedFact}${note}${actions}${settings}${baselineConfirmedSettings(result)}${baselinePublishedSettings(result)}${provenance}${facts}${baselineMaterials(result)}${ready}${files}${guidedResourceSummary(guided, 'baseline')}`;
}

function experimentCandidate(task) {
  const guided = task.guided;
  const implementation = guided.candidateImplementation;
  const disabled = busy.has(`candidate-intervention:${task.id}`) ? ' disabled' : '';
  const review = !task.archivedAt && guided.canReviewCandidate
    ? `<div class="experiment-stage-actions"><button type="button" class="button primary" data-action="approve-candidate"${guided.stage === 'data_error' ? ' disabled title="请先补齐模型"' : disabled}>${icon('play')}运行实验</button>${guided.canEditExecutionPlan ? `<button type="button" class="button secondary" data-action="edit-execution-plan"${disabled}>${icon('plan')}配置运行计划</button>` : ''}<button type="button" class="button secondary" data-action="regenerate-candidate"${disabled}>${icon('refresh')}重新生成代码</button></div>` : '';
  const outcome = implementation?.message || (!guided.design ? '等待新方法实现。' : '');
  const cutoff = guidedList(guided.automaticResources).some(row => row.timePolicy === 'clip-at-video-end' && row.clampedVideos);
  const timingNote = cutoff && review
    ? '<p class="experiment-stage-note">本任务采用片尾截止规则。运行前请核对代码读取了 RESEARCH_MEDIA_TIMING_FILE，基线和候选共用同一份截止时间，保留全部问题和原始标注。</p>' : '';
  const modified = timeLabel(implementation?.researcherEditedAt);
  return `${outcome ? `<p class="experiment-stage-note">${esc(outcome)}</p>` : ''}${timingNote}${modified ? `<p class="short-info">研究者最近保存代码 ${esc(modified)}</p>` : ''}${review}${guidedDesign(task, { workspace: true })}`;
}

function repairAction(task, name, label, primary = false) {
  if (!guidedList(task.guided.repairActions).includes(name)) return '';
  const disabled = busy.has('repair:' + task.id) ? ' disabled' : '';
  return `<button type="button" class="button ${primary ? 'primary' : 'secondary'}" data-action="experiment-repair" data-option="${name}"${disabled}>${label}</button>`;
}

function serverEvidence(row) {
  const info = row.evidence;
  if (!info) return '';
  const outcomes = { CACHE_LINK_OUTSIDE_MODEL_DIR: '共享缓存链接解析到模型目录外',
    NO_LAYOUT_CONFLICT: '未发现目录归属冲突', EXTERNAL_TARGET: '链接目标未经授权',
    VIEW_MANIFEST_MISMATCH: '文件清单与固定版本不符', REVISION_MISMATCH: '版本不一致',
    BINDING_MISMATCH: '部署绑定不一致', INDEX_MISMATCH: '权重索引与分片不一致',
    SOURCE_MISMATCH: '部署源码与当前代码不一致', DEPLOYMENT_AMBIGUOUS: '无法唯一确定失败目录',
    ASSET_ROOT_CHANGED: '资产目录已变更', UNTRUSTED_ROOT: '模型根目录无法核实' };
  const summary = info.error ? outcomes[info.error] || info.error : `${info.run} · ${info.sourceMatches ? '部署源码一致' : '源码待核实'}`;
  const rows = Object.entries(info.models || {}).map(([name, item]) => {
    const facts = [outcomes[item.finding] || item.finding, item.exception,
      item.aliasMatches && item.repoMatches ? '别名与仓库绑定一致' : '',
      item.pinMatches ? '固定版本一致' : '', item.viewVerified ? '缓存清单一致' : '',
      item.configObject ? `配置可读（目录${item.configInside ? '内' : '外'}）` : '',
      Number.isInteger(item.weights) ? `权重 ${item.weights} 个，目录外 ${item.weightsOutside ?? '待核对'} 个` : '',
      item.indexMatches ? '权重布局核验通过' : ''].filter(Boolean);
    return `<p><b>${esc(name)}</b> · ${esc(facts.join('，'))}</p>`;
  }).join('');
  const lines = guidedList(row.guardLines).map(g => `${g.file} 第 ${g.line} 行`).filter((v,i,a) => a.indexOf(v) === i);
  const views = guidedList(row.cacheViews);
  const result = views.length ? `<p>独立模型目录已验证，创建 ${views.filter(v => v === 'created').length} 个，复用 ${views.filter(v => v === 'reused').length} 个。本轮使用新目录，原代码和共享缓存未变。</p>` : '';
  return `<div class="repair-evidence"><b>服务器只读取证</b><p>${esc(summary)}</p>${rows}
    ${lines.length ? `<p>相关路径检查 · ${esc(lines.join('、'))}</p>` : ''}
    <small>依据失败部署保存的配置和当前文件，无法还原程序捕获后未输出的异常。</small>${result}</div>`;
}

function experimentRepair(task) {
  const state = task.guided.experimentRepair || {};
  const history = guidedList(state.history);
  const start = repairAction(task, 'investigate', '补充取证并续跑', true)
    || repairAction(task, 'start', '诊断修复并续跑', true);
  if (!start && !state.status) return '';
  const labels = { queued: '复核输入', diagnosing: '分析故障', collecting: '只读取证', rediagnosing: '二次诊断', checking: '验证修复', running: '继续实验',
    success: '运行通过', review: '待裁决', approved: '待审核运行', rejected: '已拒绝',
    manual: '人工审核', rolled_back: '已回退', paused: '已暂停', failed: '未通过' };
  const records = history.map((row, index) => {
    const head = `第 ${row.round} 轮 · ${row.step} · 退出码 ${row.exitCode}`;
    const counts = Object.entries(row.checks || row.observed || {}).map(([name, count]) => `${name}（${count} 个权重文件）`).join('、');
    const diff = row.diff ? `<details data-guided-fold="repair-diff-${index}"><summary>查看代码差异</summary><pre>${esc(row.diff)}</pre></details>` : '';
    return `<article><strong>${esc(head)}</strong><small>${esc(row.model)}</small>
      ${[row.diagnosis, row.reason].filter(Boolean).map(text => `<p>${esc(text)}</p>`).join('')}
      ${serverEvidence(row)}${row.secondDiagnosis ? `<strong>二次诊断 · ${esc(row.secondModel)}</strong>` : ''}
      ${[row.secondDiagnosis, row.secondReason, counts, row.message, row.result].filter(Boolean).map(text => `<p>${esc(text)}</p>`).join('')}${diff}</article>`;
  }).join('');
  const actions = [start, repairAction(task, 'approve', '接受补丁并审核代码', true),
    repairAction(task, 'reject', '拒绝补丁'), repairAction(task, 'edit', '转人工修改'), repairAction(task, 'rollback', '恢复修复前代码')].join('');
  const explanation = '仅自动应用平台可验证的工程修复。其他建议需要研究者确认，接受后仍须审核并点击运行。';
  return `<section class="repair-panel" aria-label="实验自动诊断与修复" data-state="${esc(state.status || 'idle')}">
    <header><h4>自动诊断与修复</h4><span>${state.attempt ? `第 ${esc(state.attempt)} 次实验 · ` : ''}${esc(labels[state.status] || '可诊断')} · ${history.length} / 3 轮</span></header>
    <p role="status">${esc(state.message || '分析上次失败的日志、模型绑定及相关代码，验证通过后按原计划继续。')}</p>
    ${records}${actions ? `<small>${explanation}</small><div class="experiment-stage-actions">${actions}</div>` : ''}
  </section>`;
}

async function submitExperimentRepair(task, action) {
  const key = 'repair:' + task.id;
  if (busy.has(key) || !guidedList(task.guided?.repairActions).includes(action)) return;
  if (action === 'rollback' && !window.confirm('恢复修复前的实验代码？已保存的日志和修复差异将保留。')) return;
  const epoch = authEpoch;
  busy.add(key);
  render();
  try {
    await request(`/api/tasks/${encodeURIComponent(task.id)}/repair`, {
      action, attempt: task.attempt, repairId: task.guided.experimentRepair?.id || '',
    }, true, enqueueTimeoutMs);
    if (epoch !== authEpoch) return;
    experimentStageSelections.delete(task.id);
    await refresh();
    if (epoch === authEpoch) showToast(({ start: '已提交诊断，验证通过后自动续跑', investigate: '已提交只读取证，验证通过后自动续跑', approve: '请审核代码后确认运行',
      reject: '已保留原代码', edit: '已返回新方法代码审核', rollback: '已恢复修复前的代码' })[action]);
  } finally {
    busy.delete(key);
    if (epoch === authEpoch) render();
  }
}

function experimentRuntime(task) {
  const guided = task.guided;
  const pending = !guided.experimentResult && !guidedList(guided.executionSteps).length && !['deploy', 'run'].includes(guided.stage);
  const state = pending ? '尚未启动实验。' : guided.experimentResult?.executionReached === false ? '本轮未进入实验执行。' : '';
  const note = state ? `<p class="experiment-stage-note">${state}</p>` : '';
  return `${experimentRepair(task)}${note}${guidedResourceSummary(guided, 'runtime')}${guidedServerDirectories(task)}${guidedTarget(task)}${guidedResources(task, 'environment')}`;
}

function canInterveneExperiment(task, group) {
  return !task?.archivedAt && Boolean(group === 'baseline' ? task?.guided?.canManageBaseline : group === 'models' ? task?.guided?.canPrepareModels : task?.guided?.canReviewCandidate);
}

async function interveneExperiment(task, group, data) {
  if (!canInterveneExperiment(task, group)) throw new Error('当前阶段已更新，请刷新后选择操作。');
  const key = `${group}-intervention:${task.id}`;
  if (busy.has(key)) return false;
  const epoch = authEpoch;
  busy.add(key);
  render();
  try {
    await request(`/api/tasks/${encodeURIComponent(task.id)}/${group}`, data, true, enqueueTimeoutMs);
    if (epoch !== authEpoch) return false;
    experimentStageSelections.delete(task.id);
    await refresh();
    if (epoch !== authEpoch) return false;
    const messages = { start: '已安排文献方法重现', retry: '已安排重试文献方法重现', skip: '已安排实现新方法', save: '源码已保存',
      confirm: '已保存研究者配置，继续文献方法重现',
      lookup: '正在查找服务器上的模型', download: '已安排补齐模型文件', bind: '已更新模型路径并安排核验', verify: '正在重新核验数据与模型',
      run: '已提交实验运行', regenerate: '已安排重新生成代码' };
    showToast(messages[data.action]);
    return true;
  } finally {
    if (epoch === authEpoch) {
      busy.delete(key);
      if (session.authenticated) render();
    }
  }
}

function openExperimentIntervention(task, mode, path = '') {
  const group = mode.startsWith('baseline') ? 'baseline' : 'candidate';
  if (!canInterveneExperiment(task, group)) return;
  const dialog = $('experiment-intervention-dialog');
  if (dialog.open) return;
  const form = $('experiment-intervention-form');
  const baseline = task.guided.baselineReproduction;
  const skip = mode === 'baseline-skip';
  const confirm = mode === 'baseline-confirm';
  const assumptions = confirm ? baselineAssumptions(baseline) : [];
  if (skip && !baselineSkippableStatuses.includes(baseline?.status)) return;
  if (confirm && !assumptions.length) return;
  const files = guidedList(group === 'baseline' ? baseline?.files : task.guided.design?.files);
  const file = files.find((row) => row.path === (group === 'baseline' ? 'baseline.py' : path));
  if (group === 'candidate' && (!file || file.path.toLowerCase() === 'baseline.py' || !file.path.endsWith('.py'))) return;
  form.reset();
  Object.assign(form.dataset, { taskId: task.id, group, mode, path, finishedAt: confirm ? baseline.finishedAt || '' : '' });
  const code = !skip && !confirm;
  form.elements.reason.disabled = !skip;
  form.elements.reason.required = false;
  form.elements.content.disabled = !code;
  form.elements.content.required = code;
  form.elements.content.value = code ? file?.content || '' : '';
  $('experiment-intervention-code-field').hidden = !code;
  $('experiment-intervention-reason-field').hidden = !skip;
  const settings = $('experiment-intervention-settings');
  settings.innerHTML = baselineConfirmationFields(assumptions);
  settings.hidden = !confirm;
  $('experiment-intervention-title').textContent = confirm ? '确认文献方法配置' : skip ? '直接实现新方法'
    : group === 'baseline' ? '补充 baseline.py' : `编辑 ${file.path}`;
  $('experiment-intervention-task').textContent = task.title;
  $('experiment-intervention-help').textContent = confirm ? '逐项选用候选配置，或自行填写。保存后，平台按确认的值继续重现。'
    : skip ? '可补充本轮重现的限制。平台会保留已有的重现记录。'
    : group === 'baseline' ? '提交提供 run_baseline(data, seed) 接口的 Python 源码。平台会检查语法与接口，并记录源码由研究者提供。'
    : '保存会检查当前文件和实验入口。确认实现后，可在工作台发起实验。';
  $('experiment-intervention-submit').textContent = confirm ? '保存配置并继续' : skip ? '继续实现新方法' : '保存源码';
  $('experiment-intervention-error').hidden = true;
  dialog.showModal();
  const focus = confirm ? settings.querySelector('input') : skip ? form.elements.reason : form.elements.content;
  focus?.focus();
}

function recoveryCanOpenSettings(message) {
  return /\b(?:401|403)\b|API[\s\S]{0,32}(?:密钥|未配置|无效|未授权|认证)|(?:缺少|缺失|未设置|未配置|无效|错误)[\s\S]{0,26}(?:密钥|凭据)|(?:invalid\s+api\s+key|unauthorized|forbidden)|(?:SSH|Python|服务器环境未核实)/i.test(message);
}

function guidedRecoveryPanel(task) {
  const stage = guidedRecoveryStage(task);
  if (!stage) return '';
  const labels = {
    literature: ['文献分析已暂停', '继续分析'],
    choose: ['方向选择已暂停', '继续选择方向'],
    data: ['数据与模型准备已暂停', '继续准备数据与模型'],
    design: ['实验准备已暂停', '继续实验准备'],
  };
  const [heading, action] = labels[stage];
  const latestProblem = [...(task.logs || [])].reverse().find((row) => ['warning', 'warn', 'error'].includes(row.level));
  const lastRecorded = latestProblem?.message ? `最近的问题记录　${latestProblem.message}` : '';
  const reason = task.guided.error || task.guided.retry?.reason || lastRecorded || task.summary || '';
  const local = guidedRecoveryState.get(task.id) || {};
  const submitting = busy.has(`guided-retry:${task.id}`);
  const refreshing = busy.has(`guided-refresh:${task.id}`);
  const submitText = submitting ? '正在提交…' : local.acknowledged ? '已提交' : action;
  const settings = recoveryCanOpenSettings(`${reason} ${local.error || ''}`)
    ? `<button type="button" class="button secondary" data-action="settings">${icon('settings')}打开运行设置</button>` : '';
  return `<section class="guided-recovery" aria-label="${heading}"><h4>${icon('decision')}${heading}</h4>${reason ? `<p class="guided-recovery-reason">${esc(reason)}</p>` : ''}<p class="guided-recovery-note">继续将使用当前任务及已保留的研究结果。</p>${local.error ? `<p class="form-error" role="alert">${esc(local.error)}</p>` : ''}${local.acknowledged ? '<p class="guided-recovery-status" role="status">继续请求已提交，正在获取最新任务状态。</p>' : ''}<div class="guided-recovery-actions"><button type="button" class="button primary guided-primary-action" data-action="guided-retry"${submitting || refreshing || local.acknowledged ? ' disabled' : ''}>${icon('play')}${submitText}</button><button type="button" class="button secondary" data-action="guided-refresh"${refreshing || submitting ? ' disabled' : ''}>${icon('refresh')}${refreshing ? '正在刷新…' : '刷新任务状态'}</button>${settings}</div></section>`;
}

function renderGuided(task) {
  const guided = task.guided;
  if (!guided || typeof guided !== 'object') {
    announceGuidedActivity('');
    setSection('guided-slot', '');
    return;
  }
  const recovery = task.archivedAt ? '' : guidedRecoveryPanel(task);
  const live = !task.archivedAt && guided.stage === 'choose' ? guidedDirectionForm(task) : '';
  const ranked = guidedRankedPapers(guided);
  const related = guidedRelatedLiterature(task, ranked);
  const current = task.status === 'stopped' ? '已停止' : guidedStageLabels[guided.stage] || '研究准备中';
  const prepared = guided.dataPreparation?.status === 'ready';
  const preparedTotal = asNumber(guided.dataPreparation?.total);
  const dataOutcome = prepared ? `<p class="guided-data-ready">${preparedTotal !== null && preparedTotal > 0 ? `${numberLabel(preparedTotal)} 项数据已就绪` : '实验数据已就绪'}</p>` : '';
  const slot = $('guided-slot');
  const focused = document.activeElement;
  const baselineFocused = focused?.id === 'guided-baseline-paper' && slot.contains(focused);
  const regenerationFocused = focused?.id === 'guided-direction-regeneration-status' && slot.contains(focused);
  const regenerateButtonFocused = focused?.dataset?.action === 'regenerate-guided-directions' && slot.contains(focused);
  const caret = focused?.id && slot.contains(focused) && Number.isInteger(focused.selectionStart)
    ? [focused.id, focused.selectionStart, focused.selectionEnd, focused.selectionDirection] : null;
  const expanded = new Set([...slot.querySelectorAll('[data-guided-fold][open]')].map((entry) => entry.dataset.guidedFold));
  const previousLog = $('guided-analysis-log-list');
  const previousRepos = $('github-dataset-result-list');
  const previousRepoDirection = previousRepos?.dataset.direction;
  const previousRepoTop = previousRepos?.scrollTop || 0;
  const previousCondaTop = $('guided-conda-list')?.scrollTop || 0;
  const previousTop = previousLog?.scrollTop || 0;
  const follow = !previousLog || previousLog.scrollHeight - previousLog.clientHeight - previousTop < 12;
  let html;
  if (usesExperimentWorkspace(task)) {
    renderExperimentNavigation(task);
    const selected = selectedExperimentStage(task);
    const active = activeExperimentStage(task);
    const [title, symbol] = experimentStages[selected];
    const [state, caption] = experimentStageState(task, selected, active);
    const progress = selected === active && !task.archivedAt ? recovery || guidedActivity(task) : '';
    if (!progress && !recovery) announceGuidedActivity('');
    const stageBody = { data: experimentPreparation, baseline: experimentBaseline, candidate: experimentCandidate, runtime: experimentRuntime };
    const reference = selected === 'baseline' ? guidedFold('baseline-paper-context', '参考文献与方法依据', guidedPapers(guided, ranked)) : '';
    html = `<section id="experiment-stage-detail" class="panel guided-panel experiment-stage-panel" aria-labelledby="experiment-stage-title"><header class="panel-head"><div>${icon(symbol)}<h3 id="experiment-stage-title">${title}</h3></div><span class="experiment-stage-badge" data-state="${state}">${caption}</span></header><div class="panel-content">${progress}${stageBody[selected](task)}${related}${reference}</div></section>`;
  } else {
    html = `<section class="panel guided-panel"><header class="panel-head"><div>${icon('spark')}<h3>文献驱动研究</h3></div><span class="badge${recovery || guided.stage === 'data_error' ? ' badge-decision' : ' badge-planning'}">${current}</span></header><div class="panel-content">${guidedServerDirectories(task)}${guidedMilestones(task)}${dataOutcome}${recovery || guidedActivity(task)}${guidedDatasetInspection(guided)}${guidedResourceSummary(guided)}${related}${guidedAnalysisLog(task)}${guidedPapers(guided, ranked)}${live}${guidedDesign(task)}</div></section>`;
  }
  if (recovery) announceGuidedActivity('研究已暂停，可以继续当前任务。');
  if (setSection('guided-slot', html)) {
    for (const entry of slot.querySelectorAll('[data-guided-fold]')) if (expanded.has(entry.dataset.guidedFold)) entry.open = true;
    const log = $('guided-analysis-log-list');
    if (log) log.scrollTop = follow ? log.scrollHeight : previousTop;
    const repos = $('github-dataset-result-list');
    if (repos && repos.dataset.direction === previousRepoDirection) repos.scrollTop = previousRepoTop;
    const conda = $('guided-conda-list');
    if (conda) conda.scrollTop = previousCondaTop;
    if (caret) $(caret[0])?.setSelectionRange(...caret.slice(1));
    if (baselineFocused) $('guided-baseline-paper')?.focus({ preventScroll: true });
    if (regenerationFocused) $('guided-direction-regeneration-status')?.focus({ preventScroll: true });
    if (regenerateButtonFocused) slot.querySelector('[data-action="regenerate-guided-directions"]:enabled')?.focus({ preventScroll: true });
  }
  if (guided.stage === 'choose') updateGuidedSourceSummary(guidedChoiceDraft(task));
  updateGuidedElapsed();
}

async function retryGuided(task) {
  const key = `guided-retry:${task.id}`;
  if (!guidedRecoveryStage(task) || busy.has(key) || busy.has(`guided-refresh:${task.id}`) || guidedRecoveryState.get(task.id)?.acknowledged) return;
  const epoch = authEpoch;
  const local = { acknowledged: false, error: '' };
  guidedRecoveryState.set(task.id, local);
  busy.add(key);
  render();
  try {
    await request(`/api/tasks/${encodeURIComponent(task.id)}/guided-retry`, {}, true, enqueueTimeoutMs);
    if (epoch !== authEpoch) return;
    local.acknowledged = true;
    showToast('继续请求已提交');
  } catch (error) {
    if (epoch !== authEpoch) return;
    if (error.status === 404 && /^找不到此(?:操作|资源)。?$/.test(error.message)) {
      local.error = '当前后台尚未加载研究恢复功能，请重启自动化科研平台后再试。';
    } else {
      local.error = error instanceof TypeError ? '连接暂时中断，请刷新任务状态后重试。' : error.message;
    }
  } finally {
    if (epoch === authEpoch) {
      busy.delete(key);
      if (session.authenticated) render();
    }
  }
  if (local.acknowledged && epoch === authEpoch) void refresh();
}

async function refreshRelatedLiterature(task) {
  const key = `guided-literature-discovery:${task.id}`;
  if (!task.guided?.canRefreshRelatedLiterature || task.archivedAt || busy.has(key) || task.guided.literatureDiscovery?.status === 'searching'
      || regeneratingGuidedDirections(task)) return;
  const epoch = authEpoch;
  busy.add(key);
  renderGuided(task);
  try {
    await request(`/api/tasks/${encodeURIComponent(task.id)}/literature-discovery`, {}, true, enqueueTimeoutMs);
    if (epoch === authEpoch) await refresh();
  } catch (error) {
    if (epoch === authEpoch && view.detail?.id === task.id) showToast(error.message, true);
  } finally {
    if (epoch === authEpoch) {
      busy.delete(key);
      if (session.authenticated && view.detail?.id === task.id) renderGuided(view.detail);
    }
  }
}

async function regenerateGuidedDirections(task) {
  const guided = task.guided;
  if (!guided?.canRegenerateDirections || task.archivedAt || task.status !== 'direction' || guided.stage !== 'choose' || guided.selectedDirectionId
      || regeneratingGuidedDirections(task) || busy.has(`guided-literature-discovery:${task.id}`)
      || guided.literatureDiscovery?.status === 'searching' || busy.has(`guided-direction:${task.id}`)) return;
  const key = `guided-directions-regenerate:${task.id}`;
  const epoch = authEpoch;
  const focused = document.activeElement?.dataset?.action === 'regenerate-guided-directions';
  busy.add(key);
  renderGuided(task);
  if (focused) $('guided-direction-regeneration-status')?.focus({ preventScroll: true });
  try {
    await request(`/api/tasks/${encodeURIComponent(task.id)}/directions-regenerate`, {}, true, enqueueTimeoutMs);
    if (epoch === authEpoch) await refresh();
  } catch (error) {
    if (epoch === authEpoch && view.detail?.id === task.id) showToast(error.message, true);
    if (error.timedOut && epoch === authEpoch) void refresh();
  } finally {
    if (epoch === authEpoch) {
      busy.delete(key);
      if (session.authenticated && view.detail?.id === task.id) renderGuided(view.detail);
    }
  }
}

async function refreshGuidedRecovery(task) {
  const key = `guided-refresh:${task.id}`;
  if (busy.has(key) || busy.has(`guided-retry:${task.id}`)) return;
  const epoch = authEpoch;
  busy.add(key);
  const local = guidedRecoveryState.get(task.id);
  if (local) local.error = '';
  render();
  try {
    await refresh();
    if (epoch === authEpoch && view.detail?.id === task.id && !view.online) {
      const state = guidedRecoveryState.get(task.id) || { acknowledged: false };
      guidedRecoveryState.set(task.id, state);
      state.error = '暂时无法刷新任务状态，请检查连接后再试。';
    }
  } finally {
    if (epoch === authEpoch) {
      busy.delete(key);
      if (session.authenticated) render();
    }
  }
}

async function approveGuidedDirection(event) {
  const form = event.target.closest('[data-guided-choose]');
  if (!form) return;
  event.preventDefault();
  const task = view.detail;
  if (!task?.guided || form.dataset.guidedChoose !== task.id || task.guided.stage !== 'choose') return;
  const key = `guided-direction:${task.id}`;
  if (busy.has(key) || busy.has(`conda-environments:${task.id}`) || busy.has(`conda-environment:${task.id}`)
      || regeneratingGuidedDirections(task)) return;
  const draft = guidedChoiceDraft(task);
  const fields = new FormData(form);
  draft.directionId = String(fields.get('directionId') || '');
  draft.baselinePaperId = String(fields.get('baselinePaperId') || '');
  draft.notes = String(fields.get('notes') || '');
  draft.error = '';
  busy.add(key);
  render();
  try {
    if (!draft.directionId) throw new Error('请选择一个研究点。');
    const datasets = normalizeManualDatasets(draft.manual);
    const suggestionIds = [...selectedSuggestions(draft, draft.directionId)];
    if (suggestionIds.length && !session.features.githubDatasetSuggestions) throw new Error('当前后台无法确认 GitHub 文件，请移除选择后手动添加数据，或重启最新版平台。');
    const files = githubFiles(githubLookupState(task, draft.directionId));
    if (suggestionIds.some((id) => !files.has(id))) throw new Error('部分 GitHub 文件已不在当前结果中，请移除失效选择或重新勾选。');
    const sourceCount = new Set([...datasets.map((entry) => entry.source), ...suggestionIds.map((id) => files.get(id).source)]).size;
    if (!sourceCount) throw new Error('请从建议中选择数据文件，或填写至少一个数据来源。');
    if (sourceCount > datasetSelectionLimit || suggestionIds.length > datasetSelectionLimit) throw new Error('已选数据来源合计最多 16 条。');
    const body = { directionId: draft.directionId, baselinePaperId: draft.baselinePaperId,
      notes: draft.notes.trim(), datasets, suggestionIds };
    await request(`/api/tasks/${encodeURIComponent(task.id)}/direction`, body, true, enqueueTimeoutMs);
    await refresh();
    if (view.detail?.id !== task.id || view.detail.guided?.stage !== 'choose') guidedChoiceDrafts.delete(task.id);
    showToast('研究点已确认，平台正在安排数据与模型准备');
  } catch (error) {
    draft.error = error.message;
    if (error.timedOut && session.authenticated) void refresh();
  } finally {
    busy.delete(key);
    if (session.authenticated) render();
  }
}

function metricSeries(task) {
  const names = new Map();
  const record = (name) => {
    const key = name?.toLowerCase();
    if (key && !names.has(key)) names.set(key, name);
  };
  for (const spec of task.metricSpecs || []) record(spec.name);
  for (const point of task.metrics || []) record(point.name);
  if (!names.size && task.evaluationMode !== 'open') record(task.metric);
  return [...names.values()];
}

function seriesName(task) {
  const series = metricSeries(task);
  const selected = selectedSeries.get(task.id);
  return series.includes(selected) ? selected : series[0];
}

function metricPoints(task) {
  const points = Array.isArray(task.metrics) ? task.metrics : [];
  const key = seriesName(task)?.toLowerCase();
  const series = points.filter((point) => key && point.name?.toLowerCase() === key);
  return series.map((point) => ({ ...point, value: asNumber(point.value), step: asNumber(point.step) })).filter((point) => point.value !== null);
}

function seriesSpec(task) {
  const series = seriesName(task);
  return (task.metricSpecs || []).find((entry) => entry.name === series)
    || (series === task.metric && (!task.evaluationMode || task.evaluationMode === 'metrics') ? { target: task.target, direction: task.metricDirection } : {});
}

function renderChart(task) {
  const points = metricPoints(task);
  const series = metricSeries(task);
  const metric = seriesName(task) || '实际运行指标';
  const spec = seriesSpec(task);
  const target = asNumber(spec.target);
  const targetText = target === null ? '' : `<span>目标 ${spec.direction === 'min' ? '≤' : '≥'} ${numberLabel(target)}</span>`;
  const choice = series.length > 1 ? `<select id="metric-series" class="metric-series" aria-label="选择显示的指标">${series.map((name) => `<option value="${esc(name)}"${name === metric ? ' selected' : ''}>${esc(name)}</option>`).join('')}</select>` : '';
  const inside = points.length ? `<div class="metric-meta"><span><strong>${numberLabel(points.at(-1).value)}</strong>${esc(metric)}</span>${targetText}</div><canvas id="metric-chart" class="metric-chart" role="img" aria-label="${esc(metric)}随实验更新的折线图"></canvas>` : `<div class="metric-meta"><span>${esc(metric)}</span>${targetText}</div><div class="chart-empty">${icon('chart')}等待实验报告指标</div>`;
  setSection('chart-slot', panel('实验指标', 'chart', inside, choice));
  drawChart(task, points);
}

function displayNumber(value) {
  const number = asNumber(value);
  return number === null ? '—' : numberLabel(number);
}

function renderEvaluation(task) {
  const evaluation = task.evaluation || {};
  const mode = evaluation.mode || task.evaluationMode || 'metrics';
  const result = task.guided?.experimentResult;
  const hasResult = Boolean(result);
  if (hasResult && mode !== 'literature') {
    setSection('evaluation-slot', '');
    return;
  }
  const canConfigure = !task.archivedAt && task.status === 'direction' && task.guided?.stage === 'choose';
  const configure = canConfigure ? '<div class="detail-actions"><button class="button secondary" type="button" data-action="set-guided-evaluation">设置评估标准</button></div>' : '';
  const metrics = Array.isArray(evaluation.metrics) ? evaluation.metrics : [];
  const achieved = evaluation.achieved;
  const badge = achieved === true ? '<span class="badge badge-completed">已达标</span>'
    : achieved === false ? '<span class="badge badge-decision">未达标</span>' : '<span class="badge">待判定</span>';
  const summary = evaluation.reason && !hasResult ? `<p class="submission-note">${esc(evaluation.reason)}</p>` : '';
  if (mode === 'literature') {
    const benchmarkRows = task.literatureBenchmarks || [];
    const threshold = asNumber(evaluation.threshold) ?? 80;
    const eligible = asNumber(evaluation.eligible) ?? 0;
    const wins = asNumber(evaluation.wins) ?? 0;
    const winning = eligible > 0 && asNumber(evaluation.percent) !== null
      ? ` · 胜率 ${displayNumber(evaluation.percent)}%` : '';
    const comparisonKey = (item) => JSON.stringify([item.reference, item.metric]);
    const outcomes = new Map((evaluation.comparisons || []).map((item) => [comparisonKey(item), item]));
    const incompleteRun = hasResult && (result.executionReached === false || (asNumber(result.exitCode) ?? 0) !== 0);
    const compareRows = benchmarkRows.map((item) => {
      const outcome = outcomes.get(comparisonKey(item));
      const verdict = !item.comparable ? '未纳入' : outcome?.met === true ? (incompleteRun ? '当前值胜出' : '胜出')
        : outcome?.met === false ? (incompleteRun ? '当前值未胜出' : '未胜出') : '待测量';
      return `<tr><td>${referenceLink(item.reference)}</td><td>${esc(item.metric)}</td><td>${displayNumber(item.value)}</td><td>${displayNumber(outcome?.observed)}</td><td>${verdict}</td></tr>`;
    }).join('');
    const evidence = compareRows ? `<div class="table-wrap"><table class="evidence-table"><thead><tr><th scope="col">文献</th><th scope="col">指标</th><th scope="col">文献值</th><th scope="col">本轮</th><th scope="col">判定</th></tr></thead><tbody>${compareRows}</tbody></table></div>` : '<p class="short-info">还没有文献对照记录。</p>';
    const overview = incompleteRun || (hasResult && asNumber(result.metricCount) === 0) ? '<strong>本轮对照待补齐</strong><span class="badge">待判定</span>'
      : `<strong>超过 ${wins}/${eligible} 篇可比论文${winning}</strong>${badge}`;
    const content = `<div class="eval-overview">${overview}</div><p class="submission-note">胜率须严格超过 ${numberLabel(threshold)}%。单篇论文的全部可比指标都须胜出。</p>${summary}${evidence}`;
    const edit = configure || (!task.archivedAt && !task.guided ? '<div class="detail-actions"><button class="button secondary" type="button" data-action="edit-benchmarks">编辑对照</button></div>' : '');
    setSection('evaluation-slot', panel(evaluationLabels[mode], 'plan', content, edit));
    return;
  }
  if (mode === 'open') {
    const rows = metrics.map((item) => `<tr><td>${esc(item.name)}</td><td>${displayNumber(item.value)}</td></tr>`).join('');
    const evidence = rows ? `<div class="table-wrap"><table class="evidence-table"><thead><tr><th scope="col">已记录指标</th><th scope="col">本轮末次值</th></tr></thead><tbody>${rows}</tbody></table></div>` : '<p class="short-info">等待报告实验指标。</p>';
    setSection('evaluation-slot', panel(evaluationLabels[mode], 'plan', `${summary || '<p class="submission-note">根据实际报告的指标和实验观察决定何时收敛。</p>'}${evidence}`, configure));
    return;
  }
  if (!task.evaluation && !task.evaluationMode && !task.metricSpecs?.length) {
    setSection('evaluation-slot', '');
    return;
  }
  const fallback = task.metricSpecs || [];
  const metricRecords = metrics.length ? metrics : fallback;
  const rows = metricRecords.map((item) => {
    const target = asNumber(item.target);
    const expectation = target === null ? '观察值' : (item.direction === 'min' ? '≤ ' : '≥ ') + numberLabel(target);
    const verdict = item.met === true ? '达标' : item.met === false ? '未达标' : '—';
    return `<tr><td>${esc(item.name)}</td><td>${esc(expectation)}</td><td>${displayNumber(item.value)}</td><td>${verdict}</td></tr>`;
  }).join('');
  const content = `<div class="eval-overview"><strong>指标目标与结果</strong>${badge}</div>${summary}${rows ? `<div class="table-wrap"><table class="evidence-table"><thead><tr><th scope="col">指标</th><th scope="col">目标</th><th scope="col">结果</th><th scope="col">判定</th></tr></thead><tbody>${rows}</tbody></table></div>` : '<p class="short-info">等待报告实验指标。</p>'}`;
  setSection('evaluation-slot', panel(evaluationLabels.metrics, 'plan', content, configure));
}

function outboundLink(value, label) {
  try {
    const address = new URL(value);
    if (['https:', 'http:'].includes(address.protocol)) {
      return `<a href="${esc(address.href)}" target="_blank" rel="noopener noreferrer">${esc(label || address.href)}</a>`;
    }
  } catch {
    // Journal data can be incomplete while lookup is pending.
  }
  return '';
}

function researcherId(record) {
  return record?.researcherId || record?.id || '';
}

function taskAuthorship(task) {
  const authors = Array.isArray(task.authors) ? task.authors.filter((entry) => researcherId(entry)) : [];
  const lines = authors.map((author) => {
    const organization = author.organization ? ` <small>${esc(author.organization)}</small>` : '';
    const corresponding = researcherId(author) === task.correspondingResearcherId ? ' <span class="badge badge-completed">通讯作者</span>' : '';
    return `<li><strong>${esc(author.name)}</strong>${organization}${corresponding}</li>`;
  }).join('');
  const manual = task.profile?.authors ? `<p class="short-info task-author-empty">${esc(task.profile.authors)}</p>` : '<p class="short-info task-author-empty">尚未设置稿件作者。</p>';
  const edit = task.archivedAt ? '' : `<div class="detail-actions task-author-actions"><button type="button" class="button secondary" data-action="choose-authors">${icon('users')}从研究者库选择作者</button></div>`;
  return `<section class="task-authorship" aria-label="稿件署名"><h4>稿件署名</h4>${lines ? `<ol class="task-author-list">${lines}</ol>` : manual}${edit}</section>`;
}

function renderJournal(task) {
  const journal = task.journal || {};
  const status = journal.status || 'unlooked';
  const search = journal.name ? '更新指南' : '指定期刊';
  const edit = task.archivedAt ? '' : `<div class="detail-actions"><button class="button secondary" type="button" data-action="edit-journal">${search}</button></div>`;
  if (!journal.name) {
    const help = task.archivedAt ? '尚未指定期刊。' : '指定期刊后，可以查找官方投稿指南及模板。';
    setSection('journal-slot', panel('目标期刊', 'files', `<p class="short-info">${help}</p>${taskAuthorship(task)}`, edit));
    return;
  }
  const tone = status === 'verified' ? ' badge-completed' : status === 'needs_review' || status === 'error' ? ' badge-decision' : '';
  const state = `<p class="submission-state"><span class="badge${tone}">${esc(journalLabels[status] || status)}</span></p>`;
  const title = `<p class="journal-title">${esc(journal.name)}${journal.articleType ? ` · ${esc(journal.articleType)}` : ''}</p>`;
  const primary = outboundLink(journal.sourceUrl || journal.officialUrl, journal.title || (status === 'verified' ? '官方投稿指南' : '待核对的投稿指南'));
  const templates = (journal.templateUrls || []).map((url, index) => outboundLink(url, `模板 ${index + 1}`)).filter(Boolean);
  const links = [primary, ...templates].filter(Boolean);
  const requirements = Array.isArray(journal.requirements) ? journal.requirements.filter(Boolean) : [];
  const extraction = status === 'verified' ? '查看从官方指南提取的要求' : '查看待核对的要求';
  const body = `${state}${title}${journal.message ? `<p class="submission-note">${esc(journal.message)}</p>` : ''}${links.length ? `<ul class="submission-list">${links.map((link) => `<li>${link}</li>`).join('')}</ul>` : ''}${requirements.length ? `<details class="submission-details"><summary>${extraction}</summary><ul class="submission-list">${requirements.map((requirement) => `<li>${esc(requirement)}</li>`).join('')}</ul></details>` : ''}`;
  setSection('journal-slot', panel('目标期刊', 'files', body + taskAuthorship(task), edit));
}

function packageResult(task) {
  return task.package || task.submissionPackage || null;
}

function packageDownloadLink(task, submission, style) {
  const label = submission.ready ? '下载投稿包' : '下载当前材料';
  return `<a class="button ${style}" href="/api/tasks/${encodeURIComponent(task.id)}/package" download="${esc(submission.filename || '投稿包.zip')}">${icon('download')}${label}</a>`;
}

function packageEntry(entry) {
  return typeof entry === 'string' ? entry : entry?.message || entry?.path || entry?.name || entry?.title || '';
}

function renderPackage(task) {
  if (task.status !== 'completed') {
    setSection('package-slot', '');
    return;
  }
  const submission = packageResult(task);
  const profile = task.archivedAt ? '' : '<button type="button" class="button secondary" data-action="edit-profile">编辑稿件信息</button>';
  if (!submission) {
    const hint = task.archivedAt ? '尚未构建投稿包。' : '尚未构建。构建时会检查投稿指南、作者声明、实验表格和图形证据。';
    setSection('package-slot', panel('投稿包', 'files', `<p class="submission-note">${hint}</p>${profile ? `<div class="detail-actions submission-actions">${profile}</div>` : ''}`));
    return;
  }
  const issues = Array.isArray(submission.issues) ? submission.issues.map(packageEntry).filter(Boolean) : [];
  const files = Array.isArray(submission.files) ? submission.files.map(packageEntry).filter(Boolean) : [];
  const state = submission.ready ? '<span class="badge badge-completed">可下载</span>' : '<span class="badge badge-decision">材料待补充</span>';
  const issueList = issues.length ? `<div class="submission-info"><ul class="submission-list">${issues.map((issue) => `<li>${esc(issue)}</li>`).join('')}</ul></div>` : '';
  const fileList = files.length ? `<details class="submission-details"><summary>查看已生成的文件（${files.length}）</summary><ul class="submission-list">${files.map((file) => `<li>${esc(file)}</li>`).join('')}</ul></details>` : '';
  const partial = !submission.ready && submission.filename && files.length ? packageDownloadLink(task, submission, 'secondary') : '';
  const rebuild = task.archivedAt ? '' : `<button type="button" class="button secondary" data-action="package" ${busy.has('package') ? 'disabled' : ''}>重新检查并构建</button>`;
  const actions = partial + profile + rebuild;
  setSection('package-slot', panel('投稿包', 'files', `<p class="submission-state">${state}</p>${issueList}${fileList}${actions ? `<div class="detail-actions submission-actions">${actions}</div>` : ''}`));
}

function drawChart(task, supplied) {
  const canvas = $('metric-chart');
  if (!canvas) return;
  const points = supplied || metricPoints(task);
  if (!points.length) return;
  const { width, height } = canvas.getBoundingClientRect();
  if (!width || !height) return;
  const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.round(width * pixelRatio);
  canvas.height = Math.round(height * pixelRatio);
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.scale(pixelRatio, pixelRatio);
  const chartTheme = getComputedStyle(canvas);
  const chartColor = (name) => chartTheme.getPropertyValue('--chart-' + name).trim();
  const target = asNumber(seriesSpec(task).target);
  const lower = Math.min(...points.map((point) => point.value), target ?? Infinity);
  const upper = Math.max(...points.map((point) => point.value), target ?? -Infinity);
  const margin = Math.max((upper - lower) * 0.12, Math.abs(upper) * 0.005, 0.001);
  const yMin = lower - margin;
  const yMax = upper + margin;
  const left = 49;
  const right = width - 12;
  const top = 8;
  const bottom = height - 25;
  const x = (position) => points.length === 1 ? (left + right) / 2 : left + position / (points.length - 1) * (right - left);
  const y = (value) => top + (yMax - value) / (yMax - yMin) * (bottom - top);
  ctx.font = '10px ui-monospace, monospace';
  ctx.textBaseline = 'middle';
  for (let i = 0; i <= 3; i++) {
    const value = yMin + i / 3 * (yMax - yMin);
    const row = y(value);
    ctx.strokeStyle = chartColor('grid');
    ctx.beginPath(); ctx.moveTo(left, row); ctx.lineTo(right, row); ctx.stroke();
    ctx.fillStyle = chartColor('label');
    ctx.textAlign = 'right'; ctx.fillText(numberLabel(value), left - 7, row, left - 8);
  }
  if (target !== null) {
    ctx.strokeStyle = chartColor('goal'); ctx.setLineDash([4, 5]);
    ctx.beginPath(); ctx.moveTo(left, y(target)); ctx.lineTo(right, y(target)); ctx.stroke(); ctx.setLineDash([]);
  }
  const gradient = ctx.createLinearGradient(0, top, 0, bottom);
  gradient.addColorStop(0, chartColor('area-top')); gradient.addColorStop(1, chartColor('area-bottom'));
  if (points.length > 1) {
    ctx.beginPath();
    points.forEach((point, i) => i ? ctx.lineTo(x(i), y(point.value)) : ctx.moveTo(x(i), y(point.value)));
    ctx.lineTo(x(points.length - 1), bottom); ctx.lineTo(x(0), bottom); ctx.closePath();
    ctx.fillStyle = gradient; ctx.fill();
    ctx.beginPath();
    points.forEach((point, i) => i ? ctx.lineTo(x(i), y(point.value)) : ctx.moveTo(x(i), y(point.value)));
    ctx.strokeStyle = chartColor('line'); ctx.lineWidth = 2; ctx.lineJoin = 'round'; ctx.stroke();
  }
  const finalIndex = points.length - 1;
  ctx.beginPath(); ctx.arc(x(finalIndex), y(points[finalIndex].value), 4, 0, Math.PI * 2); ctx.fillStyle = chartColor('point'); ctx.fill();
  ctx.fillStyle = chartColor('label'); ctx.textBaseline = 'top';
  ctx.textAlign = 'left'; ctx.fillText(`记录 ${points[0].step ?? 1}`, left, bottom + 9);
  if (points.length > 1) { ctx.textAlign = 'right'; ctx.fillText(`记录 ${points[finalIndex].step ?? points.length}`, right, bottom + 9); }
}

function renderLogs(task) {
  const log = $('log-output');
  const scrollBefore = log?.scrollTop || 0;
  const paused = scrollPaused.has(task.id);
  const lines = Array.isArray(task.logs) ? task.logs.slice(-150) : [];
  const items = lines.map((line) => `<div class="log-line ${esc(line.level || '')}"><time class="log-time">${esc(timeLabel(line.time))}</time><span class="log-message">${esc(line.message)}</span></div>`).join('');
  const changed = setSection('log-slot', `<section class="panel log-panel"><header class="panel-head"><div>${icon('terminal')}<h3>研究日志</h3></div><div class="log-actions"><button type="button" class="button" data-action="audit-log">${icon('files')}查看完整日志</button><button type="button" class="button" aria-pressed="${paused}" data-action="scroll">${icon(paused ? 'play' : 'pause')}${paused ? '恢复滚动' : '暂停滚动'}</button></div></header><div class="log-output" id="log-output" role="region" aria-label="近期研究日志记录" tabindex="0">${items || '<p class="log-empty">等待研究输出。</p>'}</div></section>`);
  if (changed) {
    const current = $('log-output');
    current.scrollTop = paused ? scrollBefore : current.scrollHeight;
  }
}

function clearAuditLog() {
  auditLogState = null;
  const download = $('log-audit-download');
  download.hidden = true;
  download.removeAttribute('href');
  $('log-audit-task').textContent = '';
  $('log-audit-status').textContent = '';
  $('log-audit-error').textContent = '';
  $('log-audit-error').hidden = true;
  $('log-audit-older').hidden = true;
  $('log-audit-retry').hidden = true;
  setSection('log-audit-list', '');
}

function auditLogRow(line) {
  const level = ['warn', 'warning'].includes(line.level) ? 'warn'
    : line.level === 'error' ? 'error' : 'info';
  const source = auditSourceLabel(line.source);
  const levelLabel = level === 'warn' ? '提醒' : level === 'error' ? '错误' : '';
  const timestamp = new Date(line.time || '');
  const validTime = !Number.isNaN(timestamp.getTime());
  const time = validTime ? auditTimeFormat.format(timestamp) : (line.time || '');
  const datetime = validTime ? ` datetime="${timestamp.toISOString()}"` : '';
  return `<li class="audit-log-line" data-level="${level}"><time${datetime}>${esc(time)}</time><span class="audit-log-source">${esc(source)}${levelLabel ? ' · ' + levelLabel : ''}</span><span class="log-message">${esc(line.message)}</span></li>`;
}

function auditSourceLabel(source) {
  const labels = { researcher: '研究者', ai: '大模型', system: '系统', runner: '实验运行', recorded: '历史记录' };
  return labels[source] || '研究日志';
}

function renderAuditLog(state) {
  if (state !== auditLogState) return;
  $('log-audit-task').textContent = state.title;
  $('log-audit-status').textContent = state.loading ? (state.loaded ? '正在加载更早日志…' : '正在加载研究日志…')
    : state.loaded ? (state.logs.length ? `已加载 ${state.logs.length} 条 · 按时间从早到晚` : '暂无研究日志。') : '';
  const error = $('log-audit-error');
  error.textContent = state.error;
  error.hidden = !state.error;
  const older = $('log-audit-older');
  older.hidden = !state.nextBefore;
  older.disabled = state.loading;
  $('log-audit-retry').hidden = state.loaded || !state.error;
  const download = $('log-audit-download');
  download.hidden = !state.loaded;
  if (state.loaded) download.href = `/api/tasks/${encodeURIComponent(state.taskId)}/logs?download=1`;
  setSection('log-audit-list', state.logs.map(auditLogRow).join(''));
}

async function loadAuditLog(state, older = false) {
  if (state !== auditLogState || state.loading || (older && !state.nextBefore)) return;
  const before = older ? state.nextBefore : '';
  const path = `/api/tasks/${encodeURIComponent(state.taskId)}/logs?limit=100` + (before ? `&before=${encodeURIComponent(before)}` : '');
  const list = $('log-audit-scroll');
  const oldTop = list.scrollTop;
  const oldHeight = list.scrollHeight;
  state.loading = true;
  state.error = '';
  renderAuditLog(state);
  let received = false;
  try {
    const result = await request(path);
    if (state !== auditLogState) return;
    if (!Array.isArray(result.logs)) throw new Error('未收到有效的日志记录。');
    state.logs = older ? [...result.logs, ...state.logs] : result.logs;
    state.nextBefore = typeof result.nextBefore === 'string' && result.nextBefore !== before ? result.nextBefore : null;
    state.loaded = true;
    received = true;
  } catch (error) {
    if (state === auditLogState) state.error = error.status === 404
      ? '当前后台尚未提供完整日志。请重启自动化科研平台后再试。' : error.message;
  } finally {
    if (state === auditLogState) {
      state.loading = false;
      renderAuditLog(state);
      if (received) list.scrollTop = older ? oldTop + list.scrollHeight - oldHeight : list.scrollHeight;
    }
  }
}

function openAuditLog(task) {
  clearAuditLog();
  const state = { taskId: task.id, title: task.title, logs: [], nextBefore: null, loaded: false, loading: false, error: '' };
  auditLogState = state;
  $('log-audit-dialog').showModal();
  void loadAuditLog(state);
}

function renderPlan(task) {
  const plan = Array.isArray(task.plan) ? task.plan : [];
  const content = plan.length ? `<ol class="plan-list">${plan.map((step) => `<li class="plan-item"><h4>${esc(step.title)}</h4>${step.hypothesis ? `<p><b>假设</b>　${esc(step.hypothesis)}</p>` : ''}${step.experiment ? `<p><b>实验</b>　${esc(step.experiment)}</p>` : ''}</li>`).join('')}</ol>` : '<p class="short-info">等待研究方向和验证计划。</p>';
  setSection('plan-slot', panel('方向与实验计划', 'plan', content));
}

function referenceLink(reference) {
  const name = typeof reference === 'string' ? reference : reference?.title || reference?.url || '';
  const candidate = typeof reference === 'string' ? reference.trim() : reference?.url || '';
  const address = /^10\.\d{4,9}\/\S+$/i.test(candidate) ? `https://doi.org/${candidate}` : candidate;
  try {
    const url = new URL(address);
    if (['https:', 'http:'].includes(url.protocol)) return `<a href="${esc(url.href)}" target="_blank" rel="noopener noreferrer">${esc(name)}</a>`;
  } catch {
    // A citation can be a title or plain text supplied by the researcher.
  }
  return esc(name);
}

function renderReferences(task) {
  const refs = Array.isArray(task.references) ? task.references : String(task.references || '').split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const list = refs.length ? `<ul class="reference-list">${refs.map((reference) => `<li>${referenceLink(reference)}</li>`).join('')}</ul>` : '<p class="short-info">尚未提供参考资料。</p>';
  const context = task.context ? `<details class="context-note"><summary>查看摘要或研究笔记</summary><p class="short-info">${esc(task.context)}</p></details>` : '';
  const command = task.command ? `<details class="context-note"><summary>查看实验命令</summary><code class="short-info">${esc(task.command)}</code></details>` : '';
  const fields = { baseline: '基线', dataset: '数据集', protocol: '协议', hypotheses: '假设', constraints: '约束' };
  const profile = task.profile || {};
  const facts = Object.entries(fields).filter(([key]) => profile[key]).map(([key, label]) => `<div><dt>${label}</dt><dd>${esc(profile[key])}</dd></div>`).join('');
  const edit = task.archivedAt ? '' : '<div class="detail-actions"><button type="button" class="button secondary" data-action="edit-profile">编辑研究信息</button></div>';
  setSection('reference-slot', panel('研究依据', 'files', `${facts ? `<details class="submission-details"><summary>查看研究设计</summary><dl class="reference-facts">${facts}</dl></details>` : ''}${list}${context}${command}`, edit));
}

function syncMode() {
  const form = $('task-form');
  const manual = form.elements.workflow.value === 'manual';
  const mode = form.elements.mode.value;
  $('command-field').hidden = !manual || mode === 'demo';
  form.elements.command.required = manual && mode !== 'demo';
  $('form-help').hidden = !manual;
  $('form-help').textContent = mode === 'demo' ? '演示数据用于体验工作流和人工决策。' : '实验按你提供的命令执行。可在运行设置中设置代码目录和连接。';
  syncNewTaskGpu();
}

function syncResearchWorkflow() {
  const form = $('task-form');
  const workflow = form.elements.workflow.value;
  const guided = workflow === 'guided';
  const reproduction = workflow === 'reproduction';
  const manual = workflow === 'manual';
  const previous = form.dataset.workflow;
  if (previous !== workflow) {
    if (previous) form.dataset[previous + 'Evaluation'] = form.elements.evaluationMode.value;
    form.elements.evaluationMode.value = form.dataset[workflow + 'Evaluation'] || (manual ? 'metrics' : 'open');
    form.dataset.workflow = workflow;
    $('research-background').open = manual;
  }
  $('task-dialog-title').textContent = reproduction ? '独立论文复现' : '新建研究';
  $('task-dialog-intro').textContent = reproduction ? '指定一个论文结果，查证实验条件并运行评估。'
    : manual ? '填写研究目标和运行方式。' : '从已有论文查找相关研究并形成候选研究点。';
  $('research-workflow-field').hidden = reproduction;
  $('research-background-label').textContent = manual ? '研究内容与背景' : '补充研究背景（可选）';
  $('guided-paper-fields').hidden = manual;
  $('guided-papers-title').textContent = reproduction ? '论文与补充材料' : '起始论文';
  $('guided-papers-help').textContent = reproduction ? '请将目标论文放在第一条，再添加补充材料。查证时会使用本任务选择的 AI 服务。'
    : '工作台以您提供的论文为起点检索相关研究。已读取的文献内容会发给所选 AI 服务，用于综合分析。';
  $('guided-ideas-field').hidden = !guided;
  $('guided-execution-fields').hidden = !guided;
  $('guided-ssh-field').hidden = !guided;
  $('manual-reference-fields').hidden = !manual;
  $('manual-run-field').hidden = !manual;
  $('guided-evaluation-intake-note').hidden = !guided;
  $('manual-evaluation-fields').hidden = !manual;
  form.elements.title.required = manual;
  form.elements.goal.required = manual;
  form.elements.title.placeholder = manual ? '例如 低信噪比下的小目标识别' : '可选，留空使用默认名称';
  form.elements.goal.placeholder = manual ? '描述当前问题、预期成果，以及最想验证的研究问题' : '可选，填写关注的问题或预期成果';
  $('workflow-description').textContent = {
    guided: '先分析您提交的论文并检索相关论文，再综合提出候选研究点。',
    manual: '填写研究目标和实验命令，或使用演示数据体验工作流。',
  }[workflow] || '';
  $('reproduction-source-fields').hidden = !reproduction;
  $('reproduction-evaluation-fields').hidden = !reproduction;
  $('reproduction-local-field').hidden = !reproduction;
  for (const name of ['reproductionTarget', 'reproductionMetric', 'reproductionTolerance', 'reproductionMinEffect']) {
    form.elements[name].required = reproduction;
  }
  syncReproductionIntake();
  $('task-submit-label').textContent = taskSubmitLabel(workflow);
  syncMode();
  syncEvaluationMode();
}

function syncReproductionIntake() {
  const { workflow, reproductionMode, reproductionRepository, reproductionRevision } = $('task-form').elements;
  const github = reproductionMode.value === 'github';
  $('reproduction-github-fields').hidden = !github;
  const required = workflow.value === 'reproduction' && github;
  reproductionRepository.required = required;
  reproductionRevision.required = required;
}

function taskSubmitLabel(workflow) {
  return { guided: '检索与分析文献', reproduction: '创建复现任务', manual: '提交研究' }[workflow];
}

function addGuidedInputRow(kind, focus = false) {
  const papers = kind === 'paper';
  const row = document.createElement('div');
  row.className = 'guided-input-row';
  const removal = `<button type="button" class="button secondary guided-remove" data-action="remove-guided-row" aria-label="${papers ? '删除这条文献' : '删除这个数据来源'}">删除</button>`;
  const header = `<div class="guided-row-top"><strong>${papers ? '文献条目' : '数据来源'}</strong>${removal}</div>`;
  row.innerHTML = papers
    ? `${header}<div class="form-grid"><label>文献标题<input data-paper="title" maxlength="180"></label><label>DOI 或文献 URL<input data-paper="url" maxlength="1500" placeholder="10.… 或 https://…"></label></div><label>重要摘录<textarea data-paper="excerpt" rows="3" maxlength="32000" placeholder="摘要、实验条件或需要重点比较的段落"></textarea></label>`
    : `${header}<div class="form-grid"><label>数据名称<input data-dataset="name" maxlength="160"></label><label>下载地址或远程路径<input data-dataset="source" maxlength="1500" placeholder="https://… 或 /data/…"></label></div>`;
  $(papers ? 'guided-paper-rows' : 'guided-dataset-rows').append(row);
  if (focus) row.querySelector('input')?.focus();
}

function validateDataset(name, source) {
  if (!name || !source) throw new Error('每个数据来源都需要名称和地址。');
  const linuxPath = /^\/(?!\/)[^\u0000-\u001f]+$/.test(source);
  let https = false;
  try {
    const url = new URL(source);
    https = url.protocol === 'https:' && Boolean(url.hostname) && !url.username && !url.password;
  } catch {
    // A Linux path also supplies a dataset.
  }
  if (!https && !linuxPath) throw new Error(`数据「${name}」须使用 HTTPS 下载地址或 Linux 绝对路径。`);
  return { name, source };
}

function readGuidedDatasets() {
  const records = [];
  for (const row of $('guided-dataset-rows').querySelectorAll('.guided-input-row')) {
    const name = row.querySelector('[data-dataset="name"]').value.trim();
    const source = row.querySelector('[data-dataset="source"]').value.trim();
    if (name || source) records.push(validateDataset(name, source));
  }
  return records;
}

function supplementalPapers() {
  const records = [];
  for (const row of $('guided-paper-rows').querySelectorAll('.guided-input-row')) {
    const text = (name) => row.querySelector(`[data-paper="${name}"]`).value.trim();
    const title = text('title');
    const url = text('url');
    const excerpt = text('excerpt');
    if (title || url || excerpt) records.push({ title, url, excerpt });
  }
  return records;
}

function validatePaperIntake(files, supplementalCount = 0) {
  let total = 0;
  for (const file of files) {
    if (!/\.(pdf|txt|md)$/i.test(file.name) || !file.size || file.size > paperFileLimit) {
      throw new Error(`附件「${file.name}」须为非空的 PDF、TXT 或 MD 文件，且大小不超过 8 MiB。`);
    }
    total += file.size;
  }
  if (total > 2 * paperFileLimit) throw new Error('所有文献附件合计须在 16 MiB 以内。');
  if (files.length + supplementalCount > paperSourceLimit) throw new Error('附件和补充资料合计最多六条文献。');
  return total;
}

function readPaperAttachments() {
  const extra = supplementalPapers();
  validatePaperIntake(guidedFiles, extra.length);
  const records = guidedFiles.map((file) => ({ title: '', url: '', excerpt: '', file })).concat(extra);
  if (!records.length) throw new Error('请至少提供一条参考文献。');
  return records;
}

function fileSizeLabel(bytes) {
  const units = ['B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB'];
  let unit = 0;
  while (bytes >= 1024 && unit < units.length - 1) {
    bytes /= 1024;
    unit += 1;
  }
  return `${unit ? bytes.toFixed(1) : bytes} ${units[unit]}`;
}

function renderPaperIntake() {
  const count = guidedFiles.length + supplementalPapers().length;
  const total = guidedFiles.reduce((sum, file) => sum + file.size, 0);
  $('guided-file-summary').textContent = count ? `已添加 ${count}/${paperSourceLimit} 条文献 · 附件 ${fileSizeLabel(total)} / 16 MiB` : '';
  setSection('guided-file-list', guidedFiles.map((file, index) => `<li class="paper-intake-row"><span class="paper-intake-name">${esc(file.name)}</span><span class="field-help">${fileSizeLabel(file.size)}</span><button type="button" class="button secondary guided-remove" data-action="remove-guided-file" data-id="${index}" aria-label="移除 ${esc(file.name)}">移除</button></li>`).join(''));
}

function intakeError(message = '') {
  const error = $('guided-file-error');
  error.textContent = message;
  error.hidden = !message;
}

function addPaperFiles(files) {
  if (busy.has('create-task') || !files.length) return;
  const key = (file) => JSON.stringify([file.name, file.size, file.lastModified]);
  const unique = new Map(guidedFiles.map((file) => [key(file), file]));
  for (const file of files) unique.set(key(file), file);
  const next = [...unique.values()];
  try {
    validatePaperIntake(next, supplementalPapers().length);
    guidedFiles = next;
    intakeError();
    renderPaperIntake();
  } catch (error) {
    intakeError(error.message);
  }
}

function resetPaperIntake() {
  guidedFiles = [];
  paperDragDepth = 0;
  $('guided-dropzone').classList.remove('dragging');
  $('guided-file-picker').value = '';
  $('guided-paper-supplement').open = false;
  $('guided-paper-rows').replaceChildren();
  addGuidedInputRow('paper');
  intakeError();
  renderPaperIntake();
}

function attachmentBase64(file) {
  if (!file) return Promise.resolve('');
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',')[1] || '');
    reader.onerror = reader.onabort = () => reject(new Error(`无法读取附件「${file.name}」。`));
    reader.readAsDataURL(file);
  });
}

async function requireLiteratureIntake() {
  const status = await request('/api/auth/status', undefined, true, enqueueTimeoutMs);
  if (!status.authenticated) {
    applySession(status);
    throw new Error('请登录后继续。');
  }
  if (status.features?.literatureIntake !== true) throw new Error('当前后台尚未加载新版文献分析和评估设置，请重启自动化科研平台后再试。');
}

async function encodePaperAttachments(epoch) {
  let attachments;
  try { attachments = readPaperAttachments(); }
  catch (error) { throw researchTabError(error, 'research-question'); }
  await requireLiteratureIntake();
  const papers = await Promise.all(attachments.map(async ({ title, url, excerpt, file }) => ({
    title, url, excerpt, filename: file?.name || '', contentBase64: await attachmentBase64(file),
  })));
  if (epoch !== authEpoch || !session.authenticated) throw new Error('平台会话已更新，请重新提交研究。');
  return papers;
}

async function guidedCreateFields(data, epoch) {
  let datasets;
  try { datasets = readGuidedDatasets(); }
  catch (error) { throw researchTabError(error, 'research-execution'); }
  const papers = await encodePaperAttachments(epoch);
  return { guided: true, papers, datasets, ideas: data.ideas.trim(), environmentNotes: data.environmentNotes.trim() };
}

function setTaskFormPending(pending) {
  const form = $('task-form');
  form.setAttribute('aria-busy', String(pending));
  $('task-submit-label').textContent = pending ? '正在提交…' : taskSubmitLabel(form.elements.workflow.value);
  researchFormBody.inert = pending;
  for (const item of researchNavItems) item.button.disabled = pending;
  for (const button of $('task-dialog').querySelectorAll('[data-action="close"]')) button.disabled = pending;
}

function syncEvaluationMode() {
  const mode = $('task-form').elements.evaluationMode.value;
  $('metric-editor').hidden = mode !== 'metrics';
  $('literature-editor').hidden = mode !== 'literature';
  $('open-mode-help').hidden = mode !== 'open';
}

function syncGuidedEvaluationMode(form) {
  for (const panel of form.querySelectorAll('[data-evaluation-mode]')) panel.hidden = panel.dataset.evaluationMode !== form.elements.evaluationMode.value;
}

function readEvaluationFields(evaluationMode, metricsId, literatureId) {
  const metricSpecs = evaluationMode === 'metrics' ? readEditorRows($(metricsId), false) : [];
  if (evaluationMode === 'metrics' && !metricSpecs.length) throw new Error('请添加至少一个实验指标，或改用开放式探索。');
  const literatureBenchmarks = evaluationMode === 'literature' ? readEditorRows($(literatureId), true) : [];
  return { evaluationMode, metricSpecs, literatureBenchmarks };
}

function openGuidedEvaluation(task) {
  if (task.status !== 'direction' || task.guided?.stage !== 'choose' || regeneratingGuidedDirections(task)) return;
  const form = $('guided-evaluation-form');
  const metrics = $('guided-metric-editor');
  const literature = $('guided-literature-editor');
  form.reset();
  form.dataset.taskId = task.id;
  form.elements.evaluationMode.value = task.evaluation?.mode || task.evaluationMode || 'open';
  metrics.querySelector('[data-rows]').replaceChildren();
  literature.querySelector('[data-rows]').replaceChildren();
  const specs = task.metricSpecs?.length ? task.metricSpecs : [{ name: 'mAP' }];
  for (const spec of specs) addEditorRow(metrics, spec);
  const comparisons = task.literatureBenchmarks?.length ? task.literatureBenchmarks : [{}];
  for (const comparison of comparisons) addEditorRow(literature, comparison);
  syncGuidedEvaluationMode(form);
  $('guided-evaluation-error').hidden = true;
  $('guided-evaluation-dialog').showModal();
}

function addEditorRow(editor, value = {}, focus = false) {
  const literature = editor.dataset.editor === 'literature';
  const row = document.createElement('div');
  row.className = `editor-row ${literature ? 'benchmark-row' : 'metric-row'}`;
  const direction = `<label>优化方向<select data-field="direction"><option value="max"${value.direction === 'min' ? '' : ' selected'}>越大越好</option><option value="min"${value.direction === 'min' ? ' selected' : ''}>越小越好</option></select></label>`;
  const removal = `<button class="button secondary row-remove" type="button" data-action="remove-editor-row" aria-label="${literature ? '删除文献对照' : '删除指标'}">删除</button>`;
  if (literature) {
    row.innerHTML = `<label class="benchmark-reference">参考论文<input data-field="reference" maxlength="500" value="${esc(value.reference)}" placeholder="论文标题、DOI 或网址"></label><label>指标<input data-field="metric" maxlength="100" value="${esc(value.metric)}" placeholder="例如 mAP"></label>${direction}<label>文献值<input data-field="value" type="number" step="any" value="${esc(value.value)}"></label>${removal}<label class="benchmark-protocol">评估协议<input data-field="protocol" maxlength="2000" value="${esc(value.protocol)}" placeholder="确认可比时必填。数据切分、指标定义和推理设置"></label><label class="check-label benchmark-confirm"><input data-field="comparable" type="checkbox"${value.comparable ? ' checked' : ''}>已确认与本研究的评估协议可比</label>`;
  } else {
    row.innerHTML = `<label>指标名称<input data-field="name" maxlength="100" value="${esc(value.name)}" placeholder="例如 mAP"></label>${direction}<label>目标值（可选）<input data-field="target" type="number" step="any" value="${esc(value.target)}" placeholder="例如 0.85"></label>${removal}`;
  }
  editor.querySelector('[data-rows]').append(row);
  if (focus) row.querySelector('input')?.focus();
}

function resetTaskRows() {
  const metricEditor = $('metric-editor');
  metricEditor.querySelector('[data-rows]').replaceChildren();
  $('literature-editor').querySelector('[data-rows]').replaceChildren();
  addEditorRow(metricEditor, { name: 'mAP' });
  $('guided-dataset-rows').replaceChildren();
  resetPaperIntake();
  const form = $('task-form');
  for (const key of ['workflow', 'guidedEvaluation', 'reproductionEvaluation', 'manualEvaluation']) delete form.dataset[key];
  syncResearchWorkflow();
}

function openTaskIntake(independent = false) {
  const form = $('task-form');
  const workflows = form.elements.workflow;
  const toolOption = workflows.querySelector('option[value="reproduction"]');
  $('task-form-error').hidden = true;
  if (Boolean(toolOption) !== independent) {
    form.reset();
    if (independent) workflows.add(new Option('独立论文复现', 'reproduction'));
    else toolOption.remove();
    workflows.value = independent ? 'reproduction' : 'guided';
    resetTaskRows();
  } else {
    workflows.value = independent ? 'reproduction' : 'guided';
    resetPaperIntake();
    syncResearchWorkflow();
  }
  syncNewTaskAiService(true);
  selectResearchTab('research-question');
  $('task-dialog').showModal();
}

function readEditorRows(editor, literature) {
  const rows = [];
  for (const row of editor.querySelectorAll('.editor-row')) {
    const field = (name) => row.querySelector(`[data-field="${name}"]`);
    const text = (name) => field(name).value.trim();
    const direction = text('direction');
    if (literature) {
      const reference = text('reference');
      const metric = text('metric');
      const value = asNumber(text('value'));
      const protocol = text('protocol');
      const comparable = field('comparable').checked;
      if (!reference && !metric && value === null && !protocol && !comparable) continue;
      if (!reference || !metric || value === null) {
        field(!reference ? 'reference' : !metric ? 'metric' : 'value').focus();
        throw new Error('每条文献对照需填写论文、指标和文献值。');
      }
      if (comparable && !protocol) {
        field('protocol').focus();
        throw new Error('确认文献可比时需填写评估协议依据。');
      }
      rows.push({ reference, metric, direction, value, protocol, comparable });
    } else {
      const name = text('name');
      const target = asNumber(text('target'));
      if (!name && target === null) continue;
      if (!name) {
        field('name').focus();
        throw new Error('请为设置目标值的指标填写名称。');
      }
      if (rows.some((entry) => entry.name.toLowerCase() === name.toLowerCase())) {
        field('name').focus();
        throw new Error(`指标名称重复：${name}`);
      }
      rows.push({ name, direction, target });
    }
  }
  return rows;
}

function readProfile(data) {
  return Object.fromEntries(profileFields.map((key) => [key, String(data[key] || '').trim()]));
}

function openBenchmarks(task) {
  const form = $('benchmarks-form');
  form.dataset.taskId = task.id;
  const editor = form.querySelector('[data-editor]');
  editor.querySelector('[data-rows]').replaceChildren();
  for (const row of task.literatureBenchmarks || []) addEditorRow(editor, row);
  if (!editor.querySelector('.editor-row')) addEditorRow(editor);
  $('benchmarks-form-error').hidden = true;
  $('benchmarks-dialog').showModal();
}

function openJournal(task) {
  const form = $('journal-form');
  form.reset();
  form.dataset.taskId = task.id;
  for (const key of ['name', 'officialUrl', 'articleType']) form.elements[key].value = task.journal?.[key] || '';
  $('journal-form-error').hidden = true;
  $('journal-dialog').showModal();
}

async function loadResearchers() {
  const result = await request('/api/researchers');
  const people = Array.isArray(result.researchers) ? result.researchers : [];
  return people.filter((record) => researcherId(record));
}

function researcherCopy(record, contact = false, archived = false) {
  const detail = [record.title, record.organization].filter(Boolean).join(' · ');
  const orcid = /^(?:https:\/\/orcid\.org\/)?(\d{4}-\d{4}-\d{4}-\d{3}[0-9X])$/i.exec(record.orcid || '');
  const orcidLink = orcid ? outboundLink(`https://orcid.org/${orcid[1].toUpperCase()}`, `ORCID ${orcid[1]}`) : '';
  return `<div class="record-copy"><strong>${esc(record.name)}</strong>${detail ? `<p>${esc(detail)}</p>` : ''}${archived ? '<span class="badge archived-author">任务保留的作者记录</span>' : ''}${contact && record.email ? `<p>${esc(record.email)}</p>` : ''}${contact && record.organizationAddress ? `<p>${esc(record.organizationAddress)}</p>` : ''}${contact && orcidLink ? `<p>${orcidLink}</p>` : ''}</div>`;
}

function renderResearcherDirectory() {
  if (!directoryState) return;
  let content = '<p class="short-info">研究者库还是空的。</p>';
  if (directoryState.loading) content = '<p class="short-info">正在加载研究者。</p>';
  else if (directoryState.error) content = `<p class="form-error" role="alert">${esc(directoryState.error)}</p>`;
  else if (directoryState.records.length) {
    const records = [...directoryState.records].sort((left, right) => String(left.name).localeCompare(String(right.name), 'zh-CN'));
    const disabled = directoryState.pending ? ' disabled' : '';
    const items = records.map((record) => {
      const id = researcherId(record);
      const editing = directoryState.editingId === id;
      return `<li class="researcher-record" data-editing="${editing}">${researcherCopy(record, true)}<div class="record-buttons"><button type="button" class="button secondary edit-researcher-button" data-action="edit-researcher" data-id="${esc(id)}" aria-label="编辑 ${esc(record.name)}"${disabled}>${icon('pencil')}编辑</button><button type="button" class="icon-button danger-link" data-action="delete-researcher" data-id="${esc(id)}" title="删除研究者" aria-label="删除 ${esc(record.name)}"${disabled}>${icon('trash')}</button></div></li>`;
    }).join('');
    content = `<ul class="researcher-records">${items}</ul>`;
  }
  setSection('researcher-list', content);
  syncResearcherForm();
}

function syncResearcherForm() {
  const state = directoryState;
  const form = $('researcher-form');
  const editing = Boolean(state?.editingId);
  const pending = Boolean(state?.pending);
  form.dataset.mode = editing ? 'editing' : 'adding';
  form.setAttribute('aria-busy', String(pending));
  $('researcher-form-title').textContent = editing ? '编辑研究者' : '添加研究者';
  $('cancel-researcher-edit').hidden = !editing;
  $('cancel-researcher-edit').disabled = pending;
  $('save-researcher').disabled = pending;
  $('save-researcher-label').textContent = state?.pending === 'save' ? '正在保存…' : editing ? '保存修改' : '添加研究者';
  $('save-researcher-icon').innerHTML = svg(editing ? 'pencil' : 'plus');
  for (const key of researcherFields) form.elements[key].readOnly = pending;
  for (const id of ['researchers-dialog', 'researcher-delete-dialog']) {
    for (const button of $(id).querySelectorAll('[data-action="close"]')) button.disabled = pending;
  }
}

function isBusyResearcherDialog(dialog) {
  return Boolean(directoryState?.pending && ['researchers-dialog', 'researcher-delete-dialog'].includes(dialog?.id));
}

function populateResearcherForm(record) {
  const form = $('researcher-form');
  form.reset();
  directoryState.editingId = researcherId(record) || null;
  if (record) {
    for (const key of researcherFields) form.elements[key].value = record[key] || '';
  }
  $('researcher-form-error').hidden = true;
}

function changeResearcherEdit(id) {
  const state = directoryState;
  if (!state || state.pending || state.editingId === id) return;
  const record = id ? state.records.find((entry) => researcherId(entry) === id) : null;
  if (id && !record) return;
  populateResearcherForm(record);
  renderResearcherDirectory();
  $('researcher-form').elements.name.focus();
}

function refreshAuthorCandidates(id, record) {
  const state = authorEditor;
  if (!state || !$('authors-dialog').open) return;
  state.records = state.records.filter((entry) => researcherId(entry) !== id);
  if (record) state.records.push(record);
  else if (!state.snapshots.has(id)) {
    state.ids = state.ids.filter((entry) => entry !== id);
    if (state.correspondingId === id) state.correspondingId = null;
  }
  renderAuthorEditor();
}

async function openResearcherDirectory() {
  const dialog = $('researchers-dialog');
  if (dialog.open) return;
  $('researchers-close').textContent = $('authors-dialog').open ? '返回作者选择' : '关闭';
  const state = { records: [], loading: true, error: '', editingId: null, pending: '' };
  directoryState = state;
  populateResearcherForm(null);
  renderResearcherDirectory();
  dialog.showModal();
  try {
    const incoming = await loadResearchers();
    const records = new Map([...incoming, ...state.records].map((entry) => [researcherId(entry), entry]));
    state.records = [...records.values()];
  } catch (error) {
    state.error = error.message;
  } finally {
    if (directoryState === state) {
      state.loading = false;
      renderResearcherDirectory();
    }
  }
}

function confirmResearcherDeletion(id) {
  if (directoryState?.pending) return;
  const record = directoryState?.records.find((entry) => researcherId(entry) === id);
  if (!record) return;
  const form = $('researcher-delete-form');
  form.dataset.researcherId = id;
  $('researcher-delete-name').textContent = record.name;
  $('researcher-delete-error').hidden = true;
  $('researcher-delete-dialog').showModal();
}

function hasEditedAuthorRecords(state) {
  return state.records.some((record) => {
    const id = researcherId(record);
    const previous = state.snapshots.get(id);
    return previous && state.ids.includes(id)
      && researcherFields.some((key) => (record[key] || '') !== (previous[key] || ''));
  });
}

function renderAuthorEditor() {
  const state = authorEditor;
  if (!state) return;
  $('manage-author-researchers').disabled = state.loading || state.saving === true;
  const current = new Map(state.records.map((record) => [researcherId(record), record]));
  const all = new Map([...state.snapshots, ...current]);
  let candidates = '<p class="short-info">可在「管理研究者」中添加作者资料。</p>';
  if (all.size) {
    const entries = [...all].sort((left, right) => String(left[1].name).localeCompare(String(right[1].name), 'zh-CN'));
    candidates = `<ul class="researcher-records">${entries.map(([id, record]) => {
      const selected = state.ids.includes(id);
      return `<li class="researcher-record">${researcherCopy(record, false, !state.loading && !state.error && !current.has(id))}<div class="record-buttons"><button type="button" class="button secondary" data-action="author-add" data-id="${esc(id)}" aria-label="添加 ${esc(record.name)} 为作者"${selected ? ' disabled' : ''}>${selected ? '已选' : '添加'}</button></div></li>`;
    }).join('')}</ul>`;
  }
  if (state.loading) candidates = '<p class="short-info">正在加载研究者。</p>';
  else if (state.error) candidates = `<p class="form-error" role="alert">${esc(state.error)}</p>${all.size ? candidates : ''}`;
  setSection('author-candidates', candidates);

  const rows = state.ids.map((id, index) => {
    const record = all.get(id);
    if (!record) return '';
    const control = (action, symbol, label, disabled = false) => `<button type="button" class="icon-button" data-action="author-${action}" data-id="${esc(id)}" title="${label}" aria-label="${label} ${esc(record.name)}"${disabled ? ' disabled' : ''}>${icon(symbol)}</button>`;
    return `<li class="researcher-record"><span class="directory-index" aria-hidden="true">${index + 1}</span>${researcherCopy(record, false, !state.loading && !state.error && !current.has(id))}<div class="record-buttons">${control('up', 'up', '上移', index === 0)}${control('down', 'down', '下移', index === state.ids.length - 1)}${control('remove', 'close', '移除')}</div></li>`;
  }).join('');
  setSection('author-order', rows ? `<ol class="researcher-records">${rows}</ol>` : '<p class="short-info">从研究者库添加作者。</p>');

  const options = state.ids.map((id) => {
    const record = all.get(id);
    const label = record?.name || '';
    return `<option value="${esc(id)}">${esc(label)}${record?.email ? '' : '（未填写邮箱）'}</option>`;
  }).join('');
  setSection('corresponding-researcher', `<option value="">暂不指定</option>${options}`);
  $('corresponding-researcher').value = state.correspondingId || '';
  $('author-record-update').hidden = !hasEditedAuthorRecords(state);
}

async function openAuthors(task) {
  const snapshots = new Map((task.authors || []).map((record) => [researcherId(record), record]).filter(([id]) => id));
  const savedIds = [...snapshots.keys()];
  const savedCorresponding = savedIds.includes(task.correspondingResearcherId) ? task.correspondingResearcherId : null;
  const state = {
    taskId: task.id, snapshots, savedIds, savedCorresponding,
    ids: [...savedIds], correspondingId: savedCorresponding, records: [], loading: true, error: '',
  };
  authorEditor = state;
  $('authors-task-name').textContent = task.title;
  $('authors-form-error').hidden = true;
  renderAuthorEditor();
  $('authors-dialog').showModal();
  try {
    state.records = await loadResearchers();
  } catch (error) {
    state.error = error.message;
  } finally {
    if (authorEditor === state) {
      state.loading = false;
      renderAuthorEditor();
    }
  }
}

async function taskForAuthorship(task) {
  if (Object.hasOwn(task, 'logs')) return task;
  const result = await request(`/api/state?taskId=${encodeURIComponent(task.id)}`);
  if (view.current !== task.id) return null;
  return result.tasks?.find((entry) => entry.id === task.id) || null;
}

function changeAuthorSelection(action, id) {
  const state = authorEditor;
  if (!state) return;
  const index = state.ids.indexOf(id);
  if (action === 'author-add') {
    if (index < 0 && (state.snapshots.has(id) || state.records.some((record) => researcherId(record) === id))) state.ids.push(id);
  } else if (index >= 0 && action === 'author-remove') {
    state.ids.splice(index, 1);
    if (state.correspondingId === id) state.correspondingId = null;
  } else if (index >= 0) {
    const target = index + (action === 'author-up' ? -1 : 1);
    if (target >= 0 && target < state.ids.length) {
      [state.ids[index], state.ids[target]] = [state.ids[target], state.ids[index]];
    }
  }
  renderAuthorEditor();
}

function openProfile(task) {
  const form = $('profile-form');
  const fields = $('profile-fields');
  form.dataset.taskId = task.id;
  fields.replaceChildren();
  const managedAuthors = Array.isArray(task.authors) && task.authors.length > 0;
  $('profile-managed-note').hidden = !managedAuthors;
  for (const key of profileFields) {
    const original = $('task-form').elements[key]?.closest('label');
    if (!original) continue;
    const label = original.cloneNode(true);
    const input = label.querySelector('[name]');
    input.value = task.profile?.[key] || '';
    if (managedAuthors && authorshipProfileFields.has(key)) input.readOnly = true;
    fields.append(label);
  }
  $('profile-form-error').hidden = true;
  $('profile-dialog').showModal();
}

function supportsMultiAiServices() {
  return session.features.multiAiServices === true || Array.isArray(view.settings.aiServices);
}

function availableAiServices() {
  return Array.isArray(view.settings.aiServices) ? view.settings.aiServices : [];
}

function aiServicePath(serviceId) {
  return '/api/settings/ai-services' + (serviceId ? `/${encodeURIComponent(serviceId)}` : '');
}

function fillAiServiceSelect(select, selectedId) {
  const services = availableAiServices();
  const defaultId = view.settings.defaultAiServiceId;
  const missing = Boolean(selectedId) && !services.some(service => service.id === selectedId);
  const placeholder = !services.length ? '暂无已配置的 AI 服务' : missing ? '原服务不可用，请重新选择' : '选择 AI 服务';
  const options = [
    `<option value="${esc(missing && services.length ? selectedId : '')}" disabled>${placeholder}</option>`,
    ...services.map(service => `<option value="${esc(service.id)}">${esc(service.name)} · ${esc(service.aiModel)}${service.id === defaultId ? '（默认）' : ''}</option>`),
  ].join('');
  if (select.dataset.options !== options) {
    select.innerHTML = options;
    select.dataset.options = options;
  }
  const selection = services.length ? selectedId || '' : '';
  if (select.value !== selection) select.value = selection;
  select.disabled = !services.length;
}

function syncNewTaskAiService(reset = false) {
  const field = $('task-ai-service-field');
  const select = $('task-form').elements.aiServiceId;
  field.hidden = !supportsMultiAiServices();
  if (field.hidden) {
    select.disabled = true;
    return;
  }
  const selected = !reset && select.value ? select.value : view.settings.defaultAiServiceId || '';
  fillAiServiceSelect(select, selected);
  $('task-ai-service-help').textContent = select.disabled
    ? '可在运行设置中添加 AI 服务。'
    : '文献分析、实验设计和稿件草拟将使用这项服务。';
}

function taskAiServiceBadge(task) {
  if (!supportsMultiAiServices()) return '';
  const name = task.aiServiceName || availableAiServices().find(service => service.id === task.aiServiceId)?.name || '未配置';
  const editable = !task.archivedAt && !activeStatuses.includes(task.status) && availableAiServices().length;
  const action = editable ? `<button class="task-ai-change" type="button" data-action="change-task-ai-service" aria-label="更换研究的 AI 服务">${icon('pencil')}更换</button>` : '';
  return `<span class="badge task-ai-badge">${icon('spark')}<span title="${esc(name)}">AI · ${esc(name)}</span>${action}</span>`;
}

function renderAiServiceSettings() {
  const multiAi = supportsMultiAiServices();
  $('ai-services-fieldset').hidden = !multiAi;
  $('legacy-ai-settings').hidden = multiAi;
  $('legacy-ai-settings').disabled = multiAi;
  if (!multiAi) return;
  const services = availableAiServices();
  const list = services.map(service => {
    const connection = aiServiceChecks.get(service.id);
    const checking = busy.has(`ai-service-check:${service.id}`);
    const status = checking ? 'checking' : Object.hasOwn(connectionStatusLabels, connection?.status) ? connection.status : '';
    const badge = status ? `<span class="ai-service-status" data-health="${status}" role="status">${connectionStatusLabels[status]}</span>` : '';
    const defaultBadge = service.id === view.settings.defaultAiServiceId ? '<span class="badge ai-service-default">默认</span>' : '';
    const keyStatus = service.hasApiKey ? '已设置密钥' : '未设置密钥';
    return `<li class="ai-service-record">
      <div class="ai-service-copy"><div class="ai-service-name"><strong>${esc(service.name)}</strong>${defaultBadge}</div>
        <p class="ai-service-model">${esc(service.aiModel || '未填写模型')} <span>·</span> ${keyStatus}</p>
        <p class="ai-service-endpoint">${esc(service.aiBaseUrl || '未填写接口地址')}</p>
        ${badge || connection?.message ? `<p class="ai-service-check-result">${badge}<span>${esc(checking ? '' : connection?.message)}</span></p>` : ''}
      </div>
      <div class="ai-service-buttons">
        <button type="button" class="button secondary" data-action="check-ai-service" data-id="${esc(service.id)}"${checking ? ' disabled' : ''}>${icon('refresh')}${checking ? '检查中…' : '测试连接'}</button>
        <button type="button" class="button secondary" data-action="edit-ai-service" data-id="${esc(service.id)}"${checking ? ' disabled' : ''}>${icon('pencil')}编辑</button>
        <button type="button" class="icon-button danger-link" data-action="delete-ai-service" data-id="${esc(service.id)}" aria-label="删除 ${esc(service.name)}" title="删除服务"${checking ? ' disabled' : ''}>${icon('trash')}</button>
      </div>
    </li>`;
  }).join('');
  setSection('ai-services-list', list ? `<ul class="ai-service-records">${list}</ul>`
    : '<p class="ai-service-empty">暂无 AI 服务。添加服务后可为研究选择模型。</p>');
}

function openAiServiceEditor(serviceId) {
  const service = availableAiServices().find(item => item.id === serviceId);
  if (serviceId && !service) return;
  const form = $('ai-service-form');
  form.reset();
  form.dataset.serviceId = service?.id || '';
  $('ai-service-dialog-title').textContent = service ? '编辑 AI 服务' : '添加 AI 服务';
  for (const key of ['name', 'aiBaseUrl', 'aiModel']) form.elements[key].value = service?.[key] || '';
  form.elements.apiKey.placeholder = service?.hasApiKey ? '已配置，留空保留' : '可选';
  $('ai-service-clear-key').hidden = !service?.hasApiKey;
  form.elements.clearApiKey.disabled = !service?.hasApiKey;
  form.elements.makeDefault.checked = !view.settings.defaultAiServiceId || service?.id === view.settings.defaultAiServiceId;
  form.elements.makeDefault.disabled = form.elements.makeDefault.checked;
  $('ai-service-form-error').hidden = true;
  $('ai-service-dialog').showModal();
}

function openAiServiceDeletion(serviceId) {
  const service = availableAiServices().find(item => item.id === serviceId);
  if (!service) return;
  $('delete-ai-service-form').dataset.serviceId = service.id;
  $('delete-ai-service-name').textContent = service.name;
  $('delete-ai-service-error').hidden = true;
  $('delete-ai-service-dialog').showModal();
}

function openTaskAiService(task) {
  if (!supportsMultiAiServices() || activeStatuses.includes(task.status) || !availableAiServices().length) return;
  const form = $('task-ai-service-form');
  form.dataset.taskId = task.id;
  $('task-ai-service-title-detail').textContent = task.title;
  fillAiServiceSelect(form.elements.aiServiceId, task.aiServiceId || view.settings.defaultAiServiceId || '');
  $('task-ai-service-error').hidden = true;
  $('task-ai-service-dialog').showModal();
}

async function checkAiService(serviceId) {
  const key = `ai-service-check:${serviceId}`;
  if (busy.has(key) || !availableAiServices().some(item => item.id === serviceId)) return;
  const epoch = authEpoch;
  busy.add(key);
  renderAiServiceSettings();
  try {
    const result = await request(`${aiServicePath(serviceId)}/check`, {});
    aiServiceChecks.set(serviceId, result.connection || {});
    await refresh();
  } catch (error) {
    if (session.authenticated && epoch === authEpoch) aiServiceChecks.set(serviceId, { status: 'failed', message: error.message });
  } finally {
    if (session.authenticated && epoch === authEpoch) {
      busy.delete(key);
      if ($('settings-dialog').open) renderAiServiceSettings();
    }
  }
}

function isBusyAiServiceDialog(dialog) {
  return aiServiceDialogIds.includes(dialog?.id) && dialog.querySelector('form').getAttribute('aria-busy') === 'true';
}

async function submitAiServiceDialog(form, url, body, message) {
  const dialog = form.closest('dialog');
  if (isBusyAiServiceDialog(dialog)) return;
  const epoch = authEpoch;
  const closeButtons = dialog.querySelectorAll('[data-action="close"]');
  form.setAttribute('aria-busy', 'true');
  for (const button of closeButtons) button.disabled = true;
  try {
    await request(url, body);
    if (form.dataset.serviceId) aiServiceChecks.delete(form.dataset.serviceId);
    dialog.close();
    await refresh();
    if (session.authenticated && epoch === authEpoch) showToast(message);
  } finally {
    if (epoch === authEpoch) {
      form.removeAttribute('aria-busy');
      for (const button of closeButtons) button.disabled = false;
    }
  }
}

function supportsGpuScheduling() {
  return Array.isArray(view.settings.allowedGpuUuids);
}

function gpuLabel(gpu) {
  const index = asNumber(gpu.index);
  if (index === null && !gpu.name) return gpu.uuid || 'GPU';
  return [index === null ? 'GPU' : `GPU ${index}`, gpu.name].filter(Boolean).join(' · ');
}

function knownGpu(uuid) {
  return (view.settings.gpus || []).find((gpu) => gpu.uuid === uuid) || {uuid};
}

function fillGpuSelect(select, help, selected = select.value || 'auto') {
  const allowed = view.settings.allowedGpuUuids || [];
  const unavailable = selected !== 'auto' && selected !== 'cpu' && !allowed.includes(selected);
  const options = [
    ['auto', '自动分配 1 张 GPU'],
    ...allowed.map((uuid) => [uuid, `指定 ${gpuLabel(knownGpu(uuid))}`]),
    ['cpu', '仅使用 CPU'],
  ];
  if (unavailable) options.push([selected, `当前选择已不可用 · ${gpuLabel(knownGpu(selected))}`]);
  const html = options.map(([value, label]) => `<option value="${esc(value)}">${esc(label)}</option>`).join('');
  if (select.dataset.options !== html) {
    select.innerHTML = html;
    select.dataset.options = html;
  }
  select.value = selected;
  help.textContent = unavailable ? '请重新选择计算设备。' : allowed.length
    ? '自动分配会等待允许使用的 GPU 空闲。'
    : '尚未设置允许使用的 GPU。自动分配会等待，可在运行设置中选择设备。';
}

function readGpuRequest(value) {
  if (value === 'auto' || value === 'cpu') return {mode: value, uuid: ''};
  if (!(view.settings.allowedGpuUuids || []).includes(value)) throw new Error('请选择当前允许使用的 GPU，或改用自动分配或 CPU。');
  return {mode: 'specific', uuid: value};
}

function syncNewTaskGpu() {
  const form = $('task-form');
  const workflow = form.elements.workflow.value;
  const shown = supportsGpuScheduling() && (workflow === 'guided' || (workflow === 'manual' && form.elements.mode.value === 'ssh'));
  $('new-task-gpu-fields').hidden = !shown;
  form.elements.gpuDevice.disabled = !shown;
  if (shown) fillGpuSelect(form.elements.gpuDevice, $('new-task-gpu-help'));
}

function canEditTaskGpu(task) {
  return !task.archivedAt && task.mode === 'ssh' && gpuEditableStatuses.includes(task.status);
}

function taskGpuBadge(task) {
  if (!supportsGpuScheduling() || task.mode !== 'ssh') return '';
  const requested = task.gpuRequest || {mode: 'auto'};
  const allocated = task.gpuAllocation;
  let label = '自动分配 GPU';
  if (allocated?.uuid && task.status !== 'queued') label = `${task.status === 'running' ? '已分配' : '上轮使用'} ${gpuLabel(allocated)}`;
  else if (requested.mode === 'cpu') label = '仅使用 CPU';
  else if (requested.mode === 'specific') label = `指定 ${gpuLabel(knownGpu(requested.uuid))}`;
  const edit = canEditTaskGpu(task) ? `<button class="task-gpu-change" type="button" data-action="change-task-gpu" aria-label="更改计算设备">${icon('pencil')}更改</button>` : '';
  return `<span class="badge task-gpu-badge"><span title="${esc(label)}">${esc(label)}</span>${edit}</span>`;
}

function openTaskGpu(task) {
  if (!canEditTaskGpu(task)) return;
  const form = $('task-gpu-form');
  form.dataset.taskId = task.id;
  const current = task.gpuRequest || {mode: 'auto'};
  fillGpuSelect(form.elements.gpuDevice, $('task-gpu-help'), current.mode === 'specific' ? current.uuid : current.mode || 'auto');
  $('task-gpu-name').textContent = task.title;
  $('task-gpu-error').hidden = true;
  $('task-gpu-dialog').showModal();
}

function sameGpuTarget(form) {
  return form.elements.remoteHost.value.trim() === (view.settings.remoteHost || '').trim()
    && (Number(form.elements.remotePort.value) || 22) === (Number(view.settings.remotePort) || 22)
    && form.elements.remoteUser.value.trim() === (view.settings.remoteUser || '').trim();
}

let codeSpaceProbe = null;

function syncCodeSpace() {
  const form = $('settings-form');
  const fields = form.elements;
  const changed = !sameGpuTarget(form) || fields.remotePassword.value || fields.clearRemotePassword.checked
    || ['codeDir', 'remotePython'].some(key => fields[key].value.trim() !== (view.settings[key] || ''));
  const hint = !fields.codeDir.value.trim() ? '保存代码目录后可查看可用磁盘空间。'
    : changed ? '目录或连接设置已改动，请保存后重新查看可用空间。'
      : Boolean(view.settings.remoteHost) !== Boolean(view.settings.remoteUser) ? '请补全并保存服务器地址和 SSH 用户。' : '';
  if (hint) codeSpaceProbe = null;
  const pending = codeSpaceProbe?.pending;
  $('code-space-refresh').disabled = Boolean(hint || pending);
  const message = hint || (pending ? '正在读取代码目录的可用磁盘空间…' : !codeSpaceProbe ? '点击刷新空间查看代码目录的可用容量。' : '');
  const status = $('code-space-status');
  if (message && status.textContent !== message) status.textContent = message;
  return !hint && !pending;
}

async function refreshCodeSpace() {
  if (!syncCodeSpace()) return;
  const epoch = authEpoch;
  const probe = codeSpaceProbe = { pending: true };
  syncCodeSpace();
  const status = $('code-space-status');
  try {
    const result = await request('/api/settings/code-space', {}, true, 22000);
    if (epoch !== authEpoch || codeSpaceProbe !== probe) return;
    if (!Number.isFinite(result.freeBytes) || result.freeBytes < 0) throw new Error('未读取到可用磁盘空间。');
    const value = document.createElement('strong');
    const gb = result.freeBytes / 1_000_000_000;
    value.textContent = gb > 0 && gb < 0.01 ? '< 0.01 GB' : `${gb.toLocaleString('zh-CN', { maximumFractionDigits: 2 })} GB`;
    const time = timeLabel(result.diskCheckedAt);
    status.replaceChildren(`${result.remote ? '实验服务器' : '本机'}可用磁盘空间 `, value, time ? ` · ${time} 更新` : '');
  } catch (error) {
    if (epoch === authEpoch && codeSpaceProbe === probe) status.textContent = error.message;
  } finally {
    if (codeSpaceProbe === probe) {
      probe.pending = false;
      syncCodeSpace();
    }
  }
}

function checkedGpuUuids(form) {
  return Array.from(form.querySelectorAll('input[name="allowedGpuUuids"]:checked'), (input) => input.value);
}

function renderGpuInventory(gpus, allowed) {
  const rows = new Map(gpus.map((gpu) => [gpu.uuid, gpu]));
  for (const uuid of allowed) if (!rows.has(uuid)) rows.set(uuid, {uuid, absent: true});
  $('gpu-inventory-list').innerHTML = Array.from(rows.values(), (gpu) => {
    const free = asNumber(gpu.memoryFreeMiB);
    const total = asNumber(gpu.memoryTotalMiB);
    const utilization = asNumber(gpu.utilization);
    const details = gpu.absent ? '未出现在当前清单中' : [
      gpu.visible === false ? '当前 SSH 会话不可见' : typeof gpu.available === 'boolean' ? (gpu.available ? '空闲' : '当前不可分配') : '',
      free !== null && total !== null ? `空闲显存 ${numberLabel(free)} / ${numberLabel(total)} MiB` : '',
      utilization === null ? '' : `利用率 ${numberLabel(utilization)}%`,
    ].filter(Boolean).join(' · ');
    return `<label class="gpu-inventory-row"><input type="checkbox" name="allowedGpuUuids" value="${esc(gpu.uuid)}"${allowed.includes(gpu.uuid) ? ' checked' : ''}><span><strong>${esc(gpuLabel(gpu))}</strong>${details ? `<small>${esc(details)}</small>` : ''}</span></label>`;
  }).join('');
}

function syncGpuInventoryControls() {
  const form = $('settings-form');
  const fieldset = $('gpu-settings-fieldset');
  fieldset.hidden = !supportsGpuScheduling();
  if (fieldset.hidden) return;
  const configured = Boolean(view.settings.remoteHost && view.settings.remoteUser);
  const sameTarget = sameGpuTarget(form);
  const dirty = !sameTarget || Boolean(form.elements.remotePassword.value || form.elements.clearRemotePassword.checked);
  const pending = busy.has('gpu-inventory');
  const refreshButton = $('gpu-inventory-refresh');
  refreshButton.disabled = !configured || dirty || pending;
  refreshButton.lastElementChild.textContent = pending ? '正在检测…' : '刷新 GPU';
  const inputs = fieldset.querySelectorAll('input');
  for (const input of inputs) input.disabled = !configured || !sameTarget || pending;
  const status = $('gpu-inventory-status');
  status.textContent = !configured ? '请先保存服务器地址和 SSH 用户。'
    : dirty ? '连接设置有改动，请保存后刷新 GPU。'
      : pending ? '正在读取实验服务器上的 GPU。'
        : status.dataset.empty === 'true' ? '服务器没有返回可调度的 GPU。'
          : inputs.length ? '勾选允许用于实验的 GPU，然后保存设置。' : '刷新清单后勾选允许用于实验的 GPU。';
}

async function refreshGpuInventory() {
  const form = $('settings-form');
  const submit = form.querySelector('[type="submit"]');
  if ($('gpu-inventory-refresh').disabled || submit.disabled) return;
  const epoch = authEpoch;
  const errorEl = $('gpu-inventory-error');
  errorEl.hidden = true;
  busy.add('gpu-inventory');
  submit.disabled = true;
  syncGpuInventoryControls();
  try {
    const result = await request('/api/settings/gpus', {}, true, 45000);
    if (epoch !== authEpoch) return;
    const gpus = Array.isArray(result.gpus) ? result.gpus : [];
    view.settings.gpus = gpus;
    if (form.closest('dialog').open && sameGpuTarget(form)) {
      $('gpu-inventory-status').dataset.empty = String(gpus.length === 0);
      renderGpuInventory(gpus, checkedGpuUuids(form));
    }
    await refresh();
  } catch (error) {
    if (epoch === authEpoch && form.closest('dialog').open) {
      errorEl.textContent = error.message;
      errorEl.hidden = false;
    }
  } finally {
    if (epoch === authEpoch) {
      busy.delete('gpu-inventory');
      submit.disabled = false;
      syncGpuInventoryControls();
    }
  }
}

let githubProbe = null;

function renderGithubSettings() {
  const saved = view.settings.github;
  $('github-settings').hidden = !saved;
  if (!saved) return;
  const { githubToken, clearGithubToken } = $('settings-form').elements;
  githubToken.placeholder = saved.configured ? '已配置，留空保留' : 'github_pat_…';
  githubToken.disabled = clearGithubToken.checked;
  $('github-clear').hidden = !saved.configured;
  const testing = githubProbe?.pending;
  const draft = Boolean(githubToken.value.trim() || clearGithubToken.checked);
  const result = githubProbe?.result || (draft ? {} : saved);
  const button = $('github-check');
  button.disabled = Boolean(testing);
  button.lastElementChild.textContent = testing ? '检查中…' : '测试连接';
  const label = result.login ? `已认证 · @${result.login}` : result.configured ? '已设置令牌' :
    (draft && !clearGithubToken.checked ? '新令牌待测试' : '匿名访问');
  const health = result.error ? 'failed' : result.warnings?.length ? 'attention' :
    result.login || result.checkedAt ? 'connected' : 'unknown';
  const timeLabel = (seconds) => new Date(seconds * 1000).toLocaleString('zh-CN', {
    month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
  });
  const details = [];
  if (draft) details.push('尚未保存');
  if (result.checkedAt) details.push(`上次测试 ${timeLabel(result.checkedAt)}`);
  if (result.cacheHits) details.push(`缓存命中 ${result.cacheHits} 次`);
  if (!result.checkedAt && !draft) details.push('测试连接可查看账号和额度');
  const summary = `<p class="ai-service-check-result"><span class="ai-service-status" data-health="${health}">${esc(label)}</span>${esc(details.join(' · '))}</p>`;
  const quotas = ['core', 'search'].map(key => {
    const row = result.quota?.[key];
    const low = row && row.remaining <= (row.limit || 0) / 10;
    const value = row ? `${row.remaining} / ${row.limit ?? '—'}` : '待查询';
    return `<div class="${low ? 'low' : ''}"><span><strong>${esc(value)}</strong>${key === 'core' ? '普通 API' : '仓库搜索'}剩余</span>
      <span class="field-help">${row ? esc(timeLabel(row.reset)) + ' 重置' : '查询后显示重置时间'}</span></div>`;
  }).join('');
  const warnings = (result.warnings || []).map(text => `<p class="github-warning">${esc(text)}</p>`).join('');
  const error = result.error && !result.warnings?.includes(result.error) ? `<p class="form-error">${esc(result.error)}</p>` : '';
  setSection('github-status', summary + (result.quota && Object.keys(result.quota).length ? `<div class="github-quota">${quotas}</div>` : '') + warnings + error);
}

async function checkGithub() {
  const { githubToken, clearGithubToken } = $('settings-form').elements;
  const probe = githubProbe = { pending: true };
  renderGithubSettings();
  try {
    const data = await request('/api/settings/github/check', {
      githubToken: githubToken.value.trim(), clearGithubToken: clearGithubToken.checked
    }, true, 20000);
    if (githubProbe !== probe) return;
    if (githubToken.value.trim() || clearGithubToken.checked) probe.result = data.github;
    else view.settings.github = data.github;
  } catch (error) {
    probe.result = {error: error.message};
  } finally {
    probe.pending = false;
    if (githubProbe === probe && $('settings-dialog').open) renderGithubSettings();
  }
}

function openSettings() {
  const form = $('settings-form');
  form.reset();
  for (const key of ['aiBaseUrl', 'aiModel', 'remoteHost', 'remotePort', 'remoteUser', 'codeDir', 'assetRoot', 'dataPreparationBudgetHours', 'remotePython', 'maxParallel']) {
    if (view.settings[key] !== undefined && view.settings[key] !== null) form.elements[key].value = view.settings[key];
  }
  form.elements.apiKey.placeholder = view.settings.hasApiKey ? '已配置，留空保留' : '可选';
  form.elements.modelAutoDownload.checked = view.settings.modelAutoDownload !== false;
  form.elements.modelMirror.value = view.settings.modelMirror || '';
  form.elements.remotePassword.placeholder = view.settings.hasRemotePassword ? '已配置，留空保留' : '填写口令或使用 SSH 密钥';
  const secretHint = $('secret-persistence-hint');
  if (secretHint) {
    secretHint.textContent = view.settings.credentialsUnavailable
      ? '当前 Windows 账号无法读取已保存的凭据。请改用保存凭据的原账号启动。'
      : view.settings.remembersSecrets
        ? '联调版使用当前 Windows 账号加密保存密钥和口令，同账号更新后可继续使用。'
        : '密钥和口令仅存于运行进程内存，服务重启后需要重新填写。';
  }
  $('settings-form-error').hidden = true;
  $('gpu-inventory-error').hidden = true;
  delete $('gpu-inventory-status').dataset.empty;
  renderGpuInventory(view.settings.gpus || [], view.settings.allowedGpuUuids || []);
  syncGpuInventoryControls();
  renderAiServiceSettings();
  githubProbe = null;
  renderGithubSettings();
  $('settings-dialog').showModal();
  void refreshCodeSpace();
}

function showDraft(task, value) {
  $('draft-subtitle').textContent = task.mode === 'demo' ? `${task.title} · 演示数据` : task.title;
  $('draft-content').value = value;
  $('draft-dialog').dataset.taskName = task.title;
  const isLatex = /\\(?:documentclass|begin\{document\})/.test(task.template || value);
  $('draft-dialog').dataset.format = isLatex ? 'tex' : 'md';
  $('draft-download-label').textContent = isLatex ? '下载 LaTeX' : '下载 Markdown';
  if (!$('draft-dialog').open) $('draft-dialog').showModal();
}

async function createDemo() {
  const data = await request('/api/tasks', {
    title: '低信噪比下的小目标检测',
    goal: '检验高分辨率特征是否改善弱信号小目标的检测性能，目标 mAP 达到 0.84。',
    references: '', context: '演示研究。所有指标由工作流模拟生成。', metric: 'mAP', target: 0.84,
    metricDirection: 'max', budgetMinutes: 30, mode: 'demo', command: '', evaluationMode: 'metrics',
    metricSpecs: [{name: 'mAP', direction: 'max', target: 0.84}],
  });
  selectCreatedTask(data.id);
  await refresh();
  showToast('演示研究已提交');
}

function downloadDraft() {
  const rawName = $('draft-dialog').dataset.taskName || '研究论文';
  const name = rawName.replace(/[\\/:*?"<>|\u0000-\u001f]/g, '_').slice(0, 90);
  const format = $('draft-dialog').dataset.format || 'md';
  const type = format === 'tex' ? 'application/x-tex;charset=utf-8' : 'text/markdown;charset=utf-8';
  const blob = new Blob([$('draft-content').value], { type });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `${name}-草稿.${format}`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function taskAction(action, option) {
  const task = view.detail;
  if (!task || busy.has(action)) return;
  if (action === 'draft' && task.draft) { showDraft(task, task.draft); return; }
  if (task.archivedAt) return;
  const command = option === 'revise' ? $('revised-command')?.value.trim() : '';
  const routes = guidedList(task.guided?.inputRequirements?.routes);
  const evaluationRouteId = option === 'revise' ? $('evaluation-route-select')?.value : '';
  if (action === 'decide' && option?.startsWith('media-end-') &&
      !window.confirm('确认对本任务采用片尾截止规则？只对本次核验中超出片尾的时间取较早值，保留原标注和全部样本。平台将复核视频并更新代码，待你审核后运行。')) return;
  if (action === 'decide' && option === 'revise' && routes.length && !evaluationRouteId) {
    showToast('请先选择本轮评测路线', true);
    $('evaluation-route-select')?.focus();
    return;
  }
  busy.add(action);
  render();
  const base = `/api/tasks/${encodeURIComponent(task.id)}`;
  try {
    if (action === 'decide') {
      await request(`${base}/decision`, { option, ...(command ? { command } : {}), ...(evaluationRouteId ? { evaluationRouteId } : {}) });
      showToast('研究决策已记录');
    } else if (action === 'stop') {
      await request(`${base}/stop`, {});
      showToast('已请求停止实验');
    } else if (action === 'draft') {
      const result = await request(`${base}/draft`, {});
      if (result.draft) showDraft(task, result.draft);
      else showToast('已提交论文草拟请求');
    } else if (action === 'package') {
      const result = await request(`${base}/package`, {});
      if (result.package && view.detail?.id === task.id) {
        view.detail.package = result.package;
        render();
      }
      showToast(result.package?.ready ? '投稿包已构建，可下载' : '请查看投稿包面板中的待补充材料');
    }
    await refresh();
  } finally {
    busy.delete(action);
    if (session.authenticated) render();
  }
}

function updateTaskDeletionScope() {
  const remote = $('task-delete-remote').checked;
  $('task-delete-note').textContent = remote
    ? '该目录下的实验代码、历次运行结果和其他文件将永久删除。共享数据和模型缓存会保留。取消勾选可保留整个项目目录。'
    : '仅删除工作台中的任务。服务器项目目录及其中的所有文件都会保留。';
  $('task-delete-submit').textContent = remote ? '删除任务和目录'
    : $('task-delete-project').hidden ? '永久删除' : '仅删除本地任务';
}

$('task-delete-remote').addEventListener('change', updateTaskDeletionScope);

function openTaskDeletion(task) {
  if (!task.canManageLifecycle || busy.has('task-lifecycle')) return;
  const form = $('task-delete-form');
  form.dataset.taskId = task.id;
  const path = task.deletionProjectPath || '';
  const target = task.guided?.target;
  const server = target?.remoteHost ? `${target.remoteUser}@${target.remoteHost}:${target.remotePort}\n` : '';
  form.dataset.projectPath = path;
  $('task-delete-project').hidden = !path;
  $('task-delete-remote').checked = Boolean(path);
  $('task-delete-path').textContent = path ? server + path : '';
  updateTaskDeletionScope();
  $('task-delete-name').textContent = task.title;
  $('task-delete-error').hidden = true;
  $('task-delete-dialog').showModal();
}

async function changeTaskLifecycle(task, action, body = {}) {
  if (!task?.canManageLifecycle || busy.has('task-lifecycle')) return false;
  const epoch = authEpoch;
  const messages = { archive: '任务已归档', restore: '任务已恢复到未归档列表', delete: '任务已永久删除' };
  busy.add('task-lifecycle');
  render();
  try {
    const result = await request(`/api/tasks/${encodeURIComponent(task.id)}/${action}`, body, true,
      body.deleteRemoteProject ? 150000 : enqueueTimeoutMs);
    if (epoch !== authEpoch) return false;
    await refresh();
    if (epoch !== authEpoch) return false;
    const message = { deleted: '任务和服务器项目目录已删除', kept: '任务已删除，服务器项目目录已保留',
      absent: '任务已删除，服务器项目目录已不存在' }[result.remoteProject] || messages[action];
    showToast(message + (result.cleanupPending ? '，部分本地文件仍待清理' : ''));
    return true;
  } finally {
    if (epoch === authEpoch) {
      busy.delete('task-lifecycle');
      if (session.authenticated) render();
    }
  }
}

function selectResearchTab(panelId, focus = false) {
  const current = researchNavItems.find((item) => item.section.id === panelId);
  if (!current) return;
  for (const item of researchNavItems) {
    const selected = item === current;
    item.button.setAttribute('aria-selected', String(selected));
    item.button.tabIndex = selected ? 0 : -1;
    item.section.hidden = !selected;
  }
  researchFormBody.scrollTop = 0;
  if (focus) current.button.focus();
}

function validateResearchTabFields(form) {
  const invalid = [...form.querySelectorAll('input, select, textarea')].find((field) => {
    if (!field.willValidate || field.validity.valid) return false;
    const hidden = field.closest('[hidden]');
    return !hidden || hidden.classList.contains('research-tab-panel');
  });
  if (!invalid) return true;
  selectResearchTab(invalid.closest('.research-tab-panel')?.id);
  const disclosure = invalid.closest('details');
  if (disclosure) disclosure.open = true;
  invalid.reportValidity();
  return false;
}

function researchTabError(error, panelId) {
  error.researchPanel = panelId;
  return error;
}

document.querySelector('.research-nav').addEventListener('keydown', (event) => {
  const index = researchNavItems.findIndex((item) => item.button === event.target);
  const count = researchNavItems.length;
  if (index < 0 || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
  event.preventDefault();
  let next = index;
  if (event.key === 'ArrowLeft') next = (index + count - 1) % count;
  if (event.key === 'ArrowRight') next = (index + 1) % count;
  if (event.key === 'Home') next = 0;
  if (event.key === 'End') next = count - 1;
  selectResearchTab(researchNavItems[next].section.id, true);
});

document.addEventListener('keydown', (event) => {
  if (event.defaultPrevented || event.key !== 'Escape' || document.querySelector('dialog:modal')) return;
  const disclosure = document.querySelector('.top-disclosure[open]');
  if (disclosure) {
    event.preventDefault();
    closeTopDisclosures();
    disclosure.querySelector('summary').focus({ preventScroll: true });
    return;
  }
  if (!document.body.classList.contains('sidebar-open')) return;
  event.preventDefault();
  setMobileSidebar(false);
});

function filterReleaseNotes() {
  const query = $('release-notes-search').value.trim().toLocaleLowerCase();
  const entries = $('release-notes-list').querySelectorAll('.release-entry');
  let matched = 0;
  for (const entry of entries) {
    const show = entry.textContent.toLocaleLowerCase().includes(query);
    entry.hidden = !show;
    if (show) matched += 1;
  }
  $('release-notes-empty').hidden = entries.length === 0 || matched > 0;
  $('release-notes-count').textContent = query && entries.length ? `显示 ${matched} / ${entries.length} 条记录` : `共 ${entries.length} 条记录`;
}

$('release-notes-search').addEventListener('input', filterReleaseNotes);

document.addEventListener('click', async (event) => {
  closeTopDisclosures(event.target);
  const button = event.target.closest('[data-action]');
  if (!button) {
    if (document.body.classList.contains('sidebar-open') && !event.target.closest('#task-sidebar')) setMobileSidebar(false);
    return;
  }
  const action = button.dataset.action;
  try {
    if (action === 'retry-auth') {
      await checkSession();
      return;
    }
    if (action === 'release-notes') {
      const dialog = $('release-notes-dialog');
      if (!dialog.open) {
        $('release-notes-search').value = '';
        filterReleaseNotes();
        $('release-notes-list').scrollTop = 0;
        dialog.showModal();
      }
      return;
    }
    if (!session.authenticated) return;
    if (action === 'logout') {
      await logout();
    } else if (action === 'select-protocol-model') {
      selectProtocolModel(button);
    } else if (action === 'show-protocol') {
      $('protocol-slot')?.scrollIntoView({ block: 'start' });
    } else if (['confirm-protocol', 'prepare-protocol', 'recommend-protocol'].includes(action)) {
      await submitProtocol(view.detail, action === 'confirm-protocol', action === 'recommend-protocol');
    } else if (action === 'refresh-connections') {
      await checkConnections();
    } else if (action === 'task-scope') {
      await openTaskScope(button.dataset.option);
    } else if (action === 'select') {
      if (button.dataset.id !== view.current) {
        const selected = tasksInScope(view.taskScope).find((task) => task.id === button.dataset.id);
        if (!selected) return;
        view.current = selected.id;
        view.detail = selected;
        render();
        await refresh();
      }
    } else if (action === 'experiment-repair' && view.detail) {
      await submitExperimentRepair(view.detail, button.dataset.option);
    } else if (action === 'experiment-stage' && usesExperimentWorkspace(view.detail || {})) {
      const task = view.detail;
      const key = button.dataset.option;
      if (Object.hasOwn(experimentStages, key)) experimentStageSelections.set(task.id, { key, active: activeExperimentStage(task) });
      else experimentStageSelections.delete(task.id);
      render();
      if (!key) $(`experiment-tab-${activeExperimentStage(task)}`)?.focus();
    } else if (action.startsWith('reproduction-')) {
      await reproductionAction(view.detail, button);
    } else if ((action === 'start-paper-baseline' || action === 'retry-paper-baseline') && view.detail) {
      await interveneExperiment(view.detail, 'baseline', { action: action === 'start-paper-baseline' ? 'start' : 'retry' });
    } else if (action === 'confirm-paper-baseline' && view.detail) {
      openExperimentIntervention(view.detail, 'baseline-confirm');
    } else if (action === 'skip-paper-baseline' && view.detail) {
      if (view.detail.guided.baselineReproduction?.status === 'optional') {
        await interveneExperiment(view.detail, 'baseline', { action: 'skip' });
      } else openExperimentIntervention(view.detail, 'baseline-skip');
    } else if (action === 'choose-baseline-option' && button.closest('#experiment-intervention-settings')) {
      const form = $('experiment-intervention-form');
      const input = $(button.dataset.field);
      if (form.dataset.mode === 'baseline-confirm' && form.getAttribute('aria-busy') !== 'true' && input && form.contains(input)) {
        input.value = button.dataset.option;
        input.focus();
      }
    } else if (action === 'edit-paper-baseline' && view.detail) {
      openExperimentIntervention(view.detail, 'baseline-save');
    } else if (action === 'edit-candidate-code' && view.detail) {
      openExperimentIntervention(view.detail, 'candidate-save', button.dataset.id);
    } else if ((action === 'approve-candidate' || action === 'regenerate-candidate') && view.detail) {
      await interveneExperiment(view.detail, 'candidate', { action: action === 'approve-candidate' ? 'run' : 'regenerate' });
    } else if ((action === 'new' || action === 'independent-reproduction') && !busy.has('create-task')) {
      openTaskIntake(action === 'independent-reproduction');
    } else if (action === 'form-tab') {
      selectResearchTab(button.dataset.section);
    } else if (action === 'pick-guided-files') {
      $('guided-file-picker').click();
    } else if (action === 'remove-guided-file') {
      guidedFiles.splice(Number(button.dataset.id), 1);
      intakeError();
      renderPaperIntake();
    } else if (action === 'add-guided-paper' || action === 'add-guided-dataset') {
      addGuidedInputRow(action === 'add-guided-paper' ? 'paper' : 'dataset', true);
    } else if (action === 'remove-guided-row') {
      const parent = button.closest('.guided-input-rows');
      button.closest('.guided-input-row')?.remove();
      if (parent?.id === 'guided-paper-rows') {
        intakeError();
        renderPaperIntake();
      }
      parent?.nextElementSibling?.querySelector('button')?.focus();
    } else if (action === 'guided-retry' && view.detail) {
      await retryGuided(view.detail);
    } else if (action === 'guided-refresh' && view.detail) {
      await refreshGuidedRecovery(view.detail);
    } else if (action === 'refresh-related-literature' && view.detail) {
      await refreshRelatedLiterature(view.detail);
    } else if (action === 'regenerate-guided-directions' && view.detail) {
      await regenerateGuidedDirections(view.detail);
    } else if (action === 'retry-github-datasets' && view.detail?.guided?.stage === 'choose') {
      await searchGithubDatasets(view.detail, button.dataset.id, true);
    } else if (action === 'add-manual-dataset' && view.detail?.guided?.stage === 'choose') {
      const draft = guidedChoiceDraft(view.detail);
      if (draft.manual.length < datasetSelectionLimit) {
        draft.manual.push({ name: '', source: '' });
        renderGuided(view.detail);
        $(`guided-manual-source-${draft.manual.length - 1}`)?.focus();
      }
    } else if (action === 'remove-manual-dataset' && view.detail?.guided?.stage === 'choose') {
      const draft = guidedChoiceDraft(view.detail);
      draft.manual.splice(Number(button.dataset.id), 1);
      if (!draft.manual.length) draft.manual.push({ name: '', source: '' });
      draft.error = '';
      renderGuided(view.detail);
    } else if (action === 'resolve-github-selection' && view.detail?.guided?.stage === 'choose') {
      const draft = guidedChoiceDraft(view.detail);
      const selected = selectedSuggestions(draft, draft.directionId);
      const available = githubFiles(githubLookupState(view.detail, draft.directionId));
      for (const id of selected) if (!session.features.githubDatasetSuggestions || !available.has(id)) selected.delete(id);
      draft.error = '';
      renderGuided(view.detail);
    } else if (action === 'add-metric' || action === 'add-literature') {
      addEditorRow(button.closest('[data-editor]'), {}, true);
    } else if (action === 'remove-editor-row') {
      const editor = button.closest('[data-editor]');
      button.closest('.editor-row')?.remove();
      editor?.querySelector('[data-action^="add-"]')?.focus();
    } else if (action === 'set-guided-evaluation' && view.detail) {
      openGuidedEvaluation(view.detail);
    } else if (action === 'edit-benchmarks' && view.detail) {
      openBenchmarks(view.detail);
    } else if (action === 'edit-journal' && view.detail) {
      openJournal(view.detail);
    } else if (action === 'edit-profile' && view.detail) {
      const task = await taskForAuthorship(view.detail);
      if (task) openProfile(task);
    } else if (action === 'researcher-directory') {
      setMobileSidebar(false);
      if (button.closest('#account-menu')) {
        closeTopDisclosures();
        $('account-menu-toggle').focus({ preventScroll: true });
      }
      await openResearcherDirectory();
    } else if (action === 'edit-researcher') {
      changeResearcherEdit(button.dataset.id);
    } else if (action === 'cancel-researcher-edit') {
      changeResearcherEdit(null);
    } else if (action === 'delete-researcher') {
      confirmResearcherDeletion(button.dataset.id);
    } else if (action === 'choose-authors' && view.detail) {
      const task = await taskForAuthorship(view.detail);
      if (task) await openAuthors(task);
    } else if (['author-add', 'author-remove', 'author-up', 'author-down'].includes(action)) {
      changeAuthorSelection(action, button.dataset.id);
    } else if (action === 'settings') {
      openSettings();
    } else if (action === 'refresh-gpu-inventory') {
      await refreshGpuInventory();
    } else if (action === 'change-task-gpu' && view.detail) {
      openTaskGpu(view.detail);
    } else if (action === 'decision-chat' && view.detail) {
      openTaskDecisionChat(view.detail, button);
    } else if (action === 'close-decision-chat') {
      closeTaskDecisionChat(true);
    } else if (action === 'decision-chat-progress' && view.detail) {
      const state = decisionChats.get(view.detail.id);
      if (state) await sendDecisionChat(view.detail.id, state, { action: 'status' }, true);
    } else if (action === 'decision-chat-command' && view.detail) {
      const state = decisionChats.get(view.detail.id);
      if (state) await sendDecisionChat(view.detail.id, state, { message: button.dataset.command }, true);
    } else if ((action === 'apply-chat-proposal' || action === 'dismiss-chat-proposal') && view.detail) {
      const state = decisionChats.get(view.detail.id);
      const proposal = guidedList(view.detail.guided?.decisionChat).findLast((message) => message.role === 'assistant'
        && message.actionProposal?.status === 'pending')?.actionProposal;
      if (state && proposal?.id === button.dataset.id) {
        await sendDecisionChat(view.detail.id, state, { action: action === 'apply-chat-proposal' ? 'apply' : 'dismiss',
          proposalId: proposal.id }, true);
      }
    } else if (action === 'analyze-experiment-result' && view.detail) {
      await analyzeExperimentResult(view.detail, button);
    } else if (action === 'review-decision-data-sources' && view.detail) {
      reviewDecisionChatSources(view.detail);
    } else if (action === 'model-path' && view.detail) {
      openModelPath(view.detail, button.dataset.id);
    } else if (['models-lookup', 'models-download', 'models-verify'].includes(action) && view.detail) {
      await interveneExperiment(view.detail, 'models', { action: action.slice(7) });
    } else if (action === 'edit-dataset-sources' && view.detail) {
      openTaskDatasetSources(view.detail);
    } else if (action === 'bind-annotation' && view.detail) {
      openTaskDatasetSources(view.detail, new Map(), button.dataset.id);
    } else if (action === 'edit-execution-plan' && view.detail) {
      openTaskExecutionPlan(view.detail);
    } else if (action === 'refresh-environment-space' && view.detail) {
      await refreshEnvironmentSpace(view.detail);
    } else if (action === 'scan-conda-environments' && view.detail) {
      await changeTaskCondaEnvironment(view.detail);
    } else if (action === 'select-conda-environment' && view.detail) {
      await changeTaskCondaEnvironment(view.detail, button.dataset.id);
    } else if (action === 'copy-server-directory') {
      await copyServerDirectory(button);
    } else if (action === 'archive-task' && view.detail) {
      await changeTaskLifecycle(view.detail, 'archive');
    } else if (action === 'restore-task' && view.detail) {
      await changeTaskLifecycle(view.detail, 'restore');
    } else if (action === 'delete-task' && view.detail) {
      openTaskDeletion(view.detail);
    } else if (action === 'add-ai-service' || action === 'edit-ai-service') {
      openAiServiceEditor(button.dataset.id);
    } else if (action === 'delete-ai-service') {
      openAiServiceDeletion(button.dataset.id);
    } else if (action === 'check-ai-service') {
      await checkAiService(button.dataset.id);
    } else if (action === 'check-github') {
      await checkGithub();
    } else if (action === 'change-task-ai-service' && view.detail) {
      openTaskAiService(view.detail);
    } else if (action === 'close') {
      const dialog = button.closest('dialog');
      const managingTask = dialog?.id === 'task-delete-dialog' && busy.has('task-lifecycle');
      if (!managingTask && !isBusyResearcherDialog(dialog) && !isBusyAiServiceDialog(dialog)
          && !dialog?.querySelector('#experiment-intervention-form[aria-busy="true"], #reproduction-form[aria-busy="true"]')
          && !(dialog?.id === 'task-dialog' && busy.has('create-task'))) dialog?.close();
    } else if (action === 'sidebar') {
      toggleTaskSidebar();
    } else if (action === 'audit-log' && view.detail) {
      openAuditLog(view.detail);
    } else if ((action === 'audit-log-older' || action === 'audit-log-retry') && auditLogState) {
      await loadAuditLog(auditLogState, action === 'audit-log-older');
    } else if (action === 'scroll' && view.current) {
      if (scrollPaused.has(view.current)) scrollPaused.delete(view.current);
      else scrollPaused.add(view.current);
      renderLogs(view.detail);
    } else if (action === 'download') {
      downloadDraft();
    } else if (action === 'demo') {
      button.disabled = true;
      try { await createDemo(); } finally { button.disabled = false; }
    } else if (['decide', 'stop', 'draft', 'package'].includes(action)) {
      await taskAction(action, button.dataset.option);
    }
    if (['select', 'new', 'settings'].includes(action)) setMobileSidebar(false);
  } catch (error) {
    if (session.authenticated) showToast(error.message, true);
  }
});

function handleForm(formId, errorId, submit) {
  $(formId).addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector('[type="submit"]');
    const errorEl = $(errorId);
    errorEl.hidden = true;
    button.disabled = true;
    try { await submit(form, Object.fromEntries(new FormData(form)), event.submitter); }
    catch (error) {
      if (session.authenticated || formId === 'auth-form') {
        if (formId === 'task-form' && error.researchPanel) selectResearchTab(error.researchPanel);
        errorEl.textContent = error.message;
        errorEl.hidden = false;
        errorEl.scrollIntoView({block: 'nearest'});
      }
    }
    finally { button.disabled = false; }
  });
}

handleForm('auth-form', 'auth-error', async (_form, data) => {
  const firstRun = !session.configured;
  const username = data.username.trim();
  const password = data.password;
  if (firstRun && (username.length < 2 || username.length > 40)) throw new Error('用户名需为 2–40 个字符。');
  if (firstRun && password.length < 8) throw new Error('密码至少需要 8 个字符。');
  if (firstRun && password !== data.confirmation) throw new Error('两次输入的密码不一致。');
  const path = firstRun ? '/api/auth/setup' : '/api/auth/login';
  const result = await request(path, { username, password }, false);
  if (!result.authenticated) throw new Error('无法完成登录，请重新检查平台连接。');
  applySession({ configured: true, ...result, username: result.username || username });
});

handleForm('task-delete-form', 'task-delete-error', async (form) => {
  const task = view.tasks.find((entry) => entry.id === form.dataset.taskId);
  if (!task?.canManageLifecycle) throw new Error('当前无法删除该任务，请刷新任务状态后重试。');
  const dialog = form.closest('dialog');
  const controls = form.querySelectorAll('[data-action="close"], input');
  const body = { confirm: true, deleteRemoteProject: $('task-delete-remote').checked,
    expectedProjectPath: form.dataset.projectPath };
  for (const control of controls) control.disabled = true;
  $('task-delete-submit').textContent = body.deleteRemoteProject ? '正在清理服务器目录…' : '正在删除…';
  try {
    if (await changeTaskLifecycle(task, 'delete', body)) dialog.close();
  } finally {
    for (const control of controls) control.disabled = false;
    updateTaskDeletionScope();
  }
});

handleForm('experiment-intervention-form', 'experiment-intervention-error', async (form, data) => {
  const { group, mode, path, taskId, finishedAt } = form.dataset;
  const task = view.detail?.id === taskId ? view.detail : null;
  if (!canInterveneExperiment(task, group)) throw new Error('当前阶段已更新，请刷新后操作。');
  const body = mode === 'baseline-confirm' ? baselineConfirmation(task.guided.baselineReproduction, data, finishedAt)
    : mode === 'baseline-skip' ? { action: 'skip', reason: data.reason.trim() }
    : group === 'baseline' ? { action: 'save', content: data.content } : { action: 'save', files: [{ path, content: data.content }] };
  form.setAttribute('aria-busy', 'true');
  try {
    if (await interveneExperiment(task, group, body)) form.closest('dialog').close();
  } finally {
    form.removeAttribute('aria-busy');
  }
});

$('experiment-intervention-dialog').addEventListener('cancel', (event) => {
  if ($('experiment-intervention-form').getAttribute('aria-busy') === 'true') event.preventDefault();
});

$('experiment-intervention-dialog').addEventListener('close', () => {
  const form = $('experiment-intervention-form');
  form.reset();
  $('experiment-intervention-settings').replaceChildren();
  for (const key of ['taskId', 'group', 'mode', 'path', 'finishedAt']) delete form.dataset[key];
});

$('task-delete-dialog').addEventListener('cancel', (event) => {
  if (busy.has('task-lifecycle')) event.preventDefault();
});

handleForm('task-form', 'task-form-error', async (form, data) => {
  if (busy.has('create-task')) return;
  if (!validateResearchTabFields(form)) return;
  const epoch = authEpoch;
  busy.add('create-task');
  setTaskFormPending(true);
  try {
    const {title, goal, references, context, mode} = data;
    const guided = data.workflow === 'guided';
    const reproduction = data.workflow === 'reproduction';
    const aiServiceId = form.elements.aiServiceId.value;
    const services = availableAiServices();
    if (supportsMultiAiServices() && services.length && !services.some(service => service.id === aiServiceId)) {
      throw researchTabError(new Error('请选择此研究使用的 AI 服务。'), 'research-question');
    }
    let assessment;
    try {
      assessment = guided || reproduction ? { evaluationMode: 'open', metricSpecs: [], literatureBenchmarks: [] }
        : readEvaluationFields(data.evaluationMode, 'metric-editor', 'literature-editor');
    } catch (error) {
      throw researchTabError(error, 'research-evaluation');
    }
    const journal = {
      name: data.journalName.trim(),
      officialUrl: data.journalUrl.trim(),
      articleType: data.journalArticleType.trim(),
    };
    if (!journal.name && (journal.officialUrl || journal.articleType)) throw researchTabError(new Error('请填写目标期刊名称。'), 'research-journal');
    const first = assessment.metricSpecs[0] || assessment.literatureBenchmarks[0];
    const body = {
      title, goal, references: guided || reproduction ? '' : references, context: guided ? data.ideas.trim() : context,
      ...assessment, mode: guided ? 'ssh' : reproduction ? 'local' : mode, journal,
      profile: readProfile(data), budgetMinutes: Number(data.budgetMinutes), command: guided || reproduction || mode === 'demo' ? '' : data.command,
    };
    if (body.mode === 'ssh' && supportsGpuScheduling()) {
      try { body.gpuRequest = readGpuRequest(data.gpuDevice); }
      catch (error) { throw researchTabError(error, 'research-execution'); }
    }
    if (supportsMultiAiServices() && aiServiceId) body.aiServiceId = aiServiceId;
    if (guided) Object.assign(body, await guidedCreateFields(data, epoch));
    if (reproduction) {
      const repo = data.reproductionMode === 'github';
      body.workflow = 'reproduction';
      body.papers = await encodePaperAttachments(epoch);
      body.reproduction = {
        mode: data.reproductionMode,
        repository: repo ? data.reproductionRepository.trim() : '',
        revision: repo ? data.reproductionRevision.trim() : '',
        target: data.reproductionTarget.trim(),
        metric: data.reproductionMetric.trim(),
        direction: data.reproductionDirection,
        tolerance: Number(data.reproductionTolerance),
        minEffect: Number(data.reproductionMinEffect),
      };
      if (data.reproductionReferenceValue !== '') body.reproduction.referenceValue = Number(data.reproductionReferenceValue);
    }
    if (first) Object.assign(body, {metric: first.name || first.metric, metricDirection: first.direction, target: first.target ?? null});
    let result;
    try {
      result = await request('/api/tasks', body, true, guided || reproduction ? 45000 : 0);
    } catch (error) {
      if (!error.timedOut) throw error;
      if (epoch === authEpoch) void refresh();
      throw new Error('文献提交结果暂未确认。任务列表会刷新，请先核对是否已有这项研究。');
    }
    selectCreatedTask(result.id);
    form.closest('dialog').close();
    form.reset();
    resetTaskRows();
    await refresh();
    showToast(guided ? '已提交文献检索与分析' : reproduction ? '复现任务已创建' : '研究已提交');
  } finally {
    if (epoch === authEpoch) {
      busy.delete('create-task');
      setTaskFormPending(false);
    }
  }
});

handleForm('reproduction-form', 'reproduction-error', async (form, data, submitter) => {
  const task = view.detail;
  if (!task?.reproduction || task.id !== form.dataset.taskId) throw new Error('任务状态已变化，请重新打开编辑窗口。');
  if (form.getAttribute('aria-busy') === 'true') return;
  form.setAttribute('aria-busy', 'true');
  $('reproduction-remove').disabled = true;
  try {
    const payload = submitter?.value === 'remove' && form.dataset.actionName === 'evidence'
      ? { action: 'evidence', parameters: guidedList(task.reproduction.parameters).filter(({ id }) => id !== form.dataset.parameterId) }
      : reproductionEditorData(form, data, task.reproduction);
    await changeReproduction(task, payload);
    $('reproduction-dialog').close();
  } finally {
    form.removeAttribute('aria-busy');
    $('reproduction-remove').disabled = false;
  }
});

handleForm('guided-evaluation-form', 'guided-evaluation-error', async (form, data) => {
  const assessment = readEvaluationFields(data.evaluationMode, 'guided-metric-editor', 'guided-literature-editor');
  await requireLiteratureIntake();
  await request(`/api/tasks/${encodeURIComponent(form.dataset.taskId)}/evaluation`, assessment);
  form.closest('dialog').close();
  await refresh();
  showToast('评估标准已更新');
});

handleForm('benchmarks-form', 'benchmarks-form-error', async (form) => {
  const literatureBenchmarks = readEditorRows(form.querySelector('[data-editor]'), true);
  await request(`/api/tasks/${encodeURIComponent(form.dataset.taskId)}/benchmarks`, { literatureBenchmarks });
  form.closest('dialog').close();
  await refresh();
  showToast('文献对照已更新');
});

handleForm('journal-form', 'journal-form-error', async (form, data) => {
  const body = { name: data.name.trim(), officialUrl: data.officialUrl.trim(), articleType: data.articleType.trim() };
  if (!body.name) throw new Error('请填写目标期刊名称。');
  await request(`/api/tasks/${encodeURIComponent(form.dataset.taskId)}/journal`, body);
  form.closest('dialog').close();
  await refresh();
  showToast('已更新期刊，查找状态见目标期刊面板');
});

handleForm('profile-form', 'profile-form-error', async (form, data) => {
  await request(`/api/tasks/${encodeURIComponent(form.dataset.taskId)}/profile`, { profile: readProfile(data) });
  form.closest('dialog').close();
  await refresh();
  showToast('研究与稿件信息已更新');
});

$('researcher-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const state = directoryState;
  if (!state || state.pending) return;
  const form = event.currentTarget;
  const fields = Object.fromEntries(researcherFields.map((key) => [key, form.elements[key].value.trim()]));
  const editingId = state.editingId;
  const errorEl = $('researcher-form-error');
  const path = editingId ? `/api/researchers/${encodeURIComponent(editingId)}/update` : '/api/researchers';
  errorEl.hidden = true;
  state.pending = 'save';
  renderResearcherDirectory();
  try {
    if (!fields.name) throw new Error('请填写研究者姓名。');
    const result = await request(path, fields);
    if (directoryState !== state) return;
    const researcher = result.researcher;
    const id = researcherId(researcher);
    if (!id || (editingId && id !== editingId)) throw new Error('服务返回的研究者记录无效。');
    state.records = state.records.filter((entry) => researcherId(entry) !== id);
    state.records.push(researcher);
    state.error = '';
    populateResearcherForm(null);
    refreshAuthorCandidates(id, researcher);
    showToast(editingId ? '研究者资料已更新' : '研究者已添加');
  } catch (error) {
    if (directoryState !== state) return;
    if (editingId && (error.status === 404 || (error.status === 400 && error.message === '这位研究者已从名录移除，请刷新列表。'))) {
      state.records = state.records.filter((entry) => researcherId(entry) !== editingId);
      populateResearcherForm(null);
      refreshAuthorCandidates(editingId);
    }
    errorEl.textContent = error.message;
    errorEl.hidden = false;
    errorEl.scrollIntoView({block: 'nearest'});
  } finally {
    if (directoryState === state) {
      state.pending = '';
      renderResearcherDirectory();
    }
  }
});

handleForm('researcher-delete-form', 'researcher-delete-error', async (form) => {
  const id = form.dataset.researcherId;
  const state = directoryState;
  if (!id || !state || state.pending) return;
  state.pending = 'delete';
  renderResearcherDirectory();
  try {
    await request(`/api/researchers/${encodeURIComponent(id)}/delete`, {});
    if (directoryState !== state) return;
    state.records = state.records.filter((entry) => researcherId(entry) !== id);
    if (state.editingId === id) populateResearcherForm(null);
    refreshAuthorCandidates(id);
    form.closest('dialog').close();
    showToast('研究者已从库中删除');
  } finally {
    if (directoryState === state) {
      state.pending = '';
      renderResearcherDirectory();
    }
  }
});

handleForm('authors-form', 'authors-form-error', async (form) => {
  const state = authorEditor;
  if (!state) return;
  const noChanges = state.savedCorresponding === state.correspondingId
    && state.savedIds.length === state.ids.length
    && state.savedIds.every((id, index) => id === state.ids[index])
    && !hasEditedAuthorRecords(state);
  if (noChanges) {
    form.closest('dialog').close();
    return;
  }
  state.saving = true;
  renderAuthorEditor();
  try {
    await request(`/api/tasks/${encodeURIComponent(state.taskId)}/authors`, {
      researcherIds: state.ids, correspondingResearcherId: state.correspondingId,
    });
    if (authorEditor === state) form.closest('dialog').close();
    await refresh();
    showToast('作者顺序和通讯作者已保存');
  } finally {
    if (authorEditor === state) {
      state.saving = false;
      renderAuthorEditor();
    }
  }
});

handleForm('settings-form', 'settings-form-error', async (form, data) => {
  data.remotePort = Number(data.remotePort) || 22;
  data.maxParallel = Number(data.maxParallel);
  data.dataPreparationBudgetHours = Number(data.dataPreparationBudgetHours);
  data.modelAutoDownload = form.elements.modelAutoDownload.checked;
  if (supportsGpuScheduling()) data.allowedGpuUuids = sameGpuTarget(form) ? checkedGpuUuids(form) : [];
  if (supportsMultiAiServices()) {
    for (const key of ['aiBaseUrl', 'aiModel', 'apiKey', 'clearApiKey']) delete data[key];
  } else {
    data.clearApiKey = form.elements.clearApiKey.checked;
    if (!data.apiKey) delete data.apiKey;
  }
  data.clearRemotePassword = form.elements.clearRemotePassword.checked;
  if (!data.remotePassword) delete data.remotePassword;
  data.clearGithubToken = form.elements.clearGithubToken.checked;
  if (!data.githubToken?.trim()) delete data.githubToken;
  await request('/api/settings', data);
  form.closest('dialog').close();
  form.reset();
  await refresh();
  showToast('运行设置已保存');
});

handleForm('task-gpu-form', 'task-gpu-error', async (form, data) => {
  const task = view.tasks.find((item) => item.id === form.dataset.taskId);
  if (!task || !canEditTaskGpu(task)) throw new Error('当前实验阶段无法更改计算设备。');
  const gpuRequest = readGpuRequest(data.gpuDevice);
  await request(`/api/tasks/${encodeURIComponent(task.id)}/gpu`, {gpuRequest});
  form.closest('dialog').close();
  await refresh();
  showToast('计算设备已更新');
});

handleForm('ai-service-form', 'ai-service-form-error', async (form, data) => {
  const body = { name: data.name.trim(), aiBaseUrl: data.aiBaseUrl.trim(), aiModel: data.aiModel.trim() };
  if (!body.name || !body.aiBaseUrl || !body.aiModel) throw new Error('请填写服务名称、接口地址和模型名称。');
  if (data.apiKey && form.elements.clearApiKey.checked) throw new Error('请在更换与清除密钥中选择一项。');
  if (data.apiKey) body.apiKey = data.apiKey;
  if (form.elements.clearApiKey.checked) body.clearApiKey = true;
  if (form.elements.makeDefault.checked) body.makeDefault = true;
  await submitAiServiceDialog(form, aiServicePath(form.dataset.serviceId), body, 'AI 服务已保存');
});

handleForm('delete-ai-service-form', 'delete-ai-service-error', async (form) => {
  if (!form.dataset.serviceId) return;
  await submitAiServiceDialog(form, `${aiServicePath(form.dataset.serviceId)}/delete`, {}, 'AI 服务已删除');
});

handleForm('task-ai-service-form', 'task-ai-service-error', async (form, data) => {
  if (!form.dataset.taskId) return;
  if (!availableAiServices().some(service => service.id === data.aiServiceId)) throw new Error('请选择可用的 AI 服务。');
  await submitAiServiceDialog(form, `/api/tasks/${encodeURIComponent(form.dataset.taskId)}/ai-service`,
    { aiServiceId: data.aiServiceId }, '研究的 AI 服务已更新');
});

$('task-form').elements.mode.addEventListener('change', syncMode);
$('task-form').elements.workflow.addEventListener('change', syncResearchWorkflow);
$('task-form').elements.reproductionMode.addEventListener('change', syncReproductionIntake);
$('task-form').elements.evaluationMode.addEventListener('change', syncEvaluationMode);
$('settings-form').addEventListener('input', syncGpuInventoryControls);
$('settings-form').addEventListener('input', syncCodeSpace);
$('code-space-refresh').addEventListener('click', refreshCodeSpace);
$('github-settings').addEventListener('input', () => {
  githubProbe = null;
  const { githubToken, clearGithubToken } = $('settings-form').elements;
  if (clearGithubToken.checked) githubToken.value = '';
  renderGithubSettings();
});
$('guided-evaluation-form').elements.evaluationMode.addEventListener('change', (event) => syncGuidedEvaluationMode(event.target.form));
$('guided-file-picker').addEventListener('change', (event) => {
  addPaperFiles([...event.target.files]);
  event.target.value = '';
});
$('guided-paper-rows').addEventListener('input', () => {
  try { validatePaperIntake(guidedFiles, supplementalPapers().length); intakeError(); }
  catch (error) { intakeError(error.message); }
  renderPaperIntake();
});
const paperDropzone = $('guided-dropzone');
for (const type of ['dragenter', 'dragover', 'dragleave', 'drop']) {
  paperDropzone.addEventListener(type, (event) => {
    const transfer = event.dataTransfer;
    const draggingOut = type === 'dragleave' && paperDragDepth > 0;
    if (!draggingOut && (!transfer || (![...transfer.types].includes('Files') && !transfer.files.length))) return;
    event.preventDefault();
    if (type === 'dragenter') paperDragDepth += 1;
    if (type === 'dragleave') paperDragDepth = Math.max(0, paperDragDepth - 1);
    if (type === 'dragover') transfer.dropEffect = 'copy';
    if (type === 'drop') {
      paperDragDepth = 0;
      addPaperFiles([...transfer.files]);
    }
    paperDropzone.classList.toggle('dragging', paperDragDepth > 0);
  });
}
$('task-dialog').addEventListener('cancel', (event) => {
  if (busy.has('create-task')) event.preventDefault();
});
$('corresponding-researcher').addEventListener('change', (event) => {
  if (authorEditor) authorEditor.correspondingId = event.target.value || null;
});
for (const id of ['researchers-dialog', 'researcher-delete-dialog']) {
  $(id).addEventListener('cancel', (event) => {
    if (isBusyResearcherDialog(event.currentTarget)) event.preventDefault();
  });
}
for (const id of aiServiceDialogIds) {
  const dialog = $(id);
  dialog.addEventListener('cancel', (event) => {
    if (isBusyAiServiceDialog(dialog)) event.preventDefault();
  });
  dialog.addEventListener('close', () => {
    if (dialog.open) return;
    const form = dialog.querySelector('form');
    form.reset();
    delete form.dataset.serviceId;
    delete form.dataset.taskId;
  });
}
$('workspace').addEventListener('change', (event) => {
  const field = event.target;
  if (field.id === 'guided-baseline-paper' && view.detail?.guided?.stage === 'choose') {
    const draft = guidedChoiceDraft(view.detail);
    draft.baselinePaperId = field.value;
    draft.error = '';
    return;
  }
  if (field.name === 'directionId' && field.checked && view.detail?.guided && field.closest('[data-guided-choose]')) {
    const draft = guidedChoiceDraft(view.detail);
    draft.directionId = field.value;
    draft.error = '';
    renderGuided(view.detail);
    return;
  }
  if (field.dataset.githubFile && view.detail?.guided?.stage === 'choose') {
    const draft = guidedChoiceDraft(view.detail);
    if (field.dataset.githubDirection !== draft.directionId) return;
    const selected = selectedSuggestions(draft, draft.directionId);
    if (field.checked) selected.add(field.dataset.githubFile);
    else selected.delete(field.dataset.githubFile);
    updateGuidedSourceSummary(draft);
    return;
  }
  if (event.target.id !== 'metric-series' || !view.detail) return;
  selectedSeries.set(view.detail.id, event.target.value);
  renderChart(view.detail);
});
$('workspace').addEventListener('input', (event) => {
  const field = event.target;
  if (!view.detail?.guided || !field.closest('[data-guided-choose]')) return;
  const draft = guidedChoiceDraft(view.detail);
  if (field.name === 'notes') draft.notes = field.value;
  else if (['source', 'name'].includes(field.dataset.manualField)) {
    const entry = draft.manual[Number(field.dataset.manualIndex)];
    if (!entry) return;
    entry[field.dataset.manualField] = field.value;
    updateGuidedSourceSummary(draft);
  }
});
$('workspace').addEventListener('submit', approveGuidedDirection);
$('reproduction-dialog').addEventListener('cancel', (event) => {
  if ($('reproduction-form').getAttribute('aria-busy') === 'true') event.preventDefault();
});
$('settings-dialog').addEventListener('close', () => {
  githubProbe = null;
  codeSpaceProbe = null;
  $('code-space-status').replaceChildren();
  $('settings-form').reset();
});
$('log-audit-dialog').addEventListener('close', () => {
  if (!$('log-audit-dialog').open) clearAuditLog();
});
setInterval(updateGuidedElapsed, 1000);
window.addEventListener('resize', () => { if (view.detail) drawChart(view.detail); });
sidebarViewport.addEventListener('change', () => setMobileSidebar(false));
try {
  document.body.classList.toggle('sidebar-collapsed', localStorage.getItem(sidebarPreferenceKey) === 'true');
} catch {
  // The default desktop layout is expanded when browser storage is unavailable.
}
syncSidebarToggle();
for (const placeholder of document.querySelectorAll('[data-icon]')) placeholder.innerHTML = svg(placeholder.dataset.icon);
resetTaskRows();
renderSession();
void checkSession();
