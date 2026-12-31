from importlib.util import find_spec

import pytest


@pytest.mark.parametrize("module", ["PIL.ImageMath", "PIL._imagingmath"])
def test_image_math_is_not_installed(module):
    assert find_spec(module) is None, f"{module} must not be installed for Cove"