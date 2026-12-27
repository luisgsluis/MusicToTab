# Presupuesto preliminar del perfil quality en CPU

Este presupuesto sirve para detectar regresiones técnicas durante el prototipo. No es un SLO de
producción ni una afirmación sobre canciones reales.

## Escenario fijo

- Mezcla procedural estéreo de 2 segundos a 44,1 kHz, sin obras de terceros.
- Imagen `worker-quality` CPU-only, BS-RoFormer-SW 6-stem y Basic Pitch ONNX.
- 8 cores visibles, 8 hilos intra-op, 4 inter-op y `max_jobs=1`.
- BS-RoFormer con ventanas de 294.400 muestras y overlap 0,25, sin aleatoriedad.

## Medición inicial del adaptador nuevo

| Métrica | Resultado / guardarraíl provisional |
|---|---:|
| Primera ventana en el E2E | 42,96 s |
| Ventanas para 176,866 s | 36 |
| Inferencia de separación | 1.275,67 s; RTF 7,21 |
| Pipeline extremo a extremo | ~21 min 39 s; RTF 7,34 |
| Memoria máxima observada | ~3,47 GB |
| Error RMS de reconstrucción | 1,76e-10 |
| Backend | Sólo CPU |
| Hilos Torch | 8/8 cores configurados |

Ejecutar:

El JSON `quality-cpu-benchmark-preliminary.json` conserva la medición histórica de Demucs y ya
no constituye el baseline activo. La evidencia vigente es
`docs/evidence/bs-roformer-cpu-e2e.json`. Corresponde a un único host/audio y no es un SLO.

Los límites se sustituirán por p50/p95 sobre clips más largos cuando el proyecto deje la fase de
pruebas preliminares.
