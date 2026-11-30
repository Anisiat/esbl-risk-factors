"""Logistic regression: univariable screen, multivariable model, sensitivity and subgroups.

Analysis plan section 8. Ported from the manuscript's ``lr_helper_functions.py`` and
``get_missingness_{uni,multi}variable.py``. Odds ratios only: the train/test
split, AUROC and bootstrap are dropped (decided 2026-11-23). CHANGES (fragile
baseline behaviour made explicit):

- reference levels are set before dummy coding and must exist in the data (the
  baseline dropped them with ``errors="ignore"``, so a misspelt reference
  silently changed the comparison);
- a predictor column with no variation raises instead of being dropped silently;
  in subgroups, terms with no variation in a stratum are dropped and reported;
- the first episode per patient is the earliest by first culture time (the
  baseline sorted the string ``infection_id``);
- variables are screened with one joint Wald test per variable (the baseline
  used the smallest p-value of any level);
- sparse levels are merged by a configured rule and logged.

CHANGE (decided 2026-11-30, post hoc): prophylaxis was rarely recorded before 2019,
so the prophylaxis variable is left out of the full-cohort models
(``without_predictor``) and estimated on later surgeries only
(``prophylaxis_period_model``; config ``logistic_regression.prophylaxis_period``).
"""
from __future__ import annotations

import logging
import warnings

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.stats.outliers_influence import variance_inflation_factor
from statsmodels.tools.sm_exceptions import ConvergenceWarning, PerfectSeparationError, PerfectSeparationWarning

from esbl_rf.tables import level_order

log = logging.getLogger(__name__)

SEP = "__"   # design column = <variable>__<level> for categorical levels
TERM_COLUMNS = ["model", "variable", "level", "reference", "odds_ratio", "ci_lower", "ci_upper", "p_value",
                "n", "events"]


def without_predictor(cfg: dict, var: str) -> dict:
    """A shallow copy of ``cfg`` with ``var`` removed from ``logistic_regression.predictors``."""
    lr = dict(cfg["logistic_regression"])
    lr["predictors"] = {kind: [v for v in names if v != var] for kind, names in lr["predictors"].items()}
    return {**cfg, "logistic_regression": lr}


def predictor_types(cfg: dict) -> dict[str, str]:
    """Map each configured predictor to 'continuous', 'binary' or 'categorical' (config order)."""
    preds = cfg["logistic_regression"]["predictors"]
    return {v: kind for kind in ("continuous", "binary", "categorical") for v in preds[kind]}


# --- data preparation ----------------------------------------------------

def prepare_model_data(episodes: pd.DataFrame, cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Model-ready episodes: typed predictors and sparse levels merged.

    Grain: one row per infection episode (unchanged). Keeps the outcome, the
    cluster and order columns, ``infection_id`` and the predictors. Missing values
    stay missing (complete-case analysis happens per model).

    Returns
    -------
    (data, merged)
        ``merged`` lists every level merged by ``logistic_regression.sparse``.

    Raises
    ------
    ValueError
        On absent columns, a binary predictor with values other than 0/1, text in
        a continuous predictor, or a sparse reference level.
    """
    lr, outcome = cfg["logistic_regression"], cfg["columns"]["outcome"]
    types = predictor_types(cfg)
    keep = ["infection_id", lr["cluster_col"], lr["order_col"], outcome, *types]
    absent = [c for c in keep if c not in episodes.columns]
    if absent:
        raise ValueError(f"prepare_model_data: episodes is missing column(s) {absent}")
    df = episodes[keep].copy()
    bad = df[outcome].isna() | ~df[outcome].isin([0, 1])
    if bad.any():
        raise ValueError(f"prepare_model_data: {int(bad.sum())} episode(s) have an outcome that is not 0/1")
    df[outcome] = df[outcome].astype(int)

    for var, kind in types.items():
        if kind == "categorical":
            df[var] = df[var].astype("string")
            continue
        numeric = pd.to_numeric(df[var], errors="coerce")
        n_text = int((numeric.isna() & df[var].notna()).sum())
        if n_text:
            raise ValueError(f"prepare_model_data: predictor '{var}' has {n_text} non-numeric value(s)")
        if kind == "binary" and not numeric.dropna().isin([0, 1]).all():
            raise ValueError(f"prepare_model_data: binary predictor '{var}' has values other than 0/1")
        df[var] = numeric.astype(float)

    df, merged = merge_sparse_levels(df, cfg)
    return df, merged


def merge_sparse_levels(df: pd.DataFrame, cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Merge non-reference levels with too few events or non-events (``logistic_regression.sparse``).

    A level is sparse if it has fewer than ``min_events`` ESBL-positive or fewer
    than ``min_events`` non-ESBL episodes, counted over all episodes. Sparse levels
    of a variable with a ``merge_into`` target are merged into it; if the target
    is itself still sparse afterwards, or the variable has no target, a warning is
    logged and the row in ``merged`` says so. A sparse reference level raises.
    """
    lr, outcome = cfg["logistic_regression"], cfg["columns"]["outcome"]
    min_events, targets = lr["sparse"]["min_events"], lr["sparse"]["merge_into"]
    out, rows = df.copy(), []
    for var in lr["predictors"]["categorical"]:
        counts = pd.crosstab(out[var], out[outcome]).reindex(columns=[0, 1], fill_value=0)
        sparse = counts[(counts[0] < min_events) | (counts[1] < min_events)].index.tolist()
        ref = lr["reference_levels"][var]
        if ref in sparse:
            raise ValueError(f"merge_sparse_levels: reference level '{ref}' of '{var}' has fewer than {min_events} "
                             "events or non-events; choose another reference in config.yaml")
        target = targets.get(var)
        sparse = [lvl for lvl in sparse if lvl != target]
        if not sparse:
            continue
        for lvl in sparse:
            rows.append({"variable": var, "level": lvl, "merged_into": target, "events": int(counts.loc[lvl, 1]),
                         "non_events": int(counts.loc[lvl, 0])})
        if target is None:
            log.warning("merge_sparse_levels: '%s' has sparse level(s) %s and no merge_into target; kept", var, sparse)
            continue
        out.loc[out[var].isin(sparse), var] = target
        after = out.loc[out[var] == target, outcome].value_counts().reindex([0, 1], fill_value=0)
        log.info("merge_sparse_levels: '%s' level(s) %s merged into '%s'", var, sparse, target)
        if after.min() < min_events:
            log.warning("merge_sparse_levels: merged level '%s' of '%s' is still sparse (%d events, %d non-events)",
                        target, var, after[1], after[0])
    merged = pd.DataFrame(rows, columns=["variable", "level", "merged_into", "events", "non_events"])
    return out, merged


def check_both_outcomes(data: pd.DataFrame, predictors: list[str], cfg: dict, where: str) -> None:
    """Raise if a level of a categorical or binary predictor has no events or no non-events.

    Such a level is perfectly separated: its odds ratio cannot be estimated and the
    fit returns 0 or infinity (or a singular matrix). Checked on the data each
    model actually uses (after complete-case filtering).
    """
    outcome, types = cfg["columns"]["outcome"], predictor_types(cfg)
    bad = []
    for var in predictors:
        if types[var] == "continuous":
            continue
        counts = pd.crosstab(data[var], data[outcome]).reindex(columns=[0, 1], fill_value=0)
        for lvl, row in counts[(counts[0] == 0) | (counts[1] == 0)].iterrows():
            bad.append(f"{var} = {lvl} ({row[1]} events, {row[0]} non-events)")
    if bad:
        raise ValueError(f"{where}: level(s) with no events or no non-events cannot be estimated "
                         f"(perfect separation): {bad}. Exclude these episodes or merge the level in config.yaml")


def first_episode_per_patient(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Keep each patient's earliest episode (by ``order_col``, ties by ``infection_id``).

    Grain: one row per patient. Chosen from all episodes, before complete-case
    filtering, so the choice does not depend on which variables are missing.
    """
    lr = cfg["logistic_regression"]
    order = pd.to_datetime(df[lr["order_col"]], errors="coerce")
    if order.isna().any():
        raise ValueError(f"first_episode_per_patient: {int(order.isna().sum())} episode(s) have no '{lr['order_col']}'")
    first = (df.assign(_order=order).sort_values([lr["cluster_col"], "_order", "infection_id"], kind="stable")
             .drop_duplicates(lr["cluster_col"]).drop(columns="_order"))
    return first


def complete_case_loss(df: pd.DataFrame, predictors: list[str], cfg: dict) -> pd.DataFrame:
    """Episodes lost to missing data, one predictor at a time in the given order.

    Grain: one row per predictor. ``n_remaining`` is the number of episodes with no
    missing value in that predictor or any earlier one.
    """
    keep = pd.Series(True, index=df.index)
    rows = []
    for var in predictors:
        missing = df[var].isna()
        rows.append({"variable": var, "n_missing": int(missing.sum()), "n_dropped": int((keep & missing).sum())})
        keep &= ~missing
        rows[-1]["n_remaining"] = int(keep.sum())
    return pd.DataFrame(rows, columns=["variable", "n_missing", "n_dropped", "n_remaining"])


# --- design matrix and fitting -------------------------------------------

def design_matrix(df: pd.DataFrame, predictors: list[str], cfg: dict,
                  drop_constant: bool = False) -> tuple[pd.DataFrame, list[str]]:
    """Numeric design matrix (no constant) for complete cases ``df``.

    Categorical predictors are dummy-coded against ``reference_levels``; columns
    are named ``<variable>__<level>``.

    Parameters
    ----------
    drop_constant : bool
        For subgroups: drop columns with no variation in this subset (e.g. a flag
        nobody in the stratum has) and return their names, instead of raising.

    Raises
    ------
    ValueError
        If a reference level is absent, or a column has no variation and
        ``drop_constant`` is False.
    """
    types, refs = predictor_types(cfg), cfg["logistic_regression"]["reference_levels"]
    parts = []
    for var in predictors:
        if types[var] != "categorical":
            parts.append(df[[var]].astype(float))
            continue
        ref = refs[var]
        if ref not in set(df[var]):
            raise ValueError(f"design_matrix: reference level '{ref}' of '{var}' is absent from the data")
        levels = level_order(df[var], var, cfg)
        cat = pd.Categorical(df[var], categories=levels)
        dummies = pd.get_dummies(cat, prefix=var, prefix_sep=SEP, dtype=float).iloc[:, 1:]
        dummies.index = df.index
        parts.append(dummies)
    X = pd.concat(parts, axis=1) if parts else pd.DataFrame(index=df.index)
    flat = [c for c in X.columns if X[c].nunique() < 2]
    if flat and drop_constant:
        return X.drop(columns=flat), flat
    if flat:
        raise ValueError(f"design_matrix: column(s) with no variation: {flat}")
    return X, []


def split_term(term: str) -> tuple[str, str | None]:
    """``'site__urine'`` -> ``('site', 'urine')``; ``'age_at_admission'`` -> ``('age_at_admission', None)``."""
    var, _, level = term.partition(SEP)
    return var, (level or None)


def fit_logit(y: pd.Series, X: pd.DataFrame, groups: pd.Series | None = None):
    """Fit a logistic regression with optional cluster-robust standard errors.

    Returns
    -------
    (result, problems)
        ``problems`` lists convergence or separation warnings (empty if none).
        A non-empty list means the fit is not valid. If the fit fails outright
        (singular matrix, e.g. complete separation), ``result`` is None.
    """
    exog = sm.add_constant(X, has_constant="add")
    kwargs = {"disp": 0, "maxiter": 200}
    if groups is not None:
        kwargs.update(cov_type="cluster", cov_kwds={"groups": pd.factorize(groups)[0]})
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            result = sm.Logit(y.astype(float), exog).fit(**kwargs)
        except (np.linalg.LinAlgError, PerfectSeparationError) as err:
            return None, [f"fit failed: {err}"]
    problems = [str(w.message) for w in caught if issubclass(w.category, (ConvergenceWarning, PerfectSeparationWarning))]
    if not result.mle_retvals.get("converged", True):
        problems.append("did not converge")
    return result, sorted(set(problems))


def tidy_terms(result, model: str, y: pd.Series, cfg: dict) -> pd.DataFrame:
    """One row per model term (constant excluded): OR, 95% CI and p-value."""
    refs = cfg["logistic_regression"]["reference_levels"]
    conf = result.conf_int()
    rows = []
    for term in result.params.index:
        if term == "const":
            continue
        var, level = split_term(term)
        rows.append({"model": model, "variable": var, "level": level, "reference": refs.get(var) if level else None,
                     "odds_ratio": float(np.exp(result.params[term])), "ci_lower": float(np.exp(conf.loc[term, 0])),
                     "ci_upper": float(np.exp(conf.loc[term, 1])), "p_value": float(result.pvalues[term]),
                     "n": len(y), "events": int(y.sum())})
    return pd.DataFrame(rows, columns=TERM_COLUMNS)


def not_estimable_terms(X: pd.DataFrame, model: str, y: pd.Series, cfg: dict) -> pd.DataFrame:
    """Rows shaped like ``tidy_terms`` for a fit that is not valid: terms listed, estimates missing."""
    refs = cfg["logistic_regression"]["reference_levels"]
    rows = []
    for term in X.columns:
        var, level = split_term(term)
        rows.append({"model": model, "variable": var, "level": level, "reference": refs.get(var) if level else None,
                     "odds_ratio": np.nan, "ci_lower": np.nan, "ci_upper": np.nan, "p_value": np.nan,
                     "n": len(y), "events": int(y.sum())})
    return pd.DataFrame(rows, columns=TERM_COLUMNS)


def joint_p_value(result, variable: str) -> float:
    """Wald test that all terms of ``variable`` are zero (cluster-robust if the fit was)."""
    names = list(result.params.index)
    idx = [i for i, t in enumerate(names) if split_term(t)[0] == variable]
    r = np.zeros((len(idx), len(names)))
    r[np.arange(len(idx)), idx] = 1
    return float(result.wald_test(r, scalar=True).pvalue)


def epv(y: pd.Series, n_parameters: int) -> float:
    """Events per variable: the smaller outcome class divided by the number of parameters (each dummy counts)."""
    limiting = min(int(y.sum()), int((y == 0).sum()))
    return limiting / n_parameters if n_parameters else float("nan")


def vif_table(X: pd.DataFrame) -> pd.DataFrame:
    """Variance inflation factor for each design column (computed with a constant, which is not reported)."""
    exog = sm.add_constant(X, has_constant="add")
    rows = [{"term": col, "vif": float(variance_inflation_factor(exog.values, i))}
            for i, col in enumerate(exog.columns) if col != "const"]
    return pd.DataFrame(rows, columns=["term", "vif"])


# --- analyses -------------------------------------------------------------

def univariable(df: pd.DataFrame, cfg: dict, variables: list[str] | None = None) -> pd.DataFrame:
    """One cluster-robust logistic regression per predictor, on episodes with that predictor recorded.

    Grain: one row per term, plus ``joint_p`` (the variable's joint Wald p-value,
    repeated on each of its rows) and ``problems``. A fit with convergence or
    separation problems, or a level with no events or no non-events, is not
    estimable: its OR, CI and p-values are set to
    missing (so it is not screened in; it can still be selected as clinically
    important, and then the multivariable model stops if it fails too).
    """
    lr, outcome = cfg["logistic_regression"], cfg["columns"]["outcome"]
    out = []
    for var in (variables if variables is not None else predictor_types(cfg)):
        data = df.dropna(subset=[var])
        X, _ = design_matrix(data, [var], cfg)
        try:
            check_both_outcomes(data, [var], cfg, f"univariable[{var}]")
            result, problems = fit_logit(data[outcome], X, data[lr["cluster_col"]])
        except ValueError as err:     # a level with no events or no non-events
            result, problems = None, [str(err)]
        if problems:
            log.warning("univariable[%s]: not estimable, no estimates reported: %s", var, problems)
            terms = not_estimable_terms(X, "univariable", data[outcome], cfg)
            terms["joint_p"] = float("nan")
        else:
            terms = tidy_terms(result, "univariable", data[outcome], cfg)
            terms["joint_p"] = joint_p_value(result, var)
        terms["problems"] = "; ".join(problems) or None
        out.append(terms)
    return pd.concat(out, ignore_index=True)


def select_predictors(uni: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Candidate predictors for the multivariable model, with the reason for each.

    Grain: one row per configured predictor (config order). ``selected`` is True if
    the joint univariable p-value is below ``screen_p`` or the predictor is in
    ``clinically_important``.
    """
    lr = cfg["logistic_regression"]
    p = uni.groupby("variable", sort=False)["joint_p"].first()
    rows = []
    for var in predictor_types(cfg):
        screened = bool(p[var] < lr["screen_p"])
        important = var in lr["clinically_important"]
        reason = " and ".join(r for r, ok in ((f"p < {lr['screen_p']}", screened),
                                              ("clinically important", important)) if ok) or "not selected"
        rows.append({"variable": var, "joint_p": float(p[var]), "selected": screened or important, "reason": reason})
    out = pd.DataFrame(rows)
    log.info("select_predictors: %s", out.set_index("variable")["reason"].to_dict())
    return out


def multivariable(df: pd.DataFrame, predictors: list[str], cfg: dict, model: str,
                  clustered: bool) -> tuple[pd.DataFrame, dict, pd.DataFrame]:
    """Complete-case multivariable logistic regression.

    Returns
    -------
    (terms, diagnostics, vif)
        ``terms``: one row per term. ``diagnostics``: one dict (n, events, EPV,
        maximum VIF, problems). ``vif``: one row per design column.

    Raises
    ------
    ValueError
        If the fit did not converge or shows (quasi-)separation: such a model
        gives no valid estimates, so the run stops rather than reporting them.
    """
    lr, outcome = cfg["logistic_regression"], cfg["columns"]["outcome"]
    data = df.dropna(subset=predictors)
    check_both_outcomes(data, predictors, cfg, f"multivariable[{model}]")
    X, _ = design_matrix(data, predictors, cfg)
    y = data[outcome]
    result, problems = fit_logit(y, X, data[lr["cluster_col"]] if clustered else None)
    if problems:
        raise ValueError(f"multivariable[{model}]: the model fit is not valid ({'; '.join(problems)}); "
                         "its odds ratios would be meaningless. Check the model_selection and sparse-level "
                         "output for a predictor or level with (almost) no events")
    vif = vif_table(X).assign(model=model, flagged=lambda v: v["vif"] > lr["vif_flag"])
    diag = {"model": model, "n_episodes": len(df), "n_used": len(y), "events": int(y.sum()),
            "non_events": int((y == 0).sum()), "n_parameters": X.shape[1], "epv": epv(y, X.shape[1]),
            "max_vif": float(vif["vif"].max()) if len(vif) else float("nan"),
            "n_vif_flagged": int(vif["flagged"].sum()), "clustered": clustered,
            "n_clusters": int(data[lr["cluster_col"]].nunique()), "problems": "; ".join(problems) or None}
    log.info("multivariable[%s]: n=%d, events=%d, parameters=%d, EPV=%.1f, max VIF=%.2f", model, diag["n_used"],
             diag["events"], diag["n_parameters"], diag["epv"], diag["max_vif"])
    return tidy_terms(result, model, y, cfg), diag, vif


def subgroups(df: pd.DataFrame, predictors: list[str], cfg: dict) -> pd.DataFrame:
    """The primary model within each level of each ``subgroups`` variable (exploratory).

    Grain: one row per (stratum, term) for estimated strata, and one row per
    stratum that was not estimated. The stratifying variable is left out of its
    own strata. Strata with EPV below ``min_subgroup_epv`` are not fitted;
    EPV below ``stable_subgroup_epv`` is flagged as unstable. Terms with no
    variation in a stratum are dropped and listed in ``dropped_terms``. A stratum
    whose fit has convergence or separation problems is reported as not
    estimable, with no odds ratios.
    """
    lr, outcome = cfg["logistic_regression"], cfg["columns"]["outcome"]
    out = []
    for by in lr["subgroups"]:
        preds = [p for p in predictors if p != by]
        for stratum in level_order(df[by], by, cfg):
            data = df[df[by] == stratum].dropna(subset=preds)
            y = data[outcome]
            base = {"subgroup": by, "stratum": stratum, "n": len(y), "events": int(y.sum())}
            try:
                X, dropped = design_matrix(data, preds, cfg, drop_constant=True)
            except ValueError as err:
                out.append(pd.DataFrame([{**base, "status": f"not estimable: {err}"}]))
                continue
            base.update(n_parameters=X.shape[1], epv=epv(y, X.shape[1]), dropped_terms="; ".join(dropped) or None)
            if not base["epv"] >= lr["min_subgroup_epv"]:
                out.append(pd.DataFrame([{**base, "status": f"not estimable: EPV < {lr['min_subgroup_epv']}"}]))
                continue
            result, problems = fit_logit(y, X, data[lr["cluster_col"]])
            if problems:
                out.append(pd.DataFrame([{**base, "status": "not estimable: " + "; ".join(problems),
                                          "problems": "; ".join(problems)}]))
                continue
            status = "unstable: EPV < %s" % lr["stable_subgroup_epv"] if base["epv"] < lr["stable_subgroup_epv"] else "ok"
            terms = tidy_terms(result, "subgroup", y, cfg).drop(columns=["model", "n", "events"])
            out.append(terms.assign(**base, status=status, problems=None))
    cols = ["subgroup", "stratum", "status", "n", "events", "n_parameters", "epv", "dropped_terms", "variable",
            "level", "reference", "odds_ratio", "ci_lower", "ci_upper", "p_value", "problems"]
    return pd.concat(out, ignore_index=True).reindex(columns=cols)


def period_episodes(episodes: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Episodes whose attributed surgery started on or after ``prophylaxis_period.start``.

    Grain: one row per infection episode (a subset). Episodes with no surgery start
    are left out and counted in the log.
    """
    pp = cfg["logistic_regression"]["prophylaxis_period"]
    if pp["date_col"] not in episodes.columns:
        raise ValueError(f"period_episodes: episodes is missing column '{pp['date_col']}'")
    when = pd.to_datetime(episodes[pp["date_col"]], errors="coerce")
    kept = episodes[when >= pd.Timestamp(str(pp["start"]))].copy()
    log.info("period_episodes: %d of %d episodes have surgery start on or after %s (%d with no start date)",
             len(kept), len(episodes), pp["start"], int(when.isna().sum()))
    return kept


def prophylaxis_period_model(episodes: pd.DataFrame, predictors: list[str],
                             cfg: dict) -> tuple[pd.DataFrame, dict, pd.DataFrame]:
    """Prophylaxis estimated on episodes from ``prophylaxis_period.start`` onwards (secondary analysis).

    Parameters
    ----------
    episodes : pd.DataFrame
        One row per infection episode, before ``prepare_model_data`` (sparse levels
        are merged again within the period, so the counts match the model's data).
    predictors : list[str]
        The primary-model predictors (without the prophylaxis variable).

    Returns
    -------
    (terms, diagnostics, vif)
        ``terms``: the univariable prophylaxis fit (model ``prophylaxis_univariable``)
        and the adjusted model (``prophylaxis_period``), both clustered by patient.
        If the period data cannot be modelled (e.g. a sparse reference level or
        separation), ``terms`` and ``vif`` are empty and ``diagnostics['problems']``
        says why: this secondary model does not stop the run.
    """
    var = cfg["logistic_regression"]["prophylaxis_period"]["variable"]
    model = "prophylaxis_period"
    sub = period_episodes(episodes, cfg)
    try:
        data, merged = prepare_model_data(sub, cfg)
        uni = univariable(data, cfg, variables=[var]).assign(model="prophylaxis_univariable")
        terms, diag, vif = multivariable(data, [*predictors, var], cfg, model, clustered=True)
    except ValueError as err:
        log.warning("prophylaxis_period_model: not estimable: %s", err)
        diag = {"model": model, "n_episodes": len(sub), "clustered": True, "problems": f"not estimable: {err}"}
        return pd.DataFrame(columns=TERM_COLUMNS), diag, pd.DataFrame(columns=["term", "vif", "model", "flagged"])
    diag["merged_levels"] = "; ".join(f"{r.variable}: {r.level} -> {r.merged_into}" for r in merged.itertuples()) or None
    return pd.concat([uni[TERM_COLUMNS], terms], ignore_index=True), diag, vif


def secondary_model(data: pd.DataFrame, predictors: list[str], cfg: dict,
                    model: str) -> tuple[pd.DataFrame, dict, pd.DataFrame]:
    """``multivariable`` (clustered) for a secondary analysis: a fit that fails is reported, not raised.

    Returns ``(terms, diagnostics, vif)``; on failure ``terms`` and ``vif`` are empty and
    ``diagnostics['problems']`` starts with 'not estimable'.
    """
    try:
        return multivariable(data, predictors, cfg, model, clustered=True)
    except ValueError as err:
        log.warning("secondary_model[%s]: not estimable: %s", model, err)
        diag = {"model": model, "n_episodes": len(data), "clustered": True, "problems": f"not estimable: {err}"}
        return pd.DataFrame(columns=TERM_COLUMNS), diag, pd.DataFrame(columns=["term", "vif", "model", "flagged"])


def sensitivity_models(episodes: pd.DataFrame, data: pd.DataFrame, predictors: list[str],
                       cfg: dict) -> tuple[list[pd.DataFrame], list[dict], list[pd.DataFrame]]:
    """The primary model refitted under ``logistic_regression.sensitivity`` (one model per setting).

    Parameters
    ----------
    episodes : pd.DataFrame
        One row per episode before ``prepare_model_data`` (its site is before sparse merging).
    data : pd.DataFrame
        The prepared model data of the primary model (one row per episode).
    predictors : list[str]
        The primary-model predictors.

    Returns
    -------
    (terms, diagnostics, vifs)
        Lists with one entry per model: ``sens_no_<site>_site`` (episodes with that site
        removed) and ``sens_<variable>_missing`` (missing values as their own level; only
        if the variable is a predictor).
    """
    sens, site = cfg["logistic_regression"]["sensitivity"], cfg["columns"]["site"]
    out: tuple[list, list, list] = ([], [], [])
    level = sens["exclude_site"]
    drop_ids = set(episodes.loc[episodes[site] == level, "infection_id"])
    kept = data[~data["infection_id"].isin(drop_ids)]
    log.info("sensitivity_models: %d of %d episodes have site '%s' and are left out", len(data) - len(kept),
             len(data), level)
    for part, value in zip(out, secondary_model(kept, predictors, cfg, f"sens_no_{level}_site")):
        part.append(value)
    for var, missing in sens["missing_as_level"].items():
        if var not in predictors:
            log.info("sensitivity_models: '%s' is not in the primary model; no missing-level model", var)
            continue
        if predictor_types(cfg)[var] != "categorical":
            raise ValueError(f"sensitivity_models: '{var}' is not categorical; missing_as_level needs a category")
        filled = data.assign(**{var: data[var].fillna(missing)})
        for part, value in zip(out, secondary_model(filled, predictors, cfg, f"sens_{var}_missing")):
            part.append(value)
    return out
