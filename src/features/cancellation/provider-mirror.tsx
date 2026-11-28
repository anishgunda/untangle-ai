"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { taskMessage, type LiveTask } from "./local-browser";

type Frame = { time: number; width: number; height: number };
type TabState = { authorized: boolean; loading: boolean; revision?: string };

export function ProviderMirror({ task, extension }: { task: LiveTask; extension: string }) {
  const video = useRef<HTMLVideoElement>(null);
  const snapshot = useRef<HTMLCanvasElement>(null);
  const capture = useRef<MediaStream | null>(null);
  const request = useRef<AbortController | null>(null);
  const [watching, setWatching] = useState(false);
  const [still, setStill] = useState<Frame | null>(null);
  const [frame, setFrame] = useState<Frame | null>(null);
  const [loading, setLoading] = useState(false);
  const [stale, setStale] = useState(false);
  const [error, setError] = useState("");
  const allowed = task.status === "running" || task.status === "verifying";

  const release = useCallback(() => {
    request.current?.abort();
    capture.current?.getTracks().forEach(track => track.stop());
    capture.current = null;
    if (video.current) video.current.srcObject = null;
  }, []);
  const stop = useCallback(() => {
    release();
    setWatching(false);
  }, [release]);
  useEffect(() => release, [release]);
  useEffect(() => {
    if (allowed) return;
    stop();
    setStill(null);
    setFrame(null);
  }, [allowed, stop]);

  useEffect(() => {
    if (!watching || !video.current) return;
    const element = video.current;
    let last = Date.now();
    let lastDisplayed = 0;
    let minimumFrameTime = last;
    let revision: string | undefined;
    let wasLoading = false;
    let cancelled = false;
    let callback: number;
    function received() {
      if (cancelled) return;
      const time = Date.now();
      if (time >= minimumFrameTime) setStale(false);
      last = time;
      if (time - lastDisplayed >= 500) {
        setFrame({ time, width: element.videoWidth, height: element.videoHeight });
        lastDisplayed = time;
      }
      callback = element.requestVideoFrameCallback(received);
    }
    callback = element.requestVideoFrameCallback(received);
    let timer: number | undefined;
    async function checkTab() {
      try {
        const state = await taskMessage<TabState>(extension, task, "tabState");
        if (cancelled) return;
        if (!state.authorized) { stop(); return; }
        if (state.loading && !wasLoading) minimumFrameTime = Date.now();
        if (!state.loading && (wasLoading || (revision && state.revision !== revision))) {
          minimumFrameTime = Date.now();
        }
        wasLoading = state.loading;
        revision = state.revision;
        setLoading(state.loading);
        setStale(last < minimumFrameTime || Date.now() - last > 3000);
        timer = window.setTimeout(() => void checkTab(), 750);
      } catch { if (!cancelled) stop(); }
    }
    void checkTab();
    return () => {
      cancelled = true;
      element.cancelVideoFrameCallback(callback);
      window.clearTimeout(timer);
    };
  }, [extension, task.id, task.capability, watching, stop]); // eslint-disable-line react-hooks/exhaustive-deps

  async function watch() {
    release();
    const attempt = new AbortController();
    request.current = attempt;
    try {
      const { stream } = await taskMessage<{ stream: string }>(extension, task, "mirror");
      if (attempt.signal.aborted) return;
      const media = await navigator.mediaDevices.getUserMedia({ audio: false, video: {
        mandatory: { chromeMediaSource: "tab", chromeMediaSourceId: stream },
      } as MediaTrackConstraints });
      if (attempt.signal.aborted || !video.current) {
        media.getTracks().forEach(track => track.stop());
        return;
      }
      capture.current = media;
      video.current.srcObject = media;
      media.getVideoTracks()[0].onended = stop;
      setFrame(null);
      setStill(null);
      setStale(true);
      setError("");
      setWatching(true);
      await video.current.play();
    } catch (cause) {
      if (attempt.signal.aborted) return;
      stop();
      setError(cause instanceof Error ? cause.message : "Open the provider tab to continue.");
    }
  }
  function freeze() {
    const canvas = snapshot.current;
    if (!canvas || !video.current || !frame) return;
    canvas.width = frame.width;
    canvas.height = frame.height;
    canvas.getContext("2d")?.drawImage(video.current, 0, 0);
    setStill(frame);
    stop();
  }

  const details = still ?? (watching ? frame : null);
  return <section className="panel in-app-browser" aria-label="Provider tab">
    <header className="in-app-browser-heading"><h2>Provider tab</h2>
      <span>{still ? "Snapshot" : watching ? stale ? "Last received frame" : "Live · view only" : new URL(task.providerUrl).host}</span>
    </header>
    <video ref={video} muted playsInline hidden={!watching || !allowed} style={{width:"100%", opacity:stale || loading ? 0.35 : 1}} />
    <canvas ref={snapshot} hidden={!still} style={{width:"100%"}} aria-label="Provider tab snapshot" />
    {details && <p className="muted">{details.width} × {details.height} · {new Date(details.time).toLocaleTimeString()}{loading && watching && " · Loading"}</p>}
    <div className="agent-actions">
      <Button onClick={() => void taskMessage(extension, task, "focus").catch(e => setError(e.message))}>Open provider tab</Button>
      {watching ? <><Button onClick={freeze} disabled={!frame || stale || loading}>Keep snapshot</Button><Button onClick={stop}>Stop sharing</Button></> :
        allowed && <Button onClick={() => void watch()}>Watch provider tab</Button>}
    </div>
    {!watching && <p className="muted">Use the provider tab for sign-in and final confirmation. To watch here, open the Untangle extension on that tab and select Share this tab.</p>}
    {error && <p role="status">{error}</p>}
  </section>;
}
