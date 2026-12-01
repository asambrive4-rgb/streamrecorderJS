import { useCallback, useEffect, useRef, useState } from "react";

export type SseStatus = "connecting" | "online" | "offline";

export interface UseSSEOptions {
  url: string;
  events: string[];
  onEvent: (eventType: string, data: any) => void;
  enabled?: boolean;
}

export function useSSE({ url, events, onEvent, enabled = true }: UseSSEOptions) {
  const [status, setStatus] = useState<SseStatus>("connecting");
  const esRef = useRef<EventSource | null>(null);
  const retryTimerRef = useRef<number | null>(null);
  const attemptRef = useRef(0);
  const stoppedRef = useRef(false);
  const onEventRef = useRef(onEvent);
  const eventsRef = useRef(events);

  useEffect(() => {
    onEventRef.current = onEvent;
  }, [onEvent]);

  useEffect(() => {
    eventsRef.current = events;
  }, [events]);

  const clearTimer = useCallback(() => {
    if (retryTimerRef.current !== null) {
      window.clearTimeout(retryTimerRef.current);
      retryTimerRef.current = null;
    }
  }, []);

  const closeSource = useCallback(() => {
    if (esRef.current) {
      esRef.current.close();
      esRef.current = null;
    }
  }, []);

  const stop = useCallback(() => {
    stoppedRef.current = true;
    clearTimer();
    closeSource();
    setStatus("offline");
  }, [clearTimer, closeSource]);

  const connectRef = useRef<() => void>(() => {});

  const scheduleReconnect = useCallback(() => {
    if (stoppedRef.current || document.hidden) return;
    clearTimer();
    const attempt = Math.min(attemptRef.current, 10);
    const delay = Math.min(15000, 1000 * 2 ** attempt);
    attemptRef.current += 1;
    retryTimerRef.current = window.setTimeout(() => {
      retryTimerRef.current = null;
      connectRef.current();
    }, delay);
  }, [clearTimer]);

  const connect = useCallback(() => {
    if (stoppedRef.current || !enabled) return;
    clearTimer();
    closeSource();

    const es = new EventSource(url);
    esRef.current = es;
    setStatus("connecting");

    es.onopen = () => {
      attemptRef.current = 0;
      setStatus("online");
    };

    es.onerror = () => {
      setStatus("offline");
      closeSource();
      scheduleReconnect();
    };

    for (const evName of eventsRef.current) {
      es.addEventListener(evName, (evt: MessageEvent) => {
        attemptRef.current = 0;
        setStatus("online");
        try {
          const parsed = evt.data ? JSON.parse(evt.data) : {};
          onEventRef.current(evName, parsed);
        } catch {
          onEventRef.current(evName, {});
        }
      });
    }
  }, [url, enabled, clearTimer, closeSource, scheduleReconnect]);

  useEffect(() => {
    connectRef.current = connect;
  }, [connect]);

  useEffect(() => {
    if (!enabled) return;
    stoppedRef.current = false;
    connect();

    const onVisibility = () => {
      if (document.hidden) {
        clearTimer();
        return;
      }
      if (!stoppedRef.current && (!esRef.current || esRef.current.readyState === EventSource.CLOSED)) {
        attemptRef.current = 0;
        connect();
      }
    };

    const onPageHide = () => {
      clearTimer();
      closeSource();
    };

    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("pagehide", onPageHide);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("pagehide", onPageHide);
      clearTimer();
      closeSource();
    };
  }, [enabled, connect, clearTimer, closeSource]);

  return { status, stop, reconnect: connect };
}
