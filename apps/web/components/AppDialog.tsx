"use client";

import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";

interface ConfirmDialogOptions {
  title: string;
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: "default" | "danger";
}

interface TextDialogOptions extends ConfirmDialogOptions {
  initialValue?: string;
  inputLabel: string;
}

type DialogState =
  | ({ kind: "confirm" } & ConfirmDialogOptions)
  | ({ kind: "text" } & TextDialogOptions);

interface DialogProps {
  state: DialogState;
  onCancel: () => void;
  onConfirm: (value?: string) => void;
}

function AppDialog({ state, onCancel, onConfirm }: DialogProps) {
  const titleId = useId();
  const descriptionId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const [value, setValue] = useState(state.kind === "text" ? state.initialValue ?? "" : "");

  useEffect(() => {
    const target = state.kind === "text" ? inputRef.current : confirmRef.current;
    target?.focus();
    if (state.kind === "text") inputRef.current?.select();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onCancel();
      if (event.key !== "Tab") return;
      const focusable = formRef.current?.querySelectorAll<HTMLElement>(
        'button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])',
      );
      if (!focusable?.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onCancel, state.kind]);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (state.kind === "text") {
      const normalized = value.trim();
      if (!normalized) return;
      onConfirm(normalized);
      return;
    }
    onConfirm();
  }

  return (
    <div
      className="app-dialog-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onCancel();
      }}
    >
      <form
        ref={formRef}
        className={`app-dialog ${state.tone === "danger" ? "is-danger" : ""}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descriptionId}
        onSubmit={submit}
      >
        <header>
          <span>PROJECT CONTROL</span>
          <button type="button" aria-label="Close" onClick={onCancel}>×</button>
        </header>
        <section>
          <i aria-hidden="true">{state.tone === "danger" ? "!" : "♪"}</i>
          <div>
            <h2 id={titleId}>{state.title}</h2>
            <p id={descriptionId}>{state.message}</p>
          </div>
        </section>
        {state.kind === "text" && (
          <label>
            <span>{state.inputLabel}</span>
            <input
              ref={inputRef}
              value={value}
              onChange={(event) => setValue(event.target.value)}
              maxLength={255}
              autoComplete="off"
            />
          </label>
        )}
        <footer>
          <button type="button" className="app-dialog-cancel" onClick={onCancel}>
            {state.cancelLabel ?? "Cancel"}
          </button>
          <button
            ref={confirmRef}
            type="submit"
            className="app-dialog-confirm"
            disabled={state.kind === "text" && !value.trim()}
          >
            {state.confirmLabel ?? "Confirm"}
          </button>
        </footer>
      </form>
    </div>
  );
}

export function useAppDialog() {
  const [state, setState] = useState<DialogState | null>(null);
  const resolver = useRef<((value: boolean | string | null) => void) | null>(null);
  const restoreFocus = useRef<HTMLElement | null>(null);

  const close = useCallback((value: boolean | string | null) => {
    const pending = resolver.current;
    resolver.current = null;
    setState(null);
    pending?.(value);
    window.requestAnimationFrame(() => restoreFocus.current?.focus());
  }, []);

  const askConfirmation = useCallback((options: ConfirmDialogOptions) => {
    return new Promise<boolean>((resolve) => {
      restoreFocus.current = document.activeElement as HTMLElement | null;
      resolver.current?.(false);
      resolver.current = (result) => resolve(result === true);
      setState({ kind: "confirm", ...options });
    });
  }, []);

  const requestText = useCallback((options: TextDialogOptions) => {
    return new Promise<string | null>((resolve) => {
      restoreFocus.current = document.activeElement as HTMLElement | null;
      resolver.current?.(null);
      resolver.current = (result) => resolve(typeof result === "string" ? result : null);
      setState({ kind: "text", ...options });
    });
  }, []);

  useEffect(() => {
    return () => {
      resolver.current?.(null);
      resolver.current = null;
    };
  }, []);

  return {
    askConfirmation,
    requestText,
    dialogOpen: state !== null,
    dialog: state ? (
      <AppDialog
        state={state}
        onCancel={() => close(state.kind === "confirm" ? false : null)}
        onConfirm={(value) => close(state.kind === "confirm" ? true : value ?? null)}
      />
    ) : null,
  };
}
