# ADR-0012: Fallback estricto y capacidades observables

- **Estado:** Aceptada
- **Fecha:** 2026-08-23
- **Tareas:** IM-101…106

## Contexto

El selector ofrecía `quality` por defecto, pero las imágenes normales no instalaban el separador
neuronal ni Torch.
El registro degradaba silenciosamente a `fast`; además, la rama de reutilización declaraba
`effective_profile=quality` aunque hubiese usado HPSS. Esto hacía que UI, claves de idempotencia,
procedencia y expectativas del usuario pudieran discrepar.

## Decisión

1. `quality` es estricto por defecto. Si no está habilitado o no tiene dependencias y pesos
   precargados, el trabajo se rechaza con `quality_unavailable`/`model_unavailable`.
2. El downgrade solo se permite con `allow_fallback=true` en la petición. Se registran perfil
   solicitado, efectivo y motivo.
3. `MTT_QUALITY_PROFILE_ENABLED` es la declaración operativa de que el despliegue ha conectado un
   worker quality validado. El worker vuelve a comprobar dependencias, revisión y checksums.
4. `GET /v1/system/capabilities` y `/readyz` publican matriz de modelos, versión, revisión, checksum,
   dispositivo y limitaciones. La sonda del proceso se distingue de la configuración de despliegue
   porque API y worker pueden usar imágenes distintas.
5. Las claves de idempotencia, assets, resultados brutos, `ScoreVersion` y procedencia incluyen la
   identidad y parámetros efectivos. Un cambio de pesos/modelo no puede reutilizar un artefacto
   incompatible.
6. La imagen `Dockerfile.quality` descarga durante build el checkpoint fijado de BS-RoFormer,
   valida SHA-256 junto con Basic Pitch y arranca sin descargar pesos.
7. IM-501 separa `fast`, `quality` y publicación en colas/worker distintos; la decisión operativa
   CPU queda en ADR-0014.

## Consecuencias

- Una petición puede fallar antes, pero el fallo es honesto y accionable.
- El operador debe habilitar quality solo después del build/smoke correspondiente.
- El fallback explícito conserva compatibilidad, pero queda auditable.
- La capacidad agregada se publica mediante heartbeat con TTL y se cruza con la configuración de
  despliegue antes de admitir un trabajo `quality`.

## Rollback

Desactivar `MTT_QUALITY_PROFILE_ENABLED` y solicitar `fast`. No se debe restaurar el fallback
silencioso; para compatibilidad temporal, el cliente puede enviar `allow_fallback=true`.
