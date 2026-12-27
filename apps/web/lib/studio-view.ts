"use client";

import { useCallback, useEffect, useState } from "react";

export type StudioView = "prepare" | "audio" | "midi" | "jobs";
export type StudioLayout = "wide" | "split" | "drawer" | "single";

const STUDIO_VIEWS = new Set<StudioView>(["prepare", "audio", "midi", "jobs"]);

function viewFromLocation(): StudioView | null {
  const value = new URL(window.location.href).searchParams.get("view");
  return value && STUDIO_VIEWS.has(value as StudioView) ? (value as StudioView) : null;
}

function writeView(view: StudioView, mode: "push" | "replace") {
  const url = new URL(window.location.href);
  url.searchParams.set("view", view);
  window.history[mode === "push" ? "pushState" : "replaceState"](
    { ...window.history.state, studioView: view },
    "",
    url,
  );
}

export function useStudioView(defaultView: StudioView = "prepare") {
  const [studioView, setStudioView] = useState<StudioView>(defaultView);

  useEffect(() => {
    const initialView = viewFromLocation();
    if (initialView) {
      setStudioView(initialView);
    } else {
      writeView(defaultView, "replace");
    }

    const handlePopState = () => setStudioView(viewFromLocation() ?? defaultView);
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, [defaultView]);

  const selectStudioView = useCallback(
    (nextView: StudioView) => {
      if (studioView === nextView) return;
      writeView(nextView, "push");
      setStudioView(nextView);
    },
    [studioView],
  );

  return { studioView, selectStudioView };
}

function layoutFromViewport(): StudioLayout {
  if (window.innerWidth >= 1200) return "wide";
  if (window.innerWidth >= 900) return "split";
  if (window.innerWidth < 600 || (window.innerWidth < 900 && window.innerHeight <= 500)) {
    return "single";
  }
  return "drawer";
}

export function useStudioLayout() {
  const [studioLayout, setStudioLayout] = useState<StudioLayout>("wide");

  useEffect(() => {
    const updateLayout = () => setStudioLayout(layoutFromViewport());
    updateLayout();
    window.addEventListener("resize", updateLayout);
    return () => window.removeEventListener("resize", updateLayout);
  }, []);

  return studioLayout;
}
