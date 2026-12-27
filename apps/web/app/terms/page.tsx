import Link from "next/link";

export const metadata = {
  title: "Terms of Service | MusicToTab",
};

export default function TermsPage() {
  return (
    <article className="legal-page">
      <p className="legal-eyebrow">MUSICTOTAB · TERMS</p>
      <h1>Terms of Service</h1>
      <p className="legal-updated">Last updated: August 31, 2026</p>

      <section>
        <h2>Using MusicToTab</h2>
        <p>
          MusicToTab provides automated audio separation, musical transcription, playback, and
          export tools. You must use the service lawfully and only upload audio that you are
          authorized to process.
        </p>
      </section>

      <section>
        <h2>Your account and projects</h2>
        <p>
          Access is tied to your Google account. You are responsible for activity performed through
          that account. Your projects are private to your MusicToTab user; demo projects are copied
          into that private workspace when you first sign in.
        </p>
      </section>

      <section>
        <h2>Your content</h2>
        <p>
          You retain your rights in uploaded audio and generated outputs. You grant MusicToTab only
          the permission needed to store and process that content to operate the features you
          request. Content is not used to train models unless you give separate, explicit consent.
        </p>
      </section>

      <section>
        <h2>Automated results</h2>
        <p>
          Separation and transcription are generated automatically and may contain errors or
          artifacts. You should review results before relying on them for performance, publication,
          education, or any other purpose.
        </p>
      </section>

      <section>
        <h2>Availability</h2>
        <p>
          This service is under active development. Features, models, limits, and availability may
          change, and processing may occasionally fail or be delayed. Do not use MusicToTab as the
          only copy of important audio or project data.
        </p>
      </section>

      <section>
        <h2>Contact</h2>
        <p>
          Questions about these terms can be sent to
          <a href="mailto:jgarciasanluis@gmail.com"> jgarciasanluis@gmail.com</a>.
        </p>
      </section>

      <nav className="legal-links" aria-label="Legal links">
        <Link href="/">Home</Link>
        <Link href="/privacy">Privacy Policy</Link>
        <Link href="/login">Sign in</Link>
      </nav>
    </article>
  );
}
