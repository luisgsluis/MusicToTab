# Runbook de despliegue y migraciones

## Precondiciones

1. Construir las tres imágenes con los digests declarados en sus Dockerfiles.
2. Generar SBOM: `docker sbom <imagen> --format spdx-json --output <imagen>.spdx.json`.
3. Bloquear la entrega si `docker scout cves --only-severity critical --exit-code 1 <imagen>`
   devuelve vulnerabilidades críticas con corrección disponible. Una excepción requiere riesgo,
   owner, caducidad y compensación documentados; no se acepta de forma implícita.
4. Validar la configuración con `MTT_ENVIRONMENT=production`. El proceso debe rechazar secretos
   de desarrollo, cookies o endpoints sin TLS, cifrado S3 ausente y retención indefinida.
5. Crear y comprobar un backup restaurable de PostgreSQL antes de ejecutar Alembic.

## Despliegue

1. Ejecutar una única tarea de migración con la misma imagen/digest que la API:
   `alembic -c infrastructure/migrations/alembic.ini upgrade head`.
2. Comprobar `alembic -c infrastructure/migrations/alembic.ini current` y conservar su salida.
3. Arrancar API y workers sólo tras finalizar la tarea de migración con código 0. Compose modela
   esta dependencia mediante `service_completed_successfully`.
4. Verificar `/readyz`, `/v1/system/capabilities` y que cada worker previsto publica un heartbeat.
5. Ejecutar un trabajo smoke `fast`; para `quality`, confirmar hashes de pesos y dispositivo antes
   de aceptar tráfico.

## Rollback

1. Detener nuevas ingestas y guardar el identificador de la revisión Alembic activa.
2. Revertir primero API/workers al digest anterior si la migración es compatible hacia atrás.
3. Si no lo es, restaurar el backup. Sólo usar `alembic downgrade <revision>` después de revisar
   el `downgrade()` concreto y confirmar que no elimina datos requeridos; las migraciones iniciales
   contienen operaciones destructivas y no son un mecanismo de recuperación de datos.
4. Repetir readiness, heartbeat y smoke. Registrar tiempos, pérdida de datos (debe ser cero) y la
   revisión finalmente activa.

## Simulacro local reproducible

Para comprobar la mecánica sin tocar la base de desarrollo, ejecutar desde PowerShell:

`./scripts/verify_migration_rollback.ps1`

El script crea un PostgreSQL efímero sin volumen persistente, migra hasta `0004`, revierte a
`0003`, reaplica `0004`, valida cada revisión y elimina el contenedor en `finally`. Este simulacro
comprueba la reversibilidad técnica de la última migración; no sustituye restaurar un backup real
antes de producción.
