# ADR-0017 — GPU serverless con Azure Container Apps en West Europe

**Estado:** retirada el 27/08/2026 tras la validación preliminar  
**Fecha:** 2026-08-27  
**Sustituye en Azure:** el control de VM descrito en ADR-0016; la ejecución local CPU sigue vigente

> **Retirada:** la validación funcional fue correcta, pero los 344,5 s hasta disponer del worker
> incumplieron el objetivo interactivo. Todos los recursos activos creados en West Europe se
> eliminaron y ADR-0016 vuelve a ser la arquitectura Azure de referencia. Este ADR y su evidencia
> se conservan únicamente para registrar el experimento y evitar repetirlo sin un cambio material.

## Contexto

La VM GPU desasignable reduce el coste ocioso, pero su arranque frío observado no cumple el
objetivo interactivo. La aplicación necesita mantener web y API siempre disponibles, mostrar el
progreso desde que se solicita capacidad y llevar la GPU a coste de cómputo cero cuando no hay
trabajos. La ubicación acordada para los nuevos componentes es `westeurope`.

## Decisión

1. Web y API continúan en un App Service Plan B1 con `alwaysOn`. PostgreSQL Flexible Server,
   Blob Storage, Key Vault, ACR Premium y el entorno de Container Apps se crean en West Europe.
   El grupo de recursos sigue llamándose `musictotab`; su campo de ubicación es sólo metadato y
   no determina dónde se ejecutan sus recursos.
2. El worker neuronal usa el perfil serverless `Consumption-GPU-NC8as-T4`, con una T4, ocho vCPU,
   56 GiB, `minReplicas=0`, `maxReplicas=1`, sondeo cada dos segundos y `cooldownPeriod=300`.
3. PostgreSQL es la fuente de demanda para KEDA. La consulta cuenta trabajos GPU no terminales;
   la inserción del trabajo provoca el escalado. La API persiste inmediatamente
   `waiting_for_compute` al 1 %, de modo que REST/SSE muestran la preparación sin depender de que
   exista ya un contenedor.
4. En este backend `MTT_COMPUTE_CONTROL_BACKEND=serverless`: la API no llama al plano de control
   de una VM. KEDA crea y elimina réplicas; el contrato local `cpu` y el backend VM quedan
   disponibles para desarrollo y rollback, respectivamente.
5. BS-RoFormer/Basic Pitch comparten un worker GPU y MuScriptor permanece aislado. Los trabajos
   MuScriptor escalan a la vez un servicio GPU privado y un bridge CPU que espera a que el modelo
   esté listo antes de reclamar el trabajo. Las sondas de capacidades de la API no despiertan el
   servicio sólo por abrir la pantalla.
6. ACR es Premium y prepara artefactos de streaming para las imágenes GPU. El worker no precarga
   adaptadores ni publica la sonda Redis de capacidades antes de reclamar el trabajo: en el backend
   de base de datos esa publicación se descartaba y forzaba a materializar Torch, ONNX y el
   checkpoint sin aportar información. La UI puede así distinguir arranque de réplica, carga de
   modelo e inferencia. La imagen parte de Python slim porque el wheel CUDA de PyTorch ya contiene
   las bibliotecas CUDA de usuario; usar además una base CUDA las duplicaba.

## Evidencia inicial

El primer E2E de separación creó la réplica unos tres segundos después de persistir la demanda y
terminó correctamente con `device=cuda`, seis stems y reconstrucción consistente. La imagen v1
tenía 12.483.297.280 bytes expandidos: la descarga tardó 128,6 s y el trabajo completo 383,5 s,
aunque la inferencia de tres ventanas duró 4,0 s. Por tanto, Container Apps resuelve la asignación
rápida y el coste ocioso, pero una imagen pesada por sí sola no garantiza un inicio inferior a
30 s. La variante v3 redujo la imagen base a 9.653.657.309 bytes, desactivó la precarga y la sonda
Redis inútil, y repitió el E2E con artifact streaming listo. KEDA creó la réplica en el mismo
segundo y el runtime informó GPU/driver activo casi inmediatamente, pero el worker tardó 344,5 s
en arrancar y el trabajo 358,1 s en terminar; la inferencia CUDA necesitó sólo 3,7 s. No se declara
un SLO de 30 s: el cuello de botella medido continúa siendo la materialización de PyTorch/CUDA.
Tras completarlo se observaron cero réplicas a los 332,9 s de inactividad, coherente con los
300 s configurados más el tiempo de terminación del pod.

## Crítica y límites

- Escala a cero elimina el cómputo GPU ocioso, no los costes permanentes de App Service, base de
  datos, almacenamiento, Key Vault, ACR ni logs.
- El arranque depende de disponibilidad regional, descarga/streaming de capas e inicialización
  del framework. El progreso lo hace visible, pero no convierte un tiempo no medido en un SLO.
- Una sola réplica limita coste y evita competir por VRAM, a cambio de serializar la cola.
- MuScriptor `medium` necesita token y aceptación de licencia para obtener los pesos. Su licencia
  no comercial debe resolverse antes de un uso comercial.
- Los recursos anteriores de Spain Central se conservan durante la validación. Eliminarlos es una
  operación separada que requiere confirmación expresa tras completar los E2E.

## Rollback

La plataforma anterior permanece intacta. Para el desarrollo local se mantiene
`MTT_COMPUTE_BACKEND=cpu` y `MTT_COMPUTE_CONTROL_BACKEND=none`. Para retirar esta prueba basta
redirigir la web al API anterior y eliminar después los recursos West Europe de forma explícita;
no hay transformación de proyectos ni dependencia de Redis en Azure.
