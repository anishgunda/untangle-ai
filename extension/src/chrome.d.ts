type ChromeTab = { id?: number; windowId: number; index: number; incognito?: boolean; status?: string; splitViewId?: number; url?: string };
type ExternalSender = { origin?: string; url?: string; tab?: ChromeTab; frameId?: number };
declare const chrome: {
  runtime: { id: string; getURL(path: string): string; onMessageExternal: {
    addListener(listener: (message: unknown, sender: ExternalSender, respond: (value: unknown) => void) => boolean): void;
  } };
  tabs: {
    create(options: { url: string; active?: boolean; openerTabId?: number; windowId?: number; index?: number; splitWithTabId?: number }): Promise<ChromeTab>;
    createSplit?: (ids: [number, number]) => Promise<number>;
    unsplit?: (splitViewId: number) => Promise<void>;
    query(options: { windowId: number; url: string }): Promise<ChromeTab[]>;
    get(id: number): Promise<ChromeTab>;
    remove(id: number): Promise<void>;
    move(id: number, options: {index: number}): Promise<ChromeTab>;
    update(id: number, options: { active?: boolean; url?: string }): Promise<ChromeTab>;
    onRemoved: { addListener(handler: (id: number) => void): void };
  };
  windows: { create(options: { url: string; type: "popup"; width: number; height: number }): Promise<unknown> };
  permissions: { contains(options: { origins: string[] }): Promise<boolean>; request(options: { origins: string[] }): Promise<boolean> };
  scripting: { executeScript<Args extends unknown[], Result>(options: {
    target: { tabId: number }; func: (...args: Args) => Result; args: Args;
  }): Promise<{ result?: Awaited<Result> }[]> };
  storage: { local: { get(key: string): Promise<Record<string, unknown>>; set(data: Record<string, unknown>): Promise<void> }; session: {
    get(key?: string): Promise<Record<string, unknown>>; set(data: Record<string, unknown>): Promise<void>;
    remove(key: string): Promise<void>;
  } };
  alarms: { create(name: string, info: { when: number }): void; clear(name: string): Promise<boolean>;
    onAlarm: { addListener(handler: (alarm: {name: string}) => void): void } };
};
