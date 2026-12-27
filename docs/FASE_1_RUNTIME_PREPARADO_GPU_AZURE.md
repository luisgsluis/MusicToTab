# Fase 1 — Runtime GPU preparado

Generado: 2026-08-27T20:22:32.082800+02:00

## Resultado

Se completaron **5 arranques fríos válidos** desde `deallocated`, todos con contenedores preparados y sin ACR, Key Vault, `docker pull`, `docker run` ni recreación del runtime en el camino normal de boot.

| Motor | Muestras | Trabajo → motor listo p50/p95 (s) | Trabajo → inferencia p50/p95 (s) | VM running → proceso p50/p95 (s) |
|---|---:|---:|---:|---:|
| basic_pitch | 1 | 92.2 / 92.2 | 117.3 / 117.3 | 28.9 / 28.9 |
| muscriptor | 2 | 107.7 / 113.0 | 113.6 / 119.0 | 18.8 / 21.2 |
| separation | 2 | 90.9 / 91.6 | 105.9 / 106.7 | 16.7 / 20.9 |

## Comparación con fase 0

El tramo controlable `VM Running → proceso del motor` bajó de **37.2 s p50** a **21.3 s p50**, una reducción del **42.7 %** frente al objetivo mínimo del 25 %.

La asignación ARM se mantiene separada de esta métrica porque depende de la capacidad T4 de Azure; la mejora cuantifica sólo el trabajo posterior que controla MusicToTab.

## Validaciones operativas

- Reinicio normal: reutiliza los mismos IDs de contenedor y la configuración root-only.
- Deallocate/start: los cinco ciclos completaron trabajos reales y acabaron deallocated.
- Rotación: se cambió el digest del worker y se recreó únicamente durante mantenimiento.
- Rollback: la unidad de fase 0 y `/usr/local/sbin/musictotab-gpu-rollback-phase0` siguen disponibles.
- Run Command: tras normalizar `Extensions.GoalStatePeriod=6`, cinco sondas consecutivas tardaron 33,8–34,3 s.
- Modo local: CPU y uso de todos los cores permanecen sin dependencia de Azure/CUDA.

## Incidencias y exclusiones

La primera ejecución de diagnóstico queda excluida: descubrió una dependencia circular entre la unidad y `/mnt/musictotab`. Se eliminó `RequiresMountsFor` de la unidad porque el propio script debe recrear y montar el directorio antes de Docker.

Para mantenimiento se debe detener el controlador y esperar al menos 60 s antes de arrancar manualmente la VM; así se drena cualquier reconciliación ya iniciada y se evita una desasignación concurrente.

## Puerta de fase

**Superada.** La siguiente optimización es preparar sólo el motor solicitado.
