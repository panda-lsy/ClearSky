// The always-visible dot at the top of the screen: grey when muted, blue while listening,
// amber while working; it swells with the voice it hears. A click opens the bar.
import { resolveLocale, t, type Locale } from '../shared/i18n';
import type { EngineEvent } from '../shared/ipc';

const api = window.opensky;
const beacon = document.querySelector<HTMLButtonElement>('.beacon')!;
let locale: Locale = resolveLocale('auto');
let listening = false;
let working = false;

function show(): void {
  beacon.dataset.state = working ? 'working' : listening ? 'listening' : 'muted';
  beacon.setAttribute('aria-label', t(locale, 'beacon.aria'));
  beacon.title = working ? t(locale, 'beacon.working') : listening ? t(locale, 'beacon.listening') : t(locale, 'beacon.muted');
  if (!listening) beacon.style.setProperty('--level', '0');
}

const handlers: Record<string, (event: EngineEvent) => void> = {
  'locale.changed': (event) => {
    locale = resolveLocale(String(event.ui_language ?? 'auto'));
    document.documentElement.lang = locale;
    show();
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
    if (listening) beacon.style.setProperty('--level', String(Math.min(Number(event.value) || 0, 0.2)));
  },
};

api.onEvent((event) => handlers[event.type]?.(event));
beacon.addEventListener('click', () => api.ui('bar:show'));
show();
void api.request('hello').then((hello) => {
  const res = hello as { listening?: boolean; ui_language?: string };
  if (res.ui_language) {
    locale = resolveLocale(res.ui_language);
    document.documentElement.lang = locale;
  }
  handlers.recording({ type: 'recording', on: res.listening });
});
