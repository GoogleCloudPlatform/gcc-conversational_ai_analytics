# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Customer-agnostic Cloud IAP ES256 JWT verification & Cloud Run IAM gate."""

import hashlib
import html
import json
import logging
import os
import re
import threading
import time
from typing import Any, Dict, Optional, Set, Tuple
from urllib.parse import urlparse

from google.auth import jwt as google_jwt
import google.auth.transport.requests
import streamlit as st

logger = logging.getLogger("ces_analytics_reporting")

_GCP_PROJECT_ID_RE = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
_BQ_DATASET_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,1023}$")


def _resolve_project_id() -> str:
    """Resolve and validate GCP_PROJECT_ID before SQL table identifier interpolation."""
    candidate = (
        os.environ.get("GCP_PROJECT_ID", "").strip()
        or os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip()
        or "local-demo-project"
    )
    if not _GCP_PROJECT_ID_RE.fullmatch(candidate):
        raise ValueError("Invalid GCP project ID configured in GCP_PROJECT_ID.")
    return candidate


def _resolve_dataset_id() -> str:
    candidate = os.environ.get("BQ_DATASET_ID", "ces_analytics").strip() or "ces_analytics"
    if not _BQ_DATASET_ID_RE.fullmatch(candidate):
        raise ValueError("Invalid BigQuery dataset ID configured in BQ_DATASET_ID.")
    return candidate


def _resolve_logo_url() -> str:
    """Only allow HTTPS logo URLs to prevent javascript:/data: injection."""
    raw = os.environ.get("LOGO_URL", "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    if parsed.scheme == "https" and parsed.netloc:
        return raw
    logger.warning("Ignoring non-HTTPS LOGO_URL configuration.")
    return ""


PROJECT_ID = _resolve_project_id()
PROJECT_NUMBER = os.environ.get("GCP_PROJECT_NUMBER", "").strip()
if PROJECT_NUMBER and not PROJECT_NUMBER.isdigit():
    raise ValueError("GCP_PROJECT_NUMBER must be numeric when specified.")

DATASET_ID = _resolve_dataset_id()
REGION = os.environ.get("GCP_REGION", "us-central1").strip() or "us-central1"
AUTH_MODE = os.environ.get("AUTH_MODE", "iap").strip().lower() or "iap"
ALLOWED_DOMAIN = os.environ.get("ALLOWED_AUTH_DOMAIN", "").strip().lower()
IAP_BACKEND_SERVICE_ID = os.environ.get("IAP_BACKEND_SERVICE_ID", "").strip()
APP_TITLE = os.environ.get("APP_TITLE", "CES Analytics Suite").strip() or "CES Analytics Suite"
LOGO_URL = _resolve_logo_url()
ENABLE_DFCX_HYBRID = (
    os.environ.get("ENABLE_DFCX_HYBRID", "false").strip().lower() == "true"
)
ENABLE_GEMINI_DATA_ANALYTICS = (
    os.environ.get("ENABLE_GEMINI_DATA_ANALYTICS_API", "true").strip().lower() == "true"
)
GEMINI_MODEL_ID = (
    os.environ.get("GEMINI_MODEL_ID", "gemini-4-hydrogen").strip() or "gemini-4-hydrogen"
)
GEMINI_THINKING_LEVEL = (
    os.environ.get("GEMINI_THINKING_LEVEL", "MEDIUM").strip().upper() or "MEDIUM"
)
DEFAULT_TIMEZONE = (
    os.environ.get("SCORECARDS_TIMEZONE", "UTC").strip() or "UTC"
)

# Materialized BigQuery Table Identifiers (strictly validated project & dataset)
METADATA_TABLE = f"`{PROJECT_ID}.{DATASET_ID}.conversation_metadata`"
TRANSCRIPT_TABLE = f"`{PROJECT_ID}.{DATASET_ID}.conversation_transcript`"
HOURLY_ROLLUP_TABLE = f"`{PROJECT_ID}.{DATASET_ID}.conversation_hourly_rollup`"
NODE_TRANSITIONS_TABLE = f"`{PROJECT_ID}.{DATASET_ID}.conversation_node_transitions`"
TOOL_EXECUTIONS_TABLE = f"`{PROJECT_ID}.{DATASET_ID}.conversation_tool_executions`"
SCORECARDS_TABLE = f"`{PROJECT_ID}.{DATASET_ID}.scorecards`"
SCORECARD_RESULTS_TABLE = f"`{PROJECT_ID}.{DATASET_ID}.scorecard_results`"

IAP_CERTS_URL = "https://www.gstatic.com/iap/verify/public_key"
IAP_EXPECTED_ALG = "ES256"
IAP_EXPECTED_ISSUER = "https://cloud.google.com/iap"
IAP_SIGN_OUT_PATH = "/?_gcp_iap_mode=CLEAR_LOGIN_COOKIE"
IAP_CLOCK_SKEW_SECONDS = 30
SESSION_TTL_SECONDS = 3600
_IAP_CERTS_TTL_SECONDS = 3600
_IAP_FORCE_REFRESH_COOLDOWN_SECONDS = 60
_IAP_CERTS_LOCK = threading.Lock()
_IAP_CERTS_CACHE: Dict[str, Any] = {
    "certs": None,
    "expires_at": 0.0,
    "last_refresh_at": 0.0,
}


def is_running_in_cloud_run() -> bool:
    """Return True when running inside a managed Cloud Run container."""
    return bool(os.environ.get("K_SERVICE", "").strip())


def is_iap_required() -> bool:
    """Return True when Cloud IAP cryptographic JWT verification must be enforced."""
    if AUTH_MODE == "cloud_run_iam":
        return False
    if is_running_in_cloud_run():
        return True
    return os.environ.get("REQUIRE_OAUTH_LOGIN", "true").strip().lower() not in (
        "false",
        "0",
        "no",
    )


def validate_user_email(email: str) -> Tuple[bool, str]:
    """Validate authenticated email syntax and optional ALLOWED_AUTH_DOMAIN allowlist."""
    raw = (email or "").strip()
    if ":" in raw:
        raw = raw.split(":", 1)[1].strip()
    cleaned = raw.lower()
    if not cleaned or "@" not in cleaned:
        return False, "No valid email address found in identity assertion."
    domain = cleaned.split("@", 1)[1]
    if ALLOWED_DOMAIN and domain != ALLOWED_DOMAIN:
        return (
            False,
            f"Access denied: account domain is not permitted by ALLOWED_AUTH_DOMAIN (@{ALLOWED_DOMAIN}).",
        )
    return True, cleaned


def _get_header_case_insensitive(header_name: str) -> str:
    """Read an HTTP request header from Streamlit context safely."""
    try:
        headers = st.context.headers
        if not headers:
            return ""
        direct = headers.get(header_name)
        if direct:
            return str(direct).strip()
        target_low = header_name.lower()
        for k, v in headers.items():
            if str(k).lower() == target_low and v:
                return str(v).strip()
    except Exception:
        return ""
    return ""


def _validate_iap_audience(aud_claim: str) -> Tuple[bool, str]:
    """Verify the Cloud IAP JWT aud claim belongs to this GCP project."""
    aud = str(aud_claim or "").strip()
    if not aud:
        return False, "Missing audience ('aud') claim in Cloud IAP JWT."
    if not PROJECT_NUMBER:
        return False, "Missing GCP_PROJECT_NUMBER for Cloud IAP audience verification."

    if IAP_BACKEND_SERVICE_ID:
        if not IAP_BACKEND_SERVICE_ID.isdigit():
            return False, "Configured IAP_BACKEND_SERVICE_ID is not numeric."
        expected = f"/projects/{PROJECT_NUMBER}/global/backendServices/{IAP_BACKEND_SERVICE_ID}"
        if aud != expected:
            return False, "Cloud IAP JWT audience does not match the configured backend service."
        return True, aud

    prefix = f"/projects/{PROJECT_NUMBER}/global/backendServices/"
    suffix = aud[len(prefix):] if aud.startswith(prefix) else ""
    if not suffix or not suffix.isdigit():
        return False, "Cloud IAP JWT audience does not match this GCP project number."
    return True, aud


def _get_iap_public_keys(force_refresh: bool = False) -> Dict[str, Any]:
    """Fetch and cache Google Cloud IAP ES256 public keys (1h TTL)."""
    with _IAP_CERTS_LOCK:
        now_ts = time.time()
        cached = _IAP_CERTS_CACHE.get("certs")
        has_cached = isinstance(cached, dict) and bool(cached)
        if (
            not force_refresh
            and has_cached
            and now_ts < float(_IAP_CERTS_CACHE.get("expires_at", 0.0))
        ):
            return cached
        if (
            force_refresh
            and has_cached
            and (now_ts - float(_IAP_CERTS_CACHE.get("last_refresh_at", 0.0)))
            < _IAP_FORCE_REFRESH_COOLDOWN_SECONDS
        ):
            return cached

        try:
            req = google.auth.transport.requests.Request()
            resp = req(url=IAP_CERTS_URL, method="GET", timeout=10)
            if resp.status != 200:
                raise RuntimeError(f"IAP public key fetch failed (HTTP {resp.status})")
            payload = (
                resp.data.decode("utf-8")
                if isinstance(resp.data, bytes)
                else str(resp.data)
            )
            certs = json.loads(payload)
            if not isinstance(certs, dict) or not certs:
                raise ValueError("Invalid Cloud IAP public key map.")
            _IAP_CERTS_CACHE["certs"] = certs
            _IAP_CERTS_CACHE["expires_at"] = now_ts + _IAP_CERTS_TTL_SECONDS
            _IAP_CERTS_CACHE["last_refresh_at"] = now_ts
            return certs
        except Exception as exc:
            if has_cached:
                logger.warning("Cloud IAP key refresh failed (%s); reusing cache.", exc)
                return cached
            raise


def verify_iap_jwt_assertion(
    jwt_assertion: str,
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """Cryptographically verify X-Goog-IAP-JWT-Assertion (hardcoded ES256)."""
    cleaned_jwt = (jwt_assertion or "").strip()
    if not cleaned_jwt:
        return False, "Missing X-Goog-IAP-JWT-Assertion header.", None

    expected_aud: Optional[str] = None
    if PROJECT_NUMBER and IAP_BACKEND_SERVICE_ID and IAP_BACKEND_SERVICE_ID.isdigit():
        expected_aud = (
            f"/projects/{PROJECT_NUMBER}/global/backendServices/{IAP_BACKEND_SERVICE_ID}"
        )

    try:
        header = google_jwt.decode_header(cleaned_jwt)
        if str(header.get("alg", "")).strip() != IAP_EXPECTED_ALG:
            return False, "Unsupported Cloud IAP JWT signature algorithm.", None
        kid = str(header.get("kid", "")).strip()
        certs = _get_iap_public_keys(force_refresh=False)
        if kid and kid not in certs:
            certs = _get_iap_public_keys(force_refresh=True)
        claims = google_jwt.decode(
            cleaned_jwt,
            certs=certs,
            verify=True,
            audience=expected_aud,
            clock_skew_in_seconds=IAP_CLOCK_SKEW_SECONDS,
        )
    except Exception as exc:
        logger.warning("Cloud IAP JWT verification failed: %s", exc)
        return False, "Invalid or expired Cloud IAP identity signature.", None

    if "exp" not in claims:
        return False, "Missing expiration ('exp') claim in Cloud IAP JWT.", None

    if str(claims.get("iss", "")).strip() != IAP_EXPECTED_ISSUER:
        return False, "Unexpected Cloud IAP token issuer.", None

    aud_ok, aud_msg = _validate_iap_audience(str(claims.get("aud", "")))
    if not aud_ok:
        return False, aud_msg, None

    raw_email = str(claims.get("email", "")).strip()
    ok_email, email_or_err = validate_user_email(raw_email)
    if not ok_email:
        return False, email_or_err, None

    now_ts = int(time.time())
    return (
        True,
        "Authenticated via Google Cloud IAP.",
        {
            "email": email_or_err,
            "sub": str(claims.get("sub", "")),
            "auth_method": "Google Cloud IAP",
            "jwt_sha256": hashlib.sha256(cleaned_jwt.encode("utf-8")).hexdigest(),
            "authenticated_at": now_ts,
            "exp": now_ts + SESSION_TTL_SECONDS,
        },
    )


def get_authenticated_user() -> Optional[str]:
    """Return the verified user email (IAP JWT, Cloud Run IAM proxy, or local dev)."""
    now_ts = time.time()
    jwt_assertion = _get_header_case_insensitive("X-Goog-IAP-JWT-Assertion")

    auth_info = st.session_state.get("auth_user")
    if auth_info and isinstance(auth_info, dict) and now_ts < auth_info.get("exp", 0):
        current_digest = (
            hashlib.sha256(jwt_assertion.encode("utf-8")).hexdigest()
            if jwt_assertion
            else ""
        )
        cached_digest = str(auth_info.get("jwt_sha256", ""))
        if not current_digest or current_digest == cached_digest:
            ok, cleaned = validate_user_email(auth_info.get("email", ""))
            if ok:
                return cleaned
        st.session_state.pop("auth_user", None)

    if jwt_assertion:
        ok, _, user_obj = verify_iap_jwt_assertion(jwt_assertion)
        if ok and user_obj:
            st.session_state.auth_user = user_obj
            return str(user_obj["email"])

    if AUTH_MODE == "cloud_run_iam":
        # Cloud Run enforces roles/run.invoker at the platform boundary before
        # forwarding requests (for example via gcloud run services proxy).
        return "cloud-run-iam-user@gcp.local"

    if not is_iap_required():
        domain = ALLOWED_DOMAIN or "example.com"
        return f"local-dev@{domain}"

    return None


def require_bq_principal() -> str:
    """Fail-closed gate executed before any BigQuery query."""
    user_email = get_authenticated_user()
    if not user_email:
        raise PermissionError("Authentication is required to query BigQuery.")
    return user_email


def _get_scorecard_editor_allowlist() -> Set[str]:
    raw = os.environ.get("SCORECARD_AUTHORIZED_EDITORS", "").strip()
    if not raw:
        return set()
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def can_manage_scorecards(user_email: Optional[str] = None) -> bool:
    """Return True when the active principal is authorized to manage AI Scorecards."""
    resolved = user_email if user_email is not None else get_authenticated_user()
    if not resolved:
        return False
    allowlist = _get_scorecard_editor_allowlist()
    if not allowlist:
        return True
    return resolved.lower() in allowlist


def require_scorecard_editor() -> str:
    """Fail-closed authorization gate before any Scorecard DML write."""
    principal = require_bq_principal()
    if not can_manage_scorecards(principal):
        raise PermissionError(
            "Your account is not in SCORECARD_AUTHORIZED_EDITORS for Scorecard mutations."
        )
    return principal


def enforce_authentication(logo_html: str = "") -> str:
    """Enforce authentication before rendering dashboard pages."""
    user_email = get_authenticated_user()
    if user_email:
        return user_email

    escaped_title = html.escape(APP_TITLE)
    escaped_project = html.escape(PROJECT_ID)
    domain_hint = (
        f" using an authorized <code>@{html.escape(ALLOWED_DOMAIN)}</code> account"
        if ALLOWED_DOMAIN
        else ""
    )
    st.markdown(
        f"""
        <div class="brand" style="margin-bottom: 1rem;">
            <span class="brand-logos">{logo_html}</span>
            <span class="brand-name">{escaped_title}</span>
        </div>
        <div class="table-card" style="max-width:620px; margin:2.5rem auto 1.25rem; padding:2rem;">
            <div style="display:flex;align-items:center;gap:10px;margin-bottom:0.75rem;">
                <span class="badge badge-blue">GOOGLE CLOUD IAP</span>
                <span class="badge badge-red">ACCESS RESTRICTED</span>
            </div>
            <h2 style="margin:0 0 0.5rem 0;font-size:1.25rem;font-weight:700;color:var(--text);">
                Identity-Aware Proxy Authentication Required
            </h2>
            <p style="margin:0;font-size:0.86rem;color:var(--text-muted);line-height:1.6;">
                Direct unauthenticated access is disabled. Access
                <strong>{escaped_title}</strong> (<code>{escaped_project}</code>)
                through the HTTPS Load Balancer URL{domain_hint}.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.stop()
    return ""
