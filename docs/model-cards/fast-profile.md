# Model cards — perfil `fast`

Modelos ligeros en CPU que validan la canalización (ADR-0009). Todos viven en
`packages/model-adapters` y se evalúan con la canción sintética de `model_adapters.synth`.

## hpss-fast 0.1.0 — separación

- **Método:** HPSS (`librosa.effects.hpss`, margen 2) → percusivo = batería; armónico < 220 Hz
  = bajo; armónico 300–3500 Hz = voz; resto = otros. Salida mono.
- **Licencia:** librosa (ISC). Sin pesos descargables.
- **Métricas (sintético):** ≥ 90 % de la energía del stem de bajo por debajo de 300 Hz;
  batería ≥ 10 % y bajo ≥ 20 % de la energía total.
- **Limitaciones:** confunde bajo con graves de guitarra/teclado; la «voz» es solo una banda;
  no hay separación real de guitarra ni piano (§7.2, §7.1 → Fase 3 con `quality`).

## librosa-beat — rejilla musical

- **Método:** `onset_strength` + `beat_track` sobre el stem de batería; tempo por regresión
  lineal de los tiempos de pulso (evita el sesgo de cuantización del hop); downbeat = fase con
  mayor energía de onset (+ énfasis < 160 Hz); tonalidad por correlación Krumhansl-Kessler.
- **Métricas (sintético):** tempo ±3 BPM, > 80 % de pulsos a ±70 ms, consistencia > 0,7.
- **Limitaciones:** compás fijo 4/4; sin cambios de tempo ni de compás (§5.1 «cambios de
  compás» queda para un modelo de downbeats en Fase 2/4); tempo ambiguo a la mitad/doble en
  estilos sin batería.

## pyin-bass 0.3.0 — transcripción de bajo

- **Método:** pYIN (30–400 Hz, ventana 4096, hop 512 a 22,05 kHz) → altura MIDI por trama →
  segmentación por tono estable con puente de 2 tramas; re-articulaciones por onsets
  espectrales ∪ subidas de energía de trama corta (×1,4), deduplicados a 80 ms.
- **Confianza:** pitch = probabilidad de voz media; onset = energía de ataque normalizada;
  duración = fracción de tramas sonoras.
- **Métricas (sintético):** ≥ 80 % de notas con altura y onset (±100 ms) correctos sobre bajo
  limpio; ≥ 75 % sobre el stem separado en el E2E.
- **Limitaciones:** monofónico (sin dobles cuerdas, §7.3); contaminación del bombo mitigada solo
  por el filtrado de la separación; sin slides ni notas fantasma.

## onset-bands-drums 0.2.0 — transcripción de batería

- **Método:** filtrado en tres bandas (20–130, 130–5000, 5000–16000 Hz) → detector de onsets
  por banda → clase por banda; umbral relativo al pico máximo de la banda (0,3); charles
  abierto/cerrado por energía residual a 60–200 ms.
- **Confianza:** media de la fuerza de onset normalizada y la amplitud relativa.
- **Métricas (sintético):** recall ≥ 80 % bombo y caja, ≥ 70 % charles; precisión bombo ≥ 70 %.
- **Limitaciones:** sin toms, crash ni ride (§7.4 mínimo completo → perfil `quality`); golpes
  simultáneos resueltos por banda, no por timbre; sensible a bajos muy percusivos (banda grave).
