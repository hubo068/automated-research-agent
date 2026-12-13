"""Independent implementation from Zhang et al. (2010), equations (5) to (10)."""


def paper_airpls(signal, config):
    smoothness = float(config["smoothness"])
    order = int(config["difference_order"])
    maximum_iterations = int(config["iteration_limit"])
    stop_ratio = float(config["stop_ratio"])
    penalty = smoothness * roughness_matrix(signal.size, order)
    weights = np.ones(signal.size)
    threshold = stop_ratio * np.abs(signal).sum()

    for iteration in range(1, maximum_iterations + 1):
        fitted = spsolve(diags(weights, format="csc") + penalty, weights * signal)
        remainder = signal - fitted
        negative = remainder < 0
        negative_mass = -remainder[negative].sum()
        if negative_mass == 0 or negative_mass < threshold:
            break
        weights = np.zeros(signal.size)
        weights[negative] = np.exp(-iteration * remainder[negative] / negative_mass)
    return fitted


def run_trial(config, seed, split, phase):
    if config["endpoint_weighting"] != "paper_equation" or (Path("repo") / "airPLS.py").exists():
        raise ValueError("The paper-only adapter must use equation (9) without an author code artifact")
    return score_method(paper_airpls, config, seed, split, phase)
