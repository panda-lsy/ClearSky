import './fonts';
import './bar.css';
import logo from '../../assets/tray.png';
import {
  applyI18n,
  resolveLocale,
  t,
  type Locale,
  type MessageKey,
} from '../shared/i18n';
import {
  PERMISSION_MODES,
  type BarMode,
  type EngineEvent,
  type PermissionMode,
} from '../shared/ipc';
import { renderMarkdown } from '../shared/markdown';
import { applyTheme } from '../shared/theme';

// OpenSky is driven by voice: the microphone is always on, and the bar shows what it heard,
// what it is doing and what it found. There is nothing to type.

const FEED_LINES = 6;
const api = window.opensky;
const $ = <T extends HTMLElement>(selector: string) =>
  document.querySelector<T>(selector)!;

const root = $('.bar');
const card = $('.card');
const heard = $('.heard');
const context = $('.context');
const feed = $('.feed');
const confirmBox = $('.confirm');
const confirmText = $('.confirm__text');
const answer = $('.answer');
const answerText = $('.answer__text');
const pillOrb = $('.pill__orb');
const pillStatus = $('.pill__status');
const pauseBtn = $<HTMLButtonElement>('[data-action="pause"]');
const resumeBtn = $<HTMLButtonElement>('[data-action="resume"]');
const endBtn = $<HTMLButtonElement>('[data-action="force-stop"]');
const permBtns = [
  ...document.querySelectorAll<HTMLButtonElement>(
    '[data-action="permission-menu"]',
  ),
];
const permMenus = [
  ...document.querySelectorAll<HTMLElement>('[data-perm-menu]'),
];
const persistentBtns = [
  ...document.querySelectorAll<HTMLButtonElement>(
    '[data-action="persistent-toggle"]',
  ),
];
$<HTMLImageElement>('.ask__logo').src = logo;

const cancelVoice = $<HTMLButtonElement>('[data-action="voice-cancel"]');
const mics = [...document.querySelectorAll<HTMLButtonElement>('.mic')]; // the bar's and the pill's

const PERM_KEY: Record<PermissionMode, MessageKey> = {
  approve: 'bar.perm.approve',
  auto: 'bar.perm.auto',
  full: 'bar.perm.full',
  unrestricted: 'bar.perm.unrestricted',
};

function shieldSvg(modeName: PermissionMode, size = 18): string {
  const outer =
    '<path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" d="M12 3 5 6v5.5c0 4.4 3 8.1 7 9.5 4-1.4 7-5.1 7-9.5V6l-7-3Z"/>';
  if (modeName === 'approve') {
    return `<svg viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true">${outer}<path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" d="m9.2 12.1 1.9 1.9 3.8-4"/></svg>`;
  }
  if (modeName === 'auto') {
    return `<svg viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true">${outer}<text x="12" y="15.2" text-anchor="middle" font-size="9.5" font-weight="700" fill="currentColor" font-family="system-ui, sans-serif">A</text></svg>`;
  }
  return `<svg viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true">${outer}<path fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" d="M12 8.2v4.3"/><circle cx="12" cy="15.7" r="1.1" fill="currentColor"/></svg>`;
}

const CHECK_SVG =
  '<svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="m5.5 12.5 4.2 4.2 8.8-9"/></svg>';

let locale: Locale = resolveLocale('auto');
let mode: BarMode = 'idle';
let permissionMode: PermissionMode = 'auto';
let openMenuSurface: 'card' | 'pill' | null = null;
let paused = false;
let listening = false;
let voiceCapture = false;
let wakeNames = '';
let persistentMode = false;
let steerFlashTimer: number | undefined;
const pillEl = $<HTMLElement>('.pill');

function setPersistentMode(on: boolean): void {
  persistentMode = on;
  for (const btn of persistentBtns) {
    btn.setAttribute('aria-pressed', String(on));
  }
}

function primaryWakeName(): string {
  return (
    wakeNames
      .split(/[,，、;；\n]+/)
      .map((s) => s.trim())
      .find(Boolean) ?? ''
  );
}

function renderPermission(): void {
  const currentLabel = t(locale, PERM_KEY[permissionMode]);
  const titleText = `${t(locale, 'bar.perm.title')} (${currentLabel})`;
  for (const btn of permBtns) {
    btn.dataset.mode = permissionMode;
    btn.title = titleText;
    btn.setAttribute('aria-label', titleText);
    btn.setAttribute(
      'aria-expanded',
      String(openMenuSurface === btn.dataset.surface),
    );
    btn.innerHTML = shieldSvg(
      permissionMode,
      btn.dataset.surface === 'pill' ? 17 : 19,
    );
  }
  for (const menu of permMenus) {
    const surface = menu.dataset.permMenu as 'card' | 'pill';
    menu.hidden = openMenuSurface !== surface;
    menu.replaceChildren();
    for (const itemMode of PERMISSION_MODES) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'perm-menu__item';
      btn.role = 'menuitemradio';
      btn.dataset.action = 'permission-pick';
      btn.dataset.mode = itemMode;
      btn.setAttribute('aria-checked', String(itemMode === permissionMode));

      const icon = document.createElement('span');
      icon.className = 'perm-menu__icon';
      icon.innerHTML = shieldSvg(itemMode, 16);

      const label = document.createElement('span');
      label.className = 'perm-menu__label';
      label.textContent = t(locale, PERM_KEY[itemMode]);

      const check = document.createElement('span');
      check.className = 'perm-menu__check';
      check.innerHTML = CHECK_SVG;

      btn.append(icon, label, check);
      menu.append(btn);
    }
  }
}

function closePermissionMenu(): void {
  if (!openMenuSurface) return;
  openMenuSurface = null;
  renderPermission();
  sendLayout();
}

function togglePermissionMenu(surface: 'card' | 'pill'): void {
  openMenuSurface = openMenuSurface === surface ? null : surface;
  renderPermission();
  requestAnimationFrame(sendLayout);
}

function setPermissionMode(next: unknown): void {
  const raw = String(next ?? 'auto');
  if ((PERMISSION_MODES as readonly string[]).includes(raw)) {
    permissionMode = raw as PermissionMode;
  }
  renderPermission();
}

function renderPauseState(): void {
  pillOrb.dataset.paused = String(paused);
  pauseBtn.hidden = paused;
  resumeBtn.hidden = !paused;
  endBtn.hidden = !paused;
}

function setPaused(on: boolean): void {
  paused = on;
  renderPauseState();
  if (on) pillStatus.textContent = t(locale, 'bar.pill.pausedStatus');
}

function applyLocale(setting: string): void {
  locale = resolveLocale(setting);
  applyI18n(locale);
  renderPermission();
  renderPauseState();
  setListening(listening);
}

function setListening(on: boolean): void {
  listening = on;
  cancelVoice.hidden = !voiceCapture;
  cancelVoice.textContent = locale === 'zh-CN' ? '取消' : 'Cancel';
  root.dataset.listening = String(on);
  for (const mic of mics) {
    mic.setAttribute('aria-pressed', String(on));
    mic.setAttribute(
      'aria-label',
      t(locale, on ? 'bar.mic.off' : 'bar.mic.on'),
    );
    if (!on) mic.style.setProperty('--level', '0');
  }
  const custom = primaryWakeName();
  heard.dataset.hint = voiceCapture
    ? locale === 'zh-CN'
      ? '在听，请说。'
      : 'Listening. Speak now.'
    : on
      ? custom
        ? t(locale, 'bar.hint.listeningCustom', { name: custom })
        : t(locale, 'bar.hint.listening')
      : t(locale, 'bar.hint.muted');
}

function startWorking(): void {
  clearRun();
  closePermissionMenu();
  context.hidden = true;
  pauseBtn.disabled = false;
  resumeBtn.disabled = false;
  endBtn.disabled = false;
  setPaused(false);
  pillStatus.textContent = t(locale, 'bar.pill.looking');
  setMode('working');
}

function setMode(next: BarMode): void {
  mode = next;
  openMenuSurface = null;
  renderPermission();
  root.dataset.mode = next;
  confirmBox.hidden = next !== 'confirm';
  answer.hidden = next !== 'done';
  if (next === 'working') sendLayout();
  else requestAnimationFrame(sendLayout);
  if (next === 'confirm') $<HTMLButtonElement>('[data-action="allow"]').focus();
}

function sendLayout(): void {
  if (mode === 'working') {
    api.layout(mode, openMenuSurface === 'pill' ? 270 : 0);
    return;
  }
  const cardRect = card.getBoundingClientRect();
  let bottom = cardRect.bottom;
  if (openMenuSurface === 'card') {
    const menu = document.querySelector<HTMLElement>('[data-perm-menu="card"]');
    if (menu && !menu.hidden) {
      bottom = Math.max(bottom, menu.getBoundingClientRect().bottom);
    }
  }
  const h = Math.ceil(bottom - cardRect.top);
  if (h <= 0) return;
  api.layout(mode, h + 36);
}

function note(kind: string, text: string): void {
  if (!text || feed.lastElementChild?.textContent === text) return;
  const line = document.createElement('li');
  line.dataset.kind = kind;
  line.textContent = text;
  feed.append(line);
  while (feed.children.length > FEED_LINES) feed.firstElementChild?.remove();
  pillStatus.textContent = text;
}

function clearRun(): void {
  feed.replaceChildren();
  answerText.replaceChildren();
}

let currentReviewId = '';
function decide(ok: boolean): void {
  if (mode !== 'confirm') return;
  api.command('task.confirm', { ok, review_id: currentReviewId });
  currentReviewId = '';
  setMode('working');
}

const handlers: Record<string, (event: EngineEvent) => void> = {
  'locale.changed': (event) => applyLocale(String(event.ui_language ?? 'auto')),
  'wake.changed': (event) => {
    wakeNames = String(event.wake_names ?? '');
    setListening(listening);
  },
  'voice.capture': (event) => {
    voiceCapture = Boolean(event.on);
    setListening(listening);
    if (!voiceCapture && event.timed_out && mode === 'idle') api.ui('bar:hide');
  },
  summon: (event) => {
    if (mode === 'working' || mode === 'confirm') return;
    voiceCapture = Boolean(event.voice);
    setListening(listening);
    const label = String(event.label ?? '');
    context.textContent = label;
    context.hidden = !label;
    heard.textContent = '';
    if (mode === 'done') clearRun();
    setMode('idle');
  },
  status: (event) => note('status', String(event.text ?? '')),
  tool: (event) => note('tool', String(event.text ?? '')),
  say: (event) => note('say', String(event.text ?? '')),
  error: (event) => note('error', String(event.text ?? '')),
  confirm: (event) => {
    currentReviewId = String(event.review_id ?? '');
    confirmText.textContent = String(event.text ?? '');
    setMode('confirm');
  },
  recording: (event) => setListening(Boolean(event.on)),
  level: (event) => {
    const level = String(Math.min(Number(event.value) || 0, 0.2));
    for (const mic of mics) mic.style.setProperty('--level', level);
  },
  transcript: (event) => {
    voiceCapture = false;
    setListening(listening);
    const text = String(event.text ?? '');
    if (mode === 'working' || mode === 'confirm')
      note('you', text && `“${text}”`); // a change, said mid-task
    else heard.textContent = text;
  },
  working: (event) => {
    if (event.on && mode !== 'working') startWorking();
    if (!event.on) {
      pauseBtn.disabled = false;
      resumeBtn.disabled = false;
      endBtn.disabled = false;
      setPaused(false);
      if (mode === 'working' || mode === 'confirm') setMode('done'); // also covers an engine restart
    }
  },
  paused: (event) => {
    setPaused(Boolean(event.on));
  },
  finished: (event) => {
    pauseBtn.disabled = false;
    resumeBtn.disabled = false;
    endBtn.disabled = false;
    setPaused(false);
    const text = String(event.answer ?? '');
    renderMarkdown(answerText, text);
    answerText.toggleAttribute('hidden', !text);
    setMode('done');
  },
  'theme.changed': (event) => {
    applyTheme(String(event.ui_theme ?? 'auto'));
  },
  'permission.changed': (event) => {
    setPermissionMode(event.permission_mode);
  },
  'persistent.changed': (event) => {
    setPersistentMode(Boolean(event.persistent_mode));
  },
  'persistent.tick': (event) => {
    const round = Number(event.round ?? 1);
    const maxRounds = Number(event.max_rounds ?? 20);
    const capped = Boolean(event.capped);
    pillStatus.textContent = capped
      ? locale === 'zh-CN'
        ? `持久模式已达上限 (${round}/${maxRounds})`
        : `Persistent cap reached (${round}/${maxRounds})`
      : locale === 'zh-CN'
        ? `持久模式 · 第 ${round}/${maxRounds} 轮`
        : `Persistent · ${round}/${maxRounds}`;
  },
  steer: (event) => {
    const text = String(event.text ?? '').trim();
    if (!text) return;
    pillStatus.textContent =
      locale === 'zh-CN' ? `已收到纠偏：${text}` : `Steering: ${text}`;
    pillEl.classList.add('pill--steer');
    window.clearTimeout(steerFlashTimer);
    steerFlashTimer = window.setTimeout(
      () => pillEl.classList.remove('pill--steer'),
      1800,
    );
  },
};

api.onEvent((event) => handlers[event.type]?.(event));

document.addEventListener('click', (event) => {
  const target = event.target as HTMLElement;
  const actionEl = target.closest<HTMLElement>('[data-action]');
  const action = actionEl?.dataset.action;

  if (action === 'permission-menu') {
    const surface = actionEl?.dataset.surface as 'card' | 'pill' | undefined;
    if (surface) togglePermissionMenu(surface);
    return;
  }
  if (action === 'permission-pick') {
    const picked = actionEl?.dataset.mode;
    if (picked) {
      setPermissionMode(picked);
      api.command('permission.set', { mode: picked });
    }
    closePermissionMenu();
    return;
  }
  if (openMenuSurface && !target.closest('.perm-wrap')) {
    closePermissionMenu();
  }

  if (action === 'settings') api.ui('settings:open');
  if (action === 'persistent-toggle') {
    const next = !persistentMode;
    setPersistentMode(next);
    api.command('persistent.set', { enabled: next });
  }
  if (action === 'mic') {
    if (listening)
      api.command('voice.stop', { cancel: true }); // mute
    else api.command('voice.start');
  }
  if (action === 'pause') {
    setPaused(true);
    api.command('task.pause');
  }
  if (action === 'resume') {
    setPaused(false);
    pillStatus.textContent = locale === 'zh-CN' ? '正在继续…' : 'Continuing…';
    api.command('task.resume');
  }
  if (action === 'force-stop') {
    pauseBtn.disabled = true;
    resumeBtn.disabled = true;
    endBtn.disabled = true;
    setPaused(false);
    pillStatus.textContent = locale === 'zh-CN' ? '正在结束…' : 'Stopping…';
    api.command('task.stop');
  }
  if (action === 'voice-cancel') {
    api.command('voice.cancel');
    api.ui('bar:hide');
  }
  if (action === 'allow' && event.isTrusted) decide(true);
  if (action === 'deny') decide(false);
  if (action === 'new-chat') {
    closePermissionMenu();
    api.command('chat.new', mode === 'working' ? { force: true } : {});
    clearRun();
    heard.textContent = '';
    setPaused(false);
    setMode('idle');
  }
});

document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return;
  if (openMenuSurface) {
    closePermissionMenu();
    return;
  }
  if (mode === 'confirm') decide(false);
  else if (mode === 'idle' || mode === 'done') {
    if (voiceCapture) api.command('voice.cancel');
    api.ui('bar:hide');
  }
});

new ResizeObserver(() => {
  if (mode !== 'working') sendLayout();
}).observe(card);
applyTheme('auto');
applyLocale('auto');
setMode('idle');
// The engine may have opened the microphone before this page loaded.
void api.request('hello').then((hello) => {
  const res = hello as {
    listening?: boolean;
    ui_language?: string;
    ui_theme?: string;
    permission_mode?: string;
    persistent_mode?: boolean;
    wake_names?: string;
  };
  wakeNames = res.wake_names ?? '';
  if (res.ui_theme) applyTheme(res.ui_theme);
  if (res.ui_language) applyLocale(res.ui_language);
  if (res.permission_mode) setPermissionMode(res.permission_mode);
  setPersistentMode(Boolean(res.persistent_mode));
  setListening(Boolean(res.listening));
});
