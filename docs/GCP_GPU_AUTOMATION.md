# MusicToTab: GPU serverless en Google Cloud

## Arquitectura

Azure conserva la interfaz, API, PostgreSQL y Blob Storage. Un coordinador CPU ligero, alojado
en el App Service Plan existente, toma la máquina de estados durable y solicita la inferencia
del WAV normalizado al servicio GPU correspondiente. Para no superar el límite de 32 MiB de las
peticiones HTTP/1 de Cloud Run, el coordinador envía una URL SAS de lectura y vida corta; el
runtime GPU descarga el audio directamente desde Azure Blob y no lo persiste:

- `mtt-separation-gpu`: BS-RoFormer 6-stem y Mel-Band RoFormer Lead/Rhythm.
- `mtt-muscriptor-medium`: transcripción multiinstrumento con el único modelo habilitado.

Ambos servicios usan Cloud Run con una NVIDIA RTX PRO 6000 Blackwell (20 vCPU y 80 GiB),
concurrencia 1, máximo 1 instancia y mínimo 0. La base de datos no se abre a Google Cloud y no
se crea Cloud NAT, VPC ni IP de salida fija.
La instancia permanece activa durante la respuesta HTTP en streaming y puede escalar a cero al
terminar.

El protocolo de separación envía progreso real por ventanas antes del archivo de resultados. El
coordinador sigue escribiendo ese progreso en PostgreSQL, por lo que la UI conserva el mismo
contrato. La cancelación cierra la petición y marca el identificador remoto para abortar en la
siguiente ventana.

## Requisitos

- Proyecto: `musictotab-gpu-jgsl-20260830`.
- Región: `europe-west4`.
- `gcloud auth login` y `gcloud auth application-default login` completados.
- Facturación activa.
- Acceso aceptado a `MuScriptor/muscriptor-medium`.
- Token local de Hugging Face en `%USERPROFILE%\.cache\huggingface\token`.
- Sesión de Azure CLI con acceso al grupo `musictotab`.

## Procedimiento

Los scripts son idempotentes y separan las operaciones caras de las modificaciones de
infraestructura.

### 1. Bootstrap sin exportar credenciales personales

```powershell
./scripts/gcp/deploy_gpu.ps1 -Mode Bootstrap
```

Activa APIs y crea Artifact Registry, cuenta de servicio y el secreto aleatorio que protege la
comunicación Azure–Google.

### 2. Autorizar una sola vez el token gated de MuScriptor

```powershell
./scripts/gcp/deploy_gpu.ps1 -Mode Bootstrap -ProvisionHuggingFaceSecret
```

El token se envía directamente a Secret Manager. Cloud Build lo monta como secreto BuildKit:
no forma parte del contexto, del historial Docker ni de la imagen.

### 3. Compilar sólo lo que haya cambiado

```powershell
# Sólo separación
./scripts/gcp/deploy_gpu.ps1 -Mode BuildSeparation -ReleaseTag <tag>

# Sólo MuScriptor
./scripts/gcp/deploy_gpu.ps1 -Mode BuildMuscriptor -ReleaseTag <tag>

# Ambas imágenes
./scripts/gcp/deploy_gpu.ps1 -Mode Build -ReleaseTag <tag>
```

`.gcloudignore-gpu` reduce el contexto a paquetes Python, API mínima, orquestador e
infraestructura GCP. Los modelos de separación quedan fijados por checksum y el modelo medium
queda incorporado a la imagen para evitar descargas en cada arranque frío. Cada imagen mantiene
además una etiqueta `build-cache` con metadatos BuildKit inline: los cambios posteriores de
código reutilizan PyTorch y los pesos en vez de reconstruirlos.

### 4. Publicar las revisiones Cloud Run

```powershell
./scripts/gcp/deploy_gpu.ps1 -Mode Deploy
```

Las URLs y los digests seleccionados se guardan en `.gcp-deployment.json`, que está excluido de
Git. Cloud Run recibe el secreto mediante una referencia a Secret Manager.

La RTX PRO 6000 es el valor predeterminado. Para realizar un rollback operativo a L4 sin
recompilar las imágenes:

```powershell
./scripts/gcp/deploy_gpu.ps1 -Mode Deploy -GpuType nvidia-l4
```

### 5. Desplegar el coordinador Azure

```powershell
# Compila sólo el coordinador sin Torch ni modelos
./scripts/gcp/deploy_azure_coordinator.ps1 -Mode Build -ReleaseTag <tag>

# Crea/actualiza su App Service dentro del plan B1 existente
./scripts/gcp/deploy_azure_coordinator.ps1 -Mode Deploy -ReleaseTag <tag>

# Cambia la API al coordinador serverless y detiene el reconciliador Azure heredado
./scripts/gcp/deploy_azure_coordinator.ps1 -Mode Activate
```

`All` encadena las tres acciones, pero en producción se recomienda mantener `Activate` separado
para poder validar antes los dos endpoints GPU y la salud del coordinador. Tras activarlo se
ejecuta el smoke funcional; si falla, el rollback devuelve inmediatamente la API al webhook.
Detener `func-mtt-65tlvuvp` es obligatorio: su temporizador consulta la misma cola y volvería a
arrancar la VM Azure aunque la API ya estuviera configurada como `serverless`.

El script usa identidad administrada para extraer la imagen de ACR y carga los app settings desde
un JSON temporal que elimina inmediatamente. Esto evita que `az.cmd` interprete los paréntesis de
las referencias de Key Vault o el separador `DOCKER|...` en Windows.

### 6. Smoke funcional sin tocar proyectos existentes

```powershell
# Prueba completa de ambos engines
./scripts/gcp/smoke_deployment.ps1 -Engine Both

# Prueba aislada de un engine
./scripts/gcp/smoke_deployment.ps1 -Engine Separation
./scripts/gcp/smoke_deployment.ps1 -Engine Transcription
```

El script crea un proyecto temporal con una secuencia armónica corta, recorre la misma API y cola
que la interfaz, espera el resultado y elimina en `finally` el proyecto, sus assets y cualquier job
que siga activo. Así fuerza una inferencia real y no confunde un `/healthz` correcto con un modelo
que todavía no haya podido cargar sus pesos.

## Seguridad

- Cloud Run acepta HTTPS desde Azure, pero la aplicación rechaza cualquier inferencia sin el
  secreto rotatorio `mtt-remote-gpu-token`.
- MuScriptor está detrás de un proxy en streaming; su servidor oficial no queda expuesto.
- Google Cloud nunca recibe credenciales permanentes de PostgreSQL ni de Azure Storage. Cada
  inferencia recibe sólo un SAS de lectura, limitado al blob de entrada y con caducidad.
- El runtime valida HTTPS y el dominio `*.blob.core.windows.net`, no sigue redirecciones y
  rechaza fuentes que superen 200 MB para evitar SSRF y descargas sin límite.
- El token de Hugging Face sólo se usa durante Cloud Build.
- Las imágenes se ejecutan con UID 10001, una petición concurrente y una única GPU.

## Validación y rollback

1. Comprobar `/healthz` en el coordinador y `/health` en ambos servicios sin mantener instancias
   mínimas.
2. Activar el backend `serverless` en la API.
3. Ejecutar `smoke_deployment.ps1 -Engine Both`: comprueba los seis stems y eventos MIDI no vacíos.
4. Crear un trabajo desde la UI, verificar progreso por ventanas y Cancelar.
5. Validar una canción de hasta cinco minutos.
6. Activar la API y desasignar la VM Azure sólo después de las pruebas.

Rollback inmediato:

- Restaurar en la API `MTT_COMPUTE_CONTROL_BACKEND=webhook` y su URL anterior.
- Iniciar de nuevo `func-mtt-65tlvuvp`.
- Arrancar la VM GPU Azure.
- Mantener el coordinador remoto detenido. Los trabajos siguen siendo filas idempotentes en
  PostgreSQL y el reconciliador puede recuperarlos.

Las revisiones de Cloud Run son inmutables por digest. Para volver a una imagen anterior basta
con desplegar su tag/digest y no es necesario recompilar.
