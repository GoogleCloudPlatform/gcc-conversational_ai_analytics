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

"""Customer-extensible in-flight decoration hook for cxas-log-router.

Modify `custom_enricher` to attach organization-specific metadata, custom
correlation tags, channel normalization, or business attributes to each CES/CXAS
log entry before it is forwarded to BigQuery.

The router executes this hook fail-open: any unhandled exception is logged
without dropping the underlying conversation log entry.
"""

from typing import Any, Dict, Tuple


def custom_enricher(
    payload: Dict[str, Any],
    session_state: Dict[str, Any],
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Optionally enrich a CES/CXAS log payload in flight.

    Args:
        payload: Decoded Cloud Logging JSON dictionary for the current turn.
            Mutate or add top-level keys (for example, `payload["custom_tags"]`)
            to persist custom attributes into `ces_exports.cxas_logs.data`.
        session_state: Read-only snapshot of the Firestore `session_mappings`
            document for this `session_id` (empty dict if unavailable).

    Returns:
        A 2-tuple of `(enriched_payload, firestore_state_updates)`:
          - `enriched_payload`: The payload dictionary to forward downstream.
          - `firestore_state_updates`: Optional dictionary of key-value pairs to
            merge back into the session's Firestore document (24h TTL). Return
            `{}` if no cross-turn state persistence is needed.

    Example:
        # Promote a custom session variable to a top-level JSON field:
        # vars_map = _extract_my_var(payload)
        # if vars_map:
        #     payload["custom_segment"] = vars_map
        #     return payload, {"custom_segment": vars_map}
    """
    return payload, {}
