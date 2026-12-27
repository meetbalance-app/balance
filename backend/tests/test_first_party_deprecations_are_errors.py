"""The suite's warning filter turns a deprecation in the app's own modules into an error, and only
there (#1784).

`pyproject.toml` read `error::DeprecationWarning:app`, and the module field of a warning filter is
a regular expression matched at the START of the module name. So it also matched `apprise`, whose
plugins raise a deprecation from the standard library as they load, and that became an error in
whichever test loaded them. These cases raise a deprecation in the name of each kind of module and
ask the filter the suite runs under what it does with it.
"""

from __future__ import annotations

import warnings

import pytest


@pytest.mark.parametrize("module", ["app", "app.services.fx", "app.api.v1.endpoints.system"])
def test_a_deprecation_in_the_apps_own_module_is_an_error(module: str) -> None:
    with pytest.raises(DeprecationWarning):
        warnings.warn_explicit("old", DeprecationWarning, "x.py", 1, module=module)


@pytest.mark.parametrize("module", ["apprise", "apprise.plugins.custom_json", "application", "apps.x"])
def test_a_deprecation_in_a_module_that_only_starts_with_app_is_not(module: str) -> None:
    warnings.warn_explicit("old", DeprecationWarning, "x.py", 1, module=module)
