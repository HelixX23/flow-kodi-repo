"""Load Solcast's resources privately so other Kodi add-ons keep their imports."""
import importlib.util
import sys
from pathlib import Path

ADDON = Path(__file__).resolve().parents[2] / "addons" / "script.solcast"
RESOURCES = ADDON / "resources"
spec = importlib.util.spec_from_file_location(
    "solcast_resources", RESOURCES / "__init__.py", submodule_search_locations=[str(RESOURCES)])
sys.modules[spec.name] = importlib.util.module_from_spec(spec)
