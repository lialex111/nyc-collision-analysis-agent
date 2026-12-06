import pytest
from pydantic import ValidationError

from src.charts import MAX_CHART_POINTS, ChartData


def chart(**changes):
    value = {
        "type": "bar",
        "x_key": "borough",
        "series": ["collisions"],
        "data": [{"borough": "Brooklyn", "collisions": 3}],
    }
    value.update(changes)
    return value


def test_chart_accepts_point_limit_and_rejects_larger_data():
    rows = [{"borough": str(index), "collisions": index} for index in range(MAX_CHART_POINTS)]
    assert len(ChartData.model_validate(chart(data=rows)).data) == MAX_CHART_POINTS
    with pytest.raises(ValidationError):
        ChartData.model_validate(chart(data=rows + [rows[0]]))


@pytest.mark.parametrize(
    "changes",
    [
        {"type": "pie"},
        {"series": ["collisions", "collisions"]},
        {"series": ["borough"]},
        {"data": [{"borough": "Brooklyn"}]},
        {"data": [{"borough": None, "collisions": 3}]},
        {"data": [{"borough": "Brooklyn", "collisions": "3"}]},
        {"data": [{"borough": "Brooklyn", "collisions": True}]},
        {"data": [{"borough": "Brooklyn", "collisions": float("inf")}]},
    ],
)
def test_chart_rejects_invalid_shapes_and_values(changes):
    with pytest.raises(ValidationError):
        ChartData.model_validate(chart(**changes))
