"use client";

import { useEffect, useState } from "react";

export function useNetworkStatus() {
  const [online, setOnline] = useState(true);
  const [reconnected, setReconnected] = useState(false);

  useEffect(() => {
    setOnline(navigator.onLine);
    let reconnectTimer: number | null = null;
    const handleOffline = () => {
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      setReconnected(false);
      setOnline(false);
    };
    const handleOnline = () => {
      setOnline(true);
      setReconnected(true);
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      reconnectTimer = window.setTimeout(() => setReconnected(false), 3200);
    };
    window.addEventListener("offline", handleOffline);
    window.addEventListener("online", handleOnline);
    return () => {
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      window.removeEventListener("offline", handleOffline);
      window.removeEventListener("online", handleOnline);
    };
  }, []);

  return { online, reconnected };
}
