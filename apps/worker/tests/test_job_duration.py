import pytest

from app.pipeline.job_state import JobStateError, billable_minutes


@pytest.mark.parametrize("duration,expected", [(0.1, 1), (60, 1), (61, 2), (1800, 30)])
def test_every_minute_started_counts(duration, expected):
    assert billable_minutes(duration, 30) == expected


@pytest.mark.parametrize("duration", [0, -1, float("nan"), float("inf"), 1801])
def test_invalid_or_over_plan_duration_is_rejected(duration):
    with pytest.raises(JobStateError):
        billable_minutes(duration, 30)


@pytest.mark.parametrize(
    ("duration", "expected"),
    [
        # YouTube shows 3:00 and the file lasts a few frames more.
        (180.04, 3),
        (180.99, 3),
        (181.0, 4),
        # "30:00" on YouTube, on a plan that takes 30 minutes.
        (1800.04, 30),
        (1800.99, 30),
    ],
)
def test_the_length_shown_to_the_customer_is_the_one_counted(duration, expected):
    assert billable_minutes(duration, 30) == expected


def test_one_second_over_the_plan_is_over_the_plan():
    with pytest.raises(JobStateError) as error:
        billable_minutes(1801.0, 30)
    assert error.value.code == "video_too_long"
