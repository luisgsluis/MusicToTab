# Plan para una aplicación nativa Flutter con procesamiento local

**Fecha:** 30 de agosto de 2026  
**Estado:** propuesta para validación  
**Objetivo de producto:** trasladar MusicToTab a una aplicación instalable que funcione sin Azure y procese el audio íntegramente en el dispositivo.

## 1. Resumen ejecutivo

La propuesta es viable como arquitectura, pero no consiste en reescribir la interfaz web en Flutter y reutilizar sin cambios los procesos Python actuales. Flutter puede compartir la interfaz, navegación, dominio y persistencia entre plataformas; la reproducción, el DSP y la inferencia necesitan un núcleo nativo común y adaptadores de aceleración específicos.

Arquitectura recomendada:

```text
Flutter (interfaz adaptativa, estado y navegación)
                    │
             API Dart tipada
                    │
          dart:ffi + ABI C estable
                    │
┌────────────────── mtt_native (C++) ──────────────────┐
│ audio I/O · mezcla · FFT · Signalsmith · MIDI · jobs │
│ pre/postprocesado · ventanas · modelos · exportación │
└────────────────────────┬───────────────────────────────┘
                         │
       ┌─────────────────┴─────────────────┐
       │                                   │
 iOS: Core ML / Metal / ANE       Android: LiteRT / GPU / QNN
       │                                   │
       └──────── CPU/XNNPACK de reserva ───┘
```

Conclusiones críticas:

1. **La fase 0 es una prueba de viabilidad obligatoria.** BS-RoFormer, Mel-Band RoFormer y MuScriptor usan PyTorch/Python y pueden contener operaciones que no se exporten o no se aceleren correctamente en móvil.
2. **No habrá fallback a la nube.** Un dispositivo que no cumpla memoria, operadores o aceleración mostrará la función como no compatible, con un motivo comprensible.
3. **La aplicación será local y offline-first.** Proyecto, audio, stems, MIDI, modelos y trabajos residirán en el sandbox del dispositivo.
4. **Los modelos no deben incluirse todos en el binario.** Se descargarán bajo demanda, con reanudación, manifiesto versionado y verificación SHA-256.
5. **MuScriptor no puede sustentar hoy un producto de pago sin resolver su licencia.** El código es MIT, pero los pesos `medium` son CC-BY-NC 4.0 y su ficha los destina principalmente a investigación. Debe obtenerse una licencia comercial o sustituirse el modelo antes de lanzar una aplicación monetizada.
6. **También hay que aclarar las licencias de los separadores.** El checkpoint de Lead/Rhythm está marcado actualmente como `undocumented-upstream`; los derechos de distribución y uso comercial de todos los pesos serán un criterio de salida de la fase 0.

La recomendación es desarrollar primero para iOS y Android, pero mantener el núcleo C++ sin dependencias de Flutter para poder añadir macOS, Windows y Linux después. Flutter soporta esas plataformas, pero cada nuevo sistema necesitará su propio backend de inferencia y validación.

## 2. Alcance funcional

La primera versión nativa debe conservar estas capacidades de la aplicación actual:

### Proyectos

- Crear un proyecto desde un único MP3, WAV o FLAC de hasta cinco minutos.
- Conservar el audio original durante toda la vida del proyecto.
- Renombrar y borrar proyectos.
- Trabajar sin cuenta, servidor ni conexión una vez descargados los modelos.

### Separación

- Generar seis stems: voz, piano, bajo, batería, guitarra y resto.
- Dividir opcionalmente la pista de guitarra en lead y rhythm; al completar, sustituir la pista agregada.
- Repetir una separación sobrescribe de forma transaccional el conjunto anterior.
- Reproducir varias pistas perfectamente sincronizadas.
- Selección, mute, solo y volumen independiente por pista.
- Posicionamiento arbitrario, espectro en tiempo real y pitch entre −6 y +6 semitonos.
- Descargar/compartir cada stem en MP3 y exportar la mezcla seleccionada con sus volúmenes.

### Transcripción

- Transcribir una mezcla multiinstrumento.
- Transcribir un stem de audio, ejecutando el modelo multiinstrumento con condicionamiento al instrumento y publicando sólo la pista solicitada.
- Sustituir la pista MIDI del mismo instrumento al repetir la operación.
- Renombrar, reasignar instrumento y borrar pistas MIDI.
- Estimar velocidad de nota cuando el modelo no la produzca.
- Mantener la estabilización de identidades instrumentales entre bloques.

### Reproducción y representación MIDI

- Mezcla de varias pistas MIDI con mute, solo y selección.
- Velocidad de reproducción ÷2, ÷3, ÷4 y ÷5; transposición entre −6 y +6 semitonos.
- Piano roll vertical, colores de mano izquierda/derecha y teclado iluminado.
- Tablatura de guitarra y bajo, batería gráfica y partitura.
- Piano en dos pentagramas: clave de Sol para la derecha y clave de Fa para la izquierda.
- Descargar/compartir MIDI y PDF.
- `all notes off` al pausar, buscar, terminar, cambiar de proyecto o perder la sesión de audio.

### Trabajos

- Cola local, un único trabajo pesado a la vez y ejecución secuencial de los siguientes.
- Progreso real por ventanas/bloques, tiempo transcurrido, cancelación y limpieza física de temporales.
- Recuperación tras cierre o caída: reanudar desde el último checkpoint seguro o marcar el trabajo como interrumpido.

No se migrarán la autenticación, App Service, PostgreSQL, Redis, Blob Storage, VM GPU ni el controlador de encendido de Azure. Podrá añadirse posteriormente sincronización opcional, pero no formará parte del camino crítico ni recibirá audio sin consentimiento explícito.

## 3. Arquitectura propuesta

### 3.1 Capas Flutter

```text
apps/mobile/lib/
  app/              tema, navegación, localización, accesibilidad
  features/         projects, prepare, audio, midi, jobs, settings
  domain/           entidades y casos de uso sin Flutter
  data/             Drift, repositorios, archivos y preferencias
  native/           fachada Dart de mtt_native y mapeo de eventos
  shared_ui/        controles musicales adaptativos
```

- **Estado:** Riverpod o BLoC; elegir uno en la fase 1 y usarlo en toda la aplicación.
- **Navegación:** `go_router`, con rutas restaurables y deep links a proyecto/pista/trabajo.
- **Persistencia:** Drift/SQLite para metadatos, historial y cola; archivos grandes fuera de la base de datos.
- **Aislamiento:** Dart administra UI y orquestación; la inferencia y el audio de tiempo real no se ejecutan en el isolate principal.
- **Diseño:** una sola interfaz adaptativa. Teléfono conserva navegación inferior por tareas; tableta usa panel principal y drawers; escritorio puede recuperar las tres columnas.

### 3.2 Núcleo nativo común

Se creará `packages/native_core`, una biblioteca C++ con ABI C estrecha y estable:

```text
packages/native_core/
  include/mtt_native.h
  src/audio/        decode, resample, clock, mixer, render, export
  src/dsp/          FFT, levels, Signalsmith Stretch
  src/midi/         scheduler, synth, event store, all-notes-off
  src/models/       runtime interface, windows, pre/postprocessing
  src/jobs/         state machine, checkpoints, cancellation
  platforms/ios/    Core ML, Metal, AVAudioSession
  platforms/android/LiteRT, GPU/QNN, Oboe, foreground service
  tests/
```

Reglas de diseño:

- Identificadores opacos y funciones C; Dart nunca depende de tipos C++.
- Errores tipados, progreso monotónico y cancelación cooperativa.
- Ningún callback Dart en el hilo de audio. Se usarán colas lock-free/ring buffers y eventos entregados fuera del callback de tiempo real.
- Un reloj de transporte compartido para todas las pistas; no habrá un reproductor independiente por stem.
- El preprocesado y postprocesado musical será común entre plataformas para evitar resultados distintos en iPhone y Android.
- Los backends de inferencia implementarán el mismo contrato: `probe`, `load`, `warmup`, `runWindow`, `cancel` y `unload`.

Flutter recomienda `dart:ffi` y su plantilla `package_ffi` para enlazar código C; los canales de plataforma se reservarán para servicios del sistema que no puedan exponerse de esa forma.

### 3.3 Motor de audio

El reproductor debe ser una pieza nativa, no una suma de plugins Flutter independientes:

- Decodificación y normalización a un formato interno definido, inicialmente PCM flotante a 44,1 kHz.
- Mezclador multipista sample-accurate con ganancia, mute, solo, seek y export offline.
- Salida de baja latencia mediante Oboe/AAudio en Android y Audio Unit/AVAudioEngine en iOS.
- Signalsmith Stretch C++ para pitch sin alterar duración; el algoritmo ya es una biblioteca C++11 y evita introducir una segunda implementación.
- FFT y niveles calculados sobre la señal realmente enviada a salida.
- Render offline de stems y mezcla a WAV/FLAC; MP3 mediante un codec cuya licencia y configuración se aprueben en fase 0.
- Síntesis MIDI mediante un motor nativo y un SoundFont con licencia redistribuible. Clarinete/oboe para voz y presets coherentes para el resto.

### 3.4 Ejecución de modelos

No se fijará un único runtime antes de las pruebas. Se evaluará por modelo:

| Plataforma | Ruta preferida | Ruta alternativa |
|---|---|---|
| iOS | Core ML, con selección automática CPU/GPU/Neural Engine | ONNX Runtime Mobile/CoreML EP o CPU optimizada |
| Android genérico | LiteRT con GPU delegate | ONNX Runtime Mobile + NNAPI/XNNPACK |
| Android Qualcomm | LiteRT GPU o QNN si aporta una ventaja medible | backend genérico |

Core ML puede usar CPU, GPU y Neural Engine y permite descargar/compilar modelos dinámicamente. LiteRT dispone de API C/C++ y GPU delegate en Android. ONNX Runtime Mobile se mantiene como alternativa porque ejecuta ONNX en iOS y Android y permite recortar el runtime a los operadores usados.

Cada modelo se tratará como un producto independiente:

| Motor actual | Riesgo móvil principal | Estrategia de la prueba |
|---|---|---|
| BS-RoFormer 6 stems | checkpoint de 699.412.152 bytes, STFT/operaciones complejas y memoria intermedia | exportar FP32 y FP16; mover STFT/iSTFT a C++ si mejora compatibilidad; medir ventanas solapadas |
| Mel-Band RoFormer Lead/Rhythm | checkpoint de 337.073.664 bytes y licencia de pesos sin documentar | validar primero por ser más pequeño, usando audio de guitarra ya aislado |
| MuScriptor medium | ≈300 M parámetros F32, decodificación autoregresiva, memoria y licencia no comercial | exportar encoder/prefijo y decoder incremental con KV cache; comparar Core ML, LiteRT/ONNX; buscar sustituto/licencia comercial en paralelo |

No se cuantizará por defecto. El orden será FP32 de referencia, FP16 y, sólo si la calidad se conserva, INT8/INT4 selectivo. Los criterios de equivalencia serán musicales, no sólo numéricos.

### 3.5 Modelos descargables

El binario contendrá UI, núcleo y un fixture mínimo; los pesos se instalarán desde “Modelos locales”.

Cada paquete tendrá:

- nombre lógico, versión, plataforma, arquitectura y runtime;
- URL, tamaño, SHA-256, licencia y atribución;
- requisitos mínimos y operadores requeridos;
- versión del pre/postprocesado;
- descarga reanudable, espacio previo comprobado y publicación atómica;
- posibilidad de borrar o actualizar cada modelo sin borrar proyectos.

El manifiesto se firmará y la aplicación rechazará pesos incompletos o incompatibles. No se ejecutarán modelos arbitrarios aportados por una URL.

### 3.6 Datos y almacenamiento

Estructura propuesta:

```text
Application Support/
  music_to_tab.sqlite
  models/<engine>/<version>/
  projects/<project-id>/
    original/source.<ext>
    audio/<generation-id>/
    midi/<generation-id>/
    exports/
  jobs/<job-id>/checkpoint.json
Caches/
  previews/
  work/<job-id>/
```

- Original inmutable; resultados publicados por generación.
- La generación nueva se escribe en temporal y reemplaza la anterior sólo al completar.
- Borrar/cancelar purga temporales y conserva la última generación válida.
- Los stems se guardarán preferentemente en FLAC para reducir espacio sin perder calidad.
- Se exigirá espacio libre antes de empezar. Valor inicial prudente: 6 GB para instalar modelos y procesar una canción de cinco minutos; se recalibrará con medidas reales.
- Se ofrecerá “Exportar proyecto” a un paquete portable para copia de seguridad o migración entre dispositivos.

### 3.7 Ciclo de vida, batería y temperatura

- **Android:** trabajo pesado en foreground service de tipo `mediaProcessing`, con notificación, progreso y cancelación. Android aplica límites a estos servicios, por lo que se persistirán checkpoints aunque cinco minutos de audio deberían quedar muy por debajo del límite agregado.
- **iOS:** la primera versión exigirá mantener MusicToTab en primer plano durante la inferencia. `BGProcessingTask` lo decide el sistema y no garantiza un inicio inmediato; se podrá usar después de forma oportunista, nunca como requisito para completar un trabajo iniciado por el usuario.
- Mantener la pantalla activa será opcional durante un trabajo.
- Escuchar estado térmico, reducir concurrencia/ventana si es posible y pausar de forma segura ante temperatura crítica.
- Recomendar cargador para trabajos largos y mostrar una estimación antes de arrancar.
- Liberar pesos y buffers al terminar o cuando el sistema envíe presión de memoria.

## 4. Compatibilidad de dispositivos

La compatibilidad no se decidirá sólo por versión de sistema operativo. Al primer inicio se ejecutará una sonda local que mida:

- arquitectura ARM64;
- RAM utilizable y espacio libre;
- runtime y delegate disponibles;
- carga y warm-up de un submodelo pequeño;
- soporte real de todos los operadores;
- memoria pico estimada;
- estado térmico y batería.

La sonda producirá una matriz por función: `compatible`, `compatible pero lento` o `no compatible`, con explicación. No anunciará una aceleración sólo porque exista GPU/NPU.

Hipótesis inicial que debe validarse:

| Nivel | iOS | Android | Expectativa |
|---|---|---|---|
| Recomendado | A17 Pro o posterior, 8 GB | Snapdragon 8 Gen 3/Elite o Dimensity 9300/9400, 12 GB | todas las funciones locales |
| Mínimo candidato | A15/A16, 6 GB | Snapdragon 8 Gen 2, 8 GB | puede requerir ventanas menores y mayor tiempo |
| No soportado inicialmente | dispositivos fuera del benchmark o sin delegate compatible | ARM32, gama media/antigua o <8 GB | proyecto/reproducción posibles; modelos pesados desactivados |

Estas filas no serán promesas comerciales hasta terminar la fase 0. Flutter soporta actualmente Android 24+ e iOS 15+, pero eso no implica que los modelos de MusicToTab sean viables en todos esos dispositivos.

## 5. Presupuesto de rendimiento y calidad

Se comparará cada build móvil contra los resultados actuales de Azure/PyTorch usando exactamente el mismo corpus técnico autorizado.

### Métricas obligatorias

- RTF = segundos de proceso / segundos de audio.
- Tiempo de carga fría y warm-up del modelo.
- RAM pico y tamaño de temporales.
- batería consumida y nivel térmico.
- cancelación y tiempo hasta liberar memoria.
- separación: SI-SDR/SDR y revisión auditiva A/B.
- transcripción: onset/frame/offset F1, estabilidad de instrumento, notas espurias y legibilidad.
- audio: deriva entre stems, clics, underruns y calidad de pitch.

### Umbrales de entrada al producto

- Separación: pérdida máxima de 0,2 dB de SDR frente al pipeline FP32 actual en la mediana; ninguna degradación auditiva sistemática.
- Transcripción: pérdida máxima de 1 punto absoluto de F1 y sin reintroducir cambios espurios de instrumento entre bloques.
- Sincronización multipista: deriva inferior a una muestra dentro de un render offline y sin deriva audible durante cinco minutos.
- Pitch: cero cambio de duración y cero discontinuidades al seek/play/pause.
- Memoria: sin cierres por presión en todos los dispositivos declarados compatibles.
- Rendimiento recomendado: RTF ≤1 para separación y ≤1,5 para transcripción.
- Rendimiento mínimo: RTF ≤2 para separación y ≤3 para transcripción.
- Ningún trabajo de cinco minutos alcanza estado térmico crítico en la matriz recomendada.

Si MuScriptor medium no cumple memoria o velocidad, no se ocultará el problema mediante una espera indefinida: se sustituirá el modelo o se reducirá explícitamente el conjunto de dispositivos compatibles.

## 6. Plan por fases

### Fase 0 — Viabilidad técnica, legal y económica

**Duración estimada:** 3–5 semanas.  
**No construye todavía la aplicación final.**

Trabajo:

1. Congelar fixtures de 30 s, 60 s y 5 min para separación, Lead/Rhythm y transcripción.
2. Registrar outputs, métricas, memoria y tiempos de PyTorch/CUDA actuales como goldens.
3. Auditar licencias de código, pesos, SoundFont, Signalsmith y codecs.
4. Obtener permiso comercial para MuScriptor o seleccionar un reemplazo.
5. Intentar exportaciones ONNX/Core ML/LiteRT FP32 y FP16 de cada modelo.
6. Crear un ejecutable nativo sin Flutter que procese un fixture en iOS y Android.
7. Medir al menos dos iPhone y tres Android de distintos niveles.
8. Documentar operadores no soportados, particiones CPU/GPU/NPU y memoria pico.

**Gate A (go/no-go):** no avanzar a la migración total sin una ruta legal y una ejecución completa en dispositivo de cada función comprometida. Si falla un modelo, la salida de la fase debe nombrar el sustituto y el impacto de calidad.

### Fase 1 — Esqueleto Flutter y contrato nativo

**Duración:** 1–2 semanas.

- Crear `apps/mobile` con Flutter estable fijado por versión.
- Crear `package_ffi` para `mtt_native`, bindings generados y build iOS/Android.
- Definir la ABI, eventos, errores, capabilities y versionado.
- Añadir CI de Dart, Android, iOS y C++.
- Implementar tema, navegación adaptativa y accesibilidad base.
- Entregar una app que detecta el dispositivo y ejecuta un smoke nativo.

**Salida:** build instalable en ambos sistemas y compatibilidad del núcleo probada.

### Fase 2 — Proyectos, persistencia y cola local

**Duración:** 2–3 semanas.

- Drift/SQLite, repositorios y migraciones.
- Importación del audio al crear proyecto y límites de duración/tamaño.
- Máquina de estados local: queued, preparing, running, cancelling, completed, failed, interrupted.
- Checkpoints, limpieza y recuperación tras reinicio.
- Modelo de generaciones transaccionales para audio y MIDI.
- Biblioteca de proyectos y flujo móvil de creación.

**Salida:** proyecto completamente offline y trabajo simulado recuperable/cancelable.

### Fase 3 — Motor de audio y DSP

**Duración:** 3–4 semanas.

- Decode/resample, reloj, mezclador multipista y seek sample-accurate.
- Oboe/AAudio, iOS audio session y cambios de ruta (auriculares/Bluetooth).
- Mute/solo/selección/volumen y render offline.
- FFT/ecualizador real y medidores.
- Signalsmith Stretch C++ para pitch.
- Exportación WAV/FLAC/MP3 y compartir archivos.
- Pruebas de sincronía, underruns e interrupciones.

**Salida:** reproductor de stems local con paridad funcional y calidad medible.

### Fase 4 — Gestor de modelos y capabilities

**Duración:** 2 semanas.

- Manifiesto firmado y descargas reanudables verificadas.
- Instalación/borrado/actualización de modelos y cálculo de espacio.
- Sonda de hardware/runtime por función.
- Caché LRU de modelos y política de liberación por presión de memoria.
- UI de modelos locales, requisitos y licencias.

**Salida:** ninguna inferencia empieza si faltan pesos, espacio o compatibilidad.

### Fase 5 — Separación en seis stems

**Duración:** 3–5 semanas.

- Integrar BS-RoFormer convertido con pre/postprocesado C++.
- Ventanas, overlap-add, progreso basado en ventanas restantes y cancelación.
- Publicación atómica de seis stems.
- UI de audio adaptativa, acciones por pista y mezcla descargable.
- Comparativa de calidad y rendimiento con Azure.

**Gate B:** calidad y memoria dentro de umbral en la matriz mínima; si no, restringir dispositivos o sustituir modelo antes de continuar.

### Fase 6 — Separación Lead/Rhythm

**Duración:** 2–3 semanas.

- Ejecutar sólo sobre la pista de guitarra.
- Generar Lead/Rhythm y retirar la pista agregada al publicar.
- Mantener una generación anterior recuperable hasta completar.
- Medir contaminación cruzada y artefactos específicamente.

**Salida:** flujo completo desde canción a seis stems y luego dos guitarras.

### Fase 7 — Transcripción local

**Duración:** 4–7 semanas; es el mayor riesgo.

- Decoder incremental de MuScriptor medium o su sustituto.
- KV cache y chunks de 5 s sin recrear el modelo por bloque.
- Multiinstrumento desde mezcla y condicionada desde stem.
- Estabilización de instrumento entre bloques, ajuste a duración y velocidad por RMS.
- Sustitución por instrumento, cambio de nombre/asignación y borrado.
- Eventos, MIDI y persistencia local.
- Comparativa de calidad, memoria y consumo.

**Gate C:** licencia comercial resuelta, ningún cambio espurio sistemático de instrumento y tiempos dentro de presupuesto.

### Fase 8 — Laboratorio MIDI y partituras

**Duración:** 3–4 semanas.

- Sintetizador y scheduler común con all-notes-off robusto.
- Piano roll vertical, teclado iluminado y manos.
- Tablatura, batería realista y partitura adaptable.
- Transporte, velocidad, pitch y mezcla MIDI.
- Generación local de MIDI, MusicXML/PDF y hojas de compartir.
- Conservación de posición/selección al rotar o cambiar de vista.

**Salida:** paridad funcional con el estudio MIDI actual.

### Fase 9 — Resiliencia, rendimiento y UX adaptativa

**Duración:** 3–4 semanas.

- Android foreground service y checkpointing iOS.
- Respuesta a llamadas, auriculares, bloqueo, poca batería, almacenamiento y temperatura.
- Perfilado con Instruments/Perfetto; reducción de copias y buffers.
- Accesibilidad, objetivos táctiles, lectores de pantalla y movimiento reducido.
- Matriz 360 px–tablet–desktop Flutter.
- Export/import de proyecto y migraciones de esquema.

**Salida:** release candidate en dispositivos reales.

### Fase 10 — Beta y publicación

**Duración:** 2–3 semanas.

- TestFlight y Play closed testing.
- Validar tamaño de descarga, primera instalación de modelos y recuperación.
- Política de privacidad local, atribuciones y declaraciones de licencias.
- Crash reporting opcional sin audio, notas ni posiciones musicales.
- Manual de soporte y matriz pública de dispositivos.
- Publicación escalonada y rollback del manifiesto de modelos.

## 7. Estrategia de pruebas

| Capa | Pruebas |
|---|---|
| Dart/domain | unidades de casos de uso, reducers, repositorios y migraciones |
| Flutter | widget tests, golden tests por breakpoint, accesibilidad e `integration_test` |
| C++ | GoogleTest para audio, ventanas, mezcla, DSP, MIDI, cancelación y ABI |
| Modelos | fixtures compartidos Python/native y métricas de paridad |
| Audio | renders bit-exact cuando aplique, deriva, clics, clipping y pitch A/B |
| Dispositivo | memoria, energía, temperatura, llamadas, rutas de audio y background |
| E2E | importar → separar → mezclar/exportar → transcribir → reproducir/exportar |

Los fixtures musicales autorizados serán pequeños y versionables; los audios largos se almacenarán fuera del repositorio con hashes. Cada modelo tendrá un informe de compatibilidad por versión, porque una actualización de runtime puede cambiar particiones y rendimiento.

## 8. Riesgos y mitigaciones

| Riesgo | Impacto | Mitigación |
|---|---|---|
| Modelo no exportable o con operaciones en CPU | inviabilidad o extrema lentitud | prueba nativa fase 0, pre/postprocesado C++, runtime alternativo o modelo sustituto |
| MuScriptor CC-BY-NC | impide monetización | licencia comercial por escrito o reemplazo antes de Gate C |
| Pesos Lead/Rhythm sin licencia documentada | impide redistribución | trazabilidad y autorización antes de empaquetar/descargar |
| RAM pico/terminación iOS | pérdida de trabajo | FP16, ventanas, buffers reutilizados, checkpoints y matriz de dispositivos |
| Fragmentación Android | resultados y tiempos variables | capabilities reales, backend por familia y lista pública de compatibilidad |
| Temperatura/batería | throttling y mala experiencia | una inferencia a la vez, telemetría térmica local, pausa segura y estimación previa |
| Modelos y temporales ocupan varios GB | fallos tardíos | preflight de espacio, FLAC, limpieza y administración visible de modelos |
| Plugins de audio no sincronizan stems | deriva/clics | un motor nativo y un único reloj, no varios reproductores Flutter |
| iOS no garantiza trabajo prolongado en background | job suspendido | primer release en foreground, checkpoints y BGProcessing sólo oportunista |
| Divergencia del producto web | doble mantenimiento | congelar nuevas funciones web durante migración o definir contratos compartidos de fixtures/esquema |

## 9. Equipo y calendario

Estimación orientativa tras superar la fase 0:

- 1 desarrollador Flutter/producto.
- 1 desarrollador C++/audio móvil.
- 1 ingeniero ML móvil al menos durante fases 0, 5, 6 y 7.
- QA musical y pruebas de dispositivo parciales desde la fase 5.

Con dos personas a tiempo completo y apoyo ML parcial: **24–34 semanas** hasta beta privada. Con una sola persona, el calendario razonable supera los 10 meses. La horquilla depende casi por completo de la exportación de modelos y de la licencia/sustitución de MuScriptor.

No conviene fijar una fecha de lanzamiento antes del Gate A. Sí es razonable entregar al final de la fase 3 una app útil como reproductor/mezclador/pitch local, aunque la inferencia todavía esté en desarrollo.

## 10. Orden de decisión recomendado

1. Aprobar este alcance y el principio “sin nube”.
2. Ejecutar sólo la fase 0.
3. Decidir el conjunto mínimo de dispositivos y el modelo de transcripción legal/viable.
4. Aprobar la arquitectura final de runtimes con medidas, no por preferencia.
5. Construir fases 1–4.
6. Integrar y validar cada motor por separado mediante Gates B y C.
7. Completar la experiencia MIDI, resiliencia y beta.

## 11. Fuentes técnicas verificadas

- [Flutter: enlace con código nativo mediante `dart:ffi`](https://docs.flutter.dev/platform-integration/bind-native-code).
- [Flutter: plataformas de despliegue soportadas](https://docs.flutter.dev/reference/supported-platforms).
- [Apple Core ML: inferencia local y uso de CPU, GPU y Neural Engine](https://developer.apple.com/documentation/coreml).
- [Apple: estrategias de tareas en segundo plano](https://developer.apple.com/documentation/backgroundtasks/choosing-background-strategies-for-your-app).
- [Google: servicios Android para operaciones prolongadas](https://developer.android.com/develop/background-work/services).
- [Google: límites de foreground services de procesamiento multimedia](https://developer.android.com/develop/background-work/services/fgs/timeout).
- [ONNX Runtime Mobile para iOS y Android](https://onnxruntime.ai/docs/get-started/with-mobile.html).
- [MuScriptor medium: arquitectura, limitaciones y licencia de pesos](https://huggingface.co/MuScriptor/muscriptor-medium).
- [Signalsmith Stretch: biblioteca C++ de pitch/time](https://github.com/Signalsmith-Audio/signalsmith-stretch).

