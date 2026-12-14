import sys
from pathlib import Path

# Let the tests import bot modules (nusmods, schedule, db...) from the project folder.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
