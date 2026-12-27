# Seguridad y privacidad (§13)

Estado de los controles y qué es de aplicación / código vs. de despliegue.

## Controles implementados en el código

- **Subida por URL firmada** con caducidad (`MTT_PRESIGN_EXPIRE_SECONDS`) y **validación del tipo real**
  de archivo por firma de bytes (`sniff_audio_mime`), además del MIME declarado (T1).
- **Aislamiento lógico por usuario y proyecto**: todos los endpoints comprueban la propiedad
  (`get_owned_project` / `get_owned_track` / `get_owned_job`); un usuario no ve ni toca recursos de
  otro (404) (T2, parcial).
- **Límites de ingesta** (T3): tamaño máximo (`MTT_MAX_UPLOAD_BYTES`, 200 MB por defecto), duración
  máxima (`MTT_MAX_DURATION_SECONDS`, 15 min) y validación de decodificación en el preproceso
  (audio corrupto/sin señal → fallo no recuperable con diagnóstico).
- **Declaración obligatoria de derechos** al crear un proyecto (`rights_confirmed`) y **sin
  publicación automática** de derivados (T4, §13.3).
- **Consentimiento de entrenamiento explícito** (`training_consent`, por defecto `False`): el audio
  del usuario no se usa para entrenar salvo consentimiento; `MTT_ALLOW_TRAINING_DEFAULT=False` es la
  política global (T6, §13.4).
- **Borrado**: del proyecto (retira acceso a originales y derivados), de assets/stems, de pistas
  (cascada) y de trabajos (conserva partituras). **Retención**: `mtt_core.retention.apply_retention`
  caduca stems/previews/exportaciones según `MTT_RETENTION_DERIVED_DAYS` (T5, §13.2).
- **Cifrado en reposo**: `MTT_S3_SERVER_SIDE_ENCRYPTION=AES256` activa SSE-S3 en todas las subidas al
  almacén de objetos (T2).
- **Registro de accesos sensibles**: se registra la emisión de URLs de descarga del audio original y
  los borrados (`access.original_download_url_issued`, `project.deleted`, `asset.deleted`,
  `track.deleted`) (T7).
- **Identidad y sesión web**: Google Identity Services obtiene una credencial OpenID Connect que la
  API valida en servidor (firma, emisor, audiencia y correo verificado). La aplicación crea o enlaza
  el usuario por el identificador estable `sub` de Google y emite un JWT propio de 24 horas en la
  cookie `HttpOnly` `mtt_session`; la credencial de Google no se guarda en el navegador ni en la
  base de datos. Las peticiones mutables autenticadas por cookie exigen double-submit CSRF
  (`mtt_csrf` + `X-CSRF-Token`); SSE usa la cookie con credenciales. Login/logout, CSRF y expiración
  están cubiertos por tests. Una respuesta `401` en una pantalla protegida redirige a `/login` sin
  mostrar el error técnico. Los clientes API pueden seguir usando Bearer sin cookie.
- **Proyectos privados y demos**: las consultas filtran siempre por `owner_id`. Al completar el
  primer acceso con Google se crea, de forma idempotente, una copia lógica privada de cada proyecto
  marcado como demo. Los assets de demo son compartidos e inmutables para no duplicar audio, pero
  pistas, eventos, trabajos posteriores y nuevos proyectos pertenecen exclusivamente al usuario.
- **Bypass local temporal**: `MTT_AUTH_DISABLED=True` omite sesión y CSRF sólo en entornos de
  desarrollo/prueba y usa un propietario técnico único. La validación de configuración impide
  arrancar producción con este valor; no debe exponerse el servicio local a una red no confiable.

## De despliegue (configuración de infraestructura, no de código)

- **Cifrado en tránsito (TLS)**: terminar TLS en el balanceador/ingress delante de la API y del
  almacén de objetos y configurar `MTT_COOKIE_SECURE=True`. En Kubernetes, cert-manager + Ingress
  TLS. (T2)
- **Tokens con caducidad explícita y credenciales de mínimo privilegio para los workers** (T3): los workers
  deben usar credenciales S3 distintas de la API, con permisos acotados a los prefijos que necesitan
  (lectura de `assets/`, escritura de `stems/`, `jobs/`). Configurar vía variables `MTT_S3_*` propias
  del contenedor de worker y una política de bucket por prefijo. La rotación de credenciales y los
  JWT de sesión (`MTT_JWT_EXPIRE_MINUTES=1440`) se gestionan en despliegue.
- **Escaneo antivirus de archivos subidos**: integrar un escáner (p. ej. ClamAV) como paso previo al
  preproceso en producción; el MVP valida tipo, tamaño y decodificación pero no hace escaneo AV.
- **Lifecycle del bucket**: además de `apply_retention`, configurar reglas de lifecycle de
  S3/MinIO sobre los prefijos `*/stems/`, `*/preview.*` y `*/exports/` para el borrado físico
  diferido.

## Referencias

- Configuración: [.env.example](../.env.example) · [packages/core/src/mtt_core/config.py](../packages/core/src/mtt_core/config.py)
- Retención: [infrastructure/retention.py](../infrastructure/retention.py)
