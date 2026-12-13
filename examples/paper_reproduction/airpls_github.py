"""Replay the Python implementation maintained in Zhang's author repository."""

from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location


SOURCE_SHA256 = "0617281ad2c36c9dbd472f7371cf38363b19c37ac9f2acc5c01184fcd2c4b3bf"


def run_trial(config, seed, split, phase):
    if float(config["stop_ratio"]) != 0.001:
        raise ValueError("The author repository fixes the stopping ratio at 0.001")
    if config["endpoint_weighting"] != "author_override":
        raise ValueError("The pinned author implementation uses a separate endpoint weight")
    source = Path("repo") / "airPLS.py"
    if sha256(source.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError("airPLS.py does not match the pinned author artifact")
    spec = spec_from_file_location("author_airpls", source.resolve())
    module = module_from_spec(spec)
    spec.loader.exec_module(module)

    def estimate(signal, parameters):
        return module.airPLS(
            signal,
            lambda_=float(parameters["smoothness"]),
            porder=int(parameters["difference_order"]),
            itermax=int(parameters["iteration_limit"]),
        )

    return score_method(estimate, config, seed, split, phase)
