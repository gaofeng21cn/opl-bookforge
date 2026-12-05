#!/usr/bin/env bash
set -euo pipefail

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
lane="${1:-default}"
export PYTHONDONTWRITEBYTECODE=1

sdk_dir="${OPL_PYTHON_SDK_ROOT:-${repo_dir}/../one-person-lab/sdks/python-client/src}"
if [[ -d "${sdk_dir}/opl_client" ]]; then
  export PYTHONPATH="${sdk_dir}${PYTHONPATH:+:${PYTHONPATH}}"
fi

run_policy_tests() {
  python3 "${repo_dir}/tests/test_publication_bundle_contract.py"
  python3 "${repo_dir}/tests/test_codex_plugin_marketplace_contract.py"
  python3 "${repo_dir}/tests/test_book_review_contribution.py"
}

run_helper_tests() {
  python3 "${repo_dir}/runtime/native_helpers/bookforge_imagegen_asset.py" --self-test
  python3 "${repo_dir}/tests/test_verify_helpers.py"
  python3 "${repo_dir}/tests/test_imagegen_host_asset_handler.py"
  python3 "${repo_dir}/tests/test_bookforge_canon_and_typst.py"
}

case "${lane}" in
  default|fast)
    run_policy_tests
    ;;
  helpers)
    run_helper_tests
    ;;
  pdf-smoke|pdf)
    python3 "${repo_dir}/tests/test_verify_helpers.py" --pdf-smoke-only
    ;;
  full-local|full|structural)
    run_policy_tests
    run_helper_tests
    ;;
  *)
    echo "Unknown lane: ${lane}" >&2
    exit 1
    ;;
esac
