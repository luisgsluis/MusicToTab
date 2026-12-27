# Plan de optimización del arranque completo de la VM GPU

**Estado:** fases 0–7 completadas para el prototipo preliminar  
**Fecha:** 28/08/2026  
**Plataforma objetivo:** VM `Standard_NC4as_T4_v3` de Spain Central  
**Restricciones:** desarrollo local CPU intacto; GPU desasignada sin demanda; apagado tras 300 s sin trabajos

## 1. Objetivo y criterio de éxito

El objetivo no es reducir solamente el tiempo que Azure tarda en mostrar la VM como `Running`,
sino el intervalo completo desde que la API acepta un trabajo hasta que **el motor concreto que
necesita ese trabajo está cargado y puede iniciar la inferencia**.

La referencia actual es una única observación de 442,7 s hasta tener worker y MuScriptor
preparados. Esa medida mezcla asignación de la T4, boot, disco, Docker, autenticación, arranque de
dos motores y precarga de todos los modelos; por tanto, no permite atribuir correctamente el
problema.

Objetivos iniciales, sujetos a validación con varias muestras:

| Tramo | Objetivo p50 | Objetivo p95 | Observación |
|---|---:|---:|---|
| Trabajo persistido → petición ARM aceptada | ≤ 2 s | ≤ 5 s | Bajo nuestro control |
| Petición ARM → VM `Running` | ≤ 60 s | ≤ 120 s | Depende también de capacidad T4 de Azure |
| VM `Running` → NVIDIA disponible | ≤ 30 s | ≤ 45 s | Sistema operativo, driver y montaje |
| NVIDIA disponible → worker base listo | ≤ 10 s | ≤ 20 s | Sin pulls, descargas ni precarga ajena |
| Worker base → BS-RoFormer listo | ≤ 20 s | ≤ 35 s | Separación |
| Worker base → Basic Pitch listo | ≤ 15 s | ≤ 25 s | Transcripción mono instrumento |
| Worker base → MuScriptor medium listo | ≤ 45 s | ≤ 75 s | Transcripción multiinstrumento |
| Trabajo → motor solicitado listo | ≤ 120 s | ≤ 180 s | Primer objetivo completo |

El objetivo de dos minutos es un objetivo de producto, no una garantía de Azure. La asignación de
una T4 desasignada es externa y variable. Separaremos ese tiempo del gasto de software para no
ocultar un problema de capacidad ni atribuir a Azure una precarga lenta.

## 2. Principios que no se deben romper

1. El entorno local continúa ejecutándose en CPU, usando todos los cores configurados y sin
   depender de Azure, CUDA ni imágenes GPU.
2. La VM permanece `Stopped (Deallocated)` cuando no hay demanda; el umbral de inactividad sigue
   siendo 300 s y se conserva la doble comprobación segura antes de apagar.
3. Un trabajo nunca se pierde por un fallo entre PostgreSQL, el controlador y la VM. PostgreSQL
   sigue siendo la fuente de verdad y el reconciliador continúa como mecanismo de recuperación.
4. No se descargan imágenes, paquetes ni pesos en el camino crítico de un arranque normal.
5. Sólo se prepara el motor requerido por el primer trabajo pendiente. Separación, Basic Pitch y
   MuScriptor no deben bloquearse entre sí.
6. Cada fase termina con mediciones, pruebas, coste incremental y procedimiento de rollback antes
   de iniciar la siguiente.

## 3. Fase 0 — Instrumentación y baseline fiable

### Cambios

- Registrar timestamps UTC correlacionados por `job_id` para:
  `job_committed`, `activation_sent`, `arm_start_accepted`, `vm_running`, `guest_agent_ready`,
  `data_disk_mounted`, `nvidia_ready`, `docker_ready`, `engine_process_started`,
  `model_load_started`, `model_ready`, `job_claimed` y `inference_started`.
- Añadir un `boot_id` generado por el controlador para relacionar API, Activity Log de Azure,
  journald y worker.
- Guardar en PostgreSQL o telemetría los tiempos derivados, sin audio ni datos musicales.
- Mostrar en la UI fases reales: asignando GPU, arrancando sistema, preparando runtime, cargando
  el motor solicitado y procesando.
- Capturar `systemd-analyze`, `systemd-analyze critical-chain`, `journalctl -b`, tiempos de
  `nvidia-smi`, importación de Torch, carga del checkpoint y primer kernel CUDA.

### Prueba y salida

- Cinco arranques desde `deallocated` para separación, cinco para Basic Pitch y cinco para
  MuScriptor, en al menos dos franjas horarias.
- Informe p50/p95 y diagrama del camino crítico; ninguna fase superior a 5 s queda sin atribuir.
- Confirmar que abrir la UI o consultar salud no arranca la VM.

### Criterio de avance

No se optimiza nada hasta disponer del desglose. El baseline de 442,7 s se conserva como
referencia histórica, pero deja de usarse como única métrica.

### Resultado medido — 27/08/2026

- Se recogieron 15 arranques fríos válidos: cinco de separación, cinco de Basic Pitch y cinco de
  MuScriptor, repartidos en dos franjas horarias. La VM partió de `deallocated` en cada muestra.
- Trabajo persistido → motor solicitado listo:
  - separación: p50 106,8 s; p95 110,5 s;
  - Basic Pitch: p50 108,4 s; p95 113,3 s;
  - MuScriptor medium: p50 115,9 s; p95 117,9 s.
- Trabajo persistido → inferencia iniciada:
  - separación: p50 115,6 s; p95 122,7 s;
  - Basic Pitch: p50 115,6 s; p95 129,3 s;
  - MuScriptor medium: p50 130,2 s; p95 133,1 s.
- Los hitos están completos en las 15 muestras; no queda ningún intervalo superior a cinco
  segundos sin atribución.
- La muestra inicial con caché vacía tardó 518,7 s hasta inferencia, de los que 422,0 s fueron
  descarga y extracción de imágenes entre Docker listo y proceso de motor. Con imágenes
  persistidas ese tramo queda entre 6 y 7 s p50/p95 según motor.
- Se validó que abrir la UI y consultar salud no inicia la VM, y que la desasignación automática se
  activa tras los cinco minutos sin demanda. Las muestras restantes usaron desasignación explícita
  para evitar pagar repetidamente el margen ocioso.
- La ejecución descubrió dos defectos que quedaron corregidos y desplegados: recreación del punto
  de montaje bajo `/mnt` en cada boot y compatibilidad binaria `torch 2.11.0+cu128` / `torchaudio
  2.11.0+cu128` en MuScriptor.
- Los presupuestos parciales `NVIDIA ready → worker` y `worker → motor solicitado listo` aún no se
  cumplen. La causa visible es trabajo evitable de ACR/Key Vault/Docker y la precarga conjunta de
  motores, exactamente el alcance de las fases 1 y 2.

Evidencias: [informe de fase 0](FASE_0_BASELINE_GPU_AZURE.md) y
[baseline JSON](evidence/azure-gpu-phase0-baseline.json).

**Puerta superada.** La recomendación es continuar con la fase 1, sin iniciarla automáticamente.

## 4. Fase 1 — Quitar trabajo evitable del boot

Es la fase prioritaria porque reduce latencia sin aumentar el coste fijo.

### Cambios

- Sustituir en el servicio de arranque `az login`, cuatro lecturas síncronas de Key Vault,
  `az acr login` y dos `docker pull` por una preparación explícita durante el despliegue.
- Fijar imágenes por digest. El despliegue hace pull y valida checksums mientras la VM está
  encendida; el boot sólo usa capas ya extraídas en el disco persistente.
- Conservar contenedores creados. En el siguiente boot usar `docker start`, sin `docker rm` ni
  `docker run` repetidos.
- Persistir ficheros de configuración root-only (`0600`) en disco cifrado. Como evolución de
  seguridad, reemplazar contraseña PostgreSQL y bearer compartido por identidades Entra; no se
  introduce esa migración en el mismo cambio si retrasa la medición.
- Hacer paralelos los pasos independientes: montaje/comprobación del disco, espera de NVIDIA y
  preparación de red. Fallar pronto si el disco o la versión de imagen no corresponden.
- Enviar la activación ARM inmediatamente tras el commit del trabajo. Los reconciliadores de 15 s
  y 30 s quedan sólo como recuperación idempotente, no como ruta habitual.

### Prueba y salida

- Cinco arranques sin llamadas a ACR, Key Vault ni repositorios externos en el camino crítico.
- Comparación antes/después de cada timestamp de la fase 0.
- Reinicio normal, dealloc/start y rotación explícita de una imagen o secreto.

### Criterio de avance

- Reducir al menos un 25 % el tiempo controlable posterior a `VM Running`.
- Poder volver al script actual cambiando una versión de unidad systemd y arrancando la imagen
  anterior.

### Resultado medido — 27/08/2026

- Se completaron cinco arranques fríos válidos desde `deallocated`, con trabajos reales de los
  tres motores y cobertura completa de hitos.
- El tramo controlable `VM Running → proceso del motor` bajó de 37,2 s p50 en fase 0 a 21,3 s p50:
  una reducción del 42,7 %, superior al objetivo mínimo del 25 %.
- El boot normal no ejecuta autenticación Azure, lecturas de Key Vault, login/pull de ACR ni
  recreación de contenedores. Los digests, secretos y contenedores se rotan sólo durante un
  mantenimiento explícito.
- Se validaron reinicio, deallocate/start, rotación por digest, ficheros root-only y rollback a la
  unidad de fase 0. La VM terminó `deallocated` tras cada muestra.
- Se corrigió una dependencia circular del montaje que bloqueaba el primer arranque de prueba. Esa
  ejecución se conserva como evidencia diagnóstica y no se incluye en los percentiles.
- Run Command quedó estable después de restaurar `Extensions.GoalStatePeriod=6`: cinco sondas
  consecutivas tardaron entre 33,8 y 34,3 s. No forma parte del camino de un trabajo musical.

Evidencias: [informe de fase 1](FASE_1_RUNTIME_PREPARADO_GPU_AZURE.md) y
[resumen JSON](evidence/azure-gpu-phase1-summary.json).

**Puerta superada.** La fase 2 comenzó a continuación por autorización expresa del usuario.

## 5. Fase 2 — Preparar sólo el motor solicitado

Actualmente el worker usa precarga `all` y puede esperar a MuScriptor aunque el trabajo sea de
separación. Esto convierte motores independientes en una única barrera de disponibilidad.

### Cambios

- Incluir `engine_class` en la demanda persistida: `separation`, `mono_transcription` o
  `muscriptor`.
- Separar las unidades de arranque y readiness:
  - `mtt-separation`: worker + BS-RoFormer.
  - `mtt-basic-pitch`: worker + modelo del instrumento solicitado.
  - `mtt-muscriptor`: servicio MuScriptor medium + bridge/worker.
- Eliminar `prewarm_mode=all` en Azure. Usar una precarga selectiva o carga diferida por motor.
- No arrancar MuScriptor para separación ni Basic Pitch; no cargar BS-RoFormer para una
  transcripción directa.
- Si la cola contiene motores distintos, preparar primero el trabajo más antiguo y conservar el
  modelo cargado mientras haya trabajos compatibles. El cambio de motor se hace de forma explícita
  y observable.
- Publicar readiness por motor. La API no debe anunciar toda la GPU como no disponible porque un
  motor que no se ha solicitado siga frío.

### Prueba y salida

- Matriz de arranques fríos y calientes por los tres tipos de trabajo.
- Verificar consumo de RAM/VRAM, que no existan modelos ajenos cargados y que la cancelación siga
  purgando trabajo y temporales.
- Confirmar que trabajos de motores diferentes se serializan sin perderse con `max_jobs=1`.

### Criterio de avance

- Separación y Basic Pitch comienzan sin esperar a MuScriptor.
- El tramo `NVIDIA ready → motor ready` cumple los presupuestos de la tabla inicial.

### Resultado medido — 27/08/2026

- 9/9 casos completados, incluidos piano/guitarra, reutilización caliente y cola mixta.
- Cada motor arranca aislado y los trabajos incompatibles se serializan con `max_jobs=1`.
- La reutilización Basic Pitch inició inferencia en 0,8 s.
- La carga de separación y Basic Pitch reveló el cuello de disco que se resolvió en fase 3.

Evidencia: [informe de fase 2](FASE_2_RUNTIME_SELECTIVO_GPU_AZURE.md).

## 6. Fase 3 — Eliminar el cuello de botella de disco

El disco actual es Standard SSD E10 de 128 GiB, con 500 IOPS. Docker overlay, PyTorch y CUDA
realizan muchas lecturas pequeñas; conservar los datos no significa que puedan cargarse con baja
latencia.

### Cambios y experimento

- Medir primero `fio`, lectura del checkpoint de 699 MB, `docker start`, `import torch`, creación
  del contexto CUDA y carga de cada modelo en el E10 actual.
- Comparar, sin cambiar todavía el disco definitivo:
  1. Premium SSD P15/P20.
  2. Premium SSD v2 con IOPS configuradas, si la VM y la región lo admiten.
- Mantener juntos Docker/containerd y cachés versionadas únicamente si la contención medida es
  aceptable; de lo contrario, separar runtime y pesos.
- Revisar caché de host y alinearla con el patrón real. No usar el disco temporal como única copia:
  se pierde al desasignar.
- Migrar mediante snapshot/copia verificable; conservar el E10 desacoplado durante el rollback.

### Criterio de decisión

- Adoptar el disco más caro sólo si reduce al menos 15 s o un 20 % del tramo de carga y se documenta
  el coste mensual incremental.
- Sin mejora material, mantener E10 y cerrar esta fase sin cambio permanente.

### Resultado medido — 27/08/2026

Premium SSD v2 alcanzó 148,0 MiB/s y redujo la carga BS-RoFormer un 47,6 %. Se adoptó
`disk-musictotab-gpu-runtime-pv2`; proceso→modelo quedó en 15,8 s para separación y 10,8 s para
Basic Pitch. Incremento base: 2,55 USD/mes frente al E10.

Evidencia: [informe de fase 3](FASE_3_ALMACENAMIENTO_GPU_AZURE.md).

## 7. Fase 4 — Reducir imágenes y runtime por motor

### Cambios

- Analizar capas con `docker history` y contabilizar tamaño comprimido, expandido y número de
  archivos.
- Crear imágenes separadas para BS-RoFormer, Basic Pitch y MuScriptor. Eliminar compiladores,
  caches de instalación, tests y dependencias de otro motor.
- Evitar duplicar bibliotecas CUDA entre la imagen base y los wheels de PyTorch. Mantener una sola
  fuente compatible y verificada con el driver del host.
- Ordenar capas para que código pequeño cambie sin invalidar PyTorch/CUDA/pesos.
- Mantener pesos versionados y verificados por checksum en el disco persistente; no descargarlos
  al arrancar.
- Preextraer y probar las imágenes durante el despliegue. Ejecutar un smoke CUDA antes de marcar
  una versión como activable.
- Evaluar ejecución nativa mediante venv sólo si, después de lo anterior, Docker aporta más de 10 s
  medidos. No se elimina contenedorización por intuición.

### Criterio de avance

- Cero descarga/materialización de capas durante el boot normal.
- Cada imagen contiene únicamente su motor y reduce de forma medible `docker start → model ready`.
- Rollback por digest a la imagen anterior.

### Resultado medido — 28/08/2026

Las imágenes separadas redujeron proceso→modelo un 46,6 % en separación, 60,4 % en Basic Pitch y
62,1 % en MuScriptor. La matriz 9/9, la cola mixta, el smoke CUDA y el rollback por digest pasaron.

Evidencia: [informe de fase 4](FASE_4_IMAGENES_GPU_AZURE.md).

## 8. Fase 5 — Imagen de VM preparada y boot mínimo

### Cambios

- Construir una versión reproducible en Azure Compute Gallery con kernel, driver NVIDIA,
  Docker/containerd, NVIDIA Container Toolkit, unidades systemd y agentes ya instalados.
- Pasar de discos Standard a Premium para el SO sólo si el análisis de boot demuestra beneficio;
  medir antes de asumirlo.
- Deshabilitar actualizaciones, extensiones o tareas de mantenimiento síncronas durante el boot.
  Las actualizaciones se aplican al construir una nueva versión de imagen.
- Revisar la cadena crítica de systemd y eliminar esperas que no sean requisito del worker.
- No depender de `customData` para reparar o instalar componentes durante un arranque ordinario.

### Prueba y salida

- Diez boots de la misma versión de imagen desde `deallocated`.
- `VM Running → nvidia-smi` dentro del presupuesto y sin descargas.
- Snapshot y versión previa conservados hasta completar la validación.

### Resultado medido — 28/08/2026

La VM usa `mtt_gpu_runtime_generalized/2.0.0`; el boot systemd tarda 25,557 s y
`VM Running → NVIDIA` queda entre 9,451 y 13,097 s p50 según motor. Treinta ciclos usaron la misma
imagen sin instalaciones ni descargas. Se conserva un snapshot de fase 4 para rollback.

Evidencia: [informe de fase 5](FASE_5_IMAGEN_VM_PREPARADA_AZURE.md).

## 9. Fase 6 — Capacidad, política de encendido y coste

### Cambios

- Mantener la VM sin zona, proximity placement group ni restricciones innecesarias para maximizar
  las opciones de asignación de T4.
- Registrar por separado reintentos o fallos `AllocationFailed`; no maquillarlos como boot lento.
- Mantener el apagado a los 300 s desde que no existe trabajo GPU pendiente, activo o reintentable.
- Evaluar opcionalmente iniciar la VM al terminar la carga del audio o al entrar en el flujo de
  procesamiento, solapando boot con interacción del usuario. Esta opción requiere una decisión
  explícita porque consume minutos de GPU incluso si finalmente no se inicia un trabajo.
- No usar Capacity Reservation para este prototipo: garantiza hardware, pero su coste ocioso es
  incompatible con el objetivo económico.

### Criterio de avance

- Ninguna regresión en desasignación automática, reconciliación, cancelación ni coste ocioso.
- El informe distingue latencia atribuible a Azure de la atribuible a MusicToTab.

### Resultado medido — 28/08/2026

No hay zona, PPG, Capacity Reservation ni fallos `AllocationFailed`. El controlador siempre activo
arranca la VM tras el commit y la desasigna 335,908 s después del último job. La base fija
cuantificada es 60,50 USD/mes más consumos variables; un job aislado de 176,9 s paga alrededor de
0,08–0,09 USD de GPU si consume toda la gracia.

Evidencia: [informe de fase 6](FASE_6_CAPACIDAD_COSTE_GPU_AZURE.md).

## 10. Fase 7 — Validación final y aceptación

### Matriz mínima

- Diez ciclos fríos por motor desde `deallocated`, repartidos en dos días y varias horas.
- Ciclos calientes dentro de los cinco minutos de gracia.
- Una cola mixta con separación, Basic Pitch y MuScriptor.
- Cancelación durante asignación, boot, carga de modelo e inferencia.
- Fallo simulado de Key Vault/ACR para demostrar que no intervienen en un boot normal.
- Imagen corrupta o checksum incorrecto: fallo explícito, sin fallback CPU silencioso en Azure.
- Suite local CPU, API, UI y contratos de cola completa.

### Entregables

- JSON versionado con todas las muestras y percentiles.
- Comparativa de baseline frente a cada fase, coste mensual y coste por trabajo.
- Runbook de despliegue, rollback, rotación de imagen/pesos y recuperación de trabajos.
- Actualización de ADR-0016 y del informe de avance solamente cuando los resultados estén medidos.

### Aceptación

- Se cumple el objetivo p50 de 120 s y p95 de 180 s para el motor solicitado, o se documenta con
  evidencia qué tramo externo lo impide.
- El tiempo controlable `VM Running → motor solicitado listo` cumple su presupuesto incluso cuando
  la asignación Azure sea variable.
- La VM se desasigna tras cinco minutos reales sin demanda y no hay coste GPU ocioso fuera de ese
  margen.

### Resultado medido — 28/08/2026

- 30/30 ciclos fríos correctos; trabajo→inferencia p95: 81,137 s separación, 78,260 s Basic Pitch
  y 98,803 s MuScriptor.
- Matriz funcional 9/9, cancelación 4/4, cold boot sin ACR/Key Vault 3/3 y checksum rechazado sin
  fallback.
- `deallocated` real tras 335,908 s y suite completa verde.
- El objetivo p50 120 s/p95 180 s queda superado. La matriz cruza dos fechas UTC, pero no sustituye
  un soak de producción de 24 horas; ese muestreo queda como requisito futuro de SLO comercial.

Evidencia: [informe de fase 7](FASE_7_VALIDACION_FINAL_GPU_AZURE.md).

## 11. Orden de ejecución y puertas de control

El orden ejecutado fue **0 → 1 → 2 → 3 → 4 → 5 → 6 → 7**. Al cerrar cada fase se entregó:

1. cambios exactos realizados;
2. pruebas ejecutadas y resultado;
3. tiempos antes/después por tramo;
4. coste nuevo o evitado;
5. riesgos y rollback;
6. recomendación `continuar`, `repetir` o `detener`.

El usuario autorizó expresamente completar las fases restantes sin nuevas pausas. Las puertas de
medición, seguridad y rollback se mantuvieron; los artefactos Azure sustituidos que implican una
eliminación irreversible se dejaron desacoplados hasta recibir autorización destructiva explícita.
