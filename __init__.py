"""TQ2 core package: QR-Sim risk engine, QR payment integrity layer, analyst workflow.

Modules
    qtrust.config     paths and constants
    qtrust.engine     the risk engine (QR-Sim XGBoost, approve / review / block)
    qtrust.features   pre-transaction feature builder (same definitions as training)
    qtrust.history    SQLite history store (earlier payments only, hashed identifiers)
    qtrust.policy     two-threshold decision policy and plain-language reasons
    qtrust.xgb        pure-Python XGBoost tree walker (no xgboost library needed at runtime)
    qtrust.evaluation metrics that keep flagged, confirmed and false-alarm counts apart
    qtrust.workflow   analyst queue, dispositions and audit log
    qtrust.qr         QR payment integrity layer (signed merchant QR codes, replay protection)
"""
