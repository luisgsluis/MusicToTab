# MusicToTab — Baseline responsive local de la fase 0

Fecha: 28 de agosto de 2026  
Entorno: Next.js local + Chromium Playwright  
API y datos: fixtures locales deterministas; no se han iniciado GPU ni motores musicales.

## Resultado

- 25 pruebas superadas.
- 7 pruebas omitidas intencionadamente: la comprobación funcional común se ejecuta una vez en el móvil de referencia, no una vez por viewport.
- 0 pruebas fallidas.
- Lint correcto.
- Build de producción correcto.
- 0 despliegues o cambios en Azure.

## Matriz medida

| Perfil | Viewport | Documento | Altura del estudio | Overflows internos | Controles menores de 44 px |
|---|---:|---:|---:|---:|---:|
| Teléfono pequeño | 360 × 800 | 360 / 360 | 1.681 px | 10 | 49 |
| Teléfono de referencia | 390 × 844 | 390 / 390 | 1.690 px | 10 | 49 |
| Teléfono grande | 430 × 932 | 430 / 430 | 1.706 px | 7 | 49 |
| Teléfono horizontal | 844 × 390 | 844 / 844 | 390 px | 0 | 49 |
| Tableta | 768 × 1.024 | 768 / 768 | 1.024 px | 7 | 49 |
| Tableta horizontal | 1.024 × 768 | 1.024 / 1.024 | 768 px | 7 | 49 |
| Portátil | 1.366 × 768 | 1.366 / 1.366 | 768 px | 0 | 49 |
| Escritorio | 1.920 × 1.080 | 1.920 / 1.920 | 1.080 px | 0 | 49 |

“Documento” expresa `scrollWidth / clientWidth`. La igualdad en todos los casos demuestra que no existe overflow horizontal global. Los overflows internos siguen siendo deuda conocida de la composición actual.

## Deuda constatada

1. El mezclador mantiene filas de 570–620 px en los teléfonos verticales.
2. El transporte de audio puede necesitar más anchura que el panel disponible.
3. El shell móvil apila las áreas y eleva el estudio hasta aproximadamente dos pantallas.
4. Hay 49 controles con alguna dimensión inferior a 44 px cuando están cargados todos los stems, MIDI y trabajos.
5. Los controles M/S, volumen, transcripción y exportación concentran la mayor parte de la deuda táctil.

Estos valores son ahora presupuestos máximos de regresión. Una fase puede reducirlos, pero la suite fallará si vuelve a aumentarlos.

## Cobertura funcional añadida

- Lista de proyectos con nombre largo.
- Estudio con mezcla original y seis stems.
- Siete pistas MIDI MuScriptor.
- Trabajo preparando cómputo, completado y fallido.
- Capacidades de separación, MuScriptor y modelo especializado.
- Ausencia de overflow horizontal del documento en ocho viewports.
- Apertura de diálogos propios sin `confirm` nativo.
- Multiinstrumento primero y seleccionado por defecto.
- Captura local de screenshot y auditoría JSON por viewport.

## Ejecución local

Desde `apps/web`:

```powershell
npm run test:responsive
```

La orden arranca temporalmente Next.js en `127.0.0.1:3100`, instala interceptores de API locales, ejecuta la matriz y detiene el servidor al finalizar.

Resultados generados localmente, no versionados:

- `apps/web/e2e-results/responsive-baseline/*.json`
- `apps/web/e2e-results/responsive-baseline/*.png`
- `apps/web/playwright-report/index.html`

## Estado de la fase 0

**Completada en local.** La aplicación no cambia visualmente en esta fase. La red de seguridad queda lista para comenzar la fase 1, donde se implementará el shell adaptativo y la navegación por tareas.
