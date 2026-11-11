#!/usr/bin/env python3
"""BrandBridge freeze v1 - exploratory data analysis (EDA), single editable Word report.

Runs the 15 EDA steps plus the cluster analysis on the frozen Parquet export and writes ONE Word file:

    <out>/BrandBridge_EDA_Report.docx     cover, contents, every chart, table, key number and suggested decision,
                                          numbered and captioned; all text and tables are native and editable

A4 landscape. After opening in Word, right-click the Contents line and choose Update Field (or press F9) to build the
table of contents. Charts are embedded images; their numbers are in the tables next to them.

Leakage rules built in:
  * Campaigns, requirements, brands and products of the TEST split are only counted, never explored.
  * Human pair labels are only used for rater agreement (step 14), never joined to features.
  * Creators are explored as one candidate pool (they are inputs in every split); test_only is reported.

Usage (Windows or macOS):
    pip install pandas pyarrow numpy matplotlib scipy scikit-learn python-docx
    python eda_freeze_v1.py                                   # data from BB_DATA, else ~/brandbridge_data
    python eda_freeze_v1.py --data D:/brandbridge_data --out eda_out
    python eda_freeze_v1.py --labels labels/weak_train.parquet --features features/feat_v1.parquet
    python eda_freeze_v1.py --ratings studio_ratings.json    # list of Data Studio rating docs (step 14)
    python eda_freeze_v1.py --embed                          # extra bge-small clusters (pip install sentence-transformers)
    python eda_freeze_v1.py --only 1,3,7,15                  # run some steps only

Column names follow the freeze v1 schema; anything missing is skipped and noted in the report, never fatal.
Step 7's eligibility is an approximation of rules R1-R8 for EDA only, not the production rule set.
"""
from __future__ import annotations

import argparse
import difflib
import io
import json
import math
import os
import re
import sys
import time
import traceback
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter, PercentFormatter  # noqa: E402

try:
    import docx  # noqa: F401
except ImportError:  # pragma: no cover
    sys.exit("python-docx is missing: pip install python-docx")
try:
    from scipy import stats
    from scipy.cluster.hierarchy import dendrogram, fcluster, linkage
    from scipy.spatial.distance import squareform
except ImportError:  # pragma: no cover
    sys.exit("scipy is missing: pip install scipy")
try:
    from sklearn.cluster import KMeans
    from sklearn.decomposition import PCA, TruncatedSVD
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.manifold import TSNE
    from sklearn.metrics import (adjusted_rand_score, cohen_kappa_score, normalized_mutual_info_score,
                                 roc_auc_score, silhouette_score)
    from sklearn.model_selection import cross_val_score
    from sklearn.preprocessing import StandardScaler, normalize
except ImportError:  # pragma: no cover
    sys.exit("scikit-learn is missing: pip install scikit-learn")

SEED = 20261106
RNG = np.random.default_rng(SEED)
T0 = pd.Timestamp("2026-11-06T21:21:12Z")
SPLITS_SHA = "6a159db8ec6a5e874665e6468297567c2faf42d1510023ff723c065999d444e8"
MASK_RE = re.compile(r"\[(?:MASKED|REDACTED|EMAIL|PHONE|URL|NAME|HANDLE|PII)[^\]]*\]|<(?:masked|redacted)[^>]*>|\*{3,}|█+",
                     re.I)
HINGLISH = {"hai", "hain", "nahi", "nahin", "kya", "aur", "ke", "ki", "ka", "ko", "se", "mein", "hum", "aap", "yeh", "ye",
            "wala", "wali", "karo", "karna", "chahiye", "bhi", "sirf", "bahut", "accha", "acha", "kaise", "abhi", "jaldi"}
CAMPAIGN_TO_CREATOR_FORMAT = {"INSTAGRAM_POST": ["INSTAGRAM_STATIC_POST", "INSTAGRAM_CAROUSEL"],
                              "YOUTUBE_VIDEO": ["YOUTUBE_LONG_FORM"], "YOUTUBE_SHORT": ["YOUTUBE_SHORTS"]}
BANDS = ["nano", "micro", "mid", "macro", "mega", "unknown"]

# ---------------------------------------------------------------------------------------------- style
PALETTE = ["#3B6EA5", "#E07B39", "#3A9D6E", "#C8553D", "#8E6CB4", "#D4A72C", "#4FA3B5", "#9A7B5B",
           "#C0608F", "#6B7A8F", "#7FB069", "#E8A87C", "#5C6BC0", "#A1887F", "#26A69A", "#EF5350"]
C_MAIN, C_ALT, C_GOOD, C_BAD, C_GREY = "#3B6EA5", "#E07B39", "#3A9D6E", "#C8553D", "#9AA5B1"


def style() -> None:
    plt.rcParams.update({
        "figure.dpi": 100, "savefig.dpi": 140, "figure.facecolor": "white", "savefig.facecolor": "white",
        "font.size": 10, "font.family": "DejaVu Sans", "axes.titlesize": 12, "axes.titleweight": "semibold",
        "axes.titlepad": 10, "axes.labelsize": 10, "axes.labelcolor": "#333", "axes.edgecolor": "#BBB",
        "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": "#E6E6E6",
        "grid.linewidth": 0.8, "axes.axisbelow": True, "xtick.color": "#444", "ytick.color": "#444",
        "xtick.labelsize": 9, "ytick.labelsize": 9, "legend.fontsize": 9, "legend.frameon": False,
        "axes.prop_cycle": plt.cycler(color=PALETTE), "figure.max_open_warning": 0,
    })


def thousands(x, _pos=None) -> str:
    if abs(x) >= 1e6:
        return f"{x / 1e6:.1f}M"
    if abs(x) >= 1e3:
        return f"{x / 1e3:.0f}k"
    return f"{x:.0f}" if float(x).is_integer() else f"{x:.2f}"


def pow10(x, _pos=None) -> str:
    return thousands(10 ** x)


# ---------------------------------------------------------------------------------------------- report model
SECTIONS: list[dict] = []
DECISIONS: list[tuple[str, str, str]] = []
K: dict[str, object] = {}
FIG_N = [0]
TAB_N = [0]


def section(title: str, intro: str) -> None:
    SECTIONS.append({"id": f"s{len(SECTIONS)}", "title": title, "intro": intro, "blocks": []})


def cur() -> dict:
    if not SECTIONS:
        section("Setup", "")
    return SECTIONS[-1]


def text(s: str) -> None:
    cur()["blocks"].append(("text", s))


def warn(s: str) -> None:
    cur()["blocks"].append(("warn", s))


def kpis(items: list[tuple[str, object, str]]) -> None:
    """items: (label, value, hint)."""
    cur()["blocks"].append(("kpis", items))


def decide(finding: str, action: str) -> None:
    DECISIONS.append((cur()["title"], finding, action))


def figure(caption: str, fig=None) -> None:
    fig = fig or plt.gcf()
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    FIG_N[0] += 1
    width_in = float(fig.get_size_inches()[0])
    plt.close("all")
    cur()["blocks"].append(("figure", FIG_N[0], caption, buf.getvalue(), width_in))


def table(df: pd.DataFrame, caption: str, max_rows: int = 15, pct: tuple = (), index: bool = False) -> pd.DataFrame:
    d = df.reset_index() if index else df.copy()
    TAB_N[0] += 1
    cur()["blocks"].append(("table", TAB_N[0], caption, d, max_rows, set(pct)))
    return df


def fmt_cell(v, col: str, pct: set, intcol: bool = False) -> tuple[str, bool]:
    """Return (text, is_numeric)."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "–", True
    if isinstance(v, (list, tuple, np.ndarray)):
        return ", ".join(str(x) for x in list(v)[:8]), False
    if isinstance(v, (bool, np.bool_)):
        return ("yes" if v else "no"), False
    if isinstance(v, (int, np.integer)):
        return f"{int(v):,}", True
    if isinstance(v, (float, np.floating)):
        c = col.lower()
        if col in pct or c.endswith(("share", "_rate", "purity")) or c.startswith("share"):
            return (f"{v:.1%}" if abs(v) <= 1.5 else f"{v:,.1f}"), True
        if "p_value" in c:
            return (f"{v:.2e}" if v < 1e-3 else f"{v:.3f}"), True
        if intcol and abs(v) < 1e15:
            return f"{int(round(v)):,}", True
        if abs(v) >= 1000:
            return f"{v:,.0f}", True
        return f"{v:.3g}" if abs(v) < 1 else f"{v:,.2f}", True
    return str(v), False


def barh(s: pd.Series, title: str, xlabel: str, caption: str, color: str = C_MAIN, pct: bool = False) -> None:
    s = s.dropna()
    s = s.iloc[::-1]
    fig, ax = plt.subplots(figsize=(9, max(2.6, 0.32 * len(s) + 1.2)))
    bars = ax.barh([str(i) for i in s.index], s.values, color=color, height=0.7)
    ax.set_title(title)
    ax.set_xlabel(xlabel)
    ax.grid(axis="y", visible=False)
    mx = s.max() if len(s) else 1
    for b, v in zip(bars, s.values):
        ax.text(b.get_width() + mx * 0.01, b.get_y() + b.get_height() / 2, f"{v:.0%}" if pct else f"{v:,.0f}",
                va="center", fontsize=8, color="#333")
    ax.set_xlim(0, mx * 1.12 if mx > 0 else 1)
    if pct:
        ax.xaxis.set_major_formatter(PercentFormatter(1.0))
    figure(caption, fig)


def heatmap(mat: pd.DataFrame, title: str, caption: str, fmt: str = "{:.2f}", cmap: str = "Blues",
            vmin=None, vmax=None, xlabel: str = "", ylabel: str = "", cbar_label: str = "", hide_below=None) -> None:
    m = mat.astype(float)
    h = min(16, max(3.8, 0.38 * m.shape[0] + 1.8))
    w = min(18, max(6.5, 0.55 * m.shape[1] + 3.5))
    fig, ax = plt.subplots(figsize=(w, h))
    im = ax.imshow(m.values, aspect="auto", cmap=cmap, vmin=vmin, vmax=vmax)
    cb = fig.colorbar(im, ax=ax, fraction=0.035, pad=0.02)
    if cbar_label:
        cb.set_label(cbar_label)
    ax.set_xticks(range(m.shape[1]))
    ax.set_xticklabels([str(c) for c in m.columns], rotation=40, ha="right")
    ax.set_yticks(range(m.shape[0]))
    ax.set_yticklabels([str(i) for i in m.index])
    ax.grid(False)
    ax.set_title(title)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    if m.size <= 600:
        lo = np.nanmin(m.values) if vmin is None else vmin
        hi = np.nanmax(m.values) if vmax is None else vmax
        mid = (lo + hi) / 2
        for i in range(m.shape[0]):
            for j in range(m.shape[1]):
                v = m.values[i, j]
                if pd.notna(v) and (hide_below is None or abs(v) >= hide_below):
                    dark = abs(v) > 0.6 * max(abs(lo), abs(hi)) if cmap in ("coolwarm", "RdBu_r") else v > mid
                    ax.text(j, i, fmt.format(v), ha="center", va="center", fontsize=7.5,
                            color="white" if dark else "#222")
    figure(caption, fig)


def shist(ax, x, bins: int = 40, **kw) -> None:
    """Histogram that never fails on empty or (near-)constant data."""
    a = pd.Series(np.asarray(x, dtype=float)).replace([np.inf, -np.inf], np.nan).dropna()
    if a.empty:
        ax.text(0.5, 0.5, "no data", transform=ax.transAxes, ha="center", color="#888")
        return
    kw.setdefault("edgecolor", "white")
    kw.setdefault("linewidth", 0.4)
    nb = int(max(1, min(bins, a.nunique())))
    try:
        ax.hist(a, bins=nb, **kw)
    except ValueError:
        ax.hist(a, bins=1, range=(a.min() - 0.5, a.max() + 0.5), **kw)


def scatter_groups(ax, xy, groups, title, order=None, max_groups=10, s=10) -> None:
    g = pd.Series(np.asarray(groups)).astype(str)
    order = order or g.value_counts().index.tolist()
    shown = order[:max_groups]
    other = ~g.isin(shown)
    if other.any():
        ax.scatter(xy[other.values, 0], xy[other.values, 1], s=s * 0.6, c="#D5D9DE", alpha=0.6, label="other", linewidths=0)
    for i, k_ in enumerate(shown):
        m = (g == k_).values
        ax.scatter(xy[m, 0], xy[m, 1], s=s, alpha=0.8, color=PALETTE[i % len(PALETTE)], label=k_, linewidths=0)
    ax.set_title(title)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.grid(False)
    ax.legend(loc="center left", bbox_to_anchor=(1.0, 0.5), markerscale=2, fontsize=8)


# ---------------------------------------------------------------------------------------------- data helpers
def first(df, *names):
    if df is None:
        return None
    for n in names:
        if n in df.columns:
            return n
    return None


def as_list(v) -> list[str]:
    if v is None:
        return []
    if isinstance(v, float) and math.isnan(v):
        return []
    if isinstance(v, np.ndarray):
        v = v.tolist()
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return []
        if s[0] in "[{":
            try:
                v = json.loads(s)
            except ValueError:
                v = [x for x in re.split(r"[;,|]", s.strip("[]{}")) if x]
        else:
            v = [x for x in re.split(r"[;,|]", s) if x]
    if isinstance(v, dict):
        v = list(v.keys())
    if not isinstance(v, (list, tuple, set)):
        v = [v]
    out = []
    for x in v:
        if isinstance(x, dict):
            x = x.get("code") or x.get("name") or x.get("value") or json.dumps(x, sort_keys=True)
        if x is None:
            continue
        x = str(x).strip().strip('"').lower()
        if x:
            out.append(x)
    return out


def as_obj(v) -> dict:
    if isinstance(v, dict):
        return v
    if isinstance(v, str) and v.strip().startswith("{"):
        try:
            return json.loads(v)
        except ValueError:
            return {}
    return {}


def num(s) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def counts(series_of_lists, top: int | None = None) -> pd.Series:
    c = Counter()
    for v in series_of_lists:
        c.update(set(as_list(v)))
    s = pd.Series(c, dtype="float").sort_values(ascending=False)
    return s.head(top) if top else s


def cramers_v(x: pd.Series, y: pd.Series) -> float:
    t = pd.crosstab(x, y)
    if t.shape[0] < 2 or t.shape[1] < 2:
        return float("nan")
    chi2 = stats.chi2_contingency(t, correction=False)[0]
    n = t.values.sum()
    r, k = t.shape
    phi2 = max(0.0, chi2 / n - (k - 1) * (r - 1) / (n - 1))
    rc, kc = r - (r - 1) ** 2 / (n - 1), k - (k - 1) ** 2 / (n - 1)
    return float(math.sqrt(phi2 / max(1e-9, min(kc - 1, rc - 1))))


def gini(x) -> float:
    a = np.sort(np.asarray(x, dtype=float))
    if a.size == 0 or a.sum() == 0:
        return float("nan")
    i = np.arange(1, a.size + 1)
    return float((2 * (i * a).sum()) / (a.size * a.sum()) - (a.size + 1) / a.size)


def pick_k(X, ks, sample: int = 1500):
    idx = RNG.choice(X.shape[0], size=min(sample, X.shape[0]), replace=False)
    rows = []
    for k in ks:
        if k >= X.shape[0]:
            break
        lab = KMeans(n_clusters=k, n_init=10, random_state=SEED).fit_predict(X)
        s = silhouette_score(X[idx], lab[idx]) if len(set(lab[idx])) > 1 else float("nan")
        rows.append({"k (clusters)": k, "silhouette": s})
    tab = pd.DataFrame(rows)
    best = int(tab.sort_values("silhouette", ascending=False).iloc[0]["k (clusters)"]) if len(tab) else ks[0]
    return best, tab


def silhouette_plot(tab: pd.DataFrame, best: int, title: str, caption: str) -> None:
    fig, ax = plt.subplots(figsize=(7, 3.4))
    ax.plot(tab["k (clusters)"], tab["silhouette"], marker="o", color=C_MAIN)
    ax.axvline(best, color=C_BAD, ls="--", lw=1)
    ax.annotate(f"chosen k = {best}", (best, tab["silhouette"].max()), xytext=(8, -4), textcoords="offset points",
                color=C_BAD, fontsize=9)
    ax.set_xlabel("number of clusters k")
    ax.set_ylabel("silhouette (higher = cleaner)")
    ax.set_title(title)
    figure(caption, fig)


# ---------------------------------------------------------------------------------------------- load and frames
D: dict[str, pd.DataFrame] = {}
CR = pd.DataFrame()
CP = pd.DataFrame()
SNAP_LATEST = pd.DataFrame()
EL: dict[str, object] = {}
ARGS = argparse.Namespace()


def load(data: Path) -> None:
    pdir = data / "parquet"
    if not pdir.is_dir():
        sys.exit(f"No parquet/ folder under {data}. Set BB_DATA or pass --data.")
    for f in sorted(pdir.glob("*.parquet")):
        D[f.stem] = pd.read_parquet(f)
    sj = data / "splits" / "splits_v1.json.sha256"
    K["splits_sha_ok"] = sj.exists() and sj.read_text(encoding="utf-8").split()[0] == SPLITS_SHA
    print(f"loaded {len(D)} tables: " + ", ".join(f"{k}={len(v):,}" for k, v in D.items()))


def build_frames() -> None:
    global CR, CP, SNAP_LATEST
    cp = D.get("creator_profiles", pd.DataFrame()).copy()
    sa = D.get("social_accounts", pd.DataFrame())
    sm = D.get("social_metric_snapshots", pd.DataFrame())
    cr = pd.DataFrame({"id": cp["id"]})
    cr["categories"] = cp[first(cp, "categories")].map(as_list) if first(cp, "categories") else [[]] * len(cp)
    cr["primary_category"] = cr["categories"].map(lambda l: l[0] if l else "(none)")
    cr["n_categories"] = cr["categories"].map(len)
    cr["languages"] = cp[first(cp, "languages")].map(as_list) if first(cp, "languages") else [[]] * len(cp)
    cr["primary_language"] = cr["languages"].map(lambda l: l[0] if l else "(none)")
    cr["formats"] = cp["content_formats"].map(lambda v: [x.upper() for x in as_list(v)]) if "content_formats" in cp else [[]] * len(cp)
    for c in ("gender", "city", "country_code", "creator_role", "is_discoverable", "completeness_score",
              "data_provenance", "headline", "bio", "user_id"):
        if c in cp:
            cr[c] = cp[c].values
    cr["gender"] = cr.get("gender", pd.Series(index=cr.index, dtype=object)).fillna("NULL").astype(str).str.upper()
    aud = cp["audience_summary"].map(as_obj) if "audience_summary" in cp else pd.Series([{}] * len(cp))
    cr["reach_band"] = aud.map(lambda a: str(a.get("reach_band") or "unknown").lower()).values
    cr["reach"] = num(aud.map(lambda a: a.get("reach"))).values
    cr["country_code"] = cr.get("country_code", pd.Series(index=cr.index, dtype=object)).fillna("unknown").astype(str).str.upper()

    if len(sa) and len(sm):
        ts = first(sm, "captured_at")
        last = (sm.sort_values(ts) if ts else sm).groupby("social_account_id").tail(1)
        SNAP_LATEST = last.merge(sa[["id", "profile_id", "profile_kind", "platform"] +
                                    [c for c in ("data_provenance", "handle") if c in sa]],
                                 left_on="social_account_id", right_on="id", how="left", suffixes=("", "_acct"))
        er = num(SNAP_LATEST.get("engagement_rate", pd.Series(dtype=float)))
        SNAP_LATEST["er"] = er * (0.01 if er.median(skipna=True) > 1 else 1.0)
        SNAP_LATEST["followers"] = num(SNAP_LATEST.get("followers", pd.Series(dtype=float)))
        SNAP_LATEST["platform"] = SNAP_LATEST["platform"].astype(str).str.upper()
        cs = SNAP_LATEST[SNAP_LATEST["profile_kind"].astype(str).str.upper() == "CREATOR"]
        f = cs.pivot_table(index="profile_id", columns="platform", values="followers", aggfunc="max")
        e = cs.pivot_table(index="profile_id", columns="platform", values="er", aggfunc="median")
        for p in f.columns:
            cr[f"followers_{p.lower()}"] = cr["id"].map(f[p])
            cr[f"er_{p.lower()}"] = cr["id"].map(e[p]) if p in e else np.nan
        posts = first(cs, "posts_last_30d", "posts_last_30_days", "posts_30d")
        if posts:
            cr["posts_30d"] = cr["id"].map(cs.groupby("profile_id")[posts].max())
        if "data_provenance" in cs:
            ig = cs[cs["platform"] == "INSTAGRAM"].groupby("profile_id")["data_provenance"].first()
            cr["ig_provenance"] = cr["id"].map(ig).fillna("none").astype(str).str.upper()
        plats = sa[sa["profile_kind"].astype(str).str.upper() == "CREATOR"].groupby("profile_id")["platform"].agg(
            lambda s: sorted(set(str(x).upper() for x in s)))
        cr["platforms"] = cr["id"].map(plats).map(lambda v: v if isinstance(v, list) else [])
    else:
        cr["platforms"] = [[]] * len(cr)
    fcols = [c for c in cr.columns if c.startswith("followers_")]
    cr["followers_max"] = cr[fcols].max(axis=1) if fcols else np.nan
    cr["log_followers"] = np.log10(cr["followers_max"].clip(lower=1))

    rc = D.get("rate_card_items")
    if rc is not None and len(rc):
        act = rc.copy()
        if "active" in act:
            act = act[act["active"].fillna(True).astype(bool)]
        if "effective_to" in act:
            act = act[act["effective_to"].isna()]
        act["key"] = act["platform"].astype(str).str.upper() + "_" + act["content_type"].astype(str).str.upper()
        act["rate"] = num(act[first(act, "rate_amount", "price_inr", "amount")])
        piv = act.pivot_table(index="creator_id", columns="key", values="rate", aggfunc="min")
        for k_ in piv.columns:
            cr[f"rate_{k_.lower()}"] = cr["id"].map(piv[k_])
        cr["min_active_rate"] = cr["id"].map(act.groupby("creator_id")["rate"].min())
    pr = D.get("creator_preferences")
    if pr is not None and len(pr):
        pr = pr.drop_duplicates("creator_id").set_index("creator_id")
        for c in ("accepted_categories", "excluded_categories", "preferred_models"):
            if c in pr:
                cr[c] = cr["id"].map(pr[c]).map(as_list)
        for c in ("min_rate_inr", "max_campaigns_month", "responds_within_hours"):
            if c in pr:
                cr[c] = num(cr["id"].map(pr[c]))
    for c in ("accepted_categories", "excluded_categories", "preferred_models"):
        if c not in cr:
            cr[c] = [[]] * len(cr)
    CR = cr

    cam = D.get("campaigns", pd.DataFrame()).copy()
    K["campaigns_by_split"] = cam["split"].value_counts().to_dict() if "split" in cam else {}
    K["test_counted_only"] = int((cam.get("split") == "test").sum()) if "split" in cam else 0
    cam = cam[cam["split"].isin(["train", "validation"])] if "split" in cam else cam
    br = D.get("brand_profiles", pd.DataFrame())
    bcol = first(cam, "brand_profile_id", "brand_id")
    if len(br) and bcol:
        cam = cam.merge(br[["id"] + [c for c in ("vertical", "industry", "brand_name", "city") if c in br]]
                        .rename(columns={"id": "_bid", "city": "brand_city"}), left_on=bcol, right_on="_bid", how="left")
    cam["vertical"] = cam.get("vertical", pd.Series(index=cam.index, dtype=object)).fillna("unknown").astype(str).str.lower()
    rq = D.get("campaign_requirements", pd.DataFrame())
    if len(rq):
        keep = [c for c in rq.columns if c not in ("split", "id", "created_at", "updated_at")]
        cam = cam.merge(rq[keep].drop_duplicates("campaign_id").add_prefix("req_"), left_on="id",
                        right_on="req_campaign_id", how="left")
    cam["has_requirements"] = cam.get("req_campaign_id", pd.Series(index=cam.index, dtype=object)).notna()
    empty = pd.Series([[]] * len(cam), index=cam.index)
    cam["cats"] = [sorted(set(as_list(a)) | set(as_list(b))) for a, b in
                   zip(cam.get("creator_categories", empty), cam.get("req_preferred_categories", empty))]
    plat_src = cam["req_platforms"] if "req_platforms" in cam else cam.get("preferred_platforms", empty)
    cam["plats"] = plat_src.map(lambda v: sorted(set(as_list(v))))
    cam["langs"] = cam.get("req_languages", empty).map(as_list)
    cam["fmts"] = cam.get("content_formats", empty).map(lambda v: sorted(set(as_list(v))))
    for c in ("budget_amount", "budget_min", "budget_max", "req_min_followers", "req_max_rate_inr",
              "req_target_age_min", "req_target_age_max"):
        if c in cam:
            cam[c] = num(cam[c])
    CP = cam.reset_index(drop=True)
    print(f"creators {len(CR):,} | train+validation campaigns {len(CP):,} | test campaigns counted only: {K['test_counted_only']}")


# ---------------------------------------------------------------------------------------------- step 1
def step01_health() -> None:
    rows, miss = [], []
    for t, df in D.items():
        idc = "id" if "id" in df else None
        rows.append({"table": t, "rows": len(df), "columns": df.shape[1],
                     "avg % missing": round(100 * df.isna().mean().mean(), 1),
                     "duplicate ids": int(df[idc].duplicated().sum()) if idc else None,
                     "duplicate rows": int(df.astype(str).duplicated().sum()) if len(df) <= 60000 else None})
        for c in df.columns:
            miss.append({"table": t, "column": c, "type": str(df[c].dtype), "% missing": round(100 * df[c].isna().mean(), 1)})
    tab = pd.DataFrame(rows)
    m = pd.DataFrame(miss).sort_values("% missing", ascending=False)
    kpis([("tables", len(D), "non-empty tables in the export"), ("rows", f"{tab['rows'].sum():,}", "all tables"),
          ("columns ≥ 80% empty", int((m["% missing"] >= 80).sum()), "candidates to drop"),
          ("duplicate ids", int(tab["duplicate ids"].fillna(0).sum()), "should be 0")])
    table(tab, "Table overview: size, average missingness and duplicates per table", max_rows=20)
    top = m[m["% missing"] > 0].head(25)
    if len(top):
        barh(top.set_index(top["table"] + " . " + top["column"])["% missing"] / 100, "Most incomplete columns",
             "share of rows missing", "Columns with the highest share of missing values (top 25).", C_BAD, pct=True)
    hi = m[m["% missing"] >= 80]
    if len(hi):
        decide(f"{len(hi)} columns are ≥ 80% empty", "drop as model features unless they are labels or flags")

    fk = [("campaigns", "brand_profile_id", "brand_profiles", "id"),
          ("campaign_requirements", "campaign_id", "campaigns", "id"),
          ("social_metric_snapshots", "social_account_id", "social_accounts", "id"),
          ("creator_content_items", "social_account_id", "social_accounts", "id"),
          ("creator_content_items", "creator_id", "creator_profiles", "id"),
          ("rate_card_items", "creator_id", "creator_profiles", "id"),
          ("rate_card_bundles", "creator_id", "creator_profiles", "id"),
          ("creator_availability", "creator_id", "creator_profiles", "id"),
          ("creator_preferences", "creator_id", "creator_profiles", "id"),
          ("brand_products", "brand_id", "brand_profiles", "id"),
          ("campaigns", "product_id", "brand_products", "id"),
          ("user_roles", "user_id", "users", "id")]
    out = []
    for ct, cc, pt, pc in fk:
        if ct in D and pt in D and cc in D[ct] and pc in D[pt]:
            v = D[ct][cc].dropna()
            out.append({"child column": f"{ct}.{cc}", "parent": f"{pt}.{pc}", "child rows": len(v),
                        "orphans": int((~v.isin(set(D[pt][pc]))).sum())})
    if "social_accounts" in D:
        sa = D["social_accounts"]
        for kind, pt in (("CREATOR", "creator_profiles"), ("BRAND", "brand_profiles")):
            if pt in D:
                v = sa.loc[sa["profile_kind"].astype(str).str.upper() == kind, "profile_id"]
                out.append({"child column": f"social_accounts.profile_id ({kind})", "parent": f"{pt}.id",
                            "child rows": len(v), "orphans": int((~v.isin(set(D[pt]["id"]))).sum())})
    fkt = pd.DataFrame(out)
    table(fkt, "Referential integrity: every child row must point to an existing parent (orphans should be 0)", 20)
    if len(fkt) and fkt["orphans"].sum():
        warn(f"{int(fkt['orphans'].sum())} orphan rows found - fix before building features.")
    prov = []
    for t, df in D.items():
        for c in df.columns:
            if "provenance" in c.lower() and df[c].dtype == object:
                vc = df[c].map(lambda v: v if isinstance(v, str) and not v.startswith("{") else
                               ("(per-field JSON)" if isinstance(v, str) else "(empty)")).value_counts()
                for k_, n in vc.items():
                    prov.append({"table": t, "column": c, "value": k_, "rows": n})
    if prov:
        table(pd.DataFrame(prov), "Data provenance values (live API / public observed / generated) per table", 25)
    table(m.head(40), "Missingness by column (40 most incomplete)", 40)


# ---------------------------------------------------------------------------------------------- step 2
def step02_split_shift() -> None:
    sp = K.get("campaigns_by_split", {})
    kpis([("train campaigns", sp.get("train", 0), "explored"), ("validation campaigns", sp.get("validation", 0), "explored"),
          ("test campaigns", sp.get("test", 0), "counted only"),
          ("splits hash", "OK" if K.get("splits_sha_ok") else "CHECK", "splits_v1.json matches 6a159db8…")])
    tr, va = CP[CP["split"] == "train"], CP[CP["split"] == "validation"]
    rows = []
    for c in ("vertical", "status", "objective"):
        if c in CP:
            t = pd.crosstab(CP[c].fillna("NULL"), CP["split"])
            if t.shape[0] > 1 and t.shape[1] > 1:
                chi2, p, _, _ = stats.chi2_contingency(t)
                rows.append({"feature": c, "test": "chi-square", "statistic": chi2, "p_value": p})
    for c, lbl in (("cats", "categories"), ("plats", "platforms"), ("fmts", "formats"), ("langs", "languages")):
        t = pd.concat([counts(tr[c]), counts(va[c])], axis=1, keys=["train", "validation"]).fillna(0)
        if t.shape[0] > 1:
            chi2, p, _, _ = stats.chi2_contingency(t + 0.5)
            rows.append({"feature": f"{lbl} (multi-label)", "test": "chi-square", "statistic": chi2, "p_value": p})
    for c, lbl in (("budget_amount", "budget"), ("req_min_followers", "min followers"), ("req_max_rate_inr", "max rate"),
                   ("req_target_age_min", "target age min")):
        if c in CP:
            a, b = tr[c].dropna(), va[c].dropna()
            if len(a) > 5 and len(b) > 5:
                ks = stats.ks_2samp(a, b)
                rows.append({"feature": lbl, "test": "Kolmogorov-Smirnov", "statistic": ks.statistic, "p_value": ks.pvalue})
    res = pd.DataFrame(rows)
    if len(res):
        res["verdict"] = np.where(res["p_value"] < 0.01, "differs", "similar")
        table(res, "Train vs validation: do the two splits ask for similar things? (p < 0.01 = differs)", 20)
        shifted = res.loc[res["p_value"] < 0.01, "feature"].tolist()
        if shifted:
            decide(f"train and validation differ on {', '.join(shifted)}", "read validation per vertical; do not over-tune")
    fig, ax = plt.subplots(1, 3, figsize=(16, 4.8))
    for i, (c, lbl) in enumerate((("vertical", "brand vertical"), ("status", "campaign status"))):
        if c in CP:
            ct = pd.crosstab(CP[c], CP["split"], normalize="columns")
            ct.plot.bar(ax=ax[i], color=[C_MAIN, C_ALT], width=0.8)
            ax[i].set_title(f"{lbl.capitalize()} mix by split")
            ax[i].set_xlabel(lbl)
            ax[i].set_ylabel("share of the split's campaigns")
            ax[i].yaxis.set_major_formatter(PercentFormatter(1.0))
            ax[i].tick_params(axis="x", rotation=40)
            ax[i].legend(title="split")
    if "budget_amount" in CP:
        for s_, g in CP.groupby("split"):
            shist(ax[2], np.log10(g["budget_amount"].dropna().clip(lower=1)), bins=30, alpha=0.55, density=True, label=s_,
                  color=C_MAIN if s_ == "train" else C_ALT)
        ax[2].xaxis.set_major_formatter(FuncFormatter(pow10))
        ax[2].set_title("Campaign budget by split")
        ax[2].set_xlabel("budget (INR, log scale)")
        ax[2].set_ylabel("density")
        ax[2].legend(title="split")
    figure("Train vs validation side by side: vertical mix, status mix and budget distribution.", fig)


# ---------------------------------------------------------------------------------------------- step 3
def step03_creators() -> None:
    cr = CR
    g = cr["gender"].value_counts()
    known = g.drop([x for x in ("NULL", "PREFER_NOT_TO_SAY", "UNKNOWN") if x in g.index]).sum() / max(1, g.sum())
    K["gender_known"] = known
    roles = cr.get("creator_role", pd.Series(dtype=str)).value_counts().to_dict()
    kpis([("creators", f"{len(cr):,}", "candidate pool, all splits"),
          ("pool / test_only", f"{roles.get('pool', 0):,} / {roles.get('test_only', 0):,}", "test_only never used as labels"),
          ("median followers", thousands(cr["followers_max"].median()) if cr["followers_max"].notna().any() else "–",
           "max across platforms"), ("known gender", f"{known:.0%}", "self-stated cues only")])

    fig, ax = plt.subplots(1, 2, figsize=(15, 4.6))
    rb = cr["reach_band"].value_counts()
    order = [b for b in BANDS if b in rb.index]
    bars = ax[0].bar(order, rb[order].values, color=C_MAIN)
    for b, v in zip(bars, rb[order].values):
        ax[0].text(b.get_x() + b.get_width() / 2, v, f"{v:,}\n{v / rb.sum():.0%}", ha="center", va="bottom", fontsize=8)
    ax[0].set_title("Creators by reach band")
    ax[0].set_xlabel("reach band")
    ax[0].set_ylabel("creators")
    ax[0].set_ylim(0, rb.max() * 1.25)
    pc = cr["platforms"].map(lambda l: " + ".join(x.title() for x in l) if l else "(none)").value_counts()
    ax[1].pie(pc.values, labels=[f"{k} ({v:,})" for k, v in pc.items()], colors=PALETTE[:len(pc)], startangle=90,
              wedgeprops={"width": 0.45, "edgecolor": "white"}, textprops={"fontsize": 9})
    ax[1].set_title("Platform mix (accounts per creator)")
    figure("Creator size (reach band) and which platforms each creator has an account on.", fig)

    fcols = [c for c in cr.columns if c.startswith("followers_") and c != "followers_max"]
    ecols = [c for c in cr.columns if c.startswith("er_")]
    if fcols:
        fig, ax = plt.subplots(1, 2, figsize=(15, 4.6))
        for i, c in enumerate(fcols):
            shist(ax[0], np.log10(cr[c].dropna().clip(lower=1)), bins=40, alpha=0.6, label=c.split("_", 1)[1].title(),
                  color=PALETTE[i])
        ax[0].xaxis.set_major_formatter(FuncFormatter(pow10))
        ax[0].set_title("Followers per platform")
        ax[0].set_xlabel("followers (log scale)")
        ax[0].set_ylabel("creators")
        ax[0].legend(title="platform")
        rows = []
        if ecols:
            pos = np.arange(len(order))
            w = 0.8 / len(ecols)
            for i, c in enumerate(ecols):
                data = []
                for b in order:
                    v = cr.loc[cr["reach_band"] == b, c].dropna()
                    data.append(v.values if len(v) else np.array([0.0]))
                    if len(v):
                        rows.append({"platform": c[3:].title(), "reach band": b, "creators": len(v),
                                     "median engagement": v.median(), "p10": v.quantile(.1), "p90": v.quantile(.9)})
                bp = ax[1].boxplot(data, positions=pos + i * w - 0.4 + w / 2, widths=w * 0.85, showfliers=False,
                                   patch_artist=True)
                for patch in bp["boxes"]:
                    patch.set_facecolor(PALETTE[i])
                    patch.set_alpha(0.75)
                ax[1].plot([], [], color=PALETTE[i], lw=8, label=c[3:].title())
            ax[1].set_xticks(pos)
            ax[1].set_xticklabels(order)
            ax[1].yaxis.set_major_formatter(PercentFormatter(1.0))
            ax[1].set_title("Engagement rate by reach band")
            ax[1].set_xlabel("reach band")
            ax[1].set_ylabel("engagement rate (followers based)")
            ax[1].legend(title="platform")
        figure("Followers span several orders of magnitude; engagement falls as creators grow.", fig)
        if rows:
            table(pd.DataFrame(rows), "Engagement rate by platform and reach band (median, 10th and 90th percentile)", 20,
                  pct=("median engagement", "p10", "p90"))
        sk = float(stats.skew(cr["followers_max"].dropna())) if cr["followers_max"].notna().sum() > 3 else float("nan")
        text(f"Followers (max across platforms) have skewness **{sk:.1f}**, so raw counts would dominate any distance or linear model.")
        if sk > 2:
            decide(f"followers are heavily right-skewed (skew {sk:.1f})", "use log10(followers) or a percentile within platform")
        decide("engagement falls with tier", "use engagement percentile within (platform, reach band), not the raw rate")

    fig, ax = plt.subplots(1, 2, figsize=(15, 6.5), gridspec_kw={"width_ratios": [1.3, 1]})
    for a, (col, top, lbl) in zip(ax, (("categories", 25, "categories"), ("languages", 15, "languages"))):
        s = counts(cr[col], top).iloc[::-1]
        if len(s):
            bars = a.barh(s.index, s.values, color=C_MAIN if col == "categories" else C_GOOD, height=0.7)
            for b, v in zip(bars, s.values):
                a.text(b.get_width() + s.max() * 0.01, b.get_y() + b.get_height() / 2, f"{v:,.0f}", va="center", fontsize=8)
            a.set_xlim(0, s.max() * 1.12)
        a.set_title(f"Top {top} creator {lbl}")
        a.set_xlabel("creators (a creator can have several)")
        a.grid(axis="y", visible=False)
    figure("What creators make content about and which languages they use.", fig)

    fig, ax = plt.subplots(1, 2, figsize=(15, 4.6))
    ax[0].bar(g.index, g.values, color=[C_GREY if x in ("NULL", "PREFER_NOT_TO_SAY", "UNKNOWN") else C_MAIN for x in g.index])
    for i, v in enumerate(g.values):
        ax[0].text(i, v, f"{v:,}", ha="center", va="bottom", fontsize=8)
    ax[0].set_title("Creator gender label")
    ax[0].set_xlabel("gender label (grey = not known)")
    ax[0].set_ylabel("creators")
    ax[0].tick_params(axis="x", rotation=20)
    if "city" in cr:
        cty = cr["city"].fillna("(missing)").value_counts().head(12).iloc[::-1]
        ax[1].barh(cty.index, cty.values, color=C_ALT)
        ax[1].set_title("Top 12 creator cities")
        ax[1].set_xlabel("creators")
        ax[1].grid(axis="y", visible=False)
    else:
        ax[1].axis("off")
    figure("Gender is mostly unknown by design (labels need a self-stated cue); city coverage on the right.", fig)
    if known < 0.3:
        decide(f"gender known for only {known:.0%} of creators", "do not use gender as a ranking feature; report gender targeting as untested")

    extra = []
    if "posts_30d" in cr:
        extra.append((cr["posts_30d"], "posts in the last 30 days"))
    ci = D.get("creator_content_items")
    if ci is not None and "creator_id" in ci:
        extra.append((ci.groupby("creator_id").size(), "content items per creator"))
    if extra:
        fig, ax = plt.subplots(1, len(extra), figsize=(7.5 * len(extra), 4.2), squeeze=False)
        for a, (v, lbl) in zip(ax[0], extra):
            v = v.dropna()
            shist(a, v.clip(upper=v.quantile(.99)), bins=40, color=C_MAIN)
            a.axvline(v.median(), color=C_BAD, ls="--", lw=1)
            a.set_title(lbl.capitalize())
            a.set_xlabel(f"{lbl} (capped at 99th percentile; dashed = median {v.median():,.0f})")
            a.set_ylabel("creators")
        figure("Creator activity: recent posting and how much content each creator has in the data.", fig)


# ---------------------------------------------------------------------------------------------- step 4
def step04_commercial() -> None:
    cr = CR
    rate_cols = sorted(c for c in cr.columns if c.startswith("rate_"))
    if not rate_cols:
        warn("rate_card_items not available - step skipped.")
        return
    rows = []
    ncol = min(4, len(rate_cols))
    nrow = math.ceil(len(rate_cols) / ncol)
    fig, ax = plt.subplots(nrow, ncol, figsize=(4.4 * ncol, 3.9 * nrow), squeeze=False)
    for i, c in enumerate(rate_cols):
        plat = c.split("_")[1]
        fc = f"followers_{plat}" if f"followers_{plat}" in cr else "followers_max"
        d = cr[[fc, c]].dropna()
        d = d[(d[fc] > 0) & (d[c] > 0)]
        a = ax[i // ncol][i % ncol]
        label = c[5:].replace("_", " ").title()
        if len(d) > 5:
            a.scatter(np.log10(d[fc]), np.log10(d[c]), s=5, alpha=0.35, color=PALETTE[i % len(PALETTE)], linewidths=0)
            rho = stats.spearmanr(d[fc], d[c]).correlation
            rows.append({"rate (format)": label, "creators": len(d), "median rate (INR)": d[c].median(),
                         "Spearman ρ vs followers": rho})
            a.set_title(f"{label}   ρ = {rho:.2f}", fontsize=10)
        else:
            a.set_title(label, fontsize=10)
        a.xaxis.set_major_formatter(FuncFormatter(pow10))
        a.yaxis.set_major_formatter(FuncFormatter(pow10))
        a.set_xlabel(f"{plat.title()} followers (log)")
        a.set_ylabel("rate INR (log)")
    for j in range(len(rate_cols), nrow * ncol):
        ax[j // ncol][j % ncol].axis("off")
    figure("Rate card vs audience size for every format (log-log). ρ near 1 means the rate is almost a formula of followers.", fig)
    rt = pd.DataFrame(rows)
    if len(rt):
        table(rt, "Rates per format: coverage, median and rank correlation with followers")
        if (rt["Spearman ρ vs followers"] > 0.9).any():
            decide("some rates are almost a deterministic function of followers (ρ > 0.9)",
                   "prefer rate/budget and rate/minimum-rate ratios over raw rates as features")

    order = [c for c in ("rate_instagram_story", "rate_instagram_post", "rate_instagram_reel", "rate_youtube_video") if c in cr]
    viol = checked = 0
    for _, r in cr[order].iterrows():
        v = [x for x in r.tolist() if pd.notna(x)]
        if len(v) >= 2:
            checked += 1
            viol += int(any(b < a for a, b in zip(v, v[1:])))
    K["rate_order_violations"] = viol
    ratio = pd.Series(dtype=float)
    if "min_rate_inr" in cr and "min_active_rate" in cr:
        ratio = (cr["min_rate_inr"] / cr["min_active_rate"]).replace([np.inf, -np.inf], np.nan).dropna()
    av = D.get("creator_availability")
    avs = av["status"].value_counts(normalize=True) if av is not None and "status" in av else pd.Series(dtype=float)
    kpis([("rate-order violations", f"{viol:,} / {checked:,}", "story < post < reel < YouTube video"),
          ("min rate ÷ lowest rate", f"{ratio.median():.2f}" if len(ratio) else "–", "generator range 0.60–0.95"),
          ("available windows", f"{avs.get('AVAILABLE', np.nan):.0%}" if len(avs) else "–", "share of availability rows")])

    fig, ax = plt.subplots(1, 3, figsize=(17, 4.4))
    if len(ratio):
        shist(ax[0], ratio.clip(0, 2), bins=40, color=C_MAIN)
        ax[0].axvspan(0.6, 0.95, color=C_GOOD, alpha=0.12, label="generator range")
        ax[0].set_title("Minimum acceptable rate ÷ lowest active rate")
        ax[0].set_xlabel("ratio")
        ax[0].set_ylabel("creators")
        ax[0].legend()
    bu = D.get("rate_card_bundles")
    if bu is not None and len(bu) and first(bu, "price_inr", "bundle_price_inr", "price"):
        price = num(bu[first(bu, "price_inr", "bundle_price_inr", "price")])
        shist(ax[1], np.log10(price.dropna().clip(lower=1)), bins=40, color=C_ALT)
        ax[1].xaxis.set_major_formatter(FuncFormatter(pow10))
        ax[1].set_title(f"Bundle price ({len(bu):,} bundles)")
        ax[1].set_xlabel("price INR (log scale)")
        ax[1].set_ylabel("bundles")
    if len(avs):
        ax[2].bar(avs.index.astype(str), avs.values, color=[C_GOOD, C_ALT, C_BAD, C_GREY][:len(avs)])
        for i, v in enumerate(avs.values):
            ax[2].text(i, v, f"{v:.0%}", ha="center", va="bottom")
        ax[2].yaxis.set_major_formatter(PercentFormatter(1.0))
        ax[2].set_title("Availability window status")
        ax[2].set_xlabel("status")
        ax[2].set_ylabel("share of windows")
    figure("Commercial fields: minimum-rate rule, bundle prices and availability (all generated).", fig)

    fig, ax = plt.subplots(1, 3, figsize=(17, 5.5))
    for a, (c, lbl, col) in zip(ax, (("accepted_categories", "accepted categories", C_GOOD),
                                     ("excluded_categories", "excluded categories", C_BAD),
                                     ("preferred_models", "preferred deal models", C_MAIN))):
        s = counts(cr[c], 15).iloc[::-1]
        if len(s):
            a.barh(s.index, s.values, color=col)
            a.set_xlabel("creators")
            a.grid(axis="y", visible=False)
        else:
            a.text(0.5, 0.5, "no data", transform=a.transAxes, ha="center", color="#888")
        a.set_title(f"Creator {lbl}")
    figure("Creator preferences that drive the creator-side score.", fig)
    for c, lbl in (("max_campaigns_month", "max campaigns per month"), ("responds_within_hours", "responds within (hours)")):
        if c in cr:
            vc = cr[c].value_counts().sort_index()
            table(pd.DataFrame({lbl: vc.index, "creators": vc.values}), f"Creator preference: {lbl}")


# ---------------------------------------------------------------------------------------------- step 5
def step05_brands_campaigns() -> None:
    cp = CP
    bcol = first(cp, "brand_profile_id", "brand_id")
    br = cp.drop_duplicates(bcol) if bcol else cp
    per = cp.groupby(bcol).size() if bcol else pd.Series(dtype=float)
    no_req = int((~cp["has_requirements"] & (cp["split"] == "train")).sum())
    kpis([("brands", f"{len(br):,}", "train + validation"), ("campaigns", f"{len(cp):,}", "train + validation"),
          ("campaigns per brand", f"{per.mean():.2f}" if len(per) else "–", f"max {per.max() if len(per) else '–'}"),
          ("train campaigns w/o requirements", no_req, "drafts; excluded from pairs")])
    fig, ax = plt.subplots(1, 3, figsize=(17, 4.6))
    v = br["vertical"].value_counts()
    ax[0].bar(v.index, v.values, color=C_MAIN)
    ax[0].set_title("Brands per vertical")
    ax[0].set_xlabel("vertical")
    ax[0].set_ylabel("brands")
    ax[0].tick_params(axis="x", rotation=40)
    for i, c in enumerate(("status", "objective")):
        if c in cp:
            s = cp[c].fillna("NULL").value_counts()
            ax[i + 1].bar(s.index.astype(str), s.values, color=PALETTE[i + 1])
            ax[i + 1].set_title(f"Campaigns by {c}")
            ax[i + 1].set_xlabel(c)
            ax[i + 1].set_ylabel("campaigns")
            ax[i + 1].tick_params(axis="x", rotation=40)
        else:
            ax[i + 1].axis("off")
    figure("Who is asking: brand verticals, campaign status and campaign objective.", fig)

    fig, ax = plt.subplots(2, 3, figsize=(17, 8.2))
    if "budget_amount" in cp:
        shist(ax[0][0], np.log10(cp["budget_amount"].dropna().clip(lower=1)), color=C_MAIN)
        ax[0][0].xaxis.set_major_formatter(FuncFormatter(pow10))
        ax[0][0].set_title("Campaign budget")
        ax[0][0].set_xlabel("budget INR (log scale)")
        ax[0][0].set_ylabel("campaigns")
    if {"budget_min", "budget_max"} <= set(cp.columns):
        shist(ax[0][1], (cp["budget_max"] / cp["budget_min"]).replace([np.inf], np.nan).clip(upper=3), color=C_ALT)
        ax[0][1].set_title("Budget range width")
        ax[0][1].set_xlabel("budget_max ÷ budget_min")
        ax[0][1].set_ylabel("campaigns")
    if {"req_max_rate_inr", "budget_amount"} <= set(cp.columns):
        shist(ax[0][2], (cp["req_max_rate_inr"] / cp["budget_amount"]).replace([np.inf], np.nan).clip(upper=1.5), color=C_GOOD)
        ax[0][2].set_title("Per-creator cap vs total budget")
        ax[0][2].set_xlabel("max_rate_inr ÷ budget")
        ax[0][2].set_ylabel("campaigns")
    if "req_min_followers" in cp:
        shist(ax[1][0], np.log10(cp["req_min_followers"].dropna().clip(lower=1)), color=C_BAD)
        ax[1][0].xaxis.set_major_formatter(FuncFormatter(pow10))
        ax[1][0].set_title("Minimum followers required")
        ax[1][0].set_xlabel("min followers (log scale)")
        ax[1][0].set_ylabel("campaigns")
    if {"req_target_age_min", "req_target_age_max"} <= set(cp.columns):
        shist(ax[1][1], cp["req_target_age_min"], bins=30, color=PALETTE[4])
        ax[1][1].set_title("Target audience: minimum age")
        ax[1][1].set_xlabel("years")
        ax[1][1].set_ylabel("campaigns")
        shist(ax[1][2], cp["req_target_age_max"] - cp["req_target_age_min"], bins=30, color=PALETTE[5])
        ax[1][2].set_title("Target audience: age range width")
        ax[1][2].set_xlabel("years (max − min)")
        ax[1][2].set_ylabel("campaigns")
    figure("Campaign numbers: budgets, per-creator caps, follower thresholds and target ages.", fig)
    num_cols = [c for c in ("budget_amount", "budget_min", "budget_max", "req_min_followers", "req_max_rate_inr",
                            "req_target_age_min", "req_target_age_max") if c in cp]
    if num_cols:
        desc = cp[num_cols].describe(percentiles=[.1, .5, .9]).T
        desc.index = [c.replace("req_", "") for c in desc.index]
        table(desc.rename(columns={"50%": "median"}).reset_index().rename(columns={"index": "field"}),
              "Campaign numeric fields (train + validation)")

    fig, ax = plt.subplots(2, 2, figsize=(16, 10))
    for a, (c, lbl) in zip(ax.ravel(), (("cats", "creator categories"), ("plats", "platforms"),
                                         ("fmts", "content formats"), ("langs", "languages"))):
        s = counts(cp[c], 15).iloc[::-1]
        if len(s):
            bars = a.barh(s.index, s.values, color=C_MAIN)
            for b, v in zip(bars, s.values):
                a.text(b.get_width() + s.max() * 0.01, b.get_y() + b.get_height() / 2, f"{v:,.0f}", va="center", fontsize=8)
            a.set_xlim(0, s.max() * 1.12)
        a.set_title(f"Requested {lbl}")
        a.set_xlabel("campaigns asking")
        a.grid(axis="y", visible=False)
    figure("What campaigns ask for: categories, platforms, formats and languages (top 15 each).", fig)
    const = [c for c in num_cols if cp[c].nunique(dropna=True) <= 1]
    if const:
        decide(f"constant fields {const}", "drop them from features")
    pr = D.get("brand_products")
    if pr is not None and "price_inr" in pr and bcol and "brand_id" in pr:
        prp = pr[pr["brand_id"].isin(set(cp[bcol]))]
        fig, ax = plt.subplots(figsize=(8, 3.8))
        shist(ax, np.log10(num(prp["price_inr"]).dropna().clip(lower=1)), color=C_ALT)
        ax.xaxis.set_major_formatter(FuncFormatter(pow10))
        ax.set_title(f"Product price ({len(prp):,} products of train + validation brands)")
        ax.set_xlabel("price INR (log scale)")
        ax.set_ylabel("products")
        figure("Product prices that campaigns promote.", fig)
    decide("campaigns without requirements are drafts", "exclude them from training pairs and metrics")


# ---------------------------------------------------------------------------------------------- step 6
def opening(t: str, n: int = 6):
    w = re.findall(r"[a-z0-9']+", str(t).lower())
    return " ".join(w[:n]) if len(w) >= n else None


def step06_text() -> None:
    cp, cr = CP, CR
    fields = []
    for src, df, c in (("campaign", cp, "raw_brief"), ("campaign", cp, "brief"), ("creator", cr, "bio"), ("creator", cr, "headline")):
        if c in df:
            fields.append((f"{src} {c.replace('_', ' ')}", df[c].fillna("").astype(str)))
    ci = D.get("creator_content_items")
    if ci is not None:
        capc = first(ci, "caption", "title")
        if capc:
            smp = ci[capc].dropna().astype(str)
            fields.append((f"post {capc} (sample)", smp.sample(min(20000, len(smp)), random_state=SEED)))
    if not fields:
        warn("No text columns found - step skipped.")
        return
    rows, opens = [], []
    fig, ax = plt.subplots(1, len(fields), figsize=(4.4 * len(fields), 3.9), squeeze=False)
    for i, (nm, s) in enumerate(fields):
        wc = s.str.split().str.len()
        words = s.str.lower().str.findall(r"[a-z]+")
        hing = words.map(lambda w: sum(x in HINGLISH for x in w) / len(w) if len(w) else 0)
        op = s.map(opening).dropna()
        top_op = op.value_counts()
        rows.append({"text field": nm, "texts": len(s), "empty": (wc == 0).mean(), "median words": wc.median(),
                     "p90 words": wc.quantile(.9), "Hinglish share": (hing > .1).mean(),
                     "with mask token": (s.str.count(MASK_RE) > 0).mean(),
                     "top opening share": top_op.iloc[0] / max(1, len(op)) if len(top_op) else 0.0,
                     "distinct openings": op.nunique() / max(1, len(op))})
        for o, n in top_op.head(5).items():
            opens.append({"text field": nm, "most common 6-word opening": o, "texts": n, "share": n / max(1, len(op))})
        shist(ax[0][i], wc.clip(upper=wc.quantile(.99)), bins=40, color=PALETTE[i])
        ax[0][i].set_title(nm.capitalize(), fontsize=10)
        ax[0][i].set_xlabel("words")
        ax[0][i].set_ylabel("texts" if i == 0 else "")
    figure("Text length per field (capped at the 99th percentile).", fig)
    t = pd.DataFrame(rows)
    table(t, "Text quality: length, Hinglish, masking and template repetition per field",
          pct=("empty", "Hinglish share", "with mask token", "top opening share", "distinct openings"))
    if opens:
        table(pd.DataFrame(opens), "Most repeated 6-word openings (a high share means template text)", 25, pct=("share",))
    for _, r in t.iterrows():
        if r["top opening share"] > 0.05:
            decide(f"{r['text field']}: one opening covers {r['top opening share']:.0%} of texts (template)",
                   "strip boilerplate openings before TF-IDF / embeddings")
    if {"raw_brief", "brief"} <= set(cp.columns) and cp[["raw_brief", "brief"]].dropna().shape[0]:
        smp = cp[["raw_brief", "brief"]].dropna()
        smp = smp.sample(min(400, len(smp)), random_state=SEED)
        sim = np.array([difflib.SequenceMatcher(None, a[:1500], b[:1500]).ratio() for a, b in zip(smp["raw_brief"], smp["brief"])])
        fig, ax = plt.subplots(figsize=(8, 3.8))
        shist(ax, sim, bins=30, color=C_MAIN)
        ax.axvline(np.median(sim), color=C_BAD, ls="--", lw=1, label=f"median {np.median(sim):.2f}")
        ax.set_title("How different is the raw brief from the cleaned brief?")
        ax.set_xlabel("text similarity (1 = identical)")
        ax.set_ylabel("campaigns (sample)")
        ax.legend()
        figure("Raw (noised) brief vs cleaned brief: lower similarity means more noise for the parser to handle.", fig)


# ---------------------------------------------------------------------------------------------- step 7
def eligibility() -> None:
    """Approximate R1-R8 for EDA: discoverable, country, platform, followers, category, language, rate, exclusions."""
    cr = CR
    n = len(cr)
    disc = cr.get("is_discoverable", pd.Series(True, index=cr.index)).fillna(True).astype(bool).values
    country = cr["country_code"].isin(["IN", "UNKNOWN", "NONE", "NAN"]).values
    plats = [set(x.lower() for x in p) for p in cr["platforms"]]
    cats = [set(x) for x in cr["categories"]]
    langs = [set(x) for x in cr["languages"]]
    excl = [set(x) for x in cr["excluded_categories"]]
    minrate = cr.get("min_rate_inr", pd.Series(np.nan, index=cr.index)).values.astype(float)
    fol = {p: cr.get(f"followers_{p}", pd.Series(np.nan, index=cr.index)).fillna(0).values
           for p in ("instagram", "youtube", "bluesky")}
    fmax = cr["followers_max"].fillna(0).values
    rows, pairs, reasons = [], [], Counter()
    for _, c in CP.iterrows():
        if not c["has_requirements"]:
            continue
        need_p = set(c["plats"])
        m_plat = np.array([bool(need_p & p) if need_p else bool(p) for p in plats])
        f_need = c.get("req_min_followers")
        if pd.notna(f_need):
            fbest = np.max(np.vstack([fol.get(p, np.zeros(n)) for p in need_p]), axis=0) if need_p else fmax
            m_fol = fbest >= f_need
        else:
            m_fol = np.ones(n, bool)
        cc = set(c["cats"])
        m_cat = np.array([bool(cc & s) for s in cats]) if cc else np.ones(n, bool)
        lc = set(c["langs"])
        m_lang = np.array([bool(lc & s) for s in langs]) if lc else np.ones(n, bool)
        m_lang_pref = np.array([bool(lc & s) or bool({"en", "hi"} & s) for s in langs]) if lc else np.ones(n, bool)
        mr = c.get("req_max_rate_inr")
        m_rate = np.where(np.isnan(minrate), True, minrate <= mr) if pd.notna(mr) else np.ones(n, bool)
        tag = {c["vertical"], str(c.get("industry") or "").lower()} | cc
        m_ex = np.array([not (tag & s) for s in excl])
        rules = {"discoverable": disc, "country": country, "platform": m_plat, "followers": m_fol,
                 "category": m_cat, "language": m_lang, "rate": m_rate, "not excluded": m_ex}
        strict = np.logical_and.reduce(list(rules.values()))
        relaxed = np.logical_and.reduce([v for k_, v in rules.items() if k_ != "language"] + [m_lang_pref])
        for k_, v in rules.items():
            reasons[k_] += int((~v).sum())
        rows.append({"campaign_id": c["id"], "split": c["split"], "vertical": c["vertical"],
                     "regional language": bool(lc - {"en", "hi"}),
                     "pool (strict)": int(strict.sum()), "pool (language preferred)": int(relaxed.sum())})
        idx = np.flatnonzero(relaxed)
        if len(idx):
            pairs.extend((c.name, int(j)) for j in RNG.choice(idx, size=min(60, len(idx)), replace=False))
    EL.update(pools=pd.DataFrame(rows), pairs=pairs, reasons=reasons)


def step07_supply_demand() -> None:
    cr, cp = CR, CP
    sup_pool = cr[cr.get("is_discoverable", pd.Series(True, index=cr.index)).fillna(True).astype(bool)]
    tabs = []
    fig, axs = plt.subplots(2, 2, figsize=(17, 11))
    for a, (dim, dcol, scol, map_fmt) in zip(axs.ravel(), (("category", "cats", "categories", False),
                                                            ("language", "langs", "languages", False),
                                                            ("platform", "plats", "platforms", False),
                                                            ("format", "fmts", "formats", True))):
        dem = counts(cp[dcol])
        if map_fmt:
            sup = Counter()
            for l in sup_pool[scol]:
                s = set(x.upper() for x in l)
                for cf in dem.index:
                    if s & set(CAMPAIGN_TO_CREATOR_FORMAT.get(str(cf).upper(), [str(cf).upper()])):
                        sup[cf] += 1
            sup = pd.Series(sup, dtype=float)
        else:
            sup = counts(sup_pool[scol])
        t = pd.concat([dem, sup], axis=1, keys=["campaigns asking", "creators offering"]).fillna(0)
        t["creators per campaign"] = t["creators offering"] / t["campaigns asking"].replace(0, np.nan)
        t = t.sort_values("campaigns asking", ascending=False)
        tabs.append(t.rename_axis("value").reset_index().assign(dimension=dim))
        top = t.head(15)
        y = np.arange(len(top))
        a.barh(y - 0.2, top["campaigns asking"], 0.4, label="campaigns asking", color=C_ALT)
        a.barh(y + 0.2, top["creators offering"], 0.4, label="creators offering", color=C_MAIN)
        for yi, (dv, sv) in enumerate(zip(top["campaigns asking"], top["creators offering"])):
            r = sv / dv if dv else np.nan
            if pd.notna(r) and r < 0.5:
                a.text(max(dv, sv) * 1.02, yi, f"only {r:.2f} per campaign", va="center", fontsize=8, color=C_BAD)
        a.set_yticks(y)
        a.set_yticklabels(top.index)
        a.invert_yaxis()
        a.set_title(f"Supply vs demand by {dim}")
        a.set_xlabel("count")
        a.grid(axis="y", visible=False)
    h, l = axs[0][0].get_legend_handles_labels()
    fig.legend(h, l, loc="upper center", ncol=2, bbox_to_anchor=(0.5, 1.03), fontsize=10)
    figure("Demand (campaigns asking for a value) against supply (discoverable creators offering it). Red notes mark thin supply.", fig)
    sd = pd.concat(tabs)[["dimension", "value", "campaigns asking", "creators offering", "creators per campaign"]]
    thin = sd[(sd["campaigns asking"] >= 10) & (sd["creators per campaign"] < 0.5)]
    if len(thin):
        table(thin, "Thin supply: values asked by ≥ 10 campaigns with fewer than 0.5 creators per campaign", 20)
        decide(f"thin supply for {', '.join(thin['value'].astype(str).tolist()[:8])}",
               "treat regional languages as preferred (fix M logic); report these slices separately")
    table(sd, "Supply vs demand for every value", 25)

    eligibility()
    pools = EL["pools"]
    if not len(pools):
        warn("No campaigns with requirements - pool analysis skipped.")
        return
    small_s, small_r = int((pools["pool (strict)"] < 10).sum()), int((pools["pool (language preferred)"] < 10).sum())
    K["pool_median"] = float(pools["pool (language preferred)"].median())
    kpis([("median eligible pool", f"{pools['pool (language preferred)'].median():,.0f}", "creators per campaign"),
          ("pool < 10 (strict language)", small_s, "campaigns"), ("pool < 10 (en/hi fallback)", small_r, "campaigns"),
          ("campaigns checked", len(pools), "with requirements")])
    fig, ax = plt.subplots(1, 2, figsize=(16, 4.8))
    hi = max(10.0, float(pools[["pool (strict)", "pool (language preferred)"]].quantile(.98).max()))
    bins = np.linspace(0, hi, 40)
    ax[0].hist(pools["pool (strict)"].clip(upper=hi), bins=bins, alpha=0.6, color=C_BAD, label="strict language", edgecolor="white")
    ax[0].hist(pools["pool (language preferred)"].clip(upper=hi), bins=bins, alpha=0.6, color=C_MAIN,
               label="language preferred (en/hi fallback)", edgecolor="white")
    ax[0].axvline(10, color="#222", ls="--", lw=1)
    ax[0].text(10, ax[0].get_ylim()[1] * 0.92, "  minimum pool = 10", fontsize=8)
    ax[0].set_title("Eligible creators per campaign (approx. rules R1-R8)")
    ax[0].set_xlabel("eligible creators")
    ax[0].set_ylabel("campaigns")
    ax[0].legend()
    r = (pd.Series(EL["reasons"]) / (len(pools) * len(CR))).sort_values()
    bars = ax[1].barh(r.index, r.values, color=C_BAD)
    for b, v in zip(bars, r.values):
        ax[1].text(v + 0.005, b.get_y() + b.get_height() / 2, f"{v:.0%}", va="center", fontsize=8)
    ax[1].xaxis.set_major_formatter(PercentFormatter(1.0))
    ax[1].set_xlim(0, min(1.1, r.max() * 1.18 + 0.02))
    ax[1].set_title("Which rule excludes creators most often")
    ax[1].set_xlabel("share of campaign × creator checks failed")
    ax[1].grid(axis="y", visible=False)
    figure("Eligible pool size with strict vs preferred language, and the rules that remove the most candidates.", fig)
    v = pools.groupby("vertical")[["pool (strict)", "pool (language preferred)"]].median().sort_values("pool (language preferred)")
    table(v.reset_index(), "Median eligible pool by brand vertical")
    if small_r:
        table(pools[pools["pool (language preferred)"] < 10], "Campaigns that keep a pool below 10 even with the language fallback", 25)
    if small_s > small_r:
        decide(f"strict language leaves {small_s} campaigns under 10 creators ({small_r} with fallback)",
               "make regional language a preference with en/hi fallback in eligibility")
    decide(f"{small_r} campaigns keep a pool < 10 with fallback", "exclude them from ranking metrics (minimum pool 10)")


# ---------------------------------------------------------------------------------------------- step 8
def step08_correlations() -> None:
    cr = CR.copy()
    cr["has Instagram"] = cr["platforms"].map(lambda l: "INSTAGRAM" in l)
    cr["has YouTube"] = cr["platforms"].map(lambda l: "YOUTUBE" in l)
    names = {"primary_category": "primary category", "reach_band": "reach band", "gender": "gender",
             "primary_language": "primary language", "country_code": "country", "has Instagram": "has Instagram",
             "has YouTube": "has YouTube", "ig_provenance": "Instagram provenance"}
    cats = [c for c in names if c in cr]
    mat = pd.DataFrame(index=[names[c] for c in cats], columns=[names[c] for c in cats], dtype=float)
    for a in cats:
        for b in cats:
            mat.loc[names[a], names[b]] = 1.0 if a == b else cramers_v(cr[a].astype(str), cr[b].astype(str))
    v = cramers_v(cr["primary_category"], cr["reach_band"])
    K["cramers_v"] = v
    kpis([("Cramér's V category × band", f"{v:.3f}", "target < 0.20"), ("creators", f"{len(cr):,}", "all candidates")])
    heatmap(mat, "Association between creator attributes (Cramér's V)",
            "Cramér's V between categorical attributes: 0 = independent, 1 = one fully predicts the other.",
            vmin=0, vmax=1, cbar_label="Cramér's V")
    if v >= 0.2:
        decide(f"category and reach band are tangled (V = {v:.2f})", "report every metric per reach band")
    top = cr["primary_category"].value_counts().head(20).index
    sub = cr[cr["primary_category"].isin(top)]
    ct = pd.crosstab(sub["primary_category"], sub["reach_band"], normalize="index")
    ct = ct[[b for b in BANDS if b in ct.columns]]
    heatmap(ct, "Reach band mix within each primary category",
            "Each row sums to 100%: a row dominated by one band means that category mostly comes in one size.",
            fmt="{:.0%}", vmin=0, vmax=1, xlabel="reach band", ylabel="primary category", cbar_label="share of the category's creators")

    numc = [c for c in cr.columns if c.startswith(("followers_", "er_", "rate_")) or c in (
        "posts_30d", "min_rate_inr", "max_campaigns_month", "n_categories", "completeness_score")]
    nm = cr[numc].apply(num)
    nm = nm.loc[:, nm.notna().sum() > 20]
    for c in nm.columns:
        if c.startswith(("followers_", "rate_")) or c == "min_rate_inr":
            nm[c] = np.log10(nm[c].clip(lower=1))
    nm.columns = [c.replace("_", " ") for c in nm.columns]
    if nm.shape[1] >= 2:
        corr = nm.corr(method="spearman")
        heatmap(corr, "Rank correlation between creator numeric fields",
                "Spearman correlation (followers and rates on log scale). Cells near ±1 are near-duplicate features.",
                cmap="RdBu_r", vmin=-1, vmax=1, cbar_label="Spearman ρ")
        hi = [(a, b, corr.loc[a, b]) for i, a in enumerate(corr.columns) for b in corr.columns[i + 1:] if abs(corr.loc[a, b]) > 0.9]
        if hi:
            table(pd.DataFrame(hi, columns=["field A", "field B", "Spearman ρ"]), "Near-duplicate numeric fields (|ρ| > 0.9)", 20)
            decide(f"{len(hi)} numeric pairs with |ρ| > 0.9", "keep one field of each pair in feat-v1")
    if {"followers_instagram", "er_instagram"} <= set(cr.columns):
        d = cr[["followers_instagram", "er_instagram"]].dropna()
        if len(d) > 20:
            fig, ax = plt.subplots(figsize=(8, 5))
            hb = ax.hexbin(np.log10(d["followers_instagram"].clip(lower=1)), d["er_instagram"].clip(upper=0.2), gridsize=40,
                           mincnt=1, cmap="Blues")
            fig.colorbar(hb, ax=ax, label="creators")
            ax.xaxis.set_major_formatter(FuncFormatter(pow10))
            ax.yaxis.set_major_formatter(PercentFormatter(1.0))
            ax.set_xlabel("Instagram followers (log scale)")
            ax.set_ylabel("engagement rate (capped at 20%)")
            ax.set_title("Instagram followers vs engagement")
            ax.grid(False)
            figure("Larger Instagram accounts should show lower engagement; a flat cloud would mean unrealistic generated values.", fig)
    if ARGS.features and Path(ARGS.features).exists():
        f = pd.read_parquet(ARGS.features)
        if "split" in f:
            f = f[f["split"] == "train"]
        fc = f.select_dtypes("number").corr(method="spearman")
        heatmap(fc, "feat-v1 feature correlation (train)", "Spearman correlation between the shared model features.",
                cmap="RdBu_r", vmin=-1, vmax=1, cbar_label="Spearman ρ")
        dup = [(a, b, fc.loc[a, b]) for i, a in enumerate(fc.columns) for b in fc.columns[i + 1:] if abs(fc.loc[a, b]) > 0.9]
        if dup:
            table(pd.DataFrame(dup, columns=["feature A", "feature B", "Spearman ρ"]), "feat-v1 near-duplicates (|ρ| > 0.9)")


# ---------------------------------------------------------------------------------------------- step 9
def step09_generated_vs_real() -> None:
    s = SNAP_LATEST
    if not len(s) or "data_provenance" not in s:
        warn("social_accounts.data_provenance not available - step skipped.")
        return
    s = s[s["profile_kind"].astype(str).str.upper() == "CREATOR"].copy()
    s["provenance"] = s["data_provenance"].astype(str).str.upper()
    s = s.merge(CR[["id", "reach_band"]], left_on="profile_id", right_on="id", how="left", suffixes=("", "_cr"))
    tab = s.groupby(["platform", "provenance", "reach_band"]).agg(
        accounts=("er", "size"), median_engagement=("er", "median"), median_followers=("followers", "median")).reset_index()
    ig = s[s["platform"] == "INSTAGRAM"]
    provs = ig["provenance"].value_counts().index.tolist()[:4]
    bands = [b for b in BANDS[:5] if b in set(ig["reach_band"])]
    auc = np.nan
    gen = ig["provenance"].str.contains("SYNTH|GENER", regex=True)
    if gen.sum() > 20 and (~gen).sum() > 20:
        X = np.column_stack([np.log10(ig["followers"].fillna(1).clip(lower=1)), ig["er"].fillna(ig["er"].median())])
        auc = cross_val_score(LogisticRegression(max_iter=500), StandardScaler().fit_transform(X), gen.astype(int),
                              cv=5, scoring="roc_auc").mean()
        K["gen_auc"] = auc
    kpis([("Instagram accounts", f"{len(ig):,}", "creators"),
          ("generated share", f"{gen.mean():.0%}" if len(ig) else "–", "of Instagram accounts"),
          ("generated vs real AUC", f"{auc:.2f}" if pd.notna(auc) else "–", "0.5 = indistinguishable")])
    if provs and bands:
        fig, ax = plt.subplots(1, 2, figsize=(16, 4.8))
        w = 0.8 / len(provs)
        for i, p in enumerate(provs):
            med = [ig[(ig["provenance"] == p) & (ig["reach_band"] == b)]["er"].median() for b in bands]
            bars = ax[0].bar(np.arange(len(bands)) + i * w - 0.4 + w / 2, med, w, label=p.lower().replace("_", " "),
                             color=PALETTE[i])
            for b, v in zip(bars, med):
                if pd.notna(v):
                    ax[0].text(b.get_x() + b.get_width() / 2, v, f"{v:.1%}", ha="center", va="bottom", fontsize=7)
            shist(ax[1], np.log10(ig.loc[ig["provenance"] == p, "followers"].dropna().clip(lower=1)), bins=40, alpha=0.5,
                  density=True, label=p.lower().replace("_", " "), color=PALETTE[i])
        ax[0].set_xticks(np.arange(len(bands)))
        ax[0].set_xticklabels(bands)
        ax[0].yaxis.set_major_formatter(PercentFormatter(1.0))
        ax[0].set_title("Median Instagram engagement by tier and provenance")
        ax[0].set_xlabel("reach band")
        ax[0].set_ylabel("median engagement rate")
        ax[0].set_ylim(0, ax[0].get_ylim()[1] * 1.12)
        ax[0].legend(title="provenance", loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=4)
        ax[1].xaxis.set_major_formatter(FuncFormatter(pow10))
        ax[1].set_title("Instagram followers by provenance")
        ax[1].set_xlabel("followers (log scale)")
        ax[1].set_ylabel("density")
        ax[1].legend(title="provenance", loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=4)
        figure("Generated Instagram accounts compared with public observed / live ones, tier by tier.", fig)
    table(tab, "Accounts, median engagement and median followers by platform, provenance and reach band", 30,
          pct=("median_engagement",))
    if pd.notna(auc):
        text(f"A simple model using only followers and engagement tells generated from real Instagram accounts with "
             f"AUC **{auc:.2f}** (5-fold).")
        if auc > 0.75:
            decide(f"generated Instagram accounts are separable from real ones (AUC {auc:.2f})",
                   "never use provenance as a feature; check model scores are not higher for generated accounts")


# ---------------------------------------------------------------------------------------------- step 10
def step10_reciprocity() -> None:
    if not EL.get("pairs"):
        eligibility()
    pairs = EL.get("pairs") or []
    if not pairs:
        warn("No eligible pairs - step skipped.")
        return
    cr, cp = CR, CP
    av = D.get("creator_availability")
    win = {}
    if av is not None and {"creator_id", "start_date", "end_date", "status"} <= set(av.columns):
        a = av[av["status"].astype(str).str.upper() == "AVAILABLE"].copy()
        a["s"], a["e"] = pd.to_datetime(a["start_date"], errors="coerce"), pd.to_datetime(a["end_date"], errors="coerce")
        win = {k_: (g["s"].values, g["e"].values) for k_, g in a.groupby("creator_id")}
    rows = []
    for ci, j in pairs:
        c, r = cp.loc[ci], cr.iloc[j]
        budget = c.get("req_max_rate_inr") if pd.notna(c.get("req_max_rate_inr")) else c.get("budget_amount")
        rate_ok = bool(pd.isna(r.get("min_rate_inr")) or (pd.notna(budget) and budget >= r["min_rate_inr"]))
        acc = set(r["accepted_categories"])
        accepted = bool(not acc or (acc & ({c["vertical"]} | set(c["cats"]))))
        avail = np.nan
        st, en = pd.to_datetime(c.get("starts_on"), errors="coerce"), pd.to_datetime(c.get("ends_on"), errors="coerce")
        if win and pd.notna(st):
            en = en if pd.notna(en) else st
            w = win.get(r["id"])
            avail = float(w is not None and bool(np.any((w[0] <= np.datetime64(en)) & (w[1] >= np.datetime64(st)))))
        cat_m = len(set(c["cats"]) & set(r["categories"])) / max(1, len(set(c["cats"]))) if c["cats"] else 1.0
        lang_m = 1.0 if not c["langs"] else float(bool(set(c["langs"]) & set(r["languages"])))
        rows.append({"rate_ok": rate_ok, "category_accepted": accepted, "available": avail, "cat_match": cat_m,
                     "lang_match": lang_m, "log_followers": r["log_followers"]})
    p = pd.DataFrame(rows)
    p["f_pct"] = p["log_followers"].rank(pct=True)
    p["brand_side"] = p[["cat_match", "lang_match", "f_pct"]].mean(axis=1)
    cols = ["rate_ok", "category_accepted"] + (["available"] if p["available"].notna().any() else [])
    p["creator_side"] = p[cols].astype(float).mean(axis=1)
    hb, hc = p["brand_side"] >= p["brand_side"].median(), p["creator_side"] >= 0.67
    quad = pd.Series({"both sides happy": (hb & hc).mean(), "brand happy,\ncreator not": (hb & ~hc).mean(),
                      "creator happy,\nbrand not": (~hb & hc).mean(), "neither": (~hb & ~hc).mean()})
    conflict = quad["brand happy,\ncreator not"]
    kpis([("pairs sampled", f"{len(p):,}", "eligible campaign × creator"),
          ("budget covers creator minimum", f"{p['rate_ok'].mean():.0%}", "creator side"),
          ("category accepted by creator", f"{p['category_accepted'].mean():.0%}", "creator side"),
          ("brand happy, creator not", f"{conflict:.0%}", "headroom for reciprocal ranking")])
    fig, ax = plt.subplots(1, 2, figsize=(16, 5.2), gridspec_kw={"width_ratios": [1.2, 1]})
    hbx = ax[0].hexbin(p["brand_side"], p["creator_side"] + RNG.normal(0, 0.02, len(p)), gridsize=28, mincnt=1, cmap="Blues")
    fig.colorbar(hbx, ax=ax[0], label="pairs")
    ax[0].axvline(p["brand_side"].median(), color=C_BAD, ls="--", lw=1)
    ax[0].axhline(0.67, color=C_BAD, ls="--", lw=1)
    ax[0].set_xlabel("quick brand-side score (category, language, size)")
    ax[0].set_ylabel("quick creator-side score (rate, category, availability)")
    ax[0].set_title("Brand side vs creator side on eligible pairs")
    ax[0].grid(False)
    bars = ax[1].bar(quad.index, quad.values, color=[C_GOOD, C_ALT, PALETTE[4], C_GREY])
    for b, v in zip(bars, quad.values):
        ax[1].text(b.get_x() + b.get_width() / 2, v, f"{v:.0%}", ha="center", va="bottom")
    ax[1].yaxis.set_major_formatter(PercentFormatter(1.0))
    ax[1].set_title("Pairs by quadrant")
    ax[1].set_ylabel("share of sampled pairs")
    figure("Reciprocity check: the orange bar counts pairs that suit the brand but not the creator - the cases reciprocal ranking should demote.", fig)
    decide(f"{conflict:.0%} of eligible pairs suit the brand but not the creator",
           "this is the headroom for reciprocal ranking; if < 5%, enrich creator-side features")


# ---------------------------------------------------------------------------------------------- step 11
def step11_weak_labels() -> None:
    if not ARGS.labels or not Path(ARGS.labels).exists():
        text("No `--labels` file yet - run the script again after the weak labels are built.")
        return
    L = pd.read_parquet(ARGS.labels)
    if "split" in L:
        L = L[L["split"] != "test"]
    lab = first(L, "label", "y")
    pos = L[L[lab] == 1].groupby("creator_id").size()
    g = gini(pos.reindex(CR["id"], fill_value=0).values)
    kpis([("label rows", f"{len(L):,}", "train / validation"), ("positive rate", f"{L[lab].mean():.1%}", "target 1 : 5"),
          ("exposure Gini", f"{g:.2f}", "0 = even, 1 = one creator gets all"),
          ("max positives for one creator", int(pos.max()) if len(pos) else 0, "campaigns")])
    v = L.merge(CP[["id", "vertical"]], left_on="campaign_id", right_on="id", how="left").groupby("vertical")[lab].mean()
    fig, ax = plt.subplots(1, 2, figsize=(16, 4.6))
    ax[0].bar(v.index, v.values, color=C_MAIN)
    ax[0].yaxis.set_major_formatter(PercentFormatter(1.0))
    ax[0].set_title("Positive rate by vertical")
    ax[0].set_xlabel("vertical")
    ax[0].set_ylabel("share of label rows that are positive")
    ax[0].tick_params(axis="x", rotation=40)
    shist(ax[1], pos.values, bins=40, color=C_ALT)
    ax[1].set_title("How many campaigns each creator is a positive for")
    ax[1].set_xlabel("campaigns where the creator is the positive")
    ax[1].set_ylabel("creators")
    figure("Weak-label balance by vertical and how concentrated positives are on a few creators.", fig)
    table(pos.sort_values(ascending=False).head(15).rename_axis("creator_id").reset_index(name="positive in campaigns"),
          "Creators most often labelled positive")
    if g > 0.6:
        decide(f"positives concentrate on few creators (Gini {g:.2f})", "cap positives per creator or down-weight popular creators")
    if ARGS.features and Path(ARGS.features).exists():
        F = pd.read_parquet(ARGS.features)
        M = L.merge(F, on=["campaign_id", "creator_id"], how="inner", suffixes=("", "_f"))
        rows = []
        for c in M.select_dtypes("number").columns:
            if c == lab or M[c].nunique() < 2:
                continue
            try:
                a = roc_auc_score(M[lab], M[c].fillna(M[c].median()))
                rows.append({"feature": c, "AUC alone": max(a, 1 - a)})
            except ValueError:
                pass
        if rows:
            t = pd.DataFrame(rows).sort_values("AUC alone", ascending=False)
            table(t, "How well each feature alone separates weak positives from negatives (AUC > 0.95 = the label's own rule)", 15)
            leak = t[t["AUC alone"] > 0.95]
            if len(leak):
                decide(f"{', '.join(leak['feature'])} alone predict the weak label (AUC > 0.95)",
                       "these define the label - hold them out or the model just re-learns the rule")


# ---------------------------------------------------------------------------------------------- step 12
def step12_outliers() -> None:
    cr, cp = CR, CP
    rows = []

    def add(name, n, total, action):
        rows.append({"check": name, "rows": int(n), "out of": int(total), "share": n / max(1, total), "suggested action": action})
    fm = cr["followers_max"]
    add("creators with 0 followers on every platform", (fm.fillna(0) == 0).sum(), len(cr), "drop from candidate pool")
    add("creators with < 1,000 followers", ((fm > 0) & (fm < 1000)).sum(), len(cr), "keep (nano band)")
    add("creators with > 10M followers", (fm > 1e7).sum(), len(cr), "keep; log scale caps the effect")
    for c in [x for x in cr.columns if x.startswith("er_")]:
        add(f"{c[3:].title()} engagement > 20%", (cr[c] > 0.2).sum(), cr[c].notna().sum(), "winsorise at the 99th percentile")
    add("rate order violations", K.get("rate_order_violations", 0), len(cr), "check the generator")
    if "min_rate_inr" in cr and "min_active_rate" in cr:
        add("minimum rate above lowest active rate", (cr["min_rate_inr"] > cr["min_active_rate"]).sum(), len(cr), "check the generator")
    if "is_discoverable" in cr:
        add("dormant creators (not discoverable)", (~cr["is_discoverable"].fillna(True).astype(bool)).sum(), len(cr), "exclude from pools")
    if "budget_amount" in cp:
        add("campaign budget above 99th percentile", (cp["budget_amount"] > cp["budget_amount"].quantile(.99)).sum(), len(cp), "log scale; cap")
    if {"budget_min", "budget_max"} <= set(cp.columns):
        add("budget_min > budget_max", (cp["budget_min"] > cp["budget_max"]).sum(), len(cp), "fix or drop")
    if {"starts_on", "ends_on"} <= set(cp.columns):
        s, e = pd.to_datetime(cp["starts_on"], errors="coerce"), pd.to_datetime(cp["ends_on"], errors="coerce")
        add("campaign ends before it starts", (e < s).sum(), len(cp), "fix or drop")
    add("campaigns without requirements", (~cp["has_requirements"]).sum(), len(cp), "exclude from pairs")
    t = pd.DataFrame(rows)
    kpis([("checks run", len(t), "creators and campaigns"), ("checks with hits", int((t["rows"] > 0).sum()), "see the table")])
    table(t, "Outlier and consistency checks", 25)
    vals = {}
    if fm.notna().any():
        vals["followers (max)"] = np.log10(fm.dropna().clip(lower=1))
    if "budget_amount" in cp and cp["budget_amount"].notna().any():
        vals["campaign budget (INR)"] = np.log10(cp["budget_amount"].dropna().clip(lower=1))
    if "min_active_rate" in cr and cr["min_active_rate"].notna().any():
        vals["lowest active rate (INR)"] = np.log10(cr["min_active_rate"].dropna().clip(lower=1))
    if vals:
        fig, ax = plt.subplots(figsize=(10, 1.4 + 0.9 * len(vals)))
        bp = ax.boxplot(list(vals.values()), positions=range(1, len(vals) + 1), widths=0.55, patch_artist=True,
                        flierprops={"marker": "o", "markersize": 2.5, "alpha": 0.4}, **_horizontal())
        for patch, c in zip(bp["boxes"], PALETTE):
            patch.set_facecolor(c)
            patch.set_alpha(0.7)
        ax.set_yticks(range(1, len(vals) + 1))
        ax.set_yticklabels(list(vals.keys()))
        ax.xaxis.set_major_formatter(FuncFormatter(pow10))
        ax.set_xlabel("value (log scale)")
        ax.set_title("Spread and outliers of the main magnitudes")
        figure("Box = middle 50%, whiskers = 1.5 × IQR, dots = outliers.", fig)


def _horizontal() -> dict:
    """Matplotlib >= 3.10 uses orientation=, older versions vert=."""
    import inspect
    return {"orientation": "horizontal"} if "orientation" in inspect.signature(plt.Axes.boxplot).parameters else {"vert": False}


# ---------------------------------------------------------------------------------------------- step 13
def step13_time() -> None:
    sm = D.get("social_metric_snapshots")
    growth = None
    if sm is not None and "captured_at" in sm:
        s = sm.copy()
        s["t"] = pd.to_datetime(s["captured_at"], errors="coerce", utc=True)
        s["followers"] = num(s.get("followers"))
        per = s.groupby("social_account_id").size()
        g = s.sort_values("t").groupby("social_account_id")["followers"].agg(["first", "last"])
        g = g[(g["first"] > 0) & (g["last"] > 0)]
        growth = np.log10(g["last"] / g["first"])
        kpis([("snapshots per account", f"{per.median():.0f}", f"max {per.max()}"),
              ("snapshots after T0", int((s["t"] > T0).sum()), "should be 0"),
              ("accounts with follower change", f"{np.mean(growth != 0):.0%}", "earliest → latest")])
        if np.mean(growth != 0) > 0.5:
            decide("snapshot history shows follower growth", "optional feature: growth over the 90 days before T0")
    av = D.get("creator_availability")
    fig, ax = plt.subplots(1, 3, figsize=(18, 4.6))
    if growth is not None and len(growth):
        shist(ax[0], (10 ** growth - 1).clip(-0.3, 0.3), bins=50, color=C_MAIN)
        ax[0].xaxis.set_major_formatter(PercentFormatter(1.0))
        ax[0].set_title("Follower change, earliest → latest snapshot")
        ax[0].set_xlabel("change (capped at ±30%)")
        ax[0].set_ylabel("accounts")
    else:
        ax[0].axis("off")
    if av is not None and {"start_date", "status"} <= set(av.columns):
        a = av.copy()
        a["month"] = pd.to_datetime(a["start_date"], errors="coerce").dt.to_period("M").astype(str)
        m = pd.crosstab(a["month"], a["status"])
        m.plot.bar(stacked=True, ax=ax[1], color=[C_GOOD, C_ALT, C_BAD, C_GREY][:m.shape[1]], width=0.85)
        ax[1].set_title("Availability windows by start month")
        ax[1].set_xlabel("month")
        ax[1].set_ylabel("windows")
        ax[1].legend(title="status")
        ax[1].tick_params(axis="x", rotation=60, labelsize=7)
    else:
        ax[1].axis("off")
    if "starts_on" in CP:
        st = pd.to_datetime(CP["starts_on"], errors="coerce").dt.to_period("M").astype(str)
        sc = pd.crosstab(st, CP["split"])
        sc.plot.bar(ax=ax[2], color=[C_MAIN, C_ALT], width=0.85)
        ax[2].set_title("Campaign start month")
        ax[2].set_xlabel("month")
        ax[2].set_ylabel("campaigns")
        ax[2].legend(title="split")
        ax[2].tick_params(axis="x", rotation=60, labelsize=7)
    else:
        ax[2].axis("off")
    figure("Time patterns - for understanding only. Schedule dates are plans and may lie after T0; no 'days since' features.", fig)
    decide("schedule dates (starts_on, ends_on, start_date, end_date) are plans, partly after T0",
           "no 'days since' features from them; use them only for overlap checks")


# ---------------------------------------------------------------------------------------------- step 14
def step14_label_agreement() -> None:
    if not ARGS.ratings or not Path(ARGS.ratings).exists():
        text("No `--ratings` file. Export the Data Studio ratings to a JSON list to compute rater agreement.")
        return
    raw = json.loads(Path(ARGS.ratings).read_text(encoding="utf-8"))
    docs = raw if isinstance(raw, list) else list(raw.values())
    R = pd.DataFrame([d.get("data", d) for d in docs])
    R["rater"] = R.get("rater_name", R.get("rater_id")).astype(str).str.strip().str.lower()
    R["ai_assisted"] = R.get("note", pd.Series("", index=R.index)).fillna("").astype(str).str.startswith("AI-assisted")
    human = R[~R["ai_assisted"]]
    rows = []
    for pid, g in human.groupby("pair_id"):
        if g["rater"].nunique() >= 2:
            a, b = g.drop_duplicates("rater").iloc[:2].to_dict("records")
            rows.append({"pair": pid, "raters": f"{a['rater']} / {b['rater']}", "brand 1": a["brand_side"], "brand 2": b["brand_side"],
                         "creator 1": a["creator_side"], "creator 2": b["creator_side"],
                         "mutual 1": bool(a.get("mutually_relevant")), "mutual 2": bool(b.get("mutually_relevant"))})
    P = pd.DataFrame(rows)
    kb = kc = np.nan
    if len(P) >= 10:
        kb = cohen_kappa_score(P["brand 1"], P["brand 2"], weights="quadratic")
        kc = cohen_kappa_score(P["creator 1"], P["creator 2"], weights="quadratic")
    kpis([("ratings", f"{len(R):,}", f"{R['pair_id'].nunique():,} pairs"),
          ("AI-assisted", f"{R['ai_assisted'].mean():.0%}", "excluded from agreement"),
          ("human double-rated pairs", len(P), "target 450"),
          ("weighted κ brand / creator", f"{kb:.2f} / {kc:.2f}" if pd.notna(kb) else "–", "≥ 0.4 acceptable")])
    fig, ax = plt.subplots(1, 2, figsize=(16, 4.6))
    for i, c in enumerate(("brand_side", "creator_side")):
        ct = pd.crosstab(R["rater"], R[c], normalize="index")
        ct.plot.barh(stacked=True, ax=ax[i], color=["#E8EEF5", "#A9C0DA", "#5B87B8", "#1F4E89"][:ct.shape[1]], width=0.75)
        ax[i].xaxis.set_major_formatter(PercentFormatter(1.0))
        ax[i].set_title(f"{c.replace('_', ' ').capitalize()} score per rater")
        ax[i].set_xlabel("share of the rater's ratings")
        ax[i].set_ylabel("rater")
        ax[i].legend(title="score 0-3", loc="center left", bbox_to_anchor=(1, 0.5))
    figure("How each rater uses the 0-3 rubric. Very different bars mean raters read the rubric differently.", fig)
    if len(P):
        table(P, "Pairs rated by two humans (AI-assisted ratings excluded)", 15)
    if pd.notna(kb) and min(kb, kc) < 0.4:
        decide(f"rater agreement is low (κ {min(kb, kc):.2f})", "calibrate the rubric before rating more pairs")
    if len(P) < 10:
        decide("too few independent double ratings", "each rater labels from their own account, with no AI help")


# ---------------------------------------------------------------------------------------------- step 15 clusters
def creator_text() -> pd.Series:
    cr = CR
    head = cr.get("headline", pd.Series("", index=cr.index)).fillna("").astype(str)
    bio = cr.get("bio", pd.Series("", index=cr.index)).fillna("").astype(str)
    ci = D.get("creator_content_items")
    posts = pd.Series("", index=cr.index)
    if ci is not None and "creator_id" in ci:
        capc = first(ci, "caption", "title")
        if capc:
            g = ci[["creator_id", capc]].dropna().groupby("creator_id")[capc].apply(lambda s: " ".join(s.astype(str).head(25))[:4000])
            posts = pd.Series(cr["id"].map(g).fillna("").values, index=cr.index)
    return (head + " " + bio + " " + posts).str.replace(MASK_RE, " ", regex=True)


def _ordered(index) -> list:
    return sorted(index, key=lambda s: int(str(s)[1:]))


def step15_clusters() -> None:
    cr = CR.copy()
    text("Four cluster views: **C1** which categories co-occur on the same creators, **C2** creators grouped on size, "
         "engagement, categories and languages, **C3** creators grouped by what their text is about, and **C4** campaigns "
         "grouped by their requirements. Each is compared with declared categories or brand verticals.")
    # C1 - category co-occurrence
    top = counts(cr["categories"], 30).index.tolist()
    Mh = pd.DataFrame([[c in set(l) for c in top] for l in cr["categories"]], columns=top).astype(int)
    if Mh.shape[1] >= 3:
        inter = Mh.T @ Mh
        size = np.diag(inter)
        union = size[:, None] + size[None, :] - inter.values
        dist = 1 - inter.values / np.maximum(union, 1)
        np.fill_diagonal(dist, 0)
        Z = linkage(squareform(dist, checks=False), method="average")
        kc = min(8, len(top) - 1)
        grp = fcluster(Z, t=kc, criterion="maxclust")
        fig, ax = plt.subplots(figsize=(15, 5.4))
        cut = Z[-(kc - 1), 2] if kc > 1 else None
        dn = dendrogram(Z, labels=top, leaf_rotation=55, ax=ax, color_threshold=cut, above_threshold_color=C_GREY)
        if cut is not None:
            ax.axhline(cut, color=C_BAD, ls="--", lw=1)
            ax.text(ax.get_xlim()[1], cut, f"cut → {kc} groups ", color=C_BAD, va="bottom", ha="right", fontsize=8)
        ax.set_ylabel("distance (1 − Jaccard overlap of creators)")
        ax.set_title("C1 · Category clusters: categories that appear on the same creators")
        ax.grid(axis="x", visible=False)
        figure("Hierarchical clustering of the 30 most common categories. Categories joined low on the tree share many creators.", fig)
        orderc = dn["ivl"]
        lift = pd.DataFrame((inter.values * len(Mh)) / np.outer(size, size).clip(min=1), index=top, columns=top)
        heatmap(lift.loc[orderc, orderc].clip(upper=10), "C1 · Category co-occurrence lift (ordered by cluster)",
                "Lift = how much more often two categories appear together than by chance (1 = chance, capped at 10).",
                fmt="{:.1f}", cmap="YlOrRd", cbar_label="lift", hide_below=1.5)
        cg = pd.DataFrame({"category": top, "group": grp, "creators": size}).sort_values(["group", "creators"], ascending=[True, False])
        summary = cg.groupby("group").agg(categories=("category", lambda s: ", ".join(s)), creators=("creators", "sum")).reset_index()
        table(summary, "C1 · Category groups (cut of the tree)", 12)
        decide("categories form co-occurring groups", "use the category group as a coarse feature and as a matching fallback")

    # C2 - creator clusters on structured attributes
    langs = counts(cr["languages"], 10).index.tolist()
    L = pd.DataFrame([[x in set(l) for x in langs] for l in cr["languages"]], columns=langs).astype(float)
    cat_svd = TruncatedSVD(n_components=min(8, max(2, Mh.shape[1] - 1)), random_state=SEED).fit_transform(Mh.values.astype(float)) \
        if Mh.shape[1] >= 3 else np.zeros((len(cr), 2))
    numf = pd.DataFrame({"log_followers": cr["log_followers"].fillna(cr["log_followers"].median()),
                         "n_platforms": cr["platforms"].map(len)})
    for c in [x for x in cr.columns if x.startswith("er_")]:
        numf[c] = cr[c].rank(pct=True).fillna(0.5)
    X = np.nan_to_num(np.hstack([StandardScaler().fit_transform(numf.fillna(0)), cat_svd * 2, L.values]))
    k, kt = pick_k(X, list(range(4, 13)))
    silhouette_plot(kt, k, "C2 · Choosing the number of creator clusters",
                    "Silhouette score for k = 4…12 on structured creator features; the best k is used below.")
    lab = KMeans(n_clusters=k, n_init=20, random_state=SEED).fit_predict(X)
    cr["cluster"] = [f"C{x}" for x in lab]
    xy = PCA(n_components=2, random_state=SEED).fit_transform(X)
    fig, ax = plt.subplots(1, 2, figsize=(17, 6.5))
    scatter_groups(ax[0], xy, cr["cluster"], f"C2 · Creator clusters (k = {k})", order=_ordered(cr["cluster"].unique()), max_groups=16)
    scatter_groups(ax[1], xy, cr["primary_category"], "Same map coloured by primary category (top 10)")
    figure("2-D projection (PCA) of creators. Left: clusters found from size, engagement, categories and languages. "
           "Right: the same points coloured by declared primary category.", fig)
    topc = cr["primary_category"].value_counts().head(15).index
    ct = pd.crosstab(cr["cluster"], cr["primary_category"].where(cr["primary_category"].isin(topc), "other"), normalize="index")
    ct = ct.loc[_ordered(ct.index)]
    heatmap(ct, "C2 · Category mix inside each creator cluster",
            "Each row sums to 100%. A bright single cell means the cluster is essentially one category.",
            fmt="{:.0%}", vmin=0, vmax=1, cmap="Blues", xlabel="primary category", ylabel="cluster", cbar_label="share of cluster", hide_below=0.005)
    prof = cr.groupby("cluster").agg(
        creators=("id", "size"), median_followers=("followers_max", "median"),
        top_categories=("categories", lambda s: ", ".join(counts(s, 3).index)),
        top_languages=("languages", lambda s: ", ".join(counts(s, 3).index)),
        reach_bands=("reach_band", lambda s: ", ".join(f"{k_} {v:.0%}" for k_, v in s.value_counts(normalize=True).head(3).items())))
    table(prof.loc[_ordered(prof.index)].reset_index(), "C2 · Creator cluster profiles", 16)
    nmi = normalized_mutual_info_score(cr["primary_category"], lab)
    text(f"Creator clusters: best k = **{k}** (silhouette {kt['silhouette'].max():.2f}); agreement with primary category "
         f"NMI = **{nmi:.2f}** (0 = unrelated, 1 = identical).")

    # C3 - text topic clusters
    doc = creator_text()
    ok = doc.str.split().str.len() >= 5
    if ok.sum() >= 50:
        tf = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), min_df=3, max_df=0.5, max_features=20000,
                             token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z]+\b")
        T = tf.fit_transform(doc[ok])
        Z3 = normalize(TruncatedSVD(n_components=min(100, T.shape[1] - 1), random_state=SEED).fit_transform(T))
        k3, kt3 = pick_k(Z3, list(range(6, 17, 2)))
        silhouette_plot(kt3, k3, "C3 · Choosing the number of text topics",
                        "Silhouette score for k = 6…16 on TF-IDF topics of headline, bio and post text.")
        lab3 = KMeans(n_clusters=k3, n_init=20, random_state=SEED).fit_predict(Z3)
        terms = np.array(tf.get_feature_names_out())
        sub = cr[ok.values].copy()
        sub["topic"] = [f"T{x}" for x in lab3]
        rows = []
        for c in range(k3):
            centroid = np.asarray(T[lab3 == c].mean(axis=0)).ravel()
            rows.append({"topic": f"T{c}", "creators": int((lab3 == c).sum()),
                         "top words": ", ".join(terms[np.argsort(-centroid)[:10]]),
                         "main categories": ", ".join(counts(sub.loc[sub["topic"] == f"T{c}", "categories"], 3).index)})
        xy3 = TSNE(n_components=2, random_state=SEED, init="pca", perplexity=min(30, max(5, len(Z3) // 50))).fit_transform(Z3)
        fig, ax = plt.subplots(1, 2, figsize=(17, 6.5))
        scatter_groups(ax[0], xy3, sub["topic"], f"C3 · Text topic clusters (k = {k3})", order=_ordered(sub["topic"].unique()),
                       max_groups=16)
        scatter_groups(ax[1], xy3, sub["primary_category"], "Same map coloured by primary category (top 10)")
        figure("t-SNE map of creators by what their text is about (TF-IDF → SVD → k-means). Compare topic groups (left) "
               "with declared categories (right).", fig)
        ct3 = pd.crosstab(sub["topic"], sub["primary_category"].where(sub["primary_category"].isin(
            sub["primary_category"].value_counts().head(15).index), "other"), normalize="index")
        ct3 = ct3.loc[_ordered(ct3.index)]
        heatmap(ct3, "C3 · Category mix inside each text topic",
                "Each row sums to 100%. Topics dominated by one category confirm the declared categories.",
                fmt="{:.0%}", vmin=0, vmax=1, cmap="Greens", xlabel="primary category", ylabel="text topic",
                cbar_label="share of topic", hide_below=0.005)
        table(pd.DataFrame(rows), "C3 · Text topics: size, most characteristic words and main categories", 16)
        nmi3 = normalized_mutual_info_score(sub["primary_category"], lab3)
        K["text_nmi"] = nmi3
        text(f"Text topics: k = **{k3}**; NMI with primary category **{nmi3:.2f}**; mean topic purity "
             f"**{ct3.max(axis=1).mean():.0%}**.")
        if nmi3 < 0.3:
            decide(f"text topics only loosely follow declared categories (NMI {nmi3:.2f})",
                   "add a text / embedding similarity feature, not categories alone")
        else:
            decide(f"text topics follow declared categories (NMI {nmi3:.2f})", "categories are a trustworthy matching feature")
        if ARGS.embed:
            try:
                from sentence_transformers import SentenceTransformer
                mdl = SentenceTransformer("BAAI/bge-small-en-v1.5")
                E = mdl.encode(doc[ok].str[:2000].tolist(), batch_size=64, normalize_embeddings=True, show_progress_bar=True)
                labe = KMeans(n_clusters=k3, n_init=20, random_state=SEED).fit_predict(E)
                text(f"bge-small embedding clusters (k = {k3}): NMI with category "
                     f"**{normalized_mutual_info_score(sub['primary_category'], labe):.2f}**; agreement with TF-IDF topics "
                     f"ARI **{adjusted_rand_score(lab3, labe):.2f}**.")
            except Exception as e:  # optional
                warn(f"--embed skipped: {e}")
    else:
        warn("Too little creator text for topic clustering (need ≥ 50 creators with ≥ 5 words).")

    # C4 - campaign clusters
    cp = CP[CP["has_requirements"]].reset_index(drop=True)
    if len(cp) >= 30:
        def mh(col, top_n):
            vals = counts(cp[col], top_n).index.tolist()
            return np.array([[v in set(as_list(l)) for v in vals] for l in cp[col]], dtype=float).reshape(len(cp), -1)
        ones = pd.Series(1.0, index=cp.index)
        nm = pd.DataFrame({"log_budget": np.log10(cp.get("budget_amount", ones).fillna(1).clip(lower=1)),
                           "log_min_followers": np.log10(cp.get("req_min_followers", ones).fillna(1).clip(lower=1)),
                           "age_mid": ((cp.get("req_target_age_min", ones * 25) + cp.get("req_target_age_max", ones * 35)) / 2).fillna(30)})
        Xc = np.nan_to_num(np.hstack([StandardScaler().fit_transform(nm), mh("cats", 20), mh("plats", 4), mh("fmts", 8)]))
        k4, kt4 = pick_k(Xc, list(range(3, 11)))
        lab4 = KMeans(n_clusters=k4, n_init=20, random_state=SEED).fit_predict(Xc)
        cp["cluster"] = [f"K{x}" for x in lab4]
        xy4 = PCA(n_components=2, random_state=SEED).fit_transform(Xc)
        fig, ax = plt.subplots(1, 2, figsize=(17, 6.2))
        scatter_groups(ax[0], xy4, cp["cluster"], f"C4 · Campaign clusters (k = {k4})", order=_ordered(cp["cluster"].unique()), s=18)
        scatter_groups(ax[1], xy4, cp["vertical"], "Same map coloured by brand vertical", s=18)
        figure("2-D projection (PCA) of train + validation campaigns by their requirements (categories, platforms, formats, "
               "budget, follower threshold, target age).", fig)
        ct4 = pd.crosstab(cp["cluster"], cp["vertical"], normalize="index")
        ct4 = ct4.loc[_ordered(ct4.index)]
        heatmap(ct4, "C4 · Brand vertical mix inside each campaign cluster",
                "Each row sums to 100%. Clusters spanning many verticals mean requirements, not vertical, define the campaign.",
                fmt="{:.0%}", vmin=0, vmax=1, cmap="Purples", xlabel="vertical", ylabel="campaign cluster", cbar_label="share", hide_below=0.005)
        agg = {"campaigns": ("id", "size"), "top_categories": ("cats", lambda s: ", ".join(counts(s, 3).index)),
               "platforms": ("plats", lambda s: ", ".join(counts(s, 2).index)),
               "verticals": ("vertical", lambda s: ", ".join(s.value_counts().head(3).index))}
        if "budget_amount" in cp:
            agg["median_budget"] = ("budget_amount", "median")
        prof4 = cp.groupby("cluster").agg(**agg)
        table(prof4.loc[_ordered(prof4.index)].reset_index(), "C4 · Campaign cluster profiles", 12)
        text(f"Campaign clusters: k = **{k4}**; NMI with brand vertical **{normalized_mutual_info_score(cp['vertical'], lab4):.2f}**.")


# ---------------------------------------------------------------------------------------------- Word report
from docx import Document  # noqa: E402
from docx.enum.section import WD_ORIENT  # noqa: E402
from docx.enum.table import WD_TABLE_ALIGNMENT  # noqa: E402
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK  # noqa: E402
from docx.oxml import OxmlElement  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402
from docx.shared import Cm, Inches, Pt, RGBColor  # noqa: E402

INK, MUTED, ACCENT, WARN = RGBColor(0x1F, 0x29, 0x33), RGBColor(0x61, 0x6E, 0x7C), RGBColor(0x1F, 0x3B, 0x5C), RGBColor(0xC8, 0x55, 0x3D)
HEADER_FILL, KPI_FILL, ZEBRA_FILL, BORDER = "DCE6F1", "F3F6FA", "F7F9FB", "C9D1DA"
FONT = "Calibri"


def _shade(cell, fill: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tcPr.append(shd)


def _borders(table, color: str = BORDER, size: int = 4) -> None:
    tblPr = table._tbl.tblPr
    b = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{edge}")
        e.set(qn("w:val"), "single")
        e.set(qn("w:sz"), str(size))
        e.set(qn("w:space"), "0")
        e.set(qn("w:color"), color)
        b.append(e)
    tblPr.append(b)


def _cell_margins(table, top=40, bottom=40, left=80, right=80) -> None:
    tblPr = table._tbl.tblPr
    m = OxmlElement("w:tblCellMar")
    for k_, v in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        e = OxmlElement(f"w:{k_}")
        e.set(qn("w:w"), str(v))
        e.set(qn("w:type"), "dxa")
        m.append(e)
    tblPr.append(m)


def _repeat_header(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    h = OxmlElement("w:tblHeader")
    h.set(qn("w:val"), "true")
    trPr.append(h)


def _field(paragraph, instr: str, placeholder: str = "") -> None:
    r = paragraph.add_run()
    b = OxmlElement("w:fldChar")
    b.set(qn("w:fldCharType"), "begin")
    r._r.append(b)
    r = paragraph.add_run()
    t = OxmlElement("w:instrText")
    t.set(qn("xml:space"), "preserve")
    t.text = instr
    r._r.append(t)
    r = paragraph.add_run()
    s_ = OxmlElement("w:fldChar")
    s_.set(qn("w:fldCharType"), "separate")
    r._r.append(s_)
    if placeholder:
        ph = paragraph.add_run(placeholder)
        ph.italic = True
        ph.font.color.rgb = MUTED
    r = paragraph.add_run()
    e = OxmlElement("w:fldChar")
    e.set(qn("w:fldCharType"), "end")
    r._r.append(e)


def _rich(paragraph, s: str, size: float | None = None, color=None) -> None:
    """Add text with **bold** and `code` spans as separate runs."""
    for part in re.split(r"(\*\*.+?\*\*|`.+?`)", str(s).replace("\n", " ")):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            run = paragraph.add_run(part[2:-2])
            run.bold = True
        elif part.startswith("`") and part.endswith("`"):
            run = paragraph.add_run(part[1:-1])
            run.font.name = "Consolas"
        else:
            run = paragraph.add_run(part)
        if size:
            run.font.size = Pt(size)
        if color is not None:
            run.font.color.rgb = color


def _para(doc, s: str = "", size: float = 10.5, color=None, italic: bool = False, bold: bool = False,
          align=None, space_after: float = 4, space_before: float = 0):
    p = doc.add_paragraph()
    if s:
        _rich(p, s, size, color)
        for r in p.runs:
            r.italic = r.italic or italic
            r.bold = r.bold or bold
    pf = p.paragraph_format
    pf.space_after = Pt(space_after)
    pf.space_before = Pt(space_before)
    if align is not None:
        p.alignment = align
    return p


def _kpi_table(doc, items, cols: int = 4) -> None:
    items = list(items)
    rows = math.ceil(len(items) / cols)
    t = doc.add_table(rows=rows, cols=cols)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    _borders(t, "FFFFFF", 12)
    _cell_margins(t, 80, 80, 120, 120)
    for i in range(rows * cols):
        cell = t.cell(i // cols, i % cols)
        if i >= len(items):
            continue
        label, value, hint = items[i]
        _shade(cell, KPI_FILL)
        p = cell.paragraphs[0]
        r = p.add_run(str(label))
        r.font.size, r.bold, r.font.color.rgb = Pt(8.5), True, MUTED
        p.paragraph_format.space_after = Pt(0)
        p2 = cell.add_paragraph()
        r = p2.add_run(str(value))
        r.font.size, r.bold, r.font.color.rgb = Pt(17), True, ACCENT
        p2.paragraph_format.space_after = Pt(0)
        if hint:
            p3 = cell.add_paragraph()
            r = p3.add_run(str(hint))
            r.font.size, r.font.color.rgb = Pt(8), MUTED
            p3.paragraph_format.space_after = Pt(0)
    _para(doc, "", space_after=2)


def _caption(doc, prefix: str, n: int, text_: str) -> None:
    p = doc.add_paragraph(style="Caption")
    r = p.add_run(f"{prefix} {n}. ")
    r.bold = True
    r.font.color.rgb = INK
    _rich(p, text_, color=MUTED)
    for i, r in enumerate(p.runs):
        r.italic = False
        r.font.size = Pt(9)
        if i > 0:
            r.bold = bool(r.bold) and r.text in text_ and f"**{r.text}**" in text_
            r.font.color.rgb = MUTED
    p.paragraph_format.space_after = Pt(10)


def _data_table(doc, n: int, caption: str, d: pd.DataFrame, max_rows: int, pct: set, usable_cm: float) -> None:
    shown = d.head(max(max_rows, min(len(d), 60)))
    cap = caption + (f" (first {len(shown):,} of {len(d):,} rows)" if len(d) > len(shown) else f" ({len(d):,} rows)")
    p = doc.add_paragraph()
    r = p.add_run(f"Table {n}. ")
    r.bold = True
    r.font.size = Pt(9.5)
    _rich(p, cap, 9.5, MUTED)
    p.paragraph_format.space_before = Pt(8)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    cols = list(shown.columns)
    numeric = {c for c in cols if pd.api.types.is_numeric_dtype(shown[c]) and not pd.api.types.is_bool_dtype(shown[c])}
    intcols = {c for c in cols if pd.api.types.is_float_dtype(shown[c]) and shown[c].dropna().size
               and np.all(np.mod(shown[c].dropna().values, 1) == 0)}
    t = doc.add_table(rows=1, cols=len(cols))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    _borders(t)
    _cell_margins(t)
    fsize = Pt(8.5 if len(cols) <= 6 else 7.5)
    hdr = t.rows[0]
    _repeat_header(hdr)
    for j, c in enumerate(cols):
        cell = hdr.cells[j]
        _shade(cell, HEADER_FILL)
        cp_ = cell.paragraphs[0]
        rr = cp_.add_run(str(c).replace("_", " "))
        rr.bold, rr.font.size, rr.font.color.rgb = True, fsize, INK
        cp_.paragraph_format.space_after = Pt(0)
        cp_.paragraph_format.space_before = Pt(0)
        cp_.alignment = WD_ALIGN_PARAGRAPH.RIGHT if c in numeric else WD_ALIGN_PARAGRAPH.LEFT
    for i, (_, row) in enumerate(shown.iterrows()):
        cells = t.add_row().cells
        for j, c in enumerate(cols):
            txt, isnum = fmt_cell(row[c], str(c), pct, c in intcols)
            cp_ = cells[j].paragraphs[0]
            rr = cp_.add_run(txt)
            rr.font.size = fsize
            cp_.alignment = WD_ALIGN_PARAGRAPH.RIGHT if isnum and c in numeric else WD_ALIGN_PARAGRAPH.LEFT
            cp_.paragraph_format.space_after = Pt(0)
            if i % 2 == 1:
                _shade(cells[j], ZEBRA_FILL)
    _para(doc, "", space_after=4)


def _setup(doc) -> float:
    sec = doc.sections[0]
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = Cm(29.7), Cm(21.0)
    for side in ("left_margin", "right_margin"):
        setattr(sec, side, Cm(1.8))
    sec.top_margin, sec.bottom_margin = Cm(1.6), Cm(1.6)
    st = doc.styles["Normal"]
    st.font.name = FONT
    st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    st.font.size = Pt(10.5)
    st.font.color.rgb = INK
    for name, size in (("Title", 26), ("Heading 1", 18), ("Heading 2", 13)):
        s_ = doc.styles[name]
        s_.font.name = FONT
        s_.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
        s_.font.size = Pt(size)
        s_.font.color.rgb = ACCENT
        s_.font.bold = True
    fp = sec.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = fp.add_run("BrandBridge · Freeze v1 EDA · page ")
    r.font.size, r.font.color.rgb = Pt(8), MUTED
    _field(fp, "PAGE")
    for r in fp.runs:
        r.font.size = Pt(8)
    return (29.7 - 3.6)


def write_docx(data: Path, path: Path) -> None:
    doc = Document()
    usable = _setup(doc)
    # cover
    _para(doc, "", space_after=60)
    t = doc.add_paragraph(style="Title")
    t.add_run("BrandBridge · Freeze v1")
    _para(doc, "Exploratory Data Analysis", 20, ACCENT, bold=True, space_after=18)
    _para(doc, f"Generated {time.strftime('%d %B %Y, %H:%M')} from brandbridge-freeze:v1 · T0 2026-11-06 21:21:12 UTC", 11, MUTED)
    _para(doc, f"Data folder: {data}", 11, MUTED)
    _para(doc, f"splits_v1.json hash: {'verified (6a159db8…)' if K.get('splits_sha_ok') else 'NOT verified'}", 11, MUTED)
    _para(doc, f"{len(CR):,} creators · {len(CP):,} train + validation campaigns · "
               f"{K.get('test_counted_only', 0)} test campaigns counted only · {FIG_N[0]} figures · {TAB_N[0]} tables", 11, MUTED,
          space_after=24)
    _para(doc, "Leakage rules: test-split campaigns, requirements, brands and products are only counted, never explored. "
               "Human pair labels are used only for rater agreement and are never joined to features. Creators are explored "
               "as one candidate pool because they are inputs in every split.", 10, MUTED, italic=True)
    doc.add_page_break()
    # contents
    doc.add_heading("Contents", level=1)
    p = doc.add_paragraph()
    _field(p, 'TOC \\o "1-2" \\h \\z \\u', "Right-click here and choose Update Field (or press F9) to build the table of contents.")
    doc.add_page_break()
    # at a glance
    doc.add_heading("At a glance", level=1)
    _para(doc, "The headline numbers from every step.", 10.5, MUTED, italic=True, space_after=8)
    _kpi_table(doc, [
        ("creators", f"{len(CR):,}", "candidate pool"), ("campaigns explored", f"{len(CP):,}", "train + validation"),
        ("median eligible pool", f"{K['pool_median']:,.0f}" if "pool_median" in K else "–", "creators per campaign"),
        ("Cramér's V category × band", f"{K['cramers_v']:.2f}" if "cramers_v" in K else "–", "target < 0.20"),
        ("known gender", f"{K['gender_known']:.0%}" if "gender_known" in K else "–", "of creators"),
        ("generated vs real AUC", f"{K['gen_auc']:.2f}" if "gen_auc" in K else "–", "0.5 = indistinguishable"),
        ("text topics vs categories", f"NMI {K['text_nmi']:.2f}" if "text_nmi" in K else "–", "1 = identical"),
        ("suggested decisions", len(DECISIONS), "see the last section")])
    # sections
    for s in SECTIONS:
        doc.add_page_break()
        doc.add_heading(s["title"], level=1)
        if s["intro"]:
            _para(doc, s["intro"], 10.5, MUTED, italic=True, space_after=8)
        for b in s["blocks"]:
            kind = b[0]
            if kind == "text":
                _para(doc, b[1], 10.5, space_after=6)
            elif kind == "warn":
                _para(doc, "⚠ " + b[1], 10.5, WARN, bold=True, space_after=6)
            elif kind == "kpis":
                _kpi_table(doc, b[1])
            elif kind == "figure":
                _, n, cap, png, w_in = b
                width_cm = min(usable, w_in * 2.54 * 0.95)
                pic = doc.add_paragraph()
                pic.alignment = WD_ALIGN_PARAGRAPH.CENTER
                pic.paragraph_format.keep_with_next = True
                pic.add_run().add_picture(io.BytesIO(png), width=Cm(width_cm))
                _caption(doc, "Figure", n, cap)
            elif kind == "table":
                _, n, cap, d, mr, pct = b
                _data_table(doc, n, cap, d, mr, pct, usable)
    # decisions
    doc.add_page_break()
    doc.add_heading("Suggested decisions", level=1)
    _para(doc, "Findings that should change the feature builder, eligibility rules or evaluation slices. "
               "Review each one and tick ☒ the ones you accept.", 10.5, MUTED, italic=True, space_after=8)
    dec = pd.DataFrame(DECISIONS, columns=["Step", "Finding", "Suggested action"])
    dec["Accept"] = "☐"
    _data_table(doc, TAB_N[0] + 1, "Suggested decisions", dec, 200, set(), usable)
    doc.save(str(path))


# ---------------------------------------------------------------------------------------------- main
STEPS = [
    (1, "1 · Data health", "Is every table complete and consistent? Rows, missing values, duplicates, broken links and provenance.",
     step01_health),
    (2, "2 · Train vs validation", "Do the two explored splits look alike? Big differences make validation scores misleading.",
     step02_split_shift),
    (3, "3 · Creators", "Who the creators are: size, platforms, engagement, categories, languages, gender and activity.",
     step03_creators),
    (4, "4 · Commercial fields", "Rates, minimum rates, bundles, availability and preferences - all generated, so look for formulas a model could memorise.",
     step04_commercial),
    (5, "5 · Brands and campaigns", "The demand side: verticals, statuses, budgets, thresholds, target ages and what campaigns request.",
     step05_brands_campaigns),
    (6, "6 · Text", "Briefs, bios, headlines and post text: length, Hinglish, masking and template repetition.", step06_text),
    (7, "7 · Supply vs demand and eligible pools", "Can each campaign find enough creators? Demand vs supply per value and the size of the eligible pool.",
     step07_supply_demand),
    (8, "8 · Correlations", "Which attributes are tangled or duplicated - a source of shortcuts and wasted features.",
     step08_correlations),
    (9, "9 · Generated vs real", "Do generated Instagram accounts look like real ones, or could a model tell them apart?",
     step09_generated_vs_real),
    (10, "10 · Reciprocity check", "How often a pair suits the brand but not the creator - the room reciprocal ranking has to improve.",
     step10_reciprocity),
    (11, "11 · Weak labels", "Balance and concentration of the rule-derived training labels, and features that simply re-encode the rule.",
     step11_weak_labels),
    (12, "12 · Outliers", "Impossible, extreme or inconsistent values and what to do with them.", step12_outliers),
    (13, "13 · Time", "History and schedule patterns - for understanding only, never as 'days since' features.", step13_time),
    (14, "14 · Label agreement", "Do human raters agree? Measured on human ratings only; labels are never joined to features.",
     step14_label_agreement),
    (15, "15 · Clusters", "Natural groups of categories, creators, creator text and campaigns, compared with declared categories and verticals.",
     step15_clusters),
]


def main() -> int:
    global ARGS
    ap = argparse.ArgumentParser(description="BrandBridge freeze v1 EDA -> one editable Word report")
    ap.add_argument("--data", default=os.environ.get("BB_DATA", str(Path.home() / "brandbridge_data")))
    ap.add_argument("--out", default="eda_out")
    ap.add_argument("--labels", help="weak labels parquet (campaign_id, creator_id, label)")
    ap.add_argument("--features", help="feat-v1 parquet (campaign_id, creator_id, numeric features)")
    ap.add_argument("--ratings", help="Data Studio ratings JSON export (step 14)")
    ap.add_argument("--embed", action="store_true", help="also cluster with bge-small embeddings")
    ap.add_argument("--only", help="comma list of step numbers to run, e.g. 1,3,7,15")
    ARGS = ap.parse_args()
    data = Path(ARGS.data).expanduser()
    out = Path(ARGS.out)
    out.mkdir(parents=True, exist_ok=True)
    style()
    load(data)
    build_frames()
    only = {int(x) for x in ARGS.only.split(",")} if ARGS.only else None
    for n, title, intro, fn in STEPS:
        if only is not None and n not in only:
            continue
        section(title, intro)
        t = time.time()
        print(f"[{time.strftime('%H:%M:%S')}] step {title} ...", flush=True)
        try:
            fn()
        except Exception as e:  # keep going, record the failure in the report
            plt.close("all")
            warn(f"This step stopped early: {type(e).__name__}: {e}. The other steps still ran.")
            traceback.print_exc()
        print(f"    done in {time.time() - t:.1f}s")
    path = out / "BrandBridge_EDA_Report.docx"
    write_docx(data, path)
    print(f"\nDone: {path}  ({path.stat().st_size / 1e6:.1f} MB, {FIG_N[0]} figures, {TAB_N[0]} tables)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
