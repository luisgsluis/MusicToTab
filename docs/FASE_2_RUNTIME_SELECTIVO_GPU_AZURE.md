# Fase 2 — Runtime GPU selectivo

**Fecha:** 27/08/2026  
**Resultado:** funcionalidad validada; presupuesto de carga pendiente de fase 3

## Resultado

- 9 de 9 trabajos completados.
- Aislamiento de motores: correcto.
- Cola mixta serializada en una única VM: correcto.
- Reutilización caliente Basic Pitch, commit → inferencia: 0.8 s.
- La VM terminó desasignada y el controlador conserva un umbral de inactividad de 300 s.

## Muestras

| Escenario | Motor | Commit→ARM | ARM→VM | NVIDIA→proceso | Proceso→modelo | Commit→inferencia |
|---|---|---:|---:|---:|---:|---:|
| cold-separation-piano | separation | 46.2 | 30.6 | 8.8 | 34.7 | 135.5 |
| cold-basic_pitch-piano | basic_pitch | 0.7 | 27.2 | 9.0 | 22.5 | 98.3 |
| cold-muscriptor-piano | muscriptor | 1.3 | 20.3 | 10.0 | 41.8 | 119.3 |
| cold-basic_pitch-guitar | basic_pitch:guitar | 0.8 | 32.8 | 8.6 | 23.4 | 98.5 |
| warm-primer | basic_pitch | 1.0 | 23.9 | 9.0 | 18.8 | 85.1 |
| warm-reuse | basic_pitch | — | — | — | — | 0.8 |
| mixed | separation | 0.9 | 25.6 | 8.5 | 31.1 | 85.0 |
| mixed | basic_pitch | 0.5 | 24.9 | 64.4 | 6.8 | 117.0 |
| mixed | muscriptor | 0.7 | 24.0 | 95.4 | 36.6 | 175.7 |

## Puerta de rendimiento

Valores en segundos: `observado / objetivo`.

| Motor | Métrica | p50 | p95 | Cumple |
|---|---|---:|---:|---|
| separation | nvidia_to_process | 8.8 / 10.0 | 8.8 / 20.0 | sí |
| separation | process_to_model_ready | 34.7 / 20.0 | 34.7 / 35.0 | no |
| basic_pitch | nvidia_to_process | 9.0 / 10.0 | 9.0 / 20.0 | sí |
| basic_pitch | process_to_model_ready | 22.5 / 15.0 | 23.3 / 25.0 | no |
| muscriptor | nvidia_to_process | 10.0 / 10.0 | 10.0 / 20.0 | sí |
| muscriptor | process_to_model_ready | 41.8 / 45.0 | 41.8 / 75.0 | sí |

## Observaciones críticas

- El primer trabajo tras reactivar el Function App añadió latencia a `commit → ARM`; las muestras
  posteriores utilizaron la activación inmediata. El Function App permanece arrancado en
  operación normal.
- La preparación inicial del digest llenó el E10 porque coexistían dos imágenes históricas sin uso.
  Se eliminaron únicamente esas imágenes recuperables desde ACR; quedaron 35 GiB libres.
- Run Command mostró una invocación lenta pese a `GoalStatePeriod=6`. Se mantiene exclusivamente
  como herramienta de mantenimiento y no participa en la ruta de trabajos.
- La evidencia musical usa ocho segundos de audio sintético propio y los proyectos se eliminaron
  al finalizar.

Evidencia estructurada: `docs/evidence/azure-gpu-phase2-summary.json`.
