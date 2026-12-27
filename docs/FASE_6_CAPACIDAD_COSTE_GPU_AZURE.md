# Fase 6 — Capacidad, política de encendido y coste

**Estado:** completada  
**Fecha:** 28/08/2026

## Capacidad y asignación

La VM T4 permanece sin zona, proximity placement group ni Capacity Reservation. Esto maximiza las
opciones de asignación de Spain Central y evita pagar hardware reservado cuando no hay uso. La
cuota `Standard NCASv3_T4 Family vCPUs` está en 4/4: permite esta VM, pero no una segunda T4. El
consumo de cuota permanece mientras existe la VM aunque su estado sea `deallocated`; no equivale a
facturación de cómputo.

Los ciclos finales no registraron `AllocationFailed`. El Activity Log sí conserva respuestas 409
de solicitudes de start concurrentes: son carreras idempotentes entre activación y reconciliación,
no falta de capacidad. El controlador se corrigió para reutilizar el mismo `boot_id`; los trabajos
posteriores tuvieron una única secuencia lógica de activación.

## Encendido y escala a coste mínimo

- El Function Controller está `Running`, `alwaysOn=true` y usa la imagen
  `mtt-compute-controller:20260828-phase7-v1`.
- La VM se arranca inmediatamente después de persistir un trabajo GPU.
- Una lectura dudosa de demanda nunca permite apagar.
- La prueba real terminó un job y observó `deallocated` 335,908 s después: 300 s de gracia más el
  ciclo de reconciliación/desalojo de Azure.
- No se implementa arranque especulativo al subir audio: reduciría latencia aparente, pero cobraría
  GPU para proyectos que quizá no generen un trabajo.

## Coste

Precios de consumo Linux consultados el 28/08/2026 en la API oficial Azure Retail Prices, USD sin
impuestos ni descuentos:

| Componente | Precio usado | Estimación mensual |
|---|---:|---:|
| VM `NC4as T4 v3` | 0,684 USD/h asignada | 0 USD de cómputo mientras está `deallocated` |
| App Service Linux B1 compartido | 0,018 USD/h | 13,14 USD/mes |
| PostgreSQL B1ms | 0,0199 USD/h | 14,53 USD/mes |
| PostgreSQL 32 GiB | 0,1369 USD/GiB-mes | 4,38 USD/mes |
| ACR Basic | 0,1666 USD/día | 5,07 USD/mes, más almacenamiento >10 GiB |
| Runtime Premium SSD v2 128 GiB | tarifa ya medida | 12,15 USD/mes |
| Disco SO Premium P6 | 11,227134 USD/mes | 11,23 USD/mes |

La base cuantificada es aproximadamente **60,50 USD/mes**, más Blob, IP pública, Key Vault,
Application Insights, backups/operaciones y almacenamiento extra de ACR/Gallery. Los discos de
prueba desacoplados aumentarán temporalmente esa cifra hasta autorizar su eliminación.

Con 0,684 USD/h y un job aislado que paga toda la gracia observada, el coste de GPU conservador es
aproximadamente 0,088 USD para separación, 0,079 USD para Basic Pitch y 0,086 USD para MuScriptor
en un audio de 176,9 s. Varios trabajos dentro de los cinco minutos amortizan el arranque y la
gracia, por lo que su coste unitario baja.

**Puerta de fase superada.** Evidencia:
[idle real](evidence/azure-gpu-phase7-idle.json) y
[resumen JSON](evidence/azure-gpu-phase6-summary.json).
