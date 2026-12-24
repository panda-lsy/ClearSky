import './fonts';
import './settings.css';
import logo from '../../assets/tray.png';
import {
  applyI18n,
  resolveLocale,
  t,
  type Locale,
  type MessageKey,
} from '../shared/i18n';
import type {
  AsrModel,
  MemoryItem,
  ModelTestResult,
  Provider,
  Settings,
  SkillItem,
  TtsModel,
  VoiceprintStatus,
} from '../shared/ipc';
import { applyTheme, resolveTheme } from '../shared/theme';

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

type ActiveSection =
  | 'general'
  | 'appearance'
  | 'permissions'
  | 'memory'
  | 'skills'
  | 'asr'
  | 'tts'
  | 'provider';

const api = window.opensky;
const $ = <T extends HTMLElement>(selector: string) =>
  document.querySelector<T>(selector)!;
const form = $<HTMLFormElement>('.layout');
const nav = $('.providers');
const keyInput = $<HTMLInputElement>('#api_key');
const modelInput = $<HTMLInputElement>('#model');
const baseInput = $<HTMLInputElement>('#base_url');
const speed = $<HTMLInputElement>('#mouse_speed');
const hotkey = $<HTMLInputElement>('#hotkey');
const microphone = $<HTMLSelectElement>('#microphone');
const uiLanguage = $<HTMLSelectElement>('#ui_language');
const uiTheme = $<HTMLSelectElement>('#ui_theme');
const uiOpacity = $<HTMLInputElement>('#ui_opacity');
const opacityOut = $('#opacity_out');
const permissionMode = $<HTMLSelectElement>('#permission_mode');
const riskyWordsList = $('#risky_words_list');
const dndEnabled = $<HTMLInputElement>('#dnd_enabled');
const dndStart = $<HTMLInputElement>('#dnd_start');
const dndEnd = $<HTMLInputElement>('#dnd_end');
const dndFullscreen = $<HTMLInputElement>('#dnd_fullscreen');
const memoryEnabled = $<HTMLInputElement>('#memory_enabled');
const memoryList = $('#memory_list');
const memoryCount = $('#memory_count');
const memoryClearBtn = $<HTMLButtonElement>('#memory_clear_all');
const skillsDirCode = $('#skills_dir_code');
const skillsStatus = $('#skills_status');
const skillImportPath = $<HTMLInputElement>('#skill_import_path');
const skillImportContent = $<HTMLTextAreaElement>('#skill_import_content');
const skillsList = $('#skills_list');
const themeToggleBtn = $<HTMLButtonElement>('#theme_toggle');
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
const wakeNamesInput = $<HTMLInputElement>('#wake_names');
const userTitleInput = $<HTMLInputElement>('#user_title');
const voiceprintEnabled = $<HTMLInputElement>('#voiceprint_enabled');
const voiceprintStatusEl = $('#voiceprint_status');
const voiceprintEnrollBtn = $<HTMLButtonElement>('#voiceprint_enroll');
const voiceprintCancelBtn = $<HTMLButtonElement>('#voiceprint_cancel');
const voiceprintClearBtn = $<HTMLButtonElement>('#voiceprint_clear');
const voiceprintThreshold = $<HTMLInputElement>('#voiceprint_threshold');
const voiceprintThresholdOut = $('#voiceprint_threshold_out');
const message = $('.message');
$<HTMLImageElement>('.top__logo').src = logo;

const SAVED_KEY_MASK = '••••••••••••••••';

interface RiskyRow {
  text: string;
  isDefault: boolean;
  defaultOrigin?: string;
  locked: boolean;
}

const FALLBACK_DEFAULT_RISKY_WORDS = [
  'rm -rf',
  'del /',
  'format ',
  'drop table',
  'shutdown',
  'mkfs',
];

let settings: Settings | null = null;
let selected: Provider;
let activeSection: ActiveSection = 'provider';
let locale: Locale = resolveLocale('auto');
let themeSetting = 'auto';
let asrModels: AsrModel[] = [];
let downloadingModel: string | null = null;
let defaultRiskyWords: string[] = [...FALLBACK_DEFAULT_RISKY_WORDS];
let riskyRows: RiskyRow[] = [];
let memories: MemoryItem[] = [];
let skillsItems: SkillItem[] = [];
const ttsPercent: Record<string, number> = {};

function renderMemories(): void {
  memoryCount.textContent =
    locale === 'zh-CN'
      ? `已记住 ${memories.length} 条`
      : `${memories.length} saved`;
  memoryClearBtn.disabled = memories.length === 0;
  memoryList.replaceChildren();
  if (!memories.length) {
    const empty = document.createElement('p');
    empty.className = 'entity-empty';
    empty.textContent = t(locale, 'settings.memory.empty');
    memoryList.append(empty);
    return;
  }
  for (const item of memories) {
    const card = document.createElement('details');
    card.className = 'entity-card';

    const summary = document.createElement('summary');
    summary.className = 'entity-card__summary';
    const meta = document.createElement('div');
    meta.className = 'entity-card__meta';
    const title = document.createElement('span');
    title.className = 'entity-card__title';
    title.textContent = item.title;
    const sub = document.createElement('span');
    sub.className = 'entity-card__sub';
    sub.textContent = `${item.updated_at || item.created_at} · ${item.summary || item.detail}`;
    meta.append(title, sub);
    summary.append(meta);

    const body = document.createElement('div');
    body.className = 'entity-card__body';
    const detail = document.createElement('p');
    detail.className = 'entity-card__detail';
    detail.textContent = item.detail;
    const actions = document.createElement('div');
    actions.className = 'entity-card__actions';
    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'btn btn--small btn--danger';
    delBtn.textContent = t(locale, 'settings.memory.delete');
    delBtn.addEventListener('click', () => {
      void api
        .request('memories.delete', { memory_id: item.id })
        .then((res) => {
          const data = res as { memories?: MemoryItem[] };
          memories = data.memories ?? [];
          renderMemories();
          renderNav();
        })
        .catch((err) => say((err as Error).message, 'error'));
    });
    actions.append(delBtn);
    body.append(detail, actions);
    card.append(summary, body);
    memoryList.append(card);
  }
}

function renderSkills(): void {
  skillsList.replaceChildren();
  if (!skillsItems.length) {
    const empty = document.createElement('p');
    empty.className = 'entity-empty';
    empty.textContent = t(locale, 'settings.skills.empty');
    skillsList.append(empty);
    return;
  }
  for (const item of skillsItems) {
    const card = document.createElement('details');
    card.className = 'entity-card';

    const summary = document.createElement('summary');
    summary.className = 'entity-card__summary';
    const meta = document.createElement('div');
    meta.className = 'entity-card__meta';
    const title = document.createElement('span');
    title.className = 'entity-card__title';
    title.textContent = item.name;
    const sub = document.createElement('span');
    sub.className = 'entity-card__sub';
    sub.textContent = item.description || item.path;
    meta.append(title, sub);

    const badge = document.createElement('span');
    badge.className = item.enabled ? 'badge' : 'badge badge--off';
    badge.textContent = t(
      locale,
      item.enabled ? 'settings.skills.enabled' : 'settings.skills.disabled',
    );
    summary.append(meta, badge);

    const body = document.createElement('div');
    body.className = 'entity-card__body';
    const code = document.createElement('pre');
    code.className = 'entity-card__code';
    code.textContent = item.content;
    const actions = document.createElement('div');
    actions.className = 'entity-card__actions';

    const toggleBtn = document.createElement('button');
    toggleBtn.type = 'button';
    toggleBtn.className = 'btn btn--small';
    toggleBtn.textContent = item.enabled
      ? locale === 'zh-CN'
        ? '停用'
        : 'Disable'
      : locale === 'zh-CN'
        ? '启用'
        : 'Enable';
    toggleBtn.addEventListener('click', () => {
      void api
        .request('skills.toggle', { skill_id: item.id, enabled: !item.enabled })
        .then((res) => {
          const data = res as { skills?: SkillItem[] };
          skillsItems = data.skills ?? [];
          renderSkills();
          renderNav();
        })
        .catch((err) => say((err as Error).message, 'error'));
    });

    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'btn btn--small btn--danger';
    delBtn.textContent = t(locale, 'settings.skills.delete');
    delBtn.addEventListener('click', () => {
      void api
        .request('skills.delete', { skill_id: item.id })
        .then((res) => {
          const data = res as { skills?: SkillItem[] };
          skillsItems = data.skills ?? [];
          renderSkills();
          renderNav();
        })
        .catch((err) => say((err as Error).message, 'error'));
    });

    actions.append(toggleBtn, delBtn);
    body.append(code, actions);
    card.append(summary, body);
    skillsList.append(card);
  }
}

function splitRiskyWords(raw: string | undefined): string[] {
  return String(raw ?? '')
    .split(/[,，、;；\n]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function renderRiskyRows(focusIndex = -1): void {
  riskyWordsList.replaceChildren();
  riskyRows.forEach((row, index) => {
    const item = document.createElement('div');
    item.className = 'risky-row';

    const input = document.createElement('input');
    input.type = 'text';
    input.className = 'risky-row__input';
    input.spellcheck = false;
    input.value = row.text;
    input.readOnly = row.locked;
    input.placeholder = t(
      locale,
      'settings.permissions.riskyWords.placeholder',
    );
    input.addEventListener('input', () => {
      row.text = input.value;
    });
    item.append(input);

    if (row.isDefault) {
      const badge = document.createElement('span');
      badge.className = 'badge badge--off risky-row__badge';
      badge.textContent = t(locale, 'settings.permissions.defaultBadge');
      item.append(badge);

      const lockBtn = document.createElement('button');
      lockBtn.type = 'button';
      lockBtn.className = 'risky-row__icon risky-row__lock';
      lockBtn.dataset.locked = String(row.locked);
      const lockTitle = t(
        locale,
        row.locked
          ? 'settings.permissions.lock'
          : 'settings.permissions.unlock',
      );
      lockBtn.title = lockTitle;
      lockBtn.setAttribute('aria-label', lockTitle);
      lockBtn.innerHTML = row.locked
        ? '<svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path fill="currentColor" d="M17 10h-1V8a4 4 0 0 0-8 0v2H7a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-7a2 2 0 0 0-2-2Zm-7-2a2 2 0 1 1 4 0v2h-4V8Z"/></svg>'
        : '<svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path fill="currentColor" d="M17 10h-7V8a2 2 0 0 1 3.7-1 .99.99 0 0 0 1.7-1A4 4 0 0 0 8 8v2H7a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-7a2 2 0 0 0-2-2Z"/></svg>';
      lockBtn.addEventListener('click', () => {
        row.locked = !row.locked;
        renderRiskyRows(row.locked ? -1 : index);
      });
      item.append(lockBtn);
    }

    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'risky-row__icon risky-row__del';
    delBtn.disabled = row.locked;
    const delTitle = t(locale, 'settings.permissions.deleteWord');
    delBtn.title = delTitle;
    delBtn.setAttribute('aria-label', delTitle);
    delBtn.innerHTML =
      '<svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path fill="currentColor" d="M18.3 5.7a1 1 0 0 0-1.4 0L12 10.6 7.1 5.7a1 1 0 1 0-1.4 1.4l4.9 4.9-4.9 4.9a1 1 0 1 0 1.4 1.4l4.9-4.9 4.9 4.9a1 1 0 0 0 1.4-1.4L13.4 12l4.9-4.9a1 1 0 0 0 0-1.4Z"/></svg>';
    delBtn.addEventListener('click', () => {
      if (row.locked) return;
      riskyRows.splice(index, 1);
      renderRiskyRows();
    });
    item.append(delBtn);

    riskyWordsList.append(item);
    if (index === focusIndex) {
      input.focus();
      input.select();
    }
  });
}

function serializeRiskyRows(): {
  risky_words: string;
  disabled_default_risky_words: string;
} {
  const custom: string[] = [];
  const keptDefaults = new Set<string>();
  for (const row of riskyRows) {
    if (
      row.isDefault &&
      row.defaultOrigin &&
      row.text.trim().toLowerCase() === row.defaultOrigin.trim().toLowerCase()
    ) {
      keptDefaults.add(row.defaultOrigin.trim().toLowerCase());
      continue;
    }
    const trimmed = row.text.trim();
    if (trimmed) custom.push(trimmed);
  }
  const disabledDefaults = defaultRiskyWords.filter(
    (w) => !keptDefaults.has(w.trim().toLowerCase()),
  );
  return {
    risky_words: custom.join(', '),
    disabled_default_risky_words: disabledDefaults.join(', '),
  };
}
let ttsPreviewing: string | null = null;
let ttsPreviewState: 'idle' | 'loading' | 'speaking' = 'idle';
const collapsedGroups: Record<string, boolean> = {};
let voiceprintState: VoiceprintStatus = {
  enrolled: false,
  sample_count: 0,
  max_samples: 10,
  path: '',
  enrolling: false,
};

function applySavedKeyState(hasKey: boolean): void {
  if (hasKey) {
    keyInput.value = SAVED_KEY_MASK;
    keyInput.dataset.saved = 'true';
  } else {
    keyInput.value = '';
    keyInput.dataset.saved = 'false';
  }
  keyInput.placeholder = hasKey
    ? t(locale, 'settings.apiKey.placeholderSaved')
    : t(locale, 'settings.apiKey.placeholderNew');
}

function effectiveApiKey(): string {
  return keyInput.dataset.saved === 'true' ? '' : keyInput.value;
}

function say(text: string, tone: 'ok' | 'error' | '' = ''): void {
  message.textContent = text;
  message.dataset.tone = tone;
}

function updateThemeButton(): void {
  const resolved = resolveTheme(themeSetting);
  const icon = themeToggleBtn.querySelector('.theme-toggle__icon');
  const label = themeToggleBtn.querySelector('.theme-toggle__label');
  if (icon) icon.textContent = resolved === 'dark' ? '☀️' : '🌙';
  if (label) {
    label.textContent =
      resolved === 'dark'
        ? t(locale, 'settings.theme.light')
        : t(locale, 'settings.theme.dark');
  }
}

function setTheme(next: string): void {
  themeSetting = next === 'dark' || next === 'light' ? next : 'auto';
  applyTheme(themeSetting);
  uiTheme.value = themeSetting;
  updateThemeButton();
}

function speedLabel(value: number): string {
  if (value === 0) return t(locale, 'settings.speed.instant');
  return value < 0.25
    ? t(locale, 'settings.speed.quick')
    : value < 0.5
      ? t(locale, 'settings.speed.medium')
      : t(locale, 'settings.speed.slow');
}

function thresholdLabel(value: number): string {
  const label =
    value < 0.58
      ? t(locale, 'settings.voiceprint.threshold.loose')
      : value <= 0.72
        ? t(locale, 'settings.voiceprint.threshold.medium')
        : t(locale, 'settings.voiceprint.threshold.strict');
  return `${label} (${value.toFixed(2)})`;
}

function renderVoiceprint(): void {
  const { enrolled, sample_count, max_samples, enrolling } = voiceprintState;
  voiceprintThresholdOut.textContent = thresholdLabel(
    Number(voiceprintThreshold.value),
  );
  if (enrolling) {
    voiceprintStatusEl.textContent = t(
      locale,
      'settings.voiceprint.status.enrolling',
    );
    voiceprintStatusEl.className = 'badge badge--ok';
  } else if (enrolled) {
    voiceprintStatusEl.textContent = t(
      locale,
      'settings.voiceprint.status.enrolled',
      {
        n: sample_count,
        max: max_samples,
      },
    );
    voiceprintStatusEl.className = 'badge badge--ok';
  } else {
    voiceprintStatusEl.textContent = t(
      locale,
      'settings.voiceprint.status.empty',
    );
    voiceprintStatusEl.className = 'badge badge--off';
  }
  voiceprintEnrollBtn.hidden = enrolling;
  voiceprintEnrollBtn.disabled = sample_count >= max_samples;
  voiceprintEnrollBtn.textContent = enrolled
    ? t(locale, 'settings.voiceprint.enrollMore')
    : t(locale, 'settings.voiceprint.enroll');
  voiceprintCancelBtn.hidden = !enrolling;
  voiceprintClearBtn.hidden = !enrolled || enrolling;
}

/** bill_boerst -> Bill Boerst */
const voiceLabel = (name: string) =>
  name.startsWith('edge:')
    ? `${name.slice(5)} · Edge`
    : name.startsWith('local:')
      ? `${name.split(':')[2]} · ${locale === 'zh-CN' ? '本地' : 'Local'}`
      : name.startsWith('windows:')
        ? `${name.split(':').slice(2).join(':')} · Windows`
        : name.replace(
            /(^|_)(\w)/g,
            (_, gap: string, letter: string) =>
              (gap && ' ') + letter.toUpperCase(),
          );

function applyLanguage(setting: string): void {
  locale = resolveLocale(setting);
  applyI18n(locale);
  document.title = t(locale, 'settings.windowTitle');
  $('#speed_out').textContent = speedLabel(Number(speed.value));
  updateThemeButton();
  renderAsrModels();
  renderVoiceprint();
  updateTtsControls();
  if (settings && selected) {
    select(selected, false);
    renderNav();
  }
}

function renderVoices(voices: string[], current: string): void {
  const selectedVoice = voices.includes(current)
    ? current
    : (voices[0] ?? current);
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
      input.checked = name === selectedVoice;
      input.disabled = !voices.includes(name);
      label.append(input, voiceLabel(name));
      return label;
    }),
  );
}

function renderAsrModels(): void {
  if (!asrModels.length) return;
  const chosen =
    speechModel.value ||
    settings?.config.speech_model ||
    'sensevoice-small-int8';
  const options = asrModels.map((m) => {
    const opt = document.createElement('option');
    opt.value = m.id;
    const sizePart = m.size_mb > 0 ? ` (~${m.size_mb} MB)` : '';
    const recPart = m.recommended
      ? ` · ${t(locale, 'settings.asr.recommended')}`
      : '';
    const instPart = m.engine !== 'cloud' && m.installed ? ` ✓` : '';
    opt.textContent = `${m.name}${sizePart}${recPart}${instPart}`;
    return opt;
  });
  speechModel.replaceChildren(...options);
  speechModel.value = asrModels.some((m) => m.id === chosen)
    ? chosen
    : asrModels[0].id;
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

function showSection(section: ActiveSection): void {
  activeSection = section;
  $('.provider-detail').hidden = section !== 'provider';
  $('.general-detail').hidden = section !== 'general';
  $('.appearance-detail').hidden = section !== 'appearance';
  $('.permissions-detail').hidden = section !== 'permissions';
  $('.memory-detail').hidden = section !== 'memory';
  $('.skills-detail').hidden = section !== 'skills';
  $('.asr-detail').hidden = section !== 'asr';
  $('.tts-detail').hidden = section !== 'tts';
  renderNav();
}

function makeNavItem(
  id: string,
  label: string,
  current: boolean,
  markText = '',
  markReady = false,
): HTMLButtonElement {
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'provider';
  btn.dataset.id = id;
  btn.setAttribute('aria-current', String(current));
  const name = document.createElement('span');
  name.className = 'provider__name';
  name.textContent = label;
  btn.append(name);
  if (markText) {
    const mark = document.createElement('span');
    mark.className = markReady
      ? 'provider__mark'
      : 'provider__mark provider__mark--off';
    mark.textContent = markText;
    btn.append(mark);
  }
  return btn;
}

function renderNav(): void {
  if (!settings) return;
  nav.replaceChildren();

  // Top-level core sections: General, ASR, TTS
  const asrInstalled = asrModels.some(
    (m) =>
      m.id === (settings?.config.speech_model || 'sensevoice-small-int8') &&
      m.installed,
  );
  nav.append(
    makeNavItem(
      '__general',
      t(locale, 'settings.nav.general'),
      activeSection === 'general',
    ),
    makeNavItem(
      '__appearance',
      t(locale, 'settings.nav.appearance'),
      activeSection === 'appearance',
    ),
    makeNavItem(
      '__permissions',
      t(locale, 'settings.nav.permissions'),
      activeSection === 'permissions',
    ),
    makeNavItem(
      '__memory',
      t(locale, 'settings.nav.memory'),
      activeSection === 'memory',
      memories.length ? String(memories.length) : '',
      Boolean(settings.config.memory_enabled),
    ),
    makeNavItem(
      '__skills',
      t(locale, 'settings.nav.skills'),
      activeSection === 'skills',
      skillsItems.length ? String(skillsItems.length) : '',
      skillsItems.some((s) => s.enabled),
    ),
    makeNavItem(
      '__asr',
      t(locale, 'settings.nav.asr'),
      activeSection === 'asr',
      asrInstalled ? '✓' : '',
      asrInstalled,
    ),
    makeNavItem(
      '__tts',
      t(locale, 'settings.nav.tts'),
      activeSection === 'tts',
      settings.can_speak ? '✓' : '',
      settings.can_speak,
    ),
  );

  const divider = document.createElement('div');
  divider.className = 'nav-divider';
  nav.append(divider);

  // Collapsible LLM provider groups
  for (const [kind, titleKey] of GROUPS) {
    const list = settings.providers.filter((p) => p.kind === kind);
    if (!list.length) continue;

    const group = document.createElement('div');
    group.className = 'nav-group';
    group.dataset.group = kind;
    group.dataset.collapsed = String(Boolean(collapsedGroups[kind]));

    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'nav-group__toggle';
    toggle.dataset.toggleGroup = kind;
    const title = document.createElement('span');
    title.textContent = t(locale, titleKey);
    const chevron = document.createElement('span');
    chevron.className = 'nav-group__chevron';
    chevron.textContent = '▾';
    toggle.append(title, chevron);

    const items = document.createElement('div');
    items.className = 'nav-group__items';
    for (const provider of list) {
      const ready =
        provider.kind === 'plan'
          ? provider.installed
          : provider.kind === 'api'
            ? provider.has_key
            : false;
      const mark =
        provider.kind === 'local'
          ? ''
          : ready
            ? provider.kind === 'plan'
              ? t(locale, 'settings.mark.installed')
              : t(locale, 'settings.mark.keySaved')
            : provider.kind === 'plan'
              ? t(locale, 'settings.mark.notInstalled')
              : '';
      items.append(
        makeNavItem(
          provider.id,
          provider.label,
          activeSection === 'provider' && provider.id === selected.id,
          mark,
          ready,
        ),
      );
    }

    group.append(toggle, items);
    nav.append(group);
  }
}

function select(provider: Provider, clearMsg = true): void {
  selected = provider;
  const current = provider.id === settings?.config.provider;
  form.dataset.kind = provider.kind;
  form.dataset.localCompatible = String(
    ['strata', 'polystrata'].includes(provider.id),
  );
  $('.detail__title').textContent = provider.label;
  $('.detail__lead').textContent = ['strata', 'polystrata'].includes(
    provider.id,
  )
    ? locale === 'zh-CN'
      ? '填写本地 OpenAI 兼容接口地址与模型 ID，可先填写地址再获取模型列表。'
      : provider.help
    : t(locale, LEAD_KEY[provider.kind]);
  modelInput.value = current ? (settings?.config.model ?? '') : '';
  modelInput.placeholder =
    provider.default_model || t(locale, 'settings.model.defaultPlaceholder');
  baseInput.value = current ? (settings?.config.base_url ?? '') : '';
  baseInput.placeholder =
    provider.base_url ||
    (provider.kind === 'local' ? 'http://127.0.0.1:<port>/v1' : 'https://');
  applySavedKeyState(provider.has_key);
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
    help.append(
      t(locale, 'settings.apiKey.getAt'),
      link,
      provider.help.slice(site.length),
    );
  } else help.textContent = provider.help;
  if (provider.hint) help.append(` · ${provider.hint}`);

  if (provider.kind === 'plan') {
    const badge = $('.badge');
    badge.textContent = provider.installed
      ? t(locale, 'settings.badge.installed')
      : t(locale, 'settings.badge.notInstalled');
    badge.className = provider.installed ? 'badge' : 'badge badge--off';
    $<HTMLAnchorElement>('.detail__install').href =
      INSTALL[provider.id] ?? 'https://abhishek764.github.io/opensky/';
    $('.sign-in').textContent = provider.sign_in;
  }
  renderNav();
  const testBox = $('#model_test_result');
  testBox.hidden = true;
  testBox.textContent = '';
  delete testBox.dataset.tone;
  if (clearMsg) say('');
}

async function loadMicrophones(chosen: string, refresh = false): Promise<void> {
  const refreshBtn = document.querySelector<HTMLButtonElement>(
    '#refresh_microphones',
  );
  if (refresh && refreshBtn) {
    refreshBtn.disabled = true;
    refreshBtn.textContent = t(locale, 'settings.microphone.refreshing');
  }
  let names: string[] = [];
  try {
    names = (await api.request(
      'microphones.list',
      refresh ? { refresh: true } : {},
    )) as string[];
  } catch {
    names = [];
  } finally {
    if (refresh && refreshBtn) {
      refreshBtn.disabled = false;
      refreshBtn.textContent = t(locale, 'settings.microphone.refresh');
    }
  }
  const options = [
    Object.assign(document.createElement('option'), {
      value: '',
      textContent: t(locale, 'settings.microphone.default'),
    }),
  ];
  for (const name of names)
    options.push(
      Object.assign(document.createElement('option'), {
        value: name,
        textContent: name,
      }),
    );
  if (chosen && !names.includes(chosen)) {
    options.push(
      Object.assign(document.createElement('option'), {
        value: chosen,
        textContent: `${chosen}${t(locale, 'settings.microphone.disconnected')}`,
      }),
    );
  }
  microphone.replaceChildren(...options);
  microphone.value = chosen;
  if (refresh) {
    say(t(locale, 'settings.microphone.refreshed', { n: names.length }), 'ok');
  }
}

async function refreshAsrModels(): Promise<void> {
  try {
    asrModels = (await api.request('asr.models')) as AsrModel[];
    downloadingModel = asrModels.find((m) => m.downloading)?.id ?? null;
    renderAsrModels();
    renderNav();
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
  setTheme(config.ui_theme || 'auto');

  uiLanguage.value = config.ui_language || 'auto';
  const opacity = Number(config.ui_opacity ?? 1);
  uiOpacity.value = String(Number.isFinite(opacity) ? opacity : 1);
  opacityOut.textContent = `${Math.round(Number(uiOpacity.value) * 100)}%`;
  permissionMode.value =
    config.permission_mode ?? (config.confirm_all_actions ? 'approve' : 'auto');
  defaultRiskyWords = loaded.default_risky_words?.length
    ? [...loaded.default_risky_words]
    : [...FALLBACK_DEFAULT_RISKY_WORDS];
  const disabledDefaults = new Set(
    splitRiskyWords(config.disabled_default_risky_words).map((w) =>
      w.toLowerCase(),
    ),
  );
  riskyRows = [
    ...defaultRiskyWords
      .filter((w) => !disabledDefaults.has(w.trim().toLowerCase()))
      .map((w) => ({
        text: w,
        isDefault: true,
        defaultOrigin: w,
        locked: true,
      })),
    ...splitRiskyWords(config.risky_words).map((w) => ({
      text: w,
      isDefault: false,
      locked: false,
    })),
  ];
  renderRiskyRows();
  dndEnabled.checked = Boolean(config.dnd_enabled);
  dndStart.value = config.dnd_start || '22:00';
  dndEnd.value = config.dnd_end || '08:00';
  dndFullscreen.checked = Boolean(config.dnd_fullscreen);
  memoryEnabled.checked = config.memory_enabled === true;
  memories = loaded.memories ?? [];
  renderMemories();
  skillsItems = loaded.skills ?? [];
  skillsDirCode.textContent = loaded.skills_dir ?? '';
  renderSkills();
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
  $<HTMLInputElement>('#grab_selection').checked = config.grab_selection;
  $<HTMLInputElement>('#wake_word').checked = config.wake_word;
  $<HTMLInputElement>('#persistent_mode').checked = Boolean(
    config.persistent_mode,
  );
  $<HTMLInputElement>('#persistent_interval').value = String(
    config.persistent_interval ?? 2.0,
  );
  $<HTMLInputElement>('#persistent_max_rounds').value = String(
    config.persistent_max_rounds ?? 20,
  );
  $<HTMLInputElement>('#intent_filter').checked = Boolean(config.intent_filter);
  $<HTMLInputElement>('#intent_filter_model').value =
    config.intent_filter_model || '';
  $<HTMLInputElement>('#ghost_pill').checked = Boolean(config.ghost_pill);
  wakeNamesInput.value = config.wake_names || '';
  userTitleInput.value = config.user_title || '';
  voiceprintEnabled.checked = Boolean(config.voiceprint_enabled);
  voiceprintThreshold.value = String(config.voiceprint_threshold ?? 0.65);
  if (loaded.voiceprint) voiceprintState = { ...loaded.voiceprint };
  renderVoiceprint();
  $<HTMLInputElement>('#speak_captions').checked = config.speak_captions;
  $<HTMLInputElement>('#speak_captions').disabled = !loaded.can_speak;
  $('#speak_missing').hidden = loaded.can_speak;
  $<HTMLInputElement>('#edge_tts_consent').checked = Boolean(
    config.edge_tts_consent,
  );
  renderVoices(loaded.voices, config.speaker_voice);
  updateTtsControls();
  const sysPromptEl = $<HTMLTextAreaElement>('#system_prompt');
  sysPromptEl.value = config.system_prompt || '';
  sysPromptEl.placeholder = loaded.default_system_prompt || '';
  $<HTMLTextAreaElement>('#instructions').value = config.instructions;
  void loadMicrophones(config.microphone ?? '');
  setHotkey(loaded.hotkey);
  select(
    loaded.providers.find((p) => p.id === config.provider) ??
      loaded.providers[0],
    false,
  );
  showSection(activeSection);
  document.body.dataset.loading = 'false';
  if (!loaded.ready) say(t(locale, 'settings.msg.pickProvider'));
}

const MODIFIER_KEYS = new Set(['Control', 'Alt', 'Shift', 'Meta']);

function setHotkey(value: string): void {
  hotkey.dataset.value = value;
  hotkey.value = value
    .split('+')
    .filter(Boolean)
    .map((part) => part.replace(/[<>]/g, ''))
    .map((part) =>
      part === 'cmd'
        ? 'Win'
        : part.length === 1
          ? part.toUpperCase()
          : part[0].toUpperCase() + part.slice(1),
    )
    .join(' + ');
}

function keyName(event: KeyboardEvent): string | null {
  const { code } = event;
  if (/^Key[A-Z]$/.test(code)) return code.slice(3).toLowerCase();
  if (/^Digit\d$/.test(code)) return code.slice(5);
  if (/^F\d{1,2}$/.test(code)) return `<${code.toLowerCase()}>`;
  const named: Record<string, string> = {
    Space: '<space>',
    Enter: '<enter>',
    Tab: '<tab>',
    Backquote: '`',
    Slash: '/',
    Period: '.',
    Comma: ',',
  };
  return named[code] ?? null;
}

hotkey.addEventListener('keydown', (event) => {
  if (event.key === 'Tab') return;
  event.preventDefault();
  if (MODIFIER_KEYS.has(event.key)) return;
  const key = keyName(event);
  const mods = [
    event.ctrlKey && '<ctrl>',
    event.altKey && '<alt>',
    event.shiftKey && '<shift>',
    event.metaKey && '<cmd>',
  ].filter(Boolean);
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
      api_key: effectiveApiKey(),
      base_url: baseInput.value,
    })) as string[];
    const list = $<HTMLDataListElement>('#models');
    list.replaceChildren(
      ...models.map((id) =>
        Object.assign(document.createElement('option'), { value: id }),
      ),
    );
    say(
      models.length
        ? t(locale, 'settings.msg.modelsCount', { n: models.length })
        : t(locale, 'settings.msg.modelsEmpty'),
      models.length ? 'ok' : '',
    );
  } catch (error) {
    say(
      `${t(locale, 'settings.msg.modelsError')}${(error as Error).message}`,
      'error',
    );
  }
}

async function testModel(): Promise<void> {
  const btn = $<HTMLButtonElement>('[data-action="test-model"]');
  const box = $('#model_test_result');
  btn.disabled = true;
  box.hidden = false;
  delete box.dataset.tone;
  box.textContent = t(locale, 'settings.model.testing');
  try {
    const res = (await api.request('model.test', {
      provider: selected.id,
      model: modelInput.value,
      api_key: effectiveApiKey(),
      base_url: baseInput.value,
    })) as ModelTestResult;
    box.dataset.tone = 'ok';
    box.textContent = t(locale, 'settings.model.testOk', {
      ttft: res.ttft_ms,
      total: res.total_ms,
      reply: res.reply,
    });
  } catch (error) {
    box.dataset.tone = 'error';
    const msg = (error as Error).message.replace(
      /^Error invoking remote method '[^']+': (Error: )?/,
      '',
    );
    box.textContent = `${t(locale, 'settings.model.testError')}${msg}`;
  } finally {
    btn.disabled = false;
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
    say(
      `${t(locale, 'settings.asr.downloadFailed')}${(error as Error).message}`,
      'error',
    );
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
    renderNav();
    if (res.deleted) say(t(locale, 'settings.asr.deleted'), 'ok');
  } catch (error) {
    say((error as Error).message, 'error');
  }
}

async function startVoiceprintEnroll(): Promise<void> {
  try {
    const res = (await api.request('voiceprint.enroll')) as VoiceprintStatus;
    voiceprintState = { ...voiceprintState, ...res, enrolling: true };
    renderVoiceprint();
    say(t(locale, 'settings.voiceprint.msg.prompt'));
  } catch (error) {
    say(
      `${t(locale, 'settings.voiceprint.msg.failed')}${(error as Error).message}`,
      'error',
    );
  }
}

async function cancelVoiceprintEnroll(): Promise<void> {
  try {
    const res = (await api.request('voiceprint.cancel')) as VoiceprintStatus;
    voiceprintState = { ...voiceprintState, ...res, enrolling: false };
    renderVoiceprint();
    say(t(locale, 'settings.voiceprint.msg.cancelled'));
  } catch {
    // ignore
  }
}

async function clearVoiceprint(): Promise<void> {
  try {
    const res = (await api.request('voiceprint.clear')) as VoiceprintStatus;
    voiceprintState = { ...voiceprintState, ...res, enrolling: false };
    renderVoiceprint();
    say(t(locale, 'settings.voiceprint.msg.cleared'), 'ok');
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
      ...(activeSection === 'provider'
        ? {
            provider: selected.id,
            model: modelInput.value,
            base_url: baseInput.value,
            api_key: effectiveApiKey(),
          }
        : {}),
      mouse_speed: Number(speed.value),
      permission_mode: permissionMode.value,
      confirm_all_actions: permissionMode.value === 'approve',
      ...serializeRiskyRows(),
      grab_selection: $<HTMLInputElement>('#grab_selection').checked,
      wake_word: $<HTMLInputElement>('#wake_word').checked,
      persistent_mode: $<HTMLInputElement>('#persistent_mode').checked,
      persistent_interval: Number(
        $<HTMLInputElement>('#persistent_interval').value || 2.0,
      ),
      persistent_max_rounds: Number(
        $<HTMLInputElement>('#persistent_max_rounds').value || 20,
      ),
      intent_filter: $<HTMLInputElement>('#intent_filter').checked,
      intent_filter_model: $<HTMLInputElement>('#intent_filter_model').value,
      ghost_pill: $<HTMLInputElement>('#ghost_pill').checked,
      wake_names: wakeNamesInput.value,
      user_title: userTitleInput.value,
      voiceprint_enabled: voiceprintEnabled.checked,
      voiceprint_threshold: Number(voiceprintThreshold.value),
      speak_captions: $<HTMLInputElement>('#speak_captions').checked,
      edge_tts_consent: $<HTMLInputElement>('#edge_tts_consent').checked,
      speaker_voice:
        document.querySelector<HTMLInputElement>('input[name="voice"]:checked')
          ?.value ?? settings!.config.speaker_voice,
      system_prompt: $<HTMLTextAreaElement>('#system_prompt').value,
      instructions: $<HTMLTextAreaElement>('#instructions').value,
      microphone: microphone.value,
      hotkey: hotkey.dataset.value ?? '',
      ui_language: uiLanguage.value,
      ui_theme: uiTheme.value,
      ui_opacity: Number(uiOpacity.value),
      dnd_enabled: dndEnabled.checked,
      dnd_start: dndStart.value,
      dnd_end: dndEnd.value,
      dnd_fullscreen: dndFullscreen.checked,
      memory_enabled: memoryEnabled.checked,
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
    say(
      (error as Error).message.replace(
        /^Error invoking remote method '[^']+': (Error: )?/,
        '',
      ),
      'error',
    );
  } finally {
    button.disabled = false;
  }
}

function renderTtsPackCard(
  item: TtsModel,
  anyDownloading: boolean,
): HTMLElement {
  const zh = locale === 'zh-CN';
  const card = document.createElement('div');
  card.className = 'tts-pack';

  const top = document.createElement('div');
  top.className = 'tts-pack__top';

  const info = document.createElement('div');
  info.className = 'tts-pack__info';
  const nameEl = document.createElement('span');
  nameEl.className = 'tts-pack__name';
  nameEl.textContent = zh
    ? item.label_zh || voiceLabel(item.voice)
    : item.label_en || voiceLabel(item.voice);
  const sizeEl = document.createElement('span');
  sizeEl.className = 'tts-pack__size';
  sizeEl.textContent = `~${Math.max(1, Math.round(item.size / 1_000_000))} MB`;
  const badge = document.createElement('span');
  badge.className = item.installed ? 'badge' : 'badge badge--off';
  badge.textContent = item.downloading
    ? zh
      ? `下载中 ${ttsPercent[item.voice] ?? 0}%`
      : `Downloading ${ttsPercent[item.voice] ?? 0}%`
    : item.installed
      ? zh
        ? '已下载'
        : 'Installed'
      : !item.runtime
        ? zh
          ? '需安装 sherpa-onnx'
          : 'Needs sherpa-onnx'
        : zh
          ? '未下载'
          : 'Not downloaded';
  info.append(nameEl, sizeEl, badge);

  const actions = document.createElement('div');
  actions.className = 'asr-actions';

  if (item.downloading) {
    const cancelBtn = document.createElement('button');
    cancelBtn.type = 'button';
    cancelBtn.className = 'btn btn--small';
    cancelBtn.textContent = zh ? '取消下载' : 'Cancel';
    cancelBtn.addEventListener('click', () => {
      void api.request('tts.cancel', { voice: item.voice }).catch((err) => {
        $('#tts_progress').textContent = (err as Error).message;
      });
    });
    actions.append(cancelBtn);
  } else if (item.installed) {
    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'btn btn--small btn--danger';
    delBtn.textContent = zh ? '删除' : 'Delete';
    delBtn.addEventListener('click', () => {
      void api
        .request('tts.delete', { voice: item.voice })
        .then((res) => {
          const data = res as { deleted: boolean; tts_models: TtsModel[] };
          if (settings && data.tts_models)
            settings.tts_models = data.tts_models;
          if (settings)
            settings.voices = settings.voices.filter((v) => v !== item.voice);
          renderVoices(
            settings?.voices ?? [],
            settings?.config.speaker_voice ?? 'alba',
          );
          updateTtsControls();
          if (data.deleted)
            say(
              zh ? '已删除本地 TTS 模型。' : 'Local TTS model deleted.',
              'ok',
            );
        })
        .catch((err) => {
          $('#tts_progress').textContent = (err as Error).message;
        });
    });
    actions.append(delBtn);
  } else {
    const dlBtn = document.createElement('button');
    dlBtn.type = 'button';
    dlBtn.className = 'btn btn--small';
    dlBtn.textContent = zh ? '下载模型' : 'Download';
    dlBtn.disabled = anyDownloading || !item.runtime;
    dlBtn.addEventListener('click', () => {
      ttsPercent[item.voice] = 0;
      item.downloading = true;
      updateTtsControls();
      void api.request('tts.download', { voice: item.voice }).catch((err) => {
        item.downloading = false;
        updateTtsControls();
        $('#tts_progress').textContent = (err as Error).message;
      });
    });
    actions.append(dlBtn);
  }

  top.append(info, actions);
  card.append(top);

  if (item.downloading) {
    const bar = document.createElement('div');
    bar.className = 'asr-progress__bar';
    const fill = document.createElement('div');
    fill.className = 'asr-progress__fill';
    fill.style.width = `${ttsPercent[item.voice] ?? 0}%`;
    bar.append(fill);
    card.append(bar);
  }

  return card;
}

function updateTtsControls(): void {
  const zh = locale === 'zh-CN';
  const ready = Boolean(settings?.can_speak);
  const hasWindows = settings?.voices.some((name) =>
    name.startsWith('windows:'),
  );
  const hasPocket = settings?.voices.some((name) => !name.includes(':'));
  $('#tts_packs_heading').textContent = zh
    ? '可下载离线 TTS 模型（本地 CPU 推理）'
    : 'Downloadable offline TTS models (local CPU)';
  $('#tts_status').textContent = zh
    ? `本地语音 · Windows ${hasWindows ? '可用' : '不可用'} · Pocket TTS（英语）${hasPocket ? '可用' : '未安装'}`
    : `On-device voices · Windows ${hasWindows ? 'available' : 'unavailable'} · Pocket TTS (English) ${hasPocket ? 'available' : 'not installed'}`;
  updateTtsPreviewUi(ready);
  const picked = document.querySelector<HTMLInputElement>(
    'input[name="voice"]:checked',
  );
  $('#edge_tts_consent_row').hidden = !picked?.value.startsWith('edge:');
  $('#edge_tts_consent_text').textContent = zh
    ? '允许 Edge TTS 将要播报的文字发送给微软（联网）。'
    : 'Allow Edge TTS to send spoken text to Microsoft (online).';
  const status = $('#tts_status');
  status.textContent += settings?.edge_tts_ready
    ? zh
      ? ' · Edge 联网可用'
      : ' · Edge online ready'
    : zh
      ? ' · Edge 需安装 edge-tts 与 ffmpeg'
      : ' · Edge requires edge-tts & ffmpeg';

  const packs = $('#tts_packs');
  packs.replaceChildren();
  const list = settings?.tts_models ?? [];
  const anyDownloading = list.some((m) => m.downloading);
  for (const item of list) {
    packs.append(renderTtsPackCard(item, anyDownloading));
  }
}

function updateTtsPreviewUi(ready = Boolean(settings?.can_speak)): void {
  const zh = locale === 'zh-CN';
  const active = ttsPreviewing !== null;
  const preview = $<HTMLButtonElement>('[data-action="tts-preview"]');
  const stop = $<HTMLButtonElement>('[data-action="tts-stop"]');
  preview.textContent = active
    ? ttsPreviewState === 'speaking'
      ? zh
        ? '正在试听…'
        : 'Playing preview…'
      : zh
        ? '正在加载音色…'
        : 'Loading voice…'
    : zh
      ? '试听所选音色'
      : 'Preview selected voice';
  stop.textContent = zh ? '停止试听' : 'Stop preview';
  preview.classList.toggle('is-active', active);
  preview.setAttribute('aria-pressed', String(active));
  preview.disabled = !ready || active;
  stop.disabled = !ready;
  const list = $('.voices__list');
  list.dataset.locked = String(active);
  for (const input of list.querySelectorAll<HTMLInputElement>(
    'input[name="voice"]',
  )) {
    if (active) {
      if (!input.disabled) {
        input.dataset.previewLocked = 'true';
        input.disabled = true;
      }
    } else if (input.dataset.previewLocked === 'true') {
      delete input.dataset.previewLocked;
      input.disabled = false;
    }
  }
}

$('.voices__list').addEventListener('change', updateTtsControls);

keyInput.addEventListener('focus', () => {
  if (keyInput.dataset.saved === 'true') {
    keyInput.value = '';
    keyInput.dataset.saved = 'false';
  }
});
keyInput.addEventListener('input', () => {
  if (keyInput.dataset.saved === 'true') {
    keyInput.dataset.saved = 'false';
  }
});
keyInput.addEventListener('blur', () => {
  if (!keyInput.value.trim() && selected?.has_key) {
    applySavedKeyState(true);
  }
});

api.onEvent((event) => {
  if (event.type === 'tts.progress') {
    const status = String(event.status);
    const voice = String(event.voice ?? '');
    if (status === 'downloading') {
      ttsPercent[voice] = Math.min(
        100,
        Math.max(0, Number(event.percent ?? 0)),
      );
      if (settings?.tts_models) {
        const model = settings.tts_models.find((m) => m.voice === voice);
        if (model) model.downloading = true;
      }
      updateTtsControls();
      $('#tts_progress').textContent = '';
      return;
    }
    delete ttsPercent[voice];
    $('#tts_progress').textContent =
      status === 'error' ? String(event.error ?? '') : '';
    const chosen = document.querySelector<HTMLInputElement>(
      'input[name="voice"]:checked',
    )?.value;
    void api
      .request('settings.get')
      .then((response) => {
        if (!settings) return;
        const fresh = response as Settings;
        Object.assign(settings, {
          voices: fresh.voices,
          tts_models: fresh.tts_models,
          can_speak: fresh.can_speak,
        });
        $<HTMLInputElement>('#speak_captions').disabled = !settings.can_speak;
        $('#speak_missing').hidden = settings.can_speak;
        renderVoices(
          settings.voices,
          status === 'done' && voice
            ? voice
            : (chosen ?? settings.config.speaker_voice),
        );
        updateTtsControls();
        renderNav();
        if (status === 'done')
          say(
            locale === 'zh-CN'
              ? '离线 TTS 模型下载完成，可直接试听。'
              : 'Offline TTS model downloaded and ready.',
            'ok',
          );
      })
      .catch((error) => {
        $('#tts_progress').textContent = (error as Error).message;
      });
    return;
  }
  if (event.type === 'settings.general') {
    showSection('asr');
    return;
  }
  if (event.type === 'preview') {
    const state = String(event.state ?? '');
    const voiceName = String(event.voice ?? '');
    const voice = document.querySelector<HTMLElement>(
      `.voice[data-voice="${CSS.escape(voiceName)}"]`,
    );
    if (voice) voice.dataset.state = state;
    const progress = $('#tts_progress');
    if (state === 'loading') {
      ttsPreviewing = voiceName || ttsPreviewing;
      ttsPreviewState = 'loading';
      progress.textContent =
        locale === 'zh-CN' ? '正在加载音色…' : 'Loading voice…';
      updateTtsPreviewUi();
    } else if (state === 'error') {
      ttsPreviewing = null;
      ttsPreviewState = 'idle';
      progress.textContent =
        (locale === 'zh-CN' ? '试听失败：' : 'Preview failed: ') +
        String(event.error ?? '');
      updateTtsPreviewUi();
    } else if (state === 'speaking') {
      ttsPreviewing = voiceName || ttsPreviewing;
      ttsPreviewState = 'speaking';
      progress.textContent =
        locale === 'zh-CN' ? '正在试听…' : 'Playing preview…';
      updateTtsPreviewUi();
    } else if (state === 'done') {
      ttsPreviewing = null;
      ttsPreviewState = 'idle';
      if (
        progress.textContent === '正在试听…' ||
        progress.textContent === 'Playing preview…' ||
        progress.textContent === '正在加载音色…' ||
        progress.textContent === 'Loading voice…'
      )
        progress.textContent = '';
      updateTtsPreviewUi();
    }
    return;
  }
  if (event.type === 'error' && ttsPreviewing !== null) {
    ttsPreviewing = null;
    ttsPreviewState = 'idle';
    $('#tts_progress').textContent =
      (locale === 'zh-CN' ? '试听失败：' : 'Preview failed: ') +
      String(event.text ?? event.error ?? '');
    updateTtsPreviewUi();
    return;
  }
  if (event.type === 'locale.changed') {
    applyLanguage(String(event.ui_language ?? 'auto'));
    return;
  }
  if (event.type === 'theme.changed') {
    setTheme(String(event.ui_theme ?? 'auto'));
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
      asrProgressText.textContent = file
        ? `${t(locale, 'settings.asr.downloading')} ${pct}% (${file})`
        : `${t(locale, 'settings.asr.downloading')} ${pct}%`;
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
      say(
        `${t(locale, 'settings.asr.downloadFailed')}${String(event.error ?? '')}`,
        'error',
      );
      void refreshAsrModels();
    }
    return;
  }
  if (event.type === 'voiceprint.enrolled') {
    voiceprintState = {
      enrolled: Boolean(event.enrolled),
      sample_count: Number(event.sample_count ?? 0),
      max_samples: Number(event.max_samples ?? voiceprintState.max_samples),
      path: String(event.path ?? voiceprintState.path),
      enrolling: false,
    };
    renderVoiceprint();
    if (event.ok) {
      say(
        t(locale, 'settings.voiceprint.msg.enrolled', {
          n: voiceprintState.sample_count,
          max: voiceprintState.max_samples,
        }),
        'ok',
      );
    } else {
      say(
        `${t(locale, 'settings.voiceprint.msg.failed')}${String(event.error ?? '')}`,
        'error',
      );
    }
  }
});

nav.addEventListener('click', (event) => {
  const toggleBtn = (event.target as HTMLElement).closest<HTMLElement>(
    '[data-toggle-group]',
  );
  if (toggleBtn?.dataset.toggleGroup) {
    const key = toggleBtn.dataset.toggleGroup;
    collapsedGroups[key] = !collapsedGroups[key];
    const groupEl = toggleBtn.closest<HTMLElement>('.nav-group');
    if (groupEl) groupEl.dataset.collapsed = String(collapsedGroups[key]);
    return;
  }
  const id = (event.target as HTMLElement).closest<HTMLElement>('.provider')
    ?.dataset.id;
  if (!id) return;
  if (id === '__general') {
    showSection('general');
    return;
  }
  if (id === '__appearance') {
    showSection('appearance');
    return;
  }
  if (id === '__permissions') {
    showSection('permissions');
    return;
  }
  if (id === '__memory') {
    showSection('memory');
    return;
  }
  if (id === '__skills') {
    showSection('skills');
    void api
      .request('skills.reload')
      .then((res) => {
        const data = res as { skills?: SkillItem[]; skills_dir?: string };
        skillsItems = data.skills ?? [];
        if (data.skills_dir) skillsDirCode.textContent = data.skills_dir;
        renderSkills();
        renderNav();
      })
      .catch(() => {});
    return;
  }
  if (id === '__asr') {
    showSection('asr');
    return;
  }
  if (id === '__tts') {
    showSection('tts');
    return;
  }
  const provider = settings?.providers.find((p) => p.id === id);
  if (provider) {
    activeSection = 'provider';
    showSection('provider');
    select(provider);
  }
});

uiLanguage.addEventListener('change', () => applyLanguage(uiLanguage.value));
uiTheme.addEventListener('change', () => setTheme(uiTheme.value));
uiOpacity.addEventListener('input', () => {
  opacityOut.textContent = `${Math.round(Number(uiOpacity.value) * 100)}%`;
});
speechModel.addEventListener('change', () => updateAsrControls());
voiceprintThreshold.addEventListener('input', () => {
  voiceprintThresholdOut.textContent = thresholdLabel(
    Number(voiceprintThreshold.value),
  );
});

document.addEventListener('click', (event) => {
  const action = (event.target as HTMLElement).closest<HTMLElement>(
    '[data-action]',
  )?.dataset.action;
  if (action === 'theme-toggle') {
    const next = resolveTheme(themeSetting) === 'dark' ? 'light' : 'dark';
    setTheme(next);
    return;
  }
  if (action === 'retry') {
    void loadSettings();
    return;
  }
  if (!settings && action !== 'close') return;
  if (action === 'tts-preview' && settings?.can_speak) {
    if (ttsPreviewing !== null) return;
    const picked = document.querySelector<HTMLInputElement>(
      'input[name="voice"]:checked',
    );
    if (!picked || picked.disabled) {
      $('#tts_progress').textContent =
        locale === 'zh-CN'
          ? '当前选中的音色不可用，请先选择一个可用音色或下载本地 TTS 模型。'
          : 'The selected voice is unavailable. Pick an available voice or download a local TTS model first.';
    } else {
      const online = picked.value.startsWith('edge:');
      if (!online || $<HTMLInputElement>('#edge_tts_consent').checked) {
        ttsPreviewing = picked.value;
        ttsPreviewState = 'loading';
        $('#tts_progress').textContent =
          locale === 'zh-CN' ? '正在加载音色…' : 'Loading voice…';
        updateTtsPreviewUi();
        api.command('voice.preview', {
          voice: picked.value,
          online_confirmed: online,
        });
      } else {
        $('#tts_progress').textContent =
          locale === 'zh-CN'
            ? '请先勾选联网说明。'
            : 'Check the online consent box first.';
      }
    }
  }
  if (action === 'tts-stop') {
    api.command('voice.hush');
    ttsPreviewing = null;
    ttsPreviewState = 'idle';
    for (const el of document.querySelectorAll<HTMLElement>('.voice')) {
      delete el.dataset.state;
    }
    $('#tts_progress').textContent = '';
    updateTtsPreviewUi();
  }
  if (action === 'risky-add') {
    riskyRows.push({ text: '', isDefault: false, locked: false });
    renderRiskyRows(riskyRows.length - 1);
  }
  if (action === 'memory-clear') {
    void api
      .request('memories.clear')
      .then(() => {
        memories = [];
        renderMemories();
        renderNav();
      })
      .catch((err) => say((err as Error).message, 'error'));
  }
  if (action === 'skills-refresh') {
    void api
      .request('skills.reload')
      .then((res) => {
        const data = res as {
          skills?: SkillItem[];
          skills_dir?: string;
          count?: number;
        };
        skillsItems = data.skills ?? [];
        if (data.skills_dir) skillsDirCode.textContent = data.skills_dir;
        renderSkills();
        renderNav();
        const msg = t(locale, 'settings.skills.refreshed', {
          n: data.count ?? skillsItems.length,
        });
        skillsStatus.textContent = msg;
        say(msg, 'ok');
      })
      .catch((err) => {
        skillsStatus.textContent = (err as Error).message;
        say((err as Error).message, 'error');
      });
  }
  if (action === 'skills-copy-prompt') {
    void api
      .request('skills.prompt', { locale })
      .then(async (res) => {
        const data = res as { prompt: string };
        await navigator.clipboard.writeText(data.prompt);
        skillsStatus.textContent = t(locale, 'settings.skills.copied');
        say(t(locale, 'settings.skills.copied'), 'ok');
      })
      .catch((err) => say((err as Error).message, 'error'));
  }
  if (action === 'skill-import') {
    const pathVal = skillImportPath.value.trim();
    const contentVal = skillImportContent.value.trim();
    if (!pathVal && !contentVal) return;
    void api
      .request('skills.import', { path: pathVal, content: contentVal })
      .then((res) => {
        const data = res as { skills?: SkillItem[]; skills_dir?: string };
        skillsItems = data.skills ?? [];
        if (data.skills_dir) skillsDirCode.textContent = data.skills_dir;
        skillImportPath.value = '';
        skillImportContent.value = '';
        renderSkills();
        renderNav();
        skillsStatus.textContent =
          locale === 'zh-CN' ? '技能导入成功。' : 'Skill imported.';
        say(skillsStatus.textContent, 'ok');
      })
      .catch((err) => {
        skillsStatus.textContent = (err as Error).message;
        say((err as Error).message, 'error');
      });
  }
  if (action === 'fetch') void fetchModels();
  if (action === 'test-model') void testModel();
  if (action === 'refresh-microphones')
    void loadMicrophones(microphone.value, true);
  if (action === 'close') api.ui('settings:close');
  if (action === 'asr-download') void startAsrDownload();
  if (action === 'asr-cancel') void cancelAsrDownload();
  if (action === 'asr-delete') void deleteAsrModel();
  if (action === 'voiceprint-enroll') void startVoiceprintEnroll();
  if (action === 'voiceprint-cancel') void cancelVoiceprintEnroll();
  if (action === 'voiceprint-clear') void clearVoiceprint();
  if (action === 'system-prompt-load') {
    $<HTMLTextAreaElement>('#system_prompt').value =
      settings?.default_system_prompt || '';
  }
  if (action === 'system-prompt-reset') {
    $<HTMLTextAreaElement>('#system_prompt').value = '';
  }
  if (action === 'forget') {
    api.command('chat.new');
    say(t(locale, 'settings.msg.forgotten'), 'ok');
  }
  if (action === 'copy')
    void navigator.clipboard
      .writeText(selected.sign_in)
      .then(() => say(t(locale, 'settings.msg.copied'), 'ok'));
});

speed.addEventListener(
  'input',
  () => ($('#speed_out').textContent = speedLabel(Number(speed.value))),
);
form.addEventListener('submit', (event) => {
  event.preventDefault();
  if (settings) void save();
});

async function loadSettings(): Promise<void> {
  const retry = $<HTMLButtonElement>('[data-action="retry"]');
  retry.hidden = true;
  document.body.dataset.loading = 'true';
  $<HTMLButtonElement>('button[type="submit"]').disabled = true;
  say(t(locale, 'settings.loading'));
  try {
    await load();
    $<HTMLButtonElement>('button[type="submit"]').disabled = false;
    if (settings?.ready) say('');
  } catch (error) {
    retry.textContent = t(locale, 'settings.retry');
    retry.hidden = false;
    say(
      `${t(locale, 'settings.msg.engineDown')}${(error as Error).message}`,
      'error',
    );
  }
}

setTheme('auto');
applyI18n(locale);
void loadSettings();
