"""Public seed bytes only; never consult the live ledger or installed plan."""
import json
from pathlib import Path
from sup.tests.test_owner_ledger_chain import OwnerChain, CHAIN

def write(root,extra='',chained=True):
    root=Path(root);f=OwnerChain();f.setUp()
    ledger=f.ledger+extra.rstrip('\n')+'\n'
    (root/'ledger').write_text(ledger)
    (root/'plan.json').write_text(json.dumps(f.plan))
    rows=CHAIN.inventory(ledger,f.plan) if chained else f.rows
    (root/'chain.tsv').write_text(CHAIN.encode(rows))
    return dict(LEDGER=str(root/'ledger'),OWNER_CHAIN=str(root/'chain.tsv'),OWNER_CHAIN_PLAN=str(root/'plan.json'))

if __name__=='__main__':
    import sys
    raw=Path(sys.argv[2]).read_text();write(sys.argv[1],raw)
