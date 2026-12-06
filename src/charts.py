from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr, model_validator

MAX_CHART_POINTS = 100
MAX_CHART_SERIES = 8
ChartKey = Annotated[str, Field(min_length=1, max_length=100)]
ChartValue = StrictStr | StrictInt | StrictFloat | None


class ChartData(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    type: Literal["line", "bar"]
    x_key: ChartKey
    series: list[ChartKey] = Field(min_length=1, max_length=MAX_CHART_SERIES)
    data: list[dict[str, ChartValue]] = Field(min_length=1, max_length=MAX_CHART_POINTS)

    @model_validator(mode="after")
    def validate_rows(self) -> "ChartData":
        if len(set(self.series)) != len(self.series) or self.x_key in self.series:
            raise ValueError("Chart keys must be distinct.")
        expected = {self.x_key, *self.series}
        for row in self.data:
            if set(row) != expected:
                raise ValueError("Every chart row must contain exactly the x key and series keys.")
            if row[self.x_key] is None:
                raise ValueError("Chart x values must not be null.")
            if any(
                row[key] is not None and not isinstance(row[key], (int, float))
                for key in self.series
            ):
                raise ValueError("Chart series values must be numeric or null.")
            if any(isinstance(value, str) and len(value) > 200 for value in row.values()):
                raise ValueError("Chart labels must be at most 200 characters.")
        return self


def create_chart(**arguments: object) -> dict[str, object]:
    return ChartData.model_validate(arguments).model_dump(mode="json")
