// The one contract between the main process, the preload and the windows.

export const CHANNELS = {
  request: 'engine:request', // renderer -> main, answered by the engine
  command: 'engine:command', // renderer -> main, fire and forget
  event: 'engine:event', // main -> renderer
  layout: 'bar:layout', // bar -> main: its mode and the height it needs
  ui: 'ui:action', // renderer -> main: window actions
} as const;

export const ENGINE_REQUESTS = [
  'hello',
  'settings.get',
  'settings.save',
  'models.list',
  'model.test',
  'microphones.list',
  'asr.models',
  'tts.download',
  'tts.cancel',
  'tts.delete',
  'asr.download',
  'asr.cancel',
  'asr.delete',
  'voiceprint.status',
  'voiceprint.enroll',
  'voiceprint.cancel',
  'voiceprint.clear',
  'memories.list',
  'memories.delete',
  'memories.clear',
  'skills.list',
  'skills.reload',
  'skills.import',
  'skills.toggle',
  'skills.delete',
  'skills.prompt',
  'chat.history',
] as const;
export const ENGINE_COMMANDS = [
  'task.run',
  'task.pause',
  'task.resume',
  'task.stop',
  'task.confirm',
  'permission.set',
  'persistent.set',
  'chat.new',
  'voice.start',
  'voice.stop',
  'voice.cancel',
  'voice.preview',
  'voice.hush',
] as const;
export const UI_ACTIONS = [
  'bar:show',
  'bar:hide',
  'settings:open',
  'history:open',
  'history:close',
  'beacon:menu',
  'beacon:hint-show',
  'beacon:hint-hide',
  'beacon:settings',
  'beacon:hit-enter',
  'beacon:hit-leave',
  'beacon:drag-start',
  'beacon:drag-move',
  'beacon:drag-end',
  'settings:close',
] as const;
export const BAR_MODES = ['idle', 'working', 'confirm', 'done'] as const;
export const PERMISSION_MODES = [
  'approve',
  'auto',
  'full',
  'unrestricted',
] as const;

export type EngineRequest = (typeof ENGINE_REQUESTS)[number];
export type EngineCommand = (typeof ENGINE_COMMANDS)[number];
export type UiAction = (typeof UI_ACTIONS)[number];
export type BarMode = (typeof BAR_MODES)[number];
export type PermissionMode = (typeof PERMISSION_MODES)[number];

export type Payload = Record<string, string | number | boolean | null>;
export type EngineEvent = { type: string; [field: string]: unknown };

export interface Provider {
  id: string;
  label: string;
  kind: 'plan' | 'api' | 'local';
  default_model: string;
  base_url?: string;
  installed: boolean;
  sign_in: string;
  help: string;
  has_key: boolean;
  hint?: string;
  custom?: boolean;
}

export interface AsrModel {
  id: string;
  name: string;
  engine: string;
  size_mb: number;
  languages: string[];
  installed: boolean;
  runtime_available: boolean;
  recommended: boolean;
  downloading: boolean;
  path: string;
}

export interface VoiceprintStatus {
  enrolled: boolean;
  sample_count: number;
  max_samples: number;
  path: string;
  enrolling: boolean;
}

export interface TtsModel {
  voice: string;
  size: number;
  installed: boolean;
  runtime: boolean;
  downloading: boolean;
  lang?: string;
  recommended?: boolean;
  label_zh?: string;
  label_en?: string;
}

export interface MemoryItem {
  id: string;
  title: string;
  summary: string;
  detail: string;
  created_at: string;
  updated_at: string;
  source: string;
}

export interface SkillItem {
  id: string;
  name: string;
  description: string;
  enabled: boolean;
  path: string;
  content: string;
}

export interface Settings {
  config: {
    provider: string;
    model: string | null;
    base_url: string | null;
    mouse_speed: number;
    confirm_all_actions: boolean;
    permission_mode?: PermissionMode;
    risky_words?: string;
    disabled_default_risky_words?: string;
    grab_selection: boolean;
    wake_word: boolean;
    wake_names: string;
    user_title?: string;
    persistent_mode?: boolean;
    persistent_interval?: number;
    persistent_max_rounds?: number;
    intent_filter?: boolean;
    intent_filter_model?: string;
    ghost_pill?: boolean;
    voiceprint_enabled: boolean;
    voiceprint_threshold: number;
    system_prompt?: string;
    instructions: string;
    microphone: string;
    speak_captions: boolean;
    speaker_voice: string;
    edge_tts_consent?: boolean;
    ui_language: string;
    ui_theme?: string;
    ui_opacity?: number;
    dnd_enabled?: boolean;
    dnd_start?: string;
    dnd_end?: string;
    dnd_fullscreen?: boolean;
    memory_enabled?: boolean;
    speech_model: string;
    asr_source: string;
    asr_language: string;
    asr_custom_repo: string;
    auto_download_asr: boolean;
  };
  default_risky_words?: string[];
  memories?: MemoryItem[];
  skills?: SkillItem[];
  skills_dir?: string;
  hotkey: string;
  can_speak: boolean;
  voices: string[];
  asr_models: AsrModel[];
  edge_tts_ready?: boolean;
  tts_models?: TtsModel[];
  voiceprint: VoiceprintStatus;
  default_system_prompt?: string;
  providers: Provider[];
  ready: boolean;
}

export interface HistoryAction {
  kind: 'tool' | 'say' | 'status' | 'error' | 'steer';
  text: string;
  ts?: string;
  elapsed_ms?: number;
  thumb?: string;
}

export interface HistoryTurn {
  id: number;
  timestamp: string;
  user: string;
  context: { window?: string; selection?: string };
  actions: HistoryAction[];
  answer: string;
  duration_s: number | null;
  status: 'running' | 'done' | 'error' | 'stopped';
}

export interface ContextMessageSummary {
  role: string;
  text: string;
  has_image: boolean;
  tool_calls?: { name: string; arguments: string }[];
  tool_call_id?: string;
}

export interface ChatHistoryPayload {
  turns: HistoryTurn[];
  context_messages: ContextMessageSummary[];
  running: boolean;
}

export interface ModelTestResult {
  ok: boolean;
  model: string;
  ttft_ms: number;
  total_ms: number;
  reply: string;
}

export interface OpenSkyApi {
  request(type: EngineRequest, payload?: Payload): Promise<unknown>;
  command(type: EngineCommand, payload?: Payload): void;
  layout(mode: BarMode, height: number): void;
  ui(action: UiAction, payload?: Payload): void;
  onEvent(callback: (event: EngineEvent) => void): () => void;
}

export const includes = <T extends string>(
  list: readonly T[],
  value: unknown,
): value is T =>
  typeof value === 'string' && (list as readonly string[]).includes(value);
