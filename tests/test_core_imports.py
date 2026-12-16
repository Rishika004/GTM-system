import importlib

import pytest


def test_kept_modules_import_without_shop_code():
    for m in ["bdagent.cli", "bdagent.verify", "bdagent.contacts", "bdagent.send", "bdagent.followup",
              "bdagent.sheet", "bdagent.review", "bdagent.domains", "bdagent.sources.search"]:
        importlib.import_module(m)


def test_shop_modules_are_gone():
    for m in ["bdagent.discover", "bdagent.sources.places", "bdagent.extras", "bdagent.ui"]:
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module(m)
