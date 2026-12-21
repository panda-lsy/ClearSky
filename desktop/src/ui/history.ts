import logoUrl from '../../assets/tray.png';
import {
  applyI18n,
  resolveLocale,
  t,
  type Locale,
  type MessageKey,
} from '../shared/i18n';
import type {
  ChatHistoryPayload,
  ContextMessageSummary,
  EngineEvent,
  HistoryAction,
  HistoryTurn,
} from '../shared/ipc';
import { renderMarkdown } from '../shared/markdown';
import { applyTheme } from '../shared/theme';

const api = window.opensky;
const brandLogo = document.querySelector<HTMLImageElement>('.brand-logo')!;
const timelinePanel = document.getElementById('timeline-panel')!;
const contextPanel = document.getElementById('context-panel')!;
const timelineCount = document.getElementById('timeline-count')!;
const contextCount = document.getElementById('context-count')!;
const errorBanner = document.getElementById('error-banner')!;
const loadingState = document.getElementById('loading-state')!;
const refreshBtn = document.getElementById('refresh-btn') as HTMLButtonElement;
const newChatBtn = document.getElementById('new-chat-btn') as HTMLButtonElement;
const tabs = Array.from(document.querySelectorAll<HTMLButtonElement>('.tab'));

brandLogo.src = logoUrl;

let locale: Locale = resolveLocale('auto');
let activeTab: 'timeline' | 'context' = 'timeline';
let latest: ChatHistoryPayload = {
  turns: [],
  context_messages: [],
  running: false,
};
const expandedTurns = new Set<number>();
let refreshTimer: number | null = null;

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className?: string,
  text?: string,
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function setTab(next: 'timeline' | 'context'): void {
  activeTab = next;
  for (const tab of tabs) {
    const selected = tab.dataset.tab === next;
    tab.classList.toggle('is-active', selected);
    tab.setAttribute('aria-selected', String(selected));
  }
  timelinePanel.hidden = next !== 'timeline';
  contextPanel.hidden = next !== 'context';
}

function actionKindLabel(kind: HistoryAction['kind']): string {
  const key = `history.kind.${kind}` as MessageKey;
  return t(locale, key);
}

function statusLabel(status: HistoryTurn['status']): string {
  switch (status) {
    case 'running':
      return t(locale, 'history.running');
    case 'stopped':
      return t(locale, 'history.stopped');
    case 'error':
      return t(locale, 'history.failed');
    default:
      return t(locale, 'history.done');
  }
}

function roleLabel(role: string): string {
  switch (role) {
    case 'system':
      return t(locale, 'history.role.system');
    case 'user':
      return t(locale, 'history.role.user');
    case 'assistant':
      return t(locale, 'history.role.assistant');
    case 'tool':
      return t(locale, 'history.role.tool');
    default:
      return role || 'message';
  }
}

function renderTurn(turn: HistoryTurn): HTMLElement {
  const card = el('article', 'turn');

  const head = el('div', 'turn-head');
  head.append(el('p', 'turn-user', turn.user));

  const meta = el('div', 'turn-meta');
  if (turn.timestamp) meta.append(el('span', '', turn.timestamp));
  if (turn.duration_s !== null && turn.duration_s > 0) {
    meta.append(
      el(
        'span',
        '',
        t(locale, 'history.duration', { s: turn.duration_s.toFixed(1) }),
      ),
    );
  }
  meta.append(
    el(
      'span',
      `status-pill status-pill--${turn.status}`,
      statusLabel(turn.status),
    ),
  );
  head.append(meta);
  card.append(head);

  if (turn.context?.window || turn.context?.selection) {
    const tags = el('div', 'context-tags');
    if (turn.context.window) {
      tags.append(
        el(
          'span',
          'tag',
          t(locale, 'history.windowTag', { name: turn.context.window }),
        ),
      );
    }
    if (turn.context.selection) {
      tags.append(el('span', 'tag', t(locale, 'history.selectionTag')));
    }
    card.append(tags);
  }

  if (turn.actions.length > 0) {
    const details = el('details', 'action-group');
    details.open = expandedTurns.has(turn.id) || turn.status === 'running';
    details.addEventListener('toggle', () => {
      if (details.open) expandedTurns.add(turn.id);
      else expandedTurns.delete(turn.id);
    });

    const summary = el('summary', 'action-summary');
    summary.append(el('span', 'action-glyph', '>_'));
    const labelText =
      turn.actions.length === 1
        ? t(locale, 'history.actionsSingle')
        : t(locale, 'history.actionsCount', { n: turn.actions.length });
    summary.append(el('span', '', labelText));
    summary.append(el('span', 'action-chevron', '▸'));
    details.append(summary);

    const list = el('ol', 'action-list');
    turn.actions.forEach((action, idx) => {
      const li = el('li', 'action-item');
      li.append(el('span', 'action-index', String(idx + 1)));
      li.append(
        el(
          'span',
          `action-kind action-kind--${action.kind}`,
          actionKindLabel(action.kind),
        ),
      );
      const body = el('div', 'action-body');
      const line = el('div', 'action-line');
      line.append(el('span', 'action-text', action.text));
      if (action.ts || typeof action.elapsed_ms === 'number') {
        const parts: string[] = [];
        if (action.ts) parts.push(action.ts);
        if (typeof action.elapsed_ms === 'number') {
          parts.push(`+${(action.elapsed_ms / 1000).toFixed(1)}s`);
        }
        line.append(el('span', 'action-time', parts.join(' · ')));
      }
      body.append(line);
      if (action.thumb) {
        const img = el('img', 'action-thumb') as HTMLImageElement;
        img.src = action.thumb;
        img.alt = action.text;
        img.loading = 'lazy';
        img.addEventListener('click', () => {
          img.classList.toggle('is-zoomed');
        });
        body.append(img);
      }
      li.append(body);
      list.append(li);
    });
    details.append(list);
    card.append(details);
  } else if (turn.status !== 'running') {
    card.append(el('div', 'action-empty', t(locale, 'history.noActions')));
  }

  if (turn.answer) {
    const answerBox = el('div', 'turn-answer md-body');
    renderMarkdown(answerBox, turn.answer);
    card.append(answerBox);
  }

  return card;
}

function renderContextMessage(msg: ContextMessageSummary): HTMLElement {
  const card = el('article', 'ctx-card');
  const head = el('div', 'ctx-head');
  head.append(
    el('span', `role-badge role-badge--${msg.role}`, roleLabel(msg.role)),
  );
  if (msg.has_image) {
    head.append(el('span', 'tag', t(locale, 'history.screenshot')));
  }
  if (msg.tool_call_id) {
    head.append(el('span', 'tag', `#${msg.tool_call_id}`));
  }
  card.append(head);

  if (msg.text) {
    card.append(el('p', 'ctx-body', msg.text));
  }

  if (msg.tool_calls && msg.tool_calls.length > 0) {
    const tools = el('div', 'ctx-tools');
    for (const call of msg.tool_calls) {
      const row = el('div', 'ctx-tool');
      row.append(el('span', 'ctx-tool-name', call.name));
      row.append(document.createTextNode(`(${call.arguments})`));
      tools.append(row);
    }
    card.append(tools);
  }

  return card;
}

function render(): void {
  timelineCount.textContent = String(latest.turns.length);
  contextCount.textContent = String(latest.context_messages.length);
  newChatBtn.disabled = latest.running || latest.turns.length === 0;

  timelinePanel.replaceChildren();
  if (latest.turns.length === 0) {
    timelinePanel.append(el('div', 'empty-state', t(locale, 'history.empty')));
  } else {
    for (const turn of latest.turns) {
      timelinePanel.append(renderTurn(turn));
    }
  }

  contextPanel.replaceChildren();
  if (latest.context_messages.length === 0) {
    contextPanel.append(
      el('div', 'empty-state', t(locale, 'history.contextEmpty')),
    );
  } else {
    for (const msg of latest.context_messages) {
      contextPanel.append(renderContextMessage(msg));
    }
  }
}

async function refresh(showLoading = false): Promise<void> {
  if (showLoading) loadingState.hidden = false;
  errorBanner.hidden = true;
  try {
    latest = (await api.request('chat.history')) as ChatHistoryPayload;
    render();
  } catch (err) {
    errorBanner.textContent = `${t(locale, 'history.error')}${err instanceof Error ? err.message : String(err)}`;
    errorBanner.hidden = false;
  } finally {
    loadingState.hidden = true;
  }
}

function scheduleRefresh(): void {
  if (refreshTimer !== null) window.clearTimeout(refreshTimer);
  refreshTimer = window.setTimeout(() => {
    refreshTimer = null;
    void refresh(false);
  }, 80);
}

for (const tab of tabs) {
  tab.addEventListener('click', () => {
    setTab(tab.dataset.tab === 'context' ? 'context' : 'timeline');
  });
}

refreshBtn.addEventListener('click', () => void refresh(false));
newChatBtn.addEventListener('click', () => {
  api.command('chat.new');
  expandedTurns.clear();
  scheduleRefresh();
});

api.onEvent((event: EngineEvent) => {
  if (event.type === 'locale.changed') {
    locale = resolveLocale(String(event.ui_language ?? 'auto'));
    applyI18n(locale);
    document.title = t(locale, 'history.windowTitle');
    render();
    return;
  }
  if (event.type === 'theme.changed') {
    applyTheme(String(event.ui_theme ?? 'auto'));
    return;
  }
  if (
    event.type === 'history.updated' ||
    event.type === 'finished' ||
    event.type === 'working'
  ) {
    scheduleRefresh();
  }
});

async function init(): Promise<void> {
  applyTheme('auto');
  applyI18n(locale);
  try {
    const hello = (await api.request('hello')) as {
      ui_language?: string;
      ui_theme?: string;
    };
    if (hello.ui_theme) applyTheme(hello.ui_theme);
    locale = resolveLocale(hello.ui_language ?? 'auto');
    applyI18n(locale);
    document.title = t(locale, 'history.windowTitle');
  } catch {
    // Fall back to default locale/theme.
  }
  setTab(activeTab);
  await refresh(true);
}

void init();
