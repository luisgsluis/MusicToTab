# Fase 0 — Baseline frío GPU de MusicToTab

Generado: 2026-08-27T17:52:02.949833+02:00

## Cobertura

| Motor | Muestras válidas | Franjas |
|---|---:|---|
| basic_pitch | 5 | tarde-20260827-a, tarde-20260827-b |
| muscriptor | 5 | smoke-20260827-torchaudio-fix, tarde-20260827-b |
| separation | 5 | tarde-20260827-a, tarde-20260827-b |

Cobertura completa de hitos: **sí**.

## Resumen de latencia de producto

| Motor | Trabajo → motor listo p50/p95 (s) | Trabajo → inferencia p50/p95 (s) |
|---|---:|---:|
| basic_pitch | 108.4 / 113.3 | 115.6 / 129.3 |
| muscriptor | 115.9 / 117.9 | 130.2 / 133.1 |
| separation | 106.8 / 110.5 | 115.6 / 122.7 |

## Percentiles por motor

| Motor | Tramo | p50 (s) | p95 (s) | min–max (s) |
|---|---|---:|---:|---:|
| basic_pitch | `commit_to_arm` | 1.0 | 1.2 | 0.8–1.2 |
| basic_pitch | `commit_to_activation` | 0.1 | 0.2 | 0.0–0.2 |
| basic_pitch | `activation_to_arm` | 0.8 | 1.1 | 0.7–1.1 |
| basic_pitch | `arm_to_vm` | 22.6 | 25.2 | 19.7–25.6 |
| basic_pitch | `vm_to_guest` | 15.2 | 16.9 | 11.2–17.2 |
| basic_pitch | `guest_to_disk` | 1.0 | 1.0 | 0.0–1.0 |
| basic_pitch | `disk_to_nvidia` | 3.0 | 3.0 | 2.0–3.0 |
| basic_pitch | `nvidia_to_docker` | 15.0 | 15.8 | 14.0–16.0 |
| basic_pitch | `docker_to_process` | 6.0 | 7.0 | 6.0–7.0 |
| basic_pitch | `process_to_model_load` | 44.6 | 47.0 | 43.9–47.5 |
| basic_pitch | `model_load` | 2.0 | 2.1 | 1.5–2.1 |
| basic_pitch | `model_ready_to_claim` | 5.6 | 5.8 | 0.8–5.8 |
| basic_pitch | `claim_to_inference` | 0.3 | 15.1 | 0.2–15.2 |
| basic_pitch | `vm_to_nvidia` | 18.2 | 20.7 | 14.2–21.2 |
| basic_pitch | `nvidia_to_process` | 21.0 | 22.8 | 20.0–23.0 |
| basic_pitch | `process_to_model_ready` | 46.7 | 48.9 | 45.6–49.5 |
| basic_pitch | `commit_to_model_ready` | 108.4 | 113.3 | 107.9–114.5 |
| basic_pitch | `commit_to_inference` | 115.6 | 129.3 | 113.7–129.3 |
| muscriptor | `commit_to_arm` | 0.9 | 1.5 | 0.8–1.6 |
| muscriptor | `commit_to_activation` | 0.0 | 0.2 | 0.0–0.3 |
| muscriptor | `activation_to_arm` | 0.8 | 1.4 | 0.7–1.5 |
| muscriptor | `arm_to_vm` | 27.9 | 35.5 | 23.9–37.2 |
| muscriptor | `vm_to_guest` | 9.8 | 13.1 | 4.2–13.6 |
| muscriptor | `guest_to_disk` | 1.0 | 1.0 | 0.0–1.0 |
| muscriptor | `disk_to_nvidia` | 3.0 | 3.0 | 3.0–3.0 |
| muscriptor | `nvidia_to_docker` | 14.0 | 18.4 | 13.0–19.0 |
| muscriptor | `docker_to_process` | 6.0 | 7.0 | 6.0–7.0 |
| muscriptor | `process_to_model_load` | 45.9 | 46.4 | 45.2–46.5 |
| muscriptor | `model_load` | 5.2 | 5.4 | 5.2–5.4 |
| muscriptor | `model_ready_to_claim` | 0.3 | 0.4 | 0.3–0.4 |
| muscriptor | `claim_to_inference` | 14.8 | 15.1 | 0.2–15.1 |
| muscriptor | `vm_to_nvidia` | 13.8 | 17.1 | 8.2–17.6 |
| muscriptor | `nvidia_to_process` | 21.0 | 24.4 | 19.0–25.0 |
| muscriptor | `process_to_model_ready` | 51.1 | 51.6 | 50.4–51.7 |
| muscriptor | `commit_to_model_ready` | 115.9 | 117.9 | 112.8–118.3 |
| muscriptor | `commit_to_inference` | 130.2 | 133.1 | 113.3–133.4 |
| separation | `commit_to_arm` | 1.2 | 2.3 | 0.9–2.5 |
| separation | `commit_to_activation` | 0.1 | 0.9 | 0.0–1.1 |
| separation | `activation_to_arm` | 0.9 | 1.4 | 0.8–1.4 |
| separation | `arm_to_vm` | 23.6 | 36.9 | 20.6–38.9 |
| separation | `vm_to_guest` | 14.1 | 16.4 | 0.0–16.7 |
| separation | `guest_to_disk` | 0.0 | 1.0 | 0.0–1.0 |
| separation | `disk_to_nvidia` | 3.0 | 3.0 | 3.0–3.0 |
| separation | `nvidia_to_docker` | 14.0 | 18.2 | 13.0–19.0 |
| separation | `docker_to_process` | 6.0 | 6.8 | 6.0–7.0 |
| separation | `process_to_model_load` | 27.6 | 27.7 | 26.9–27.7 |
| separation | `model_load` | 16.9 | 17.0 | 16.8–17.0 |
| separation | `model_ready_to_claim` | 7.2 | 11.4 | 7.1–12.4 |
| separation | `claim_to_inference` | 3.8 | 3.9 | 0.2–3.9 |
| separation | `vm_to_nvidia` | 17.1 | 19.4 | 1.8–19.7 |
| separation | `nvidia_to_process` | 20.0 | 24.2 | 20.0–25.0 |
| separation | `process_to_model_ready` | 44.5 | 44.7 | 43.9–44.7 |
| separation | `commit_to_model_ready` | 106.8 | 110.5 | 104.8–111.1 |
| separation | `commit_to_inference` | 115.6 | 122.7 | 114.1–122.9 |

## Cumplimiento de presupuestos iniciales

| Motor | Tramo | p50 | objetivo | p95 | objetivo | Resultado |
|---|---|---:|---:|---:|---:|---|
| basic_pitch | `commit_to_arm` | 1.0 | ≤ 2 | 1.2 | ≤ 5 | cumple |
| basic_pitch | `arm_to_vm` | 22.6 | ≤ 60 | 25.2 | ≤ 120 | cumple |
| basic_pitch | `vm_to_nvidia` | 18.2 | ≤ 30 | 20.7 | ≤ 45 | cumple |
| basic_pitch | `nvidia_to_process` | 21.0 | ≤ 10 | 22.8 | ≤ 20 | no cumple |
| basic_pitch | `commit_to_model_ready` | 108.4 | ≤ 120 | 113.3 | ≤ 180 | cumple |
| basic_pitch | `process_to_model_ready` | 46.7 | ≤ 15 | 48.9 | ≤ 25 | no cumple |
| muscriptor | `commit_to_arm` | 0.9 | ≤ 2 | 1.5 | ≤ 5 | cumple |
| muscriptor | `arm_to_vm` | 27.9 | ≤ 60 | 35.5 | ≤ 120 | cumple |
| muscriptor | `vm_to_nvidia` | 13.8 | ≤ 30 | 17.1 | ≤ 45 | cumple |
| muscriptor | `nvidia_to_process` | 21.0 | ≤ 10 | 24.4 | ≤ 20 | no cumple |
| muscriptor | `commit_to_model_ready` | 115.9 | ≤ 120 | 117.9 | ≤ 180 | cumple |
| muscriptor | `process_to_model_ready` | 51.1 | ≤ 45 | 51.6 | ≤ 75 | no cumple |
| separation | `commit_to_arm` | 1.2 | ≤ 2 | 2.3 | ≤ 5 | cumple |
| separation | `arm_to_vm` | 23.6 | ≤ 60 | 36.9 | ≤ 120 | cumple |
| separation | `vm_to_nvidia` | 17.1 | ≤ 30 | 19.4 | ≤ 45 | cumple |
| separation | `nvidia_to_process` | 20.0 | ≤ 10 | 24.2 | ≤ 20 | no cumple |
| separation | `commit_to_model_ready` | 106.8 | ≤ 120 | 110.5 | ≤ 180 | cumple |
| separation | `process_to_model_ready` | 44.5 | ≤ 20 | 44.7 | ≤ 35 | no cumple |

## Camino crítico instrumentado

```mermaid
flowchart LR
  A[job committed] --> B[activation sent] --> C[ARM start accepted]
  C --> D[VM running] --> E[guest agent ready] --> F[data disk mounted]
  F --> G[NVIDIA ready] --> H[Docker ready] --> I[engine process started]
  I --> J[requested model load] --> K[requested model ready]
  K --> L[job claimed] --> M[inference started]
```

Cada intervalo consecutivo del diagrama tiene timestamp UTC. Por tanto, cualquier tramo superior a cinco segundos queda atribuido a una fase concreta; los huecos de cobertura son 0.

## Hallazgos

- La muestra inicial sin caché tardó 518,7 s hasta inferencia; 422,0 s estuvieron entre Docker listo y proceso de motor por descarga/extracción. Las muestras estables usan imágenes persistidas y separan ese coste.
- El worker actual precarga BS-RoFormer, Basic Pitch y MuScriptor aunque el trabajo sólo solicite uno. El tramo `model_ready_to_claim` cuantifica esa espera ajena al motor.
- Durante el baseline se detectó y corrigió una incompatibilidad binaria Torch/Torchaudio en MuScriptor; la muestra fallida se conserva en `excluded_samples`.
- Abrir la UI y consultar salud con la VM desasignada no la inició. El apagado automático tras cinco minutos se validó antes de acelerar las muestras con desasignación explícita.

## Coste, riesgos y rollback

- Coste recurrente nuevo: ninguno. Se reutilizan PostgreSQL, App Service y la VM existentes; los eventos añaden sólo unos pocos KiB por trabajo. El coste de GPU y ACR de esta fase fue transitorio durante builds y muestras.
- Privacidad: la telemetría contiene IDs, timestamps, motor, dispositivo y duraciones; no contiene audio, notas, títulos ni datos musicales.
- Riesgo residual: `Run Command` puede tardar minutos y no debe utilizarse en la ruta de trabajos. El baseline usa callbacks del controlador, guest y worker.
- Rollback: los campos de timeline son aditivos; se pueden desplegar las imágenes API/controlador/worker anteriores y restaurar la unidad systemd anterior. La imagen MuScriptor previa se conserva, aunque reintroduce el fallo Torchaudio y sólo debe usarse como rollback de emergencia.
- El modo local CPU no cambió de backend ni depende de Azure, CUDA o de la imagen MuScriptor GPU.

## Puerta de fase

La fase 0 dispone de cinco muestras válidas por motor, dos franjas y cobertura completa. La recomendación es **continuar con la fase 1**, empezando por eliminar Key Vault/ACR/`docker pull` del boot normal y conservar contenedores preparados.
