# Fase 7 — Validación final y aceptación

**Estado:** completada para el prototipo preliminar  
**Fecha:** 28/08/2026  
**Resultado:** objetivo de producto superado

## Arranque frío

Se ejecutaron 30 ciclos desde `deallocated`, diez por motor, con la misma imagen generalizada
2.0.0. Los 30 terminaron correctamente.

| Motor | Trabajo → modelo p50/p95 | Trabajo → inferencia p50/p95 |
|---|---:|---:|
| BS-RoFormer | 77,680 / 80,371 s | 78,776 / 81,137 s |
| Basic Pitch | 67,878 / 71,000 s | 68,371 / 78,260 s |
| MuScriptor medium | 78,330 / 92,013 s | 78,813 / 98,803 s |

El objetivo global era p50 ≤120 s y p95 ≤180 s, por lo que los tres motores pasan con margen. El
intervalo ARM→VM p50 queda entre 26,663 y 32,818 s. `NVIDIA → proceso` ronda 21 s y supera por poco
el presupuesto parcial, aunque `VM Running → modelo` y el objetivo extremo a extremo sí se cumplen.

La matriz se ejecutó alrededor del cambio de fecha UTC y se complementa con el baseline del día
anterior; no equivale a un soak de producción de 24 horas. Es suficiente para el hito preliminar,
pero un SLO comercial debe repetirla en franjas de carga regional distintas.

## Funcionalidad y resiliencia

- Matriz funcional final: 9/9 trabajos completados: separación, Basic Pitch piano/guitarra,
  MuScriptor, reutilización caliente y cola mixta serializada.
- Reutilización caliente: 0,610 s desde commit hasta inferencia.
- Cancelación real durante asignación, boot, carga de modelo e inferencia: 4/4 correctas; latencias
  0,086–1,654 s y estado terminal `cancelled`.
- Arranques sin roles de Key Vault ni ACR de la identidad de la VM: los tres motores completaron;
  se confirma que esos servicios no participan en el camino normal. Los roles se restauraron para
  mantenimiento/despliegue.
- Checksum incorrecto: rechazo explícito y restauración de runtime; sin fallback CPU silencioso.
- Apagado: `deallocated` 335,908 s después del fin del job, con umbral configurado de 300 s.
- El controlador reutiliza el `boot_id` de cada activación idempotente y las lecturas GET de la API
  reintentan 502/503/504 transitorios sin duplicar POST.

## Duración de un audio de 176,9 segundos

Medición real desde VM desasignada y sin ACR/Key Vault en el boot:

| Función | Envío → resultado | Preparación hasta inferencia | Inferencia/publicación |
|---|---:|---:|---:|
| Separación BS-RoFormer, 6 stems | 125,610 s | 81,327 s | 44,171 s |
| Transcripción mono Basic Pitch | 80,623 s | 77,375 s | 3,127 s |
| Transcripción multi MuScriptor | 116,952 s | 86,511 s | 30,280 s |

Son medidas del fixture actual y una T4. El tiempo de inferencia escala con duración y contenido;
la preparación fría es casi fija. La gracia de cinco minutos ocurre **después** de entregar el
resultado y no aumenta la espera del usuario.

## Calidad del repositorio

- `uv lock --check`: correcto.
- Ruff: correcto.
- Mypy: 0 errores en 73 archivos fuente.
- Pytest: 220 passed, 1 skipped; controlador: 3 passed.
- ESLint: sin warnings.
- Next.js 15.5.23 production build: correcto.
- Bicep: compilación correcta.

## Estado operativo final

La API, web y Function Controller permanecen en App Service B1. La VM T4 terminó
`deallocated`; la siguiente demanda la activa. La versión desplegable es
`mtt_gpu_runtime_generalized/2.0.0`, el runtime reside en Premium SSD v2 y el entorno local conserva
CPU como valor por defecto.

Evidencias: [30 ciclos](evidence/azure-gpu-phase7-cold.json),
[percentiles](evidence/azure-gpu-phase7-timing-summary.json),
[matriz funcional](evidence/azure-gpu-phase7-functional.json),
[audio de 176,9 s](evidence/azure-gpu-phase7-duration-176s.json),
[cancelación](evidence/azure-gpu-phase7-resilience.json),
[idle](evidence/azure-gpu-phase7-idle.json) y
[resumen](evidence/azure-gpu-phase7-summary.json).
