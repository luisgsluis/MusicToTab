# Evaluación reproducible de modelos

Este directorio implementa IM-301/302 sin incluir audio de terceros. El manifiesto exige licencia,
base jurídica de uso, hashes, partición y etiquetas por pieza. El harness produce JSON y HTML con
métricas agregadas y estratificadas.

## Contratos

- `manifest.schema.json`: contrato del corpus autorizado.
- `manifest.example.json`: plantilla que no apunta a material real.
- `fixtures/manifest.json`: corpus sintético mínimo para probar el evaluador.
- `fixtures/predictions.json`: salida quality simulada con metadatos de ejecución y confianza.
- `fixtures/predictions-fast.json`: salida fast simulada para el baseline de contrato preliminar.

Las anotaciones aceptan `notes`, `drums`, `beats`, `tempo_bpm` y `tablature`. Las predicciones
pueden añadir confianza por nota, `separation_metrics` (`sdr_db`, `sir_db`, `sar_db`, `bleed_db`)
y `resources` (`processing_seconds`, `peak_memory_mb`, `gpu_memory_mb`). El informe calcula
ECE/Brier y selecciona un umbral de revisión minimizando el coste de falsos aceptados frente al
coste de revisión.

## Ejecución

```powershell
.\.venv\Scripts\python.exe tests/model-evaluation/evaluate.py `
  --manifest tests/model-evaluation/fixtures/manifest.json `
  --predictions tests/model-evaluation/fixtures/predictions.json `
  --output-dir .codex-tmp/model-evaluation
```

El código de salida es distinto de cero si el manifiesto no declara derechos/licencia, un hash no
coincide con `--verify-assets`, faltan predicciones o se incumple `--baseline` y
`--max-regression`. Los informes congelados de `docs/evidence/baseline-*-synthetic-v1` son el
baseline del **contrato preliminar**. Validan el evaluador y sus regresiones; no son resultados de
inferencia ni constituyen un baseline de calidad musical de producto.
