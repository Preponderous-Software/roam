import os
import shutil
import subprocess
from pathlib import Path

import pytest

# The browser integration scripts share tests/integration/roamBrowser.js. A
# page.evaluate that never settles must end the script with a message, not hold
# a CI runner for hours (#667). Playwright is replaced by a stub, so no browser
# is needed.

HELPERS = Path(__file__).resolve().parents[1] / "integration" / "roamBrowser.js"


def _runWithStubPlaywright(tmp_path, script, timeoutMs):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    stub = tmp_path / "playwright"
    stub.mkdir()
    (stub / "index.js").write_text(
        "exports.chromium = { launch: async () => ({}) };\n", encoding="utf-8"
    )
    prelude = f"const helpers = require({str(HELPERS)!r});\n"
    env = dict(os.environ, NODE_PATH=str(tmp_path), ROAM_TEST_TIMEOUT_MS=str(timeoutMs))
    return subprocess.run(
        [node, "-e", prelude + script],
        capture_output=True,
        text=True,
        env=env,
        timeout=20,
    )


def test_a_helper_that_never_settles_fails_and_is_named(tmp_path):
    # The interval stands in for the live browser connection that keeps node up.
    result = _runWithStubPlaywright(
        tmp_path,
        """
        setInterval(() => {}, 1000);
        const page = { evaluate: () => new Promise(() => {}) };
        helpers.launch().then(() => helpers.seedIDB(page, {}));
        """,
        300,
    )

    assert result.returncode == 1
    assert "FAIL: still running after 0.3 s" in result.stderr
    assert "last helper: seedIDB (running)" in result.stderr


def test_a_hang_outside_a_helper_names_the_last_one_that_finished(tmp_path):
    result = _runWithStubPlaywright(
        tmp_path,
        """
        setInterval(() => {}, 1000);
        const page = { evaluate: async () => ({}) };
        helpers.launch().then(() => helpers.readIDB(page));
        """,
        300,
    )

    assert result.returncode == 1
    assert "last helper: readIDB (finished)" in result.stderr


def test_a_script_that_finishes_is_not_held_open_by_the_watchdog(tmp_path):
    result = _runWithStubPlaywright(
        tmp_path,
        """
        const page = { evaluate: async () => ({ a: 1 }) };
        helpers.launch()
            .then(() => helpers.readIDB(page))
            .then((r) => console.log(JSON.stringify(r)));
        """,
        600000,
    )

    assert result.returncode == 0
    assert result.stdout.strip() == '{"a":1}'
    assert "FAIL" not in result.stderr
