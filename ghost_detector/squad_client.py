import hashlib
import hmac
import json
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

NIGERIAN_BANKS = [
    ("Access Bank",                      "000014"),
    ("Citibank Nigeria",                 "000009"),
    ("Diamond Bank",                     "000005"),
    ("Ecobank Nigeria",                  "000010"),
    ("Fidelity Bank",                    "000007"),
    ("First Bank of Nigeria",            "000016"),
    ("First City Monument Bank (FCMB)", "000003"),
    ("GTBank (Guaranty Trust Bank)",    "000013"),
    ("Heritage Bank",                    "000020"),
    ("Jaiz Bank",                        "000006"),
    ("Keystone Bank",                    "000002"),
    ("Kuda MicroFinance Bank",           "090267"),
    ("Moniepoint MFB",                   "50515"),
    ("OPay",                             "100004"),
    ("PalmPay",                          "100033"),
    ("Polaris Bank",                     "000008"),
    ("Providus Bank",                    "000023"),
    ("Stanbic IBTC Bank",                "000012"),
    ("Sterling Bank",                    "000001"),
    ("SunTrust Bank",                    "000022"),
    ("Titan Trust Bank",                 "000025"),
    ("Union Bank of Nigeria",            "000018"),
    ("United Bank for Africa (UBA)",     "000004"),
    ("Unity Bank",                       "000011"),
    ("Wema Bank",                        "000017"),
    ("Zenith Bank",                      "000015"),
]


class SquadAPIError(Exception):
    def __init__(self, message, status_code=None, response=None):
        super().__init__(message)
        self.status_code = status_code
        self.response = response or {}


class SquadClient:
    """
    Facade for all Squad API interactions in Waka Pay ghost detector.
    All methods raise SquadAPIError on failure; callers handle gracefully.
    """

    def __init__(self):
        self.base_url = getattr(
            settings, "SQUAD_BASE_URL", "https://sandbox-api-d.squadco.com"
        )
        self.secret_key = getattr(settings, "SQUAD_SECRET_KEY", "")
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Authorization": f"Bearer {self.secret_key}",
                "Content-Type": "application/json",
            }
        )

    def _post(self, path, payload):
        url = f"{self.base_url}{path}"
        try:
            resp = self.session.post(url, json=payload, timeout=15)
            data = resp.json()
            if resp.status_code not in (200, 201):
                raise SquadAPIError(
                    f"Squad error at {path}: {data.get('message', resp.text)}",
                    status_code=resp.status_code,
                    response=data,
                )
            return data
        except requests.RequestException as exc:
            raise SquadAPIError(f"Network error calling Squad {path}: {exc}")

    def _get(self, path):
        url = f"{self.base_url}{path}"
        try:
            resp = self.session.get(url, timeout=15)
            data = resp.json()
            if resp.status_code != 200:
                raise SquadAPIError(
                    f"Squad GET error at {path}: {data.get('message', resp.text)}",
                    status_code=resp.status_code,
                    response=data,
                )
            return data
        except requests.RequestException as exc:
            raise SquadAPIError(f"Network error: {exc}")

    def create_virtual_account(self, employee):
        """
        POST /virtual-account
        Creates a Squad virtual account tied to the employee's BVN.
        Squad validates name/DOB/gender against BVN registry automatically.
        """
        info = employee.additional_info or {}
        bvn = info.get("bvn", "")
        gender = "1" if (employee.gender or "").lower() == "male" else "2"
        dob = employee.dob.strftime("%d/%m/%Y") if employee.dob else ""

        payload = {
            "first_name": employee.employee_first_name,
            "last_name": employee.employee_last_name or "",
            "mobile_num": employee.phone or "",
            "email": employee.email,
            "bvn": bvn,
            "gender": gender,
            "dob": dob,
            "address": employee.address or "N/A",
            "customer_identifier": f"EMPLOYEE_{employee.id}",
            "beneficiary_account": info.get("bank_account", ""),
        }
        return self._post("/virtual-account", payload)

    def get_wallet_balance(self):
        """GET /merchant/balance — returns wallet balance in kobo."""
        return self._get("/merchant/balance")

    def lookup_account(self, bank_code, account_number):
        """
        POST /payout/account/lookup
        Verifies a bank account and returns the verified account_name.
        Required before every transfer per Squad docs.
        """
        return self._post(
            "/payout/account/lookup",
            {"bank_code": bank_code, "account_number": account_number},
        )

    def disburse_payroll(self, employee, amount, reference, bank_code, account_number):
        """
        POST /payout/transfer
        Flow per Squad docs:
          1. Lookup account to get verified account_name
          2. Transfer from merchant wallet to employee bank account
        Amount is in NGN; Squad expects kobo (×100).
        Money source: merchant Squad wallet (pre-funded by the organisation).
        """
        # Step 1: verify account and get the confirmed name
        account_name = employee.get_full_name()
        try:
            lookup = self.lookup_account(bank_code, account_number)
            account_name = (
                lookup.get("data", {}).get("account_name")
                or lookup.get("data", {}).get("AccountName")
                or account_name
            )
        except SquadAPIError as exc:
            logger.warning(f"Account lookup failed for {account_number}: {exc} — proceeding with HR name")

        # Step 2: transfer from merchant wallet to employee bank
        payload = {
            "transaction_reference": reference,
            "amount": int(float(amount) * 100),  # NGN → kobo
            "bank_code": bank_code,
            "account_number": account_number,
            "account_name": account_name,
            "currency_id": "NGN",
            "remark": f"WakaPay salary | {employee.get_full_name()}",
        }
        return self._post("/payout/transfer", payload)

    def get_transaction_history(self, customer_id):
        """GET /virtual-account/merchant/transactions/{customer_id}"""
        return self._get(f"/virtual-account/merchant/transactions/{customer_id}")

    def process_webhook(self, payload, signature):
        """
        Verify Squad webhook HMAC-SHA512 signature.
        Returns True if valid, False otherwise.
        """
        webhook_secret = getattr(settings, "SQUAD_WEBHOOK_SECRET", "")
        if not webhook_secret:
            logger.warning("SQUAD_WEBHOOK_SECRET not configured — accepting webhook")
            return True
        body = json.dumps(payload, separators=(",", ":"))
        computed = hmac.new(
            webhook_secret.encode(), body.encode(), hashlib.sha512
        ).hexdigest()
        return hmac.compare_digest(computed, signature)

    def refund_ghost_payment(self, transaction_ref, reason="Ghost worker detected"):
        """POST /transaction/refund"""
        return self._post(
            "/transaction/refund",
            {
                "gateway_transaction_ref": transaction_ref,
                "transaction_ref": transaction_ref,
                "refund_type": "full",
                "reason_for_refund": reason,
            },
        )
