/* ==========================================================================
 * GDUTgrabber 桌面界面逻辑（原生 JS，无框架、无构建步骤、无外部依赖）
 *
 * 与后端通过 window.pywebview.api.<method>() 通信；每个方法返回信封：
 *   { ok: true, data: ... } 或 { ok: false, error: { code, message, hint } }
 * 契约见 docs/api-contract.md。
 * ========================================================================== */
(function () {
  'use strict';

  /* ======================================================================
   * 1. 常量
   * ==================================================================== */
  const SEARCH_SIZE = 10;
  const POLL_INTERVAL_MS = 1500;
  const WEEKDAYS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

  const STATUS = {
    idle: { label: '未开始', tone: 'idle' },
    waiting: { label: '等待开始', tone: 'waiting' },
    running: { label: '正在进行', tone: 'running' },
    done: { label: '已完成', tone: 'done' },
    failed: { label: '已停止', tone: 'failed' },
    expired: { label: '已过期', tone: 'expired' }
  };

  const NO_BACKEND_ERROR = {
    code: 'unexpected',
    message: '暂时没有连接到程序后台。',
    hint: '请确认是从 GDUTgrabber 桌面程序打开的窗口；如果一直这样，请关闭窗口后重新打开。'
  };

  const svgOpen = '<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">';
  function icon(paths) { return svgOpen + paths + '</svg>'; }

  const ICON = {
    x: icon('<path d="M6 6l12 12M18 6 6 18"/>'),
    alert: icon('<path d="M12 3.6 2.8 19.2h18.4L12 3.6Z"/><path d="M12 9.5v4.3"/><path d="M12 16.7h.01"/>'),
    check: icon('<circle cx="12" cy="12" r="9"/><path d="m8 12.3 2.7 2.7L16.2 9"/>'),
    info: icon('<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 7.8h.01"/>'),
    up: icon('<path d="m6 14 6-6 6 6"/>'),
    down: icon('<path d="m6 10 6 6 6-6"/>'),
    trash: icon('<path d="M4.5 7h15"/><path d="M9.5 7V4.8h5V7"/><path d="M6.5 7l.8 12.2h9.4L17.5 7"/><path d="M10.2 10.5v5.2M13.8 10.5v5.2"/>'),
    eye: icon('<path d="M2.5 12S6 5.8 12 5.8 21.5 12 21.5 12 18 18.2 12 18.2 2.5 12 2.5 12Z"/><circle cx="12" cy="12" r="2.8"/>'),
    eyeOff: icon('<path d="M4 4l16 16"/><path d="M9.6 5.9A9.7 9.7 0 0 1 12 5.8c6 0 9.5 6.2 9.5 6.2a17 17 0 0 1-3.3 4"/><path d="M6.2 7.4A16.4 16.4 0 0 0 2.5 12S6 18.2 12 18.2c1.3 0 2.5-.3 3.6-.7"/><path d="M10.2 10.3a2.8 2.8 0 0 0 3.6 3.6"/>'),
    external: icon('<path d="M13 5h6v6"/><path d="M19 5l-8 8"/><path d="M11 7H6.5A1.5 1.5 0 0 0 5 8.5v9A1.5 1.5 0 0 0 6.5 19h9a1.5 1.5 0 0 0 1.5-1.5V13"/>'),
    link: icon('<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1.2 1.2"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1.2-1.2"/>'),
    folder: icon('<path d="M3.5 7.2A1.7 1.7 0 0 1 5.2 5.5h4l1.8 2h7.8a1.7 1.7 0 0 1 1.7 1.7v8.1a1.7 1.7 0 0 1-1.7 1.7H5.2a1.7 1.7 0 0 1-1.7-1.7V7.2Z"/>'),
    lock: icon('<rect x="5" y="10.5" width="14" height="9.5" rx="2"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/><path d="M12 14.3v2.4"/>'),
    shield: icon('<path d="M12 3.5 19 6v5.5c0 4.4-2.9 7.6-7 9-4.1-1.4-7-4.6-7-9V6l7-2.5Z"/><path d="m9 12 2.2 2.2L15.2 10"/>'),
    sparkle: icon('<path d="M12 3.5l1.7 4.6 4.6 1.7-4.6 1.7L12 16.1l-1.7-4.6-4.6-1.7 4.6-1.7L12 3.5Z"/>')
  };

  /* ======================================================================
   * 2. 全局状态
   * ==================================================================== */
  const state = {
    booted: false,
    booting: false,
    apiStarted: false,
    apiPollTimer: null,
    version: '',
    platform: '',
    accounts: [],
    lastUsername: null,
    currentUsername: null,
    selected: {},                 // username -> Course[]
    saveState: new Map(),         // username -> { confirmed, running, dirty }
    search: createSearchState(null),
    tasks: [],
    guideEnabled: true,
    keyring: { available: false, backend: '' },
    step: 1,
    settings: { priorityMode: true, retry: true, delay: 0.5, delayValid: true },
    startAt: null,
    addingAccount: false,
    inlineSubmitting: false,
    addFormOpen: false,
    creating: false,
    createError: null,
    taskActions: new Map(),       // taskId -> 'start' | 'stop' | 'delete'
    taskStatusMemo: new Map(),    // taskId -> 上次看到的状态
    tasksInitialized: false,
    tasksError: null,
    restartingTasks: false,
    tasksQueued: false,
    guidePending: false,
    lastFocused: null,            // 最近获得焦点的页面元素（用于禁用按钮后弹窗关闭时还原焦点）
    pendingTaskFocus: null,       // 任务卡重建后暂时失去的焦点，动作完成重新启用后还原
    timers: { tick: null, poll: null, newTask: null }
  };

  /* ======================================================================
   * 3. 通用小工具
   * ==================================================================== */
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  function esc(value) {
    return String(value === undefined || value === null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function pad2(n) { return n < 10 ? '0' + n : String(n); }

  function prefersReducedMotion() {
    try { return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches); } catch (_) { return false; }
  }

  function cloneCourses(list) {
    return (Array.isArray(list) ? list : []).map(function (c) { return Object.assign({}, c); });
  }

  function normalizeCourse(raw) {
    const src = raw && typeof raw === 'object' ? raw : {};
    return {
      id: Number(src.id),
      name: src.name === undefined || src.name === null ? '' : String(src.name),
      teacher: src.teacher === undefined || src.teacher === null ? '' : String(src.teacher),
      category: src.category === undefined || src.category === null ? '' : String(src.category),
      chosen: Number.isFinite(Number(src.chosen)) ? Number(src.chosen) : 0,
      limit: Number.isFinite(Number(src.limit)) ? Number(src.limit) : 0,
      source: Number.isFinite(Number(src.source)) ? Number(src.source) : 0,
      note: src.note === undefined || src.note === null ? '' : String(src.note)
    };
  }

  function normalizeTask(raw) {
    const src = raw && typeof raw === 'object' ? raw : {};
    const cfg = src.config && typeof src.config === 'object' ? src.config : {};
    return {
      id: src.id === undefined || src.id === null ? '' : String(src.id),
      username: src.username === undefined || src.username === null ? '' : String(src.username),
      courses: Array.isArray(src.courses) ? src.courses.filter(function (c) { return c && typeof c === 'object'; }).map(normalizeCourse) : [],
      config: {
        start_at: typeof cfg.start_at === 'string' ? cfg.start_at : '',
        delay_seconds: Number.isFinite(Number(cfg.delay_seconds)) ? Number(cfg.delay_seconds) : 0.5,
        retry: !!cfg.retry,
        priority_mode: !!cfg.priority_mode
      },
      created_at: typeof src.created_at === 'string' ? src.created_at : '',
      armed: !!src.armed,
      status: Object.prototype.hasOwnProperty.call(STATUS, src.status) ? src.status : 'idle',
      message: src.message === undefined || src.message === null ? '' : String(src.message),
      outcomes: Array.isArray(src.outcomes) ? src.outcomes.filter(function (o) { return o && typeof o === 'object'; }) : [],
      pending: Array.isArray(src.pending)
        ? src.pending.map(function (x) { return Number(x); }).filter(function (x) { return Number.isFinite(x); })
        : []
    };
  }

  function courseLabel(course) {
    const c = course && typeof course === 'object' ? course : {};
    const name = String(c.name || '').trim() || '未命名课程';
    const teacher = String(c.teacher || '').trim();
    return teacher ? name + ' · ' + teacher : name;
  }

  function avatarChar(username) {
    const s = String(username || '').trim();
    if (!s) return '学';
    const chars = Array.from(s);
    return chars.slice(-2).join('').toUpperCase();
  }

  function trimNumber(n) {
    const v = Math.round(Number(n) * 100) / 100;
    return Number.isFinite(v) ? String(v) : '0.5';
  }

  function formatDelay(seconds) {
    const n = Number(seconds);
    return (Number.isFinite(n) ? trimNumber(n) : '0.5') + ' 秒';
  }

  /* ---------- 时间 ---------- */
  function defaultStartTime() {
    const target = Date.now() + 5 * 60 * 1000;
    const d = new Date(target);
    d.setSeconds(0, 0);
    if (d.getTime() < target) d.setMinutes(d.getMinutes() + 1);
    return d;
  }

  function toLocalInputValue(date) {
    return date.getFullYear() + '-' + pad2(date.getMonth() + 1) + '-' + pad2(date.getDate()) +
      'T' + pad2(date.getHours()) + ':' + pad2(date.getMinutes()) + ':' + pad2(date.getSeconds());
  }

  function parseLocalInputValue(value) {
    const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?/.exec(String(value || ''));
    if (!m) return null;
    const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), Number(m[4]), Number(m[5]), Number(m[6] || '0'), 0);
    if (isNaN(d.getTime())) return null;
    if (d.getFullYear() !== Number(m[1]) || d.getMonth() !== Number(m[2]) - 1 || d.getDate() !== Number(m[3])) return null;
    return d;
  }

  function formatDateTimeShort(date, forceYear) {
    if (!(date instanceof Date) || isNaN(date.getTime())) return '';
    const now = new Date();
    const showYear = forceYear === true || date.getFullYear() !== now.getFullYear();
    return (showYear ? date.getFullYear() + ' 年 ' : '') + (date.getMonth() + 1) + ' 月 ' + date.getDate() +
      ' 日（' + WEEKDAYS[date.getDay()] + '）' + pad2(date.getHours()) + ':' + pad2(date.getMinutes());
  }

  function formatRemaining(ms) {
    if (!(ms > 0)) return '';
    const total = Math.ceil(ms / 1000);
    const days = Math.floor(total / 86400);
    const hours = Math.floor((total % 86400) / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const seconds = total % 60;
    if (days > 0) return hours > 0 ? days + ' 天 ' + hours + ' 小时' : days + ' 天';
    if (hours > 0) return minutes > 0 ? hours + ' 小时 ' + minutes + ' 分' : hours + ' 小时';
    if (minutes > 0) return seconds > 0 ? minutes + ' 分 ' + seconds + ' 秒' : minutes + ' 分';
    return Math.max(seconds, 1) + ' 秒';
  }

  /* ---------- 错误 ---------- */
  function normalizeError(error) {
    const e = error && typeof error === 'object' ? error : {};
    const message = typeof e.message === 'string' && e.message.trim() ? e.message : '操作没有成功。';
    const hint = typeof e.hint === 'string' ? e.hint : '';
    const code = typeof e.code === 'string' && e.code ? e.code : 'unexpected';
    return { code: code, message: message, hint: hint };
  }

  function isRetryable(code) {
    return code === 'network_error' || code === 'proxy_error' || code === 'unexpected';
  }

  function unexpectedError(message) {
    return {
      code: 'unexpected',
      message: message || '操作没有完成。',
      hint: '可以再试一次；如果仍然失败，请到“关于”里打开日志目录查看记录。'
    };
  }

  function errorSignature(error) {
    const e = normalizeError(error);
    return [e.code, e.message, e.hint].join('|');
  }

  function errorBodyHtml(error, withRetry) {
    const e = normalizeError(error);
    return '<div class="error-body">' +
      '<span class="error-icon" aria-hidden="true">' + ICON.alert + '</span>' +
      '<div class="error-text">' +
        '<p class="error-message">' + esc(e.message) + '</p>' +
        (e.hint ? '<p class="error-hint">' + esc(e.hint) + '</p>' : '') +
      '</div>' +
      (withRetry ? '<button type="button" class="btn secondary sm error-retry" data-error-retry>重试</button>' : '') +
      '</div>';
  }

  /** 在页内提示区展示错误（同时展示 message 与 hint），并按需绑定“重试”。 */
  function showErrorInto(el, error, retryFn) {
    if (!el) return;
    const e = normalizeError(error);
    const withRetry = typeof retryFn === 'function';
    el.innerHTML = errorBodyHtml(e, withRetry);
    el.hidden = false;
    el.dataset.sig = errorSignature(e) + (withRetry ? '|r' : '');
    if (withRetry) {
      const btn = el.querySelector('[data-error-retry]');
      if (btn) btn.addEventListener('click', function () { retryFn(); });
    }
  }

  function hideInlineError(el) {
    if (!el) return;
    if (!el.hidden) el.hidden = true;
    if (el.innerHTML) el.innerHTML = '';
    el.dataset.sig = '';
  }

  /* ---------- Toast ---------- */
  function showToast(opts) {
    opts = opts || {};
    const root = $('#toastRoot');
    if (!root) return function () {};
    const kind = opts.kind === 'success' || opts.kind === 'error' ? opts.kind : 'info';
    const node = document.createElement('div');
    node.className = 'toast toast-' + kind;
    node.setAttribute('role', kind === 'error' ? 'alert' : 'status');
    const iconHtml = kind === 'success' ? ICON.check : (kind === 'error' ? ICON.alert : ICON.info);
    let html = '<span class="toast-icon" aria-hidden="true">' + iconHtml + '</span><div class="toast-body">';
    if (opts.message) html += '<p class="toast-message">' + esc(opts.message) + '</p>';
    if (opts.hint) html += '<p class="toast-hint">' + esc(opts.hint) + '</p>';
    html += '</div>';
    if (opts.action && opts.action.label && typeof opts.action.onClick === 'function') {
      html += '<button type="button" class="btn ghost sm toast-action">' + esc(opts.action.label) + '</button>';
    }
    html += '<button type="button" class="toast-close" aria-label="关闭这条提示">' + ICON.x + '</button>';
    node.innerHTML = html;

    while (root.children.length >= 4) root.removeChild(root.firstElementChild);
    root.appendChild(node);

    const duration = typeof opts.duration === 'number' ? opts.duration : (kind === 'error' ? 9000 : 4500);
    let removed = false;
    let timer = null;
    let remaining = duration;
    let startedAt = Date.now();

    function remove() {
      if (removed) return;
      removed = true;
      if (timer !== null) { clearTimeout(timer); timer = null; }
      node.classList.add('is-leaving');
      setTimeout(function () { if (node.parentNode) node.parentNode.removeChild(node); }, prefersReducedMotion() ? 0 : 170);
    }
    function pause() {
      if (removed || timer === null) return;
      clearTimeout(timer);
      timer = null;
      remaining = Math.max(0, remaining - (Date.now() - startedAt));
    }
    function resume() {
      if (removed || timer !== null) return;
      if (remaining <= 0) { remove(); return; }
      startedAt = Date.now();
      timer = setTimeout(remove, remaining);
    }
    startedAt = Date.now();
    timer = setTimeout(remove, remaining);
    node.addEventListener('mouseenter', pause);
    node.addEventListener('mouseleave', resume);
    node.addEventListener('focusin', pause);
    node.addEventListener('focusout', function (e) { if (!node.contains(e.relatedTarget)) resume(); });

    const closeBtn = node.querySelector('.toast-close');
    if (closeBtn) closeBtn.addEventListener('click', remove);
    const actionBtn = node.querySelector('.toast-action');
    if (actionBtn) {
      actionBtn.addEventListener('click', function () {
        remove();
        try { opts.action.onClick(); } catch (err) { console.error('[GDUTgrabber] 提示中的操作失败', err); }
      });
    }
    return remove;
  }

  function toastApiError(error, prefix) {
    const e = normalizeError(error);
    showToast({ kind: 'error', message: prefix ? prefix + '：' + e.message : e.message, hint: e.hint });
  }

  /* ---------- API 调用 ---------- */
  async function call(method) {
    const api = window.pywebview && window.pywebview.api;
    if (!api || typeof api[method] !== 'function') {
      return { ok: false, error: { code: NO_BACKEND_ERROR.code, message: NO_BACKEND_ERROR.message, hint: NO_BACKEND_ERROR.hint } };
    }
    const args = Array.prototype.slice.call(arguments, 1);
    let res;
    try {
      res = await api[method].apply(api, args);
    } catch (err) {
      console.error('[GDUTgrabber] 调用后端方法 ' + method + ' 时出错', err);
      return {
        ok: false,
        error: {
          code: 'unexpected',
          message: '和程序后台通信时出了问题。',
          hint: '请再试一次；如果仍然失败，请到“关于”里打开日志目录查看记录，或关闭窗口后重新打开本程序。'
        }
      };
    }
    if (typeof res === 'string') {
      try { res = JSON.parse(res); } catch (_) { /* 保留原值，下面会按无法识别处理 */ }
    }
    if (res && typeof res === 'object' && res.ok === true) return res;
    if (res && typeof res === 'object' && res.ok === false) {
      return { ok: false, error: normalizeError(res.error || {}) };
    }
    console.error('[GDUTgrabber] 后端方法 ' + method + ' 返回了无法识别的内容', res);
    return {
      ok: false,
      error: {
        code: 'unexpected',
        message: '程序返回了无法识别的内容。',
        hint: '请重试；如果仍然失败，请到“关于”里打开日志目录查看记录。'
      }
    };
  }

  /* ======================================================================
   * 4. 弹窗基础（支持叠放：例如在课程详情上再弹密码框）
   * ==================================================================== */
  const modalStack = [];
  let modalSeq = 0;

  function nextId(prefix) {
    modalSeq += 1;
    return prefix + '-' + modalSeq;
  }

  function topModal() {
    return modalStack.length ? modalStack[modalStack.length - 1] : null;
  }

  function setModalBackground() {
    const anyOpen = modalStack.length > 0;
    const app = $('#app');
    document.body.classList.toggle('modal-open', anyOpen);
    if (app) {
      if (anyOpen) app.setAttribute('aria-hidden', 'true'); else app.removeAttribute('aria-hidden');
      if ('inert' in app) app.inert = anyOpen;
    }
    modalStack.forEach(function (entry, index) {
      const isTop = index === modalStack.length - 1;
      entry.layer.classList.toggle('is-top', isTop);
      if ('inert' in entry.layer) entry.layer.inert = !isTop;
      if (isTop) entry.layer.removeAttribute('aria-hidden'); else entry.layer.setAttribute('aria-hidden', 'true');
    });
  }

  function openModal(opts) {
    const root = $('#modalRoot');
    if (!root) return null;
    const prevTop = topModal();
    const focusedNow = document.activeElement && document.activeElement !== document.body ? document.activeElement : null;
    // 没有活动元素时：嵌套弹窗回到下层弹窗，否则回到最近聚焦过的页面元素
    const opener = focusedNow ||
      (prevTop ? (prevTop.lastFocus || prevTop.card) : (state.lastFocused && state.lastFocused.isConnected ? state.lastFocused : null));
    const entry = {
      type: opts.type || 'generic',
      opts: opts,
      canClose: typeof opts.canClose === 'function' ? opts.canClose : function () { return true; },
      opener: opener,
      lastFocus: null
    };
    const layer = document.createElement('div');
    layer.className = 'modal-layer';
    const backdrop = document.createElement('div');
    backdrop.className = 'modal-backdrop';
    const card = document.createElement('div');
    card.className = 'modal-card' + (opts.className ? ' ' + opts.className : '');
    card.setAttribute('role', 'dialog');
    card.setAttribute('aria-modal', 'true');
    card.setAttribute('tabindex', '-1');
    if (opts.labelledBy) card.setAttribute('aria-labelledby', opts.labelledBy);
    else if (opts.label) card.setAttribute('aria-label', opts.label);
    card.innerHTML = opts.html || '';
    layer.appendChild(backdrop);
    layer.appendChild(card);

    if (prevTop) prevTop.lastFocus = focusedNow || prevTop.lastFocus;
    entry.layer = layer;
    entry.card = card;
    entry.backdrop = backdrop;
    modalStack.push(entry);
    root.appendChild(layer);
    root.hidden = false;
    setModalBackground();

    backdrop.addEventListener('click', function () {
      if (topModal() !== entry) return;
      if (opts.backdropClose === false) return;
      if (!entry.canClose()) return;
      closeModal(entry, 'backdrop');
    });

    let target = null;
    try {
      if (typeof opts.initialFocus === 'function') target = opts.initialFocus(card);
      else if (typeof opts.initialFocus === 'string') target = card.querySelector(opts.initialFocus);
    } catch (_) { target = null; }
    try { (target || card).focus({ preventScroll: true }); } catch (_) { /* 忽略聚焦失败 */ }

    entry.close = function (reason) { closeModal(entry, reason || 'dismiss'); };
    if (typeof opts.onMount === 'function') {
      try { opts.onMount(card, entry.close, entry); } catch (err) { console.error('[GDUTgrabber] 弹窗初始化失败', err); }
    }
    return entry;
  }

  function closeModal(entry, reason) {
    const index = modalStack.indexOf(entry);
    if (index === -1) return;
    const wasTop = index === modalStack.length - 1;
    if (wasTop && entry.card.contains(document.activeElement)) entry.lastFocus = document.activeElement;
    modalStack.splice(index, 1);
    if (entry.layer.parentNode) entry.layer.parentNode.removeChild(entry.layer);
    if (!modalStack.length) {
      const root = $('#modalRoot');
      if (root) root.hidden = true;
    }
    setModalBackground();

    if (wasTop) {
      const prevTop = topModal();
      let target = null;
      if (entry.opener && entry.opener.isConnected) target = entry.opener;
      if (!target && prevTop) target = prevTop.lastFocus && prevTop.card.contains(prevTop.lastFocus) ? prevTop.lastFocus : prevTop.card;
      if (target && typeof target.focus === 'function') {
        try { target.focus({ preventScroll: true }); } catch (_) { /* 忽略聚焦失败 */ }
      }
      // 触发操作的按钮可能仍在等待而处于禁用状态：等它重新可用后再还回焦点
      if (!modalStack.length && entry.opener && entry.opener.isConnected && document.activeElement !== entry.opener) {
        const opener = entry.opener;
        [0, 140, 360].forEach(function (delay) {
          setTimeout(function () {
            if (modalStack.length) return;
            const ae = document.activeElement;
            if (ae && ae !== document.body) return;
            if (!opener.isConnected || opener.disabled) return;
            try { opener.focus({ preventScroll: true }); } catch (_) { /* 忽略 */ }
          }, delay);
        });
      }
    }
    if (typeof entry.opts.onClose === 'function') {
      try { entry.opts.onClose(reason || 'dismiss'); } catch (err) { console.error('[GDUTgrabber] 弹窗关闭回调失败', err); }
    }
  }

  function getFocusable(root) {
    const selector = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])';
    return Array.prototype.slice.call(root.querySelectorAll(selector)).filter(function (el) {
      if (el.hidden) return false;
      if (el.getClientRects().length === 0) return false;
      return true;
    });
  }

  function onGlobalKeydown(e) {
    const top = topModal();
    if (!top) return;
    if (e.key === 'Escape' || e.key === 'Esc') {
      if (!top.canClose()) return;
      e.preventDefault();
      e.stopPropagation();
      closeModal(top, 'escape');
      return;
    }
    if (e.key === 'Tab') {
      const focusables = getFocusable(top.card);
      if (!focusables.length) {
        e.preventDefault();
        try { top.card.focus({ preventScroll: true }); } catch (_) { /* 忽略 */ }
        return;
      }
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = document.activeElement;
      if (e.shiftKey) {
        if (active === first || !top.card.contains(active)) {
          e.preventDefault();
          try { last.focus({ preventScroll: true }); } catch (_) { /* 忽略 */ }
        }
      } else if (active === last || !top.card.contains(active)) {
        e.preventDefault();
        try { first.focus({ preventScroll: true }); } catch (_) { /* 忽略 */ }
      }
    }
  }

  /* ======================================================================
   * 5. 启动：等待 pywebviewready → bootstrap
   * ==================================================================== */
  function showBootError(error) {
    const e = normalizeError(error);
    const screen = $('#bootScreen');
    const box = $('#bootError');
    const ws = $('#workspace');
    if (screen) screen.hidden = true;
    if (ws) ws.hidden = true;
    if (box) box.hidden = false;
    const msg = $('#bootErrorMessage');
    const hint = $('#bootErrorHint');
    if (msg) msg.textContent = e.message;
    if (hint) {
      hint.textContent = e.hint || '';
      hint.hidden = !e.hint;
    }
  }

  async function boot() {
    if (state.booting) return;
    state.booting = true;
    const screen = $('#bootScreen');
    const box = $('#bootError');
    if (screen) screen.hidden = false;
    if (box) box.hidden = true;
    let res;
    try { res = await call('bootstrap'); }
    finally { state.booting = false; }
    if (!res.ok) { showBootError(res.error); return; }
    const data = res.data;
    if (!data || typeof data !== 'object' || Array.isArray(data)) {
      showBootError({
        code: 'unexpected',
        message: '程序返回的数据不完整，无法打开界面。',
        hint: '请关闭窗口后重新打开本程序；如果仍然出现，请把日志目录里的文件发给维护者。'
      });
      return;
    }
    try {
      applyBootstrap(data);
    } catch (err) {
      console.error('[GDUTgrabber] 初始化界面失败', err);
      showBootError({
        code: 'unexpected',
        message: '初始化界面时出错了。',
        hint: '请关闭窗口后重新打开本程序；如果仍然出现，请到日志目录查看记录。'
      });
    }
  }

  function handleApiReady() {
    if (state.apiStarted) return;
    state.apiStarted = true;
    if (state.apiPollTimer) {
      clearInterval(state.apiPollTimer);
      state.apiPollTimer = null;
    }
    void boot();
  }

  function watchForApi() {
    if (window.pywebview && window.pywebview.api) { handleApiReady(); return; }
    window.addEventListener('pywebviewready', handleApiReady, { once: true });
    let waited = 0;
    state.apiPollTimer = setInterval(function () {
      waited += 250;
      if (window.pywebview && window.pywebview.api) { handleApiReady(); return; }
      if (waited >= 12000) {
        clearInterval(state.apiPollTimer);
        state.apiPollTimer = null;
        if (!state.apiStarted) showBootError(NO_BACKEND_ERROR);
      }
    }, 250);
  }

  function decideInitialStep() {
    const acc = currentAccount();
    if (!acc) return 1;
    if (!selectedList().length) return 2;
    if (state.tasks.length > 0) return 4;
    return 3;
  }

  function hideAllStaticErrors() {
    ['addError', 'inlinePasswordError', 'createError', 'tasksError', 'searchError'].forEach(function (id) {
      hideInlineError(document.getElementById(id));
    });
  }

  function applyBootstrap(data) {
    state.version = typeof data.version === 'string' ? data.version : '';
    state.platform = typeof data.platform === 'string' ? data.platform : '';
    state.lastUsername = data.last_username ? String(data.last_username) : null;

    const accounts = Array.isArray(data.accounts) ? data.accounts : [];
    state.accounts = [];
    accounts.forEach(function (a) {
      if (!a || typeof a !== 'object' || a.username === undefined || a.username === null) return;
      const username = String(a.username);
      if (!username || findAccount(username)) return;
      state.accounts.push({ username: username, has_password: !!a.has_password });
    });

    state.selected = {};
    const selected = data.selected_courses && typeof data.selected_courses === 'object' && !Array.isArray(data.selected_courses) ? data.selected_courses : {};
    Object.keys(selected).forEach(function (username) {
      const list = Array.isArray(selected[username]) ? selected[username] : [];
      state.selected[username] = list.filter(function (c) { return c && typeof c === 'object'; }).map(normalizeCourse);
    });
    state.accounts.forEach(function (a) {
      if (!Array.isArray(state.selected[a.username])) state.selected[a.username] = [];
    });

    state.tasks = Array.isArray(data.tasks)
      ? data.tasks.filter(function (t) { return t && typeof t === 'object' && t.id !== undefined && t.id !== null && String(t.id) !== ''; }).map(normalizeTask)
      : [];
    state.guideEnabled = data.guide_enabled !== false;
    const kr = data.keyring && typeof data.keyring === 'object' ? data.keyring : {};
    state.keyring = { available: !!kr.available, backend: typeof kr.backend === 'string' ? kr.backend : '' };
    state.currentUsername = state.lastUsername && findAccount(state.lastUsername)
      ? state.lastUsername
      : (state.accounts[0] ? state.accounts[0].username : null);

    state.saveState = new Map();
    state.taskActions = new Map();
    state.taskStatusMemo = new Map();
    state.tasksInitialized = false;
    state.tasksError = null;
    state.tasksQueued = false;
    state.restartingTasks = false;
    state.creating = false;
    state.createError = null;
    state.addingAccount = false;
    state.inlineSubmitting = false;
    state.guidePending = false;
    state.lastFocused = null;
    state.pendingTaskFocus = null;
    state.search = createSearchState(state.currentUsername);
    state.step = decideInitialStep();
    state.settings = { priorityMode: true, retry: true, delay: 0.5, delayValid: true };
    state.startAt = defaultStartTime();
    state.addFormOpen = state.accounts.length === 0;

    // 复位静态表单
    const searchInput = $('#searchInput');
    if (searchInput) searchInput.value = '';
    const addForm = $('#addForm');
    if (addForm) addForm.reset();
    const inlineForm = $('#inlinePasswordForm');
    if (inlineForm) inlineForm.reset();
    const priority = $('#priorityMode');
    if (priority) priority.checked = true;
    const retryMode = $('#retryMode');
    if (retryMode) retryMode.checked = true;
    const delayInput = $('#delayInput');
    if (delayInput) delayInput.value = '0.5';
    const delayError = $('#delayError');
    if (delayError) { delayError.hidden = true; delayError.textContent = ''; }
    const startInput = $('#startAtInput');
    if (startInput) startInput.value = toLocalInputValue(state.startAt);
    hideAllStaticErrors();
    const addNote = $('#addRememberNote');
    if (addNote) addNote.textContent = rememberNoteText();
    const inlineNote = $('#inlineRememberNote');
    if (inlineNote) inlineNote.textContent = rememberNoteText();
    applyRememberDefaults($('#addRemember'));
    const inlineWrap = $('#inlinePasswordWrap');
    if (inlineWrap) inlineWrap.dataset.username = '';

    // 显示界面
    const screen = $('#bootScreen');
    if (screen) screen.hidden = true;
    const box = $('#bootError');
    if (box) box.hidden = true;
    const ws = $('#workspace');
    if (ws) ws.hidden = false;
    state.booted = true;

    setAddFormOpen(state.addFormOpen, { focus: false });
    applyGuide();
    renderAccounts();
    renderInlinePassword();
    renderSelected();
    renderAdvancedRecap();
    renderSummary();
    renderTimePreview();
    renderSummaryTime();
    renderTasks();
    updateCreateState();
    updateStepBadge();
    goStep(state.step, { skipValidation: true, scroll: false });
    startTaskPolling();
    startTicker();

    // 第一次加载不弹“任务完成”通知，只记录当前状态
    state.taskStatusMemo.clear();
    state.tasks.forEach(function (t) { state.taskStatusMemo.set(t.id, t.status); });
    state.tasksInitialized = true;
  }

  /* ======================================================================
   * 6. 步骤导航
   * ==================================================================== */
  function checkStepAccess(step) {
    const acc = currentAccount();
    if (step === 1) return { ok: true };
    if (!acc) return { ok: false, message: '还没有登录账号，请先在第 1 步添加并登录账号。' };
    if (step === 2) return { ok: true };
    if (!selectedList().length) {
      return {
        ok: false,
        message: '抢课清单还是空的，请先在第 2 步加入至少一门课程。',
        hint: '在搜索结果里点“加入清单”，课程就会出现在抢课清单里。'
      };
    }
    return { ok: true };
  }

  function requestStep(step, opts) {
    const n = Number(step) || 1;
    const check = checkStepAccess(n);
    if (!check.ok) {
      showToast({ kind: 'info', message: check.message, hint: check.hint || '' });
      return false;
    }
    return goStep(n, opts);
  }

  function goStep(n, opts) {
    opts = opts || {};
    const step = Math.min(4, Math.max(1, Number(n) || 1));
    if (!opts.skipValidation) {
      const check = checkStepAccess(step);
      if (!check.ok) {
        showToast({ kind: 'info', message: check.message, hint: check.hint || '' });
        return false;
      }
    }
    const prev = state.step;
    state.step = step;
    for (let i = 1; i <= 4; i += 1) {
      const panel = document.getElementById('panel-' + i);
      if (panel) panel.hidden = i !== step;
    }
    $$('.step-btn').forEach(function (btn) {
      const s = Number(btn.dataset.step);
      const current = s === step;
      btn.classList.toggle('is-current', current);
      btn.classList.toggle('is-done', !current && s < step);
      if (current) btn.setAttribute('aria-current', 'step'); else btn.removeAttribute('aria-current');
    });
    if (step === 2) ensureSearchLoaded();
    if (step === 3) renderTimePreview();
    if (step === 4) renderSummary();
    renderSummaryTime();
    updateCreateState();
    if (opts.scroll !== false && prev !== step) scrollToWorkspaceTop();
    if (opts.focusPanel) {
      const title = document.querySelector('#panel-' + step + ' .step-title');
      if (title) { try { title.focus({ preventScroll: true }); } catch (_) { /* 忽略 */ } }
    }
    return true;
  }

  function scrollToWorkspaceTop() {
    const nav = $('#stepperNav');
    const top = nav ? Math.max(0, nav.getBoundingClientRect().top + window.scrollY - 72) : 0;
    try { window.scrollTo({ top: top, behavior: prefersReducedMotion() ? 'auto' : 'smooth' }); }
    catch (_) { window.scrollTo(0, top); }
  }

  /* ======================================================================
   * 7. 引导开关
   * ==================================================================== */
  function applyGuide() {
    const banner = $('#guideBanner');
    const wasInsideBanner = !!(banner && banner.contains(document.activeElement));
    document.body.classList.toggle('guide-off', !state.guideEnabled);
    const btn = $('#btnGuide');
    const text = $('#btnGuideText');
    if (text) text.textContent = state.guideEnabled ? '隐藏引导' : '显示引导';
    if (btn) {
      btn.title = state.guideEnabled ? '隐藏界面上的新手说明' : '重新显示界面上的新手说明';
      btn.disabled = state.guidePending;
    }
    const dismiss = $('#dismissGuideBtn');
    if (dismiss) dismiss.disabled = state.guidePending;
    if (!state.guideEnabled && wasInsideBanner && btn) {
      const active = document.activeElement;
      if (!active || active === document.body || !active.isConnected) {
        try { btn.focus({ preventScroll: true }); } catch (_) { /* 忽略 */ }
      }
    }
  }

  async function toggleGuide() {
    if (state.guidePending || !state.booted) return;
    const next = !state.guideEnabled;
    state.guidePending = true;
    applyGuide();
    let res;
    try { res = await call('set_guide_enabled', next); }
    finally { state.guidePending = false; }
    if (!res.ok) {
      applyGuide();
      toastApiError(res.error, '切换引导显示没有成功');
      return;
    }
    state.guideEnabled = typeof res.data === 'boolean' ? res.data : next;
    applyGuide();
  }

  /* ======================================================================
   * 8. 账号
   * ==================================================================== */
  function findAccount(username) {
    return state.accounts.find(function (a) { return a.username === username; }) || null;
  }

  function currentAccount() {
    return state.currentUsername ? findAccount(state.currentUsername) : null;
  }

  function selectedList(username) {
    const u = username === undefined ? state.currentUsername : username;
    if (!u) return [];
    const list = state.selected[u];
    return Array.isArray(list) ? list : [];
  }

  function createSearchState(username) {
    return {
      username: username || null,
      keyword: '',
      page: 0,
      size: SEARCH_SIZE,
      results: [],
      hasMore: false,
      loaded: false,
      loading: false,
      loadingMore: false,
      error: null,
      errorContext: null,
      seq: 0
    };
  }

  function rememberNoteText() {
    if (state.keyring.available) {
      return '勾选后，密码会保存到系统凭据保险箱；不勾选则只在本次运行中保留，关闭程序后需要重新输入。';
    }
    return '这台电脑上没有可用的密码保险箱，密码只在本次打开期间有效，关闭程序后需要重新输入。';
  }

  function applyRememberDefaults(cb) {
    if (!cb) return;
    cb.disabled = !state.keyring.available;
    cb.checked = !!state.keyring.available;
  }

  function renderAccounts() {
    const listEl = $('#accountList');
    const countEl = $('#accountCountText');
    const emptyEl = $('#noAccountHint');
    if (!listEl) return;
    const accounts = state.accounts;
    if (countEl) countEl.textContent = accounts.length ? '共 ' + accounts.length + ' 个账号，单击账号就能切换。' : '还没有账号';
    if (emptyEl) emptyEl.hidden = accounts.length > 0;
    listEl.hidden = accounts.length === 0;
    listEl.innerHTML = accounts.map(function (acc) {
      const current = acc.username === state.currentUsername;
      const statusChip = acc.has_password
        ? '<span class="chip ok">已保存密码</span>'
        : '<span class="chip warn">需要输入密码</span>';
      return '<div class="account-card' + (current ? ' is-current' : '') + '">' +
        '<button type="button" class="account-select" data-account-select="' + esc(acc.username) + '" aria-pressed="' + (current ? 'true' : 'false') + '">' +
          '<span class="account-avatar" aria-hidden="true">' + esc(avatarChar(acc.username)) + '</span>' +
          '<span class="account-info">' +
            '<span class="account-name">' + esc(acc.username) + '</span>' +
            '<span class="account-meta">' + statusChip + (current ? '<span class="chip primary">当前账号</span>' : '') + '</span>' +
          '</span>' +
        '</button>' +
        '<button type="button" class="icon-btn account-remove" data-account-remove="' + esc(acc.username) + '" aria-label="移除账号 ' + esc(acc.username) + '" title="移除账号">' + ICON.trash + '</button>' +
      '</div>';
    }).join('');
  }

  function setAddFormOpen(open, opts) {
    opts = opts || {};
    state.addFormOpen = !!open;
    const wrap = $('#addFormWrap');
    const btn = $('#toggleAddForm');
    if (wrap) wrap.hidden = !state.addFormOpen;
    if (btn) {
      btn.setAttribute('aria-expanded', state.addFormOpen ? 'true' : 'false');
      btn.textContent = state.addFormOpen ? '收起添加表单' : '添加账号';
    }
    if (state.addFormOpen && opts.focus) {
      const u = $('#addUsername');
      if (u) { try { u.focus(); } catch (_) { /* 忽略 */ } }
    }
  }

  function cancelAddForm() {
    if (state.addingAccount) return;
    const form = $('#addForm');
    if (form) form.reset();
    applyRememberDefaults($('#addRemember'));
    hideInlineError($('#addError'));
    setAddFormOpen(false, { focus: false });
    const btn = $('#toggleAddForm');
    if (btn) { try { btn.focus({ preventScroll: true }); } catch (_) { /* 忽略 */ } }
  }

  function setAddBusy(busy) {
    state.addingAccount = busy;
    const submit = $('#addSubmit');
    const cancel = $('#addCancel');
    const form = $('#addForm');
    if (submit) {
      submit.disabled = busy;
      submit.textContent = busy ? '正在登录…' : '添加并登录';
    }
    if (cancel) cancel.disabled = busy;
    if (form) form.setAttribute('aria-busy', busy ? 'true' : 'false');
  }

  function loginToast(base, persisted) {
    let message = base;
    if (persisted === false) message += ' 密码只在本次运行中保留，关闭程序后需要重新输入。';
    showToast({ kind: 'success', message: message });
  }

  async function submitAddAccount() {
    if (state.addingAccount || !state.booted) return;
    if (state.creating) { showToast({ kind: 'info', message: '任务正在创建中，请稍候再操作。' }); return; }
    const usernameInput = $('#addUsername');
    const passwordInput = $('#addPassword');
    const errBox = $('#addError');
    if (!usernameInput || !passwordInput) return;
    const username = usernameInput.value.trim();
    const password = passwordInput.value;
    if (!username) {
      showErrorInto(errBox, { message: '请先填写学号。', hint: '学号就是登录教务系统时使用的账号。' });
      usernameInput.focus();
      return;
    }
    if (!password) {
      showErrorInto(errBox, { message: '请填写统一身份认证密码。', hint: '' });
      passwordInput.focus();
      return;
    }
    const remember = !!state.keyring.available && !!$('#addRemember').checked;
    setAddBusy(true);
    hideInlineError(errBox);
    let res;
    try { res = await call('add_account', username, password, remember); }
    catch (_) { res = { ok: false, error: unexpectedError('登录请求没有完成。') }; }
    setAddBusy(false);
    if (!res.ok) {
      if (res.error && res.error.code === 'cancelled') return;
      const error = normalizeError(res.error);
      showErrorInto(errBox, error, isRetryable(error.code) ? submitAddAccount : null);
      if (error.code === 'invalid_credentials' || error.code === 'login_failed') {
        passwordInput.focus();
        try { passwordInput.select(); } catch (_) { /* 忽略 */ }
      }
      return;
    }
    const data = res.data && typeof res.data === 'object' ? res.data : {};
    const finalName = String(data.username || username);
    const existed = !!findAccount(finalName);
    hideInlineError(errBox);
    const form = $('#addForm');
    if (form) form.reset();
    applyRememberDefaults($('#addRemember'));
    setAddFormOpen(false, { focus: false });
    applyAddAccountResult({ username: finalName, persisted: data.persisted }, { switchTo: true, username: finalName });
    loginToast(existed ? '账号信息已更新，登录成功。' : '账号已添加，登录成功。',
      data.persisted === true ? true : (data.persisted === false ? false : undefined));
    goStep(2, { skipValidation: true, focusPanel: true });
  }

  /** 把 add_account 的结果并入前端状态（不切换当前账号，除非 opts.switchTo）。 */
  function applyAddAccountResult(data, opts) {
    opts = opts || {};
    const username = String((data && data.username) || opts.username || '');
    if (!username) return null;
    let acc = findAccount(username);
    if (!acc) {
      acc = { username: username, has_password: true };
      state.accounts.push(acc);
    }
    acc.has_password = true;
    if (!Array.isArray(state.selected[username])) state.selected[username] = [];
    if (opts.switchTo) {
      const changed = state.currentUsername !== username;
      state.currentUsername = username;
      state.lastUsername = username;
      clearCreateError();
      if (changed) resetSearch(username);
    }
    renderAccounts();
    renderInlinePassword();
    if (opts.switchTo) renderSelected();
    renderSearch();
    renderSummary();
    renderSummaryTime();
    updateCreateState();
    updateStepBadge();
    return acc;
  }

  function renderInlinePassword() {
    const wrap = $('#inlinePasswordWrap');
    if (!wrap) return;
    const acc = currentAccount();
    const show = !!acc && !acc.has_password;
    if (!show) {
      if (!wrap.hidden) {
        wrap.hidden = true;
        wrap.dataset.username = '';
        const input = $('#inlinePasswordInput');
        if (input) input.value = '';
        hideInlineError($('#inlinePasswordError'));
      }
      return;
    }
    wrap.hidden = false;
    const desc = $('#inlinePasswordDesc');
    if (desc) desc.textContent = '账号 ' + acc.username + ' 还没有保存密码。输入一次统一身份认证密码，就能搜索课程、查看节次和开始抢课。';
    if (wrap.dataset.username !== acc.username) {
      wrap.dataset.username = acc.username;
      const input = $('#inlinePasswordInput');
      if (input) input.value = '';
      hideInlineError($('#inlinePasswordError'));
      applyRememberDefaults($('#inlineRemember'));
      const note = $('#inlineRememberNote');
      if (note) note.textContent = rememberNoteText();
    }
  }

  function setInlineBusy(busy) {
    state.inlineSubmitting = busy;
    const submit = $('#inlinePasswordSubmit');
    const input = $('#inlinePasswordInput');
    const form = $('#inlinePasswordForm');
    if (submit) {
      submit.disabled = busy;
      submit.textContent = busy ? '正在登录…' : '输入密码登录';
    }
    if (input) input.disabled = busy;
    if (form) form.setAttribute('aria-busy', busy ? 'true' : 'false');
  }

  async function submitInlinePassword() {
    if (state.inlineSubmitting || !state.booted) return;
    if (state.creating) { showToast({ kind: 'info', message: '任务正在创建中，请稍候再操作。' }); return; }
    const acc = currentAccount();
    if (!acc || acc.has_password) return;
    const input = $('#inlinePasswordInput');
    const errBox = $('#inlinePasswordError');
    if (!input) return;
    const password = input.value;
    const username = acc.username;
    if (!password) {
      showErrorInto(errBox, { message: '请输入统一身份认证密码。', hint: '' });
      input.focus();
      return;
    }
    const remember = !!state.keyring.available && !!$('#inlineRemember').checked;
    setInlineBusy(true);
    hideInlineError(errBox);
    let res;
    try { res = await call('add_account', username, password, remember); }
    catch (_) { res = { ok: false, error: unexpectedError('登录请求没有完成。') }; }
    setInlineBusy(false);
    if (!findAccount(username)) return;
    if (!res.ok) {
      if (res.error && res.error.code === 'cancelled') return;
      const error = normalizeError(res.error);
      showErrorInto(errBox, error, isRetryable(error.code) ? submitInlinePassword : null);
      if (error.code === 'invalid_credentials' || error.code === 'login_failed') {
        input.focus();
        try { input.select(); } catch (_) { /* 忽略 */ }
      }
      return;
    }
    const data = res.data && typeof res.data === 'object' ? res.data : {};
    hideInlineError(errBox);
    input.value = '';
    applyAddAccountResult({ username: String(data.username || username), persisted: data.persisted }, { switchTo: false });
    loginToast('登录成功。', data.persisted === true ? true : (data.persisted === false ? false : undefined));
    goStep(2, { skipValidation: true, focusPanel: true });
  }

  async function persistLastAccount(username) {
    let res;
    try { res = await call('set_last_account', username); }
    catch (_) { res = { ok: false, error: unexpectedError('保存上次使用的账号失败。') }; }
    if (!res.ok && res.error && res.error.code !== 'cancelled' && findAccount(username)) {
      const e = normalizeError(res.error);
      showToast({ kind: 'error', message: '切换账号的状态没有保存：' + e.message, hint: e.hint });
    }
  }

  async function selectAccount(username) {
    const acc = findAccount(username);
    if (!acc || state.currentUsername === username) return;
    if (state.creating) { showToast({ kind: 'info', message: '任务正在创建中，请稍候再切换账号。' }); return; }
    state.currentUsername = username;
    state.lastUsername = username;
    clearCreateError();
    resetSearch(username);
    renderAccounts();
    renderInlinePassword();
    renderSelected();
    renderSearch();
    renderSummary();
    renderSummaryTime();
    updateCreateState();
    if (state.step >= 3 && selectedList().length === 0) {
      goStep(2, { focusPanel: true });
      showToast({ kind: 'info', message: '已切换到账号 ' + username + '。它还没有抢课清单，先挑几门课吧。' });
    } else if (state.step === 2) {
      ensureSearchLoaded();
    } else {
      goStep(state.step, { skipValidation: true, scroll: false });
    }
    void persistLastAccount(username);
  }

  /* ======================================================================
   * 9. 密码弹窗与 password_required 重试
   * ==================================================================== */
  let passwordQueue = Promise.resolve();

  /** 串行弹出密码框；resolve(true) 表示已成功 add_account，可以重试原操作。 */
  function askPassword(username, purpose) {
    const run = function () {
      return new Promise(function (resolve) { openPasswordModal(username, purpose, resolve); });
    };
    const p = passwordQueue.then(run, run);
    passwordQueue = p.then(function () {}, function () {});
    return p;
  }

  async function callWithPassword(method, username, args, purpose) {
    let res = await call.apply(null, [method].concat(args));
    if (!res.ok && res.error && res.error.code === 'password_required') {
      const ok = await askPassword(username, purpose);
      if (!ok) return { ok: false, error: { code: 'cancelled', message: '已取消输入密码。', hint: '' } };
      if (!findAccount(username)) return { ok: false, error: { code: 'cancelled', message: '账号已不存在。', hint: '' } };
      res = await call.apply(null, [method].concat(args));
    }
    return res;
  }

  function openPasswordModal(username, purpose, resolve) {
    const acc = findAccount(username);
    if (!acc) { resolve(false); return; }
    const titleId = nextId('modalTitle');
    const keyringOk = !!state.keyring.available;
    const safePurpose = purpose || '继续操作';
    const html = [
      '<div class="modal-head"><div><h2 class="modal-title" id="' + titleId + '">输入密码后继续</h2></div>',
      '<button type="button" class="icon-btn modal-x" data-modal-close aria-label="关闭">' + ICON.x + '</button></div>',
      '<div class="modal-body">',
      '<p class="modal-lead">账号 <strong>' + esc(username) + '</strong> 的密码现在不在本次运行里，需要再输入一次统一身份认证密码，才能继续“' + esc(safePurpose) + '”。</p>',
      '<form id="pwForm" novalidate>',
      '<div class="field"><label for="pwInput">统一身份认证密码</label>',
      '<div class="pw-input-wrap"><input class="input" id="pwInput" name="password" type="password" autocomplete="current-password" maxlength="128" placeholder="输入密码">',
      '<button type="button" class="icon-btn pw-toggle" id="pwToggle" aria-label="显示密码" aria-pressed="false">' + ICON.eye + '</button></div></div>',
      '<label class="check-row" for="pwRemember"><input type="checkbox" id="pwRemember"><span>记住密码（保存到系统凭据保险箱）</span></label>',
      '<p class="field-note" id="pwRememberNote"></p>',
      '<div class="inline-error" id="pwError" role="alert" hidden></div>',
      '</form></div>',
      '<div class="modal-foot"><button type="button" class="btn ghost" id="pwCancel">取消</button>',
      '<button type="submit" form="pwForm" class="btn primary" id="pwSubmit">登录并继续</button></div>'
    ].join('');
    let busy = false;
    let settled = false;
    function finish(ok) {
      if (settled) return;
      settled = true;
      resolve(!!ok);
    }
    openModal({
      type: 'password',
      html: html,
      className: 'modal-sm',
      labelledBy: titleId,
      backdropClose: false,
      canClose: function () { return !busy; },
      initialFocus: '#pwInput',
      onMount: function (card, close) {
        const form = card.querySelector('#pwForm');
        const input = card.querySelector('#pwInput');
        const remember = card.querySelector('#pwRemember');
        const note = card.querySelector('#pwRememberNote');
        const errBox = card.querySelector('#pwError');
        const submitBtn = card.querySelector('#pwSubmit');
        const cancelBtn = card.querySelector('#pwCancel');
        const xBtn = card.querySelector('[data-modal-close]');
        const toggleBtn = card.querySelector('#pwToggle');
        applyRememberDefaults(remember);
        note.textContent = rememberNoteText();
        toggleBtn.addEventListener('click', function () {
          const show = input.type === 'password';
          input.type = show ? 'text' : 'password';
          toggleBtn.setAttribute('aria-pressed', show ? 'true' : 'false');
          toggleBtn.setAttribute('aria-label', show ? '隐藏密码' : '显示密码');
          toggleBtn.innerHTML = show ? ICON.eyeOff : ICON.eye;
          input.focus({ preventScroll: true });
        });
        function cancel() {
          if (busy) return;
          finish(false);
          close('cancel');
        }
        cancelBtn.addEventListener('click', cancel);
        xBtn.addEventListener('click', cancel);
        async function submit() {
          if (busy) return;
          const password = input.value;
          if (!password) {
            showErrorInto(errBox, { message: '请输入统一身份认证密码。', hint: '' });
            input.focus({ preventScroll: true });
            return;
          }
          const rememberMe = keyringOk && remember.checked;
          busy = true;
          hideInlineError(errBox);
          submitBtn.disabled = true;
          submitBtn.textContent = '正在登录…';
          cancelBtn.disabled = true;
          xBtn.disabled = true;
          let res;
          try { res = await call('add_account', username, password, rememberMe); }
          catch (_) { res = { ok: false, error: unexpectedError('登录请求没有完成。') }; }
          busy = false;
          submitBtn.disabled = false;
          submitBtn.textContent = '登录并继续';
          cancelBtn.disabled = false;
          xBtn.disabled = false;
          if (settled) return;
          if (!res.ok) {
            if (res.error && res.error.code === 'cancelled') return;
            const error = normalizeError(res.error);
            showErrorInto(errBox, error, isRetryable(error.code) ? submit : null);
            input.focus({ preventScroll: true });
            if (error.code === 'invalid_credentials' || error.code === 'login_failed') {
              try { input.select(); } catch (_) { /* 忽略 */ }
            }
            return;
          }
          const data = res.data && typeof res.data === 'object' ? res.data : {};
          applyAddAccountResult({ username: String(data.username || username), persisted: data.persisted }, { switchTo: false });
          finish(true);
          close('password-ok');
          loginToast('登录成功，继续刚才的操作。',
            data.persisted === true ? true : (data.persisted === false ? false : undefined));
        }
        form.addEventListener('submit', function (e) { e.preventDefault(); submit(); });
      },
      onClose: function (reason) {
        if (reason !== 'password-ok') finish(false);
      }
    });
  }

  /* ======================================================================
   * 10. 移除账号（自定义确认弹窗）
   * ==================================================================== */
  function openRemoveAccountModal(username) {
    const acc = findAccount(username);
    if (!acc) return;
    if (state.creating) { showToast({ kind: 'info', message: '任务正在创建中，请稍候再移除账号。' }); return; }
    const count = selectedList(username).length;
    const taskCount = state.tasks.filter(function (t) { return t.username === username; }).length;
    const body = '<p class="confirm-question">确定要移除账号 <strong>' + esc(username) + '</strong> 吗？</p>' +
      '<ul class="confirm-list">' +
        '<li>这个账号的抢课清单（' + count + ' 门课程）会被清空。</li>' +
        '<li>这个账号的 ' + taskCount + ' 个任务会一并删除；正在等待或进行中的任务会先停止。</li>' +
        '<li>保存在系统凭据保险箱里的密码也会一并清除。</li>' +
      '</ul>' +
      '<p class="confirm-note">移除后无法恢复。</p>';
    openAsyncConfirm({
      title: '移除账号',
      bodyHtml: body,
      confirmLabel: '移除账号',
      busyLabel: '正在移除…',
      danger: true,
      action: function () { return call('remove_account', username); },
      onSuccess: function () { handleAccountRemoved(username); }
    });
  }

  function handleAccountRemoved(username) {
    const wasCurrent = state.currentUsername === username;
    state.accounts = state.accounts.filter(function (a) { return a.username !== username; });
    delete state.selected[username];
    state.saveState.delete(username);
    const removedIds = [];
    state.tasks = state.tasks.filter(function (t) {
      if (t.username === username) { removedIds.push(t.id); return false; }
      return true;
    });
    removedIds.forEach(function (id) {
      state.taskActions.delete(id);
      state.taskStatusMemo.delete(id);
    });
    if (state.lastUsername === username) state.lastUsername = null;
    if (wasCurrent) {
      const next = (state.lastUsername && findAccount(state.lastUsername))
        ? state.lastUsername
        : (state.accounts[0] ? state.accounts[0].username : null);
      state.currentUsername = next;
      state.lastUsername = next;
      clearCreateError();
      state.creating = false;
      resetSearch(next);
    }
    renderAccounts();
    renderInlinePassword();
    renderSelected();
    renderSearch();
    renderSummary();
    renderTimePreview();
    renderSummaryTime();
    updateCreateState();
    renderTasks();
    updateStepBadge();
    showToast({ kind: 'success', message: '已移除账号 ' + username + '。' });

    const acc = currentAccount();
    if (!acc) {
      state.step = 1;
      goStep(1, { skipValidation: true, scroll: false });
      setAddFormOpen(true, { focus: false });
      focusAccountControl();
      return;
    }
    let targetStep = state.step;
    if ((targetStep === 3 || targetStep === 4) && !selectedList().length) targetStep = 2;
    state.step = targetStep;
    goStep(targetStep, { skipValidation: true, scroll: false });
    focusAccountControl();
    if (wasCurrent) void persistLastAccount(state.currentUsername);
    void refreshTasks();
  }

  function focusAccountControl() {
    const acc = currentAccount();
    let target = null;
    if (!acc) {
      target = $('#addUsername') || $('#toggleAddForm');
    } else if (!acc.has_password) {
      target = $('#inlinePasswordInput');
    } else {
      const buttons = $$('#accountList [data-account-select]');
      target = buttons.find(function (b) { return b.dataset.accountSelect === acc.username; }) || buttons[0] || null;
    }
    if (target) { try { target.focus(); } catch (_) { /* 忽略 */ } }
  }

  /* ======================================================================
   * 11. 课程搜索（第 2 步）
   * ==================================================================== */
  function resetSearch(username) {
    state.search = createSearchState(username || null);
    const input = $('#searchInput');
    if (input) input.value = '';
  }

  function searchBlockReason() {
    const acc = currentAccount();
    if (!acc) return 'no-account';
    if (!acc.has_password) return 'no-password';
    return null;
  }

  function noticeHtml(reason, acc) {
    if (reason === 'no-account') {
      return '<div class="notice-body"><span class="notice-icon" aria-hidden="true">' + ICON.lock + '</span><div>' +
        '<p class="notice-title">还没有登录账号</p>' +
        '<p class="notice-text">登录账号后才能搜索课程和查看节次。账号和密码只保存在这台电脑上。</p>' +
      '</div></div>' +
      '<button type="button" class="btn primary sm" data-notice-action="to-login">去第 1 步登录</button>';
    }
    return '<div class="notice-body"><span class="notice-icon" aria-hidden="true">' + ICON.lock + '</span><div>' +
      '<p class="notice-title">账号 ' + esc(acc ? acc.username : '') + ' 还没有保存密码</p>' +
      '<p class="notice-text">输入一次统一身份认证密码，就能搜索课程和加载更多结果。</p>' +
    '</div></div>' +
    '<button type="button" class="btn primary sm" data-notice-action="enter-password">输入密码登录</button>';
  }

  function ensureSearchLoaded() {
    const acc = currentAccount();
    if (!acc) { renderSearch(); return; }
    if (!state.search || state.search.username !== acc.username) resetSearch(acc.username);
    renderSearch();
    const s = state.search;
    if (acc.has_password && !s.loaded && !s.loading && !s.loadingMore) void runSearch('', 1);
  }

  async function enterPasswordForSearch() {
    const acc = currentAccount();
    if (!acc) return;
    if (acc.has_password) { ensureSearchLoaded(); return; }
    const ok = await askPassword(acc.username, '搜索课程');
    if (ok && currentAccount() === acc && state.step === 2) ensureSearchLoaded();
  }

  async function handleSearchSubmit() {
    const acc = currentAccount();
    if (!acc) {
      showToast({ kind: 'info', message: '还没有登录账号，请先在第 1 步登录账号。' });
      goStep(1, { focusPanel: true });
      return;
    }
    const s = state.search;
    if (s && (s.loading || s.loadingMore)) return;
    if (!acc.has_password) {
      const ok = await askPassword(acc.username, '搜索课程');
      if (!ok || currentAccount() !== acc) return;
    }
    const input = $('#searchInput');
    const keyword = input ? input.value.trim() : '';
    void runSearch(keyword, 1);
  }

  function handleLoadMore() {
    const acc = currentAccount();
    if (!acc) return;
    const s = state.search;
    if (!s || s.loading || s.loadingMore || !s.loaded || !s.hasMore) return;
    if (!acc.has_password) { void enterPasswordForSearch(); return; }
    void runSearch(s.keyword, s.page + 1);
  }

  async function runSearch(keyword, page) {
    const acc = currentAccount();
    if (!acc) return;
    if (!state.search || state.search.username !== acc.username) resetSearch(acc.username);
    const s = state.search;
    if (!s || s.loading || s.loadingMore) return;
    const append = page > 1;
    if (append) {
      if (!s.loaded || !s.hasMore) return;
      s.loadingMore = true;
    } else {
      if (!acc.has_password) { renderSearch(); return; }
      s.loading = true;
    }
    s.error = null;
    s.errorContext = null;
    s.seq = (s.seq || 0) + 1;
    const seq = s.seq;
    const kw = append ? s.keyword : keyword;
    const username = acc.username;
    renderSearch();
    const res = await callWithPassword('search_courses', username, [username, kw, page, s.size],
      append ? '加载更多课程' : '搜索课程');
    if (state.search !== s || s.seq !== seq) return;
    if (!res.ok) {
      s.loading = false;
      s.loadingMore = false;
      if (res.error && res.error.code === 'cancelled') { renderSearch(); return; }
      s.error = normalizeError(res.error);
      s.errorContext = { keyword: kw, page: page, append: append };
      renderSearch();
      return;
    }
    const items = (Array.isArray(res.data) ? res.data : [])
      .filter(function (c) { return c && typeof c === 'object'; })
      .map(normalizeCourse);
    if (append) {
      const seen = new Set(s.results.map(function (c) { return String(c.id); }));
      const merged = s.results.slice();
      items.forEach(function (c) {
        const key = String(c.id);
        if (!seen.has(key)) { seen.add(key); merged.push(c); }
      });
      s.results = merged;
    } else {
      s.results = items;
      s.keyword = kw;
    }
    s.page = page;
    s.hasMore = items.length >= s.size;
    s.loaded = true;
    s.loading = false;
    s.loadingMore = false;
    s.error = null;
    s.errorContext = null;
    renderSearch();
  }

  function capacityCell(course) {
    const limit = Number(course.limit) || 0;
    const chosen = Number(course.chosen) || 0;
    if (limit <= 0) return '<span class="muted">—</span>';
    const pct = Math.max(0, Math.min(100, Math.round((chosen / limit) * 100)));
    const full = chosen >= limit;
    return '<div class="cap">' +
      '<span class="cap-bar" aria-hidden="true"><span class="cap-fill' + (full ? ' is-full' : '') + '" style="width:' + pct + '%"></span></span>' +
      '<span class="cap-text">' + chosen + '/' + limit + '</span>' +
      (full ? '<span class="chip danger">已满</span>' : '') +
      '</div>';
  }

  function courseRowHtml(course) {
    const id = esc(String(course.id));
    const added = isSelected(course.id);
    const note = course.note
      ? '<div class="course-note" title="' + esc(course.note) + '">' + esc(course.note) + '</div>'
      : '';
    return '<tr>' +
      '<td><div class="course-name">' + esc(course.name || '未命名课程') + '</div>' + note + '</td>' +
      '<td>' + esc(course.teacher || '—') + '</td>' +
      '<td>' + esc(course.category || '—') + '</td>' +
      '<td>' + capacityCell(course) + '</td>' +
      '<td class="col-actions"><div class="row-actions">' +
        '<button type="button" class="btn ghost sm" data-course-detail="' + id + '" data-focus-key="detail-' + id + '">详情</button>' +
        (added
          ? '<button type="button" class="btn secondary sm" disabled>已加入</button>'
          : '<button type="button" class="btn primary-soft sm" data-add-course="' + id + '" data-focus-key="add-' + id + '">加入清单</button>') +
      '</div></td>' +
    '</tr>';
  }

  function renderSearch() {
    const tbody = $('#resultsBody');
    const searchBtn = $('#searchBtn');
    const notice = $('#searchNotice');
    const errBox = $('#searchError');
    const tableWrap = $('#resultsWrap');
    const empty = $('#resultsEmpty');
    const loadMore = $('#loadMoreBtn');
    const meta = $('#resultsMeta');
    if (!tbody) return;

    // 记住结果表里的键盘焦点，重绘后尽量还原
    const active = document.activeElement;
    let focusInfo = null;
    if (active && tbody.contains(active) && active.dataset) {
      const tr = active.closest('tr');
      focusInfo = {
        key: active.dataset.focusKey || null,
        action: active.dataset.addCourse ? 'add' : (active.dataset.courseDetail ? 'detail' : null),
        rowIndex: tr ? Array.prototype.indexOf.call(tbody.children, tr) : -1
      };
    }

    const acc = currentAccount();
    const reason = searchBlockReason();
    if (reason) {
      if (searchBtn) { searchBtn.disabled = false; searchBtn.textContent = '搜索'; }
      if (meta) meta.textContent = '';
      hideInlineError(errBox);
      if (tableWrap) tableWrap.hidden = true;
      if (empty) empty.hidden = true;
      if (loadMore) loadMore.hidden = true;
      tbody.innerHTML = '';
      if (notice) {
        notice.hidden = false;
        notice.innerHTML = noticeHtml(reason, acc);
      }
      return;
    }
    if (notice) { notice.hidden = true; notice.innerHTML = ''; }
    const s = state.search;
    if (!s) return;

    // 错误与重试
    if (s.error) {
      const ctx = s.errorContext;
      const retry = ctx && isRetryable(s.error.code) ? function () { void runSearch(ctx.keyword, ctx.page); } : null;
      showErrorInto(errBox, s.error, retry);
    } else {
      hideInlineError(errBox);
    }

    // 结果表（先不改输入框，避免打断输入）
    tbody.innerHTML = s.results.map(courseRowHtml).join('');
    if (tableWrap) tableWrap.hidden = s.results.length === 0;
    if (empty) {
      empty.hidden = !(s.loaded && s.results.length === 0 && !s.error && !s.loading);
      if (!empty.hidden) {
        empty.textContent = s.keyword
          ? '没有找到包含“' + s.keyword + '”的课程。可以换个关键词，或留空搜索全部课程。'
          : '没有找到课程。可以稍后重试，或换个关键词。';
      }
    }
    const busy = s.loading || s.loadingMore;
    if (loadMore) {
      loadMore.hidden = !(s.loaded && s.results.length > 0 && s.hasMore);
      loadMore.disabled = busy;
      loadMore.textContent = s.loadingMore ? '正在加载…' : '加载更多';
    }
    if (searchBtn) {
      searchBtn.disabled = busy;
      searchBtn.textContent = s.loading ? '搜索中…' : '搜索';
    }
    if (meta) {
      let metaText = '';
      if (s.loading) metaText = '正在搜索…';
      else if (s.loadingMore) metaText = '已加载 ' + s.results.length + ' 门课程，正在加载更多…';
      else if (s.results.length > 0) {
        metaText = (s.keyword ? '“' + s.keyword + '”的搜索结果：' : '') + '已加载 ' + s.results.length + ' 门课程' +
          (s.hasMore ? '，还有更多' : '，已全部加载');
        if (s.error) metaText = (s.keyword ? '“' + s.keyword + '”' : '') + '已加载 ' + s.results.length + ' 门课程（这次刷新没有成功，列表可能不是最新的）';
      } else if (s.loaded && s.results.length === 0) {
        metaText = s.keyword ? '“' + s.keyword + '”没有搜索结果' : '没有加载到课程';
      }
      meta.textContent = metaText;
    }

    // 还原焦点：详情按钮尽量原位；刚点了“加入清单”则移到下一门还可加入的课程
    if (focusInfo) {
      let target = null;
      if (focusInfo.action === 'detail' && focusInfo.key) {
        target = tbody.querySelector('[data-focus-key="' + focusInfo.key + '"]');
      }
      if (!target && focusInfo.action === 'add') {
        const rows = Array.prototype.slice.call(tbody.children);
        for (let i = Math.max(0, focusInfo.rowIndex); i < rows.length; i += 1) {
          const b = rows[i].querySelector('[data-add-course]:not([disabled])');
          if (b) { target = b; break; }
        }
      }
      if (target) { try { target.focus({ preventScroll: true }); } catch (_) { /* 忽略 */ } }
    }
  }

  /* ======================================================================
   * 12. 我的抢课清单与整表保存
   * ==================================================================== */
  function isSelected(courseId) {
    return selectedList().some(function (c) { return String(c.id) === String(courseId); });
  }

  function findSearchCourse(courseId) {
    const key = String(courseId);
    return state.search.results.find(function (c) { return String(c.id) === key; }) ||
      selectedList().find(function (c) { return String(c.id) === key; }) || null;
  }

  function selectedItemHtml(course, index, total) {
    const id = esc(String(course.id));
    const label = courseLabel(course);
    const subBits = [];
    if (course.category) subBits.push(course.category);
    if (Number(course.limit) > 0) subBits.push('已选 ' + (Number(course.chosen) || 0) + '/' + course.limit);
    return '<li class="selected-item">' +
      '<span class="selected-index" aria-hidden="true">' + (index + 1) + '</span>' +
      '<div class="selected-info">' +
        '<div class="selected-name">' + esc(label) + '</div>' +
        '<div class="selected-sub">' + esc(subBits.join(' · ')) + '</div>' +
      '</div>' +
      '<div class="selected-actions">' +
        '<button type="button" class="icon-btn sm" data-selected-action="up" data-selected-course-id="' + id + '" aria-label="上移 ' + esc(label) + '" title="上移"' + (index === 0 ? ' disabled' : '') + '>' + ICON.up + '</button>' +
        '<button type="button" class="icon-btn sm" data-selected-action="down" data-selected-course-id="' + id + '" aria-label="下移 ' + esc(label) + '" title="下移"' + (index === total - 1 ? ' disabled' : '') + '>' + ICON.down + '</button>' +
        '<button type="button" class="icon-btn sm" data-selected-action="remove" data-selected-course-id="' + id + '" aria-label="从清单移除 ' + esc(label) + '" title="移除">' + ICON.x + '</button>' +
      '</div>' +
    '</li>';
  }

  function renderSelected() {
    const listEl = $('#selectedList');
    if (!listEl) return;
    const active = document.activeElement;
    let focusInfo = null;
    if (active && listEl.contains(active) && active.dataset && active.dataset.selectedAction) {
      focusInfo = { action: active.dataset.selectedAction, courseId: active.dataset.selectedCourseId };
    }
    const username = state.currentUsername;
    const list = selectedList();
    const countEl = $('#selectedCount');
    if (countEl) countEl.textContent = list.length + ' 门';
    const hintEl = $('#selectedAccountHint');
    if (hintEl) hintEl.textContent = username
      ? '当前清单属于账号 ' + username + '。'
      : '登录账号后，这里会显示该账号的抢课清单。';
    listEl.innerHTML = list.map(function (c, i) { return selectedItemHtml(c, i, list.length); }).join('');
    const emptyEl = $('#selectedEmpty');
    if (emptyEl) {
      emptyEl.hidden = list.length > 0;
      emptyEl.textContent = username
        ? '还没有课程。在左边搜索后点“加入清单”。'
        : '还没有登录账号。请先在第 1 步登录，再挑选课程。';
    }
    const saving = $('#selectedSaving');
    if (saving) {
      const st = username ? state.saveState.get(username) : null;
      saving.hidden = !(st && st.running);
    }
    syncDetailAddButtons();
    if (focusInfo) {
      const all = $$('[data-selected-action]', listEl);
      const sameItem = all.filter(function (b) { return b.dataset.selectedCourseId === focusInfo.courseId; });
      const target = sameItem.find(function (b) { return b.dataset.selectedAction === focusInfo.action && !b.disabled; }) ||
        sameItem.find(function (b) { return !b.disabled; }) || null;
      if (target) { try { target.focus({ preventScroll: true }); } catch (_) { /* 忽略 */ } }
      else { try { listEl.focus({ preventScroll: true }); } catch (_) { /* 忽略 */ } }
    }
  }

  function getSaveState(username) {
    let st = state.saveState.get(username);
    if (!st) {
      st = { confirmed: cloneCourses(selectedList(username)), running: false, dirty: false };
      state.saveState.set(username, st);
    }
    return st;
  }

  function updateListSaving(username) {
    const el = $('#selectedSaving');
    if (!el) return;
    const st = username === state.currentUsername ? state.saveState.get(username) : null;
    el.hidden = !(st && st.running);
  }

  function afterSelectedChange(username) {
    renderSelected();
    if (username === state.currentUsername) renderSearch();
    renderSummary();
    updateCreateState();
  }

  /** 立即更新界面，再把整表保存到后端；保存期间的新改动会合并后再发一次。 */
  function mutateSelected(username, updater) {
    const before = selectedList(username).slice();
    const next = updater(before.slice());
    if (!Array.isArray(next)) return;
    let same = next.length === before.length;
    if (same) {
      for (let i = 0; i < next.length; i += 1) {
        if (next[i] !== before[i]) { same = false; break; }
      }
    }
    if (same) return;
    const st = getSaveState(username);
    if (!st.running) st.confirmed = cloneCourses(before);
    state.selected[username] = next;
    afterSelectedChange(username);
    requestSave(username);
  }

  function retrySave(username, snapshot) {
    if (!findAccount(username)) return;
    const st = getSaveState(username);
    if (st.running) return;
    state.selected[username] = cloneCourses(snapshot);
    afterSelectedChange(username);
    requestSave(username);
  }

  function requestSave(username) {
    const st = getSaveState(username);
    if (st.running) { st.dirty = true; return; }
    st.running = true;
    updateListSaving(username);
    (async function () {
      let failure = null;
      try {
        while (true) {
          st.dirty = false;
          if (!findAccount(username)) break;
          const snapshot = cloneCourses(selectedList(username));
          let res = await call('save_selected', username, snapshot);
          if (!res.ok && res.error && res.error.code === 'password_required') {
            const ok = await askPassword(username, '保存抢课清单');
            if (!ok) {
              failure = { error: { code: 'cancelled', message: '', hint: '' }, snapshot: snapshot, cancelled: true };
              break;
            }
            if (!findAccount(username)) break;
            res = await call('save_selected', username, snapshot);
          }
          if (!findAccount(username)) break;
          if (!res.ok) {
            failure = { error: normalizeError(res.error), snapshot: snapshot };
            break;
          }
          const saved = Array.isArray(res.data) ? res.data.map(normalizeCourse) : snapshot;
          st.confirmed = cloneCourses(saved);
          if (!st.dirty) {
            state.selected[username] = cloneCourses(saved);
            afterSelectedChange(username);
            break;
          }
        }
      } catch (err) {
        console.error('[GDUTgrabber] 保存抢课清单失败', err);
        failure = { error: unexpectedError('保存抢课清单时出现了意外问题。'), snapshot: cloneCourses(selectedList(username)) };
      } finally {
        st.running = false;
        st.dirty = false;
        updateListSaving(username);
      }
      if (!failure || !findAccount(username)) return;
      // 保存失败：回滚到上次保存成功的样子
      state.selected[username] = cloneCourses(st.confirmed);
      afterSelectedChange(username);
      if (failure.cancelled) {
        showToast({ kind: 'info', message: '没有输入密码，抢课清单的修改没有保存，已恢复成原来的样子。' });
        return;
      }
      const error = failure.error;
      showToast({
        kind: 'error',
        message: '抢课清单没有保存成功：' + error.message,
        hint: (error.hint ? error.hint + ' ' : '') + '清单已恢复成上次保存的样子。',
        action: { label: '重试', onClick: function () { retrySave(username, failure.snapshot); } }
      });
    })();
  }

  function addCourseToSelected(course) {
    const username = state.currentUsername;
    if (!username || !course) return false;
    if (selectedList(username).some(function (c) { return String(c.id) === String(course.id); })) return false;
    const copy = normalizeCourse(course);
    mutateSelected(username, function (list) { return list.concat([copy]); });
    showToast({ kind: 'success', message: '已加入抢课清单：' + courseLabel(copy) });
    return true;
  }

  function moveSelected(courseId, direction) {
    const username = state.currentUsername;
    if (!username) return;
    mutateSelected(username, function (list) {
      const i = list.findIndex(function (c) { return String(c.id) === String(courseId); });
      if (i < 0) return list;
      const j = direction === 'up' ? i - 1 : i + 1;
      if (j < 0 || j >= list.length) return list;
      const copy = list.slice();
      const tmp = copy[i];
      copy[i] = copy[j];
      copy[j] = tmp;
      return copy;
    });
  }

  function removeSelected(courseId) {
    const username = state.currentUsername;
    if (!username) return;
    mutateSelected(username, function (list) {
      return list.filter(function (c) { return String(c.id) !== String(courseId); });
    });
  }

  /* ======================================================================
   * 13. 时间、高级设置、确认摘要（第 3 / 4 步）
   * ==================================================================== */
  function renderAdvancedRecap() {
    const s = state.settings;
    const el = $('#advancedRecap');
    if (!el) return;
    el.textContent = (s.priorityMode ? '先抢第一志愿' : '每轮尝试全部课程') + ' · ' +
      (s.retry ? '失败自动重试' : '失败后不重试') + ' · 每轮 ' + formatDelay(s.delay);
  }

  function afterSettingsChange() {
    clearCreateError();
    renderAdvancedRecap();
    renderSummaryStrategy();
    updateCreateState();
  }

  function onPriorityChange() {
    state.settings.priorityMode = !!$('#priorityMode').checked;
    afterSettingsChange();
  }

  function onRetryChange() {
    state.settings.retry = !!$('#retryMode').checked;
    afterSettingsChange();
  }

  function onDelayInput() {
    const input = $('#delayInput');
    const err = $('#delayError');
    if (!input || !err) return;
    const raw = input.value.trim();
    const v = raw === '' ? NaN : Number(raw);
    const valid = Number.isFinite(v) && v >= 0.5;
    state.settings.delayValid = valid;
    if (valid) {
      state.settings.delay = Math.round(v * 100) / 100;
      err.hidden = true;
      err.textContent = '';
    } else {
      err.textContent = raw === '' ? '请填写每轮间隔，最小 0.5 秒。' : '每轮间隔不能小于 0.5 秒。';
      err.hidden = false;
    }
    afterSettingsChange();
  }

  function onDelayCommit() {
    const input = $('#delayInput');
    const err = $('#delayError');
    if (!input || !err) return;
    const raw = input.value.trim();
    const v = raw === '' ? NaN : Number(raw);
    if (!Number.isFinite(v) || v < 0.5) {
      input.value = '0.5';
      state.settings.delay = 0.5;
      state.settings.delayValid = true;
      err.textContent = '每轮间隔最小为 0.5 秒，已调整为 0.5 秒。';
      err.hidden = false;
    } else {
      state.settings.delay = Math.round(v * 100) / 100;
      state.settings.delayValid = true;
      err.hidden = true;
      err.textContent = '';
    }
    afterSettingsChange();
  }

  function handleStartAtInput() {
    const input = $('#startAtInput');
    if (!input) return;
    state.startAt = input.value ? parseLocalInputValue(input.value) : null;
    clearCreateError();
    renderTimePreview();
    renderSummaryTime();
    updateCreateState();
  }

  function resetStartTime() {
    state.startAt = defaultStartTime();
    const input = $('#startAtInput');
    if (input) input.value = toLocalInputValue(state.startAt);
    clearCreateError();
    renderTimePreview();
    renderSummaryTime();
    updateCreateState();
  }

  function renderTimePreview() {
    const card = $('#timePreviewCard');
    const sentence = $('#previewSentence');
    const countdown = $('#previewCountdown');
    const warning = $('#previewWarning');
    if (!card || !sentence || !countdown || !warning) return;
    const start = state.startAt;
    if (!start) {
      sentence.textContent = '还没有选择开始时间。';
      countdown.textContent = '';
      countdown.hidden = false;
      warning.hidden = true;
      warning.textContent = '';
      card.classList.remove('is-past');
      return;
    }
    const ms = start.getTime() - Date.now();
    sentence.textContent = '将在 ' + formatDateTimeShort(start) + ' 开始';
    if (ms <= 0) {
      card.classList.add('is-past');
      countdown.textContent = '';
      countdown.hidden = true;
      warning.textContent = '这个时间已经过去了，请重新选择一个未来的时间。';
      warning.hidden = false;
    } else {
      card.classList.remove('is-past');
      warning.hidden = true;
      warning.textContent = '';
      countdown.hidden = false;
      countdown.textContent = '还有 ' + formatRemaining(ms);
    }
  }

  function renderSummaryTime() {
    const textEl = $('#confirmTimeText');
    const relEl = $('#confirmTimeRel');
    if (!textEl || !relEl) return;
    const start = state.startAt;
    if (!start) {
      textEl.textContent = '还没有设置开始时间';
      textEl.classList.add('is-past');
      relEl.textContent = '';
      relEl.className = 'confirm-sub';
      return;
    }
    const ms = start.getTime() - Date.now();
    textEl.textContent = formatDateTimeShort(start);
    if (ms <= 0) {
      textEl.classList.add('is-past');
      relEl.textContent = '这个时间已经过去了，请回第 3 步重新选择';
      relEl.className = 'confirm-sub is-danger';
    } else {
      textEl.classList.remove('is-past');
      relEl.textContent = formatRemaining(ms) + '后开始';
      relEl.className = 'confirm-sub';
    }
  }

  function tick() {
    if (!state.booted) return;
    renderTimePreview();
    renderSummaryTime();
    updateCreateState();
  }

  function startTicker() {
    if (state.timers.tick) clearInterval(state.timers.tick);
    state.timers.tick = setInterval(tick, 1000);
    tick();
  }

  function renderSummaryStrategy() {
    const box = $('#confirmStrategy');
    if (!box) return;
    const s = state.settings;
    const chips = [
      s.priorityMode ? '先抢第一志愿，没抢到再试下一门' : '每轮依次尝试全部课程',
      s.retry ? '失败后自动重试' : '失败后不再重试',
      '每轮间隔 ' + formatDelay(s.delay)
    ];
    box.innerHTML = '<div class="confirm-strategy">' +
      chips.map(function (t) { return '<span class="chip">' + esc(t) + '</span>'; }).join('') +
      '</div>' +
      '<div class="confirm-links"><button type="button" class="link-btn" data-goto-step="3" data-focus-panel="true">去第 3 步修改时间或策略</button></div>';
  }

  function renderSummary() {
    const acc = currentAccount();
    const list = selectedList();
    const accBox = $('#confirmAccount');
    if (accBox) {
      if (!acc) {
        accBox.innerHTML = '<span class="confirm-strong is-past">还没有登录账号</span>' +
          '<span class="confirm-sub">先在第 1 步登录账号，才能创建任务。</span>' +
          '<div class="confirm-links"><button type="button" class="link-btn" data-goto-step="1" data-focus-panel="true">去第 1 步登录</button></div>';
      } else {
        accBox.innerHTML = '<div class="confirm-account-row"><span class="confirm-strong">' + esc(acc.username) + '</span>' +
          (acc.has_password
            ? '<span class="chip ok">已保存密码</span>'
            : '<span class="chip warn">需要输入密码</span>') + '</div>' +
          '<span class="confirm-sub">' + (acc.has_password
            ? '可以直接开始；如果后台需要，程序会让你再输入一次密码。'
            : '点“确认并开始抢课”时会先提示输入密码。') + '</span>';
      }
    }
    const coursesBox = $('#confirmCourses');
    if (coursesBox) {
      if (!list.length) {
        coursesBox.innerHTML = '<div class="confirm-empty"><span>抢课清单还是空的。</span>' +
          '<button type="button" class="link-btn" data-goto-step="2" data-focus-panel="true">去第 2 步选课</button></div>';
      } else {
        coursesBox.innerHTML = '<ol class="confirm-course-list">' + list.map(function (c, i) {
          return '<li class="confirm-course-item"><span class="num">' + (i + 1) + '</span>' +
            '<span class="name">' + esc(courseLabel(c)) + '</span></li>';
        }).join('') + '</ol>';
      }
    }
    renderSummaryStrategy();
    renderSummaryTime();
  }

  function clearCreateError() {
    state.createError = null;
    hideInlineError($('#createError'));
  }

  function showCreateError(error) {
    const e = normalizeError(error);
    state.createError = e;
    showErrorInto($('#createError'), e, isRetryable(e.code) ? createTask : null);
    if (e.code === 'start_time_past') {
      showToast({ kind: 'error', message: e.message, hint: e.hint });
    }
  }

  function findDuplicateTask(acc, startDate, list) {
    if (!acc || !startDate || !list.length) return null;
    const startMs = startDate.getTime();
    const s = state.settings;
    return state.tasks.find(function (t) {
      if (!t || t.username !== acc.username) return false;
      if (t.status !== 'waiting' && t.status !== 'running') return false;
      const cfg = t.config || {};
      if (Date.parse(cfg.start_at) !== startMs) return false;
      if (Number(cfg.delay_seconds) !== Number(s.delay)) return false;
      if (Boolean(cfg.retry) !== !!s.retry) return false;
      if (Boolean(cfg.priority_mode) !== !!s.priorityMode) return false;
      if (!Array.isArray(t.courses) || t.courses.length !== list.length) return false;
      for (let i = 0; i < list.length; i += 1) {
        if (!t.courses[i] || String(t.courses[i].id) !== String(list[i].id)) return false;
      }
      return true;
    }) || null;
  }

  /** 返回不能创建任务的原因（空字符串表示可以创建）。 */
  function computeCreateBlock() {
    const acc = currentAccount();
    if (!acc) return '还没有登录账号，请先在第 1 步登录。';
    const list = selectedList();
    if (!list.length) return '抢课清单还是空的，请先在第 2 步加入至少一门课程。';
    if (!state.startAt) return '开始时间还没有设置，请回第 3 步选择一个时间。';
    if (state.startAt.getTime() <= Date.now()) return '开始时间已经过去了，请回第 3 步重新选择一个未来的时间。';
    if (!state.settings.delayValid) return '每轮间隔不能小于 0.5 秒，请回第 3 步修改。';
    if (findDuplicateTask(acc, state.startAt, list)) return '已经有一个相同设置的任务在等待或进行中，不用重复创建。';
    return '';
  }

  function updateCreateState() {
    const btn = $('#createTaskBtn');
    const hint = $('#createHint');
    if (!btn || !hint) return;
    let text = '';
    let disabled = false;
    let label = '确认并开始抢课';
    if (state.creating) {
      disabled = true;
      label = '正在创建…';
      text = '正在创建任务，请稍候…';
    } else {
      text = computeCreateBlock();
      disabled = text !== '';
    }
    if (hint.textContent !== text) hint.textContent = text;
    hint.classList.toggle('is-blocking', !state.creating && text !== '');
    btn.disabled = disabled;
    if (btn.textContent !== label) btn.textContent = label;
    btn.setAttribute('aria-busy', state.creating ? 'true' : 'false');
    const timeText = $('#confirmTimeText');
    if (timeText) {
      const past = !state.startAt || state.startAt.getTime() <= Date.now();
      timeText.classList.toggle('is-past', past);
    }
  }

  function findTaskCard(taskId) {
    const listEl = $('#tasksList');
    if (!listEl) return null;
    return Array.prototype.slice.call(listEl.children).find(function (el) { return el.dataset.taskId === taskId; }) || null;
  }

  function highlightTask(taskId) {
    if (state.timers.newTask) clearTimeout(state.timers.newTask);
    const card = findTaskCard(taskId);
    if (!card) return;
    card.classList.remove('is-new');
    void card.offsetWidth;
    card.classList.add('is-new');
    state.timers.newTask = setTimeout(function () {
      const c = findTaskCard(taskId);
      if (c) c.classList.remove('is-new');
    }, 1800);
  }

  async function createTask() {
    if (state.creating || !state.booted) return;
    const acc = currentAccount();
    const block = computeCreateBlock();
    if (block || !acc || !state.startAt) { updateCreateState(); return; }
    const username = acc.username;
    const iso = state.startAt.toISOString();
    const priority = !!state.settings.priorityMode;
    const retry = !!state.settings.retry;
    const delay = Number(state.settings.delay);
    state.creating = true;
    clearCreateError();
    updateCreateState();
    let res;
    try {
      res = await callWithPassword('create_task', username, [username, iso, priority, retry, delay], '开始抢课');
    } catch (_) {
      res = { ok: false, error: unexpectedError('创建任务时出现了意外问题。') };
    }
    state.creating = false;
    updateCreateState();
    if (!res.ok) {
      if (res.error && res.error.code === 'cancelled') return;
      const error = normalizeError(res.error);
      if (state.currentUsername !== username) { toastApiError(error, '创建任务没有成功'); return; }
      showCreateError(error);
      return;
    }
    const task = upsertTask(res.data);
    if (task) {
      rememberTaskStatus(task);
      clearCreateError();
      highlightTask(task.id);
      showToast({
        kind: 'success',
        message: task.status === 'waiting'
          ? '任务已创建，到设定时间后会自动开始。'
          : '任务已创建，开始抢课了。'
      });
      const card = findTaskCard(task.id);
      if (card) {
        try { card.scrollIntoView({ block: 'nearest', behavior: prefersReducedMotion() ? 'auto' : 'smooth' }); }
        catch (_) { /* 忽略 */ }
      }
    }
    updateCreateState();
    void refreshTasks();
  }

  /* ======================================================================
   * 14. 我的任务（第 4 步）：渲染、轮询、开始/停止/删除
   * ==================================================================== */
  function statusInfo(status) {
    return STATUS[status] || { label: '状态未知', tone: 'idle' };
  }

  function taskSignature(task) {
    const cfg = task.config || {};
    return JSON.stringify([
      task.id, task.username, task.status, task.armed, task.message,
      task.courses.map(function (c) { return [String(c.id), c.name, c.teacher]; }),
      task.outcomes.map(function (o) { return [String(o.course_id), o.result, o.reason, o.label]; }),
      task.pending.map(String),
      [cfg.start_at, cfg.delay_seconds, !!cfg.retry, !!cfg.priority_mode],
      state.taskActions.get(task.id) || ''
    ]);
  }

  function taskDefaultMessage(task) {
    switch (task.status) {
      case 'waiting': return '任务已启动，到设定的开始时间后会自动开始。';
      case 'running': return '正在按清单顺序抢课，请稍候。';
      case 'done': return '任务已完成。';
      case 'failed': return '任务已停止，没有全部完成。';
      case 'expired': return '开始时间已经过去，任务没有自动开始。可以点“立即开始”。';
      default: return '任务还没有开始。';
    }
  }

  function taskPrimaryAction(task) {
    if (task.status === 'waiting' || task.status === 'running') return { kind: 'stop', label: '停止' };
    const startMs = Date.parse(task.config && task.config.start_at);
    const inFuture = Number.isFinite(startMs) && startMs > Date.now();
    if (!inFuture) return { kind: 'start', label: '立即开始' };
    if (task.status === 'done') return { kind: 'start', label: '再次启动' };
    return { kind: 'start', label: '启动' };
  }

  function taskCardHtml(task) {
    const info = statusInfo(task.status);
    const primary = taskPrimaryAction(task);
    const pending = state.taskActions.get(task.id) || '';
    const disabledAttr = pending ? ' disabled' : '';
    const primaryText = pending ? '处理中…' : primary.label;
    const deleteText = pending === 'delete' ? '删除中…' : '删除';
    const message = task.message ? task.message : taskDefaultMessage(task);

    const outcomeMap = new Map();
    (task.outcomes || []).forEach(function (o) {
      if (o && o.course_id !== undefined && o.course_id !== null) outcomeMap.set(String(o.course_id), o);
    });
    const pendingSet = new Set((task.pending || []).map(String));

    let coursesHtml = '';
    if (task.courses.length) {
      coursesHtml = '<ul class="task-courses" aria-label="各门课程的结果">' + task.courses.map(function (c, i) {
        const key = String(c.id);
        const o = outcomeMap.get(key);
        let resultText = '';
        let resultClass = 'is-muted';
        if (o) {
          if (o.result === 'selected') {
            resultText = o.reason ? '已选上（' + o.reason + '）' : '已选上';
            resultClass = 'is-ok';
          } else {
            resultText = o.reason ? '未选上（' + o.reason + '）' : '未选上';
            resultClass = 'is-skipped';
          }
        } else if (pendingSet.has(key) && (task.status === 'running' || task.status === 'waiting')) {
          resultText = task.status === 'running' ? '正在尝试' : '等待开始';
          resultClass = 'is-wait';
        } else {
          resultText = task.status === 'idle' ? '未开始' : '未完成';
        }
        const name = (o && o.label) ? String(o.label) : courseLabel(c);
        return '<li class="task-course">' +
          '<span class="task-course-index" aria-hidden="true">' + (i + 1) + '</span>' +
          '<span class="task-course-name">' + esc(name) + '</span>' +
          '<span class="task-result ' + resultClass + '">' + esc(resultText) + '</span>' +
        '</li>';
      }).join('') + '</ul>';
    }

    const cfg = task.config || {};
    const startDate = new Date(cfg.start_at);
    const startValid = !isNaN(startDate.getTime());
    const tags = [
      startValid ? '开始时间 ' + formatDateTimeShort(startDate) : '开始时间未知',
      cfg.priority_mode ? '先抢第一志愿' : '每轮尝试全部课程',
      cfg.retry ? '失败自动重试' : '失败后不重试',
      '每轮间隔 ' + formatDelay(cfg.delay_seconds)
    ];
    const metaHtml = '<div class="task-meta">' + tags.map(function (t) {
      return '<span class="task-tag">' + esc(t) + '</span>';
    }).join('') + '</div>';

    return '<div class="task-head"><div class="task-head-main">' +
        '<span class="status-pill tone-' + info.tone + '"><span class="status-dot" aria-hidden="true"></span>' + esc(info.label) + '</span>' +
        '<h4 class="task-title">账号 ' + esc(task.username || '未知') + ' 的任务</h4>' +
      '</div>' +
      '<div class="task-actions">' +
        '<button type="button" class="btn ' + (primary.kind === 'start' ? 'primary' : 'secondary') + ' sm" data-task-action="' + primary.kind + '"' + disabledAttr + '>' + esc(primaryText) + '</button>' +
        '<button type="button" class="btn ghost sm task-delete" data-task-action="delete"' + disabledAttr + '>' + esc(deleteText) + '</button>' +
      '</div>' +
    '</div>' +
    '<p class="task-message">' + esc(message) + '</p>' +
    coursesHtml + metaHtml;
  }

  function renderTasksError() {
    const el = $('#tasksError');
    if (!el) return;
    if (!state.tasksError) {
      if (!el.hidden) hideInlineError(el);
      return;
    }
    const e = normalizeError(state.tasksError);
    const want = errorSignature(e) + '|r';
    if (!el.hidden && el.dataset.sig === want) return;
    showErrorInto(el, e, refreshTasks);
    el.dataset.sig = want;
  }

  function updateStepBadge() {
    const badge = $('#step4Badge');
    if (!badge) return;
    const count = state.tasks.filter(function (t) { return t.status === 'waiting' || t.status === 'running'; }).length;
    badge.hidden = count === 0;
    badge.textContent = count > 0 ? String(count) : '';
    badge.title = count > 0 ? count + ' 个任务正在等待或进行中' : '';
  }

  function renderTasks() {
    const listEl = $('#tasksList');
    const emptyEl = $('#tasksEmpty');
    const countEl = $('#tasksCount');
    if (!listEl) return;
    const tasks = state.tasks;
    const activeCount = tasks.filter(function (t) { return t.status === 'waiting' || t.status === 'running'; }).length;
    if (countEl) countEl.textContent = tasks.length ? tasks.length + ' 个' + (activeCount ? ' · ' + activeCount + ' 个进行中' : '') : '0 个';
    if (emptyEl) emptyEl.hidden = tasks.length > 0;
    renderTasksError();

    // 记住焦点，重建卡片后尽量回到原来的按钮上
    const active = document.activeElement;
    let focusInfo = null;
    if (active && listEl.contains(active) && active.dataset && active.dataset.taskAction) {
      const card = active.closest('[data-task-id]');
      if (card) focusInfo = { taskId: card.dataset.taskId, action: active.dataset.taskAction };
    }

    const existing = new Map();
    Array.prototype.forEach.call(listEl.children, function (el) {
      if (el.dataset && el.dataset.taskId) existing.set(el.dataset.taskId, el);
    });
    const seen = new Set();
    tasks.forEach(function (task, index) {
      seen.add(task.id);
      let el = existing.get(task.id);
      if (!el) {
        el = document.createElement('article');
        el.className = 'task-card';
        el.dataset.taskId = task.id;
      }
      const sig = taskSignature(task);
      if (el.dataset.sig !== sig) {
        el.innerHTML = taskCardHtml(task);
        el.dataset.sig = sig;
      }
      const atIndex = listEl.children[index] || null;
      if (atIndex !== el) listEl.insertBefore(el, atIndex);
    });
    existing.forEach(function (el, id) { if (!seen.has(id)) el.remove(); });

    // 焦点还原：优先回到同一任务上的原按钮；如果重建时按钮暂时禁用（动作处理中），
    // 先记下来，等动作完成、按钮重新可用时再还回去。
    let wanted = focusInfo;
    if (!wanted && state.pendingTaskFocus && (!active || active === document.body)) wanted = state.pendingTaskFocus;
    if (wanted) {
      let cardEl = null;
      Array.prototype.forEach.call(listEl.children, function (el) {
        if (el.dataset.taskId === wanted.taskId) cardEl = el;
      });
      if (cardEl) {
        let target = cardEl.querySelector('[data-task-action="' + wanted.action + '"]');
        if (!target || target.disabled) target = cardEl.querySelector('[data-task-action]:not([disabled])');
        if (target) {
          try { target.focus({ preventScroll: true }); } catch (_) { /* 忽略 */ }
          state.pendingTaskFocus = null;
        } else if (focusInfo) {
          state.pendingTaskFocus = focusInfo;
        }
      } else if (focusInfo) {
        state.pendingTaskFocus = null;
      }
    }
  }

  function rememberTaskStatus(task) {
    if (task && task.id) state.taskStatusMemo.set(task.id, task.status);
  }

  function upsertTask(raw) {
    const task = normalizeTask(raw);
    if (!task.id) return null;
    // 账号已被移除时，不要把延迟返回的旧任务重新放回列表
    if (task.username && !findAccount(task.username)) return null;
    const idx = state.tasks.findIndex(function (t) { return t.id === task.id; });
    if (idx >= 0) state.tasks[idx] = task; else state.tasks.unshift(task);
    state.tasksError = null;
    renderTasks();
    updateCreateState();
    updateStepBadge();
    return task;
  }

  function notifyTaskChanges() {
    const memo = state.taskStatusMemo;
    if (state.tasksInitialized) {
      state.tasks.forEach(function (t) {
        const prev = memo.get(t.id);
        if (prev && prev !== t.status && (t.status === 'done' || t.status === 'failed' || t.status === 'expired')) {
          const label = statusInfo(t.status).label;
          const title = '账号 ' + t.username + ' 的任务现在' + label + '。';
          const kind = t.status === 'done' ? 'success' : (t.status === 'failed' ? 'error' : 'info');
          showToast({ kind: kind, message: t.message || title, hint: t.message ? title : '', duration: 8000 });
        }
      });
    }
    memo.clear();
    state.tasks.forEach(function (t) { memo.set(t.id, t.status); });
    state.tasksInitialized = true;
  }

  async function refreshTasks() {
    if (!state.booted) return;
    if (state.restartingTasks) { state.tasksQueued = true; return; }
    state.restartingTasks = true;
    try {
      let rounds = 0;
      do {
        state.tasksQueued = false;
        rounds += 1;
        let res;
        try { res = await call('list_tasks'); }
        catch (_) { res = { ok: false, error: unexpectedError('刷新任务列表时出现了意外问题。') }; }
        if (res.ok) {
          const list = (Array.isArray(res.data) ? res.data : [])
            .filter(function (t) { return t && typeof t === 'object' && t.id !== undefined && t.id !== null && String(t.id) !== ''; })
            .map(normalizeTask);
          state.tasks = list;
          state.tasksError = null;
          renderTasks();
          notifyTaskChanges();
          updateCreateState();
          updateStepBadge();
        } else if (res.error && res.error.code !== 'cancelled') {
          state.tasksError = res.error;
          renderTasksError();
        }
      } while (state.tasksQueued && rounds < 5);
    } finally {
      state.restartingTasks = false;
      state.tasksQueued = false;
    }
  }

  function startTaskPolling() {
    if (state.timers.poll) clearInterval(state.timers.poll);
    state.timers.poll = setInterval(function () {
      if (document.visibilityState === 'visible' && state.booted) void refreshTasks();
    }, POLL_INTERVAL_MS);
  }

  async function runTaskAction(taskId, kind) {
    if (state.taskActions.has(taskId)) return;
    const task = state.tasks.find(function (t) { return t.id === taskId; });
    if (!task) { void refreshTasks(); return; }
    const username = task.username;
    state.taskActions.set(taskId, kind);
    renderTasks();
    updateCreateState();
    let res;
    try {
      if (kind === 'stop') res = await call('stop_task', taskId);
      else res = await callWithPassword('start_task', username, [taskId], '开始抢课');
    } catch (_) {
      res = { ok: false, error: unexpectedError(kind === 'stop' ? '停止任务时出现了意外问题。' : '启动任务时出现了意外问题。') };
    }
    state.taskActions.delete(taskId);
    if (!res.ok) {
      const error = normalizeError(res.error);
      if (error.code !== 'cancelled') {
        const retryable = isRetryable(error.code);
        const needsRefresh = error.code === 'task_active' || error.code === 'task_not_found';
        showToast({
          kind: 'error',
          message: (kind === 'stop' ? '停止任务没有成功：' : '启动任务没有成功：') + error.message,
          hint: error.hint,
          action: retryable ? { label: '重试', onClick: function () { void runTaskAction(taskId, kind); } } : null
        });
        if (needsRefresh) void refreshTasks();
      }
      renderTasks();
      updateCreateState();
      return;
    }
    const updated = normalizeTask(res.data || task);
    if (!updated.id) updated.id = task.id;
    if (!updated.username) updated.username = task.username;
    upsertTask(updated);
    rememberTaskStatus(updated);
    showToast({
      kind: 'success',
      message: kind === 'stop'
        ? '任务已停止。'
        : (updated.status === 'waiting' ? '任务已启动，到设定时间后会自动开始。' : '任务已开始抢课。')
    });
    void refreshTasks();
  }

  function openDeleteTaskModal(taskId) {
    const task = state.tasks.find(function (t) { return t.id === taskId; });
    if (!task || state.taskActions.has(taskId)) return;
    const info = statusInfo(task.status);
    const active = task.status === 'waiting' || task.status === 'running';
    const body = '<p class="confirm-question">确定要删除 <strong>账号 ' + esc(task.username) + '</strong> 的这个任务吗？</p>' +
      '<ul class="confirm-list">' +
        '<li>共 ' + task.courses.length + ' 门课程，当前状态：' + esc(info.label) + '。</li>' +
        (active ? '<li>这个任务正在等待或进行中，删除前会先停止它。</li>' : '') +
        '<li>删除后无法恢复，也不能再从这个任务“再次启动”。</li>' +
      '</ul>';
    openAsyncConfirm({
      title: '删除任务',
      bodyHtml: body,
      confirmLabel: '删除任务',
      busyLabel: '正在删除…',
      danger: true,
      action: function () { return call('delete_task', taskId); },
      onSuccess: function () {
        state.tasks = state.tasks.filter(function (t) { return t.id !== taskId; });
        state.taskActions.delete(taskId);
        state.taskStatusMemo.delete(taskId);
        renderTasks();
        updateCreateState();
        updateStepBadge();
        showToast({ kind: 'success', message: '任务已删除。' });
        const nextBtn = $('#tasksList [data-task-action]:not([disabled])');
        const title = $('#tasksTitle');
        if (nextBtn) { try { nextBtn.focus({ preventScroll: true }); } catch (_) { /* 忽略 */ } }
        else if (title) { try { title.focus({ preventScroll: true }); } catch (_) { /* 忽略 */ } }
        void refreshTasks();
      }
    });
  }

  /* ======================================================================
   * 15. 通用异步确认弹窗
   * ==================================================================== */
  function openAsyncConfirm(opts) {
    const titleId = nextId('modalTitle');
    const confirmLabel = opts.confirmLabel || '确定';
    const busyLabel = opts.busyLabel || '正在处理…';
    let busy = false;
    const html = '<div class="modal-head"><div><h2 class="modal-title" id="' + titleId + '">' + esc(opts.title || '请确认') + '</h2></div>' +
        '<button type="button" class="icon-btn modal-x" data-modal-close aria-label="关闭">' + ICON.x + '</button></div>' +
      '<div class="modal-body"><div class="confirm-body">' + (opts.bodyHtml || '') + '</div>' +
        '<div class="inline-error" data-confirm-error role="alert" hidden></div></div>' +
      '<div class="modal-foot"><button type="button" class="btn ghost" data-confirm-cancel>' + esc(opts.cancelLabel || '取消') + '</button>' +
        '<button type="button" class="btn ' + (opts.danger ? 'danger-solid' : 'primary') + '" data-confirm-ok>' + esc(confirmLabel) + '</button></div>';
    return openModal({
      type: 'confirm',
      html: html,
      className: 'modal-sm',
      labelledBy: titleId,
      backdropClose: true,
      canClose: function () { return !busy; },
      initialFocus: '[data-confirm-cancel]',
      onMount: function (card, close) {
        const okBtn = card.querySelector('[data-confirm-ok]');
        const cancelBtn = card.querySelector('[data-confirm-cancel]');
        const xBtn = card.querySelector('[data-modal-close]');
        const errBox = card.querySelector('[data-confirm-error]');
        function setBusy(b) {
          busy = b;
          okBtn.disabled = b;
          cancelBtn.disabled = b;
          xBtn.disabled = b;
          okBtn.textContent = b ? busyLabel : confirmLabel;
          card.setAttribute('aria-busy', b ? 'true' : 'false');
        }
        function cancel() {
          if (busy) return;
          close('cancel');
        }
        cancelBtn.addEventListener('click', cancel);
        xBtn.addEventListener('click', cancel);
        async function run() {
          if (busy) return;
          setBusy(true);
          hideInlineError(errBox);
          let res;
          try { res = await opts.action(); }
          catch (err) {
            console.error('[GDUTgrabber] 确认操作失败', err);
            res = { ok: false, error: unexpectedError('操作没有完成。') };
          }
          setBusy(false);
          if (!res || !res.ok) {
            if (res && res.error && res.error.code === 'cancelled') return;
            const error = normalizeError((res && res.error) || {});
            showErrorInto(errBox, error, isRetryable(error.code) ? run : null);
            return;
          }
          close('confirmed');
          if (typeof opts.onSuccess === 'function') {
            try { opts.onSuccess(res.data); }
            catch (err) { console.error('[GDUTgrabber] 确认后的刷新失败', err); }
          }
        }
        okBtn.addEventListener('click', run);
      }
    });
  }

  /* ======================================================================
   * 16. 课程详情弹窗
   * ==================================================================== */
  function lessonHtml(lesson) {
    const l = lesson && typeof lesson === 'object' ? lesson : {};
    const tags = [];
    if (l.term) tags.push(['学期', String(l.term)]);
    const week = Number(l.week);
    if (Number.isFinite(week) && week > 0) tags.push(['周次', '第 ' + week + ' 周']);
    const day = l.day === null || l.day === undefined ? null : Number(l.day);
    if (day !== null && Number.isInteger(day) && day >= 1 && day <= 7) tags.push(['星期', WEEKDAYS[day % 7]]);
    const sessions = Array.isArray(l.sessions)
      ? l.sessions
        .filter(function (s) { return s !== null && s !== undefined && s !== ''; })
        .map(function (s) { return Number(s); })
        .filter(function (s) { return Number.isFinite(s); })
      : [];
    if (sessions.length) tags.push(['节次', '第 ' + sessions.join('、') + ' 节']);
    if (l.content_type) tags.push(['内容', String(l.content_type)]);
    if (l.location_type) tags.push(['地点类型', String(l.location_type)]);
    if (l.location) tags.push(['地点', String(l.location)]);
    const teachers = Array.isArray(l.teachers) ? l.teachers.filter(Boolean).map(String) : [];
    if (teachers.length) tags.push(['教师', teachers.join('、')]);
    return '<li class="lesson-item">' +
      '<p class="lesson-name">' + esc(l.name || '未命名节次') + '</p>' +
      (tags.length
        ? '<dl class="lesson-tags">' + tags.map(function (t) {
          return '<div class="lesson-tag"><dt>' + esc(t[0]) + '</dt><dd>' + esc(t[1]) + '</dd></div>';
        }).join('') + '</dl>'
        : '') +
    '</li>';
  }

  function syncDetailAddButtons() {
    $$('[data-detail-add]').forEach(function (btn) {
      const id = btn.dataset.detailCourseId;
      const added = selectedList().some(function (c) { return String(c.id) === String(id); });
      btn.disabled = added;
      btn.textContent = added ? '已加入抢课清单' : '加入抢课清单';
    });
  }

  function openCourseDetail(courseId) {
    if (topModal()) return;
    const acc = currentAccount();
    if (!acc) {
      showToast({ kind: 'info', message: '还没有登录账号，请先在第 1 步登录账号。' });
      return;
    }
    const key = String(courseId);
    const course = state.search.results.find(function (c) { return String(c.id) === key; }) ||
      selectedList().find(function (c) { return String(c.id) === key; });
    if (!course) return;
    const titleId = nextId('modalTitle');
    const added = isSelected(course.id);
    const html = '<div class="modal-head"><div><h2 class="modal-title" id="' + titleId + '">课程详情</h2>' +
        '<p class="modal-sub">节次信息来自教务系统，供选课时参考。</p></div>' +
        '<button type="button" class="icon-btn modal-x" data-modal-close aria-label="关闭">' + ICON.x + '</button></div>' +
      '<div class="modal-body">' +
        '<div class="detail-course">' +
          '<h3 class="detail-name">' + esc(course.name || '未命名课程') + '</h3>' +
          '<p class="detail-sub">' + esc(courseLabel(course)) + (course.category ? ' · ' + esc(course.category) : '') + '</p>' +
          '<div class="detail-cap">' + capacityCell(course) + '</div>' +
          (course.note ? '<p class="detail-note">' + esc(course.note) + '</p>' : '') +
        '</div>' +
        '<div class="detail-body" data-detail-body><div class="detail-loading" role="status">正在加载节次信息…</div></div>' +
      '</div>' +
      '<div class="modal-foot">' +
        '<button type="button" class="btn secondary" data-detail-add data-detail-course-id="' + esc(key) + '"' + (added ? ' disabled' : '') + '>' +
          (added ? '已加入抢课清单' : '加入抢课清单') + '</button>' +
        '<button type="button" class="btn primary" data-modal-close>关闭</button>' +
      '</div>';
    let loadSeq = 0;
    openModal({
      type: 'detail',
      html: html,
      className: 'modal-md',
      labelledBy: titleId,
      backdropClose: true,
      initialFocus: '.modal-x',
      onMount: function (card, close) {
        $$('[data-modal-close]', card).forEach(function (b) {
          b.addEventListener('click', function () { close('close'); });
        });
        const addBtn = card.querySelector('[data-detail-add]');
        if (addBtn) {
          addBtn.addEventListener('click', function () {
            if (selectedList().some(function (c) { return String(c.id) === String(course.id); })) return;
            addCourseToSelected(course);
            syncDetailAddButtons();
          });
        }
        const body = card.querySelector('[data-detail-body]');
        const username = acc.username;
        async function load() {
          loadSeq += 1;
          const seq = loadSeq;
          if (!body) return;
          body.innerHTML = '<div class="detail-loading" role="status">正在加载节次信息…</div>';
          let res = await call('get_lessons', username, course.id);
          if (seq !== loadSeq || !card.isConnected) return;
          if (!res.ok && res.error && res.error.code === 'password_required') {
            const ok = await askPassword(username, '查看课程详情');
            if (seq !== loadSeq || !card.isConnected) return;
            if (!ok) {
              body.innerHTML = '<div class="empty-state small"><p>没有输入密码，暂时看不到节次信息。</p>' +
                '<button type="button" class="btn secondary sm detail-retry" data-retry-lessons>重新加载</button></div>';
              const retryLessons = body.querySelector('[data-retry-lessons]');
              if (retryLessons) retryLessons.addEventListener('click', function () { void load(); });
              return;
            }
            res = await call('get_lessons', username, course.id);
            if (seq !== loadSeq || !card.isConnected) return;
          }
          if (!res.ok) {
            if (res.error && res.error.code === 'cancelled') return;
            const error = normalizeError(res.error);
            const withRetry = isRetryable(error.code);
            body.innerHTML = errorBodyHtml(error, withRetry);
            const retryBtn = body.querySelector('[data-error-retry]');
            if (retryBtn) retryBtn.addEventListener('click', function () { void load(); });
            return;
          }
          const lessons = Array.isArray(res.data) ? res.data : [];
          body.innerHTML = lessons.length
            ? '<ul class="lesson-list">' + lessons.map(lessonHtml).join('') + '</ul>'
            : '<div class="empty-state small">这门课暂时没有节次信息。</div>';
        }
        void load();
      }
    });
  }

  /* ======================================================================
   * 17. 关于弹窗
   * ==================================================================== */
  const PROJECT_URL = 'https://github.com/Oblivionis7999/GDUTgrabber';
  const UPSTREAM_URL = 'https://github.com/GDUTMeow/gdut-course-grabber';
  const LICENSE_URL = 'https://www.gnu.org/licenses/agpl-3.0.html';

  function openAboutModal() {
    if (topModal()) return;
    const titleId = nextId('modalTitle');
    const keyring = state.keyring || { available: false, backend: '' };
    const platformName = state.platform === 'win32' ? 'Windows'
      : (state.platform === 'darwin' ? 'macOS' : (state.platform === 'linux' ? 'Linux' : ''));
    const version = state.version || '未知';
    const html = '<div class="modal-head"><div><h2 class="modal-title" id="' + titleId + '">关于 GDUTgrabber</h2></div>' +
        '<button type="button" class="icon-btn modal-x" data-modal-close aria-label="关闭">' + ICON.x + '</button></div>' +
      '<div class="modal-body about-body">' +
        '<div class="about-hero">' +
          '<img src="assets/logo.svg" width="56" height="56" alt="">' +
          '<div>' +
            '<p class="about-name">GDUTgrabber <span class="chip primary">v' + esc(version) + '</span></p>' +
            '<p class="muted">广工选课小助手 · 轻量、开箱即用的桌面抢课工具' + (platformName ? ' · ' + esc(platformName) + ' 版' : '') + '</p>' +
          '</div>' +
        '</div>' +
        '<section class="about-section">' +
          '<h3>开源与署名</h3>' +
          '<p>本程序基于 <strong>GDUTCourseGrabber</strong> 修改而来，感谢原项目作者和所有贡献者。程序遵循 <strong>GNU Affero General Public License v3.0（AGPL-3.0）</strong> 发布：你可以自由使用、修改和再分发，但需要保留同样的开源许可。</p>' +
          '<div class="about-links">' +
            '<button type="button" class="btn secondary sm" data-open-url="' + PROJECT_URL + '">' + ICON.link + '<span>项目主页（GitHub）</span>' + ICON.external + '</button>' +
            '<button type="button" class="btn secondary sm" data-open-url="' + UPSTREAM_URL + '">' + ICON.link + '<span>上游项目 GDUTCourseGrabber</span>' + ICON.external + '</button>' +
            '<button type="button" class="btn secondary sm" data-open-url="' + LICENSE_URL + '">' + ICON.link + '<span>查看 AGPL-3.0 许可证</span>' + ICON.external + '</button>' +
          '</div>' +
        '</section>' +
        '<section class="about-section">' +
          '<h3>日志与数据</h3>' +
          '<p>日志里不会记录你的密码，也不会记录完整的网络请求地址。遇到问题时可以打开日志目录查看记录。</p>' +
          '<div class="about-row">' +
            '<button type="button" class="btn secondary sm" id="aboutOpenLog">' + ICON.folder + '<span>打开日志目录</span></button>' +
            '<span class="muted small" id="aboutLogPath" role="status"></span>' +
          '</div>' +
          '<p class="about-keyring">' + (keyring.available
            ? '系统密码保险箱：可用。密码会保存在系统凭据保险箱里，不会以明文写入程序数据目录。'
            : '系统密码保险箱：不可用。密码只会在本次打开期间保留，关闭程序后需要重新输入。') + '</p>' +
        '</section>' +
      '</div>' +
      '<div class="modal-foot"><button type="button" class="btn primary" data-modal-close>关闭</button></div>';
    openModal({
      type: 'about',
      html: html,
      className: 'modal-lg',
      labelledBy: titleId,
      backdropClose: true,
      initialFocus: '.modal-x',
      onMount: function (card, close) {
        $$('[data-modal-close]', card).forEach(function (b) {
          b.addEventListener('click', function () { close('close'); });
        });
        card.addEventListener('click', async function (e) {
          const urlBtn = e.target.closest('[data-open-url]');
          if (urlBtn) {
            if (urlBtn.disabled) return;
            urlBtn.disabled = true;
            let res;
            try { res = await call('open_url', urlBtn.dataset.openUrl); }
            catch (_) { res = { ok: false, error: unexpectedError('打开链接时出现了意外问题。') }; }
            urlBtn.disabled = false;
            if (!res.ok) toastApiError(res.error, '没能打开链接');
            return;
          }
          const logBtn = e.target.closest('#aboutOpenLog');
          if (logBtn) {
            if (logBtn.disabled) return;
            const label = logBtn.querySelector('span');
            logBtn.disabled = true;
            if (label) label.textContent = '正在打开…';
            let res;
            try { res = await call('open_log_dir'); }
            catch (_) { res = { ok: false, error: unexpectedError('打开日志目录时出现了意外问题。') }; }
            logBtn.disabled = false;
            if (label) label.textContent = '打开日志目录';
            if (!res.ok) { toastApiError(res.error, '没能打开日志目录'); return; }
            const pathEl = card.querySelector('#aboutLogPath');
            if (pathEl) pathEl.textContent = res.data ? '已打开：' + String(res.data) : '已打开日志目录。';
            showToast({ kind: 'success', message: '已打开日志目录。' });
            try { logBtn.focus({ preventScroll: true }); } catch (_) { /* 忽略 */ }
          }
        });
      }
    });
  }

  /* ======================================================================
   * 18. 事件绑定与启动
   * ==================================================================== */
  function bindEvents() {
    document.addEventListener('keydown', onGlobalKeydown, true);
    document.addEventListener('focusin', function (e) {
      const t = e.target;
      if (!t || t === document.body || t === document.documentElement) return;
      state.lastFocused = t;
      if (state.pendingTaskFocus && !(t.closest && t.closest('#tasksList'))) state.pendingTaskFocus = null;
    });

    function on(id, type, handler) {
      const el = document.getElementById(id);
      if (el) el.addEventListener(type, handler);
    }

    on('bootRetryBtn', 'click', function () {
      if (state.booting) return;
      const box = $('#bootError');
      const screen = $('#bootScreen');
      if (box) box.hidden = true;
      if (screen) screen.hidden = false;
      void boot();
    });
    on('btnGuide', 'click', function () { void toggleGuide(); });
    on('dismissGuideBtn', 'click', function () { void toggleGuide(); });
    on('btnAbout', 'click', openAboutModal);

    // 步骤条与“下一步”按钮
    const stepper = $('#stepperNav');
    if (stepper) {
      stepper.addEventListener('click', function (e) {
        const btn = e.target.closest('.step-btn');
        if (!btn) return;
        requestStep(btn.dataset.step);
      });
    }
    const workspace = $('#workspace');
    if (workspace) {
      workspace.addEventListener('click', function (e) {
        const btn = e.target.closest('[data-goto-step]');
        if (!btn) return;
        requestStep(btn.dataset.gotoStep, { focusPanel: btn.dataset.focusPanel === 'true' });
      });
    }

    // 第 1 步
    on('toggleAddForm', 'click', function () { setAddFormOpen(!state.addFormOpen, { focus: true }); });
    on('addCancel', 'click', cancelAddForm);
    on('addForm', 'submit', function (e) { e.preventDefault(); void submitAddAccount(); });
    on('inlinePasswordForm', 'submit', function (e) { e.preventDefault(); void submitInlinePassword(); });
    const accountList = $('#accountList');
    if (accountList) {
      accountList.addEventListener('click', function (e) {
        const removeBtn = e.target.closest('[data-account-remove]');
        if (removeBtn) { openRemoveAccountModal(removeBtn.dataset.accountRemove); return; }
        const sel = e.target.closest('[data-account-select]');
        if (sel) void selectAccount(sel.dataset.accountSelect);
      });
    }

    // 第 2 步
    on('searchForm', 'submit', function (e) { e.preventDefault(); void handleSearchSubmit(); });
    on('loadMoreBtn', 'click', handleLoadMore);
    on('searchNotice', 'click', function (e) {
      const btn = e.target.closest('[data-notice-action]');
      if (!btn) return;
      if (btn.dataset.noticeAction === 'to-login') requestStep(1, { focusPanel: true });
      else if (btn.dataset.noticeAction === 'enter-password') void enterPasswordForSearch();
    });
    const resultsBody = $('#resultsBody');
    if (resultsBody) {
      resultsBody.addEventListener('click', function (e) {
        const addBtn = e.target.closest('[data-add-course]');
        if (addBtn) {
          if (addBtn.disabled) return;
          const course = findSearchCourse(addBtn.dataset.addCourse);
          if (course) addCourseToSelected(course);
          return;
        }
        const detailBtn = e.target.closest('[data-course-detail]');
        if (detailBtn) openCourseDetail(detailBtn.dataset.courseDetail);
      });
    }
    const selectedListEl = $('#selectedList');
    if (selectedListEl) {
      selectedListEl.addEventListener('click', function (e) {
        const btn = e.target.closest('[data-selected-action]');
        if (!btn || btn.disabled) return;
        const action = btn.dataset.selectedAction;
        const courseId = btn.dataset.selectedCourseId;
        if (action === 'up') moveSelected(courseId, 'up');
        else if (action === 'down') moveSelected(courseId, 'down');
        else if (action === 'remove') removeSelected(courseId);
      });
    }

    // 第 3 步
    on('startAtInput', 'input', handleStartAtInput);
    on('startAtInput', 'change', handleStartAtInput);
    on('resetTimeBtn', 'click', resetStartTime);
    on('priorityMode', 'change', onPriorityChange);
    on('retryMode', 'change', onRetryChange);
    on('delayInput', 'input', onDelayInput);
    on('delayInput', 'change', onDelayCommit);

    // 第 4 步
    on('createTaskBtn', 'click', function () { void createTask(); });
    on('refreshTasksBtn', 'click', function () { void refreshTasks(); });
    const tasksListEl = $('#tasksList');
    if (tasksListEl) {
      tasksListEl.addEventListener('click', function (e) {
        const btn = e.target.closest('[data-task-action]');
        if (!btn || btn.disabled) return;
        const card = btn.closest('[data-task-id]');
        if (!card) return;
        const taskId = card.dataset.taskId;
        const action = btn.dataset.taskAction;
        if (action === 'delete') openDeleteTaskModal(taskId);
        else if (action === 'start' || action === 'stop') void runTaskAction(taskId, action);
      });
    }

    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible' && state.booted) {
        void refreshTasks();
        tick();
      }
    });
  }

  function init() {
    bindEvents();
    watchForApi();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
