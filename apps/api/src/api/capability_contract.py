"""Contrato declarativo de modelos para el proceso ligero del API.

La API coordina workers remotos, pero no ejecuta inferencia. Mantener aquí una descripción
serializable evita instalar e importar los adaptadores científicos sólo para construir la
respuesta de capacidades. Los heartbeats de los workers sustituyen estos datos declarativos
por sus sondas autoritativas cuando están disponibles.
"""

from typing import Any

BS_ROFORMER_MODEL_NAME = "bs_roformer_sw_6s"
BS_ROFORMER_CHECKPOINT_SHA256 = "24e7d35ee9c64415673d3fd33e06a67cac2c103c5df6267ba1576459c775916e"
BS_ROFORMER_STEMS = ("vocals", "piano", "bass", "drums", "guitar", "other")
LEAD_RHYTHM_GUITAR_CHECKPOINT_SHA256 = (
    "9ec67484030a86f43b78ab23623257c0af5623cf11e81f92a5ae6bd3efbcf794"
)


def declared_capability_matrix(*, quality_configured: bool) -> dict[str, Any]:
    """Devuelve el contrato del despliegue sin sondear runtimes ni pesos locales."""

    unavailable_reason = (
        None if quality_configured else "The deployment has not enabled a quality worker"
    )
    return {
        "policy": {
            "strict_default": True,
            "fallback_requires_opt_in": True,
            "capability_source": "deployment_config",
        },
        "profiles": {
            "fast": {
                "available": True,
                "configured": True,
                "separation": {
                    "model": "hpss-fast",
                    "version": "1.0.0",
                    "effective_profile": "fast",
                    "device": {"type": "cpu"},
                    "weights_sha256": None,
                },
                "transcription": {
                    "bass": {"model": "pyin-bass", "effective_profile": "fast"},
                    "drums": {"model": "onset-bands-drums", "effective_profile": "fast"},
                    "guitar": {"model": "cqt-poly-guitar", "effective_profile": "fast"},
                    "piano": {"model": "cqt-poly-piano", "effective_profile": "fast"},
                },
            },
            "quality": {
                "available": quality_configured,
                "configured": quality_configured,
                "runtime_probe": {
                    "bs_roformer_ready": False,
                    "lead_rhythm_guitar_ready": False,
                    "process_device": {"type": "unavailable"},
                    "bs_roformer_package": None,
                    "torch_package": None,
                },
                "reason": unavailable_reason,
                "separation": {
                    "model": BS_ROFORMER_MODEL_NAME,
                    "version": f"checkpoint.{BS_ROFORMER_CHECKPOINT_SHA256[:12]}",
                    "revision": BS_ROFORMER_CHECKPOINT_SHA256,
                    "runtime_ready": False,
                    "effective_profile": "quality",
                    "device": {"type": "unavailable"},
                    "weights_sha256": BS_ROFORMER_CHECKPOINT_SHA256,
                    "stems": list(BS_ROFORMER_STEMS),
                },
                "guitar_separation": {
                    "model": "mel_band_roformer_lead_rhythm_guitar_listra92",
                    "runtime_ready": False,
                    "device": {"type": "unavailable"},
                    "weights_sha256": LEAD_RHYTHM_GUITAR_CHECKPOINT_SHA256,
                    "stems": ["lead_guitar", "rhythm_guitar"],
                },
                "transcription": {},
            },
        },
    }
