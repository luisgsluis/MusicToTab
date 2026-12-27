# ADR-0008: Orquestación con cola + máquina de estados propia

- **Estado:** Aceptada
- **Fecha:** 2026-08-22
- **Decisión del plan:** D-06

## Contexto

El diseño (§6.3) admite un motor de workflows durable o una combinación de cola y máquina de
estados si el MVP requiere menor complejidad. La canalización de la Fase 1 es un DAG lineal de
seis etapas con un único worker.

## Decisión

Cada etapa es una tarea arq independiente (`run_stage(job_id, stage)`); al terminar, encola la
siguiente. El estado del trabajo vive en `processing_jobs` (PostgreSQL) y los resultados de
etapa se indexan por clave de idempotencia en `stage_artifacts`. Los reintentos los decide el
orquestador (clasificación de errores, backoff exponencial, reducción de segmento ante OOM), no
arq (`max_tries = 1`). La cancelación se comprueba en los límites de etapa y en
`ctx.check_cancelled()`; la reanudación reencola la primera etapa sin resultado.

## Alternativas consideradas

- Temporal / Prefect / Dagster: durabilidad y visibilidad excelentes, pero añaden un servicio
  más y acoplan el código a su SDK antes de conocer la forma real de los workflows.
- Un único job arq que ejecute las seis etapas: más simple, pero imposibilita reanudar por
  etapa y repartir etapas entre pools CPU/GPU (Fase 4).

## Consecuencias

Regeneración parcial y reanudación salen gratis de la idempotencia por etapa. Si en la Fase 4
se necesita un DAG no lineal o visibilidad avanzada, `pipeline.py` es el único punto a migrar a
un motor durable; las etapas (`stages/*.py`) no cambian.
