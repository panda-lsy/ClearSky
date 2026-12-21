// The always-visible dot at the top of the screen: grey when muted, blue while listening,
// amber while working; it swells with the voice it hears. A click opens the bar.
import { resolveLocale, t, type Locale } from '../shared/i18n';
import type { EngineEvent } from '../shared/ipc';
import { applyTheme } from '../shared/theme';

const api = window.opensky;
const beacon = document.querySelector<HTMLButtonElement>('.beacon')!;
let locale: Locale = resolveLocale('auto');
const hint = document.querySelector<HTMLButtonElement>('.voice-hint')!;
let asrReady: boolean | undefined;
let voiceStarting = true;
let hintVisible = false;
let dismissed = false;
let listening = false;
let working = false;

function show(): void {
  beacon.dataset.state = working
    ? 'working'
    : listening
      ? 'listening'
      : 'muted';
  beacon.setAttribute('aria-label', t(locale, 'beacon.aria'));
  beacon.title = working
    ? t(locale, 'beacon.working')
    : listening
      ? t(locale, 'beacon.listening')
      : t(locale, 'beacon.muted');
  if (!listening) beacon.style.setProperty('--level', '0');
  const visible =
    asrReady === false &&
    !voiceStarting &&
    !working &&
    !listening &&
    !dismissed;
  hint.textContent =
    locale === 'zh-CN'
      ? '语音识别尚未就绪。点此设置，仍可打字。'
      : 'Speech recognition is not ready. Open Settings, or type instead.';
  hint.hidden = !visible;
  if (visible !== hintVisible) {
    hintVisible = visible;
    api.ui(visible ? 'beacon:hint-show' : 'beacon:hint-hide');
  }
}

async function refreshReadiness(): Promise<void> {
  try {
    const hello = (await api.request('hello')) as {
      asr_ready?: boolean;
      voice_starting?: boolean;
      listening?: boolean;
      ui_language?: string;
      ui_theme?: string;
    };
    if (hello.asr_ready === true) dismissed = false;
    asrReady = hello.asr_ready;
    voiceStarting = Boolean(hello.voice_starting);
    if (hello.ui_theme) applyTheme(hello.ui_theme);
    locale = resolveLocale(hello.ui_language ?? 'auto');
    document.documentElement.lang = locale;
    listening = Boolean(hello.listening);
    show();
  } catch {
    // Engine may be restarting. Do not mistake a connection error for a missing model.
  }
}

const handlers: Record<string, (event: EngineEvent) => void> = {
  'asr.readiness': (event) => {
    if (typeof event.voice_starting === 'boolean')
      voiceStarting = event.voice_starting;
    void refreshReadiness();
  },
  'asr.progress': (event) => {
    if (
      ['done', 'error', 'cancelled', 'complete'].includes(String(event.status))
    )
      void refreshReadiness();
  },
  'locale.changed': (event) => {
    locale = resolveLocale(String(event.ui_language ?? 'auto'));
    document.documentElement.lang = locale;
    show();
  },
  'theme.changed': (event) => {
    applyTheme(String(event.ui_theme ?? 'auto'));
  },
  recording: (event) => {
    listening = Boolean(event.on);
    show();
  },
  working: (event) => {
    working = Boolean(event.on);
    show();
  },
  level: (event) => {
    if (listening)
      beacon.style.setProperty(
        '--level',
        String(Math.min(Number(event.value) || 0, 0.2)),
      );
  },
};

api.onEvent((event) => handlers[event.type]?.(event));
applyTheme('auto');

let pointerOverCount = 0;
let dragOrigin: { x: number; y: number } | null = null;
let dragging = false;
let suppressNextClick = false;

function enterInteractive(): void {
  pointerOverCount += 1;
  api.ui('beacon:hit-enter');
}

function leaveInteractive(): void {
  pointerOverCount = Math.max(0, pointerOverCount - 1);
  if (pointerOverCount === 0 && !dragOrigin) {
    api.ui('beacon:hit-leave');
  }
}

for (const el of [beacon, hint]) {
  el.addEventListener('pointerenter', enterInteractive);
  el.addEventListener('pointerleave', leaveInteractive);
}

beacon.addEventListener('pointerdown', (event) => {
  if (event.button !== 0) return;
  dragOrigin = { x: event.screenX, y: event.screenY };
  dragging = false;
  beacon.setPointerCapture(event.pointerId);
  api.ui('beacon:hit-enter');
  api.ui('beacon:drag-start');
});

beacon.addEventListener('pointermove', (event) => {
  if (!dragOrigin) return;
  const dx = event.screenX - dragOrigin.x;
  const dy = event.screenY - dragOrigin.y;
  if (!dragging && Math.hypot(dx, dy) >= 4) {
    dragging = true;
    beacon.dataset.dragging = 'true';
  }
  if (dragging) {
    api.ui('beacon:drag-move', { dx, dy });
  }
});

function finishDrag(event: PointerEvent): void {
  if (!dragOrigin) return;
  if (beacon.hasPointerCapture(event.pointerId)) {
    beacon.releasePointerCapture(event.pointerId);
  }
  const wasDragging = dragging;
  dragOrigin = null;
  dragging = false;
  delete beacon.dataset.dragging;
  api.ui('beacon:drag-end');
  if (wasDragging) {
    suppressNextClick = true;
    window.setTimeout(() => {
      suppressNextClick = false;
    }, 120);
  }
  if (pointerOverCount === 0) {
    api.ui('beacon:hit-leave');
  }
}

beacon.addEventListener('pointerup', finishDrag);
beacon.addEventListener('pointercancel', finishDrag);

beacon.addEventListener('click', () => {
  if (suppressNextClick) return;
  api.ui('bar:show');
});
beacon.addEventListener('contextmenu', (event) => {
  event.preventDefault();
  api.ui('beacon:menu');
});
show();
hint.addEventListener('click', () => {
  dismissed = true;
  show();
  api.ui('beacon:settings');
});
void refreshReadiness();
