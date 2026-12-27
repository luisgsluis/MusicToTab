# Despliegue preliminar de Azure

> **Actualización 28/08/2026:** la prueba de Azure Container Apps GPU serverless en `westeurope`
> se retiró porque tardó 344,5 s en entregar un worker utilizable. Sus recursos activos fueron
> eliminados. La VM desasignable de Spain Central descrita en ADR-0016 vuelve a ser la plataforma
> de referencia. La VM se crea desde la imagen generalizada de Compute Gallery
> `mtt_gpu_runtime_generalized/2.0.0`; el modo local CPU no cambia.

## Plataforma Container Apps de West Europe — retirada

- Grupo común: `musictotab` (su ubicación de metadatos no desplaza recursos).
- Web/API permanentes: App Service B1 con `alwaysOn`.
- GPU: `Consumption-GPU-NC8as-T4`, de cero a una réplica, sondeo cada 2 s y enfriamiento de 300 s.
- Cola y escalado: trabajos persistidos en PostgreSQL y scaler KEDA PostgreSQL.
- Artefactos: Blob Storage mediante identidad administrada; imágenes en ACR Premium con artifact
  streaming.
- Local: Compose y workers continúan en CPU, sin depender de Container Apps.

La plantilla de entrada es:

```text
infrastructure/azure/main-containerapps.bicep
```

Los despliegues deben mantener `deployMuscriptor=false` hasta que `huggingface-token` contenga un
token autorizado. No se admite un valor ficticio: la API debe anunciar MuScriptor como no
configurado hasta que también existan el servicio GPU y su bridge.

El entorno está desplegado en `spaincentral`, dentro del grupo `musictotab`. La API, la web y el
controlador comparten un App Service Plan B1; la VM GPU es `Standard_NC4as_T4_v3` y queda
desasignada sin demanda.

## Perfiles que deben permanecer separados

| Ámbito | Local CPU | Azure API | Azure worker GPU |
|---|---|---|---|
| Storage | `s3`/MinIO | `azure_blob` | `azure_blob` |
| Compute | `cpu` | `cuda` como contrato | `cuda` estricto |
| Control | `none` | `webhook` | `webhook` + callback |
| Quality jobs | exige heartbeat local | acepta worker frío | `quality`, concurrencia 1 |
| MuScriptor | `medium`, `cpu`, puerto 8222 | anuncia frío/listo | `medium`, `cuda`, aislado |

El Compose actual no cambia sus valores CPU. Las imágenes permanentes son
`apps/api/Dockerfile.azure` y `apps/web/Dockerfile.azure`. La GPU usa imágenes independientes:
`Dockerfile.separation-gpu`, `Dockerfile.basic-pitch-gpu`,
`Dockerfile.muscriptor-bridge-gpu` y `Dockerfile.muscriptor-gpu`.

## Contratos de cómputo

- API → controlador: `POST MTT_COMPUTE_CONTROL_URL`, schema 1, acción `ensure_running`, bearer común.
- Controlador/worker → API: `POST /v1/system/compute-status`, con estado y progreso de fase.
- Controlador/guest → API: `GET /v1/system/compute-demand`, schema 2. Expone el motor y, para
  Basic Pitch, el instrumento del trabajo GPU más antiguo. Sólo devuelve
  `safe_to_deallocate=true` si no existe trabajo GPU no terminal y las tres colas GPU están vacías.
- El reconciliador de la API repite activación y entrega idempotente cada 30 s mientras el trabajo
  siga pendiente. También recupera reintentos vencidos y etapas huérfanas tras 180 s, siempre que
  ningún heartbeat de worker declare ese identificador como activo.

El reconciliador del controlador se ejecuta cada 15 s. La API calcula la inactividad desde la última transición
persistida de un trabajo GPU y devuelve el umbral de 300 s. Una lectura fallida nunca autoriza apagar.

Docker y `HF_HOME` usan `disk-musictotab-gpu-runtime-pv2` (Premium SSD v2, 128 GiB, 3000 IOPS,
125 MB/s), montado en `/var/lib/musictotab`. No se usa `/mnt`: Azure vuelve a preparar ese árbol
efímero en cada boot y puede alterar el orden de unidades. Antes de iniciar un trabajo se debe
comprobar que `docker info` devuelve `DockerRootDir=/var/lib/musictotab/docker` y que la raíz de
containerd es `/var/lib/musictotab/containerd`. Ambos servicios declaran
`RequiresMountsFor=/var/lib/musictotab`. `hf-cache` pertenece al UID/GID 10001 y MuScriptor se
publica en la red Docker con el alias estable `muscriptor`.

El smoke del 26/08/2026 confirmó ambos contenedores `healthy`, Torch/CUDA sobre Tesla T4 desde los
dos contenedores, caché `medium` persistido y precarga quality en 442,7 s. Al finalizar, la raíz del
sistema estaba al 48 % y el disco persistente al 51 %.

## Configuración mínima posterior

La API necesitará, además de seguridad/TLS/retención de producción:

```text
MTT_STORAGE_BACKEND=azure_blob
MTT_AZURE_STORAGE_ACCOUNT_URL=https://<cuenta>.blob.core.windows.net
MTT_AZURE_STORAGE_CONTAINER=mtt-artifacts
MTT_QUALITY_PROFILE_ENABLED=true
MTT_COMPUTE_BACKEND=cuda
MTT_COMPUTE_CONTROL_BACKEND=webhook
MTT_COMPUTE_CONTROL_URL=https://<controlador>/api/activate
MTT_COMPUTE_CONTROL_TOKEN=<secreto-largo>
MTT_COMPUTE_IDLE_SECONDS=300
```

Los workers GPU preparados añaden:

```text
MTT_QUEUE_NAME=mtt:queue:gpu:<separation|basic-pitch|muscriptor>
MTT_WORKER_ENGINE=<separation|basic_pitch|muscriptor>
MTT_WORKER_ENGINE_CLASS=<separation|mono_transcription|muscriptor>
MTT_WORKER_PREWARM_MODE=<separation|basic_pitch|muscriptor>
MTT_WORKER_MAX_JOBS=1
MTT_COMPUTE_STATUS_URL=https://<api>/v1/system/compute-status
MTT_MUSCRIPTOR_DEVICE=cuda
```

El entorno local no usa estas colas GPU: conserva `mtt:queue:quality`, CPU y el número de cores
configurado. En Azure, `/usr/local/sbin/musictotab-gpu-prepare-phase4` crea los cuatro contenedores
por digest durante mantenimiento y `musictotab-gpu-phase4.service` inicia sólo el solicitado. El
rollback inmediato es `/usr/local/sbin/musictotab-gpu-rollback-phase4` y vuelve al runtime
monolítico de fase 2.

## Despliegue por ámbito

El punto de entrada mantenido es `scripts/deploy_azure.ps1`. No se deben volver a encadenar builds,
reinicios y Run Commands manuales. El script calcula hashes separados para web, API y GPU, guarda
la última entrega verificada en `.azure-local/deploy-state.json` y acepta cuatro ámbitos:

```powershell
# Recomendado: despliega sólo los ámbitos cuyo contenido cambió.
pwsh -File scripts/deploy_azure.ps1 -Scope Auto

# Fuerza únicamente API y web; no enciende la VM.
pwsh -File scripts/deploy_azure.ps1 -Scope AppService

# Fuerza los tres workers GPU; no recompila API ni web.
pwsh -File scripts/deploy_azure.ps1 -Scope Gpu

# Entrega completa.
pwsh -File scripts/deploy_azure.ps1 -Scope All
```

`Auto` trata como compartidos `pyproject.toml`, `uv.lock`, core, esquema y observabilidad: un cambio
en ellos actualiza tanto API como GPU. Los cambios exclusivos de `apps/web` o `apps/api` no
encienden la T4. Los cambios del orquestador, adaptadores o notación sí recompilan las tres imágenes
GPU para mantener una revisión coherente.

Antes de un build se crea un contexto temporal limpio y acotado a 100 MiB, sin datos, caches,
credenciales ni artefactos locales. Los builds se envían en paralelo a ACR y se esperan por ID. La
ruta App Service conserva las imágenes anteriores y las restaura si falla el health check. La ruta
GPU exige que la VM esté desasignada, pausa el controlador, usa Managed Run Command asíncrono y
siempre vuelve a desasignar la VM en la limpieza.

El actualizador GPU hace un preflight de 40 GiB libres. Como el disco de 128 GiB no admite dos
generaciones CUDA completas, elimina los contenedores de workers detenidos y sólo las imágenes no
referenciadas; el daemon MuScriptor y su caché se conservan. Las etiquetas anteriores permanecen
inmutables en ACR y el script remoto las vuelve a preparar automáticamente si falla la nueva
generación.

## Mantenimiento seguro de la VM

1. Detener `func-mtt-65tlvuvp` y esperar al menos 60 s para drenar una reconciliación ya iniciada.
2. Arrancar la VM y esperar `PowerState/running` y WALA `Ready`.
3. Ejecutar comandos acotados; ningún `systemctl stop`, pull o preparación puede quedar sin timeout.
4. Ejecutar primero el bootstrap versionado y después `musictotab-gpu-prepare-phase4`.
5. Verificar digests, permisos `0600`, unidades y contenedores detenidos antes de actualizar la API.
6. Para publicar una imagen, ejecutar `waagent -deprovision+user -force`, limpiar cloud-init,
   generalizar la VM y crear una versión **Generalized** en Compute Gallery. Una imagen
   Specialized conserva `customData` y no es candidata válida.
7. Recrear/desplegar la VM con `gpuImageId`; volver a aplicar la plantilla para restaurar el rol
   mínimo del controlador, ligado al nuevo recurso VM.
8. Desasignar la VM y volver a arrancar el controlador.

Run Command es una herramienta de mantenimiento, no parte del camino de trabajos. La imagen HPC
tenía `Extensions.GoalStatePeriod=300`; con el valor normalizado a 6 s, Managed Run Command volvió
a entregar salida persistida de forma estable. Action Run Command sólo admite un script
concurrente y no permite cancelar una ejecución ya iniciada, por lo que todos los comandos deben
ser idempotentes y acotados. Antes de crear otro comando administrado se eliminan sólo las sondas
terminadas conocidas; nunca se usa un nombre genérico ni se asume que una ejecución colgada puede
cancelarse.

## Aceptación validada

1. `uv lock --check`, Ruff, Mypy, pytest, ESLint, build Next y Bicep están verdes.
2. Las imágenes por motor están fijadas por digest y la VM usa la imagen generalizada 2.0.0.
3. CUDA/T4, ONNX, precarga selectiva y heartbeat se validaron sin red en el boot normal.
4. Treinta trabajos fríos y la matriz funcional final terminaron correctamente.
5. Cancelación durante asignación, boot, carga e inferencia pasó 4/4.
6. La desasignación real ocurrió 335,908 s después de terminar el job.
7. Los percentiles y costes están en
   [fase 6](../FASE_6_CAPACIDAD_COSTE_GPU_AZURE.md) y
   [fase 7](../FASE_7_VALIDACION_FINAL_GPU_AZURE.md).

Para una entrega comercial siguen siendo necesarios un soak de varias franjas/días, alertas de
capacidad regional y un scan autorizado de las imágenes. No son bloqueantes del prototipo actual.
