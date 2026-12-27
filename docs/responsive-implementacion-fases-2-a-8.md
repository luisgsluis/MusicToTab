# Implementación responsive de MusicToTab — fases 2 a 8

Fecha de cierre local: 28 de agosto de 2026  
Plan de referencia: [plan-ejecucion-responsive-movil.md](./plan-ejecucion-responsive-movil.md)  
Diseño de referencia: [diseno-responsive-movil.html](./diseno-responsive-movil.html)

## Resultado

Las fases 2 a 7 están implementadas y la validación automática local de la fase 8 está completada. MusicToTab conserva una única base de componentes para móvil, tableta y escritorio; no se ha creado una aplicación móvil paralela.

No se ha modificado ni desplegado ningún recurso de Azure. La validación pública, la comparación CPU/GPU y el despliegue quedan diferidos hasta que el usuario valide esta versión local.

## Fase 2 — Proyectos y creación

- La biblioteca de proyectos es la superficie inicial y mantiene filas compactas en escritorio y controles táctiles en móvil.
- La creación usa un diálogo propio de dos pasos: archivo y título; autorización y métricas.
- El título se propone desde el nombre del archivo y permanece editable.
- El borrador, el archivo seleccionado en memoria y los errores sobreviven al retroceso entre pasos y al cierre accidental del diálogo durante la sesión.
- Abrir, renombrar y borrar se concentran en un menú contextual accesible por tacto, ratón y teclado.
- `AppDialog` actúa como modal en escritorio y como hoja inferior en móvil, con trampa y restauración de foco.

## Fase 3 — Trabajos y progreso

- `JobCenter` concentra la representación de trabajos activos, terminales y anteriores.
- El trabajo activo muestra tiempo transcurrido, porcentaje, fase, pipeline y acciones válidas para su estado.
- Una cápsula persistente mantiene el progreso accesible fuera de la vista Trabajos en móvil.
- Los badges distinguen trabajos activos y fallidos.
- Cancelar, reanudar y borrar usan diálogos propios y reflejan el resultado real de la API.
- La conexión SSE se recupera tras una interrupción. Al completar, la aplicación propone Audio o MIDI según el tipo de operación, pero aplaza el cambio si el usuario está interactuando con un control o un diálogo.

## Fase 4 — Audio

- El mezclador se adapta como filas densas en escritorio y tarjetas táctiles en móvil/tableta.
- El transporte global incluye reproducir/pausar, detener, tiempo, duración y posicionamiento arbitrario sobre la forma de onda.
- Tono y ajustes secundarios se ofrecen en un segundo nivel para no saturar la barra principal.
- El espectro compacto puede ampliarse y mantiene la representación por frecuencia y nivel.
- Cada pista permite incluirla en la mezcla, silenciarla, aislarla, transcribirla y descargarla en MP3 desde una hoja de acciones.
- Al terminar o detener la reproducción se silencian todas las fuentes para evitar notas o audio residuales.

## Fase 5 — MIDI

- Se separan dos conceptos: pistas incluidas en la mezcla y pista enfocada para visualizar o configurar.
- El transporte móvil conserva posición, velocidad y tono sin reiniciarse al cambiar de vista.
- Las visualizaciones automáticas se mantienen: piano roll para piano, tablatura para bajo y guitarra, batería para percusión y partitura para voz.
- El piano roll conserva caída vertical, colores diferenciados por mano e iluminación con la geometría exacta de cada tecla.
- En móvil usa un rango activo legible, con opción de mostrar las 88 teclas.
- El modo interpretación aprovecha el apaisado sin bloquear la orientación.
- Exportar MIDI y PDF y elegir visualización están disponibles desde las acciones de la pista enfocada.
- El cierre, parada y final de reproducción ejecutan el apagado de notas MIDI.

## Fase 6 — Tableta y escritorio

- Hasta 1024 px se priorizan controles táctiles y el escenario central, usando drawers para Preparar y Trabajos.
- Entre 900 y 1199 px Preparar puede ocultarse para recuperar superficie útil.
- Portátiles de poca altura usan una densidad vertical específica.
- Desde 1200 px se mantienen los tres paneles y sus regiones de scroll independientes.
- Cambiar dinámicamente entre tamaños no reinicia la selección de pistas ni la posición del transporte.

## Fase 7 — Calidad transversal

- Los diálogos y hojas gestionan foco, tecla Escape y restauración del elemento que los abrió.
- Se añadieron nombres accesibles, regiones de estado y mensajes de pérdida y recuperación de conexión.
- `prefers-reduced-motion` desactiva o minimiza transiciones no esenciales.
- Se cubren contraste forzado, texto funcional y reflujo equivalente a zoom del 200 %.
- El estado offline no oculta el contenido existente y la reconexión reactiva el seguimiento de trabajos.
- Los temporizadores, listeners, fuentes de audio y notas activas se limpian al finalizar o desmontar.

## Fase 8 — Evidencia local

| Comprobación | Resultado |
|---|---|
| Suite Python completa | 225 aprobadas, 1 omitida |
| Responsive Chromium | 91 aprobadas, 77 omitidas por diseño de la matriz |
| Responsive WebKit | 4 aprobadas |
| ESLint | Sin errores ni advertencias |
| Build Next.js de producción | Correcto |

La matriz Chromium cubre 360 × 800, 390 × 844, 430 × 932, 844 × 390, 768 × 1024, 1024 × 768, 1366 × 768 y 1920 × 1080. Las pruebas funcionales más costosas se ejecutan en el viewport de referencia y el resto de perfiles verifica estructura, overflow, densidad y accesibilidad. WebKit cubre teléfono y tableta para los controles de audio, sliders, escenario MIDI, teclado y exportaciones.

La suite Python conserva la cobertura de contratos críticos ya existentes, entre ellos cancelación y purga de procesos, separación en seis stems, MuScriptor medium y partitura de piano con claves de Sol y Fa.

Comandos de reproducción:

```powershell
cd C:\MyData\MusicToTab
.venv\Scripts\python.exe -m pytest -q

cd C:\MyData\MusicToTab\apps\web
npm run lint
npm run build
npm run test:responsive
npm run test:responsive:webkit
```

## Limitaciones y validación pendiente del usuario

- No había un Android, iPhone ni iPad físico conectado; se validaron emulación Chromium y motor WebKit. Safe areas y flujo táctil están cubiertos, pero conviene una pasada física.
- La automatización del navegador usa audio y MIDI sintéticos. Un navegador headless no puede certificar de forma perceptual la calidad audible, el timbre de SoundTouch, los samples MIDI ni la sincronía que percibe una persona.
- Los motores CPU y sus contratos se validan en la suite Python, pero esta ejecución no procesó una canción real completa de cuatro minutos de principio a fin desde la UI.
- No se comparó el comportamiento con la GPU ni se hizo smoke test público porque Azure fue excluido expresamente.

## Criterio de aceptación local

La implementación está lista para la fase de validación manual local del usuario. Antes de desplegar se recomienda comprobar en un teléfono real, con un proyecto de separación y otro de transcripción:

1. Navegación con una mano y apertura/cierre de drawers.
2. Mezcla simultánea, seek, pitch, mute y solo.
3. Piano roll, iluminación del teclado, rotación y modo interpretación.
4. Cancelación de un trabajo real y ausencia de procesos residuales.
5. Descargas MP3, MIDI y PDF.

Tras esa aceptación podrá prepararse una entrega Azure independiente, con su propio smoke test y rollback.
