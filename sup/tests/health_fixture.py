"""A private immutable-generation manifest for operational health shell fixtures."""
import json
from pathlib import Path
import shutil

SUP = Path(__file__).resolve().parents[1]


def install_health(pilot):
    pilot = Path(pilot)
    for name in ('health_invariants.py', 'primary_evidence.py', 'pr_lifecycle.py', 'plan_records.py',
                 'decision_inventory.py'):
        shutil.copy2(SUP/name, pilot/'sup'/name)
    shutil.copytree(SUP/'health_parts',pilot/'sup/health_parts',dirs_exist_ok=True)
    shutil.copytree(SUP/'repair_lifecycle',pilot/'sup/repair_lifecycle',dirs_exist_ok=True)
    (pilot.parent/'generation.json').write_text(json.dumps({'generation': '1'*64}))
