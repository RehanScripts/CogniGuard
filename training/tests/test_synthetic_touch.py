import numpy as np

from training.datasets import hmog, synthetic_touch


def test_generator_is_reproducible_and_matches_the_shipped_file():
    generated = synthetic_touch.generate()
    shipped = hmog.load(synthetic_touch.DEFAULT_PATH)
    assert generated.shape == shipped.shape
    np.testing.assert_allclose(generated.to_numpy(float), shipped.to_numpy(float), rtol=1e-9)


def test_frame_has_client_units_and_individual_habits():
    frame = hmog.behavior_frame(hmog.clean(synthetic_touch.generate()))
    assert 0.3 < frame["swipe_velocity_norm"].median() < 1.5  # px/ms, as the SDKs send
    velocity = np.log(frame["swipe_velocity_norm"])
    by_person = velocity.groupby(frame["subject_id"])
    assert by_person.mean().std() > 0.15  # people differ from one another
    assert by_person.std().mean() > by_person.mean().std()  # but vary more than they differ
