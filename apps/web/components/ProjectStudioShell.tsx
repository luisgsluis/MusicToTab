"use client";

import type { ReactNode } from "react";
import type { StudioView } from "../lib/studio-view";

export function ProjectStudioShell({
  view,
  children,
}: {
  view: StudioView;
  children: ReactNode;
}) {
  return (
    <div className="studio-shell" data-studio-view={view}>
      {children}
    </div>
  );
}
