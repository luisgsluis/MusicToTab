# Plan de ejecución del diseño responsive de MusicToTab

Fecha: 28 de agosto de 2026  
Documento de diseño de referencia: [diseno-responsive-movil.html](./diseno-responsive-movil.html)

## 1. Objetivo

Convertir la interfaz actual en una aplicación adaptativa cómoda en móvil sin mantener una versión móvil separada y sin degradar el estudio de escritorio.

La implementación conservará:

- El mismo proyecto, audio fuente, pistas, trabajos y API.
- La reproducción simultánea de varias pistas.
- La posición, tono, velocidad, selección y foco al cambiar de vista.
- La interfaz densa de tres paneles en pantallas grandes.
- El funcionamiento local con CPU y el funcionamiento Azure con GPU.

No se modificarán los motores de separación o transcripción durante este plan, salvo los contratos de UI necesarios para representar su estado.

## 2. Estrategia de entrega

La ejecución se divide en nueve fases, numeradas de 0 a 8. Cada fase debe cumplir este ciclo antes de iniciar la siguiente:

1. Implementación limitada al alcance de la fase.
2. Lint, comprobación de tipos y compilación de producción.
3. Pruebas responsive automáticas en los tamaños acordados.
4. Revisión visual y funcional local.
5. Generación de evidencia y artefacto local versionado.
6. Prueba del usuario y aceptación de la fase. El despliegue en Azure se reserva para la fase 8 y requerirá autorización expresa.

No se mezclarán cambios de infraestructura GPU ni de modelos con estas entregas. Cada imagen de Azure conservará una etiqueta independiente para permitir rollback inmediato.

### Estado de ejecución

| Fase | Estado | Evidencia |
|---:|---|---|
| 0 | Completada en local | [responsive-baseline-fase-0.md](./responsive-baseline-fase-0.md) |
| 1 | Completada en local | [responsive-shell-fase-1.md](./responsive-shell-fase-1.md) |
| 2 | Completada en local | Biblioteca, creación en dos pasos y menús adaptativos |
| 3 | Completada en local | Trabajos, progreso persistente y reconexión SSE |
| 4 | Completada en local | Mezclador, transporte, espectro y acciones táctiles |
| 5 | Completada en local | Laboratorio MIDI, vistas, foco e interpretación |
| 6 | Completada en local | Tableta, portátil y escritorio armonizados |
| 7 | Completada en local | Accesibilidad, resiliencia y movimiento reducido |
| 8 | Validación automática local completada; validación manual y Azure diferidos | [responsive-implementacion-fases-2-a-8.md](./responsive-implementacion-fases-2-a-8.md) |

La ejecución local de las fases 2 a 8 fue autorizada de forma continua. El despliegue y cualquier modificación de Azure permanecen fuera de esta entrega y requieren una petición posterior expresa.

## 3. Decisiones cerradas

- Una sola aplicación y un solo árbol de componentes.
- Escritorio ancho: Preparar, Pistas y Trabajos simultáneos.
- Teléfono: una sola de esas áreas visible y navegación inferior.
- Tableta: Pistas como superficie principal y las otras áreas en drawers.
- El transporte continúa siendo global dentro de cada tipo de pista.
- El trabajo activo dispone de una cápsula persistente fuera de la vista Trabajos.
- Cero desplazamiento horizontal del documento a partir de 360 px.
- Objetivos táctiles de al menos 44 × 44 px para acciones.
- Diálogos propios de MusicToTab; ningún `alert`, `confirm` o `prompt` nativo.
- Multiinstrumento continúa primero y seleccionado por defecto.
- No se bloquea la orientación del dispositivo.

## 4. Matriz común de validación

Todas las fases visibles se comprobarán como mínimo en:

| Perfil | Resolución | Orientación | Uso principal |
|---|---:|---|---|
| Teléfono pequeño | 360 × 800 | Vertical | Umbral mínimo soportado |
| Teléfono habitual | 390 × 844 | Vertical | Referencia principal |
| Teléfono grande | 430 × 932 | Vertical | Contenido y hojas inferiores |
| Teléfono horizontal | 844 × 390 | Horizontal | Modo interpretación |
| Tableta | 768 × 1024 | Vertical | Drawers y escenario central |
| Tableta horizontal | 1024 × 768 | Horizontal | Composición compacta |
| Portátil | 1366 × 768 | Horizontal | Escritorio de baja altura |
| Escritorio | 1920 × 1080 | Horizontal | Estudio completo |

Estados de datos obligatorios:

- Proyecto con nombre de archivo largo.
- Proyecto sin resultados.
- Seis stems más la mezcla original.
- Siete pistas MIDI.
- Trabajo preparando cómputo, ejecutándose, completado, fallido y cancelado.
- Canción larga y valores extremos de tono/velocidad.

## 5. Fases

### Fase 0 — Red de seguridad responsive

**Finalidad:** poder medir cada cambio y evitar regresiones silenciosas en escritorio.

Trabajo:

- Añadir una suite E2E de frontend con Playwright.
- Crear fixtures deterministas de proyecto, assets, tracks y trabajos sin depender de la GPU ni de una ejecución real.
- Añadir comandos `test:e2e` y `test:responsive`.
- Automatizar estas aserciones:
  - El documento no tiene overflow horizontal a 360, 390, 768, 1366 y 1920 px.
  - Las regiones y controles esperados están visibles según el viewport.
  - Ninguna acción primaria tiene un objetivo táctil inferior a 44 px en móvil.
  - Los diálogos nativos del navegador no existen.
  - Cambiar de vista no reinicia selección ni posición.
- Capturar baselines visuales de las pantallas actuales para comparación, sin convertir todas las pruebas en snapshots frágiles.
- Dejar preparados los comandos de CI, pero mantener su ejecución local hasta la fase 8, según la estrategia de validación acordada.

Archivos previstos:

- `apps/web/package.json`
- `apps/web/playwright.config.ts`
- `apps/web/e2e/fixtures/*`
- `apps/web/e2e/responsive.spec.ts`

Criterios de salida:

- Suite reproducible desde una sola orden.
- Resultado base documentado en toda la matriz y ejecutado localmente.
- Lint y build continúan verdes.
- Sin cambio funcional en producción.

Riesgo: bajo. Esta fase no modifica la experiencia del usuario.

---

### Fase 1 — Shell adaptativo y navegación por tareas

**Finalidad:** sustituir el apilado móvil actual por una estructura estable antes de tocar los reproductores.

Trabajo:

- Extraer la estructura de `projects/[id]/page.tsx` en componentes de shell.
- Introducir las vistas `prepare`, `audio`, `midi` y `jobs`.
- Sincronizar la vista con `?view=` para que Atrás, Adelante y los enlaces funcionen.
- Crear navegación inferior para teléfono con badges de pistas y trabajos.
- Crear drawers accesibles para Preparar y Trabajos en tableta.
- Mantener las tres columnas actuales desde 1.200 px.
- Mantener dos paneles entre 900 y 1.199 px, con Trabajos en drawer.
- Definir un shell `100dvh`, safe areas y una sola región desplazable por vista.
- Compactar la cabecera móvil: volver, título, runtime y menú.
- Ocultar los chips técnicos en móvil y moverlos a “Información del sistema”.
- Centralizar tokens responsive: alturas, breakpoints, touch targets, z-index y espaciado.

Componentes previstos:

- `ProjectStudioShell`
- `MobileStudioNav`
- `StudioDrawer`
- `CompactProjectHeader`
- `useStudioView`

Criterios de salida:

- Preparar, Audio, MIDI y Trabajos se alcanzan en un toque desde móvil.
- Recargar o usar Atrás restaura la vista.
- No hay scroll horizontal del documento en ningún viewport de la matriz.
- Escritorio conserva sus tres paneles y su scroll independiente.
- Las funciones actuales siguen disponibles aunque todavía usen su representación anterior dentro de cada vista.

Riesgo: alto. Es el cambio estructural más transversal; por eso precede al rediseño de contenido.

---

### Fase 2 — Proyectos y creación móvil

**Finalidad:** que la entrada a la aplicación sea breve y manejable con una mano.

Trabajo:

- Mostrar primero los proyectos existentes.
- Sustituir el formulario permanente por el botón “Nuevo proyecto”.
- Crear un flujo de dos pasos:
  1. Archivo de audio y título sugerido.
  2. Autorización obligatoria y métricas opcionales.
- Mantener un único audio fijo por proyecto.
- Hacer que la fila completa del proyecto sea navegable.
- Mover Renombrar y Borrar a un menú contextual de 44 px.
- Adaptar `AppDialog` a modal en escritorio y bottom sheet en teléfono.
- Conservar mensajes de error y progreso de subida al volver entre pasos.
- Preparar el formulario para subida reanudable en una fase posterior, sin cambiar todavía el backend.

Criterios de salida:

- Crear un proyecto a 360 px no requiere zoom ni desplazamiento horizontal.
- El nombre se sugiere desde el archivo, pero sigue siendo editable.
- Volver del paso 2 no pierde el archivo seleccionado.
- Abrir, renombrar y borrar funcionan con tacto, ratón y teclado.
- Escritorio mantiene una presentación compacta coherente.

Riesgo: medio. Se concentra en `/projects` y `AppDialog`.

---

### Fase 3 — Trabajos y progreso persistente

**Finalidad:** que el estado de una operación nunca desaparezca por cambiar de vista.

Trabajo:

- Extraer la cola a `JobCenter`.
- Crear tarjeta expandida para el trabajo activo con:
  - Tiempo transcurrido.
  - Porcentaje y barra.
  - Fase actual y pipeline.
  - Mensaje de preparación o avance musical.
  - Cancelar o reanudar según estado.
- Crear `JobProgressCapsule` persistente sobre la navegación móvil.
- Añadir badges de activos y fallidos en Trabajos.
- Agrupar trabajos terminales bajo “Anteriores”.
- Mantener mensajes genéricos durante preparación de infraestructura y mensajes reales durante procesado musical.
- Al terminar:
  - Separación activa la vista Audio.
  - Transcripción activa la vista MIDI.
  - No cambiar de vista si el usuario tiene un diálogo abierto o está manipulando un control.
- Verificar cancelación, muerte del proceso y purga con los contratos actuales.

Criterios de salida:

- Un trabajo activo es recuperable desde cualquier vista con un toque.
- El tiempo transcurrido continúa actualizándose aunque la cola no esté visible.
- Cancelar y reanudar muestran el estado real del backend.
- No hay cambios de vista inesperados durante interacción activa.
- Escritorio conserva la cola en el panel derecho.

Riesgo: medio-alto por la coordinación con SSE y las transiciones automáticas.

---

### Fase 4 — Mezclador y reproductor de audio móvil

**Finalidad:** eliminar la fila mínima de 570 px y hacer operativas todas las pistas desde teléfono.

Trabajo:

- Separar `AudioStemMixer` en:
  - Transporte global.
  - Analizador de espectro.
  - Colección de pistas.
  - Fila de escritorio.
  - Tarjeta móvil.
- Crear transporte móvil de dos niveles:
  - Nivel principal: Play/Pausa, Stop, tiempo, seek y duración.
  - Hoja de ajustes: pitch, restablecer y opciones del analizador.
- Mantener pitch por semitonos sin alterar velocidad ni timbre/formantes.
- Reducir el analizador a 88–104 px y permitir expansión.
- Crear tarjetas de pista con selección, nombre, tipo, nivel, waveform, volumen y menú.
- Pasar Mute, Solo, Transcribir y Descargar MP3 a una hoja contextual.
- Escribir “Silenciar” y “Solo” en móvil; conservar M/S con tooltip en escritorio.
- Hacer que la waveform permita posicionar la reproducción.
- Mantener selección múltiple y mezclado simultáneo.
- Garantizar parada completa de fuentes y procesadores al terminar o cambiar de vista.

Criterios de salida:

- Todas las acciones de una pista caben a 360 px sin scroll horizontal.
- Se pueden seleccionar y escuchar varias pistas simultáneamente.
- Seek, volumen y pitch son cómodos con tacto y no desplazan accidentalmente la página.
- El espectro sigue representando frecuencia y volumen en tiempo real.
- Al finalizar no quedan fuentes ni notas sonando.
- El mezclador de escritorio conserva la densidad actual.

Riesgo: alto por Web Audio, SoundTouch, canvas y sincronización de múltiples fuentes.

---

### Fase 5 — Laboratorio MIDI móvil

**Finalidad:** dar el espacio principal a la visualización sin perder selección múltiple ni controles avanzados.

Trabajo:

- Separar `MidiStudioPlayer` en transporte, selector de pistas, escenario y acciones.
- Reemplazar el rack lateral móvil por chips de pista:
  - Check para incluir en reproducción.
  - Toque en el nombre para establecer el foco visual.
  - Indicador claro de selección y foco como estados distintos.
- Mover la elección de visualización y las descargas al menú de la pista enfocada.
- Mantener las visualizaciones automáticas:
  - Piano: roll vertical.
  - Bajo/guitarra: tablatura.
  - Batería: kit.
  - Voz: partitura.
- Adaptar piano roll móvil:
  - Teclado fijo al pie del escenario.
  - Rango activo por defecto y opción de 88 teclas.
  - Azul para izquierda y verde para derecha.
  - Iluminación limitada exactamente a la geometría de cada tecla.
- Crear modo interpretación horizontal sin bloquear orientación.
- Preservar posición, velocidad, tono, selección y foco al rotar.
- Mantener generación PDF de piano con claves de Sol y Fa.
- Mantener `all-notes-off` al parar, finalizar, cambiar de proyecto o desmontar.

Criterios de salida:

- Las cuatro visualizaciones son legibles y operativas a 390 px.
- Varias pistas pueden sonar mientras una sola queda enfocada visualmente.
- El piano roll desciende suavemente y el teclado se ilumina sincronizado.
- Rotar no reinicia la canción ni cambia la mezcla.
- Descargar MIDI/PDF es accesible sin saturar el transporte.
- Escritorio conserva rack y escenario simultáneos.

Riesgo: muy alto. Es la fase de mayor complejidad visual y temporal.

---

### Fase 6 — Armonización de tableta y escritorio

**Finalidad:** evitar que el enfoque móvil produzca dos experiencias incoherentes.

Trabajo:

- Afinar los rangos 600–899, 900–1.199 y ≥1.200 px con container queries donde aporten valor.
- Reutilizar transporte, tarjetas, menús y estados sin duplicar lógica.
- Restaurar filas densas de audio y rack MIDI cuando existe anchura suficiente.
- Ajustar portátiles de poca altura para que cabecera, transporte y status bar no resten demasiado escenario.
- Permitir ocultar Preparar o Trabajos en escritorio compacto.
- Evaluar paneles redimensionables; incluirlos sólo si no comprometen persistencia ni accesibilidad.
- Unificar tooltip, focus, hover y active states.

Criterios de salida:

- No existen saltos abruptos o controles duplicados al cruzar breakpoints.
- Cambiar el tamaño de la ventana no reinicia audio ni estado.
- 1366 × 768 conserva un área central útil.
- 1920 × 1080 aprovecha el espacio sin estirar filas o textos en exceso.

Riesgo: medio.

---

### Fase 7 — Accesibilidad, rendimiento y resiliencia

**Finalidad:** cerrar requisitos no visibles pero críticos en dispositivos reales.

Trabajo:

- Auditoría de teclado, lector de pantalla, foco y ARIA.
- Contraste AA y texto funcional mínimo de 12–13 px.
- `prefers-reduced-motion` en diálogos, drawers, notas y progreso.
- Aislar animaciones de canvas/MIDI para evitar rerender de listas durante playback.
- Comprobar estabilidad del layout con eventos SSE y nombres largos.
- Estados offline/reconexión y reanudación visual de trabajos.
- Persistir formularios no enviados durante navegación interna.
- Revisar memoria y cierre de AudioContext, nodos, timers, EventSource y listeners.
- Probar zoom de navegador al 200% y tamaño de fuente aumentado.

Criterios de salida:

- Flujo principal completo con teclado y lector de pantalla.
- Sin pérdidas de memoria observables tras abrir/cerrar reproductores repetidamente.
- Sin saltos de layout al actualizar el progreso.
- Playback estable en un móvil de gama media.
- Suite responsive y lint/build completamente verdes.

Riesgo: medio; puede descubrir correcciones en fases anteriores.

---

### Fase 8 — Validación final y despliegue

**Finalidad:** poner la interfaz adaptativa en producción con rollback controlado.

Estado de esta ejecución: la validación automática local está completada. La prueba manual en dispositivos físicos y las tareas de comparación y despliegue en Azure se han diferido por indicación expresa del usuario.

Trabajo:

- Ejecutar la matriz completa con datos reales de separación y transcripción.
- Prueba física en al menos un Android y un iPhone/iPad si están disponibles.
- Validar Safari/WebKit para AudioContext, sliders, SVG/PDF y safe areas.
- Comparar comportamiento local CPU y Azure GPU.
- Ejecutar un ciclo completo:
  - Crear proyecto.
  - Separar.
  - Escuchar y mezclar stems.
  - Transcribir un stem.
  - Ejecutar MuScriptor.
  - Reproducir MIDI y exportar.
  - Cancelar y borrar trabajos.
- Documentar incidencias conocidas no bloqueantes.
- Construir imagen final versionada, desplegar sólo frontend y ejecutar smoke test público.
- Conservar la imagen anterior como rollback hasta la aceptación.

Criterios de salida:

- Ningún control esencial queda fuera de pantalla a 360 px.
- No existe overflow horizontal del documento.
- Una operación puede iniciarse con un máximo de tres decisiones.
- El progreso se recupera desde cualquier vista con un toque.
- Audio y MIDI no pierden sincronía por navegar o rotar.
- Escritorio conserva o mejora el flujo actual.

Riesgo: bajo si las fases anteriores se han aceptado de forma independiente.

## 6. Orden y dependencias

```text
F0 Pruebas
 └─ F1 Shell y navegación
     ├─ F2 Proyectos
     └─ F3 Trabajos persistentes
         └─ F4 Audio
             └─ F5 MIDI
                 └─ F6 Tableta/escritorio
                     └─ F7 Calidad transversal
                         └─ F8 Despliegue final
```

F2 y F3 podrían desarrollarse en paralelo técnicamente, pero se ejecutarán en orden para simplificar la validación del usuario. F4 debe preceder a F5 porque permite estabilizar el transporte compartido con menos variantes visuales.

## 7. Control de alcance

Quedan fuera de este plan:

- Cambios de modelos o calidad de separación/transcripción.
- Nueva separación de múltiples guitarras.
- Autenticación y multiusuario.
- Aplicación nativa o PWA instalable.
- Subida reanudable en backend.
- Edición avanzada de partitura.
- Cambios de infraestructura Azure o política de apagado GPU.

Si una fase descubre una necesidad en esas áreas, se registrará como dependencia separada y no se ampliará silenciosamente el alcance.

## 8. Política de avance fase a fase

Al terminar cada fase se entregará:

- Resumen de cambios.
- Archivos principales modificados.
- Resultados de lint, build y pruebas responsive.
- URL de la versión desplegada cuando proceda.
- Diferencias conocidas respecto al diseño.
- Recomendación explícita de continuar, corregir o revertir.

La ejecución inicial se realizó fase a fase. Posteriormente el usuario autorizó completar de forma continua todas las fases restantes hasta la validación local de la fase 8. Azure se mantiene como una entrega separada.
