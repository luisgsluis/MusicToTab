# Fase 5 — Imagen de VM preparada y boot mínimo

**Estado:** completada  
**Fecha:** 28/08/2026  
**Región:** Spain Central

## Resultado

La VM `vm-musictotab-gpu` se recreó desde la imagen generalizada e inmutable de Azure Compute
Gallery `mtt_gpu_runtime_generalized/2.0.0`. El arranque normal ya no instala paquetes, repara
Docker ni ejecuta `customData`: kernel, driver NVIDIA, Docker/containerd, NVIDIA Container Toolkit,
unidades systemd y runtime por motor están dentro de la imagen.

La configuración activa es:

- SO en Premium SSD P6;
- runtime y cachés en `disk-musictotab-gpu-runtime-pv2`, montado en
  `/var/lib/musictotab`;
- raíz de Docker en `/var/lib/musictotab/docker` y containerd en
  `/var/lib/musictotab/containerd`;
- Tesla T4 con driver 580.173.02;
- imágenes y pesos preparados por digest, sin pulls en el boot ordinario.

## Medidas

- `systemd-analyze`: 25,557 s de boot del sistema.
- containerd: 4,236 s; Docker: 5,550 s.
- Diez ciclos fríos por cada motor sobre la misma versión 2.0.0, todos correctos.
- `VM Running → NVIDIA ready` p50/p95:
  - separación: 13,097/19,494 s;
  - Basic Pitch: 9,451/17,920 s;
  - MuScriptor: 10,116/18,333 s.
- La verificación administrada de la VM confirmó `cloud-init=done`, mount, Docker root,
  driver y servicios activos.

Se mantuvo cloud-init: eliminarlo ahorraba poco y podía impedir el aprovisionamiento correcto de
una instancia nueva desde una imagen generalizada. El tramo `NVIDIA → proceso` ronda 21 s porque
incluye el orden de activación del runtime selectivo, pero el objetivo de producto completo sí se
cumple.

## Seguridad, recuperación y rollback

Una prueba con checksum erróneo produjo fallo explícito y restauró después la versión válida; no
hubo fallback CPU silencioso. La identidad de la VM conserva únicamente acceso a blobs, ACR y los
secretos necesarios. La imagen anterior puede reconstruirse desde el snapshot
`snap-musictotab-gpu-os-phase4-20260828`; la versión 2.0.0 de Gallery es la fuente reproducible del
runtime actual.

Los discos y snapshots candidatos sustituidos se han dejado sin adjuntar: su eliminación requiere
autorización destructiva explícita. No participan en el arranque ni contienen el runtime activo.

**Puerta de fase superada.** Evidencia: [resumen JSON](evidence/azure-gpu-phase5-summary.json),
[30 ciclos fríos](evidence/azure-gpu-phase7-cold.json) y
[métricas](evidence/azure-gpu-phase7-timing-summary.json).
