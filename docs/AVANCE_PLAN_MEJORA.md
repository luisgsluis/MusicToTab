# Avance de ejecución del plan de mejora

**Proyecto:** MusicToTab

**Fecha de corte:** 2026-08-27

**Rama de trabajo:** `codex/improvement-plan-execution`

**Documento rector:** [`PlanMejoraMusicToTab.html`](PlanMejoraMusicToTab.html)

**Informe de origen:** [`AnalisisCriticoMusicToTab.html`](AnalisisCriticoMusicToTab.html)

## Alcance vigente

El usuario ha fijado este desarrollo como **prueba muy preliminar**. Para el hito actual se aceptan
datos procedurales/sintéticos y medidas del equipo local; no se requieren corpus de terceros,
sesiones con músicos ni beta. La preparación y el despliegue preliminar Azure/GPU entran ahora en
alcance. Este ordenador conserva CPU y
todos sus cores. Esto no difiere G3/G4 por
completo: se ejecutan sus componentes técnicos con fixtures sintéticos y sólo quedan aplazadas las
validaciones que realmente dependen de audio/personas externas o de una entrega productiva.

## Resumen ejecutivo

La puerta **G0 — baseline gobernable** ha quedado completada localmente. El proyecto dispone de
un commit inicial recuperable, una etiqueta de auditoría, una rama de ejecución, tooling corregido,
una Definition of Done y un `PLAN.md` reconciliado con los hallazgos del informe. Los 7 errores de
mypy han sido corregidos, el lint obsoleto de Next se ha migrado a ESLint CLI y el build de
producción del frontend se ha validado en un directorio aislado. Además, se ha ejecutado el núcleo
de **G1**: fallback estricto, capacidades autoritativas por heartbeat, procedencia efectiva,
historial inmutable con restore/comparación A/B, sesión web HttpOnly/CSRF y hardening de arranque.
**G2 preliminar** dispone de contrato sin fuga entre splits, baselines sintéticos fast/quality,
ECE/Brier y umbral de revisión elegido por coste, con informes JSON/HTML versionados. El perfil
`quality` se ha cerrado para este
equipo como variante **CPU local**: lock sin CUDA/Triton, imagen reproducible, precarga offline,
SBOM y smoke real usando los 8 cores visibles con una sola tarea concurrente. También se practicó
el rollback Alembic `0005 → 0004 → 0005` y se fijó un presupuesto CPU sintético reproducible.

## Despliegue Azure — 26/08/2026

Se ha añadido el perfil cloud sin alterar Compose/local: Azure Blob con identidad administrada,
selección estricta CPU/CUDA para Torch y ONNX, imagen quality GPU, API/web para App Service y un
controlador HTTP que arranca/desasigna la VM. Los trabajos aceptan una VM fría y muestran solicitud,
asignación, boot y precarga de modelos (1–15 %) antes del progreso musical. PostgreSQL conserva el
estado y también implementa la cola Azure; una etapa huérfana se distingue de una inferencia activa
mediante el heartbeat. El apagado seguro exige cero demanda durante **cinco minutos** y repite la
comprobación antes de desasignar. La caída de API o base de datos nunca autoriza el apagado.
Todos los recursos están en `spaincentral` y el grupo `musictotab`; API y web responden por HTTPS,
el controlador ha demostrado la desasignación automática y la VM T4 dispone de Docker/NVIDIA.
Se añadió un Standard SSD persistente de 128 GB para imágenes y pesos tras detectar que 64 GB de
disco de sistema no bastaban para extraer las capas CUDA. El smoke de arranque en frío confirmó
MuScriptor y worker sanos, CUDA/Tesla T4 visible desde ambos contenedores y precarga completa en
442,7 s. Docker, containerd y el caché Hugging Face quedan en el disco persistente; se corrigieron
la propiedad non-root del caché y el alias DNS estable `muscriptor`. ADR-0016 y el runbook
`azure-code-readiness.md` documentan límites, rollback y configuración.

G3 y G4 se han reabierto de forma granular. Ya existen microtiming conservado en contrato/MIDI,
controles quality y detección conservadora de instrumento ausente; revisión de baja confianza con
aceptar/ignorar y progreso; telemetría anónima consentida; colas CPU separadas para fast, quality y
publicación; profundidad de cola; modelo de capacidad 1/5/20; ADR de escalado mínimo y runbook.
Un simulacro `pg_dump`/`pg_restore` recuperó el marcador con RPO 0 filas y RTO local 1,322 s.
La UI preliminar es ahora un workspace musical compacto de tres paneles: entrada/proceso, pistas
y cola de trabajos. El tipo se decide obligatoriamente al crear el proyecto, queda inmutable y no
existe modo heredado: **Separación de audio** y **Transcripción MIDI** son productos distintos. Un
proyecto de separación sólo muestra BS-RoFormer, mixer y pistas de audio. Un proyecto de
transcripción sólo muestra sus modos mono/multiinstrumento y pistas MIDI. La zona central ocupa
toda la altura útil. El mixer combina los seis stems, con transporte, seek, mute/solo, volumen,
waveform y espectro real; cada stem dispone además de exportación MP3 bajo demanda. MIDI mezcla
varias pistas y conserva piano-roll, tablatura, batería o partitura según instrumento. Se mantienen
fuera de la UI Exportaciones como apartado, Edición, Afinación y el editor; las descargas MIDI/PDF
siguen dentro del player.

La autenticación está **temporalmente desactivada para este prototipo local y el despliegue Azure
de pruebas**. La portada entra
directamente en Proyectos, `/login` redirige y no se muestra logout. La API no exige cookie, Bearer
ni CSRF y asigna las operaciones a `dev@example.com` para conservar propiedad e integridad
referencial. El bypass se controla con `MTT_AUTH_DISABLED`; Azure ejecuta la API como entorno
`test`, mientras el worker GPU conserva `production`. El validador sigue prohibiéndolo en producción
y el flujo HttpOnly/CSRF y sus tests no se han eliminado.

En lugar del visor de partitura, las pistas afinadas disponen ahora de un player de teclado de 88
teclas con piano-roll vertical descendente, mano izquierda azul, mano derecha verde, resaltado de
teclas activas y nombres de las notas que suenan. Las pistas de voz usan clarinete como timbre MIDI.
Reproduce con el mismo instrumento muestreado y timing absoluto. Permite velocidad normal o
dividida por 2, 3, 4 o 5; transposición entre −6 y +6 semitonos; pausa, reinicio y una barra continua
para situarse en cualquier momento de la canción. El arrastre pausa la programación de audio y, al
soltar, reanuda si estaba sonando. Un cambio durante la reproducción conserva la posición y reprograma las
notas con la nueva configuración. El transporte MIDI actual programa todas las pistas marcadas
sobre un único reloj WebAudio; activar o desactivar una durante la reproducción conserva la
posición, cancela la programación anterior y reconstruye la mezcla sin duplicar audio.

La vista heredada de teclado distingue además una sugerencia de mano izquierda (azul) y derecha (verde). La
asignación agrupa ataques cercanos como acordes y optimiza la secuencia completa penalizando
extensiones superiores a una octava, registros extremos, saltos grandes y divisiones inestables.
Las barras, las teclas activas y las notas que suenan comparten la misma asignación. Es una ayuda
orientativa para el estudio, no una digitación pianística certificada. El mismo player permite
descargar un MIDI con los ataques absolutos y un PDF vectorial A4 generado desde el MusicXML.

La transcripción ofrece dos rutas directas. **Mono instrumento** usa Basic Pitch ONNX especializado
para piano o guitarra sobre el audio normalizado, sin separar stems. **Multiinstrumento** usa
MuScriptor `medium` CPU, consume su stream, corrige `onset_delay` y crea una pista por cada grupo
detectado. MuScriptor sigue aislado del entorno BS-RoFormer/ONNX y sólo se habilita con `/health`
sano. Al regenerar se sustituyen únicamente los resultados del modo de transcripción seleccionado.
La separación, en cambio, ejecuta sólo `preprocess → separate`, sustituye los seis stems anteriores
y sus derivados experimentales y termina sin análisis, partitura ni MIDI. Las claves conservan
`generation_id` para impedir
reutilizar artefactos que una nueva generación haya retirado.

El runtime ya está operativo: el acceso gated fue aceptado, el checkpoint `medium` (1,23 GB) se
cargó en CPU y `/health` responde en el puerto 8222. El smoke directo detectó cinco notas de piano
en 11,626 s. Un segundo smoke atravesó API, MinIO, cola fast, las seis etapas y publicación: omitió
la separación, persistió una pista detectada con seis notas y descargó un MIDI válido; el pipeline
tardó 9,2 s para 4,8 s de audio procedural. El timbre sintético fue clasificado como guitarra
acústica, por lo que esta evidencia valida integración y selección multipista, no exactitud musical.

La revisión de la transcripción real destapó una deriva que no procedía del detector de notas: el
reproductor reemplazaba los ataques absolutos por posiciones de partitura calculadas con un único
tempo. En las 996 notas del piano, la desviación absoluta respecto al ataque detectado era de
0,440 s en mediana y 0,758 s en p95 incluso tras compensar la anacrusa. El reproductor y los MIDI
automáticos usan ahora tiempos/duraciones absolutos; el cursor interpola entre anclas
partitura↔ataque, por lo que comparte la interpretación real sin sacrificar la escritura
cuantizada. El análisis rítmico ya no usa una batería casi vacía: selecciona el primer stem
presente entre batería, piano, guitarra y bajo, y recurre a la mezcla sólo si ninguno supera los
umbrales de presencia.

También se añadió un perfil de legibilidad para piano/guitarra: descarta activaciones fugaces y
débiles y fusiona fragmentos del mismo tono aunque haya notas de acorde intermedias. La versión 3
del piano conserva 835 de las 996 notas brutas; el bajo monofónico queda fuera de este filtro para
evitar pérdida de líneas principales. Es una simplificación conservadora para el prototipo, no una
medida de exactitud sin referencia anotada.

La escucha del usuario rechazó tanto `htdemucs_6s` como el flujo especializado piano/voz. Este
último se ha eliminado: resolver una mezcla concreta mediante `piano = mezcla − voz` no satisface
un producto general y asigna al piano cualquier instrumento no vocal. El nuevo contrato `quality`
usa **BS-RoFormer-SW** y una inferencia genera siempre seis stems estéreo: voz, piano, bajo,
batería, guitarra y resto. Las casillas de instrumento sólo eligen qué partituras se transcriben.
La UI permite escuchar las seis salidas. El paquete, configuración y checkpoint están fijados por
checksum y el adaptador CPU usa los 8 cores con concurrencia uno. Un smoke real produjo las seis
salidas y reconstrucción numéricamente consistente. El E2E completo terminó sin fallback ni
retry: seis WAV estéreo, 996 notas de piano y partitura. En la mezcla piano/voz, el modelo concentró
64,7 % de energía en voz, 31,3 % en piano y 4,0 % en resto; bajo, batería y guitarra quedaron por
debajo de `3,4e-5` RMS. La reconstrucción exacta era sólo una señal técnica y se completó con la
escucha del usuario descrita a continuación.

El usuario ha aceptado auditivamente la separación de esta grabación como correcta. Esto cierra
IM-406 para el hito preliminar sobre el caso probado, pero no se extrapola a otros estilos o
mezclas mientras el corpus representativo siga fuera de alcance.

**Hito preliminar:** 25 tareas completadas dentro de su alcance, 9 parciales activas y 5 diferidas
por depender de validación externa/modelos seleccionados/beta.

**Hoja de ruta total:** 39 tareas. “Completada para el hito preliminar” no equivale a evidencia de
calidad musical o capacidad productiva; las brechas se mantienen visibles en cada tarea.

## Estado de puertas del alcance vigente

| Gate | Resultado exigido | Estado | Evidencia / brecha |
|---|---|---|---|
| G0-P · Baseline gobernable local | Git + checks verdes + estados honestos + DoD | 🟢 Completa | Commit/tag/rama recuperables, tooling y estados reconciliados. La protección de rama no aplica mientras no exista remoto. |
| G1-P · Integridad preliminar | Quality CPU reproducible, fallback explícito, historial, sesión, rollback y presupuesto local | 🟡 Parcial alto | Runtime local, lock/checksums, heartbeat, procedencia, sesión, rollback y presupuesto BS-RoFormer verificados. Dockerfile/preload se migraron, pero la imagen y el SBOM deben reconstruirse tras sustituir Demucs. |
| G2-P · Calidad técnica preliminar | Contrato, harness, baseline sintético y calibración reproducibles | 🟢 Completa | Baselines fast/quality de contrato versionados, estratos, ECE/Brier y umbrales por coste. Son pruebas sintéticas, no estimaciones de calidad musical real. |
| G3-P · Alpha técnica preliminar | Mejoras musicales y flujo de revisión verificables con fixtures | 🟡 En curso | Separación y transcripción desacopladas; seis stems BS-RoFormer, Basic Pitch mono instrumento y MuScriptor multiinstrumento cubiertos por contrato. Reproducción con timing absoluto y limpieza legible implementadas. Faltan tempo map/swing y validación en más audios. |
| G4-P · Operación técnica preliminar | Colas CPU, capacidad, restore, runbook y E2E sintético | 🟡 Parcial alto | Colas/worker separados, ADR, métricas, rollback y backup/restore probados. Cancelación en cola y durante MuScriptor verificada con purga física de Redis/temporales. Falta back-pressure y recalibrar el modelo de capacidad con el RTF real. |

## Tareas ejecutadas

| ID | Estado | Resultado y evidencia |
|---|---|---|
| IM-001 | ✅ Completada localmente | Se creó el baseline `08d181e`, el tag `audit-baseline`, se ignoraron artefactos y se abrió `codex/improvement-plan-execution`. Branch protection queda fuera de alcance mientras no exista remoto. |
| IM-002 | ✅ Completada | Corregidos 7 errores mypy; `next lint` sustituido por ESLint CLI; build aislado. Ruff, mypy, 123 tests, ESLint y Next build verdes. |
| IM-003 | ✅ Completada | `PLAN.md` actualizado a v2.0: fases y riesgos reabiertos, contradicciones documentadas y tareas enlazadas a IM. |
| IM-004 | ✅ Completada | Añadidos `.github/pull_request_template.md` y `docs/DEFINITION_OF_DONE.md` con aceptación, pruebas, seguridad, observabilidad y rollback. |
| IM-101 | ✅ Completada | ADR-0012: estricto por defecto; downgrade solo con `allow_fallback=true`. |
| IM-102 | 🟡 Parcial alto CPU/cloud | `uv.lock`, Dockerfile, precarga, tamaño y checksums se migraron a BS-RoFormer-SW; el runtime local validó checkpoint/config y E2E offline. Las imágenes Azure se construyeron en ACR y el smoke real confirmó CUDA/Tesla T4 desde worker y MuScriptor. Falta regenerar el SBOM del perfil local actualizado. |
| IM-103 | ✅ Completada | Cada worker publica en Redis un heartbeat con TTL y sonda autoritativa de dependencias, pesos, dispositivo y memoria. API, readiness y preflight sólo anuncian/aceptan `quality` con configuración habilitada y un worker vivo realmente listo. |
| IM-104 | ✅ Completada | Eliminado fallback silencioso; reutilización declara el perfil efectivo; matriz strict/fallback probada. |
| IM-105 | ✅ Completada | Perfil/modelo/pesos/dispositivo/parámetros efectivos incorporados a claves, assets, raw, `ScoreVersion` y `Provenance`. |
| IM-106 | ✅ Completada | UI hace preflight, deshabilita quality no disponible y muestra solicitado → efectivo, modelo, dispositivo y motivo. |
| IM-201 | ✅ Completada | ADR-0013 define snapshots inmutables, retención y restore. |
| IM-202 | ✅ Completada | Edición, re-transcripción y regeneración crean hijas; base/exportaciones se conservan; restore probado. |
| IM-203 | ✅ Completada técnicamente, UI retirada | El versionado, la comparación A/B y el restore continúan disponibles en backend y probados. Por decisión de producto se ha eliminado de momento la ruta y toda navegación web al editor. |
| IM-204 | ✅ Completada, bypass local activo | JWT de 60 min en cookie HttpOnly, double-submit CSRF, logout y SSE con cookie permanecen implementados y probados. Para las pruebas actuales `MTT_AUTH_DISABLED=True` omite temporalmente sesión/CSRF, usa un propietario técnico y está bloqueado por validación en producción. |
| IM-205 | ✅ Completada para hito preliminar | Imágenes fijadas/non-root, healthchecks, migración separada, validación de configuración y SBOM SPDX 2.2 de 208 paquetes. El script aislado verificó `0004 → 0003 → 0004` sin volumen persistente. El scan Docker Scout se reserva al gate de entrega porque puede compartir metadatos externamente. |
| IM-301 | ✅ Completada para hito preliminar | Schema/manifiesto con licencia, hashes, grupos sin fuga y taxonomía completa; se usa exclusivamente material sintético/CC0 conforme al alcance actual. |
| IM-302 | ✅ Completada | Una orden genera `evaluation.json` e `evaluation.html`: onset/pitch, duración, batería global/por clase, beat/downbeat, tempo, tablatura, separación, RTF/memoria, estratos y comparación contra baseline con umbral de regresión. Fixture sintético y tests verdes. |
| IM-303 | ✅ Completada para hito preliminar | Congelados informes JSON/HTML fast y quality sobre el contrato sintético, con métricas globales y por todos los estratos declarados. Se etiquetan expresamente como fixtures, no inferencia real. |
| IM-304 | ✅ Completada para hito preliminar | El harness calcula ECE, Brier, curva por bins y umbral de revisión que minimiza coste configurable (`false_accept=4`, `review=1`). Umbrales sintéticos: fast 0,72; quality 0,90. |
| IM-502 | ✅ Completada para hito CPU | BS-RoFormer y las sesiones ONNX se cachean y precalientan. El E2E registra 36 ventanas, 1.275,67 s de inferencia, ~3,47 GB máximos observados, 8 hilos configurados y ~5 cores efectivos. En proyectos de separación el progreso global ya no reparte porcentaje por etapas ni lo estima por tiempo: parte de 0 tras el preprocesado y usa exclusivamente ventanas completadas/total, muestra las ventanas restantes y sólo llega a 100 al terminar. Una reanudación reinicia el contador porque BS-RoFormer vuelve a calcular las ventanas. |
| IM-305 | ✅ Completada para hito preliminar | Endpoint consentido; desactivado por defecto. Persiste únicamente evento/valor/instrumento/perfil derivados, sin usuario, proyecto, audio, texto ni posición musical. Métricas Prometheus agregadas y controles de consentimiento en UI. |
| IM-401…403 | ⏸ Diferidas | Comparar detectores de tempo y batería neuronal sin audio representativo produciría evidencia ficticia. Se mantienen explícitamente fuera del hito. |
| IM-404 | 🟡 Parcial | El posprocesado de Basic Pitch para piano/guitarra aplica umbrales versionados de duración/confianza y fusiona fragmentos por tono. En la canción actual reduce 996 notas brutas a 835 sin afectar al bajo. Falta calibrarlo contra referencia anotada antes de afirmar una ganancia de exactitud. |
| IM-405 | 🟡 Parcial alto | La reproducción y el MIDI automático conservan ataques/duraciones absolutas y velocidad por nota. Basic Pitch mantiene su dinámica original; para MuScriptor 0.3, que no la emite, se estima desde el RMS de una ventana corta de la mezcla en cada ataque y se normaliza de forma robusta. Los tres players cancelan también el scheduler, ejecutan `all notes off` y silencian el canal al terminar, pausar o hacer seek para evitar notas residuales. La partitura sigue cuantizada y el cursor se sincroniza mediante anclas locales. Falta tempo map/swing por segmento y ampliar goldens. |
| IM-406 | 🟡 Ampliada para prueba preliminar | BS-RoFormer produce exactamente seis stems y asigna el residual sólo a `other`; no existe modo piano/voz. El antiguo desdoblado por posición estéreo se retiró por bleed y degradación. Sobre el stem `guitar` se ha añadido una operación independiente con Mel-Band RoFormer Lead/Rhythm que conserva la pista original y genera `lead_guitar` y `rhythm_guitar`; falta validación auditiva representativa y aclarar la licencia de los pesos antes de uso comercial. |
| IM-501 | ✅ Completada para CPU/cloud preliminar | Local quality conserva todos los cores y Azure usa tres colas persistidas por motor con concurrencia GPU uno. Las fases 0–7 están cerradas: imagen generalizada 2.0.0, runtime selectivo, Premium SSD v2 y 30/30 arranques fríos. Trabajo→inferencia p50/p95: separación 78,8/81,1 s, Basic Pitch 68,4/78,3 s y MuScriptor 78,8/98,8 s. La reutilización caliente Basic Pitch tarda 0,61 s. |
| IM-503 | 🟡 Parcial | Modelo determinista 1/5/20 derivado del benchmark procedural: p95 de cola para 20 fixtures 138,42 s, drenaje 153,80 s y 1.230,44 core-s. Falta una prueba de carga con duraciones representativas; no se inventa coste monetario del hardware local. |
| IM-504 | ✅ Completada para entorno preliminar | ADR-0014 mantiene Docker Compose/CPU local y ADR-0017 conserva la prueba retirada de West Europe. En Spain Central, API/web/controlador permanecen activos y la T4 se desasignó realmente 335,9 s tras terminar el job. No hubo `AllocationFailed`; la VM no tiene zona/PPG/reserva. El coste fijo cuantificado es ~60,50 USD/mes más variables y un job aislado de 176,9 s consume ~0,08–0,09 USD de GPU con toda la gracia. |
| IM-601 | ⏸ Diferida | Las sesiones con músicos no son necesarias en las pruebas muy preliminares actuales. |
| IM-602…604 | 🟡 Parciales, workspace DAW operativo | El tipo obligatorio e inmutable evita mezclar productos. Separación muestra sólo Audio Tracks, los seis stems de BS-RoFormer y exportación MP3 por stem; transcripción muestra sólo MIDI Tracks y permite Basic Pitch mono instrumento (piano/guitarra) o MuScriptor multiinstrumento. Audio conserva transporte, seek, mute/solo, volumen, waveforms y analizador. Transporte y analizador forman una cabecera fija y sólo la lista de pistas se desplaza. MIDI conserva mezcla multipista, velocidad ÷2…÷5, tono −6…+6 st, seek, vistas por instrumento y descargas MIDI/PDF. Falta una prueba automatizada de tolerancia audiovisual y verificar visualmente PDFs de varias extensiones. |
| IM-605 | 🟡 Parcial alto | La cola de baja confianza permite recorrer, aceptar/ignorar y terminar con progreso persistido localmente; las correcciones crean revisiones y la telemetría es opcional. Falta ordenar por impacto musical, no sólo por umbral. |
| IM-606 | 🟡 Parcial alto | El workspace adopta un sistema visual de software musical, tipografía compacta, jerarquía de paneles, estados, foco visible y adaptación responsive. Se corrigió la asignación condicional de filas: aunque no exista aviso, el workspace ocupa siempre la fila flexible y la barra de estado queda fijada al fondo en 24 px. El mixer separa una cabecera fija (transporte + analizador) de la lista de pistas, que es el único scroll interno. Continúan diálogos nativos y no se ha certificado WCAG 2.2 AA/E2E en todo el rango 390–1440 px. |
| IM-701 | 🟡 Parcial alto | La suite sintética cubre pipeline, edición, regeneración, MIDI/MusicXML y restore. El E2E BS-RoFormer completó seis stems y `live_muscriptor_smoke.py` cubre la ruta directa. Dos pruebas vivas de cancelación confirmaron purga de Redis, temporales y salida cooperativa: 0,031 s en cola y 0,719 s durante MuScriptor, manteniendo sano el daemon compartido. Falta back-pressure. |
| IM-702 | ✅ Completada para hito preliminar | Runbook CPU, rollback de esquema/modelo/despliegue y simulacro PostgreSQL. `pg_dump`/destrucción/`pg_restore`: marcador 1→1, RPO 0 filas y RTO 1,322 s. Falta practicar volúmenes/objetos en el host de una futura beta. |
| IM-703 | ⏸ Diferida | Beta con 8–12 músicos y go/no-go no aplica a las pruebas preliminares actuales. |

## Validación técnica acumulada

| Comprobación | Resultado | Observación |
|---|---|---|
| Mypy (73 archivos fuente) | ✅ 0 errores | Incluye cliente MuScriptor, selección rítmica, limpieza de notas, MIDI fiel y control/timeline GPU; antes del plan había 7 errores en notation-engine. |
| Ruff completo | ✅ Verde | Repositorio completo. |
| ESLint CLI | ✅ Verde | Sin avisos; ya no depende de `next lint`, retirado en Next moderno. |
| Next production build | ✅ Verde | Next 15.5.23; creación tipada, workspaces dedicados, mixer multistem, export MP3, mezcla MIDI, cuatro visualizaciones y modo sin autenticación pasan ESLint, tipos y build aislado. `/login` permanece como ruta reversible pero redirige a Proyectos mientras el bypass está activo. |
| Workspace único de audio | ✅ Contrato + pruebas | El proyecto ya no fija una operación: conserva un único original y ofrece separación y transcripción en el mismo workspace. La transcripción admite el original o cualquier stem vigente; no se permiten carreras entre generaciones. Una nueva separación sustituye sólo los stems y una nueva transcripción sustituye todo el MIDI, incluso al cambiar de motor. |
| QA UI en navegador | 🟡 Pendiente de smoke tras despliegue | Creación solicita únicamente título/audio. El workspace ofrece `SEPARAR` y `TRANSCRIBIR` (mono o multi), pestañas independientes de audio y transcripciones, selección de un stem como fuente MIDI y cambio automático a la pestaña del resultado terminado. Transporte y analizador permanecen inmóviles mientras el scroll se limita a la lista de pistas. |
| Progreso global de separación | ✅ Exacto por ventanas | El porcentaje visible se calcula como `(ventanas totales − restantes) / ventanas totales`; el heartbeat sólo mantiene viva la actividad y no puede adelantarlo. El detalle publica `ventana X/Y` y `N ventanas restantes`. Cubierto por pruebas del cálculo, del pipeline de dos etapas y del heartbeat sin estimación. |
| Desdoblado de guitarras | 🟡 Nueva prueba no espacial | El método espacial sigue retirado. Se incorpora `mbr_lead_rhythm_guitar_listra92`, entrenado para los roles Lead/Rhythm, como acción sobre el stem `guitar`; conserva el original, reemplaza sólo sus dos derivados y registra checkpoint, checksum y procedencia. Falta validación auditiva y licencia comercial explícita. |
| Cancelación y purga | ✅ Smoke real | Trabajo quality en cola: `CANCELLED` en 0,031 s y payload ARQ eliminado. Trabajo MuScriptor ya en `transcribe`: `CANCELLED` en 0,719 s, sin payload ni workdir residual y `/health` del daemon compartido siguió sano. Al reiniciar, el barrido eliminó dos temporales huérfanos antiguos; `data/work` quedó vacío. |
| Audio fijo por proyecto | ✅ Implementado y probado | La creación exige MP3/WAV/FLAC y sólo entra al workspace tras completar la subida; si falla, revierte el proyecto incompleto. El original queda fijo y los stems siguen su `parent_asset_id`. La API devuelve 409 ante una segunda subida, otro original o el borrado aislado del original. |
| Descarga MIDI desde el player | ✅ Smoke local | La revisión `9acd87c5-5328-495f-a32a-871a9dd1e194` generó mediante sesión/CSRF una exportación no cuantizada y la URL firmada devolvió HTTP 200, formato MIDI y 215 bytes. |
| Generación PDF vectorial | ✅ Smoke aislado | MusicXML mínimo → OSMD A4 → SVG → jsPDF/svg2pdf produjo una página PDF de 9.268 bytes sin errores de consola. Falta revisar visualmente la partitura real larga desde una sesión autenticada. |
| Integración MuScriptor directa | ✅ Runtime CPU y E2E verdes | Servicio oficial `medium` en 8222, parser SSE, corrección de `onset_delay`, agrupación por instrumento, omisión de separación, preflight y UI cubiertos. Smoke directo: 5 notas/11,626 s. E2E API/worker: 6 notas, MIDI válido y 9,2 s para 4,8 s de fixture. No mide calidad musical. |
| Dinámica MIDI MuScriptor | ✅ Implementada y focalizada | El adaptador calcula una velocidad MIDI 48–116 desde energía local por ataque, la persiste en eventos y exportaciones y publica diagnóstico min/max/mediana. Fixture con dos niveles prueba `quiet < loud`; 4 tests focalizados verdes. Las generaciones terminadas antes del despliegue deben regenerarse para incorporar el dato persistido. |
| Fin de reproducción MIDI | ✅ Corregido | `MidiStudioPlayer`, teclado alternativo y player de partitura cancelan callbacks aún programados, detienen todas las voces y ponen a cero la salida antes de restaurarla al siguiente play. ESLint verde y build aislado válido. |
| Ocupación vertical panorámica | ✅ Smoke real | Prueba same-origin a 1917×900 reprodujo el fallo: status bar `686→710` y 190 px sin usar. Tras fijar filas: workspace `100→876` (776 px) y status bar `876→900` (24 px), sin hueco inferior. |
| Pytest completo | ✅ 222 passed, 1 skipped; controlador 3 passed | Añade workspace de audio unificado, sustitución independiente de stems/MIDI, transcripción desde stems, VM fría, demanda/desasignación segura, cancelación, entrega idempotente y selección CPU/CUDA. El único skip es una prueba opcional condicionada por runtime. |
| Runtime quality local | ✅ Smoke CPU | `bs-roformer-infer` 0.1.5, Torch CPU y ONNX Runtime; checkpoint de 699.412.152 bytes y configuración verificados por SHA-256. Una inferencia produjo seis arrays estéreo. |
| Smoke BS-RoFormer | ✅ Completado | 8 hilos, ventana 294.400 muestras, overlap 0,25, 23,72 s de inferencia, seis stems, SNR de reconstrucción 160 dB y error RMS `7,24e-11`. Mide integración, no calidad auditiva. |
| E2E live seis stems | ✅ Completado | Job `9d8bf408-e574-4a53-927f-3b91f2a15e43`: 176,866 s, 36 ventanas, 1.275,67 s de inferencia y ~21 min 39 s E2E. Seis WAV estéreo/44,1 kHz, 996 notas, partitura/MIDI, cero fallback/retry. SNR 160 dB y error RMS `1,76e-10`. |
| Regeneración ritmo/legibilidad | ✅ Completada | Job `c6a1971c-ce60-4134-8882-e8905322f5d5`: reutilizó los seis stems, eligió `piano` frente a `drums` ausente, tempo 144,91 BPM, confianza de beat 0,952 y creó la revisión 3 con 835 notas (837 eventos). Cero fallback/retry. |
| Compose quality | ✅ Sintaxis válida | El override añade `worker-quality` sin sustituir `fast`; publicación usa su propio worker. Backend CPU, todos los cores disponibles y `max_jobs=1` en quality. |
| Imagen Docker quality CPU | 🟡 Revalidación pendiente | Dockerfile/lock/preload ya apuntan a BS-RoFormer, pero la imagen `sha256:02b509ca22ae…` correspondía a Demucs. No se atribuye al separador nuevo hasta repetir build + smoke offline. |
| SBOM | 🟡 Regeneración pendiente | El SPDX de 208 paquetes corresponde a la imagen anterior; `bs-roformer-infer` cambió el grafo de dependencias. |
| Rollback Alembic | ✅ Simulacro local | PostgreSQL efímero: `0005 (head) → 0004 → 0005 (head)`; contenedor eliminado y sin volumen persistente. |
| Backup/restore PostgreSQL | ✅ Simulacro local | `pg_dump` custom, destrucción de 11 objetos y `pg_restore`: marcador 1→1, RPO 0 filas, RTO 1,322 s. No mide volúmenes MinIO/Redis ni tamaño beta. |
| Presupuesto CPU preliminar | ✅ Rebaselined | Separación RTF 7,21; E2E RTF 7,34; pico observado ~3,47 GB, 8 hilos y ~5 cores efectivos. Son medidas de este host/audio, no un SLO. |
| Modelo de capacidad CPU | 🟡 Preliminar | Ráfagas 1/5/20 sobre el fixture versionado; cuantifica espera, drenaje y core-s. Es un modelo reproducible, no una prueba de carga productiva. |
| Azure API/web | ✅ Smoke HTTPS | `app-mtt-api-65tlvuvp` responde `200 {"status":"ok"}` y `app-mtt-web-65tlvuvp` responde 200 en Spain Central. |
| Azure GPU cold start | ✅ Fases 0–7 completadas | Treinta boots finales desde `deallocated`, diez por motor, sobre imagen 2.0.0. Trabajo→inferencia p50/p95: separación 78,8/81,1 s, Basic Pitch 68,4/78,3 s y MuScriptor 78,8/98,8 s. El objetivo 120/180 s queda superado; evidencia en `docs/FASE_7_VALIDACION_FINAL_GPU_AZURE.md`. |
| Azure escala a cero | ✅ Desasignación cronometrada | El controlador con identidad administrada dejó la VM `deallocated` 335,908 s después del último job: umbral de 300 s más reconciliación/desalojo. Una lectura fallida conserva la VM por seguridad. |
| Azure Container Apps West Europe | 🟡 Funcional, SLO no cumplido | Todos los recursos nuevos están realmente en `westeurope`; API y web responden 200, PostgreSQL/cola están ready y KEDA crea la réplica en el mismo segundo que la demanda. E2E `e008d36c-7bb9-4cf7-a5c2-906967761766`: seis stems, `device=cuda`, 3,73 s de inferencia y 358,05 s totales. |
| Arranque GPU serverless | ⛔ Prueba retirada | GPU/driver se asignaron en unos 2 s, pero la imagen v3 de 9,65 GB tardó 344,5 s hasta worker listo incluso con ACR Premium y artifact streaming. Los recursos de West Europe se eliminaron. La evidencia queda en `docs/evidence/containerapps-gpu-westeurope-smoke.json` para no repetir el experimento sin cambios materiales. |
| Scan de vulnerabilidades | ⏸ Diferido a entrega | Docker Scout requiere autorización explícita por posible envío de metadatos. No es requisito del prototipo preliminar y no se inventa un resultado. |
| Harness de evaluación | ✅ Baseline sintético | Genera JSON + HTML, estratos, regresiones, ECE/Brier y umbral por coste para fast/quality de contrato. No mide todavía calidad musical real. |

## Cambios de gobernanza y honestidad del estado

- Se retiró la afirmación global de que Fases 1 y 2 estaban completamente cerradas.
- Se reabrieron F1.13, F1.14, F1.18, F1.20, F2.3, F2.7, F2.8, F2.10, F2.11 y F2.15.
- Se reabrieron T2/T3 y los riesgos R-01, R-02 y R-07 con la brecha concreta.
- La evidencia histórica se conserva; una demo local ya no equivale a disponibilidad reproducible.
- Ninguna mejora de modelo se aceptará sin baseline, métricas por subgrupo y procedencia efectiva.

## Próximo trabajo técnico, sin corpus ni músicos

1. Probar por separado los dos modos de transcripción con audio real: piano/guitarra aislados para
   Basic Pitch y una mezcla para MuScriptor; revisar legibilidad y ritmo sin generalizar un caso.
2. Calibrar la limpieza de Basic Pitch por instrumento y la dinámica de MuScriptor contra fixtures
   anotados antes de atribuir una mejora de exactitud.
3. Con RTF E2E 7,34 medido, decidir si la ventana/overlap CPU actual es aceptable o si se
   compara un preset más rápido sobre fragmentos idénticos.
4. Diseñar el contrato de tempo map/compases y probarlo con fixtures de tempo variable, anacrusa y
   compás alternativo (IM-402); no elegir todavía un detector por supuesta mejora.
5. Completar swing/cuantización por segmento y goldens de microtiming (IM-405).
6. Añadir una prueba automatizada de reproducción que acote la desviación entre ataques MIDI,
   teclas activas y anclas del cursor, incluidos cambio de velocidad, transposición y seeking por slider;
   mantener el editor fuera de alcance (IM-602…604).
7. Unificar el E2E sintético subir → quality CPU → corregir → regenerar → exportar → restaurar y
   añadir back-pressure; la cancelación real ya está verificada (IM-701).

Siguen diferidos, por decisión de alcance: corpus/audio representativo, sesiones/beta con músicos,
comparación de mejoras de modelo, E2E musical Azure desde VM fría, scan externo de entrega y SLO de producción. G3/G4 ya no se
marcan como bloques enteros diferidos; sus brechas técnicas quedan activas y trazadas arriba.
