# ADR-0009: Perfiles de modelos `fast` (CPU) y `quality`

- **Estado:** Aceptada · **Actualizada 2026-08-24** (separador de seis fuentes sustituido)
- **Fecha:** 2026-08-22
- **Decisiones del plan:** D-07 (separación), D-08 (análisis), D-13/D-14 (transcripción)

## Contexto

El diseño prevé perfiles «rápido» y «calidad» (§11.3) y modelos pequeños en local (§11.2). El
entorno de desarrollo no tiene GPU y la red hace costosa la descarga de Torch. Hacía falta una
canalización verificable que aproveche los cores disponibles sin arrastrar binarios CUDA.

## Decisión

Todos los modelos se seleccionan por perfil a través del registro de adaptadores:

| Función | `fast` (por defecto en local) | `quality` (implementado 2026-08-23) |
|---|---|---|
| Separación (D-07) | `hpss-fast`: HPSS de librosa + filtrado por bandas → vocals/drums/bass/other; sólo diagnóstico | **BS-RoFormer-SW** (torch): siempre vocals/piano/bass/drums/guitar/other |
| Rejilla (D-08) | `librosa-beat`: beat tracking, tempo por regresión, downbeat por energía grave, 4/4 asumido, tonalidad Krumhansl, afinación | igual (mejorable con madmom/BeatNet) |
| Bajo (D-13) | `pyin-bass`: pYIN + segmentación con onsets | **Basic Pitch** (neuronal, ONNX) |
| Batería (D-13) | `onset-bands-drums`: onsets por banda (kick/snare/hihat open-closed) | `onset-bands-drums` (percusión no cubierta por Basic Pitch) |
| Guitarra/Piano (D-14) | `cqt-poly`: multi-pitch por CQT (borrador) | **Basic Pitch** (neuronal, ONNX) sobre el stem dedicado de BS-RoFormer |

Desde ADR-0012, si `quality` no está disponible la petición falla por defecto. El registro solo
cae a `fast` cuando la petición autoriza expresamente `allow_fallback=true`, y registra perfil
solicitado, efectivo y motivo.

### Instalación e importante sobre Basic Pitch

- Separación local: `uv sync --group quality`. Torch se resuelve desde el índice oficial
  `pytorch-cpu`; paquete, configuración y checkpoint BS-RoFormer-SW quedan fijados y validados por
  checksum durante el build. El worker usa los cores asignados (`MTT_CPU_THREADS=0`) con un solo
  trabajo quality concurrente para evitar sobresuscripción.
- Transcripción: el paquete `basic-pitch` de PyPI fija `tensorflow<2.15.1`, **sin wheel para
  Python 3.12**. Por eso se usa **el modelo ONNX de Basic Pitch directamente con `onnxruntime`**
  (incluido en `packages/model-adapters/.../models/nmp.onnx`, ~226 KB), reimplementando el
  ventaneo y la creación de notas. Corre en CPU en segundos.

## Alternativas consideradas

`htdemucs_6s` se integró primero, pero la escucha fue deficiente y su documentación oficial
advierte que el piano experimental presenta sangrado y artefactos. `htdemucs_ft` con residual
piano/voz se descartó porque sólo resolvía un caso especial y no generaba las seis fuentes.
Mantener Torch CUDA tampoco aporta aceleración en el hardware actual. La variante GPU queda
aplazada hasta disponer de hardware y mediciones que la justifiquen.

## Consecuencias

La calidad musical del perfil `fast` es la de un placeholder (limitaciones en las model cards);
su valor es validar arquitectura, esquema, editor y exportaciones (§15.1). El perfil `quality`
(BS-RoFormer 6-stem + Basic Pitch) aborda directamente la mala calidad de piano y guitarra: separa el
piano/guitarra en su propio stem (antes iban mezclados en «other») y usa un transcriptor neuronal
en vez del CQT. La **evaluación comparativa cuantitativa** de ambos perfiles sigue siendo trabajo
de la Fase 4 (F4.1–F4.4), ahora con dos perfiles reales que comparar.
