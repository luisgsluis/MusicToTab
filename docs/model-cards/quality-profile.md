# Model card — perfil `quality` CPU

El producto usa un único contrato de separación: cada ejecución `quality` genera siempre seis
fuentes estéreo de la misma inferencia: **voz, piano, bajo, batería, guitarra y resto**. La selección
de instrumentos de la interfaz decide qué partituras se transcriben, no qué stems se separan.

## BS-RoFormer-SW 6-stem — separación

- **Identidad:** `bs_roformer_sw_6s`; paquete `bs-roformer-infer==0.1.5`; checkpoint
  `BS-Rofo-SW-Fixed.ckpt` fijado por SHA-256
  `24e7d35ee9c64415673d3fd33e06a67cac2c103c5df6267ba1576459c775916e`.
- **Salidas:** `vocals`, `piano`, `bass`, `drums`, `guitar`, `other`, siempre presentes y a
  44,1 kHz. No existe un modo especial piano/voz.
- **Ejecución:** sólo CPU en este hito, con los cores asignados al worker y una separación
  concurrente. El adaptador usa ventanas de 294.400 muestras (6,67 s), overlap-add al 25 % e
  inferencia `torch.inference_mode()`.
- **Consistencia:** el modelo estima seis señales independientes. La pequeña diferencia entre la
  suma y la mezcla se añade exclusivamente a `other`; voz, piano, bajo, batería y guitarra no se
  alteran para forzar una suma exacta. Se registran RMS, proporción de energía, SNR de
  reconstrucción, tiempo y número de ventanas.
- **Reproducibilidad:** el paquete, configuración y checkpoint están fijados; ambos ficheros se
  verifican por checksum antes de anunciar la capacidad. El build precarga los pesos y el arranque
  no necesita red.
- **Rendimiento medido:** 176,866 s de audio, 36 ventanas, 1.275,67 s de inferencia y 21 min 39 s
  E2E (RTF 7,34) en el host de 8 cores. Se observaron ~5 cores efectivos y un pico aproximado de
  3,47 GB. La UI no promete un multiplicador fijo y muestra ventanas realmente terminadas.
- **Motivo del cambio:** `htdemucs_6s` se retiró del perfil activo. La documentación oficial de
  Demucs califica su fuente piano como experimental y advierte de sangrado y artefactos; el modo
  residual piano/voz tampoco cumplía el contrato general de seis fuentes.
- **Limitaciones:** la reconstrucción exacta detecta fallos de integración, pero no demuestra buena
  separación. Sin stems de referencia sólo cabe revisión auditiva preliminar. Un instrumento ausente
  puede conservar bleed de baja energía. La licencia del código del paquete es MIT, pero el
checkpoint comunitario no declara de forma suficientemente explícita una licencia propia; se
  limita a pruebas locales hasta aclararla antes de cualquier distribución.

## Mel-Band RoFormer Lead/Rhythm Guitar — separación opcional

- **Identidad:** `mel_band_roformer_lead_rhythm_guitar_listra92`; paquete
  `melband-roformer-infer==0.1.5`; checkpoint `mbr_lead_rhythm_guitar_listra92.ckpt` fijado por
  SHA-256 `9ec67484030a86f43b78ab23623257c0af5623cf11e81f92a5ae6bd3efbcf794`.
- **Entrada:** exclusivamente el stem agregado `guitar` generado por la separación de seis
  fuentes. No se ofrece sobre la mezcla original ni sobre otros instrumentos.
- **Salidas:** `lead_guitar`, predicha por el modelo, y `rhythm_guitar`, calculada como mezcla menos
  lead. La suma reconstruye exactamente la pista de guitarra de entrada.
- **Ejecución:** trabajo corto independiente `preprocess → separate`; conserva `guitar` y reemplaza
  sólo las dos pistas derivadas de una ejecución anterior. Cada salida puede reproducirse,
  descargarse en MP3 o enviarse posteriormente a MuScriptor.
- **Limitaciones:** los roles pueden intercambiarse o presentar sangrado cuando ambas guitarras
  alternan funciones o tocan material parecido. Los pesos son públicos, pero el repositorio de
  distribución no documenta una licencia del checkpoint; se limita a evaluación preliminar hasta
  obtener autorización explícita para cualquier uso comercial.

## Basic Pitch (Spotify, ICASSP 2022) vía ONNX — transcripción

- **Método:** red neuronal polifónica sobre el stem correspondiente; estima onset, frame y contour
  para 88 alturas. Se ejecuta directamente con `onnxruntime`, sin TensorFlow.
- **Aplicación:** bajo, guitarra y piano. La batería mantiene por ahora el detector multibanda;
  voz y resto no generan partitura.
- **Reproducibilidad:** modelo ONNX incluido y fijado por SHA-256
  `2c3c1d144bfa61ad236e92e169c13535c880469a12a047d4e73451f2c059a0ec`.
- **Notación legible:** piano y guitarra aplican un posprocesado versionado que elimina notas
  breves y débiles y fusiona fragmentos del mismo tono. El bajo conserva su limpieza monofónica
  independiente. Los tiempos absolutos sobrevivientes son la fuente de verdad para reproducción y
  MIDI; la cuantización sólo organiza la escritura.
- **Limitaciones:** no identifica instrumentos por sí mismo: la calidad de sus notas depende
  directamente del stem recibido. Puede perder notas en pasajes densos y no cubre percusión sin
  altura ni pitch-bends. Los umbrales de legibilidad no están calibrados contra referencia anotada.

## Verificación vigente

- Prueba de contrato: rechaza cualquier resultado que no contenga exactamente los seis nombres.
- Prueba de consistencia: sólo `other` recibe la corrección y la suma reconstruye la mezcla dentro
  de tolerancia numérica.
- Smoke real CPU: checkpoint cargado y seis arrays estéreo producidos; error RMS final
  `7,24e-11`, SNR de reconstrucción 160 dB y 23,72 s para una entrada de 2 s con padding de una
  ventana. Estos datos no son una puntuación de calidad auditiva.
- E2E real CPU: job `9d8bf408-e574-4a53-927f-3b91f2a15e43`, seis assets completos y 996 notas de
  piano. Bajo, batería y guitarra ausentes quedaron por debajo de `3,4e-5` RMS. Cada ventana futura
  actualiza el detalle y porcentaje de progreso de la etapa.
- Regeneración de partitura: job `c6a1971c-ce60-4134-8882-e8905322f5d5`, análisis rítmico sobre el
  piano presente (144,91 BPM; confianza 0,952) y revisión 3 con 835 notas. El usuario aceptó la
  separación de esta grabación.
- Pruebas de transcripción: acorde de Do mayor en piano, tríada grave de guitarra, bajo monofónico
  y silencio.

La aceptación de una grabación permite usar el checkpoint en estas pruebas preliminares; métricas
con referencias y más mezclas siguen siendo necesarias antes de generalizar el resultado.
