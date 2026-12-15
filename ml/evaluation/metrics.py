from typing import Any, Dict, List
import numpy as np


def compute_classification_metrics(
    y_true: List[int],
    y_pred: List[int],
    num_classes: int,
    id_to_label: Dict[str, str],
) -> Dict[str, Any]:
    """Compute accuracy, macro-F1, per-class precision/recall/F1/support, and confusion matrix."""
    if not y_true:
        raise ValueError("y_true cannot be empty.")

    yt = np.asarray(y_true, dtype=np.int64)
    yp = np.asarray(y_pred, dtype=np.int64)
    cm = np.zeros((num_classes, num_classes), dtype=np.int64)
    for t, p in zip(yt, yp):
        cm[t, p] += 1

    accuracy = float(np.mean(yt == yp))
    per_class: Dict[str, Dict[str, Any]] = {}
    f1_scores: List[float] = []

    for c in range(num_classes):
        tp = int(cm[c, c])
        fp = int(cm[:, c].sum() - tp)
        fn = int(cm[c, :].sum() - tp)
        support = int(cm[c, :].sum())
        prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        if support > 0:
            f1_scores.append(f1)
        label_name = id_to_label.get(str(c), str(c))
        per_class[label_name] = {
            "label_id": c,
            "support": support,
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
        }

    macro_f1 = float(np.mean(f1_scores)) if f1_scores else 0.0
    return {
        "sample_count": int(len(y_true)),
        "accuracy": round(accuracy, 4),
        "macro_f1": round(macro_f1, 4),
        "per_class": per_class,
        "confusion_matrix": cm.tolist(),
    }
