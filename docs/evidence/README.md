# Evidencias reproducibles

Este directorio conserva resultados pequeños y auditables generados por los scripts de
verificación. Los artefactos pesados (audio, imágenes y SBOM completos) permanecen fuera de Git.

- `quality-cpu-benchmark-preliminary.json`: benchmark local sobre audio procedural, sin corpus de
  terceros. Sirve para dimensionamiento preliminar; no representa calidad ni carga de producción.
- `baseline-fast-synthetic-v1/` y `baseline-quality-synthetic-v1/`: informes JSON/HTML congelados
  del contrato de evaluación y calibración. Sus predicciones son fixtures identificados como tales.
