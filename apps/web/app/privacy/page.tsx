import Link from "next/link";

export const metadata = {
  title: "Privacy Policy | MusicToTab",
};

export default function PrivacyPage() {
  return (
    <article className="legal-page">
      <p className="legal-eyebrow">MUSICTOTAB · PRIVACY</p>
      <h1>Privacy Policy</h1>
      <p className="legal-updated">Last updated: August 31, 2026</p>

      <section>
        <h2>What we collect</h2>
        <p>
          When you sign in, Google provides MusicToTab with your Google account identifier,
          verified email address, display name, and profile picture. We also store the audio you
          upload, project settings, processing jobs, separated tracks, transcriptions, and files
          you export.
        </p>
      </section>

      <section>
        <h2>How we use it</h2>
        <p>
          We use account data to authenticate you and keep each workspace private. Audio and
          musical data are used only to provide separation, transcription, playback, and export
          features. MusicToTab does not request access to Google Drive, Gmail, contacts, or other
          Google services.
        </p>
      </section>

      <section>
        <h2>Storage and processors</h2>
        <p>
          Application data may be processed by the cloud infrastructure used to operate
          MusicToTab, including Microsoft Azure and Google Cloud. We do not sell personal data.
          Product telemetry is optional and is designed not to include audio, lyrics, or musical
          note positions.
        </p>
      </section>

      <section>
        <h2>Retention and deletion</h2>
        <p>
          Projects and their generated files remain available until you delete them or a stated
          retention rule applies. Deleting a project removes access and schedules its private
          files for deletion. Shared demo source files are retained as application content, while
          your demo project copy and any results you create remain private to your account.
        </p>
      </section>

      <section>
        <h2>Your choices</h2>
        <p>
          You can delete projects from the application and sign out at any time. To request
          account deletion, a copy of your information, or help with privacy, contact
          <a href="mailto:jgarciasanluis@gmail.com"> jgarciasanluis@gmail.com</a>.
        </p>
      </section>

      <nav className="legal-links" aria-label="Legal links">
        <Link href="/">Home</Link>
        <Link href="/terms">Terms of Service</Link>
        <Link href="/login">Sign in</Link>
      </nav>
    </article>
  );
}
