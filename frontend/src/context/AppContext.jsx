import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../services/api";

const AppContext = createContext(null);

/** Shared integration status + knowledge-base sync state (polled while a sync runs). */
export function AppProvider({ children, pollMs = 1500 }) {
  const [integrations, setIntegrations] = useState(null);
  const [integrationsError, setIntegrationsError] = useState(null);
  const [knowledge, setKnowledge] = useState(null);
  const [syncError, setSyncError] = useState(null);
  const [version, setVersion] = useState(0); // bumps whenever data changed (sync finished / disconnect)
  const timer = useRef(null);
  const wasRunning = useRef(false);

  const refreshIntegrations = useCallback(async (verify = false) => {
    try {
      setIntegrations(await api.authStatus(verify));
      setIntegrationsError(null);
    } catch (e) {
      setIntegrationsError(e);
    }
  }, []);

  const refreshKnowledge = useCallback(async () => {
    try {
      const k = await api.knowledgeStatus();
      setKnowledge(k);
      if (wasRunning.current && !k.sync.running) {
        wasRunning.current = false;
        setVersion((v) => v + 1);
        refreshIntegrations();
      }
      if (k.sync.running) wasRunning.current = true;
      return k;
    } catch (e) {
      setSyncError(e);
      return null;
    }
  }, [refreshIntegrations]);

  useEffect(() => {
    refreshIntegrations();
    refreshKnowledge();
  }, [refreshIntegrations, refreshKnowledge]);

  const running = Boolean(knowledge?.sync?.running);
  useEffect(() => {
    if (!running) return undefined;
    timer.current = setInterval(refreshKnowledge, pollMs);
    return () => clearInterval(timer.current);
  }, [running, refreshKnowledge, pollMs]);

  const startSync = useCallback(
    async (body = {}) => {
      setSyncError(null);
      try {
        await api.sync(body);
        wasRunning.current = true;
        await refreshKnowledge();
      } catch (e) {
        setSyncError(e);
      }
    },
    [refreshKnowledge],
  );

  const dataChanged = useCallback(() => setVersion((v) => v + 1), []);

  const value = useMemo(
    () => ({
      integrations, integrationsError, refreshIntegrations,
      knowledge, refreshKnowledge, startSync, syncError, syncing: running,
      version, dataChanged,
    }),
    [integrations, integrationsError, refreshIntegrations, knowledge, refreshKnowledge, startSync, syncError, running, version, dataChanged],
  );
  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp() {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error("useApp must be used inside <AppProvider>");
  return ctx;
}
