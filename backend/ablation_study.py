"""TASK-ML-01: Ablation study — MobileNetV2 RGB vs GLCM vs Hybrid."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import cv2
import numpy as np

from audit_utils import BACKEND_DIR, allocate_dataset, ensure_report_dir, load_manifest, manifest_items
from model_utils import extract_glcm, load_image_bgr, resize_rgb

CACHE_DIR = BACKEND_DIR / "audit_reports" / "cache"
CACHE_FILE = CACHE_DIR / "ablation_features.npz"


def build_feature_cache(force: bool = False) -> dict:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if CACHE_FILE.exists() and not force:
        data = np.load(CACHE_FILE, allow_pickle=True)
        return {key: data[key] for key in data.files}

    import tensorflow as tf
    from tensorflow.keras.applications.mobilenet_v2 import MobileNetV2, preprocess_input

    manifest = load_manifest()
    items = manifest_items(manifest)
    backbone = MobileNetV2(weights="imagenet", include_top=False, pooling="avg", input_shape=(224, 224, 3))

    embeddings, glcm_rows, labels, groups, paths = [], [], [], [], []
    for i, item in enumerate(items, start=1):
        image = load_image_bgr(item["file"])
        rgb = resize_rgb(image, (224, 224))
        x = preprocess_input(np.expand_dims(rgb.astype(np.float32), axis=0))
        emb = backbone.predict(x, verbose=0)[0]
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        embeddings.append(emb.astype(np.float32))
        glcm_rows.append(extract_glcm(gray))
        labels.append(int(item["label_int"]))
        groups.append(str(item["fish_id"]))
        paths.append(item["file"])
        if i % 25 == 0 or i == len(items):
            print(f"  embedding {i}/{len(items)}")

    payload = {
        "paths": np.array(paths),
        "labels": np.array(labels, dtype=np.int64),
        "groups": np.array(groups),
        "embeddings": np.array(embeddings, dtype=np.float32),
        "glcm": np.array(glcm_rows, dtype=np.float32),
    }
    np.savez_compressed(CACHE_FILE, **payload)
    return payload


def split_arrays(cache: dict, seed: int = 42, test_size: int = 50) -> dict:
    items = [
        {
            "file": str(cache["paths"][i]),
            "label_int": int(cache["labels"][i]),
            "class_label": "SEHAT" if int(cache["labels"][i]) == 1 else "TIDAK_SEHAT",
            "fish_id": str(cache["groups"][i]),
        }
        for i in range(len(cache["labels"]))
    ]
    allocation = allocate_dataset(items, test_size=test_size, seed=seed)
    index = {str(path): i for i, path in enumerate(cache["paths"])}
    splits = {}
    for name, rows in allocation["splits"].items():
        idx = np.array([index[item["file"]] for item in rows], dtype=np.int64)
        splits[name] = idx
    return {"allocation": allocation, "indices": splits}


def build_head(kind: str):
    import tensorflow as tf
    from tensorflow.keras import layers

    if kind == "rgb":
        image_in = layers.Input(shape=(1280,), name="embedding_input")
        x = layers.BatchNormalization(name="embedding_batchnorm")(image_in)
        x = layers.Dense(128, activation="relu")(x)
        x = layers.Dropout(0.5)(x)
        out = layers.Dense(1, activation="sigmoid", name="output")(x)
        return tf.keras.Model(image_in, out, name="ablation_rgb_only")

    if kind == "glcm":
        glcm_in = layers.Input(shape=(4,), name="glcm_input")
        y = layers.BatchNormalization(name="glcm_batchnorm")(glcm_in)
        y = layers.Dense(16, activation="relu")(y)
        y = layers.Dense(16, activation="relu")(y)
        out = layers.Dense(1, activation="sigmoid", name="output")(y)
        return tf.keras.Model(glcm_in, out, name="ablation_glcm_only")

    image_in = layers.Input(shape=(1280,), name="embedding_input")
    x = layers.BatchNormalization(name="embedding_batchnorm")(image_in)
    x = layers.Dense(128, activation="relu")(x)
    glcm_in = layers.Input(shape=(4,), name="glcm_input")
    y = layers.BatchNormalization(name="glcm_batchnorm")(glcm_in)
    y = layers.Dense(16, activation="relu")(y)
    y = layers.Dense(16, activation="relu")(y)
    combined = layers.concatenate([x, y])
    z = layers.Dense(64, activation="relu")(combined)
    z = layers.Dropout(0.5)(z)
    out = layers.Dense(1, activation="sigmoid", name="output")(z)
    return tf.keras.Model([image_in, glcm_in], out, name="ablation_hybrid")


def model_inputs(kind: str, cache: dict, idx: np.ndarray):
    if kind == "rgb":
        return cache["embeddings"][idx]
    if kind == "glcm":
        return cache["glcm"][idx]
    return [cache["embeddings"][idx], cache["glcm"][idx]]


def compute_metrics(y_true: np.ndarray, probs: np.ndarray, threshold: float = 0.5) -> dict:
    from sklearn.metrics import (
        accuracy_score,
        f1_score,
        precision_score,
        recall_score,
        roc_auc_score,
        log_loss,
    )

    y_pred = (probs >= threshold).astype(int)
    # Label: 1=SEHAT, 0=TIDAK_SEHAT
    tn, fp, fn, tp = 0, 0, 0, 0
    for truth, pred in zip(y_true, y_pred):
        if truth == 1 and pred == 1:
            tp += 1
        elif truth == 1 and pred == 0:
            fn += 1
        elif truth == 0 and pred == 0:
            tn += 1
        else:
            fp += 1
    specificity = tn / (tn + fp) if (tn + fp) else float("nan")
    try:
        auc = float(roc_auc_score(y_true, probs))
    except Exception:
        auc = float("nan")
    try:
        loss = float(log_loss(y_true, probs, labels=[0, 1]))
    except Exception:
        loss = float("nan")
    return {
        "threshold": threshold,
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "loss": loss,
        "precision_sehat": float(precision_score(y_true, y_pred, pos_label=1, zero_division=0)),
        "recall_sehat": float(recall_score(y_true, y_pred, pos_label=1, zero_division=0)),
        "precision_tidak_sehat": float(precision_score(y_true, y_pred, pos_label=0, zero_division=0)),
        "recall_tidak_sehat": float(recall_score(y_true, y_pred, pos_label=0, zero_division=0)),
        "specificity_tidak_sehat": float(specificity),
        "f1_macro": float(f1_score(y_true, y_pred, average="macro", zero_division=0)),
        "f1_weighted": float(f1_score(y_true, y_pred, average="weighted", zero_division=0)),
        "auc_roc": auc,
        "confusion": {"TN": tn, "FP": fp, "FN": fn, "TP": tp},
    }


def choose_threshold(y_true: np.ndarray, probs: np.ndarray) -> float:
    """Pilih threshold di validation dengan Youden's J, sama seperti serving.

    Youden's J = recall(TIDAK_SEHAT) + specificity(TIDAK_SEHAT) - 1. Aturan ini
    identik dengan calibrate_threshold.py agar ablation dan model final tidak
    memakai kebijakan ambang yang berbeda. Tie-break ke ambang lebih tinggi
    (lebih konservatif terhadap false positive).
    """
    best_t, best_j = 0.5, -2.0
    for threshold in np.linspace(0.05, 0.95, 91):
        pred = (probs >= threshold).astype(int)
        sick_mask = y_true == 0
        healthy_mask = y_true == 1
        recall_sick = float((pred[sick_mask] == 0).mean()) if sick_mask.any() else 0.0
        specificity = float((pred[healthy_mask] == 1).mean()) if healthy_mask.any() else 0.0
        j = recall_sick + specificity - 1.0
        if j > best_j or (abs(j - best_j) < 1e-12 and threshold > best_t):
            best_t, best_j = float(threshold), j
    return best_t


def train_and_evaluate(kind: str, cache: dict, split: dict, epochs: int) -> dict:
    import tensorflow as tf
    from sklearn.preprocessing import StandardScaler

    train_idx = split["indices"]["train"]
    val_idx = split["indices"]["val"]
    test_idx = split["indices"]["test"]
    y_train = cache["labels"][train_idx]

    # Scaler HANYA di-fit pada train, lalu diterapkan ke val/test. Ini mencegah
    # leakage dan menstabilkan embedding MobileNetV2 yang skalanya besar.
    working = dict(cache)
    if kind in ("rgb", "hybrid"):
        scaler = StandardScaler().fit(cache["embeddings"][train_idx])
        working["embeddings"] = scaler.transform(cache["embeddings"]).astype(np.float32)

    model = build_head(kind)
    model.compile(
        optimizer=tf.keras.optimizers.Adam(learning_rate=0.0005),
        loss=tf.keras.losses.BinaryCrossentropy(label_smoothing=0.05),
        metrics=["accuracy"],
    )
    from sklearn.utils.class_weight import compute_class_weight

    classes = np.array(sorted(set(y_train.tolist())))
    weights = compute_class_weight("balanced", classes=classes, y=y_train)
    class_weight = {int(c): float(w) for c, w in zip(classes, weights)}

    callbacks = [
        tf.keras.callbacks.EarlyStopping(monitor="val_loss", patience=15, restore_best_weights=True, verbose=0),
        tf.keras.callbacks.ReduceLROnPlateau(monitor="val_loss", factor=0.5, patience=5, verbose=0),
    ]
    history = model.fit(
        model_inputs(kind, working, train_idx),
        y_train,
        validation_data=(model_inputs(kind, working, val_idx), cache["labels"][val_idx]),
        epochs=epochs,
        batch_size=16,
        callbacks=callbacks,
        class_weight=class_weight,
        verbose=0,
    )
    val_probs = model.predict(model_inputs(kind, working, val_idx), verbose=0).ravel()
    threshold = choose_threshold(cache["labels"][val_idx], val_probs)
    probs = model.predict(model_inputs(kind, working, test_idx), verbose=0).ravel()
    metrics = compute_metrics(cache["labels"][test_idx], probs, threshold=threshold)
    metrics["epochs_run"] = len(history.history.get("loss", []))
    metrics["best_val_loss"] = float(min(history.history.get("val_loss", [float("nan")])))
    metrics["params"] = int(model.count_params())
    metrics["tuned_threshold"] = threshold
    return metrics


def fmt(value: float, pct: bool = True) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "n/a"
    return f"{value * 100:.2f}%" if pct else f"{value:.4f}"


def run_group_cv(cache: dict, epochs: int, folds: int = 5) -> dict:
    """5-fold StratifiedGroupKFold; validation internal untuk early stopping."""
    from sklearn.model_selection import StratifiedGroupKFold

    items = [
        {
            "file": str(cache["paths"][i]),
            "label_int": int(cache["labels"][i]),
            "class_label": "SEHAT" if int(cache["labels"][i]) == 1 else "TIDAK_SEHAT",
            "fish_id": str(cache["groups"][i]),
        }
        for i in range(len(cache["labels"]))
    ]
    y = np.array([item["label_int"] for item in items])
    groups = np.array([item["fish_id"] for item in items])
    outer = StratifiedGroupKFold(n_splits=folds, shuffle=True, random_state=42)
    per_fold = {kind: [] for kind in ("rgb", "glcm", "hybrid")}

    for fold, (trainval_idx, test_idx) in enumerate(
        outer.split(np.zeros(len(y)), y, groups=groups), start=1
    ):
        trainval_groups = set(groups[trainval_idx])
        test_groups = set(groups[test_idx])
        assert not (trainval_groups & test_groups), f"Kebocoran grup pada fold {fold}"

        inner = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42 + fold)
        tr_rel, val_rel = next(
            inner.split(
                np.zeros(len(trainval_idx)),
                y[trainval_idx],
                groups=groups[trainval_idx],
            )
        )
        train_idx = trainval_idx[tr_rel]
        val_idx = trainval_idx[val_rel]
        split = {"indices": {"train": train_idx, "val": val_idx, "test": test_idx}}
        print(
            f"  fold {fold}/{folds}: train={len(train_idx)} val={len(val_idx)} "
            f"test={len(test_idx)} | test groups={len(test_groups)}"
        )
        for kind in ("rgb", "glcm", "hybrid"):
            result = train_and_evaluate(kind, cache, split, epochs)
            result["fold"] = fold
            per_fold[kind].append(result)
    return per_fold


def paired_delta(per_fold: dict, left: str, right: str) -> dict:
    """Selisih metrik berpasangan per fold (left - right), bukan beda mean."""
    out = {}
    for key in ("auc_roc", "recall_tidak_sehat", "f1_macro"):
        deltas = np.array(
            [a[key] - b[key] for a, b in zip(per_fold[left], per_fold[right])], dtype=float
        )
        out[key] = {
            "mean_delta": float(np.nanmean(deltas)),
            "std_delta": float(np.nanstd(deltas)),
            "left_wins": int(np.sum(deltas > 0)),
            "folds": int(len(deltas)),
            "values": [float(v) for v in deltas],
        }
    return out


def aggregate(per_fold: dict) -> dict:
    keys = [
        "accuracy", "loss", "precision_sehat", "recall_sehat",
        "precision_tidak_sehat", "recall_tidak_sehat",
        "specificity_tidak_sehat", "f1_macro", "f1_weighted", "auc_roc", "threshold",
    ]
    out = {}
    for kind, rows in per_fold.items():
        out[kind] = {}
        for key in keys:
            values = np.array([row[key] for row in rows], dtype=float)
            out[kind][key] = {
                "mean": float(np.nanmean(values)),
                "std": float(np.nanstd(values)),
                "values": [float(v) for v in values],
            }
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Ablation study BettaCare")
    parser.add_argument("--epochs", type=int, default=150)
    parser.add_argument("--force-rebuild-cache", action="store_true")
    parser.add_argument("--folds", type=int, default=5)
    args = parser.parse_args()

    print("Menyiapkan feature cache (MobileNetV2 frozen + GLCM)...")
    cache = build_feature_cache(force=args.force_rebuild_cache)
    holdout_split = split_arrays(cache)
    holdout_audit = holdout_split["allocation"]["audit"]
    print(f"Holdout 50: {holdout_audit['counts']} | overlap_zero={holdout_audit['group_overlap_zero']}")

    holdout_results = {}
    for kind in ("rgb", "glcm", "hybrid"):
        print(f"Holdout — melatih model {kind}...")
        holdout_results[kind] = train_and_evaluate(kind, cache, holdout_split, args.epochs)

    print(f"5-fold StratifiedGroupKFold — {args.folds} fold...")
    per_fold = run_group_cv(cache, args.epochs, folds=args.folds)
    cv = aggregate(per_fold)
    paired = {
        kind: paired_delta(per_fold, kind, "rgb") for kind in ("glcm", "hybrid")
    }

    labels = {
        "rgb": "MobileNetV2 RGB saja",
        "glcm": "GLCM saja (4 fitur)",
        "hybrid": "Hybrid (RGB + GLCM)",
    }

    def row_cv(kind: str) -> str:
        m = cv[kind]
        return (
            f"| {labels[kind]} | "
            f"{m['recall_tidak_sehat']['mean'] * 100:.1f} ± {m['recall_tidak_sehat']['std'] * 100:.1f}% | "
            f"{m['recall_sehat']['mean'] * 100:.1f} ± {m['recall_sehat']['std'] * 100:.1f}% | "
            f"{m['f1_macro']['mean'] * 100:.1f} ± {m['f1_macro']['std'] * 100:.1f}% | "
            f"{m['auc_roc']['mean']:.3f} ± {m['auc_roc']['std']:.3f} | "
            f"{m['accuracy']['mean'] * 100:.1f} ± {m['accuracy']['std'] * 100:.1f}% | "
            f"{m['threshold']['mean']:.2f} |"
        )

    def row_holdout(kind: str) -> str:
        m = holdout_results[kind]
        return (
            f"| {labels[kind]} | {m['threshold']:.2f} | {fmt(m['accuracy'])} | "
            f"{fmt(m['recall_tidak_sehat'])} | {fmt(m['recall_sehat'])} | "
            f"{fmt(m['f1_macro'])} | {fmt(m['auc_roc'], False)} |"
        )

    lines = [
        "ABLATION STUDY — KONTRIBUSI GLCM TERHADAP MOBILENETV2",
        "=" * 78,
        "Pertanyaan penguji No. 5: apakah GLCM benar-benar menambah kinerja?",
        "",
        "PROTOKOL:",
        "- Backbone MobileNetV2 dibekukan (frozen feature extractor) untuk mengisolasi",
        "  kontribusi fitur; head dilatih ulang pada split yang identik.",
        "- Embedding RGB distandardisasi dengan StandardScaler yang di-fit HANYA pada",
        "  data latih setiap fold (tidak ada leakage).",
        "- Threshold dipilih di validation internal dengan Youden's J (aturan sama",
        "  dengan calibrate_threshold.py), lalu diterapkan ke test fold.",
        "- Primary result: 5-fold StratifiedGroupKFold (grup fish_id), mean ± std.",
        "- Secondary result: holdout group-aware 50 citra.",
        "",
        "HASIL UTAMA — 5-FOLD STRATIFIEDGROUPKFOLD (mean ± std antar fold):",
        "| Model | Recall TIDAK | Recall SEHAT | F1 Macro | AUC-ROC | Accuracy | Threshold |",
        "|---|---|---|---|---|---|---|",
        row_cv("rgb"),
        row_cv("glcm"),
        row_cv("hybrid"),
        "",
        "HASIL PEMBANDING — HOLDOUT GROUP-AWARE 50 CITRA:",
        f"Split: {holdout_audit['counts']} | overlap fish_id = 0",
        "| Model | Threshold | Accuracy | Recall TIDAK | Recall SEHAT | F1 Macro | AUC-ROC |",
        "|---|---|---|---|---|---|---|",
        row_holdout("rgb"),
        row_holdout("glcm"),
        row_holdout("hybrid"),
        "",
        "PER-FOLD AUC-ROC:",
    ]
    for kind in ("rgb", "glcm", "hybrid"):
        values = ", ".join(f"{v:.3f}" for v in cv[kind]["auc_roc"]["values"])
        lines.append(f"  {labels[kind]}: [{values}]")
    lines += [
        "",
        "PER-FOLD RECALL TIDAK_SEHAT:",
    ]
    for kind in ("rgb", "glcm", "hybrid"):
        values = ", ".join(f"{v * 100:.1f}%" for v in cv[kind]["recall_tidak_sehat"]["values"])
        lines.append(f"  {labels[kind]}: [{values}]")
    lines += ["", "SELISIH BERPASANGAN PER FOLD vs RGB-ONLY (bukan beda rata-rata):"]
    for kind in ("glcm", "hybrid"):
        p = paired[kind]
        lines.append(
            f"  {labels[kind]} - RGB: "
            f"ΔAUC={p['auc_roc']['mean_delta']:+.3f} ± {p['auc_roc']['std_delta']:.3f} "
            f"(menang {p['auc_roc']['left_wins']}/{p['auc_roc']['folds']} fold), "
            f"ΔRecall TIDAK={p['recall_tidak_sehat']['mean_delta']*100:+.1f} poin, "
            f"ΔF1 Macro={p['f1_macro']['mean_delta']*100:+.1f} poin"
        )
    lines += [
        "",
        "INTERPRETASI:",
        "- Fokus utama: Recall TIDAK_SEHAT dan AUC-ROC (threshold-independent).",
        "- Bukti kontribusi GLCM dianggap kuat hanya bila selisih BERPASANGAN",
        "  konsisten searah (mis. Hybrid menang AUC di mayoritas fold dengan CI",
        "  yang tidak melewati nol).",
        "- Jika tidak, laporkan apa adanya. Hasil negatif tetap sah dan lebih jujur",
        "  daripada mengklaim GLCM menambah kinerja tanpa bukti.",
        "",
        "KETERBATASAN:",
        "- Backbone frozen & tanpa fine-tuning; model final di train_model.py memakai",
        "  fine-tuning sebagian layer, sehingga angka absolut dapat berbeda.",
        "- Dataset kecil (226 citra, 48 grup proxy), variansi antar fold tinggi.",
        "- fish_id adalah proxy sesi EXIF, bukan identitas biologis terverifikasi.",
        "- Ablation ini mengisolasi kontribusi fitur, bukan mereplikasi persis model final.",
        "",
        "REPRODUKSI:",
        "  python ablation_study.py --epochs 150 --folds 5",
    ]
    report = "\n".join(lines) + "\n"
    out = ensure_report_dir() / "ablation_study_results.txt"
    out.write_text(report, encoding="utf-8")
    with open(ensure_report_dir() / "ablation_study_results.json", "w", encoding="utf-8") as handle:
        json.dump(
            {
                "protocol": {
                    "holdout": {
                        "counts": holdout_audit["counts"],
                        "class_counts": holdout_audit["class_counts"],
                        "group_overlap_zero": holdout_audit["group_overlap_zero"],
                    },
                    "cv_folds": args.folds,
                    "backbone": "MobileNetV2 frozen (ImageNet)",
                    "epochs_requested": args.epochs,
                },
                "holdout_results": holdout_results,
                "cv_aggregate": cv,
                "paired_delta_vs_rgb": paired,
                "cv_per_fold": per_fold,
            },
            handle,
            indent=2,
        )
    print(report)
    print(f"[OK] Laporan: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
