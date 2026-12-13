"""Exercise source-launcher control flow without installing Qt or Python packages."""
import os
import plistlib
import shutil
import subprocess
from pathlib import Path

import pytest

BUNDLE = Path(__file__).resolve().parents[1] / "EphemeralDaddy.app"
LAUNCHER = BUNDLE / "Contents/MacOS/EphemeralDaddy"


def test_bundle_metadata_and_shell_syntax():
    with (BUNDLE / "Contents/Info.plist").open("rb") as handle:
        info = plistlib.load(handle)
    assert info["CFBundleExecutable"] == LAUNCHER.name
    assert info["CFBundlePackageType"] == "APPL"
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("Bash not installed")
    subprocess.run([bash, "-n", str(LAUNCHER)], check=True)


@pytest.fixture
def mock_launch(tmp_path):
    bash = shutil.which("bash")
    if os.name != "posix" or not bash or not Path("/usr/bin/shasum").exists():
        pytest.skip("Bash and shasum are required")
    root = tmp_path / "Ephemeral Daddy checkout"
    root.mkdir()
    tools = tmp_path / "tools"
    tools.mkdir()
    events = tmp_path / "events"
    fake_home = tmp_path / "home"
    fake_home.mkdir()

    def executable(path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
        path.chmod(0o755)

    executable(tools / "osascript", """script=$(cat)
case "$script" in
    *'set msg to item 1'*)
        printf 'dialog:%s\\n' "$2" >> "$EVENTS"
        printf '%s\\n' "$MOCK_ANSWER"
        ;;
    *) exit 0 ;;
esac
""")
    executable(tools / "open", 'printf "open\\n" >> "$EVENTS"\n')
    executable(tools / "xcode-select", 'exit 1\n')
    fake_python = tools / "python3.11"
    executable(fake_python, """case "$1 $2" in
    '-c import sys; print(sys.version)') echo "3.11.mock" ;;
    '-m venv')
        printf 'create\\n' >> "$EVENTS"
        mkdir -p "$3/bin"
        cp "$0" "$3/bin/python"
        ;;
    '-m pip')
        if [ "$3" = "install" ]; then
            printf 'install\\n' >> "$EVENTS"
            [ "$FAIL_INSTALL" = 0 ] || exit 1
        fi
        ;;
    '-m ephemeraldaddy.gui.bootstrap') printf 'launch\\n' >> "$EVENTS" ;;
esac
""")
    launcher = root / "EphemeralDaddy.app/Contents/MacOS/EphemeralDaddy"
    source = LAUNCHER.read_text(encoding="utf-8")
    # Replace Mac-only programs and Python discovery with test fixtures; the
    # rest of the shell script executes unchanged, including the hash checks.
    for name in ("osascript", "open", "xcode-select"):
        source = source.replace("/usr/bin/" + name, str(tools / name))
    start = source.index("find_python() {")
    end = source.index("\nCREATE_ENV=", start)
    source = source[:start] + 'find_python() { [ -x "$MOCK_PYTHON" ] && printf "%s\\n" "$MOCK_PYTHON"; }\n' + source[end:]
    executable(launcher, source.removeprefix("#!/bin/bash\n"))
    (root / "requirements.txt").write_text("mock-package\n")
    (root / "ephemeraldaddy/gui").mkdir(parents=True)
    (root / "ephemeraldaddy/gui/bootstrap.py").touch()

    def run(answer="Set Up & Launch", fail=False, missing=False):
        events.write_text("")
        env = dict(os.environ, HOME=str(fake_home), EVENTS=str(events),
                   MOCK_PYTHON=str(fake_python) if not missing else "",
                   MOCK_ANSWER=answer, FAIL_INSTALL=str(int(fail)))
        result = subprocess.run([bash, str(launcher)], cwd=tmp_path, env=env,
                                capture_output=True, text=True, timeout=10)
        return result, events.read_text()

    return root, run


def test_first_launch_and_reuse(mock_launch):
    root, run = mock_launch
    result, events = run()
    assert result.returncode == 0
    assert "create\n" in events and "install\n" in events and "launch\n" in events
    assert (root / "venv/.ephemeraldaddy-requirements").is_file()
    result, events = run()
    assert result.returncode == 0
    assert events == "launch\n"
    (root / "requirements.txt").write_text("changed-package\n")
    result, events = run()
    assert result.returncode == 0
    assert "install\n" in events and "create\n" not in events


def test_cancel_missing_python_without_creating_environment(mock_launch):
    root, run = mock_launch
    result, events = run(answer="Quit", missing=True)
    assert result.returncode == 0
    assert "Download Python" in events
    assert not (root / "venv").exists()
    assert "launch\n" not in events


def test_failed_install_is_not_marked_complete(mock_launch):
    root, run = mock_launch
    result, events = run(fail=True)
    assert result.returncode != 0
    assert "install\n" in events and "launch\n" not in events
    assert not (root / "venv/.ephemeraldaddy-requirements").exists()
    result, events = run()
    assert result.returncode == 0
    assert "install\n" in events and "launch\n" in events
    assert "create\n" not in events
