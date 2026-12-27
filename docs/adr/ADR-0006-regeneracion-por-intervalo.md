# ADR-0006: Regeneración por intervalo como capacidad estructural

- **Estado:** Aceptada
- **Fecha:** 2026-08-22
- **Decisión del plan:** D-11

## Contexto

Corregir los compases 17–20 de la guitarra no debe repetir la separación de fuentes ni el
análisis global (§5.2, §17 del diseño).

## Decisión

Desde el inicio, cada etapa produce artefactos inmutables y versionados con dependencias
explícitas; la unidad regenerable es (pista, rango temporal, etapa).

## Alternativas consideradas

Añadir la regeneración parcial después del MVP: descartado — condiciona el modelo de datos y la
orquestación y sería una reescritura.

## Consecuencias

Claves de idempotencia por etapa (entrada, modelo, versión, parámetros) y segmentación estable;
algo más de complejidad inicial en el orquestador.
