"use client";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, getToken, startDemo } from "./api";
import type { Me } from "./types";

/** Ensures there is a valid session (creates an anonymous demo user when needed) and exposes /api/me. */
export function useSession(autoCreate = true) {
  const [me, setMe] = useState<Me | null>(null);
  const [token, setTok] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      let t = getToken();
      if (!t && autoCreate) t = await startDemo();
      if (!t) return;
      try {
        setMe(await api<Me>("/api/me", { token: t }));
      } catch (e) {
        if (e instanceof ApiError && e.status === 401 && autoCreate) {
          t = await startDemo(); // expired/unknown token => fresh demo session
          setMe(await api<Me>("/api/me", { token: t }));
        } else throw e;
      }
      setTok(t);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Cannot reach the API");
    }
  }, [autoCreate]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  return { me, token, error, refresh };
}

export const fmtDate = (ts?: number | null) =>
  ts ? new Date(ts * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "—";
