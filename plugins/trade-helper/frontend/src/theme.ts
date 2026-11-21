import { useEffect, useState } from "react";
import { api, displayFailure } from "./api";
import type { ApiFailure } from "./api";
import { preferencesSchema } from "./settings-models";
import type { Theme } from "./settings-models";
import type { z } from "zod";

type Preferences = z.infer<typeof preferencesSchema>;
export function useTheme() {
  const [theme, setTheme] = useState<Theme>(() =>
    document.documentElement.dataset["theme"] === "dark" ? "dark" : "light",
  );
  const [preferences, setPreferences] = useState<Preferences | null>(null);
  const [error, setError] = useState<ApiFailure | null>(null);
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    document.documentElement.dataset["theme"] = theme;
  }, [theme]);
  useEffect(() => {
    const controller = new AbortController();
    void api("/api/preferences", preferencesSchema, { signal: controller.signal }).then(
      (value) => {
        if (!controller.signal.aborted) {
          setPreferences(value);
          setTheme(value.theme);
          setError(null);
        }
      },
      (failure: unknown) => {
        if (!controller.signal.aborted) setError(displayFailure(failure));
      },
    );
    return () => controller.abort();
  }, [revision]);
  async function choose(next: Theme) {
    if (busy || !preferences) return;
    setBusy(true);
    setError(null);
    try {
      const value = await api("/api/preferences", preferencesSchema, {
        method: "PATCH",
        json: { theme: next, expected_revision: preferences.revision },
      });
      setPreferences(value);
      setTheme(value.theme);
    } catch (failure) {
      setError(displayFailure(failure));
    } finally {
      setBusy(false);
    }
  }
  return {
    theme,
    busy,
    ready: preferences !== null,
    error,
    choose,
    reload: () => setRevision((current) => current + 1),
  };
}
export type ThemeControls = ReturnType<typeof useTheme>;
