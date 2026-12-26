import base64
import json
import os
import urllib.error
import urllib.request

import google.auth
from google.auth.transport.requests import Request


def _remove_all_users_invoker(project_id: str, region: str, service_name: str) -> None:
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    credentials.refresh(Request())
    headers = {
        "Authorization": f"Bearer {credentials.token}",
        "Content-Type": "application/json",
    }
    base_url = (
        f"https://run.googleapis.com/v2/projects/{project_id}"
        f"/locations/{region}/services/{service_name}"
    )

    get_req = urllib.request.Request(f"{base_url}:getIamPolicy", headers=headers)
    with urllib.request.urlopen(get_req, timeout=15) as resp:
        policy = json.loads(resp.read().decode("utf-8"))

    bindings = policy.get("bindings", [])
    changed = False
    new_bindings = []
    for binding in bindings:
        if binding.get("role") == "roles/run.invoker":
            members = binding.get("members", [])
            filtered = [m for m in members if m != "allUsers"]
            if len(filtered) != len(members):
                changed = True
            if filtered:
                binding = dict(binding)
                binding["members"] = filtered
                new_bindings.append(binding)
        else:
            new_bindings.append(binding)

    if not changed:
        print(f"allUsers already absent on {service_name} ({region})")
        return

    policy["bindings"] = new_bindings
    body = json.dumps({"policy": policy}).encode("utf-8")
    set_req = urllib.request.Request(
        f"{base_url}:setIamPolicy",
        data=body,
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(set_req, timeout=15) as resp:
        print(
            f"Revoked allUsers roles/run.invoker on {service_name} ({region}), "
            f"status={resp.status}"
        )


def handle_billing_alert(cloud_event) -> None:
    """Cloud Functions Gen2 Pub/Sub handler that revokes public Cloud Run access on budget breach."""
    message = (cloud_event.data or {}).get("message", {})
    raw_data = message.get("data", "")
    if not raw_data:
        print("Empty billing alert payload; ignoring.")
        return

    payload = json.loads(base64.b64decode(raw_data).decode("utf-8"))
    cost_amount = float(payload.get("costAmount", 0))
    budget_amount = float(payload.get("budgetAmount", 0))
    currency = payload.get("currencyCode", "")
    print(
        f"Billing alert received: cost={cost_amount} {currency}, "
        f"budget={budget_amount} {currency}"
    )

    if budget_amount <= 0 or cost_amount < budget_amount:
        print("Cost below budget threshold; no action taken.")
        return

    project_id = os.environ.get("TARGET_PROJECT_ID", "newchisan")
    region = os.environ.get("TARGET_REGION", "asia-northeast1")
    service_name = os.environ.get("TARGET_SERVICE", "newchisan-backend")
    _remove_all_users_invoker(project_id, region, service_name)
