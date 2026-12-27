# ADR-0002: Procesamiento asíncrono orientado a trabajos

- **Estado:** Aceptada
- **Fecha:** 2026-08-22
- **Decisión del plan:** D-02

## Contexto

Transcribir una canción completa tarda minutos y usa GPU; no puede vivir dentro de una petición
HTTP (§4, §10 del diseño).

## Decisión

La API crea trabajos; una cola los distribuye a workers especializados; el estado es consultable
y los trabajos se pueden reintentar y cancelar.

## Alternativas consideradas

Procesamiento síncrono: descartado para canciones completas.

## Consecuencias

Se necesita máquina de estados de trabajos, idempotencia por etapa y notificación de progreso
(SSE/WebSocket). El plano interactivo y el de procesamiento escalan por separado.
