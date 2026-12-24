import {
  app,
  BrowserWindow,
  ipcMain,
  Menu,
  nativeImage,
  nativeTheme,
  screen,
  session,
  shell,
  Tray,
  type IpcMainEvent,
  type IpcMainInvokeEvent,
} from 'electron';
import fs from 'node:fs';
import path from 'node:path';
import started from 'electron-squirrel-startup';
import { Engine, engineCommand } from './engine';
import { geometryToOverlay, pointerToOverlay } from './overlay-geometry';
import {
  BAR_MODES,
  CHANNELS,
  ENGINE_COMMANDS,
  ENGINE_REQUESTS,
  includes,
  UI_ACTIONS,
  type BarMode,
  type EngineEvent,
  type Payload,
} from './shared/ipc';
import { resolveLocale, t, type Locale } from './shared/i18n';

if (started || !app.requestSingleInstanceLock()) app.quit();

const BAR_WIDTH = 720;
const PILL = { width: 520, height: 80 };
const BAR_HEIGHT = { min: 104, max: 600 };
const MAX_TEXT = 20_000;

type Page = 'bar' | 'overlay' | 'settings' | 'beacon' | 'history';
let bar: BrowserWindow | null = null;
let beacon: BrowserWindow | null = null;
let overlay: BrowserWindow | null = null;
let settings: BrowserWindow | null = null;
let historyWin: BrowserWindow | null = null;
let tray: Tray | null = null;
let barMode: BarMode = 'idle';
let uiLanguage = 'auto';
let uiTheme = 'auto';
let uiOpacity = 1.0;
let ghostPill = false;
let quitting = false; // only Quit, or "Quit OpenSky", ends the app; nothing else closes its windows
const engine = new Engine(engineCommand());
const currentLocale = (): Locale => resolveLocale(uiLanguage, app.getLocale());
const hideFromCapture = !process.env.OPENSKY_SHOW_IN_CAPTURE; // set it to take screenshots of OpenSky itself

const asset = (name: string) =>
  path.join(
    app.isPackaged
      ? path.join(process.resourcesPath, 'assets')
      : path.join(app.getAppPath(), 'assets'),
    name,
  );

function load(win: BrowserWindow, page: Page): void {
  if (MAIN_WINDOW_VITE_DEV_SERVER_URL)
    void win.loadURL(`${MAIN_WINDOW_VITE_DEV_SERVER_URL}/${page}.html`);
  else
    void win.loadFile(
      path.join(__dirname, `../renderer/${MAIN_WINDOW_VITE_NAME}/${page}.html`),
    );
}

function trusted(url: string | undefined): boolean {
  if (!url) return false;
  if (MAIN_WINDOW_VITE_DEV_SERVER_URL)
    return url.startsWith(MAIN_WINDOW_VITE_DEV_SERVER_URL);
  return url.startsWith('file://');
}

function harden(win: BrowserWindow): void {
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith('https://')) void shell.openExternal(url);
    return { action: 'deny' };
  });
  win.webContents.on('will-navigate', (event) => event.preventDefault());
}

function create(
  options: Electron.BrowserWindowConstructorOptions,
  page: Page,
): BrowserWindow {
  const win = new BrowserWindow({
    ...options,
    show: false,
    icon: asset('icon.ico'),
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
    },
  });
  harden(win);
  load(win, page);
  win.webContents.on('render-process-gone', (_event, details) => {
    if (details.reason === 'clean-exit' || win.isDestroyed()) return;
    console.error(`[${page}] renderer ${details.reason}; reloading`);
    load(win, page);
  });
  if (page !== 'settings' && page !== 'history') {
    win.on('close', (event) => {
      if (quitting) return;
      event.preventDefault(); // Alt+F4 on the bar hides it; OpenSky keeps listening
      if (page === 'bar') win.hide();
    });
  }
  return win;
}

// -- start with Windows --------------------------------------------------------

/** An installed OpenSky starts through Squirrel's Update.exe, which runs the newest version. */
const updateExe = path.resolve(
  path.dirname(process.execPath),
  '..',
  'Update.exe',
);
// Only an installed copy can start with Windows: a build run from its folder has no Update.exe to point at.
const installed = app.isPackaged && fs.existsSync(updateExe);

function loginItem(openAtLogin?: boolean): Electron.Settings {
  return {
    openAtLogin,
    path: updateExe,
    args: ['--processStart', `"${path.basename(process.execPath)}"`],
  };
}

function startsWithWindows(): boolean {
  return installed && app.getLoginItemSettings(loginItem()).openAtLogin;
}

function setStartWithWindows(on: boolean): void {
  if (installed) app.setLoginItemSettings(loginItem(on));
}

/** On by default: the first run of an installed OpenSky turns it on; after that the tray switch decides. */
function startWithWindowsOnFirstRun(): void {
  if (!installed) return;
  const marker = path.join(app.getPath('userData'), 'start-with-windows-set');
  if (fs.existsSync(marker)) return;
  setStartWithWindows(true);
  fs.writeFileSync(marker, '');
}

// -- windows ------------------------------------------------------------------

/** A window can be gone between two engine events (closed, or its renderer crashed); skip it then. */
function deliver(
  win: BrowserWindow | null,
  event: EngineEvent | Record<string, unknown>,
): void {
  if (win && !win.isDestroyed()) win.webContents.send(CHANNELS.event, event);
}

function setFloatingBounds(
  win: BrowserWindow | null,
  bounds: Electron.Rectangle,
): void {
  if (!win || win.isDestroyed()) return;
  // On Windows, setBounds on a non-resizable transparent window can fail to
  // resize the client area or drift under DPI scaling.
  win.setResizable(true);
  win.setBounds(bounds);
  win.setResizable(false);
}

function allDisplaysBounds(): Electron.Rectangle {
  const displays = screen.getAllDisplays();
  if (!displays.length) return screen.getPrimaryDisplay().bounds;
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const d of displays) {
    minX = Math.min(minX, d.bounds.x);
    minY = Math.min(minY, d.bounds.y);
    maxX = Math.max(maxX, d.bounds.x + d.bounds.width);
    maxY = Math.max(maxY, d.bounds.y + d.bounds.height);
  }
  return {
    x: Math.round(minX),
    y: Math.round(minY),
    width: Math.round(maxX - minX),
    height: Math.round(maxY - minY),
  };
}

function createOverlay(): void {
  const bounds = allDisplaysBounds();
  overlay = create(
    {
      ...bounds,
      frame: false,
      transparent: true,
      backgroundColor: '#00000000',
      focusable: false,
      resizable: false,
      skipTaskbar: true,
      hasShadow: false,
      enableLargerThanScreen: true,
    },
    'overlay',
  );
  overlay.setIgnoreMouseEvents(true);
  overlay.setAlwaysOnTop(true, 'screen-saver');
  overlay.setContentProtection(hideFromCapture); // the model never sees its own drawings
  overlay.once('ready-to-show', () => overlay?.showInactive());
  overlay.on('closed', () => {
    overlay = null;
    if (!quitting) createOverlay(); // however it went, OpenSky keeps its overlay until Quit
  });
}

const BEACON = { size: 34, top: 2 }; // compact dot at top middle; outer transparent ring is click-through

let beaconHint = false;
let beaconAnchor: { centerX: number; topY: number } | null = null;
let beaconDragStart: { x: number; y: number } | null = null;

function clampBeaconPos(
  x: number,
  y: number,
  width: number,
  height: number,
): { x: number; y: number } {
  const all = allDisplaysBounds();
  const dotPad = 6;
  const minX = all.x - dotPad;
  const maxX = all.x + all.width - width + dotPad;
  const minY = all.y - dotPad;
  const maxY = all.y + all.height - height + dotPad;
  return {
    x: Math.round(Math.min(Math.max(x, minX), maxX)),
    y: Math.round(Math.min(Math.max(y, minY), maxY)),
  };
}

function placeBeacon(): void {
  const area = screen.getPrimaryDisplay().workArea;
  const width = beaconHint ? 280 : BEACON.size;
  const height = beaconHint ? 92 : BEACON.size;
  const rawX = beaconAnchor
    ? beaconAnchor.centerX - width / 2
    : area.x + (area.width - width) / 2;
  const rawY = beaconAnchor ? beaconAnchor.topY : area.y + BEACON.top;
  const pos = clampBeaconPos(rawX, rawY, width, height);
  setFloatingBounds(beacon, { width, height, x: pos.x, y: pos.y });
}

function createBeacon(): void {
  beacon = create(
    {
      width: BEACON.size,
      height: BEACON.size,
      frame: false,
      transparent: true,
      backgroundColor: '#00000000',
      focusable: false,
      resizable: false,
      skipTaskbar: true,
      hasShadow: false,
    },
    'beacon',
  );
  placeBeacon();
  beacon.setIgnoreMouseEvents(true, { forward: true });
  beacon.setAlwaysOnTop(true, 'screen-saver');
  // Windows capture exclusion also hides the status dot on remote/virtual displays.
  // This window contains only the status dot and generic readiness hint; keep bar/overlay protected.
  beacon.setContentProtection(process.platform !== 'win32' && hideFromCapture);
  beacon.once('ready-to-show', () => beacon?.showInactive());
  beacon.on('closed', () => {
    beacon = null;
    if (!quitting) createBeacon(); // however it went, OpenSky keeps its beacon until Quit
  });
}

function createBar(): void {
  bar = create(
    {
      width: BAR_WIDTH,
      height: BAR_HEIGHT.min,
      frame: false,
      transparent: true,
      backgroundColor: '#00000000',
      resizable: false,
      maximizable: false,
      minimizable: false,
      fullscreenable: false,
      skipTaskbar: true,
      hasShadow: false,
    },
    'bar',
  );
  bar.setAlwaysOnTop(true, 'screen-saver');
  bar.setContentProtection(hideFromCapture);
  bar.on('closed', () => {
    bar = null;
    if (!quitting) createBar(); // however it went, OpenSky keeps its bar until Quit
  });
  bar.on('blur', () => {
    if (barMode === 'idle' || barMode === 'done') bar?.hide();
  });
}

const BAR_LINGER_MS = 12_000; // an idle or finished bar steps aside on its own
const PILL_DODGE_PAD = 48; // extra margin so clicks near the floating pill never hit it
const PILL_CLICK_THROUGH_MS = 450;
let hideTimer: NodeJS.Timeout | undefined;
let clickThroughTimer: NodeJS.Timeout | undefined;
let pillDock: 'bottom' | 'top' = 'bottom';
let pillHeight = PILL.height;

function placeWorkingPill(height: number): void {
  if (!bar || bar.isDestroyed()) return;
  const area = screen.getPrimaryDisplay().workArea;
  const h =
    height > PILL.height ? Math.round(Math.min(height, 360)) : PILL.height;
  pillHeight = h;
  const y = pillDock === 'top' ? area.y + 64 : area.y + area.height - h - 12;
  setFloatingBounds(bar, {
    width: PILL.width,
    height: h,
    x: Math.round(area.x + (area.width - PILL.width) / 2),
    y,
  });
}

function dodgeBarForPoint(x: number, y: number): void {
  if (!bar || bar.isDestroyed() || barMode !== 'working' || !bar.isVisible()) {
    return;
  }
  const b = bar.getBounds();
  const hits =
    x >= b.x - PILL_DODGE_PAD &&
    x <= b.x + b.width + PILL_DODGE_PAD &&
    y >= b.y - PILL_DODGE_PAD &&
    y <= b.y + b.height + PILL_DODGE_PAD;
  if (!hits) return;
  bar.setIgnoreMouseEvents(true);
  clearTimeout(clickThroughTimer);
  clickThroughTimer = setTimeout(() => {
    if (bar && !bar.isDestroyed()) bar.setIgnoreMouseEvents(false);
  }, PILL_CLICK_THROUGH_MS);
  pillDock = pillDock === 'bottom' ? 'top' : 'bottom';
  placeWorkingPill(pillHeight);
}

// OpenSky is driven by voice, so the bar never takes focus: keys go on reaching the user's app.
function showBar(label = '', voice = false): void {
  if (!bar) return;
  deliver(bar, { type: 'summon', label, voice });
  bar.showInactive();
  bar.moveTop();
}

function layoutBar(mode: BarMode, height: number): void {
  if (!bar) return;
  const wasWorking = barMode === 'working';
  barMode = mode;
  clearTimeout(hideTimer);
  clearTimeout(clickThroughTimer);
  if (mode === 'idle' || mode === 'done')
    hideTimer = setTimeout(() => bar?.hide(), BAR_LINGER_MS);
  if (mode === 'working') {
    if (!wasWorking) pillDock = 'bottom';
    // A small pill at the bottom (auto-dodges to top if an action targets it).
    // In ghost mode it stays semi-transparent and 100% click-through.
    bar.setIgnoreMouseEvents(ghostPill);
    bar.setOpacity(ghostPill ? Math.min(uiOpacity, 0.45) : uiOpacity);
    placeWorkingPill(height);
    if (!bar.isVisible()) bar.showInactive();
    return;
  }
  pillDock = 'bottom';
  const area = screen.getPrimaryDisplay().workArea;
  bar.setIgnoreMouseEvents(false);
  bar.setOpacity(uiOpacity);
  const h = Math.round(
    Math.min(Math.max(height, BAR_HEIGHT.min), BAR_HEIGHT.max),
  );
  setFloatingBounds(bar, {
    width: BAR_WIDTH,
    height: h,
    x: Math.round(area.x + (area.width - BAR_WIDTH) / 2),
    y: Math.round(area.y + area.height * 0.18),
  });
  if (mode === 'confirm' || mode === 'done') {
    bar.show();
    bar.moveTop();
    bar.focus();
  }
}

function openSettings(): void {
  if (settings) {
    settings.show();
    settings.focus();
    return;
  }
  settings = create(
    {
      width: 880,
      height: 680,
      minWidth: 760,
      minHeight: 560,
      title: t(currentLocale(), 'settings.windowTitle'),
      autoHideMenuBar: true,
      backgroundColor: nativeTheme.shouldUseDarkColors ? '#161922' : '#fbf8f1',
    },
    'settings',
  );
  settings.once('ready-to-show', () => settings?.show());
  settings.on('closed', () => {
    settings = null;
    if (!quitting) engine.send('voice.hush'); // a voice being tried out stops with the window
  });
}

function openHistory(): void {
  if (historyWin && !historyWin.isDestroyed()) {
    historyWin.show();
    historyWin.focus();
    return;
  }
  historyWin = create(
    {
      width: 820,
      height: 680,
      minWidth: 640,
      minHeight: 480,
      title: t(currentLocale(), 'history.windowTitle'),
      autoHideMenuBar: true,
      backgroundColor: nativeTheme.shouldUseDarkColors ? '#161922' : '#fbf8f1',
    },
    'history',
  );
  historyWin.once('ready-to-show', () => historyWin?.show());
  historyWin.on('closed', () => {
    historyWin = null;
  });
}

function applyGhostPill(on: boolean): void {
  ghostPill = Boolean(on);
  refreshTrayMenu();
  if (!bar || bar.isDestroyed()) return;
  if (barMode === 'working') {
    bar.setIgnoreMouseEvents(ghostPill);
    bar.setOpacity(ghostPill ? Math.min(uiOpacity, 0.45) : uiOpacity);
  } else {
    bar.setIgnoreMouseEvents(false);
    bar.setOpacity(uiOpacity);
  }
}

function popupBeaconMenu(): void {
  const loc = currentLocale();
  const menu = Menu.buildFromTemplate([
    { label: t(loc, 'tray.open'), click: () => showBar() },
    { label: t(loc, 'tray.history'), click: openHistory },
    { label: t(loc, 'tray.settings'), click: openSettings },
    {
      label: t(loc, 'tray.ghostPill'),
      type: 'checkbox',
      checked: ghostPill,
      click: (item) => applyGhostPill(item.checked),
    },
    { type: 'separator' },
    { label: t(loc, 'tray.quit'), click: () => app.quit() },
  ]);
  menu.popup({ window: beacon ?? undefined });
}

function refreshTrayMenu(): void {
  if (!tray) return;
  const loc = currentLocale();
  tray.setToolTip(t(loc, 'app.name'));
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: t(loc, 'tray.open'), click: () => showBar() },
      { label: t(loc, 'tray.history'), click: openHistory },
      { label: t(loc, 'tray.settings'), click: openSettings },
      {
        label: t(loc, 'tray.ghostPill'),
        type: 'checkbox',
        checked: ghostPill,
        click: (item) => applyGhostPill(item.checked),
      },
      {
        label: t(loc, 'tray.autostart'),
        type: 'checkbox',
        checked: startsWithWindows(),
        enabled: installed, // a copy that is not installed has nothing to start
        click: (item) => setStartWithWindows(item.checked),
      },
      { type: 'separator' },
      { label: t(loc, 'tray.quit'), click: () => app.quit() },
    ]),
  );
}

function applyLocale(next: string): void {
  uiLanguage = next || 'auto';
  const loc = currentLocale();
  refreshTrayMenu();
  if (settings && !settings.isDestroyed())
    settings.setTitle(t(loc, 'settings.windowTitle'));
  if (historyWin && !historyWin.isDestroyed())
    historyWin.setTitle(t(loc, 'history.windowTitle'));
  if (beacon && !beacon.isDestroyed())
    beacon.setTitle(t(loc, 'beacon.windowTitle'));
  const evt = { type: 'locale.changed', ui_language: uiLanguage };
  deliver(bar, evt);
  deliver(beacon, evt);
  deliver(settings, evt);
  deliver(historyWin, evt);
}

function applyTheme(next: string): void {
  uiTheme = next === 'dark' || next === 'light' ? next : 'auto';
  nativeTheme.themeSource =
    uiTheme === 'dark' ? 'dark' : uiTheme === 'light' ? 'light' : 'system';
  const evt = { type: 'theme.changed', ui_theme: uiTheme };
  deliver(bar, evt);
  deliver(beacon, evt);
  deliver(settings, evt);
  deliver(historyWin, evt);
}

function applyOpacity(next: unknown): void {
  const num = Number(next);
  if (!Number.isFinite(num)) return;
  uiOpacity = Math.min(1, Math.max(0.4, num));
  if (bar && !bar.isDestroyed()) bar.setOpacity(uiOpacity);
  if (beacon && !beacon.isDestroyed())
    beacon.setOpacity(Math.max(0.5, uiOpacity));
}

function createTray(): void {
  const image = nativeImage
    .createFromPath(asset('tray.png'))
    .resize({ width: 16, height: 16 });
  tray = new Tray(image);
  refreshTrayMenu();
  tray.on('click', () => showBar());
}

// -- engine events --------------------------------------------------------------

function convertGeometryToDip(
  obj: Record<string, unknown>,
): Record<string, unknown> {
  const out = { ...obj };
  let scale = screen.getPrimaryDisplay().scaleFactor;
  if (typeof out.x === 'number' && typeof out.y === 'number') {
    const pt = screen.screenToDipPoint({
      x: Math.round(out.x),
      y: Math.round(out.y),
    });
    out.x = pt.x;
    out.y = pt.y;
    scale = screen.getDisplayNearestPoint(pt).scaleFactor || scale;
  } else {
    if (typeof out.x === 'number') out.x = out.x / scale;
    if (typeof out.y === 'number') out.y = out.y / scale;
  }
  if (typeof out.x2 === 'number' && typeof out.y2 === 'number') {
    const pt2 = screen.screenToDipPoint({
      x: Math.round(out.x2),
      y: Math.round(out.y2),
    });
    out.x2 = pt2.x;
    out.y2 = pt2.y;
  } else {
    if (typeof out.x2 === 'number') out.x2 = out.x2 / scale;
    if (typeof out.y2 === 'number') out.y2 = out.y2 / scale;
  }
  if (typeof out.w === 'number') out.w = out.w / scale;
  if (typeof out.h === 'number') out.h = out.h / scale;
  return out;
}

/** The macOS engine already reports screen points; map physical pixels across mixed-DPI displays on other platforms. */
function toDip(event: EngineEvent): EngineEvent {
  if (process.platform === 'darwin') return event;
  const args = convertGeometryToDip(
    (event.args as Record<string, unknown>) ?? {},
  );
  if (args.geom && typeof args.geom === 'object') {
    args.geom = convertGeometryToDip(args.geom as Record<string, unknown>);
  }
  return { ...event, args };
}

function overlayBounds(): Electron.Rectangle {
  return overlay && !overlay.isDestroyed()
    ? overlay.getBounds()
    : allDisplaysBounds();
}

/** Where the user's pointer is in the spanning overlay's window coordinates. */
function pointerOnOverlay(): Electron.Point {
  return pointerToOverlay(screen.getCursorScreenPoint(), overlayBounds());
}

function route(event: EngineEvent): void {
  switch (event.type) {
    case 'overlay': {
      const dip = toDip(event);
      const args = (dip.args ?? {}) as Record<string, unknown>;
      if (dip.op === 'move' || dip.op === 'pulse' || dip.op === 'point') {
        if (typeof args.x === 'number' && typeof args.y === 'number') {
          dodgeBarForPoint(args.x, args.y);
        }
      }
      // Bar avoidance uses screen DIPs; only the renderer sees window-local coordinates.
      deliver(overlay, {
        ...dip,
        args: geometryToOverlay(args, overlayBounds()),
      });
      return;
    }
    case 'summon':
      showBar(String(event.label ?? ''), Boolean(event.voice));
      return;
    case 'working':
      deliver(overlay, event.on ? { ...event, at: pointerOnOverlay() } : event); // its cursor sets off from the user's
      deliver(bar, event);
      deliver(beacon, event);
      deliver(historyWin, event);
      return;
    case 'history.updated':
      deliver(historyWin, event);
      return;
    case 'level':
    case 'recording':
      deliver(bar, event);
      deliver(beacon, event);
      return;
    case 'ready':
      if (typeof event.ui_language === 'string') applyLocale(event.ui_language);
      if (typeof event.ui_theme === 'string') applyTheme(event.ui_theme);
      if (event.ui_opacity !== undefined) applyOpacity(event.ui_opacity);
      if (!event.ready) openSettings();
      return;
    case 'locale.changed':
      applyLocale(String(event.ui_language ?? 'auto'));
      return;
    case 'theme.changed':
      applyTheme(String(event.ui_theme ?? 'auto'));
      return;
    case 'appearance.changed':
      applyOpacity(event.ui_opacity);
      deliver(bar, event);
      deliver(settings, event);
      return;
    case 'ghost.changed':
      applyGhostPill(Boolean(event.ghost_pill));
      return;
    case 'permission.changed':
      deliver(bar, event);
      deliver(settings, event);
      return;
    case 'asr.readiness':
      deliver(beacon, event);
      return;
    case 'tts.progress':
      deliver(settings, event);
      return;
    case 'asr.progress':
      deliver(beacon, event);
      deliver(settings, event);
      deliver(bar, event);
      return;
    case 'wake.changed':
    case 'voiceprint.enrolled':
      deliver(settings, event);
      deliver(bar, event);
      return;
    case 'quit': // the user said "Quit OpenSky"
      app.quit();
      return;
    default:
      deliver(bar, event);
      deliver(settings, event);
      deliver(historyWin, event);
  }
}

// -- IPC from the windows -------------------------------------------------------

function payload(value: unknown): Payload {
  if (value === undefined) return {};
  if (typeof value !== 'object' || value === null || Array.isArray(value))
    throw new Error('payload must be an object');
  const entries = Object.entries(value);
  if (entries.length > 50) throw new Error('payload has too many fields');
  for (const [, v] of entries) {
    const ok =
      v === null ||
      typeof v === 'boolean' ||
      (typeof v === 'number' && Number.isFinite(v)) ||
      (typeof v === 'string' && v.length <= MAX_TEXT);
    if (!ok)
      throw new Error(
        'payload values must be short strings, numbers or booleans',
      );
  }
  return value as Payload;
}

function fromApp(event: IpcMainEvent | IpcMainInvokeEvent): boolean {
  return trusted(event.senderFrame?.url);
}

function listen(): void {
  ipcMain.handle(CHANNELS.request, (event, type: unknown, body: unknown) => {
    if (!fromApp(event) || !includes(ENGINE_REQUESTS, type))
      throw new Error('not allowed');
    return engine.request(type, payload(body));
  });
  ipcMain.on(CHANNELS.command, (event, type: unknown, body: unknown) => {
    if (!fromApp(event) || !includes(ENGINE_COMMANDS, type)) return;
    if (
      type === 'task.confirm' &&
      (event.sender !== bar?.webContents ||
        event.senderFrame !== event.sender.mainFrame)
    )
      return;
    try {
      engine.send(type, payload(body));
    } catch (error) {
      console.error(error);
    }
  });
  ipcMain.on(CHANNELS.layout, (event, mode: unknown, height: unknown) => {
    if (!fromApp(event) || event.sender !== bar?.webContents) return;
    if (
      includes(BAR_MODES, mode) &&
      typeof height === 'number' &&
      Number.isFinite(height)
    )
      layoutBar(mode, height);
  });
  ipcMain.on(CHANNELS.ui, (event, action: unknown, body?: unknown) => {
    if (!fromApp(event) || !includes(UI_ACTIONS, action)) return;
    if (
      event.sender === beacon?.webContents &&
      beacon &&
      !beacon.isDestroyed()
    ) {
      if (action === 'beacon:hit-enter') {
        beacon.setIgnoreMouseEvents(false);
        return;
      }
      if (action === 'beacon:hit-leave') {
        beacon.setIgnoreMouseEvents(true, { forward: true });
        return;
      }
      if (action === 'beacon:drag-start') {
        const b = beacon.getBounds();
        beaconDragStart = { x: b.x, y: b.y };
        return;
      }
      if (action === 'beacon:drag-move' && beaconDragStart) {
        const data = body as Record<string, unknown> | undefined;
        const dx =
          typeof data?.dx === 'number' && Number.isFinite(data.dx)
            ? data.dx
            : 0;
        const dy =
          typeof data?.dy === 'number' && Number.isFinite(data.dy)
            ? data.dy
            : 0;
        const b = beacon.getBounds();
        const pos = clampBeaconPos(
          beaconDragStart.x + dx,
          beaconDragStart.y + dy,
          b.width,
          b.height,
        );
        beacon.setPosition(pos.x, pos.y);
        beaconAnchor = { centerX: pos.x + b.width / 2, topY: pos.y };
        return;
      }
      if (action === 'beacon:drag-end') {
        beaconDragStart = null;
        return;
      }
      if (action === 'beacon:hint-show' || action === 'beacon:hint-hide') {
        beaconHint = action === 'beacon:hint-show';
        placeBeacon();
        return;
      }
    }
    if (action === 'bar:show') showBar();
    if (action === 'bar:hide') bar?.hide();
    if (action === 'settings:open') openSettings();
    if (action === 'history:open') openHistory();
    if (action === 'history:close') historyWin?.close();
    if (action === 'beacon:menu' && event.sender === beacon?.webContents)
      popupBeaconMenu();
    if (action === 'beacon:settings' && event.sender === beacon?.webContents) {
      openSettings();
      const target = settings;
      if (target?.webContents.isLoading()) {
        target.webContents.once('did-finish-load', () =>
          deliver(target, { type: 'settings.general' }),
        );
      } else deliver(target, { type: 'settings.general' });
    }
    if (action === 'settings:close') settings?.close();
  });
}

// -- lifecycle -------------------------------------------------------------------

app.on('second-instance', () => showBar());
app.on('window-all-closed', () => undefined); // lives in the tray
app.on('before-quit', () => {
  quitting = true;
  engine.stop();
});

void app.whenReady().then(() => {
  const allowed = new Set(['clipboard-sanitized-write']); // the Copy button in settings
  session.defaultSession.setPermissionRequestHandler(
    (_wc, permission, callback) => callback(allowed.has(permission)),
  );
  session.defaultSession.setPermissionCheckHandler((_wc, permission) =>
    allowed.has(permission),
  );
  listen();
  createOverlay();
  createBar();
  createBeacon();
  screen.on('display-metrics-changed', placeBeacon);
  startWithWindowsOnFirstRun();
  createTray();
  engine.on('event', route);
  engine.start();
});
