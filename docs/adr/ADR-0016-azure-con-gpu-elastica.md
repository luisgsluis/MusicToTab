# ADR-0016 — Azure con API permanente y VM GPU desasignable

**Estado:** aceptada y desplegada como entorno preliminar en Spain Central  
**Fecha:** 2026-08-28  
**Reemplaza en Azure:** la restricción CPU de ADR-0014/0015; el perfil local CPU continúa vigente

## Contexto

La web y la API deben estar disponibles permanentemente, pero separación y transcripción neuronal
son cargas largas y esporádicas. Mantener una GPU asignada todo el mes dominaría el coste. Detener
una VM desde el sistema operativo no basta: mientras permanezca asignada Azure sigue cobrando el
cómputo. El estado objetivo sin demanda es **desasignada** (`deallocated`), que conserva discos e
IP/configuración y deja de facturar CPU/GPU; almacenamiento y otros recursos asociados sí siguen
teniendo coste.

El mismo repositorio debe seguir funcionando en este ordenador sin GPU y aprovechando sus cores.
Además, un arranque frío puede tardar minutos, por lo que debe ser visible y recuperable: aceptar
el trabajo y dejar sólo un spinner no es suficiente.

## Decisión

1. Web, API y controlador se empaquetan por separado y comparten un App Service Plan B1 siempre
   encendido. PostgreSQL y Blob Storage permanecen fuera de la VM. Azure usa una cola persistida en
   PostgreSQL para evitar el coste fijo de Redis; el entorno local conserva Redis/ARQ.
2. Los artefactos usan `AzureBlobStorage` con identidad administrada. La cadena de conexión queda
   limitada a Azurite/transiciones controladas; no es necesaria en Azure.
3. Los trabajos Azure con `execution_target=gpu` se persisten y reclaman desde PostgreSQL. La base
   de datos es la fuente de verdad y el identificador estable de entrega evita duplicar una etapa.
   El heartbeat publica los trabajos activos; una etapa `running` sin actividad durante 180 s y que
   ningún worker declara activa se recupera. Local mantiene las colas ARQ `fast`, `quality` y
   `publish`.
4. Un microservicio controlador recibe `ensure_running`, arranca la VM mediante identidad
   administrada y reconcilia demanda internamente cada 15 segundos. Sólo solicita `deallocate`
   después de **300 segundos** sin trabajos GPU activos, con una segunda comprobación justo antes
   de apagar. Si la API/base de datos no puede demostrar inactividad, el fallo es seguro y la VM
   no se apaga.
5. Los trabajos aceptados con la VM fría usan `waiting_for_compute`. Controlador, arranque de VM y
   worker notifican fases protegidas por bearer: solicitud (1 %), asignación (3 %), boot (6 %),
   precarga de modelos (7–14 %) y worker listo (15 %). REST y el SSE existente exponen esos mismos
   cambios; la canalización toma el relevo al consumir el mensaje.
6. `MTT_COMPUTE_BACKEND=cpu` sigue siendo el valor por defecto. El worker Azure declara `cuda`,
   `max_jobs=1` y falla durante la precarga si Torch u ONNX no ven sus proveedores CUDA. BS-RoFormer
   usa tensors/OLA en el dispositivo elegido y Basic Pitch selecciona el provider ONNX coherente.
7. Docker y la caché de pesos residen en un Premium SSD v2 persistente de 128 GiB, 3000 IOPS y
   125 MB/s, montado en `/var/lib/musictotab`. Así, desasignar la VM no obliga a descargar otra vez
   imágenes CUDA ni pesos. No se usa `/mnt`, que Azure prepara como almacenamiento efímero.
8. El runtime se divide por motor y se fija por digest: BS-RoFormer, Basic Pitch, bridge de
   MuScriptor y daemon MuScriptor. El boot conserva los contenedores precreados, no consulta ACR o
   Key Vault y sólo inicia el motor que pide el trabajo más antiguo.
9. La VM se crea desde la imagen **Generalized** de Azure Compute Gallery
   `mtt_gpu_runtime_generalized/2.0.0`, con driver, Docker, NVIDIA Container Toolkit, unidades y
   runtime ya preparados. `customData` sólo se usa para construir una nueva imagen desde Ubuntu;
   no forma parte de un arranque normal. El SO usa Premium SSD P6.

## Crítica y límites aceptados

- Una VM desasignada minimiza el coste ocioso de cómputo, pero no es escala a cero instantánea:
  continúa el coste de discos, registro, Blob, base de datos y App Service.
- El arranque depende de cuota/capacidad GPU de la región y del tiempo de boot/precarga. La UI lo
  hace honesto, pero no elimina la latencia. Una imagen/disco preparado reduce esa latencia.
- Hay un único worker GPU: no ofrece alta disponibilidad ni paralelismo. Es adecuado al uso
  preliminar, no a un SLO productivo o una cola grande.
- La cola PostgreSQL reduce componentes y coste fijo, a cambio de polling y menor capacidad que un
  broker dedicado. Service Bus sería una evolución razonable si crecen el volumen o los SLO.
- El controlador usa plano de control ARM; su identidad tiene un rol personalizado limitado a
  leer, arrancar y desasignar **esa VM**, no `Contributor` sobre la suscripción.
- MuScriptor `medium` usa pesos CC BY-NC 4.0. Antes de cualquier uso comercial se debe resolver la
  licencia; desplegar técnicamente el modelo no concede derechos adicionales.
- La imagen de Compute Gallery elimina instalaciones y reparaciones en el arranque, pero no puede
  garantizar capacidad física T4. Los percentiles separan siempre `ARM start → VM Running` del
  tiempo controlable posterior.
- Recrear una VM elimina la asignación RBAC cuyo scope era el recurso anterior, aunque conserve el
  mismo nombre. El despliegue Bicep debe volver a aplicar el rol mínimo del controlador antes de
  aceptar trabajos.

## Validación de aceptación

La decisión se validó con 30 arranques fríos, diez por motor, desde `deallocated`. Trabajo hasta
inferencia p50/p95 quedó en 78,776/81,137 s para separación, 68,371/78,260 s para Basic Pitch y
78,813/98,803 s para MuScriptor. La política de inactividad produjo `deallocated` 335,908 s tras
terminar el job. También pasaron la cola mixta, la reutilización caliente, cuatro puntos de
cancelación, boot sin ACR/Key Vault y rechazo de checksum sin fallback CPU.

La evidencia completa está en [fase 7](../FASE_7_VALIDACION_FINAL_GPU_AZURE.md). Estos percentiles
aceptan el entorno preliminar, pero no constituyen un SLO productivo de disponibilidad regional.

## Rollback

Configurar `MTT_COMPUTE_CONTROL_BACKEND=none` y `MTT_COMPUTE_BACKEND=cpu`, mantener el almacén que
corresponda al entorno y arrancar el worker quality CPU. No se transforma ningún proyecto ni
artefacto. Para detener sólo la automatización Azure se detiene el controlador; nunca se elimina
la VM o sus discos como parte del rollback.
