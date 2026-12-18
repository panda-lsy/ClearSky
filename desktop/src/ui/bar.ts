import './fonts';
import './bar.css';
import logo from '../../assets/tray.png';
import { applyI18n, resolveLocale, t, type Locale } from '../shared/i18n';
import type { BarMode, EngineEvent } from '../shared/ipc';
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
const pillStatus = $('.pill__status');
const stopBtn = $<HTMLButtonElement>('[data-action="stop"]');
$<HTMLImageElement>('.ask__logo').src = logo;

const cancelVoice = $<HTMLButtonElement>('[data-action="voice-cancel"]');
const mics = [...document.querySelectorAll<HTMLButtonElement>('.mic')]; // the bar's and the pill's

let locale: Locale = resolveLocale('auto');
let mode: BarMode = 'idle';
let listening = false;
let voiceCapture = false;
let wakeNames = '';

function primaryWakeName(): string {
  return (
    wakeNames
      .split(/[,，、;；\n]+/)
      .map((s) => s.trim())
      .find(Boolean) ?? ''
  );
}

function applyLocale(setting: string): void {
  locale = resolveLocale(setting);
  applyI18n(locale);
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
  context.hidden = true;
  stopBtn.disabled = false;
  pillStatus.textContent = t(locale, 'bar.pill.looking');
  setMode('working');
}

function setMode(next: BarMode): void {
  mode = next;
  root.dataset.mode = next;
  confirmBox.hidden = next !== 'confirm';
  answer.hidden = next !== 'done';
  if (next === 'working') sendLayout();
  else requestAnimationFrame(sendLayout);
  if (next === 'confirm') $<HTMLButtonElement>('[data-action="allow"]').focus();
}

function sendLayout(): void {
  if (mode === 'working') {
    api.layout(mode, 0);
    return;
  }
  const h = Math.ceil(card.getBoundingClientRect().height);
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
  answerText.textContent = '';
}

function decide(ok: boolean): void {
  api.command('task.confirm', { ok });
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
      stopBtn.disabled = false;
      if (mode === 'working' || mode === 'confirm') setMode('done'); // also covers an engine restart
    }
  },
  finished: (event) => {
    stopBtn.disabled = false;
    const text = String(event.answer ?? '');
    answerText.textContent = text;
    answerText.toggleAttribute('hidden', !text);
    setMode('done');
  },
  'theme.changed': (event) => {
    applyTheme(String(event.ui_theme ?? 'auto'));
  },
};

api.onEvent((event) => handlers[event.type]?.(event));

document.addEventListener('click', (event) => {
  const action = (event.target as HTMLElement).closest<HTMLElement>(
    '[data-action]',
  )?.dataset.action;
  if (action === 'settings') api.ui('settings:open');
  if (action === 'mic') {
    if (listening)
      api.command('voice.stop', { cancel: true }); // mute
    else api.command('voice.start');
  }
  if (action === 'stop') {
    stopBtn.disabled = true;
    pillStatus.textContent = locale === 'zh-CN' ? '正在停止…' : 'Stopping…';
    api.command('task.stop');
  }
  if (action === 'voice-cancel') {
    api.command('voice.cancel');
    api.ui('bar:hide');
  }
  if (action === 'allow') decide(true);
  if (action === 'deny') decide(false);
  if (action === 'new-chat') {
    api.command('chat.new');
    clearRun();
    heard.textContent = '';
    setMode('idle');
  }
});

document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return;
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
    wake_names?: string;
  };
  wakeNames = res.wake_names ?? '';
  if (res.ui_theme) applyTheme(res.ui_theme);
  if (res.ui_language) applyLocale(res.ui_language);
  setListening(Boolean(res.listening));
});
