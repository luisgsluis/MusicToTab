# ADR-0011: Exportación PDF vectorial en el cliente

- **Estado:** Aceptada
- **Fecha:** 2026-08-22; revisada 2026-08-25
- **Decisión del plan:** D-10

## Contexto

La exportación PDF (§2.1, F2.17) debe funcionar sin MuseScore, LilyPond ni Verovio instalados en
este ordenador y debe partir del mismo MusicXML que las demás exportaciones. El visor separado de
partitura se ha retirado de la UI, pero el usuario necesita conservar la descarga de la partitura
desde el nuevo player de teclado.

## Decisión

Cliente: **OpenSheetMusicDisplay** convierte el MusicXML autenticado en SVG paginados con formato
A4; **svg2pdf.js** inserta cada página como vectores en un documento de **jsPDF**, que se descarga
directamente. Las tres dependencias se cargan dinámicamente al pulsar el botón, no en la carga
inicial del proyecto. La exportación MIDI continúa generándose en el servidor y usa su URL firmada.

## Alternativas consideradas

- Verovio + ReportLab en servidor: mantiene la generación fuera del cliente, pero Verovio no tiene
  un paquete utilizable en el entorno Python/Windows actual.
- MuseScore CLI: grabado de mayor calidad, pero introduce un binario externo pesado.
- LilyPond: requiere otro binario y una conversión MusicXML→LY con posibles pérdidas.
- Diálogo de impresión: obliga al usuario a seleccionar manualmente «Guardar como PDF» y no es una
  descarga directa.

## Consecuencias

El PDF conserva curvas y glifos vectoriales, comparte la interpretación MusicXML de OSMD y no
depende de servicios externos. La generación consume memoria en el navegador sólo durante la
descarga y requiere una sesión autenticada para obtener el MusicXML. Antes de una beta habrá que
verificar visualmente partituras cortas y largas, piano a dos pentagramas, tablatura y batería.
