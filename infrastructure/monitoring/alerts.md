# Alertas y observabilidad (§14, T8/T10/T11)

## Métricas disponibles

La API expone métricas en formato Prometheus en **`GET /metrics`** (T8):

| Métrica | Tipo | Descripción |
|---|---|---|
| `mtt_jobs{state=...}` | gauge | Trabajos por estado (queued, running, retrying, failed, completed, cancelled…) |
| `mtt_jobs_in_stage{stage=...}` | gauge | Trabajos activos por etapa (preprocess…publish) |
| `mtt_audio_minutes_total` | gauge | Minutos de audio original ingeridos |
| `mtt_projects_total` / `mtt_tracks_total` / `mtt_exports_total` | gauge | Recuentos de entidades |
| `mtt_storage_bytes` | gauge | Bytes de audio almacenados |

Los **logs estructurados JSON** de las etapas (`stage.start/done/retry/failed` con `job_id`,
`stage`, `trace_id`) permiten derivar tiempo por etapa y errores por modelo (base de T8 completo y
del dashboard de coste T11).

## Scrape (Prometheus)

```yaml
scrape_configs:
  - job_name: mtt-api
    metrics_path: /metrics
    static_configs:
      - targets: ["api:8000"]
```

## Reglas de alerta sugeridas (T10)

```yaml
groups:
  - name: mtt
    rules:
      - alert: ApiDown
        expr: up{job="mtt-api"} == 0
        for: 2m
      - alert: ColaCreciente
        expr: sum(mtt_jobs{state="queued"}) > 50
        for: 10m
      - alert: TrabajosFallando
        expr: increase(mtt_jobs{state="failed"}[15m]) > 5
      - alert: AlmacenamientoAlto
        expr: mtt_storage_bytes > 5e11   # ~500 GB, ajustar
```

Alertas de **capacidad** (GPU sin memoria, espera excesiva) y de **calidad** (caída de confianza tras
cambiar un modelo) requieren métricas de los workers GPU y de evaluación, que llegan con la **Fase 4**
(F4.6–F4.7, F4.2). El **dashboard de coste por minuto** (T11) se construye combinando
`mtt_audio_minutes_total` con el tiempo por etapa de los logs y el coste de infraestructura.
