"""Prueba de humo contra un despliegue real (API + worker + PostgreSQL + Redis + MinIO).

Genera una canción sintética, la sube por URL firmada, lanza una transcripción de bajo y
batería, sigue el trabajo hasta su fin y descarga el MIDI. No la recoge pytest (no empieza
por `test_`); ejecútala con:

    uv run python tests/integration/live_smoke.py [--api http://localhost:8000]
"""

import argparse
import io
import sys
import tempfile
import time
from pathlib import Path

import httpx
import mido
from model_adapters.audio import save_wav
from model_adapters.synth import synth_song

EMAIL, PASSWORD = "dev@example.com", "devpassword"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--timeout", type=float, default=600.0)
    args = parser.parse_args()
    api = args.api.rstrip("/")
    client = httpx.Client(timeout=60.0)

    def check(step: str, ok: bool, detail: str = "") -> None:
        print(f"[{'OK' if ok else 'FAIL'}] {step} {detail}")
        if not ok:
            sys.exit(1)

    r = client.get(f"{api}/readyz")
    check("readyz", r.status_code == 200, r.text)

    r = client.post(f"{api}/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    if r.status_code == 401:
        client.post(f"{api}/v1/auth/register", json={"email": EMAIL, "password": PASSWORD})
        r = client.post(f"{api}/v1/auth/login", json={"email": EMAIL, "password": PASSWORD})
    check("login", r.status_code == 200, r.text[:120])
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    r = client.post(
        f"{api}/v1/projects",
        json={"title": "Smoke test", "rights_confirmed": True},
        headers=headers,
    )
    check("crear proyecto", r.status_code == 201, r.text[:120])
    project_id = r.json()["id"]

    mix, _, _, ann = synth_song(bpm=120.0, bars=4, sr=22050, seed=7)
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "smoke.wav"
        save_wav(wav, mix, ann.sr)
        data = wav.read_bytes()
    r = client.post(
        f"{api}/v1/projects/{project_id}/uploads",
        json={"filename": "smoke.wav", "content_type": "audio/wav", "size_bytes": len(data)},
        headers=headers,
    )
    check("URL firmada de subida", r.status_code == 201, r.text[:120])
    upload = r.json()
    r = client.put(upload["upload_url"], content=data, headers=upload["headers"])
    check("PUT al almacén de objetos", r.status_code in (200, 201, 204), f"status={r.status_code}")
    r = client.post(
        f"{api}/v1/projects/{project_id}/uploads/{upload['asset_id']}/complete", headers=headers
    )
    check(
        "validación del audio subido",
        r.status_code == 200 and r.json()["status"] == "ready",
        r.text[:160],
    )

    r = client.post(
        f"{api}/v1/projects/{project_id}/transcriptions",
        json={
            "audio_asset_id": upload["asset_id"],
            "mode": "literal",
            "instruments": [{"type": "bass"}, {"type": "drums"}],
            "separation_profile": "fast",
            "notation": {"quantization": "adaptive"},
        },
        headers={**headers, "Idempotency-Key": f"smoke-{int(time.time())}"},
    )
    check("crear transcripción", r.status_code == 202, r.text[:160])
    job_id = r.json()["job_id"]

    started = time.time()
    last = None
    while time.time() - started < args.timeout:
        job = client.get(f"{api}/v1/jobs/{job_id}", headers=headers).json()
        snapshot = (job["state"], job["stage"], job["progress"])
        if snapshot != last:
            print(f"      job {job['state']:<10} {job['stage'] or '-':<12} {job['progress']:>3}%")
            last = snapshot
        if job["state"] in ("completed", "failed", "cancelled"):
            break
        time.sleep(2)
    check("trabajo completado", job["state"] == "completed", job.get("error") or "")
    print(
        f"      tempo detectado: {job['stage_results']['analyze']['tempo_bpm']} BPM "
        f"(referencia {ann.bpm})"
    )

    tracks = client.get(f"{api}/v1/projects/{project_id}/tracks", headers=headers).json()
    check(
        "pistas de bajo y batería",
        {t["instrument"] for t in tracks} == {"bass", "drums"},
        str([(t["instrument"], t["versions"][0]["n_events"]) for t in tracks]),
    )
    version_id = next(t for t in tracks if t["instrument"] == "bass")["versions"][0]["id"]
    events = client.get(f"{api}/v1/score-versions/{version_id}/events", headers=headers).json()
    notes = [e for e in events["events"] if e["type"] == "note"]
    check(
        "eventos con confianza y procedencia",
        bool(notes) and all("confidence" in e and "provenance" in e for e in notes),
        f"{len(notes)} notas",
    )

    stems = client.get(f"{api}/v1/projects/{project_id}/assets?kind=stem", headers=headers).json()
    check(
        "stems descargables",
        len(stems) == 4 and all(s["download_url"] for s in stems),
        ", ".join(s["stem_name"] for s in stems),
    )

    exports = client.get(f"{api}/v1/projects/{project_id}/exports", headers=headers).json()
    check("exportaciones MIDI", len(exports) == 3, str([e["format"] for e in exports]))
    midi_bytes = client.get(exports[0]["download_url"]).content
    mid = mido.MidiFile(file=io.BytesIO(midi_bytes))
    check("MIDI descargado y parseable", len(mid.tracks) >= 2, f"{len(midi_bytes)} bytes")

    r = client.post(
        f"{api}/v1/score-versions/{version_id}/exports", json={"format": "midi"}, headers=headers
    )
    check("exportación bajo demanda", r.status_code == 201, r.text[:80])
    print("\nTodo correcto.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
