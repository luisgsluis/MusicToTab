# ADR-0015 — MuScriptor directo multipista en servicio CPU aislado

**Estado:** aceptada y verificada para el prototipo CPU  
**Fecha:** 2026-08-25

> ADR-0016 conserva este servicio aislado y el modo CPU local; el futuro worker Azure usará CUDA.

## Contexto

La canalización existente separa seis stems y después ejecuta un transcriptor por instrumento.
MuScriptor ofrece una ruta alternativa: recibe la mezcla y emite eventos de notas etiquetados por
instrumento, sin necesitar separación previa. Sus dependencias de Torch y sus pesos gated no deben
alterar el entorno reproducible del worker BS-RoFormer/ONNX.

El host no dispone de GPU. El usuario ha elegido `medium` (307 M parámetros) para priorizar calidad
frente a velocidad. El código de MuScriptor es MIT; sus pesos son CC BY-NC 4.0 y requieren aceptar
las condiciones de `MuScriptor/muscriptor-medium` y autenticar el host.

## Decisión

1. MuScriptor se ejecuta como servicio local oficial independiente en `127.0.0.1:8222`, con
   `--model medium --device cpu`. El monorepo sólo incorpora un cliente HTTP/SSE pequeño.
2. La petición declara `transcription_engine=muscriptor`. La etapa `separate` deja un resultado
   explícito `skipped/direct_transcription`; no crea stems ni finge un perfil quality.
3. `analyze` conserva el análisis de la mezcla normalizada. `transcribe` consume el stream
   estructurado, empareja `start/end`, resta el `onset_delay` oficial y agrupa por la taxonomía de
   instrumento de MuScriptor. La falta de confianza/velocity del modelo queda declarada: se usa
   velocidad MIDI neutra 80 y no se inventa confianza.
4. La API sólo encola este modo si está habilitado y `/health` responde. Un `503` por exclusión
   mutua del servidor es reintentable; no existe fallback silencioso a Basic Pitch.
5. El player ofrece un selector sobre las últimas versiones de todas las pistas. Cambiar la pista
   desmonta el reproductor anterior, detiene su audio y carga el timbre correspondiente.
6. `medium` es el único modelo soportado; CPU se mantiene para desarrollo local y CUDA para Azure.
   pruebas futuras, pero no se seleccionan automáticamente.

## Consecuencias

- Se evita el coste y los artefactos de separación cuando se busca una transcripción multipista
  directa.
- El servicio oficial sólo procesa una petición simultánea; el prototipo debe serializar o
  reintentar, y no puede prometer un SLO hasta medir RTF/RAM en este host.
- La ruta de seis stems continúa disponible cuando el usuario necesita escuchar/exportar fuentes
  separadas.
- No se distribuyen pesos dentro del repositorio o de la imagen. La licencia no comercial debe
  revisarse antes de cualquier uso comercial.
- Verificación local del 25-08-2026: el checkpoint `medium` quedó cargado, `/health` respondió y
  el E2E API → worker → MuScriptor → eventos/MIDI terminó en 9,2 s para un fixture de 4,8 s. Esta
  medida acredita la integración, no la precisión sobre música representativa.

## Rollback

Desactivar `MTT_MUSCRIPTOR_ENABLED`, detener el servicio del puerto 8222 y usar el motor de
separación. Las pistas/versiones ya creadas permanecen inmutables y exportables.
