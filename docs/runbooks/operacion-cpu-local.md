# Runbook de operación CPU local

## Alcance

Prototipo preliminar en un solo ordenador, sin GPU y sin SLO de producción. Los datos musicales y
validaciones con músicos quedan fuera de este runbook.

## Señales

- `mtt_queue_depth{queue="mtt:queue:fast"}`: trabajos interactivos pendientes.
- `mtt_queue_depth{queue="mtt:queue:quality"}`: inferencias CPU pesadas pendientes.
- `mtt_queue_depth{queue="mtt:queue:publish"}`: exportaciones pendientes.
- Heartbeat `mtt:worker-capabilities:*`: cola, modelos disponibles, dispositivo y TTL de 45 s.
- RTF/RAM del benchmark: referencia procedural, no SLO real.

Durante el prototipo se investiga una cola que no disminuya durante dos intervalos de heartbeat o
un valor `-1` en profundidad. No se configura paging/on-call porque no existe servicio beta.

## Diagnóstico y recuperación

1. Consultar `/readyz`, `/v1/system/capabilities` y `/metrics`.
2. Confirmar que `worker`, `worker-quality` y `worker-publish` escuchan su cola declarada.
3. Si un worker perdió heartbeat, reiniciarlo sin borrar Redis: ARQ conserva el backlog.
4. Si `quality` no carga modelos, deshabilitarlo y usar `fast` explícitamente; nunca falsear el
   perfil efectivo.
5. Si publicación falla, conservar versiones y reanudar el job desde la primera etapa incompleta.

## Rollback y restauración

- Esquema: `scripts/verify_migration_rollback.ps1` prueba `0005 → 0004 → 0005` en PostgreSQL
  efímero.
- Backup: `scripts/verify_backup_restore.ps1` inserta un marcador, ejecuta `pg_dump`, destruye el
  esquema y valida `pg_restore`; reporta filas perdidas (RPO) y segundos de restore (RTO).
- Modelo: restaurar la revisión/checksum anterior en la imagen, reconstruir, hacer smoke offline y
  sólo entonces sustituir el worker.
- Despliegue local: volver a la imagen etiquetada anterior y conservar PostgreSQL, Redis y MinIO.
- Datos: antes de una migración material se exige `pg_dump`. El simulacro local no sustituye una
  restauración de volúmenes/objetos ni la práctica en el host que alojaría una futura beta.

## Escalado

El modelo `docs/evidence/cpu-capacity-model-preliminary.json` cuantifica ráfagas 1/5/20 en
core-seconds y espera. Si una medición con audio representativo incumple el futuro p95, comparar
primero otra réplica CPU/VM antes de adoptar Kubernetes.
