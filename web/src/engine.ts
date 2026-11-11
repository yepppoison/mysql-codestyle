// Main-thread client of the Pyodide worker: requests with timeout, stop = terminate + restart.
import type { FixResult, Manifest, Meta, Violation, WorkerRequest, WorkerResponse } from "./types";

export type EngineState = "loading" | "ready" | "busy" | "error";

type DistributiveOmit<T, K extends PropertyKey> = T extends unknown ? Omit<T, K> : never;
/** A lint / fix request without the id (assigned by the engine). */
type WorkerCall = DistributiveOmit<Extract<WorkerRequest, { id: number }>, "id">;

interface Pending {
  resolve: (v: unknown) => void;
  reject: (e: Error) => void;
  timer: number;
}

export class EngineError extends Error {
  constructor(message: string, public reason: "timeout" | "stopped" | "failed") {
    super(message);
  }
}

/** Loading Pyodide and the wheels takes 2-5 s; a worker that is not ready by then is broken. */
const START_TIMEOUT_MS = 120_000;

export class Engine {
  private worker!: Worker;
  private startTimer = 0;
  private nextId = 1;
  private pending = new Map<number, Pending>();
  private readyPromise!: Promise<void>;
  manifest: Manifest | null = null;
  meta: Meta | null = null;
  state: EngineState = "loading";

  constructor(
    private base: string,
    private onState: (state: EngineState, text: string) => void,
  ) {
    this.readyPromise = new Promise(() => {});
    queueMicrotask(() => this.start()); // let the caller finish its own initialisation first
  }

  private start() {
    this.state = "loading";
    this.onState("loading", "Загрузка движка…");
    this.worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
    window.clearTimeout(this.startTimer);
    this.readyPromise = new Promise<void>((resolve, reject) => {
      const worker = this.worker;
      this.startTimer = window.setTimeout(() => {
        if (this.state !== "loading" || this.worker !== worker) return;
        worker.terminate();
        this.state = "error";
        this.onState("error", "Движок не загрузился за 2 минуты — обновите страницу");
        reject(new EngineError("start timeout", "timeout"));
      }, START_TIMEOUT_MS);
      this.worker.onmessage = (e: MessageEvent<WorkerResponse>) => {
        const msg = e.data;
        if (msg.type === "progress") {
          this.onState("loading", msg.text + "…");
        } else if (msg.type === "ready") {
          this.manifest = msg.manifest;
          this.meta = msg.meta;
          window.clearTimeout(this.startTimer);
          this.state = "ready";
          this.onState("ready", `Движок готов (${(msg.ms / 1000).toFixed(1)} с)`);
          resolve();
        } else if (msg.type === "error" && msg.id === undefined) {
          window.clearTimeout(this.startTimer);
          this.state = "error";
          this.onState("error", "Ошибка загрузки движка: " + msg.message);
          reject(new EngineError(msg.message, "failed"));
        } else if ("id" in msg && msg.id !== undefined) {
          const p = this.pending.get(msg.id);
          if (!p) return;
          this.pending.delete(msg.id);
          clearTimeout(p.timer);
          if (msg.type === "error") p.reject(new EngineError(msg.message, "failed"));
          else p.resolve(msg);
        }
      };
      this.worker.onerror = () => {
        window.clearTimeout(this.startTimer);
        this.worker.terminate();
        const message = "Движок завершился с ошибкой. Обновите страницу.";
        const error = new EngineError(message, "failed");
        this.state = "error";
        this.onState("error", message);
        this.rejectPending(error);
        reject(error);
      };
    });
    this.readyPromise.catch(() => {});
    const init: WorkerRequest = { type: "init", base: this.base };
    this.worker.postMessage(init);
  }

  ready(): Promise<void> {
    return this.readyPromise;
  }

  /** Terminate the worker (interrupts Python) and start a fresh one. */
  restart(reason: "timeout" | "stopped") {
    this.worker.terminate();
    this.rejectPending(new EngineError(reason === "timeout" ? "Превышено время проверки" : "Проверка остановлена", reason));
    this.start();
  }

  private rejectPending(error: EngineError) {
    for (const [, p] of this.pending) {
      clearTimeout(p.timer);
      p.reject(error);
    }
    this.pending.clear();
  }

  private request<T>(msg: WorkerCall, timeoutMs: number): Promise<T> {
    const id = this.nextId++;
    return new Promise<T>((resolve, reject) => {
      const timer = window.setTimeout(() => this.restart("timeout"), timeoutMs);
      this.pending.set(id, { resolve: resolve as (v: unknown) => void, reject, timer });
      const request: WorkerRequest = { ...msg, id };
      this.worker.postMessage(request);
    });
  }

  async lint(text: string, fragment: boolean, timeoutMs: number) {
    await this.ready();
    return this.request<{ violations: Violation[]; ms: number }>({ type: "lint", text, fragment }, timeoutMs);
  }

  async fix(text: string, fragment: boolean, timeoutMs: number, rename = false) {
    await this.ready();
    return this.request<{ result: FixResult; ms: number }>({ type: "fix", text, fragment, rename }, timeoutMs);
  }
}
