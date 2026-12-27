# ADR-0014: Workers CPU separados y escalado mínimo

- **Estado:** Aceptada para el prototipo preliminar
- **Fecha:** 2026-08-23
- **Tareas:** IM-501, IM-503, IM-504

> ADR-0016 reabre la variante GPU para Azure. Esta decisión sigue gobernando el perfil local CPU.

## Contexto

El equipo no tiene GPU y el usuario ha pedido aplazar esa variante. `quality` sí debe poder usar
todos los cores sin bloquear trabajos rápidos ni publicación. No hay todavía demanda concurrente,
SLO validado con usuarios ni canciones representativas que justifiquen Kubernetes.

El benchmark procedural local midió 7,69 s para 2 s de audio (RTF 3,85), 1.209 MB de pico y ocho
cores. El modelo de ráfaga derivado documenta escenarios 1/5/20, pero no se considera una prueba
de carga real ni se extrapola a canciones de producción.

## Decisión

1. Usar tres colas ARQ: `mtt:queue:fast`, `mtt:queue:quality` y `mtt:queue:publish`.
2. Ejecutar `quality` en un worker CPU con todos los cores detectados y `max_jobs=1`; `fast` y
   publicación conservan workers independientes con concurrencia cuatro.
3. Exponer profundidad por cola en `/metrics` y nombre de cola en el heartbeat del worker.
4. Mantener Docker Compose como plataforma local. No introducir Kubernetes, autoscaling ni una
   cola GPU durante este hito.
5. Reabrir la decisión cuando una prueba representativa establezca SLO/p95, memoria y coste, o
   aparezca demanda concurrente. Entonces se compararán réplica CPU, VM gestionada y Kubernetes.

## Consecuencias

- Un trabajo `quality` no compite con cuatro inferencias pesadas dentro del mismo proceso.
- La publicación y los trabajos `fast` no quedan detrás del backlog `quality`.
- El backlog permanece en Redis ante reinicio del worker y su crecimiento es observable.
- No se declara capacidad de producción: el escenario de 20 fixtures es un modelo determinista.

## Rollback

Detener `worker-quality` y deshabilitar `MTT_QUALITY_PROFILE_ENABLED`. Los trabajos `fast` y de
publicación siguen en sus colas. Para volver al diseño anterior se requiere una migración explícita
de jobs en Redis; no se hará fallback silencioso.
