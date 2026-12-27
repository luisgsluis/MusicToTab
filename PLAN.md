# Plan de desarrollo — Transcripción musical desde MP3

> Plan derivado de [MusicToTabDesign.html](MusicToTabDesign.html) (Documento de diseño técnico v1.0, 22-08-2026).
> Este documento es **vivo**: se actualiza marcando tareas y cambiando estados a medida que avanza el proyecto.

| Campo | Valor |
|---|---|
| Versión del plan | 3.5 |
| Última actualización | 2026-08-25 |
| Estado global | 🔵 G3-P/G4-P técnicos en curso; validación externa diferida |
| Fase actual | G0-P…G2-P cerrados; microtiming, colas CPU, revisión y restore ejecutados en G3-P/G4-P. |

---

## Cómo actualizar este plan

1. **Tareas**: cambiar `- [ ]` a `- [x]` al completar. Cada tarea tiene un ID estable (`F1.3`, `T2`…) para referenciarla en commits, PRs e issues.
2. **Estados de fase** (columna *Estado* del panel de progreso y cabecera de cada fase):
   - ⚪ No iniciada · 🔵 En curso · 🟢 Completada · 🔴 Bloqueada · ⏸️ Pausada
3. **Tareas parciales o bloqueadas**: añadir una nota indentada bajo la tarea con fecha, p. ej.
   `  - ⚠️ 2026-09-01: bloqueada por elección de modelo de separación (D-02).`
4. **Cambios de alcance**: no borrar tareas; tacharlas (`~~texto~~`) con motivo, o moverlas a la sección *Aplazado*. Registrar todo cambio relevante en el [Historial de cambios](#historial-de-cambios-del-plan).
5. **Riesgos y decisiones**: actualizar su columna *Estado* cuando se mitiguen o se resuelvan.
6. Actualizar la tabla de cabecera (fecha, estado global, fase actual) en cada revisión.

---

## Panel de progreso

| Fase | Objetivo | Estado | Progreso |
|---|---|---|---|
| [Fase 0 — Fundaciones](#fase-0--fundaciones-del-proyecto) | Repositorio, entorno local, CI, esqueleto de servicios | 🟢 Revalidada localmente | 12/12 |
| [Fase 1 — Canalización mínima](#fase-1--canalización-mínima) | Audio → stems o transcripción directa → pistas/MIDI | 🔵 Reabierta por auditoría | 22/25 confirmadas; MuScriptor operativo |
| [Fase 2 — Editor y MusicXML](#fase-2--editor-y-musicxml) | Editor sincronizado, partitura, regeneración parcial | 🔵 Reabierta por auditoría | 14/18 confirmadas |
| [Fase 3 — Guitarra y piano](#fase-3--guitarra-y-piano) | Tablatura con digitación, piano literal y arreglo | 🔵 Calidad pendiente de G1/G2 | 13/13 funcionales |
| [Fase 4 — Calidad y escala](#fase-4--calidad-y-escala) | Evaluación de modelos, calibración, autoescalado, colaboración | 🔵 Operación CPU preliminar | Colas/capacidad/restore listos; modelos reales diferidos |
| [Transversal](#trabajo-transversal-continuo) | Seguridad, observabilidad, pruebas, documentación | 🔵 Reabierta por auditoría | 11/14 confirmadas |

### Rebaseline de mejora (2026-08-23)

La auditoría de `docs/AnalisisCriticoMusicToTab.html` prevalece sobre las declaraciones históricas
de “completado” cuando el código no satisface el criterio. La ejecución detallada y su evidencia
se mantienen en [`docs/AVANCE_PLAN_MEJORA.md`](docs/AVANCE_PLAN_MEJORA.md).

| Gate / trabajo | Tareas IM | Estado verificable |
|---|---|---|
| G0-P Baseline gobernable | IM-001…004 | 🟢 Completado para repositorio local. Branch protection queda diferida hasta que exista remoto. |
| G1-P Integridad preliminar | IM-101…106, IM-201…205 | 🟢 Completado: quality CPU, heartbeat, comparador, hardening, SBOM, rollback local y presupuesto RTF/RAM sintético. Scan externo diferido a entrega. |
| G2-P Calidad técnica preliminar | IM-301…304 | 🟢 Completado: contrato sintético, harness, baselines fast/quality de fixture y calibración ECE/Brier por coste. No representa calidad musical real. |
| G3-P Música/UX técnica | IM-401…406, IM-601…606 | 🟡 Activa: separación aceptada en el caso real, timing absoluto, mixer multipista audio/MIDI, vistas instrumentales y limpieza legible implementados. Tempo map/swing y validación representativa siguen diferidos. |
| Ejecución y coste CPU | IM-501…504 | 🟢 IM-501/502/504 cerradas para prototipo CPU; IM-503 tiene modelo 1/5/20 y queda parcial hasta carga representativa. |
| G4-P Operación técnica | IM-701…703 | 🟡 Activa: E2E sintético parcial e IM-702 cerrado preliminarmente con runbook, rollback y backup/restore. Sólo la beta IM-703 está diferida. |

**Principio rector** (§1 y §15.1 del diseño): empezar por **bajo y batería** para validar la arquitectura asíncrona, la representación interna de eventos, el editor y las exportaciones antes de abordar la polifonía (piano) y la ambigüedad de digitación (guitarra).

---

## Fase 0 — Fundaciones del proyecto

**Estado:** 🟢 Completada (2026-08-22) · **Estimación orientativa:** 2–3 semanas
**Objetivo:** monorepo funcional con entorno local reproducible (Docker Compose), CI y los esqueletos de API, cola y worker, según la estructura del §18 del diseño.

### 0.1 Repositorio y tooling

- [x] **F0.1** Crear monorepo con la estructura del §18 (`apps/`, `services/`, `packages/`, `infrastructure/`, `tests/`, `docs/`) — raíz del repo: `c:\MyData\MusicToTab`.
- [x] **F0.2** Configurar tooling base: Python (uv workspace, ruff, mypy, pytest) para API/workers y TypeScript (npm, ESLint) para `apps/web`.
  - ℹ️ 2026-08-22: se usa npm (pnpm no está instalado en la máquina de desarrollo).
- [x] **F0.3** CI mínima (lint + tipos + tests + build de imágenes) en `.github/workflows/ci.yml`.
- [x] **F0.4** Plantilla de ADR en `docs/adr/` y ADR-0001…ADR-0007 con las decisiones del diseño y D-12.

### 0.2 Entorno local

- [x] **F0.5** `docker-compose.yml` de desarrollo: PostgreSQL 16, Redis 7, MinIO, API y worker (sintaxis validada con `docker compose config`).
- [x] **F0.6** Migraciones Alembic (`infrastructure/migrations/`, revisión 0001: users) y seed de desarrollo (`seed_dev.py`, dev@example.com).
- [x] **F0.7** Scripts de arranque documentados (README + Makefile) y verificación de que todo levanta en limpio.
  - ✅ 2026-08-22: verificado en vivo — `docker compose up` (db/redis/minio sanos), migraciones 0001–0002 sobre PostgreSQL, seed, `/readyz` OK, y trabajo `ping` API → Redis → worker con `trace_id` propagado en el log JSON del worker.
  - ℹ️ Docker Desktop requirió desregistrar distribuciones WSL huérfanas (`docker-desktop`, `docker-desktop-data`) que apuntaban a un vhdx inexistente.

### 0.3 Esqueletos de servicios

- [x] **F0.8** `apps/api`: FastAPI con `/healthz`, `/readyz`, auth JWT (register/login/me) y routers `/v1`. Tests en verde.
- [x] **F0.9** Cola elegida: **Redis + arq** (decisión D-12, ADR-0007). Worker `worker-preprocess` con tarea dummy `ping` y endpoints de encolado/estado.
  - ℹ️ 2026-08-22: el worker de la Fase 1 es `services/orchestrator` (tarea `ping` incluida); `worker-preprocess` queda como README.
- [x] **F0.10** `packages/music-schema`: modelos Pydantic del esquema de eventos (§8.2) con validadores por tipo; el ejemplo del diseño valida tal cual (test).
- [x] **F0.11** `apps/web`: Next.js 15 con login/registro, layout base y página de proyectos vacía protegida por token.
- [x] **F0.12** Logging estructurado JSON (`packages/observability`) con `trace_id` propagado API → cola → worker; cabecera `X-Trace-Id` verificada por test.

**Criterio de salida de fase:** un desarrollador clona el repo, levanta el entorno con un comando, y una petición a la API encola una tarea que un worker ejecuta y registra con trazas.

---

## Fase 1 — Canalización mínima

**Estado:** 🟢 Completada (2026-08-22) · **Estimación orientativa:** 6–9 semanas
**Verificación:** 49 tests (unitarios, máquina de estados, API, E2E con canción sintética) + prueba de humo `tests/integration/live_smoke.py` contra PostgreSQL/Redis/MinIO. Perfil de modelos `fast` (CPU) — ver ADR-0009 y `docs/model-cards/fast-profile.md`.
**Objetivo (§15, Fase 1 del diseño):** subir audio, normalizarlo, separar 4 stems, detectar tempo, transcribir bajo y batería básica, almacenar eventos y exportar MIDI. Todo asíncrono, con estado consultable y reanudable.

### 1.1 Ingesta y almacenamiento de audio

- [x] **F1.1** Modelo de datos: entidades `Project`, `AudioAsset`, `ProcessingJob` (§8.1) con migraciones.
- [x] **F1.2** Endpoints `POST /v1/projects` y `POST /v1/projects/{id}/uploads` con URL firmada de subida directa a objetos (§9.1, §13.1).
- [x] **F1.3** Validación de audio: MIME real, tamaño, duración, canales; hash para deduplicación (§5.1). Formatos: MP3, WAV, FLAC.
- [x] **F1.4** Worker de preproceso (CPU): decodificación PCM con FFmpeg, resampleo uniforme, normalización de loudness, análisis de calidad.
  - ℹ️ Sin FFmpeg: decodificación con `libsndfile` (MP3/WAV/FLAC) y loudness con `pyloudnorm` (−14 LUFS). Preview en OGG Vorbis.
- [x] **F1.5** Generación de forma de onda y preview comprimido para el frontend.

### 1.2 Orquestación asíncrona

- [x] **F1.6** Máquina de estados de trabajo: `CREATED → QUEUED → RUNNING → REVIEWABLE → COMPLETED` + `RETRYING / FAILED / CANCELLED` (§10).
- [x] **F1.7** Orquestador (motor de workflows o cola + máquina de estados — decisión D-06): DAG de etapas `preprocess → separate → analyze → transcribe → postprocess → publish`, con checkpoints por etapa.
  - ✅ D-06 decidida: arq + máquina de estados propia ([ADR-0008](docs/adr/ADR-0008-orquestacion-cola-y-maquina-de-estados.md)). Un solo worker ejecuta las seis etapas (`services/orchestrator`).
- [x] **F1.8** Idempotencia: clave de idempotencia en la API y clave por etapa derivada de (artefacto de entrada, modelo, versión, parámetros); reutilización de artefactos válidos (§10.1).
- [x] **F1.9** Política de reintentos: exponencial para errores transitorios; reprogramación con menor segmentación ante OOM de GPU; fallo no recuperable con diagnóstico para audio corrupto (§10.2).
- [x] **F1.10** Cancelación de trabajos y reanudación desde el último artefacto válido (§3.2 Recuperación).
- [x] **F1.11** Endpoints `POST /v1/projects/{id}/transcriptions`, `GET /v1/jobs/{id}` y progreso por SSE en `GET /v1/jobs/{id}/events` (§9).

### 1.3 Separación y análisis musical

- [x] **F1.12** Evaluar y elegir el contrato de separación; documentar licencia y versión.
  - ✅ D-07 revisada: `hpss-fast` queda como diagnóstico y BS-RoFormer-SW es el perfil `quality` CPU. Genera siempre voz, piano, bajo, batería, guitarra y resto. Paquete/configuración/checkpoint están fijados; falta aclarar la licencia específica del checkpoint antes de distribuirlo. [ADR-0009](docs/adr/ADR-0009-perfiles-de-modelos-fast-y-quality.md).
- [ ] **F1.13** Worker de separación (GPU) tras la interfaz de adaptador; guardar stems como `AudioAsset` versionados con métricas de energía por stem (§5.1).
  - ℹ️ `quality` se ejecuta en CPU con BS-RoFormer-SW, un trabajo concurrente y todos los cores asignados. El pool GPU se aplaza por decisión del usuario.
  - 🟡 2026-08-25: E2E de seis stems medido con RTF 7,34; falta reconstruir la imagen/SBOM del separador nuevo y no se define aún un SLO.
- [ ] **F1.14** Worker de análisis: beat tracking, downbeats, tempo local, compás; tonalidad y afinación global (§5.1). Elegir librería/modelo — decisión D-08.
  - ✅ D-08 decidida: librosa. Limitación documentada: compás fijo 4/4, sin cambios de tempo/compás (model card).
  - ⚠️ 2026-08-23: reabierta como IM-401/402; el comportamiento actual es global, no tempo local ni compás variable.
- [x] **F1.15** Persistir la rejilla musical como eventos (`tempo`, `time_signature`) en el esquema interno.

### 1.4 Transcripción de bajo y batería

- [x] **F1.16** Interfaz `TranscriptionModel` (Protocol del §6.4) en `packages/model-adapters`, con registro de `model_name`/`model_version` y salida bruta normalizada.
- [x] **F1.17** Adaptador de transcripción de **bajo** (monofónico) sobre el stem de bajo, con filtrado de contaminación del bombo (§7.3); eventos en tiempo absoluto con confianza (onset, pitch, duración).
  - ℹ️ Contaminación del bombo mitigada por el filtrado de la separación (< 220 Hz) y el puente de tramas de pYIN; sin modelo específico.
- [ ] **F1.18** Adaptador de transcripción de **batería**: clases mínimas bombo, caja, charles cerrado/abierto, toms, platos (§7.4); confianza por golpe.
  - ⚠️ Perfil `fast` detecta kick, snare, hihat_closed y hihat_open; **toms y platos** requieren el perfil `quality` (D-13 parcial; esquema y MIDI ya los contemplan).
  - ⚠️ 2026-08-23: reabierta como IM-403; `quality` todavía usa la misma heurística para batería.
- [x] **F1.19** Posprocesado común: eliminación de duplicados, solapamientos y notas espurias; alineación a rejilla con tolerancia adaptativa (§5.1, §6.5).
- [x] **F1.20** Persistencia de `Track`, `ScoreVersion` (inmutable) y `MusicalEvent` con procedencia completa: modelo, versión, asset origen, parámetros (§8).
  - ✅ 2026-08-23: IM-105/201/202 corrigen la brecha: perfil/pesos/dispositivo/parámetros efectivos en procedencia y claves; edición/posproceso crean snapshots hijos y conservan anteriores (ADR-0012/0013).

### 1.5 Exportación y cierre de fase

- [x] **F1.21** Worker de exportación **MIDI** desde el esquema interno; entidad `Export` con checksum (§8.1).
- [x] **F1.22** UI mínima: crear proyecto, subir audio, lanzar transcripción, ver progreso en vivo, escuchar stems, descargar MIDI.
  - ℹ️ Páginas `/projects` y `/projects/[id]`: subida por URL firmada, selección de instrumentos, progreso SSE, cancelar/reanudar, reproductores de stems, pistas/versiones y descargas MIDI.
- [x] **F1.23** Test de integración end-to-end con fragmento de audio corto: subida → stems → eventos → MIDI (§18.1).
  - ✅ `tests/integration/test_pipeline_e2e.py` (SQLite + almacén local, sin Docker) y `live_smoke.py` (despliegue real).
- [x] **F1.24** Pruebas de fallo: reintento, cancelación, pérdida de worker, duplicación de mensajes (§18.1).
  - ✅ `services/orchestrator/tests/test_pipeline.py`: reintento con backoff, agotamiento, error no recuperable, OOM con reducción de segmento, cancelación, mensaje duplicado, trabajo terminal, reutilización idempotente y reanudación tras pérdida de worker.
  - ✅ 2026-08-25: Cancelar retira además el payload ARQ y su entrada de las tres colas; dos pruebas vivas confirmaron `CANCELLED` en 0,031 s para un trabajo en cola y en 0,719 s durante MuScriptor, sin temporales ni payload activo. El arranque de workers purga workdirs huérfanos mediante marcador PID.
- [x] **F1.25** Motor directo multipista MuScriptor como alternativa a la separación.
  - ✅ La UI filtra audio y MIDI por motor: BS-RoFormer muestra mezcla + seis stems y, si se
    solicita, dos guitarras derivadas; MuScriptor muestra la mezcla fuente, cero stems y sólo sus
    pistas detectadas. Una generación completa nueva reemplaza assets, eventos, versiones y
    exportaciones anteriores de su mismo motor sin tocar el otro.
  - ✅ 2026-08-25: contrato/API, preflight, salto explícito de separación, cliente SSE con
    corrección de `onset_delay`, persistencia por instrumento, selector de pista, timbres GM y
    pruebas sintéticas implementados (ADR-0015). `medium` está cargado en CPU y el smoke local
    API → worker → servicio → pista/eventos → MIDI terminó en 9,2 s para 4,8 s de audio procedural.

**Criterio de salida de fase:** un usuario sube una canción y obtiene stems + eventos de bajo y batería persistidos con confianza y procedencia, exportables a MIDI que se abre en un editor externo; el trabajo sobrevive a errores recuperables.

---

## Fase 2 — Editor y MusicXML

**Estado:** 🟢 Completada (2026-08-22) · **Estimación orientativa:** 6–8 semanas
**Verificación:** 67 tests (motor de notación con ticks enteros, MusicXML, edición optimista, regeneración, E2E) + verificación en vivo sobre canción real (Toto, 4 min → MusicXML de 95 compases válido; regeneración de intervalo 10-20s → revisión fusionada). Decididas D-09 (visor OSMD, [ADR-0010](docs/adr/ADR-0010-visor-de-partitura-osmd.md)) y D-10 (PDF, [ADR-0011](docs/adr/ADR-0011-exportacion-pdf-verovio.md)).
**Objetivo (§15, Fase 2):** editor sincronizado con el audio, cuantización configurable, partitura de bajo y batería, revisión por confianza, historial y exportación MusicXML. Incluye la regeneración parcial como capacidad estructural (D-11).

### 2.1 Motor de notación

- [x] **F2.1** Cuantización rítmica con tolerancia por tempo y densidad; inferencia de silencios, ligaduras, tresillos y síncopas (§6.5).
  - ✅ `adaptive_subdivisions`: a tempos ≥150 BPM evita la rejilla de semicorcheas (síncopas espurias). Ligaduras en barras y silencios por construcción.
- [x] **F2.2** Separación de voces, elección de clave, particionado en compases y validación de duración por compás.
  - ✅ `measures.py` en **ticks enteros** (24/negra): voces greedy, clave por instrumento, compases que suman exacto (validado). Corrige el bug de deriva de coma flotante hallado con audio real.
- [ ] **F2.3** Mapeo de batería a voces y posiciones de pentagrama (§7.4); opción de conservar microtiming por clase.
  - ✅ `drum_notation.py`: bombo voz 2/plica abajo, resto voz 1/plica arriba, cabezas en X para charles/platos, clave de percusión.
  - 🟡 2026-08-23: IM-405 ya conserva offsets de notas/golpes y los aplica al MIDI; faltan swing/segmentos y goldens por clase.
- [x] **F2.4** Conversión esquema interno → **MusicXML**; golden tests de MusicXML y MIDI (§18.1).
  - ✅ `musicxml.py` (MusicXML 3.1 partwise): clave de Fa/Sol/percusión, tablatura opcional, coloreado por confianza, transposición de octava. Verificado en canción real (95 compases, bien formado con lxml).
- [x] **F2.5** Pruebas de compatibilidad de exportación con editores externos (MuseScore y al menos otro) (§12.2, §18.1).
  - ✅ Validación automática con lxml (estructura) y Verovio cuando está disponible; verificación manual en MuseScore/Finale documentada como checklist de release (`tests/export-compatibility/README.md`). Verovio no tiene wheel para Python 3.12/Windows.

### 2.2 Editor sincronizado

- [x] **F2.6** Visor de partitura/tablatura en el frontend (elegir librería de render: OSMD, VexFlow… — decisión D-09).
  - ✅ D-09: OpenSheetMusicDisplay (ADR-0010). Página `/projects/[id]/editor/[trackId]` renderiza el MusicXML del endpoint `/musicxml`.
- [ ] **F2.7** Reproducción sincronizada: audio original o stems, cursor sobre la partitura, solo/mute, metrónomo, velocidad variable, bucles A/B (§6.1).
  - ✅ 2026-08-25: el workspace DAW incorpora mixer de audio para mezcla + seis stems con selección
    múltiple, mute, solo, volumen, seek continuo, forma de onda y analizador. Cuando existen dos
    guitarras derivadas activa éstas o el agregado según confianza, sin duplicar la señal. El laboratorio MIDI
    mezcla varias pistas con un transporte común, velocidad ÷2…÷5, transposición −6…+6 y seek.
    Cada pista conserva descargas MIDI/PDF y puede alternar piano-roll, tablatura, batería o
    partitura; los valores iniciales dependen del instrumento.
  - ✅ Reproductor con selección de fuente (mezcla/stems), velocidad variable (0,5–1,5×), bucle A/B, metrónomo (WebAudio) y cursor sobre la partitura.
  - ⚠️ 2026-08-25: reabierta como IM-602/604; falta automatizar la medición de tolerancia entre
    audio programado, eventos activos y cursor. Metrónomo y bucle A/B pertenecían al editor retirado
    y no se han trasladado al workspace vigente.
- [ ] **F2.8** Edición de eventos: altura, duración, posición, borrado e inserción; selección múltiple y corrección por compás.
  - ✅ Editar altura (±½), duración (valores estándar), borrar e insertar. Selección múltiple queda como mejora futura.
  - ⚠️ 2026-08-23: reabierta como IM-603; faltan mover onset, velocidad y selección múltiple completa.
- [x] **F2.9** Edición optimista con `base_revision`: `PATCH /v1/score-versions/{id}/events`, detección de conflicto y merge por evento (§9.4).
  - ✅ Endpoint con control de versión (409 en conflicto); crea una `ScoreVersion` humana hija. Tests + verificación.
- [x] **F2.10** Historial y versionado: las ediciones crean deltas/nuevas `ScoreVersion`; las versiones automáticas nunca se sobrescriben; deshacer/rehacer (§8.3).
  - ✅ 2026-08-23: snapshots inmutables encadenados, selector histórico de solo lectura y restauración como revisión nueva; tests API/E2E preservan la base (ADR-0013).
- [x] **F2.11** Autosave y protección contra pérdida de trabajo (riesgo R-07).
  - ✅ 2026-08-23: cada edición persiste una revisión nueva y una histórica puede restaurarse sin sobrescribir. IM-702 prueba además rollback y backup/restore PostgreSQL efímero.
- [x] **F2.12** Mapa de calor de confianza por evento/compás y cola de fragmentos con baja confianza para revisión (§6.1).
  - ✅ Mapa de calor + cola de baja confianza con aceptar/ignorar, progreso y persistencia local; IM-605 queda parcial hasta priorización por impacto.

### 2.3 Regeneración parcial

- [x] **F2.13** Endpoint `POST /v1/score-versions/{id}/regenerate` con `project_id`, `track_id`, rango temporal, etapa inicial, modelo y parámetros (§5.2).
  - ✅ Crea un trabajo con `segment` y `regenerate`. Verificado en vivo: intervalo 10-20s → revisión hija fusionada (346 ev).
- [x] **F2.14** Segmentación estable y dependencias explícitas entre artefactos para regenerar un intervalo sin repetir separación ni análisis global (D-11).
  - ✅ Claves de idempotencia de separación/análisis/transcripción reancladas al audio original + parámetros: la regeneración de un intervalo reutiliza separación y análisis y solo recalcula la transcripción (verificado en test E2E y en vivo).
- [ ] **F2.15** UI de regeneración: seleccionar compases, elegir parámetros y comparar resultado con la versión anterior.
  - 🟡 2026-08-23: IM-203 completó historial, restore y comparador simultáneo A/B; IM-602 mantiene pendiente seleccionar el intervalo por compases en vez de segundos.

### 2.4 Cierre de fase

- [x] **F2.16** Endpoint `POST /v1/score-versions/{id}/exports` unificado para MusicXML, MIDI (y PDF si D-10 está resuelta).
  - ✅ MIDI y MusicXML bajo demanda con URL firmada; además `GET /musicxml` para el visor. PDF pendiente (F2.17).
- [x] **F2.17** Exportación **PDF** de partitura (motor de render a decidir — decisión D-10).
  - ✅ 2026-08-25: el player genera y descarga un PDF vectorial paginado en A4: MusicXML → OSMD/SVG → jsPDF/svg2pdf. Los conversores se cargan dinámicamente sólo al solicitar la descarga. El PDF en servidor con Verovio no se incorpora mientras el paquete siga sin estar disponible en esta plataforma.
- [x] **F2.18** Test E2E: editar compás → nueva versión → regenerar intervalo → exportar MusicXML válido.
  - ✅ `tests/integration/test_pipeline_e2e.py::test_chained_edit_regenerate_export`: pipeline → edición humana (rev 2) → regeneración de intervalo (rev 3) → MusicXML válido.

**Criterio de salida de fase:** la partitura de bajo y batería se ve alineada con el audio, se corrige por compás con historial, y la regeneración de un fragmento no reprocesa etapas previas innecesarias.

---

## Fase 3 — Guitarra y piano

**Estado:** 🟢 Completada (2026-08-22) · **Estimación orientativa:** 6–8 semanas
**Verificado en vivo:** guitarra sobre Toto → 1171 notas con tablatura (100% realizable, consistencia 0,993) y pentagrama TAB en MusicXML; bajo con digitación; piano en dos pentagramas. Perfil `fast` (CPU): transcripción polifónica por CQT (borrador). 44 tests de notación/adaptadores.
**Objetivo (§15, Fase 3):** tablatura de guitarra con optimizador de digitación, transcripción de piano cuando la separación lo permita, y modo de arreglo/reducción para piano.

### 3.1 Guitarra

- [x] **F3.1** Separación opcional de guitarra y piano (modelo de 6 stems o especializado) tras el mismo contrato de adaptador (§5.1).
  - ✅ En `fast`, guitarra y piano se transcriben desde el stem «other» (acompañamiento); el perfil `quality` (6 stems) enrutará a stems dedicados. Mismo contrato de adaptador.
- [x] **F3.2** Adaptador de transcripción polifónica de guitarra con confianza por nota.
  - ✅ `CqtPolyTranscriber` (multi-pitch por CQT + seguimiento de picos, perfil `fast`) con confianza por nota; los modelos neuronales del perfil `quality` (Basic Pitch/MT3) usan el mismo contrato.
- [x] **F3.3** Optimizador de digitación: enumeración de parejas cuerda/traste válidas y búsqueda de coste mínimo (programación dinámica o camino mínimo en grafo) con la función de coste del §7.2 (desplazamiento, estiramiento, cambio de cuerda, salto de posición, bonificación por cuerdas al aire y formas de acorde estables).
  - ✅ `notation_engine.tablature`: enumeración de posiciones + Viterbi con la función de coste del §7.2 (desplazamiento, estiramiento, cambio de cuerda, salto, bonus por cuerda al aire y forma de acorde). Acordes por asignación a cuerdas distintas. 13 tests.
- [x] **F3.4** Configuración de usuario: afinación, capo, número de cuerdas, traste máximo, preferencia compacta/timbre (§7.2).
  - ✅ `TabConfig`: afinación (presets o personalizada), capo, traste máximo, nº de cuerdas y preferencia compacta/timbre. Expuesto en la petición de transcripción.
- [x] **F3.5** Render y edición de tablatura en el editor (cuerda/traste editables por evento, campo `tablature` del esquema §8.2).
  - ✅ Pentagrama de tablatura en MusicXML/OSMD y edición de cuerda/traste por nota en el editor.
- [x] **F3.6** Métricas de tablatura: notas realizables, desplazamiento medio, estiramiento máximo, consistencia de posición (§12.1).
  - ✅ `tablature_metrics`: notas realizables, desplazamiento medio, estiramiento máximo y consistencia de posición; se guardan en los parámetros de la versión.

### 3.2 Bajo avanzado

- [x] **F3.7** Digitación de bajo reutilizando el optimizador: 4/5/6 cuerdas y afinaciones alternativas (§7.3).
  - ✅ El optimizador se aplica al bajo (4/5/6 cuerdas y afinaciones alternativas) en el postprocess; verificado en el E2E.
- [x] **F3.8** Detección de notas fantasma, slides y articulaciones solo por encima de umbral de confianza (§7.3).
  - ✅ En el transcriptor de bajo: nota fantasma (velocidad baja con altura fiable) y slide (notas contiguas de altura próxima), solo por encima de umbral de confianza; se guardan en `notation.technique` como hipótesis editables.

### 3.3 Piano

- [x] **F3.9** Adaptador de transcripción polifónica de piano sobre stem de piano/acompañamiento.
  - ✅ `CqtPolyTranscriber('piano', A0–C8)` sobre el stem de acompañamiento (perfil `fast`, borrador).
- [x] **F3.10** Reparto entre pentagramas (manos) por altura, contexto y continuidad; agrupación de notas casi simultáneas en acordes; voces internas y pedal cuando haya evidencia (§7.1).
  - ✅ Reparto en dos pentagramas (mano derecha clave de Sol, izquierda clave de Fa) por punto de corte adaptativo, generados como dos partes en MusicXML. Voces internas/pedal y agrupación fina de acordes quedan como mejora.
- [x] **F3.11** Modo **arreglo**: mano izquierda desde el bajo, mano derecha desde melodía y armonía, sobre detección de acordes (§7.1, §7.5).
  - ✅ `arrange_piano`: mano izquierda = raíces del bajo, mano derecha = tríadas diatónicas del acorde inferido en la tonalidad. Endpoint `POST /v1/tracks/{id}/arrange`. Verificado en vivo (14 raíces + 42 notas de acordes, dos pentagramas).
- [x] **F3.12** Perfiles de dificultad: básico, intermedio, literal (§7.1).
  - ✅ Perfiles `basic` (un acorde por compás), `intermediate` (uno por nota de bajo) y `literal` (acordes en tiempos fuertes); seleccionables en el arreglo.
- [x] **F3.13** Separación visible transcripción vs. arreglo: pistas distintas con etiqueta de origen en la UI (§7.5, riesgo R-06).
  - ✅ El arreglo se guarda en una **pista distinta** con `source_type=arrangement` y procedencia `arranger-fast`; la UI muestra el origen y ofrece «Arreglo piano» solo sobre pistas de bajo transcritas.

**Criterio de salida de fase:** para una canción de prueba, el usuario obtiene tablatura de guitarra tocable y configurable, y una parte de piano en modo literal o arreglo, ambas editables y exportables.

---

## Fase 4 — Calidad y escala

**Estado:** 🔵 En curso · **Estimación orientativa:** continua tras el MVP
**Calidad de modelos (reabierta por escucha del usuario):** Demucs y el residual piano/voz se han retirado. BS-RoFormer-SW materializa siempre seis stems y completó el MP3 real: los tres instrumentos ausentes quedaron casi silenciosos; voz/piano concentran 96 % de la energía y el usuario aceptó auditivamente este resultado. Un desdoblador espacial opcional de guitarra queda explícitamente experimental y no generaliza a guitarras coincidentes. La revisión 3 usa timing absoluto, fuente rítmica presente y limpieza polifónica. GPU queda aplazada.
**Objetivo (§15, Fase 4):** comparación de modelos, calibración de confianza, autoescalado GPU, colaboración y métricas de aceptación por compás.

### 4.1 Evaluación y calibración

- [ ] **F4.1** Banco de pruebas versionado: estilos, tempos, densidades, afinaciones y calidades de mezcla, con derechos y anotaciones de referencia (§12.3).
- [ ] **F4.2** Métricas automáticas en CI de modelos: F1 de onset/pitch, error de duración, beat/downbeat, F1 por clase de batería, métricas de tablatura (§12.1).
- [ ] **F4.3** Calibración de confianza contra datos reales (un 90 % mostrado ≈ 90 % de acierto) (§12.4).
- [ ] **F4.4** Comparación A/B de modelos vía adaptadores; priorización de revisión por desacuerdo entre modelos (§12.4, D-05).
- [ ] **F4.5** Métricas de producto: % de compases aceptados sin edición, operaciones manuales por minuto de audio, tiempo hasta primera versión revisable, tasa de exportaciones válidas (§12.2).

### 4.2 Escalado y coste

- [ ] **F4.6** Despliegue Kubernetes: pool sin GPU (frontend, API, preproceso, exportación) y pool GPU con imágenes fijadas por modelo y versión CUDA (§11.1).
  - ℹ️ 2026-08-24: BS-RoFormer se ejecutará con Torch CPU-only y todos los cores asignados; no se trabajará en un pool GPU hasta disponer de hardware.
- [ ] **F4.7** Autoescalado por profundidad de cola, minutos de audio pendientes, memoria GPU y tiempo de espera (§11.1).
- [ ] **F4.8** Estrategias de coste: segmentación de canciones largas, procesamiento selectivo por instrumento, caché de stems y análisis, perfiles «rápido»/«calidad», batching, retención de derivados (§11.3).
- [ ] **F4.9** Entorno staging con datos anonimizados y GPU compartida; producción con cuotas, backups y workers aislados (§11.2).

### 4.3 Colaboración (COULD)

- [ ] **F4.10** Comentarios por compás/evento y compartición de proyectos.
- [ ] **F4.11** Edición multiusuario con historial (requisito COULD del §3.1).
- [ ] **F4.12** Perfiles «rápido» y «calidad» seleccionables por el usuario (`separation_profile`, §9.2).

---

## Trabajo transversal (continuo)

**Estado:** 🟢 Fases 0–2 al día (13/14; T11 dashboard de coste es de Fase 4) — se ejecuta en paralelo a las fases; cada ítem indica la fase en que debe estar operativo como muy tarde.

### Seguridad y privacidad (§13)

- [x] **T1** URLs firmadas de subida/descarga con caducidad; validación de tipo real de archivo. *(Fase 1)*
- [ ] **T2** Cifrado en tránsito y en reposo; aislamiento lógico por usuario y proyecto. *(Fase 1)*
  - ✅ Cifrado en reposo (SSE-S3, `MTT_S3_SERVER_SIDE_ENCRYPTION`) y aislamiento por propietario en todos los endpoints. TLS en tránsito es de despliegue (documentado en `docs/security-privacy.md`).
  - ⚠️ 2026-08-23: reabierta como IM-204/205; el cumplimiento depende de configuración no exigida y debe verificarse en despliegue.
- [ ] **T3** Tokens de corta duración y permisos mínimos para workers; escaneo de archivos y límites de tamaño/tiempo de decodificación. *(Fase 1)*
  - ✅ Límites de tamaño/duración y validación de decodificación implementados. Credenciales de worker de mínimo privilegio, JWT de vida corta y escaneo AV son configuración de despliegue (documentado en `docs/security-privacy.md`).
  - ⚠️ 2026-08-23: reabierta como IM-204/205; el JWT se guarda en `localStorage` y se incluye en la URL de SSE; no hay prueba de antivirus/permisos mínimos.
- [x] **T4** Declaración obligatoria del usuario de autorización sobre el audio; sin publicación automática de derivados. *(Fase 1, riesgo R-08)*
- [x] **T5** Borrado de proyecto y derivados con ventana de retención documentada; lifecycle de stems/previews/exportaciones. *(Fase 2)*
  - ✅ `mtt_core.retention.apply_retention` + `infrastructure/retention.py` caducan derivados según `MTT_RETENTION_DERIVED_DAYS` (test incluido). Lifecycle físico del bucket documentado.
- [x] **T6** Política de no-entrenamiento por defecto con audio de usuarios; consentimiento explícito y revocable para cualquier programa de mejora. *(Fase 2)*
  - ✅ `training_consent` por proyecto (por defecto False) y `MTT_ALLOW_TRAINING_DEFAULT=False`; política en `docs/security-privacy.md`.
- [x] **T7** Registro de accesos sensibles. *(Fase 2)*
  - ✅ Log de emisión de URL de descarga del original y de borrados (proyecto/asset/pista).

### Observabilidad (§14)

- [x] **T8** Métricas: trabajos por estado/etapa/instrumento, minutos de audio pendientes/procesados, tiempo por etapa, utilización GPU, errores por modelo, cache hit ratio, almacenamiento. *(Fase 1 básico, Fase 4 completo)*
  - ✅ Endpoint `GET /metrics` (Prometheus): trabajos por estado/etapa, minutos de audio, entidades y almacenamiento. Utilización GPU y errores por modelo llegan con la Fase 4 (workers GPU). Ver `infrastructure/monitoring/alerts.md`.
- [x] **T9** Trazas distribuidas con `trace_id` de API a workers; procedencia por evento musical. *(Fase 1)*
- [x] **T10** Alertas: disponibilidad de API, cola creciente, GPU sin memoria, almacenamiento al límite, caída de calidad tras cambio de modelo. *(Fase 2)*
  - ✅ Reglas de alerta (API caída, cola creciente, trabajos fallando, almacenamiento) documentadas sobre `/metrics` en `infrastructure/monitoring/alerts.md`. Capacidad GPU y calidad tras cambio de modelo dependen de métricas de Fase 4.
- [ ] **T11** Dashboard de coste por minuto de audio procesado. *(Fase 4)*

### Pruebas y documentación (§18.1)

- [x] **T12** Unitarias de cuantización, compases, digitación y conversión de formatos, junto a cada feature.
  - ℹ️ Cuantización, compases y MIDI cubiertos en Fase 1; digitación llegará con F3.3.
- [x] **T13** Reproducibilidad: cada resultado registra versión de modelo, parámetros, semilla y versión de posprocesado (§3.2).
  - ℹ️ `ScoreVersion.parameters` y `provenance` por evento; los modelos `fast` son deterministas (sin semilla).
- [x] **T14** Documentación continua: ADRs por decisión, model cards en `docs/model-cards/`, referencia de API en `docs/api/`.
  - ℹ️ ADR-0001…0009, `fast-profile.md`, OpenAPI en `/docs`. Se mantiene al día en cada fase.

---

## Criterios de aceptación del MVP (§19)

Checklist final — el MVP se considera entregado cuando todos están verificados:

- [x] **A1** Un usuario puede subir una canción y obtener stems, bajo y batería en un proyecto persistente. *(E2E + humo)*
- [x] **A2** El trabajo puede consultarse, cancelarse y reanudarse tras un error recuperable. *(tests de máquina de estados y API)*
- [x] **A3** La partitura muestra eventos alineados con el audio y permite corregirlos por compás. *(editor OSMD + edición por evento/compás)*
- [x] **A4** Cada evento automático conserva confianza y procedencia del modelo. *(E2E)*
- [x] **A5** La regeneración de un fragmento no reprocesa etapas previas innecesarias. *(E2E: un segundo trabajo reutiliza preproceso/separación/análisis; regeneración por intervalo en F2.13–F2.14)*
- [x] **A6** Las exportaciones MIDI y MusicXML se abren correctamente en herramientas externas de prueba.
  - ℹ️ MIDI (`mido`) y MusicXML (lxml/Verovio) validados automáticamente; verificación manual en MuseScore/Finale como checklist de release.
- [x] **A7** El borrado del proyecto elimina el acceso inmediato a originales y derivados. *(test de API)*
- [ ] **A8** Las métricas permiten identificar cuellos de botella, fallos de modelo y coste por minuto procesado.

Objetivos operativos provisionales (§3.3, revisar tras medir el prototipo): disponibilidad API ≥ 99,5 %, pérdida de trabajos aceptados = 0, regeneración parcial sin reprocesado completo.

---

## Registro de riesgos (§16)

| ID | Riesgo | Nivel | Mitigación planificada | Estado |
|---|---|---|---|---|
| R-01 | Separación deficiente entre guitarra, piano y sintetizador | 🔴 Alto | Seis stems visibles, modelo intercambiable, escucha del mismo audio y procedencia (F2.12, F3.1) | Mitigado para el hito: contrato técnico y escucha del usuario aceptados en la grabación actual; falta generalización fuera del prototipo. |
| R-02 | MIDI correcto pero partitura ilegible | 🔴 Alto | Invertir en cuantización, voces y validación musical; evaluar legibilidad además de F1 (F2.1–F2.5, F4.2) | En mitigación: timing absoluto, cursor por anclas y limpieza polifónica reducen 996→835 notas; falta validación auditiva de la revisión y evaluación formal. |
| R-03 | Coste elevado de GPU | 🟡 Medio | Procesamiento selectivo, caché, perfiles, batching, retención (F4.8) | Abierto |
| R-04 | Digitación de guitarra físicamente incómoda | 🟡 Medio | Optimizador configurable, restricciones físicas, edición rápida cuerda/traste (F3.3–F3.5) | Mitigado (optimizador de coste mínimo verificado: 100% realizable, consistencia 0,99 en canción real) |
| R-05 | Dependencia de un modelo o licencia | 🟡 Medio | Adaptadores, registro de licencias, checkpoints intercambiables (F1.16, D-05) | Mitigado (registro por perfil + model cards) |
| R-06 | Confusión entre transcripción y arreglo | 🟡 Medio | Modos, pistas y etiquetas de procedencia separados (F3.13) | Mitigado (pistas distintas con source_type y procedencia propia; UI etiqueta el origen) |
| R-07 | Pérdida de trabajo del usuario | 🟡 Medio | Versionado inmutable, autosave, transacciones, backups y pruebas de restauración (F2.10, F2.11) | Snapshots/restore y PostgreSQL `pg_dump`/`pg_restore` probados; faltan volúmenes de objetos y host beta. |
| R-08 | Uso no autorizado de obras | 🔴 Alto | Condiciones de uso, privacidad por defecto, controles de publicación, revisión legal (T4) | Abierto |

---

## Registro de decisiones

Decisiones ya tomadas en el diseño (§17) — documentar como ADR en `docs/adr/` (tarea F0.4):

| ID | Decisión | Estado |
|---|---|---|
| D-01 | Web (React/Next.js) + backend Python (FastAPI); descartada app de escritorio | ✅ Decidida en diseño |
| D-02 | Procesamiento asíncrono orientado a trabajos; descartado síncrono | ✅ Decidida en diseño |
| D-03 | Esquema interno de eventos como fuente de verdad; MusicXML solo intercambio | ✅ Decidida en diseño |
| D-04 | Artefactos en almacenamiento de objetos, no blobs en PostgreSQL | ✅ Decidida en diseño |
| D-05 | Modelos tras adaptadores intercambiables (permite A/B) | ✅ Decidida en diseño |
| D-11 | Regeneración por intervalo como capacidad estructural desde el inicio | ✅ Decidida en diseño |
| D-12 | Cola de trabajos: **Redis + arq** ([ADR-0007](docs/adr/ADR-0007-cola-redis-arq.md)) | ✅ Decidida 2026-08-22 |
| D-06 | Orquestación: cola + máquina de estados propia ([ADR-0008](docs/adr/ADR-0008-orquestacion-cola-y-maquina-de-estados.md)) | ✅ Decidida 2026-08-22 |
| D-07 | Separación: `hpss-fast` (diagnóstico) / BS-RoFormer-SW 6-stem (`quality`, CPU) ([ADR-0009](docs/adr/ADR-0009-perfiles-de-modelos-fast-y-quality.md)) | ✅ Revisada 2026-08-24 |
| D-08 | Análisis rítmico/armónico: librosa ([ADR-0009](docs/adr/ADR-0009-perfiles-de-modelos-fast-y-quality.md)) | ✅ Decidida 2026-08-22 |
| D-13 | Transcripción: `pyin-bass`/`onset-bands-drums`/`cqt-poly` en `fast`; **Basic Pitch (ONNX)** en `quality` ([ADR-0009](docs/adr/ADR-0009-perfiles-de-modelos-fast-y-quality.md)) | ✅ Decidida 2026-08-23 |
| D-16 | Fallback estricto, capacidades y pesos fijados ([ADR-0012](docs/adr/ADR-0012-politica-de-fallback-y-capacidades.md)) | ✅ Decidida 2026-08-23 |
| D-17 | `ScoreVersion` inmutable y restauración por snapshot ([ADR-0013](docs/adr/ADR-0013-versiones-inmutables-y-restauracion.md)) | ✅ Decidida 2026-08-23 |
| D-18 | MuScriptor `medium` directo en servicio local CPU aislado ([ADR-0015](docs/adr/ADR-0015-muscriptor-directo-cpu.md)) | ✅ Decidida y verificada en CPU 2026-08-25 |

Decisiones **pendientes** que el plan debe resolver (actualizar cuando se decidan):

| ID | Decisión pendiente | Necesaria para | Estado |
|---|---|---|---|
| D-09 | Visor de partitura/tablatura: **OpenSheetMusicDisplay** ([ADR-0010](docs/adr/ADR-0010-visor-de-partitura-osmd.md)) | F2.6 | ✅ Decidida 2026-08-22 |
| D-10 | PDF vectorial en cliente: MusicXML → OSMD/SVG → jsPDF/svg2pdf; Verovio no disponible aquí ([ADR-0011](docs/adr/ADR-0011-exportacion-pdf-verovio.md)) | F2.17 | ✅ Revisada 2026-08-25 |
| D-14 | Perfil `quality`: **BS-RoFormer-SW** (seis stems fijos) + desdoblado espacial opcional de guitarra + **Basic Pitch** (transcripción, ONNX sin TensorFlow) | F3.2, F3.9, F4.4 | ✅ Revisada 2026-08-25 |
| D-15 | Reutilización de artefactos en regeneración por intervalo (claves de idempotencia sobre el audio original + parámetros) | F2.14 | ✅ Decidida 2026-08-22 |

---

## Aplazado / fuera de alcance (§2.2)

Sin tareas: se lista para que no se reintroduzca sin decisión explícita.

- Fidelidad garantizada respecto a ediciones oficiales o digitación exacta del intérprete.
- Reconocimiento universal de técnicas avanzadas (rasgueos complejos, armónicos artificiales, flams densos).
- Procesamiento en tiempo real durante actuaciones.
- Entrenamiento de modelos fundacionales propios (v1).
- Distribución pública de obras protegidas o generación automática de licencias.

---

## Historial de cambios del plan

| Fecha | Versión | Cambio |
|---|---|---|
| 2026-08-25 | 3.8 | **Retirada del desdoblado experimental de guitarras y cabecera fija del mixer.** La prueba auditiva reveló bleed entre guitarras y timbre degradado; se eliminan modelo, API, UI, tests y derivados, manteniendo el stem `guitar` normal de BS-RoFormer. Transporte y analizador quedan fuera del scroll; sólo se desplaza la lista de pistas. 109 pruebas, Ruff, ESLint, build aislado, OpenAPI/runtime y QA del navegador verdes. |
| 2026-08-25 | 3.7 | **Desdoblado experimental de guitarras.** Opción desactivada por defecto; un segundo modelo espacial CPU procesa sólo `guitar`, conserva el agregado y añade `guitar_1/2`. Publica confianza, procedencia y consistencia exacta; si no detecta dos posiciones no inventa otra guitarra. El mixer evita duplicar agregado/derivadas y permite MP3 de las tres. 112 pruebas backend/modelos, Ruff, ESLint, build y QA local verdes. |
| 2026-08-25 | 3.6 | **Resultados aislados por motor y cancelación efectiva.** Corregido el linaje original→normalizado→stems: BS-RoFormer muestra 7 audios; MuScriptor muestra sólo el audio fuente. Audio/MIDI cambian conjuntamente con el selector de motor. Una nueva generación elimina y recalcula exclusivamente los resultados de su motor, con identificador de generación que impide reutilizar artefactos obsoletos. Cancelar purga Redis, detiene cooperativamente MuScriptor y el arranque limpia temporales huérfanos. QA real: BS 7 audio/4 MIDI; MuScriptor 1 audio/2 MIDI; 26 pruebas focalizadas, Ruff, ESLint y Next build verdes. |
| 2026-08-25 | 3.5 | **Workspace musical compacto.** La página de proyecto pasa a una mesa DAW de una pantalla con entrada/proceso, pistas y cola de trabajos. Audio ofrece mezcla multistem simultánea, M/S, volumen, waveforms, analizador, transporte y seek; MIDI mezcla varias pistas con transporte común y visualización intercambiable, usando por defecto piano-roll, tablatura, batería o partitura según el instrumento. Validado a 1280×720 con un proyecto real de 6 stems/4 pistas. |
| 2026-08-25 | 3.4 | **Modo de prueba sin autenticación.** Bypass local reversible mediante `MTT_AUTH_DISABLED`; API, mutaciones y SSE usan el propietario técnico sin cookie/token/CSRF. La UI entra directamente en Proyectos, retira login/logout y muestra el modo activo. Producción rechaza esta configuración. |
| 2026-08-25 | 3.3 | **MuScriptor medium operativo.** Pesos autorizados cargados en el servicio CPU local; smoke directo y E2E real de API/worker verdes. La ruta omite separación, detecta instrumentos, persiste eventos y publica MIDI sin crear stems artificiales. |
| 2026-08-25 | 3.2 | **MuScriptor directo multipista.** Añadida ruta opcional sin separación mediante servicio local `medium`/CPU, agrupación de eventos por instrumento, corrección temporal del stream, preflight estricto y selector de pista único en el player. Contrato y pruebas verdes; el smoke real espera acceso efectivo a los pesos gated. |
| 2026-08-25 | 3.1 | **Player MIDI único y descargas.** Retirado el bloque separado de reproducción con partitura. El player de teclado incorpora descarga MIDI fiel a los ataques detectados y PDF vectorial A4 generado desde MusicXML mediante OSMD, jsPDF y svg2pdf. |
| 2026-08-25 | 3.0 | **Reparto visual de manos.** El player agrupa acordes y calcula mediante programación dinámica una asignación izquierda/derecha que penaliza extensiones, registros extremos y desplazamientos. Piano-roll, teclado y notas activas usan azul para izquierda y verde para derecha, con leyenda y advertencia de que es una sugerencia orientativa. |
| 2026-08-25 | 2.9 | **Posicionamiento continuo del player.** El slider sustituye los seis saltos fijos y permite situar el MIDI, el teclado y el piano-roll en cualquier momento de la canción. Durante el arrastre se pausa el audio y al soltar se reanuda si estaba sonando, preservando velocidad y transposición. |
| 2026-08-25 | 2.8 | **Player de aprendizaje con teclado.** Vista alternativa de 88 teclas y piano-roll descendente, notas activas, velocidad normal/÷2…÷5, transposición −6…+6 semitonos, pausa, reinicio y saltos ±1/5/10 s. Los cambios en reproducción conservan posición/configuración y partitura/teclado no pueden sonar simultáneamente. |
| 2026-08-25 | 2.7 | **Timing y legibilidad de transcripción.** El player deja de reconstruir ataques con tempo fijo y usa tiempos absolutos; el cursor interpola anclas partitura↔ataque y el MIDI automático conserva la interpretación. El ritmo elige un stem presente (`piano` en el MP3 actual) en vez de batería vacía. La limpieza versionada de piano/guitarra produce la revisión 3 con 835 notas frente a 996 brutas. Separación aceptada por el usuario para este caso. |
| 2026-08-25 | 2.6 | **E2E BS-RoFormer completado y progreso real.** Seis WAV estéreo para 176,866 s, cero fallback/retry, RTF E2E 7,34 y fuentes ausentes casi silenciosas. Los siguientes jobs publican ventana/total/porcentaje. La imagen/SBOM de Demucs quedan como evidencia histórica y deben regenerarse. |
| 2026-08-24 | 2.5 | **Separación general de seis fuentes.** Retirados `htdemucs_6s`, el modo especial piano/voz y sus opciones. BS-RoFormer-SW produce siempre voz/piano/bajo/batería/guitarra/resto en CPU; la selección de la UI afecta sólo a las partituras. Smoke de seis salidas y consistencia verde; escucha E2E pendiente. |
| 2026-08-23 | 2.4 | **G3/G4 reabiertos de forma granular.** Microtiming, instrumento ausente, controles de separación, telemetría consentida, revisión de baja confianza, colas CPU separadas, métricas de backlog, capacidad 1/5/20, ADR de escalado y restore PostgreSQL pasan a evidencia técnica. Sólo corpus/músicos/modelos medidos/beta/GPU/entrega externa permanecen diferidos. |
| 2026-08-23 | 2.3 | **Hito preliminar cerrado.** Por decisión del usuario, corpus con derechos, músicos, beta, GPU e infraestructura de producción se difieren. G0-P/G1-P/G2-P quedan verdes con rollback Alembic practicado, presupuesto CPU sintético, adaptadores quality cacheados/precalentados, baselines fast/quality de contrato y calibración ECE/Brier con umbral por coste. |
| 2026-08-23 | 2.2 | **Quality reproducible en CPU y comienzo de G2.** Imagen CPU-only construida y validada offline con Torch `+cpu`, 8 cores y concurrencia 1; heartbeat autoritativo de capacidades, comparador A/B, hardening de despliegue y harness de evaluación versionado. 134 tests, Ruff, mypy, ESLint, Next build, Compose y lock verdes. GPU aplazada por decisión del usuario; scan externo y corpus real siguen pendientes. |
| 2026-08-23 | 2.1 | **Primera ejecución de la hoja de mejora.** G0 verde localmente; fallback quality estricto y observable (ADR-0012), imagen/pesos fijados, procedencia efectiva, historial inmutable con restore (ADR-0013) y sesión HttpOnly/CSRF sin tokens en URL/localStorage. 123 tests, Ruff, mypy, ESLint y Next build verdes. |
| 2026-08-23 | 2.0 | **Rebaseline tras auditoría crítica.** Se reabren estados que contradecían el código: quality/fallback, tempo local, batería multiclase, historial inmutable, microtiming, editor, comparación, sesión y riesgos R-01/R-02/R-07. Se incorporan las tareas IM y gates G0–G4; la evidencia vive en `docs/AVANCE_PLAN_MEJORA.md`. |
| 2026-08-22 | 1.0 | Creación del plan a partir de MusicToTabDesign.html v1.0. |
| 2026-08-22 | 1.1 | Fase 0 construida (11/12). Decidida D-12: Redis + arq (ADR-0007). F0.7 bloqueada: Docker Desktop requiere habilitar «Virtual Machine Platform» y reiniciar. |
| 2026-08-22 | 1.2 | F0.7 verificada en vivo (Fase 0 completada). Fase 1 construida y verificada (24/24): orquestador con máquina de estados (ADR-0008), perfil de modelos `fast` (ADR-0009), API completa de proyectos/trabajos/pistas/exportaciones, UI de proyecto, E2E y humo. Decididas D-06, D-07, D-08, D-13 (parcial); nueva D-14. Transversal 6/14. |
| 2026-08-22 | 1.3 | **Bug crítico corregido** (reportado por el usuario): el preproceso se colgaba para siempre con audio real por el codificador OGG Vorbis de libsndfile → preview en FLAC; una canción de 4 min pasa de colgarse a ~43 s. Corregidos además 2 bugs con audio real: `IntegrityError` por carrera de idempotencia (recuperación) y deriva de compases (motor de notación reescrito en ticks enteros). Fase 2 backend completo (9/18 tareas completas, 6 parciales): motor de notación, MusicXML (verificado en canción real), editor OSMD, edición optimista, regeneración por intervalo, exportaciones unificadas. Decididas D-09 (OSMD/ADR-0010) y D-10 (PDF/ADR-0011); nueva D-15. |
| 2026-08-22 | 1.4 | **Gestión (CRUD) de entidades** a petición del usuario: renombrar/borrar proyecto, borrar trabajo terminado (conservando sus partituras), borrar stem individual, borrar pista con cascada (versiones/eventos/exportaciones) y editar afinación de pista. Endpoints con permisos y borrado en cascada + `Storage.delete_object`; 9 tests de gestión (76 en total). Botones en la lista de proyectos, en el detalle del proyecto (cabecera, trabajos, stems, pistas). Verificado en vivo. |
| 2026-08-23 | 1.9 | **Menos ruido para el usuario** (a petición): la UI ofrece el selector de perfil con **`quality` por defecto**; la separación **solo genera los stems de los instrumentos seleccionados** y reutiliza los existentes sin duplicar (evita recomputar Demucs); **una sola versión por pista** (§8.3 revisado): cada re-transcripción/regeneración/edición sustituye a la anterior (postprocess poda; edición muta en el sitio con id estable y control optimista intacto). Editor sin historial de versiones (deshacer/selector retirados). |
| 2026-08-23 | 1.8 | **Perfil `quality` integrado y verificado en vivo** (por la mala calidad de piano): Demucs `htdemucs_6s` (6 stems, piano/guitarra dedicados) + **Basic Pitch** neuronal vía ONNX (sin TensorFlow, que no soporta Python 3.12). Job real de piano: 686 notas sobre el stem dedicado. **Indicador de progreso** para separación y transcripción (campo `detail` + latido con segundos, visible en UI y SSE). D-13/D-14 decididas; R-01 mitigado. |
| 2026-08-22 | 1.7 | **Fase 3 completada (13/13).** Añadido: notas fantasma/slides en el bajo (F3.8), modo arreglo de piano con tríadas diatónicas y perfiles de dificultad (F3.11–F3.12), arreglos como pistas distintas con procedencia (F3.13) y botón en la UI. Verificado en vivo (arreglo desde bajo: 14 raíces + 42 notas, dos pentagramas). 110 tests. |
| 2026-08-22 | 1.6 | **Fase 3 en curso (9/13).** Optimizador de digitación (Viterbi con función de coste del §7.2), transcripción polifónica de guitarra y piano (CQT, perfil `fast`), tablatura de bajo y guitarra, piano en dos pentagramas, edición de tablatura y guitarra/piano en la UI. Verificado en vivo (guitarra sobre Toto: 1171 notas con tablatura, 100% realizable). Pendiente: notas fantasma (F3.8), modo arreglo y dificultad (F3.11–F3.13). |
| 2026-08-22 | 1.5 | **Fase 2 completada (18/18) y pendientes de Fases 0–2 resueltos.** Editor: playback avanzado (fuente/stems, velocidad, bucle A/B, metrónomo), edición de duración, deshacer/rehacer, cola de baja confianza, PDF por impresión, autosave del estado. Backend: regeneración eficiente (F2.14, reutiliza separación/análisis), test E2E encadenado (F2.18), métricas `/metrics` (T8), retención (T5), consentimiento (T6), registro de accesos (T7), cifrado en reposo SSE (T2). Documentación de seguridad/privacidad y alertas. Transversal 13/14 (T11 es de Fase 4). |
