# ADR-0005: Modelos de ML tras adaptadores intercambiables

- **Estado:** Aceptada
- **Fecha:** 2026-08-22
- **Decisión del plan:** D-05

## Contexto

Los modelos de separación y transcripción evolucionan rápido y tienen licencias diversas;
acoplarse a uno es un riesgo (§6.4, §16 del diseño).

## Decisión

Toda inferencia pasa por una interfaz común (`TranscriptionModel`-Protocol) en
`packages/model-adapters`; cada adaptador traduce la salida bruta al esquema interno y registra
`model_name`/`model_version`.

## Alternativas consideradas

Integración directa con un modelo concreto: descartada por riesgo tecnológico y de licencia.

## Consecuencias

Permite A/B testing y combinación de modelos; añade una capa de traducción que hay que mantener
por adaptador.
