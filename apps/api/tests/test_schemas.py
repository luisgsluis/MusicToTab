import pytest
from api.schemas import SeparationRequest, TranscriptionRequest
from pydantic import ValidationError


def _request(**overrides):
    data = {
        "audio_asset_id": "asset",
        "instruments": [{"type": "piano"}],
        **overrides,
    }
    return TranscriptionRequest.model_validate(data)


def test_quality_controls_have_safe_defaults():
    request = _request()
    assert request.separation_options.overlap == 0.25
    assert request.instruments[0].force_transcription is False


def test_separation_rejects_removed_guitar_split_option():
    with pytest.raises(ValidationError, match="split_guitars"):
        SeparationRequest.model_validate(
            {"audio_asset_id": "asset", "separation_options": {"split_guitars": True}}
        )


def test_quality_controls_reject_invalid_overlap_and_thresholds():
    with pytest.raises(ValidationError):
        _request(separation_options={"overlap": 1.0})
    with pytest.raises(ValidationError):
        _request(instruments=[{"type": "piano", "min_stem_rms": -1}])


def test_muscriptor_direct_allows_automatic_instrument_detection():
    request = _request(transcription_engine="muscriptor", instruments=[])
    assert request.transcription_engine == "muscriptor"
    assert request.instruments == []


def test_muscriptor_model_is_not_selectable_by_the_client():
    with pytest.raises(ValidationError, match="muscriptor_model"):
        _request(transcription_engine="muscriptor", instruments=[], muscriptor_model="medium")


@pytest.mark.parametrize("retired_engine", ["specialized", "separation"])
def test_retired_transcription_engines_are_rejected(retired_engine: str):
    with pytest.raises(ValidationError, match="muscriptor"):
        _request(transcription_engine=retired_engine, instruments=[])
