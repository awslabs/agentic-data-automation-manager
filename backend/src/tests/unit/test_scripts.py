#  Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
#  SPDX-License-Identifier: Apache-2.0

"""install_cdk.sh's dangerous step, run for real: it sources the deploy.env it writes."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]


def test_a_typed_deploy_setting_is_kept_as_data(tmp_path):
    """install_cdk.sh appends what it asked for to deploy.env and sources the file next run.
    A value with a space, a semicolon or a $(...) must come back as typed and run nothing."""
    line = next(ln.strip() for ln in (ROOT / "install_cdk.sh").read_text().splitlines()
                if ln.strip().startswith("printf '%s=%q") and "DEPLOY_ENV" in ln)
    env_file, marker = tmp_path / "deploy.env", tmp_path / "ran"
    typed = f"subnet-a, subnet-b; touch {marker} $(touch {marker})"
    script = f'DEPLOY_ENV={env_file}; v=PRIVATE_SUBNET_IDS; value="$1"; {line}\n' \
             f'set -a; source {env_file}; set +a; printf %s "$PRIVATE_SUBNET_IDS"'
    result = subprocess.run(["bash", "-c", script, "bash", typed], capture_output=True, text=True, check=True)
    assert result.stdout == typed
    assert not marker.exists()


def _requirements(path: Path) -> list[str]:
    return [line.split("#", 1)[0].strip() for line in path.read_text().splitlines()
            if line.split("#", 1)[0].strip()]


def test_the_cdk_app_is_installed_only_from_the_hashed_lock():
    """What a deploy runs with its credentials comes in at reviewed versions, each file checked by hash (Continuum:
    the CDK app's dependencies came from PyPI on every run with open version ranges)."""
    (install,) = [ln.strip() for ln in (ROOT / "install_cdk.sh").read_text().splitlines()
                  if ln.strip().startswith("uv pip install")]
    assert install.split(" ||")[0] == "uv pip install --quiet --require-hashes -r cdk-requirements.lock", install


def _locked() -> dict[str, tuple[str, list[str]]]:
    """Each package in cdk-requirements.lock, as uv writes it: its pinned version and the hashes of its files."""
    from packaging.utils import canonicalize_name

    locked, name = {}, None
    for line in (ROOT / "cdk-requirements.lock").read_text().splitlines():
        if line and not line[0].isspace() and not line.startswith("#"):
            spec = line.rstrip(" \\").split(";")[0].strip()
            package, version = spec.split("==")
            name = canonicalize_name(package.split("[")[0])
            locked[name] = (version, [])
        elif line.strip().startswith("--hash=sha256:"):
            locked[name][1].append(line.strip().rstrip(" \\"))
    return locked


def test_the_lock_pins_every_cdk_requirement_at_a_version_it_allows_each_with_its_hashes():
    """A requirement changed without regenerating the lock fails here, not as a deploy that installs the old one."""
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name

    locked = _locked()
    assert locked and [n for n, (_, hashes) in locked.items() if not hashes] == []
    for path in (ROOT / "backend" / "requirements.txt", ROOT / "frontend" / "requirements.txt"):
        for line in _requirements(path):
            wanted = Requirement(line)
            version, _ = locked.get(canonicalize_name(wanted.name), (None, []))
            assert version and wanted.specifier.contains(version), (
                f"{path.name} asks for {wanted}; cdk-requirements.lock has {version}")
