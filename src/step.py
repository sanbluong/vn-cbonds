"""The contract of a pipeline step.

Each module in src/steps/ declares one STEP and a main(); src/pipeline.py collects them, works
out which steps are out of date and runs `python -m src.steps.<module>` as a subprocess.

    STEP = Step("build-payment-ledger",
                inputs=(P.BOND_LIST, P.NEWS_CLASSIFIED, ...),      # files read (a '*' pattern is allowed)
                outputs=(P.LEDGER, P.PAYMENT_SUMMARY))         # files written

A step module must import nothing heavy at module level (pandas etc. go inside main()), so that
`python run.py status` stays fast. The code of a step is not declared: src/pipeline.py reads it from the imports.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Step:
    name: str
    inputs: tuple = ()
    outputs: tuple = ()
    args: tuple = ()               # fixed arguments always passed to the module
    on_request: bool = field(default=False)
    optional: bool = False         # left out of a rebuild when its source is not there (public offerings: VSDC, VBMA)
