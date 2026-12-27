import numpy as np
from model_adapters.separation.lead_rhythm_guitar import enforce_lead_rhythm_consistency


def test_lead_rhythm_residual_reconstructs_the_input_exactly():
    rng = np.random.default_rng(42)
    mixture = rng.normal(0, 0.2, (2, 4096)).astype(np.float32)
    lead = rng.normal(0, 0.1, (2, 4096)).astype(np.float32)

    stems, error_rms = enforce_lead_rhythm_consistency(mixture, lead)

    assert set(stems) == {"lead_guitar", "rhythm_guitar"}
    assert np.array_equal(stems["lead_guitar"], lead)
    assert np.allclose(stems["lead_guitar"] + stems["rhythm_guitar"], mixture, atol=1e-7)
    assert error_rms < 1e-7
