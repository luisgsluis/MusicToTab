# ADR-0007: Cola de trabajos con Redis + arq

- **Estado:** Aceptada
- **Fecha:** 2026-08-22
- **Decisión del plan:** D-12

## Contexto

El diseño deja abierta la tecnología de cola (Redis / RabbitMQ / NATS, §4). Para el MVP se
necesita: encolar desde FastAPI asíncrono, reintentos, resultados consultables y baja fricción
operativa.

## Decisión

Redis como broker y **arq** como framework de workers (asyncio-nativo, reintentos, resultados
con TTL, integración natural con FastAPI). Redis además ya cumple los papeles de caché, locks y
progreso previstos en el diseño.

## Alternativas consideradas

- Celery + RabbitMQ: más maduro pero más pesado de operar y síncrono por defecto.
- Dramatiq: bueno, pero arq encaja mejor con el stack asyncio.
- NATS: excelente para streaming, sobredimensionado para el MVP.

## Consecuencias

Un único Redis para cola/caché/locks en local. Si la orquestación DAG (Fase 1, D-06) exige un
motor durable, arq queda como transporte de tareas o se reemplaza tras la interfaz de encolado
(`api/queue.py`), que es el único punto de acoplamiento.
