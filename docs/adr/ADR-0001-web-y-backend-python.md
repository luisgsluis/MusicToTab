# ADR-0001: Aplicación web con backend Python

- **Estado:** Aceptada
- **Fecha:** 2026-08-22
- **Decisión del plan:** D-01

## Contexto

El producto necesita un editor rico de notación sincronizado con audio y un backend con acceso
al ecosistema de ML/audio (§17 del documento de diseño).

## Decisión

Frontend React/Next.js; backend FastAPI (Python).

## Alternativas consideradas

Aplicación de escritorio: útil para privacidad local, pero más difícil de distribuir y actualizar.

## Consecuencias

Dos toolchains (Node y Python) en el monorepo; el procesamiento pesado vive en workers Python
donde están las librerías de audio y los modelos.
