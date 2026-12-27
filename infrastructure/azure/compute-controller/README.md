# Azure GPU compute controller

Microservicio HTTP mínimo que implementa el contrato de ADR-0016. `POST /api/activate` garantiza
que la VM esté arrancada; un reconciliador interno consulta cada 15 segundos la demanda persistida
y la desasigna tras cinco minutos realmente ociosa. `GET /healthz` es la sonda de App Service.

El controlador usa identidad administrada. En el despliegue se crea un rol personalizado limitado
a `Microsoft.Compute/virtualMachines/read`, `instanceView/read`, `start/action` y
`deallocate/action` sobre la VM.
No necesita credenciales de Azure en variables de aplicación.

El bearer debe ser el mismo secreto largo configurado en API y worker; en Azure se suministra
mediante referencia a Key Vault. La lógica está separada en `controller_core.py`; `function_app.py`
se conserva sólo como adaptador opcional y la imagen de producción ejecuta `server.py` en el mismo
plan B1 permanente de API y web.
