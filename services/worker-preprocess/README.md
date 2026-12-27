# worker-preprocess

Etapa de preproceso (decodificación, validación, hash, normalización de loudness, forma de onda,
preview). En la Fase 1 todas las etapas se ejecutan en el **único worker** del orquestador
(`services/orchestrator`, §15 «1 cola, 1 worker»); la implementación de esta etapa vive en
`services/orchestrator/src/mtt_orchestrator/stages/preprocess.py`. Cuando haga falta escalar por
etapa (Fase 4), este directorio pasará a ser un worker independiente con el mismo handler.
