"""Registro explícito de etapas.

La API importa utilidades ligeras de ``stages.publish`` para generar descargas. El registro
eager anterior cargaba también librosa/scipy y todos los adaptadores de inferencia en App
Service. Sólo el proceso worker necesita registrar la canalización completa.
"""


def register_all_stages() -> None:
    from mtt_orchestrator.stages import (  # noqa: F401
        analyze,
        postprocess,
        preprocess,
        publish,
        separate,
        transcribe,
    )
