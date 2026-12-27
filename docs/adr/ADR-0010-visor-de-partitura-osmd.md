# ADR-0010: Visor de partitura y tablatura con OpenSheetMusicDisplay

- **Estado:** Aceptada
- **Fecha:** 2026-08-22
- **Decisión del plan:** D-09

## Contexto

El editor (§6.1) necesita renderizar notación y tablatura de bajo/guitarra y batería en el
navegador, seguir el audio con un cursor y permitir seleccionar notas. La Fase 2 introduce
además la exportación MusicXML (F2.4).

## Decisión

**OpenSheetMusicDisplay (OSMD)**, que renderiza MusicXML con VexFlow y ofrece cursor y acceso
a las notas gráficas. El servidor genera el MusicXML (`notation_engine.musicxml`) — el mismo que
se exporta — y opcionalmente colorea las notas por confianza, de modo que el mapa de calor
(F2.12) no requiere código de dibujo propio. La correspondencia nota gráfica ↔ evento se hace
por (compás, pulso, altura/clase), determinista porque el XML se genera desde esos campos.

## Alternativas consideradas

- VexFlow directo: control total, pero habría que reimplementar compases, voces, ligaduras y
  tablatura en el cliente, duplicando el motor de notación.
- Verovio en el navegador (WASM): excelente grabado, pero pesado y con menos API de edición.
- abcjs: no cubre percusión ni tablatura de forma completa.

## Consecuencias

El editor depende de que el MusicXML sea correcto: las pruebas golden y de compatibilidad
(F2.4–F2.5) protegen también al visor. Las ediciones se aplican sobre los eventos (fuente de
verdad) y se re-renderiza el XML; no se edita el dibujo.
