# Fase 1 — Shell adaptativo y navegación por tareas

Fecha: 28 de agosto de 2026  
Entorno: local, sin cambios ni despliegues en Azure

## Resultado

La fase 1 está implementada. El estudio ya no apila sus tres áreas en móvil: utiliza una vista activa (`prepare`, `audio`, `midi` o `jobs`) sincronizada con `?view=` y conserva el estado de los reproductores al cambiar de área.

## Comportamiento por tamaño

| Ancho útil | Composición |
|---:|---|
| Desde 1.200 px | Tres paneles simultáneos: Preparar, Pistas y Trabajos. |
| 900–1.199 px | Preparar + Pistas; Trabajos se abre como drawer derecho. |
| 600–899 px | Pistas como escenario principal; Preparar y Trabajos se abren como drawers. |
| Menos de 600 px | Una sola área visible y navegación inferior de tres destinos. |
| Teléfono horizontal, hasta 899 × 500 px | Se conserva el modo de una sola área para priorizar altura útil. |

La navegación inferior tiene badges para el número de pistas del tipo activo y los trabajos en curso. En móvil, Audio y MIDI se eligen mediante las pestañas del área Pistas; ambas decisiones actualizan la URL.

## Implementación

- `ProjectStudioShell` expone la vista activa mediante `data-studio-view`.
- `StudioNavigation` comparte la semántica entre la navegación compacta y la inferior.
- `useStudioView` valida `?view=`, usa `pushState` y responde a `popstate`.
- `useStudioLayout` aporta la semántica accesible adecuada a cada breakpoint.
- Los drawers bloquean el foco del contenido cubierto mediante `inert` y `aria-hidden`, tienen scrim y se cierran con Escape.
- La cabecera de teléfono conserva volver, título y menú; la información de runtime pasa al menú.
- Audio y MIDI permanecen montados después de su primer uso. Así, cambiar a Preparar o Trabajos no reinicia selección ni reproducción.
- El shell usa `100dvh`, safe areas y scroll interno; el documento no se desplaza horizontalmente.
- El contenido complejo heredado sigue disponible mediante desplazamiento interno hasta su rediseño en las fases 4 y 5.

Archivos principales:

- `apps/web/components/ProjectStudioShell.tsx`
- `apps/web/components/StudioNavigation.tsx`
- `apps/web/lib/studio-view.ts`
- `apps/web/app/projects/[id]/page.tsx`
- `apps/web/app/globals.css`
- `apps/web/e2e/responsive-baseline.spec.ts`

## Verificación local

Matriz ejecutada: 360 × 800, 390 × 844, 430 × 932, 844 × 390, 768 × 1024, 1024 × 768, 1366 × 768 y 1920 × 1080.

Resultado de la suite completa tras el cambio estructural:

- 34 pruebas superadas.
- 14 pruebas omitidas de forma intencional por ser comprobaciones funcionales únicas.
- 0 fallos.
- Navegación, recarga, Atrás y conservación de selección comprobados.
- 0 overflow horizontal del documento en los ocho perfiles.

Evolución de la deuda medida en teléfono:

| Métrica | Fase 0 | Fase 1 |
|---|---:|---:|
| Elementos con overflow interno no previsto | 7–10 | 0 en la vista Preparar |
| Controles visibles menores de 44 px | 49 | 1 pendiente heredado |

En tableta quedan 2 overflows internos y 49 controles pequeños del mezclador/laboratorio heredados. No pertenecen al shell y se resolverán en las fases 4, 5 y 7.

Comandos de validación:

```powershell
cd apps/web
npm run lint
$env:NEXT_DIST_DIR='.next-ci'; npm run build
npm run test:responsive
```

Las capturas locales se guardan en `apps/web/e2e-results/responsive-baseline/` y `apps/web/e2e-results/responsive-phase-1/` (directorios ignorados por Git).

## Incidencia encontrada y corregida

La primera prueba de Atrás descubrió entradas duplicadas en el historial bajo React Strict Mode. La causa era escribir `pushState` dentro de un actualizador de estado que React puede evaluar dos veces en desarrollo. La escritura se trasladó fuera del actualizador y la corrección se verificó en los ocho perfiles.

## Pendiente deliberado

- Rediseño de Proyectos y creación: fase 2.
- Progreso persistente fuera de Trabajos: fase 3.
- Mezclador de audio móvil: fase 4.
- Laboratorio MIDI móvil: fase 5.
- Reducción final de controles menores de 44 px: fase 7.
- Validación del usuario y despliegue Azure: fase 8, sólo tras autorización expresa.
