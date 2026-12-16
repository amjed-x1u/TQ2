"""Portable XGBoost scoring (no xgboost library needed at runtime).

Reads an XGBoost JSON model (binary:logistic) and reproduces xgboost's prediction exactly:

    margin = logit(base_score) + sum(leaf value of tree t, for t in trees[0 : best_iteration + 1])
    score  = sigmoid(margin)

Split rule (xgboost): go LEFT when feature < split_condition (float32 comparison), otherwise RIGHT.
Missing values follow default_left; the feature builder never produces missing values.

Only the first best_iteration + 1 trees are used. The file also contains the trees grown after the
best validation round (early-stopping patience); using them would NOT match the evaluated model.

The score is a ranking score, not a calibrated probability of fraud. Decisions are made in qtrust/policy.py.
"""
import json
import math
import struct

_F32 = struct.Struct("f")


def f32(x):
    """Round a Python float to the nearest float32 value (xgboost works in float32)."""
    return _F32.unpack(_F32.pack(float(x)))[0]


def _node_means(tree):
    """Expected value of every node: leaf value for a leaf, else the hessian-weighted mean of its children."""
    left, right, hess = tree["left_children"], tree["right_children"], tree["sum_hessian"]
    leaf_value = tree["split_conditions"]
    means = [0.0] * len(left)

    def fill(n):
        if left[n] == -1:
            means[n] = float(leaf_value[n])
        else:
            fill(left[n])
            fill(right[n])
            hl, hr = float(hess[left[n]]), float(hess[right[n]])
            means[n] = (hl * means[left[n]] + hr * means[right[n]]) / (hl + hr)
        return means[n]

    fill(0)
    return means


class XGBTreeModel:
    def __init__(self, model_path, meta_path):
        with open(model_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        with open(meta_path, "r", encoding="utf-8") as f:
            self.meta = json.load(f)

        learner = raw["learner"]
        if learner["objective"]["name"] != "binary:logistic":
            raise ValueError("Only binary:logistic models are supported")
        self.feature_names = list(learner["feature_names"])
        if self.feature_names != list(self.meta["features"]):
            raise ValueError("Feature order in the model does not match the metadata")
        base = learner["learner_model_param"]["base_score"].strip("[]")
        self.base_score = float(base)
        self.base_margin = math.log(self.base_score / (1.0 - self.base_score))

        self.best_iteration = int(self.meta["best_iteration"])
        all_trees = learner["gradient_booster"]["model"]["trees"]
        if len(all_trees) <= self.best_iteration:
            raise ValueError("Model file has fewer trees than best_iteration + 1")
        self.n_trees_in_file = len(all_trees)
        self.trees = []
        for t in all_trees[: self.best_iteration + 1]:
            if any(s != 0 for s in t.get("split_type", [])):
                raise ValueError("Categorical splits are not supported")
            self.trees.append((
                t["left_children"], t["right_children"], t["split_indices"],
                [f32(v) for v in t["split_conditions"]], [bool(d) for d in t["default_left"]],
                _node_means(t),
            ))

        # The model files predate the rename to TQ2 and are not edited: show the new name in their text fields.
        for key in ("model", "data_status"):
            if isinstance(self.meta.get(key), str):
                self.meta[key] = self.meta[key].replace("Q-TRUST", "TQ2")
        self.name = self.meta.get("model", "TQ2 XGBoost")

    def margin(self, x):
        """x: list of feature values in self.feature_names order (float32-rounded inside)."""
        xs = [f32(v) for v in x]
        total = 0.0
        for left, right, idx, cond, dleft, _w in self.trees:
            n = 0
            while left[n] != -1:
                v = xs[idx[n]]
                if v != v:  # NaN -> default direction
                    n = left[n] if dleft[n] else right[n]
                elif v < cond[n]:
                    n = left[n]
                else:
                    n = right[n]
            total += cond[n]  # leaf value is stored in split_conditions
        return self.base_margin + total

    def score(self, x):
        m = self.margin(x)
        return 1.0 / (1.0 + math.exp(-m))

    def scores_batch(self, X):
        """Scores for many rows at once (numpy), for evaluation pages. Same rules as score(): float32
        comparisons, NaN follows default_left, leaf values summed tree by tree in the same order.
        X: 2-D array-like, columns in self.feature_names order."""
        import numpy as np  # numpy is only needed here; single-payment scoring stays pure Python

        xs = np.asarray(X, dtype=np.float64).astype(np.float32)
        rows = np.arange(xs.shape[0])
        total = np.zeros(xs.shape[0], dtype=np.float64)
        trees = getattr(self, "_np_trees", None)
        if trees is None:
            trees = []
            for left, right, idx, cond, dleft, _w in self.trees:
                n_nodes = np.arange(len(left))
                is_leaf = np.asarray(left) == -1
                # a leaf points to itself, so every row can take the same number of steps (the tree depth)
                lft = np.where(is_leaf, n_nodes, left)
                rgt = np.where(is_leaf, n_nodes, right)
                depth, frontier, d = 0, [0], 0
                while frontier:
                    depth, d = d, d + 1
                    frontier = [c for n in frontier if left[n] != -1 for c in (left[n], right[n])]
                trees.append((lft, rgt, np.asarray(idx), np.asarray(cond, dtype=np.float32),
                              np.asarray(dleft, dtype=bool), np.asarray(cond, dtype=np.float64), depth))
            self._np_trees = trees
        has_nan = bool(np.isnan(xs).any())
        for lft, rgt, idx, cond32, dleft, leaf64, depth in trees:
            node = np.zeros(xs.shape[0], dtype=np.int64)
            for _ in range(depth):
                v = xs[rows, idx[node]]
                go_left = v < cond32[node]
                if has_nan:
                    go_left = np.where(np.isnan(v), dleft[node], go_left)
                node = np.where(go_left, lft[node], rgt[node])
            total += leaf64[node]
        return 1.0 / (1.0 + np.exp(-(self.base_margin + total)))

    def contributions(self, x):
        """Per-feature contributions to the margin (Saabas path attribution), for explanations only.

        Walking down each tree, the change in the node's expected value (the hessian-weighted mean of the
        leaves below it, as in XGBoost's approx_contribs) is credited to the feature that was split on.
        contributions + bias == margin exactly, and the values match xgboost
        predict(pred_contribs=True, approx_contribs=True). Exact SHAP was computed offline on Kaggle.
        """
        xs = [f32(v) for v in x]
        contrib = [0.0] * len(self.feature_names)
        bias = self.base_margin
        for left, right, idx, cond, dleft, w in self.trees:
            n = 0
            bias += w[0]
            while left[n] != -1:
                v = xs[idx[n]]
                if v != v:
                    nxt = left[n] if dleft[n] else right[n]
                else:
                    nxt = left[n] if v < cond[n] else right[n]
                contrib[idx[n]] += w[nxt] - w[n]
                n = nxt
        return dict(zip(self.feature_names, contrib)), bias
