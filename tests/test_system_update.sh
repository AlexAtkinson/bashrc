#!/usr/bin/env bash
set -euo pipefail

# shellcheck source=/dev/null
source "$(dirname "${BASH_SOURCE[0]}")/../.bashrc.d/02-system.sh"
test_dir=$(mktemp -d)
trap 'rm -f "$test_dir/output" "$test_dir/ran" "$test_dir/git-called" "$test_dir/workstation_setup/setup.sh" "$test_dir/workstation_setup/.git"; rmdir "$test_dir/workstation_setup" "$test_dir" 2>/dev/null || true' EXIT
export GIT_USERDIR="$test_dir"
export TEST_DIR="$test_dir"
et() { :; }
git() { : > "$test_dir/git-called"; return 1; }

if __system_update 2>"$test_dir/output"; then
  echo "Missing checkout should fail" >&2
  exit 1
fi
grep -q 'not cloned' "$test_dir/output"
[[ ! -e "$test_dir/git-called" && ! -e "$test_dir/workstation_setup" ]]

mkdir "$test_dir/workstation_setup"
: > "$test_dir/workstation_setup/.git"
if __system_update 2>"$test_dir/output"; then
  echo "Missing setup script should fail" >&2
  exit 1
fi
grep -q 'missing or not executable' "$test_dir/output"

cat > "$test_dir/workstation_setup/setup.sh" <<'EOF'
#!/usr/bin/env bash
pwd > "$TEST_DIR/ran"
exit "${TEST_EXIT:-0}"
EOF
chmod +x "$test_dir/workstation_setup/setup.sh"
original_dir=$PWD
__system_update
[[ "$(< "$test_dir/ran")" == "$test_dir/workstation_setup" && "$PWD" == "$original_dir" ]]
[[ ! -e "$test_dir/git-called" ]]

export TEST_EXIT=42
status=0
__system_update || status=$?
[[ $status == 42 && "$PWD" == "$original_dir" ]]
echo "System update tests passed."
