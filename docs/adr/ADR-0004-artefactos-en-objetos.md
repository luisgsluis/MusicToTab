# ADR-0004: Artefactos en almacenamiento de objetos

- **Estado:** Aceptada
- **Fecha:** 2026-08-22
- **Decisión del plan:** D-04

## Contexto

Audio original, stems, previews y exportaciones son ficheros grandes con ciclo de vida propio
(§4, §17 del diseño).

## Decisión

Los artefactos viven en almacenamiento S3-compatible (MinIO en local) con URLs firmadas y
políticas de lifecycle; PostgreSQL guarda solo metadatos y estado transaccional.

## Alternativas consideradas

Blobs en PostgreSQL: descartado (streaming, coste, backups).

## Consecuencias

La subida y descarga van directas al almacén con URLs firmadas; los workers acceden con
credenciales de mínimo privilegio.
