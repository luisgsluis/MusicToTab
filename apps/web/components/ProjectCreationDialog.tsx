"use client";

import {
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
} from "react";

export interface ProjectCreationValues {
  title: string;
  audioFile: File;
  rightsConfirmed: boolean;
  analyticsConsent: boolean;
}

interface ProjectCreationDialogProps {
  open: boolean;
  creating: boolean;
  error: string | null;
  status: string | null;
  onClose: () => void;
  onCreate: (values: ProjectCreationValues) => Promise<boolean>;
}

const CREATION_DRAFT_KEY = "mtt-project-creation-draft";

function titleFromFilename(filename: string) {
  return filename
    .replace(/\.[^.]+$/, "")
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function fileSizeLabel(file: File) {
  return `${(file.size / (1024 * 1024)).toFixed(1)} MB`;
}

export function ProjectCreationDialog({
  open,
  creating,
  error,
  status,
  onClose,
  onCreate,
}: ProjectCreationDialogProps) {
  const titleId = useId();
  const descriptionId = useId();
  const fileInputId = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const stepHeadingRef = useRef<HTMLHeadingElement>(null);
  const titleWasEdited = useRef(false);
  const onCloseRef = useRef(onClose);
  const creatingRef = useRef(creating);
  const restoreFocusRef = useRef<HTMLElement | null>(null);
  const [step, setStep] = useState<1 | 2>(1);
  const [title, setTitle] = useState("");
  const [audioFile, setAudioFile] = useState<File | null>(null);
  const [rightsConfirmed, setRightsConfirmed] = useState(false);
  const [analyticsConsent, setAnalyticsConsent] = useState(false);
  const [draftReady, setDraftReady] = useState(false);

  onCloseRef.current = onClose;
  creatingRef.current = creating;

  useEffect(() => {
    try {
      const draft = JSON.parse(sessionStorage.getItem(CREATION_DRAFT_KEY) ?? "null") as {
        title?: string;
        rightsConfirmed?: boolean;
        analyticsConsent?: boolean;
      } | null;
      if (draft?.title) {
        setTitle(draft.title);
        titleWasEdited.current = true;
      }
      if (draft?.rightsConfirmed) setRightsConfirmed(true);
      if (draft?.analyticsConsent) setAnalyticsConsent(true);
    } catch {
      sessionStorage.removeItem(CREATION_DRAFT_KEY);
    } finally {
      setDraftReady(true);
    }
  }, []);

  useEffect(() => {
    if (!draftReady) return;
    try {
      sessionStorage.setItem(
        CREATION_DRAFT_KEY,
        JSON.stringify({ title, rightsConfirmed, analyticsConsent }),
      );
    } catch {
      // El modo privado puede impedir el almacenamiento; el formulario sigue operativo en memoria.
    }
  }, [analyticsConsent, draftReady, rightsConfirmed, title]);

  useEffect(() => {
    if (!open) return;
    restoreFocusRef.current = document.activeElement as HTMLElement | null;
    window.requestAnimationFrame(() => closeRef.current?.focus());
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !creatingRef.current) onCloseRef.current();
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
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      window.requestAnimationFrame(() => restoreFocusRef.current?.focus());
    };
  }, [open]);

  useEffect(() => {
    if (open && step === 2) stepHeadingRef.current?.focus();
  }, [open, step]);

  function chooseFile(file: File | null) {
    setAudioFile(file);
    if (!file) return;
    if (!titleWasEdited.current || !title.trim()) {
      setTitle(titleFromFilename(file.name));
      titleWasEdited.current = false;
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (step === 1) {
      if (audioFile && title.trim()) setStep(2);
      return;
    }
    if (!audioFile || !rightsConfirmed || creating) return;
    const created = await onCreate({
      title: title.trim(),
      audioFile,
      rightsConfirmed,
      analyticsConsent,
    });
    if (created) {
      sessionStorage.removeItem(CREATION_DRAFT_KEY);
      setStep(1);
      setTitle("");
      setAudioFile(null);
      setRightsConfirmed(false);
      setAnalyticsConsent(false);
      titleWasEdited.current = false;
    }
  }

  if (!open) return null;

  return (
    <div
      className="project-create-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !creating) onClose();
      }}
    >
      <form
        ref={formRef}
        className="project-create-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descriptionId}
        aria-busy={creating}
        onSubmit={submit}
      >
        <header>
          <div>
            <span>NEW PROJECT</span>
            <h2 id={titleId}>Create from audio</h2>
          </div>
          <button ref={closeRef} type="button" aria-label="Close project creation" onClick={onClose} disabled={creating}>
            ×
          </button>
        </header>

        <ol className="project-create-steps" aria-label="Project creation progress">
          <li className={step === 1 ? "is-current" : "is-complete"} aria-current={step === 1 ? "step" : undefined}>
            <i>{step === 1 ? "1" : "✓"}</i><span>Audio</span>
          </li>
          <li className={step === 2 ? "is-current" : ""} aria-current={step === 2 ? "step" : undefined}>
            <i>2</i><span>Confirmation</span>
          </li>
        </ol>

        <div className="project-create-body">
          {step === 1 ? (
            <section aria-labelledby={`${titleId}-audio`}>
              <div className="project-create-intro">
                <h3 id={`${titleId}-audio`}>Choose the project audio</h3>
                <p id={descriptionId}>This will be the single fixed source. You can then separate or transcribe it as many times as needed.</p>
              </div>
              <label
                className={`project-audio-dropzone ${audioFile ? "has-file" : ""}`}
                htmlFor={fileInputId}
              >
                <input
                  id={fileInputId}
                  type="file"
                  accept=".mp3,.wav,.flac,audio/mpeg,audio/wav,audio/flac"
                  onChange={(event) => chooseFile(event.target.files?.[0] ?? null)}
                  disabled={creating}
                />
                <i aria-hidden="true">＋</i>
                <strong>{audioFile ? "Change audio" : "Select audio"}</strong>
                <small>MP3 · WAV · FLAC</small>
                {audioFile && (
                  <span title={audioFile.name}>
                    <b>{audioFile.name}</b>
                    <em>{fileSizeLabel(audioFile)}</em>
                  </span>
                )}
              </label>
              <label className="project-create-field">
                <span>Project title</span>
                <input
                  value={title}
                  onChange={(event) => {
                    titleWasEdited.current = true;
                    setTitle(event.target.value);
                  }}
                  maxLength={255}
                  autoComplete="off"
                  disabled={creating}
                  placeholder="Suggested from the file name"
                  required
                />
              </label>
            </section>
          ) : (
            <section aria-labelledby={`${titleId}-confirm`}>
              <div className="project-create-intro">
                <h3 id={`${titleId}-confirm`} ref={stepHeadingRef} tabIndex={-1}>Confirm processing</h3>
                <p id={descriptionId}>Review the details and confirm that you are allowed to process this audio.</p>
              </div>
              <dl className="project-create-review">
                <div><dt>Project</dt><dd>{title}</dd></div>
                <div><dt>Fixed audio</dt><dd title={audioFile?.name}>{audioFile?.name}</dd></div>
                <div><dt>Size</dt><dd>{audioFile ? fileSizeLabel(audioFile) : "—"}</dd></div>
              </dl>
              <label className="project-create-check is-required">
                <input
                  type="checkbox"
                  checked={rightsConfirmed}
                  onChange={(event) => setRightsConfirmed(event.target.checked)}
                  disabled={creating}
                />
                <span><strong>Required authorization</strong>I confirm that I am authorized to process this audio.</span>
              </label>
              <label className="project-create-check">
                <input
                  type="checkbox"
                  checked={analyticsConsent}
                  onChange={(event) => setAnalyticsConsent(event.target.checked)}
                  disabled={creating}
                />
                <span><strong>Optional anonymous metrics</strong>They help improve the prototype and never include audio, text, or musical positions.</span>
              </label>
            </section>
          )}

          {(status || error) && (
            <div className={`project-create-feedback ${error ? "is-error" : ""}`} role={error ? "alert" : "status"} aria-live="polite">
              <i aria-hidden="true" />
              <span>{error ?? status}</span>
              {creating && <b aria-hidden="true" />}
            </div>
          )}
        </div>

        <footer>
          {step === 2 && (
            <button type="button" className="secondary" onClick={() => setStep(1)} disabled={creating}>
              Back
            </button>
          )}
          <button
            type="submit"
            className="project-create-primary"
            disabled={creating || !audioFile || !title.trim() || (step === 2 && !rightsConfirmed)}
          >
            {step === 1 ? "Continue" : creating ? "Creating project…" : "Create project"}
          </button>
        </footer>
      </form>
    </div>
  );
}
