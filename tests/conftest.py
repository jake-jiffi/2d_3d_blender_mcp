import pytest
import json
import os


@pytest.fixture
def example_floorplan():
    """Load the 17-room example floorplan JSON."""
    path = os.path.join(os.path.dirname(__file__), "..", "schemas", "example_floorplan.json")
    with open(path) as f:
        return json.load(f)


@pytest.fixture
def main_rooms(example_floorplan):
    """Extract non-separate-structure rooms."""
    return [r for r in example_floorplan["rooms"]
            if not r.get("is_separate_structure", False)]
