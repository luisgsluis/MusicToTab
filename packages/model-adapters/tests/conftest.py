import pytest
from model_adapters.synth import synth_song


@pytest.fixture(scope="session")
def song():
    """Canción sintética de 4 compases a 120 BPM: (mezcla, bajo, batería, anotaciones)."""
    return synth_song(bpm=120.0, bars=4, sr=22050, seed=1)
