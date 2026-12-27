# Fase 4 — Imágenes y runtime por motor

**Fecha:** 28/08/2026  
**Resultado:** puerta funcional y de rendimiento superada

## Resultado medido

- 9/9 trabajos completados.
- Aislamiento de motores y serialización de cola mixta: correctos.
- Reutilización caliente, commit → inferencia: 0.345 s.
- El rollback a `selective-phase2` y la restauración de fase 4 se verificaron en la VM.
- El boot normal no consulta ACR ni Key Vault y no materializa capas.

| Motor | Proceso→modelo fase 2 | Proceso→modelo fase 4 | Reducción |
|---|---:|---:|---:|
| separation | 34.7 s | 18.5 s | 46.6 % |
| basic_pitch | 22.5 s | 8.9 s | 60.4 % |
| muscriptor | 41.8 s | 15.8 s | 62.1 % |

## Imágenes

| Imagen | Tamaño expandido | Reducción frente a monolito | Digest |
|---|---:|---:|---|
| rollback_monolith | 8.99 GiB | — | `sha256:2fe41f79bf6917fce129b4e2869c0ae2ca43f01d50a5bebb5d9f3bb338271fd1` |
| separation | 8.60 GiB | 4.3 % | `sha256:9765813614cb814409c04422f67948bb6e0b172f22c4b8e579ba60d1afdb7391` |
| basic_pitch | 0.76 GiB | 91.6 % | `sha256:50b11c391fb6d8eac262c9cf173f27f242d8970d744907b4a90231bdc5fbfb60` |
| muscriptor_bridge | 0.38 GiB | 95.8 % | `sha256:86c51d672907c57befe6653469f41ff35d4d9777a76a0536743fe5af971d46e3` |

La reducción de separación es pequeña porque Torch/CUDA y BS-RoFormer son casi todo el monolito.
Basic Pitch y el puente de MuScriptor sí eliminan por completo las dependencias del otro motor.

## Incidencia detectada durante la puerta

La primera revisión del puente no exportaba el `PATH` del venv y terminaba con
`ModuleNotFoundError`. No se promovió: se purgó el trabajo sintético, se reconstruyó la imagen y el
digest corregido superó smoke, matriz completa y cola mixta.

Evidencia estructurada: `docs/evidence/azure-gpu-phase4-summary.json`.
