# Compatibilidad de exportación (F2.5)

## Automatizado (en CI)

- **MusicXML bien formado y estructural**: `packages/notation-engine/tests/test_musicxml.py` y
  `tests/integration/test_pipeline_e2e.py` validan con **lxml** que la salida es `score-partwise`,
  con `divisions`, claves correctas (Fa/Sol/percusión), armadura, compás, compases cuyas voces suman
  exacto, ligaduras en las barras y tablatura opcional.
- **Verovio** (grabador independiente en C++): `test_verovio_can_render` carga el MusicXML generado y
  comprueba que produce páginas SVG. Se **omite automáticamente** si Verovio no está disponible en la
  plataforma (hoy no hay wheel para Python 3.12/Windows); en Linux/CI sí corre.
- **MIDI**: los golden tests verifican tempo, notas, canal de percusión y duraciones con `mido`.

## Manual (checklist de release, no automatizable aquí)

Abrir una exportación `all.musicxml` de una canción real en cada editor y comprobar:

- [ ] **MuseScore 4** — abre sin avisos; claves, compás, ligaduras y tablatura correctas.
- [ ] **Finale** o **Dorico** (al menos uno) — abre y respeta voces/plicas de batería.
- [ ] **flat.io / soundslice** (web) — importa el MusicXML.

Estos editores no están instalados en el entorno de desarrollo; la verificación es un paso previo a
publicar una versión. La validación automática cubre los invariantes estructurales que estos editores
requieren.
