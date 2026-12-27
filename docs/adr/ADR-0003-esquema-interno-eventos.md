# ADR-0003: Esquema interno de eventos como fuente de verdad

- **Estado:** Aceptada
- **Fecha:** 2026-08-22
- **Decisión del plan:** D-03

## Contexto

La edición necesita confianza por evento, tiempo absoluto alineado con el audio y procedencia
del modelo; MusicXML no modela nada de eso (§8, §17 del diseño).

## Decisión

La fuente de verdad es un esquema propio de eventos musicales (paquete `mtt-music-schema`).
MusicXML y MIDI son formatos de exportación derivados.

## Alternativas consideradas

Usar MusicXML como base de datos operacional: descartado por acoplar edición, confianza y
regeneración a un formato de intercambio.

## Consecuencias

Hay que mantener conversores esquema→MusicXML/MIDI con golden tests; a cambio, la edición
parcial, el versionado y el cambio de modelos no rompen el editor.
