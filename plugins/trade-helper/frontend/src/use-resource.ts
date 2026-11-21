import { useEffect, useState } from "react";
import type { z } from "zod";
import { api, displayFailure } from "./api";
import type { ApiFailure } from "./api";

export type Resource<T> =
  | { readonly kind: "loading" }
  | { readonly kind: "ready"; readonly value: T }
  | { readonly kind: "error"; readonly error: ApiFailure };

export function useResource<T>(
  path: string | null,
  schema: z.ZodType<T>,
  revision: number,
): Resource<T> {
  const [state, setState] = useState<Resource<T>>({ kind: "loading" });
  useEffect(() => {
    const controller = new AbortController();
    setState({ kind: "loading" });
    if (path) {
      void api(path, schema, { signal: controller.signal }).then(
        (value) => {
          if (!controller.signal.aborted) setState({ kind: "ready", value });
        },
        (error: unknown) => {
          if (!controller.signal.aborted) setState({ kind: "error", error: displayFailure(error) });
        },
      );
    }
    return () => controller.abort();
  }, [path, schema, revision]);
  return state;
}
