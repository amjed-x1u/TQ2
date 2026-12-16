"""Local demonstration Merchant Registry (JSON file, separate from QR decoding and risk scoring).

Every merchant in registry/merchants.json is FICTIONAL. Names carry "(fictive)" and account
identifiers use the DEMO-ACC- prefix. None of them is a real registered business or account.

Merchant status
    active    may issue QR payloads that are accepted
    inactive  identity known, but not accepting payments; its payloads are rejected (MERCHANT_INACTIVE)
    revoked   registration withdrawn; its payloads are rejected (MERCHANT_REVOKED)

Key status (per merchant key)
    active    may sign payloads
    revoked   payloads signed with this key are rejected (REVOKED_KEY)

Public keys are stored here. Private keys are never stored in this file (see qr_crypto.py).
"""
import json
import os

from qtrust.qr.crypto import generate_private_key, load_private_key, public_key_b64, save_private_key

from qtrust import config

DEFAULT_REGISTRY_PATH = config.REGISTRY_PATH
DEFAULT_KEY_DIR = config.KEY_DIR

MERCHANT_STATUSES = ("active", "inactive", "revoked")
KEY_STATUSES = ("active", "revoked")


class MerchantRegistry:
    def __init__(self, path=DEFAULT_REGISTRY_PATH):
        self.path = path
        with open(path, "r", encoding="utf-8") as f:
            self.data = json.load(f)
        self._by_id = {m["merchant_id"]: m for m in self.data["merchants"]}
        if len(self._by_id) != len(self.data["merchants"]):
            raise ValueError("duplicate merchant_id in registry")

    def merchant(self, merchant_id):
        """Merchant record or None. Unknown identifiers return None (never raise)."""
        if not isinstance(merchant_id, str):
            return None
        return self._by_id.get(merchant_id)

    def key(self, merchant_id, kid):
        m = self.merchant(merchant_id)
        if m is None:
            return None
        for k in m["keys"]:
            if k["kid"] == kid:
                return k
        return None

    def merchant_ids(self):
        return list(self._by_id)

    def public_view(self, merchant_id):
        """Registry data that may be shown publicly: no private material exists in this file anyway."""
        m = self.merchant(merchant_id)
        if m is None:
            return None
        return {
            "merchant_id": m["merchant_id"],
            "display_name": m["display_name"],
            "recipient_account": m["recipient_account"],
            "status": m["status"],
            "metadata": m.get("metadata", {}),
            "keys": [{"kid": k["kid"], "status": k["status"],
                      "public_key_provisioned": bool(k.get("public_key"))} for k in m["keys"]],
        }

    def list_public(self):
        return [self.public_view(mid) for mid in self.merchant_ids()]

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, self.path)


def provision_demo_keys(registry, key_dir=DEFAULT_KEY_DIR):
    """Make every registry key match a private key that exists in `key_dir`.

    * private key file present  -> the registry public key is set to its public half (fixes stale values)
    * private key file missing  -> a new demonstration pair is generated and its public half recorded

    Idempotent: the registry is written only when a public key changed. Returns the number of changes.
    Public keys therefore always describe keys this machine actually holds, so a copied registry
    without its key directory is re-provisioned instead of failing to verify.
    """
    changed = 0
    for m in registry.data["merchants"]:
        for k in m["keys"]:
            path = os.path.join(key_dir, f"{m['merchant_id']}__{k['kid']}.pem")
            if os.path.exists(path):
                private = load_private_key(path)
            else:
                private = generate_private_key()
                save_private_key(path, private)
            public = public_key_b64(private)
            if k.get("public_key") != public:
                k["public_key"] = public
                changed += 1
    if changed:
        registry.save()
    return changed


def private_key_path(merchant_id, kid, key_dir=DEFAULT_KEY_DIR):
    return os.path.join(key_dir, f"{merchant_id}__{kid}.pem")
