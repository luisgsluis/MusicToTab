# Fase 3 — Almacenamiento del runtime GPU

**Fecha:** 27/08/2026  
**Resultado:** puerta superada; Premium SSD v2 adoptado

## Benchmark controlado

| Disco | Secuencial MiB/s | Aleatoria IOPS | Carga BS-RoFormer s | Mejora |
|---|---:|---:|---:|---:|
| e10 | 66.1 | 4067 | 21.7 | 0.0 % |
| p15 | 66.2 | 4063 | 18.7 | 13.4 % |
| p20 | 66.1 | 4064 | 18.8 | 13.3 % |
| pv2 | 148.0 | 3673 | 11.3 | 47.6 % |

P15/P20 no alcanzan la mejora mínima. Premium SSD v2 reduce la mediana de carga real de
BS-RoFormer un 47.6 % y supera la puerta del 20 %.

## Validación después de migrar

| Motor | Proceso→modelo | Objetivo p50 | Torch import | Carga modelo | Cumple |
|---|---:|---:|---:|---:|---|
| separation | 15.8 s | 20.0 s | 4.5 s | 5.3 s | sí |
| basic_pitch | 10.8 s | 15.0 s | 4.5 s | 0.5 s | sí |

- Disco activo: `disk-musictotab-gpu-runtime-pv2`, 128 GiB, 3000 IOPS, 125 MB/s, LUN 0,
  sin host caching.
- `fstab`, Docker y containerd usan el nuevo UUID; el primer boot y dos trabajos fríos terminaron
  correctamente y la VM acabó `deallocated`.
- El E10 original quedó intacto, desacoplado y disponible para rollback. Los tres discos de
  benchmark fueron eliminados.
- Coste de capacidad estimado: 12.15 USD/mes, incremento base de 2.55 USD/mes
  frente al E10. E10 factura operaciones; el cálculo usa 730 h/mes y la API Retail Prices.

## Decisión crítica

Se adopta Premium SSD v2 porque la mejora medida es material y de bajo coste. El ahorro absoluto
del microbenchmark es 10,3 s, inferior a 15 s, pero la regla era `15 s o 20 %` y se obtuvo 47,6 %.
La validación end-to-end es más importante: separación bajó a 15.8 s y
Basic Pitch a 10.8 s desde proceso hasta modelo listo, cumpliendo ambos
objetivos p50.

Evidencia estructurada: `docs/evidence/azure-gpu-phase3-summary.json`.
