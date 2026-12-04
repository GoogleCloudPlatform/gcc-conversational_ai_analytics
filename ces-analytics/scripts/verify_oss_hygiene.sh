#!/usr/bin/env bash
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

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

echo "=== CES Analytics Suite — Open-Source Hygiene & Quality Gate ==="
echo "Root: ${ROOT_DIR}"

FAILURES=0

# 1. Hardcoded Credentials / Internal Identifier Leak Check
echo ""
echo "[1/5] Checking for hardcoded secrets, private keys, or placeholder leaks..."
SECRET_REGEX="BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY|ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{35}"
if grep -rnE "${SECRET_REGEX}" "${ROOT_DIR}" \
  --exclude="verify_oss_hygiene.sh" \
  --exclude-dir=".terraform" \
  --exclude-dir=".venv" \
  --exclude-dir="__pycache__" \
  --exclude-dir=".pytest_cache" \
  --exclude-dir="node_modules"; then
  echo "FAIL: Potential hardcoded credentials or private keys detected above."
  FAILURES=$((FAILURES + 1))
else
  echo "PASS: Zero hardcoded secrets or private keys found."
fi

# 2. Apache 2.0 License Header Check
echo ""
echo "[2/5] Checking Apache 2.0 license headers across code files..."
MISSING_LICENSE=0
while IFS= read -r file; do
  if ! head -n 20 "${file}" | grep -q "Licensed under the Apache License, Version 2.0"; then
    echo "  Missing Apache 2.0 header: ${file}"
    MISSING_LICENSE=$((MISSING_LICENSE + 1))
  fi
done < <(find "${ROOT_DIR}" -type f \
  \( -name "*.tf" -o -name "*.py" -o -name "*.sh" -o -name "*.js" -o -name "*.sqlx" \) \
  -not -path "*/.terraform/*" \
  -not -path "*/.venv/*" \
  -not -path "*/__pycache__/*" \
  -not -path "*/node_modules/*")

if [ "${MISSING_LICENSE}" -gt 0 ]; then
  echo "FAIL: ${MISSING_LICENSE} file(s) missing Apache 2.0 license header."
  FAILURES=$((FAILURES + 1))
else
  echo "PASS: All Terraform, Python, Shell, JS, and SQLX files carry Apache 2.0 headers."
fi

# 3. Zero-Emoji Enterprise UI Check (Streamlit app files)
echo ""
echo "[3/5] Checking Streamlit app for emojis / pictographs..."
if python3 - "${ROOT_DIR}/apps/streamlit-reporting" <<'PY'
import pathlib, re, sys
root = pathlib.Path(sys.argv[1])
if not root.exists():
    sys.exit(0)
# Unicode ranges for emojis/pictographs
emoji_re = re.compile(r"[\U0001F300-\U0001FAFF\U00002600-\U000027BF]")
hits = []
for p in sorted(root.rglob("*.py")):
    text = p.read_text(encoding="utf-8")
    for idx, line in enumerate(text.splitlines(), 1):
        m = emoji_re.search(line)
        if m:
            hits.append(f"{p}:{idx}: {m.group(0)!r}")
if hits:
    print("\n".join(hits))
    sys.exit(1)
PY
then
  echo "PASS: Zero emojis found in Streamlit reporting application."
else
  echo "FAIL: Emoji/pictograph characters detected in Streamlit app."
  FAILURES=$((FAILURES + 1))
fi

# 4. Python 3.11 Compatibility Compilation Check
echo ""
echo "[4/5] Compiling all Python files with Python 3.11..."
PY_BIN="python3.11"
if ! command -v "${PY_BIN}" >/dev/null 2>&1; then
  PY_BIN="python3"
  echo "  Warning: python3.11 not found; falling back to $(${PY_BIN} --version)"
fi
PY_FILES=()
while IFS= read -r f; do
  PY_FILES+=("${f}")
done < <(find "${ROOT_DIR}" -type f -name "*.py" \
  -not -path "*/.venv/*" \
  -not -path "*/__pycache__/*")

if [ "${#PY_FILES[@]}" -gt 0 ]; then
  if "${PY_BIN}" -m py_compile "${PY_FILES[@]}"; then
    echo "PASS: Compiled ${#PY_FILES[@]} Python files with ${PY_BIN}."
  else
    echo "FAIL: Python compilation failed."
    FAILURES=$((FAILURES + 1))
  fi
fi

# 5. Terraform Formatting Check
echo ""
echo "[5/5] Checking Terraform formatting..."
if command -v terraform >/dev/null 2>&1; then
  if terraform fmt -check -recursive "${ROOT_DIR}"; then
    echo "PASS: All Terraform files are cleanly formatted."
  else
    echo "FAIL: Run 'terraform fmt -recursive ${ROOT_DIR}' to fix formatting."
    FAILURES=$((FAILURES + 1))
  fi
else
  echo "SKIP: terraform CLI not installed."
fi

echo ""
if [ "${FAILURES}" -gt 0 ]; then
  echo "=== FAILED with ${FAILURES} check failure(s) ==="
  exit 1
fi
echo "=== ALL HYGIENE CHECKS PASSED ==="
