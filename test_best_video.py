"""
Automated end-to-end tester for the 'Best Video' download flow.

Tests the full lifecycle in a real Chromium browser via Playwright:
  1. Opens the home page and verifies the URL input and 'Best Video' button.
  2. Enters the fixed YouTube URL and clicks 'Best Video'.
  3. Verifies POST /initiate_download/ returns a valid task_id.
  4. Tracks all progress stages (PENDING -> PROGRESS -> SUCCESS) in both API and UI.
  5. Waits for the browser file download from /download_ready/<task_id>/ and
     verifies the video file exists on disk with non-zero size.

Usage:
  python test_best_video.py
  python test_best_video.py --headed
  python test_best_video.py --no-start --base-url http://127.0.0.1:8000
"""

import argparse
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE_DIR = Path(__file__).resolve().parent
FIXED_VIDEO_URL = "https://www.youtube.com/watch?v=1zl1L0oWVoU"
DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_OUTPUT_DIR = BASE_DIR / "test-downloads"


def is_port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def is_server_healthy(base_url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/health/", timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def wait_until(predicate, timeout: float, interval: float = 0.5, description: str = "condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    raise TimeoutError(f"Timed out waiting for {description} after {timeout}s")


def terminate_process_tree(proc: subprocess.Popen):
    if proc.poll() is not None:
        return
    try:
        if sys.platform == "win32":
            subprocess.call(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            proc.terminate()
            proc.wait(timeout=5)
    except Exception:
        pass


def start_missing_services(
    started: list[tuple[str, subprocess.Popen]],
    base_url: str,
    log_dir: Path,
    verbose: bool = False,
    skip_redis: bool = False,
    worker_hostname: str | None = None,
):
    env = os.environ.copy()
    env["DJANGO_SETTINGS_MODULE"] = "ytdl.settings-dev"
    env["PYTHONUNBUFFERED"] = "1"
    log_dir.mkdir(parents=True, exist_ok=True)
    parsed = urllib.parse.urlparse(base_url)
    port = parsed.port or 8000

    # 1. Redis (WSL Debian) - always keep a WSL session alive so WSL doesn't auto-shutdown mid-test
    if not skip_redis:
        print("[setup] Ensuring Redis (WSL Debian) is running and kept alive...")
        redis_proc = subprocess.Popen(
            [
                "wsl",
                "-d",
                "debian",
                "bash",
                "-c",
                "redis-cli ping >/dev/null 2>&1 || redis-server --daemonize yes; exec sleep infinity",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=str(BASE_DIR),
        )
        started.append(("Redis (WSL)", redis_proc))
        wait_until(lambda: is_port_open("127.0.0.1", 6379), timeout=25, description="Redis on port 6379")
        print("[setup] Redis ready.")
    else:
        print("[setup] Using existing Redis on port 6379.")

    # 2. Django + Celery Worker (started if Django is not already up)
    if not is_server_healthy(base_url):
        celery_log_path = log_dir / "celery.log"
        django_log_path = log_dir / "django.log"
        celery_log_file = open(celery_log_path, "wb")
        django_log_file = open(django_log_path, "wb")

        print("[setup] Starting Celery Worker...")
        celery_cmd = [sys.executable, "-u", "-m", "celery", "-A", "ytdl", "worker", "--pool=solo", "-l", "info"]
        if worker_hostname:
            celery_cmd.extend(["-n", worker_hostname])
        celery_proc = subprocess.Popen(
            celery_cmd,
            stdin=subprocess.DEVNULL,
            stdout=celery_log_file,
            stderr=subprocess.STDOUT,
            cwd=str(BASE_DIR),
            env=env,
        )
        started.append(("Celery Worker", celery_proc))

        print(f"[setup] Starting Django dev server on 127.0.0.1:{port}...")
        django_proc = subprocess.Popen(
            [sys.executable, "-u", "manage.py", "runserver", f"127.0.0.1:{port}", "--settings=ytdl.settings-dev", "--noreload"],
            stdin=subprocess.DEVNULL,
            stdout=django_log_file,
            stderr=subprocess.STDOUT,
            cwd=str(BASE_DIR),
            env=env,
        )
        started.append(("Django Server", django_proc))

        wait_until(lambda: is_server_healthy(base_url), timeout=30, description=f"Django at {base_url}/health/")
        wait_until(
            lambda: celery_log_path.exists() and "ready." in celery_log_path.read_text(encoding="utf-8", errors="ignore"),
            timeout=30,
            description="Celery Worker ready",
        )
        print("[setup] Django and Celery Worker ready.")
    else:
        print(f"[setup] Django server already running at {base_url}.")


def run_best_video_test(
    base_url: str = DEFAULT_BASE_URL,
    video_url: str = FIXED_VIDEO_URL,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    headed: bool = False,
    timeout_seconds: int = 180,
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    observed_states: list[str] = []
    observed_statuses: list[str] = []
    task_id_holder: dict[str, str | None] = {"id": None}
    failure_holder: dict[str, str | None] = {"error": None}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not headed)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()

        def on_response(response):
            url = response.url
            if "/initiate_download/" in url:
                try:
                    data = response.json()
                    if response.status != 200 or "task_id" not in data:
                        failure_holder["error"] = (
                            f"/initiate_download/ returned {response.status}: {data}"
                        )
                    else:
                        task_id_holder["id"] = data["task_id"]
                        print(f"[stage 3] Task initiated: task_id={data['task_id']}")
                except Exception as exc:
                    failure_holder["error"] = f"Failed to parse /initiate_download/ response: {exc}"
            elif "/task_status/" in url:
                try:
                    data = response.json()
                    state = data.get("state")
                    status = data.get("status", "")
                    percent = data.get("percent", 0)
                    if state and (not observed_states or observed_states[-1] != state):
                        observed_states.append(state)
                        print(f"[stage 4] Task state -> {state}")
                    if status and (not observed_statuses or observed_statuses[-1] != status):
                        observed_statuses.append(status)
                        print(f"[stage 4] Progress ({round(float(percent), 1)}%): {status}")
                    if state == "FAILURE":
                        failure_holder["error"] = data.get("error", "Unknown Celery task failure")
                except Exception:
                    pass

        page.on("response", on_response)

        # Stage 1: Open home page
        print(f"[stage 1] Opening {base_url} ...")
        page.goto(base_url, wait_until="networkidle", timeout=30000)

        url_input = page.locator("#yt_link")
        best_video_btn = page.locator('button[type="submit"][name="action"][value="video"]')
        url_input.wait_for(state="visible", timeout=10000)
        best_video_btn.wait_for(state="visible", timeout=10000)
        assert "Best Video" in best_video_btn.inner_text(), "Best Video button text mismatch"
        print("[stage 1] Home page loaded, input and 'Best Video' button verified.")

        # Stage 2: Fill fixed URL and click 'Best Video'
        print(f"[stage 2] Filling URL: {video_url}")
        url_input.fill(video_url)

        print("[stage 2] Clicking 'Best Video' button and waiting for download...")
        with page.expect_download(timeout=timeout_seconds * 1000) as download_info:
            best_video_btn.click()

            # Wait for progress container to activate or error to occur
            deadline = time.time() + timeout_seconds
            progress_active_seen = False
            while time.time() < deadline:
                if failure_holder["error"]:
                    raise RuntimeError(f"Download failed: {failure_holder['error']}")

                # Check if UI alert modal popped up with an error
                alert_modal = page.locator("#alert-modal.active, #alert-modal[style*='flex']")
                if alert_modal.count() > 0 and alert_modal.first.is_visible():
                    modal_text = alert_modal.first.inner_text().strip()
                    raise RuntimeError(f"UI error modal appeared: {modal_text}")

                if not progress_active_seen:
                    if page.locator("#dl-progress-container.active").count() > 0:
                        progress_active_seen = True
                        print("[stage 4] Progress UI container became active.")

                if "SUCCESS" in observed_states:
                    break
                page.wait_for_timeout(500)

            if failure_holder["error"]:
                raise RuntimeError(f"Download failed: {failure_holder['error']}")
            if "SUCCESS" not in observed_states:
                raise TimeoutError(
                    f"Task did not reach SUCCESS within {timeout_seconds}s "
                    f"(observed states: {observed_states}, last statuses: {observed_statuses[-3:]})"
                )

        download = download_info.value
        suggested_name = download.suggested_filename or "downloaded_video.mp4"
        dest_path = output_dir / suggested_name
        download.save_as(str(dest_path))
        print(f"[stage 5] Browser download completed: {dest_path}")

        browser.close()

    # Validate stages and file on disk
    assert task_id_holder["id"], "No task_id was returned by /initiate_download/"
    assert "SUCCESS" in observed_states, f"Task did not reach SUCCESS state (observed: {observed_states})"
    assert dest_path.exists(), f"Downloaded file does not exist at {dest_path}"
    file_size = dest_path.stat().st_size
    assert file_size > 0, f"Downloaded file is empty (0 bytes): {dest_path}"

    size_mb = file_size / (1024 * 1024)
    print("\n" + "=" * 60)
    print("  ALL STAGES PASSED!")
    print(f"  Video URL   : {video_url}")
    print(f"  Task ID     : {task_id_holder['id']}")
    print(f"  States      : {' -> '.join(observed_states)}")
    print(f"  Saved File  : {dest_path}")
    print(f"  File Size   : {file_size:,} bytes ({size_mb:.2f} MB)")
    print("=" * 60)
    return dest_path


def main():
    parser = argparse.ArgumentParser(description="Automated E2E tester for YTDL 'Best Video' download flow.")
    parser.add_argument("--url", default=FIXED_VIDEO_URL, help="YouTube URL to test")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Base URL of the running YTDL server")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="Directory to save downloaded video")
    parser.add_argument("--headed", action="store_true", help="Run Chromium in visible (non-headless) mode")
    parser.add_argument("--no-start", action="store_true", help="Do not auto-start Redis/Celery/Django")
    parser.add_argument(
        "--isolated",
        action="store_true",
        help="Skip Redis management and start an isolated ephemeral worker (for Celery Beat runs)",
    )
    parser.add_argument("--verbose", action="store_true", help="Stream Django and Celery logs to stdout")
    parser.add_argument("--timeout", type=int, default=180, help="Max seconds to wait for download completion")
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    started_procs: list[tuple[str, subprocess.Popen]] = []
    try:
        if not args.no_start:
            start_missing_services(
                started_procs,
                args.base_url,
                log_dir=output_dir / "logs",
                verbose=args.verbose,
                skip_redis=args.isolated,
                worker_hostname="best_video_test@%h" if args.isolated else None,
            )

        run_best_video_test(
            base_url=args.base_url,
            video_url=args.url,
            output_dir=output_dir,
            headed=args.headed,
            timeout_seconds=args.timeout,
        )
    finally:
        if started_procs:
            print("[cleanup] Stopping auto-started services...")
            for name, proc in reversed(started_procs):
                print(f"[cleanup] Stopping {name}...")
                terminate_process_tree(proc)


if __name__ == "__main__":
    main()
