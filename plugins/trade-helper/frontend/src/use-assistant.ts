import { useEffect, useState } from "react";
import { api, displayFailure } from "./api";
import type { ApiFailure } from "./api";
import { assistantSchema } from "./assistant-models";
import type { Assistant } from "./assistant-models";

export function useAssistant() {
  const [value, setValue] = useState<Assistant | null>(null);
  const [error, setError] = useState<ApiFailure | null>(null);
  const [pollError, setPollError] = useState<ApiFailure | null>(null);
  const [busy, setBusy] = useState(false);
  function accept(next: Assistant) {
    setValue((current) => (current && current.revision > next.revision ? current : next));
  }
  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function update() {
      let delay = 500;
      try {
        const next = await api("/api/assistant/events", assistantSchema, {
          signal: controller.signal,
        });
        if (!controller.signal.aborted) {
          setValue((current) => (current && current.revision > next.revision ? current : next));
          setPollError(null);
        }
      } catch (failure) {
        if (!controller.signal.aborted) setPollError(displayFailure(failure));
        delay = 2000;
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(() => void update(), delay);
      }
    }
    void update();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, []);
  async function act(path: string, body: Readonly<Record<string, string>> = {}): Promise<boolean> {
    if (busy) return false;
    setBusy(true);
    setError(null);
    try {
      const next = await api(`/api/assistant/${path}`, assistantSchema, {
        method: "POST",
        json: body,
        timeout: 30000,
      });
      accept(next);
      return next.state !== "error" && next.state !== "incompatible";
    } catch (failure) {
      setError(displayFailure(failure));
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { value, error: error ?? pollError, busy, act };
}
