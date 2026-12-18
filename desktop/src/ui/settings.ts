import './fonts';
import './settings.css';
import logo from '../logo.svg';
import { applyI18n, resolveLocale, t, type Locale, type MessageKey } from '../shared/i18n';
import type { AsrModel, Provider, Settings } from '../shared/ipc';

const INSTALL: Record<string, string> = {
  chatgpt: 'https://github.com/openai/codex',
  opencode: 'https://opencode.ai',
  'gemini-cli': 'https://github.com/google-gemini/gemini-cli',
};
const LEAD_KEY: Record<Provider['kind'], MessageKey> = {
  plan: 'settings.lead.plan',
  api: 'settings.lead.api',
  local: 'settings.lead.local',
};
const GROUPS: [Provider['kind'], MessageKey][] = [
  ['plan', 'settings.group.plan'],
  ['api', 'settings.group.api'],
  ['local', 'settings.group.local'],
];

const api = window.opensky;
const $ = <T extends HTMLElement>(selector: string) => document.querySelector<T>(selector)!;
const form = $<HTMLFormElement>('.layout');
const nav = $('.providers');
const keyInput = $<HTMLInputElement>('#api_key');
const modelInput = $<HTMLInputElement>('#model');
const baseInput = $<HTMLInputElement>('#base_url');
const speed = $<HTMLInputElement>('#mouse_speed');
const hotkey = $<HTMLInputElement>('#hotkey');
const microphone = $<HTMLSelectElement>('#microphone');
const uiLanguage = $<HTMLSelectElement>('#ui_language');
const speechModel = $<HTMLSelectElement>('#speech_model');
const asrSource = $<HTMLSelectElement>('#asr_source');
const asrLanguage = $<HTMLSelectElement>('#asr_language');
const asrCustomField = $('#asr_custom_field');
const asrCustomRepo = $<HTMLInputElement>('#asr_custom_repo');
const autoDownloadAsr = $<HTMLInputElement>('#auto_download_asr');
const asrStatus = $('#asr_status');
const asrDownloadBtn = $<HTMLButtonElement>('#asr_download');
const asrCancelBtn = $<HTMLButtonElement>('#asr_cancel');
const asrDeleteBtn = $<HTMLButtonElement>('#asr_delete');
const asrProgress = $('#asr_progress');
const asrProgressFill = $('#asr_progress_fill');
const asrProgressText = $('#asr_progress_text');
const message = $('.message');
$<HTMLImageElement>('.top__logo').src = logo;

let settings: Settings | null = null;
let selected: Provider;
let locale: Locale = resolveLocale('auto');
let asrModels: AsrModel[] = [];
let downloadingModel: string | null = null;

function say(text: string, tone: 'ok' | 'error' | '' = ''): void {
  message.textContent = text;
  message.dataset.tone = tone;
}

function speedLabel(value: number): string {
  if (value === 0) return t(locale, 'settings.speed.instant');
  return value < 0.25 ? t(locale, 'settings.speed.quick') : value < 0.5 ? t(locale, 'settings.speed.medium') : t(locale, 'settings.speed.slow');
}

/** bill_boerst -> Bill Boerst */
const voiceLabel = (name: string) => name.replace(/(^|_)(\w)/g, (_, gap: string, letter: string) => (gap && ' ') + letter.toUpperCase());

function applyLanguage(setting: string): void {
  locale = resolveLocale(setting);
  applyI18n(locale);
  document.title = t(locale, 'settings.windowTitle');
  $('#speed_out').textContent = speedLabel(Number(speed.value));
  renderAsrModels();
  if (settings && selected) select(selected);
}

function renderVoices(voices: string[], current: string): void {
  const names = voices.includes(current) ? voices : [current, ...voices];
  $('.voices__list').replaceChildren(
    ...names.map((name) => {
      const label = document.createElement('label');
      label.className = 'voice';
      label.dataset.voice = name;
      const input = document.createElement('input');
      input.type = 'radio';
      input.name = 'voice';
      input.value = name;
      input.checked = name === current;
      label.append(input, voiceLabel(name));
      return label;
    }),
  );
}

function renderAsrModels(): void {
  if (!asrModels.length) return;
  const chosen = speechModel.value || settings?.config.speech_model || 'sensevoice-small-int8';
  const options = asrModels.map((m) => {
    const opt = document.createElement('option');
    opt.value = m.id;
    const sizePart = m.size_mb > 0 ? ` (~${m.size_mb} MB)` : '';
    const recPart = m.recommended ? ` · ${t(locale, 'settings.asr.recommended')}` : '';
    const instPart = m.engine !== 'cloud' && m.installed ? ` ✓` : '';
    opt.textContent = `${m.name}${sizePart}${recPart}${instPart}`;
    return opt;
  });
  speechModel.replaceChildren(...options);
  speechModel.value = asrModels.some((m) => m.id === chosen) ? chosen : asrModels[0].id;
  updateAsrControls();
}

function currentAsrModel(): AsrModel | undefined {
  return asrModels.find((m) => m.id === speechModel.value);
}

function updateAsrControls(): void {
  const model = currentAsrModel();
  if (!model) return;
  asrCustomField.hidden = model.id !== 'custom';
  const isDownloadingThis = downloadingModel === model.id || model.downloading;
  const isDownloadingAny = downloadingModel !== null;

  if (model.engine === 'cloud') {
    asrStatus.textContent = t(locale, 'settings.asr.status.cloud');
    asrStatus.className = 'badge';
    asrDownloadBtn.hidden = true;
    asrCancelBtn.hidden = true;
    asrDeleteBtn.hidden = true;
    asrProgress.hidden = true;
    return;
  }

  if (!model.runtime_available) {
    asrStatus.textContent = t(locale, 'settings.asr.status.noRuntime');
    asrStatus.className = 'badge badge--off';
  } else if (isDownloadingThis) {
    asrStatus.textContent = t(locale, 'settings.asr.downloading');
    asrStatus.className = 'badge badge--off';
  } else if (model.installed) {
    asrStatus.textContent = t(locale, 'settings.asr.status.installed');
    asrStatus.className = 'badge';
  } else {
    asrStatus.textContent = t(locale, 'settings.asr.status.notInstalled');
    asrStatus.className = 'badge badge--off';
  }

  asrDownloadBtn.hidden = isDownloadingThis || model.installed;
  asrDownloadBtn.disabled = isDownloadingAny || !model.runtime_available;
  asrCancelBtn.hidden = !isDownloadingThis;
  asrDeleteBtn.hidden = !model.installed || isDownloadingThis;
  if (!isDownloadingThis) asrProgress.hidden = true;
}

function renderNav(): void {
  if (!settings) return;
  nav.replaceChildren();
  for (const [kind, titleKey] of GROUPS) {
    const heading = document.createElement('h3');
    heading.textContent = t(locale, titleKey);
    nav.append(heading);
    for (const provider of settings.providers.filter((p) => p.kind === kind)) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'provider';
      button.dataset.id = provider.id;
      button.setAttribute('aria-current', String(provider.id === selected.id));
      const name = document.createElement('span');
      name.className = 'provider__name';
      name.textContent = provider.label;
      button.append(name);
      const ready = provider.kind === 'plan' ? provider.installed : provider.kind === 'api' ? provider.has_key : false;
      if (provider.kind !== 'local') {
        const mark = document.createElement('span');
        mark.className = ready ? 'provider__mark' : 'provider__mark provider__mark--off';
        mark.textContent = ready
          ? provider.kind === 'plan'
            ? t(locale, 'settings.mark.installed')
            : t(locale, 'settings.mark.keySaved')
          : provider.kind === 'plan'
            ? t(locale, 'settings.mark.notInstalled')
            : '';
        button.append(mark);
      }
      nav.append(button);
    }
  }
}

function select(provider: Provider): void {
  selected = provider;
  const current = provider.id === settings?.config.provider;
  form.dataset.kind = provider.kind;
  $('.detail__title').textContent = provider.label;
  $('.detail__lead').textContent = t(locale, LEAD_KEY[provider.kind]);
  modelInput.value = current ? (settings?.config.model ?? '') : '';
  modelInput.placeholder = provider.default_model || t(locale, 'settings.model.defaultPlaceholder');
  baseInput.value = current ? (settings?.config.base_url ?? '') : '';
  baseInput.placeholder = provider.base_url || 'https://';
  keyInput.value = '';
  keyInput.placeholder = provider.has_key ? t(locale, 'settings.apiKey.placeholderSaved') : t(locale, 'settings.apiKey.placeholderNew');
  $<HTMLDataListElement>('#models').replaceChildren();

  const help = $('.key-help');
  help.replaceChildren();
  const site = provider.help.split(/\s+/)[0];
  if (site && site.includes('.')) {
    const link = document.createElement('a');
    link.href = `https://${site}`;
    link.target = '_blank';
    link.rel = 'noreferrer';
    link.textContent = site;
    help.append(t(locale, 'settings.apiKey.getAt'), link, provider.help.slice(site.length));
  } else help.textContent = provider.help;

  if (provider.kind === 'plan') {
    const badge = $('.badge');
    badge.textContent = provider.installed ? t(locale, 'settings.badge.installed') : t(locale, 'settings.badge.notInstalled');
    badge.className = provider.installed ? 'badge' : 'badge badge--off';
    $<HTMLAnchorElement>('.detail__install').href = INSTALL[provider.id] ?? 'https://abhishek764.github.io/opensky/';
    $('.sign-in').textContent = provider.sign_in;
  }
  renderNav();
  say('');
}

async function loadMicrophones(chosen: string): Promise<void> {
  let names: string[] = [];
  try {
    names = (await api.request('microphones.list')) as string[];
  } catch {
    names = []; // voice support missing: the default choice still saves fine
  }
  const options = [Object.assign(document.createElement('option'), { value: '', textContent: t(locale, 'settings.microphone.default') })];
  for (const name of names) options.push(Object.assign(document.createElement('option'), { value: name, textContent: name }));
  if (chosen && !names.includes(chosen)) {
    options.push(
      Object.assign(document.createElement('option'), { value: chosen, textContent: `${chosen}${t(locale, 'settings.microphone.disconnected')}` }),
    );
  }
  microphone.replaceChildren(...options);
  microphone.value = chosen;
}

async function refreshAsrModels(): Promise<void> {
  try {
    asrModels = (await api.request('asr.models')) as AsrModel[];
    downloadingModel = asrModels.find((m) => m.downloading)?.id ?? null;
    renderAsrModels();
  } catch {
    // ignore
  }
}

async function load(): Promise<void> {
  const loaded = (await api.request('settings.get')) as Settings;
  settings = loaded;
  const { config } = loaded;
  locale = resolveLocale(config.ui_language);
  applyI18n(locale);
  document.title = t(locale, 'settings.windowTitle');

  uiLanguage.value = config.ui_language || 'auto';
  asrSource.value = config.asr_source || 'modelscope';
  asrLanguage.value = config.asr_language || 'auto';
  asrCustomRepo.value = config.asr_custom_repo || '';
  autoDownloadAsr.checked = Boolean(config.auto_download_asr);
  asrModels = loaded.asr_models ?? [];
  downloadingModel = asrModels.find((m) => m.downloading)?.id ?? null;
  speechModel.value = config.speech_model || 'sensevoice-small-int8';
  renderAsrModels();

  speed.value = String(config.mouse_speed);
  $('#speed_out').textContent = speedLabel(config.mouse_speed);
  $<HTMLInputElement>('#confirm_all_actions').checked = config.confirm_all_actions;
  $<HTMLInputElement>('#grab_selection').checked = config.grab_selection;
  $<HTMLInputElement>('#wake_word').checked = config.wake_word;
  $<HTMLInputElement>('#speak_captions').checked = config.speak_captions;
  $<HTMLInputElement>('#speak_captions').disabled = !loaded.can_speak;
  $('#speak_missing').hidden = loaded.can_speak;
  $('.voices').hidden = !loaded.can_speak;
  renderVoices(loaded.voices, config.speaker_voice);
  $<HTMLTextAreaElement>('#instructions').value = config.instructions;
  await loadMicrophones(config.microphone ?? '');
  setHotkey(loaded.hotkey);
  select(loaded.providers.find((p) => p.id === config.provider) ?? loaded.providers[0]);
  if (!loaded.ready) say(t(locale, 'settings.msg.pickProvider'));
}

const MODIFIER_KEYS = new Set(['Control', 'Alt', 'Shift', 'Meta']);

/** pynput's form, <ctrl>+<alt>+o, shown as Ctrl + Alt + O. */
function setHotkey(value: string): void {
  hotkey.dataset.value = value;
  hotkey.value = value
    .split('+')
    .filter(Boolean)
    .map((part) => part.replace(/[<>]/g, ''))
    .map((part) => (part === 'cmd' ? 'Win' : part.length === 1 ? part.toUpperCase() : part[0].toUpperCase() + part.slice(1)))
    .join(' + ');
}

function keyName(event: KeyboardEvent): string | null {
  const { code } = event;
  if (/^Key[A-Z]$/.test(code)) return code.slice(3).toLowerCase();
  if (/^Digit\d$/.test(code)) return code.slice(5);
  if (/^F\d{1,2}$/.test(code)) return `<${code.toLowerCase()}>`;
  const named: Record<string, string> = { Space: '<space>', Enter: '<enter>', Tab: '<tab>', Backquote: '`', Slash: '/', Period: '.', Comma: ',' };
  return named[code] ?? null;
}

hotkey.addEventListener('keydown', (event) => {
  if (event.key === 'Tab') return;
  event.preventDefault();
  if (MODIFIER_KEYS.has(event.key)) return;
  const key = keyName(event);
  const mods = [event.ctrlKey && '<ctrl>', event.altKey && '<alt>', event.shiftKey && '<shift>', event.metaKey && '<cmd>'].filter(Boolean);
  if (!key || !mods.length) {
    say(t(locale, 'settings.msg.hotkeyInvalid'), 'error');
    return;
  }
  setHotkey([...mods, key].join('+'));
  say(t(locale, 'settings.msg.hotkeyNew'));
});

async function fetchModels(): Promise<void> {
  say(t(locale, 'settings.msg.fetchingModels'));
  try {
    const models = (await api.request('models.list', {
      provider: selected.id,
      api_key: keyInput.value,
      base_url: baseInput.value,
    })) as string[];
    const list = $<HTMLDataListElement>('#models');
    list.replaceChildren(...models.map((id) => Object.assign(document.createElement('option'), { value: id })));
    say(models.length ? t(locale, 'settings.msg.modelsCount', { n: models.length }) : t(locale, 'settings.msg.modelsEmpty'), models.length ? 'ok' : '');
  } catch (error) {
    say(`${t(locale, 'settings.msg.modelsError')}${(error as Error).message}`, 'error');
  }
}

async function startAsrDownload(): Promise<void> {
  const model = speechModel.value;
  try {
    downloadingModel = model;
    asrProgress.hidden = false;
    asrProgressFill.style.width = '0%';
    asrProgressText.textContent = t(locale, 'settings.asr.downloading');
    updateAsrControls();
    await api.request('asr.download', {
      model,
      source: asrSource.value,
      custom_repo: asrCustomRepo.value,
    });
  } catch (error) {
    downloadingModel = null;
    updateAsrControls();
    say(`${t(locale, 'settings.asr.downloadFailed')}${(error as Error).message}`, 'error');
  }
}

async function cancelAsrDownload(): Promise<void> {
  try {
    await api.request('asr.cancel');
  } catch {
    // ignore
  }
}

async function deleteAsrModel(): Promise<void> {
  try {
    const res = (await api.request('asr.delete', {
      model: speechModel.value,
      custom_repo: asrCustomRepo.value,
    })) as { deleted: boolean; models: AsrModel[] };
    asrModels = res.models ?? asrModels;
    renderAsrModels();
    if (res.deleted) say(t(locale, 'settings.asr.deleted'), 'ok');
  } catch (error) {
    say((error as Error).message, 'error');
  }
}

async function save(): Promise<void> {
  const button = $<HTMLButtonElement>('button[type="submit"]');
  button.disabled = true;
  say(t(locale, 'settings.msg.saving'));
  try {
    const result = (await api.request('settings.save', {
      provider: selected.id,
      model: modelInput.value,
      base_url: baseInput.value,
      api_key: keyInput.value,
      mouse_speed: Number(speed.value),
      confirm_all_actions: $<HTMLInputElement>('#confirm_all_actions').checked,
      grab_selection: $<HTMLInputElement>('#grab_selection').checked,
      wake_word: $<HTMLInputElement>('#wake_word').checked,
      speak_captions: $<HTMLInputElement>('#speak_captions').checked,
      speaker_voice: document.querySelector<HTMLInputElement>('input[name="voice"]:checked')?.value ?? settings!.config.speaker_voice,
      instructions: $<HTMLTextAreaElement>('#instructions').value,
      microphone: microphone.value,
      hotkey: hotkey.dataset.value ?? '',
      ui_language: uiLanguage.value,
      speech_model: speechModel.value,
      asr_source: asrSource.value,
      asr_language: asrLanguage.value,
      asr_custom_repo: asrCustomRepo.value,
      auto_download_asr: autoDownloadAsr.checked,
    })) as { ready: boolean };
    await load();
    say(
      result.ready
        ? t(locale, 'settings.msg.savedReady')
        : selected.kind === 'plan'
          ? t(locale, 'settings.msg.savedPlan')
          : t(locale, 'settings.msg.savedNeedKey'),
      result.ready ? 'ok' : 'error',
    );
  } catch (error) {
    say((error as Error).message.replace(/^Error invoking remote method '[^']+': (Error: )?/, ''), 'error');
  } finally {
    button.disabled = false;
  }
}

// A click, not a change: choosing the same voice again plays it again.
$('.voices__list').addEventListener('click', (event) => {
  if (event.target instanceof HTMLInputElement) api.command('voice.preview', { voice: event.target.value });
});

api.onEvent((event) => {
  if (event.type === 'preview') {
    const voice = document.querySelector<HTMLElement>(`.voice[data-voice="${CSS.escape(String(event.voice))}"]`);
    if (voice) voice.dataset.state = String(event.state);
    return;
  }
  if (event.type === 'locale.changed') {
    applyLanguage(String(event.ui_language ?? 'auto'));
    return;
  }
  if (event.type === 'asr.progress') {
    const status = String(event.status ?? '');
    const modelId = String(event.model ?? '');
    if (status === 'downloading') {
      downloadingModel = modelId;
      const pct = Math.min(100, Math.max(0, Number(event.percent ?? 0)));
      const file = String(event.file ?? '');
      asrProgress.hidden = false;
      asrProgressFill.style.width = `${pct}%`;
      asrProgressText.textContent = file ? `${t(locale, 'settings.asr.downloading')} ${pct}% (${file})` : `${t(locale, 'settings.asr.downloading')} ${pct}%`;
      updateAsrControls();
    } else if (status === 'done') {
      downloadingModel = null;
      asrProgressFill.style.width = '100%';
      asrProgress.hidden = true;
      say(t(locale, 'settings.asr.downloadDone'), 'ok');
      void refreshAsrModels();
    } else if (status === 'cancelled') {
      downloadingModel = null;
      asrProgress.hidden = true;
      say(t(locale, 'settings.asr.downloadCancelled'));
      void refreshAsrModels();
    } else if (status === 'error') {
      downloadingModel = null;
      asrProgress.hidden = true;
      say(`${t(locale, 'settings.asr.downloadFailed')}${String(event.error ?? '')}`, 'error');
      void refreshAsrModels();
    }
  }
});

nav.addEventListener('click', (event) => {
  const id = (event.target as HTMLElement).closest<HTMLElement>('.provider')?.dataset.id;
  const provider = settings?.providers.find((p) => p.id === id);
  if (provider) select(provider);
});

uiLanguage.addEventListener('change', () => applyLanguage(uiLanguage.value));
speechModel.addEventListener('change', () => updateAsrControls());

document.addEventListener('click', (event) => {
  const action = (event.target as HTMLElement).closest<HTMLElement>('[data-action]')?.dataset.action;
  if (!settings && action !== 'close') return;
  if (action === 'fetch') void fetchModels();
  if (action === 'close') api.ui('settings:close');
  if (action === 'asr-download') void startAsrDownload();
  if (action === 'asr-cancel') void cancelAsrDownload();
  if (action === 'asr-delete') void deleteAsrModel();
  if (action === 'forget') {
    api.command('chat.new');
    say(t(locale, 'settings.msg.forgotten'), 'ok');
  }
  if (action === 'copy') void navigator.clipboard.writeText(selected.sign_in).then(() => say(t(locale, 'settings.msg.copied'), 'ok'));
});

speed.addEventListener('input', () => ($('#speed_out').textContent = speedLabel(Number(speed.value))));
form.addEventListener('submit', (event) => {
  event.preventDefault();
  if (settings) void save();
});

void load().catch((error) => say(`${t(locale, 'settings.msg.engineDown')}${(error as Error).message}`, 'error'));
