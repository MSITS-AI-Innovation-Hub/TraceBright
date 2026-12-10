"""The web page on AWS Amplify Hosting: build it against the API's address, zip dist/, and publish it by hand
(no Git connection): create-app, create-branch, create-deployment, upload the zip, start-deployment.

Used by deploy.py (publish) and teardown.py (delete). Running publish again with an unchanged page does nothing.
"""
import hashlib
import io
import os
import subprocess
import time
import urllib.request
import zipfile
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
BRANCH = "main"
FIXED_TIME = (2026, 1, 1, 0, 0, 0)


def build_page(api_url: str, web_dir: Path = WEB_DIR) -> Path:
    """`npm run build` with VITE_API_URL set. Returns the dist folder."""
    if not (web_dir / "node_modules").is_dir():
        subprocess.run(["npm", "ci"], cwd=web_dir, check=True, capture_output=True)
    env = {**os.environ, "VITE_API_URL": api_url.rstrip("/")}
    env.pop("VITE_USE_SAMPLES", None)
    done = subprocess.run(["npm", "run", "build"], cwd=web_dir, env=env, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(f"the web page did not build:\n{done.stdout[-2000:]}\n{done.stderr[-2000:]}")
    return web_dir / "dist"


def zip_folder(folder: Path) -> tuple[bytes, str]:
    """The folder's files at the root of a zip, built the same way every time, and a short hash of it."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            info = zipfile.ZipInfo(path.relative_to(folder).as_posix(), FIXED_TIME)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())
    data = buffer.getvalue()
    return data, hashlib.sha256(data).hexdigest()[:16]


def find_app(amplify, name: str) -> dict | None:
    token = None
    while True:
        page = amplify.list_apps(**({"nextToken": token} if token else {}))
        for app in page["apps"]:
            if app["name"] == name:
                return app
        token = page.get("nextToken")
        if not token:
            return None


def ensure_app(amplify, name: str, tags: dict) -> tuple[dict, str]:
    app = find_app(amplify, name)
    if app:
        return app, "unchanged"
    app = amplify.create_app(name=name, platform="WEB", tags=tags,
                             description="TraceBright web page, published by infra/deploy.py")["app"]
    return app, "created"


def ensure_branch(amplify, app_id: str) -> str:
    try:
        amplify.get_branch(appId=app_id, branchName=BRANCH)
        return "unchanged"
    except amplify.exceptions.NotFoundException:
        amplify.create_branch(appId=app_id, branchName=BRANCH, stage="PRODUCTION")
        return "created"


# How long a browser may keep the page's files. Files under /assets/ carry a hash of their content in their name,
# so a browser keeps them for a year and never asks again; the page itself is always asked for, so a new
# publication shows at once.
HEADERS = """customHeaders:
  - pattern: '/assets/*'
    headers:
      - key: 'Cache-Control'
        value: 'public, max-age=31536000, immutable'
  - pattern: '/index.html'
    headers:
      - key: 'Cache-Control'
        value: 'no-cache'
  - pattern: '/'
    headers:
      - key: 'Cache-Control'
        value: 'no-cache'
"""


def ensure_headers(amplify, app: dict) -> str:
    if (app.get("customHeaders") or "").strip() == HEADERS.strip():
        return "unchanged"
    amplify.update_app(appId=app["appId"], customHeaders=HEADERS)
    return "set"


def deployed_hash(amplify, app: dict) -> str | None:
    """The hash of the page last published, if that deployment succeeded (kept as the app's PageHash tag)."""
    jobs = amplify.list_jobs(appId=app["appId"], branchName=BRANCH, maxResults=1)["jobSummaries"]
    if not jobs or jobs[0]["status"] != "SUCCEED":
        return None
    return amplify.list_tags_for_resource(resourceArn=app["appArn"]).get("tags", {}).get("PageHash")


def upload(url: str, data: bytes) -> None:
    request = urllib.request.Request(url, data=data, method="PUT", headers={"Content-Type": "application/zip"})
    with urllib.request.urlopen(request, timeout=120) as answer:
        answer.read()


def publish(session, name: str, tags: dict, api_url: str, say) -> str:
    """Build and publish the page. Returns its web address."""
    amplify = session.client("amplify")
    app, state = ensure_app(amplify, name, tags)
    say(f"web app {name}", state)
    say(f"web branch {BRANCH}", ensure_branch(amplify, app["appId"]))
    say("web cache headers", ensure_headers(amplify, app))
    data, page_hash = zip_folder(build_page(api_url))
    address = f"https://{BRANCH}.{app['defaultDomain']}"
    if deployed_hash(amplify, app) == page_hash:
        say(f"web page {page_hash}", "unchanged")
        return address
    created = amplify.create_deployment(appId=app["appId"], branchName=BRANCH)
    upload(created["zipUploadUrl"], data)
    job_id = created["jobId"]
    amplify.start_deployment(appId=app["appId"], branchName=BRANCH, jobId=job_id)
    end = time.time() + 600
    while time.time() < end:
        status = amplify.get_job(appId=app["appId"], branchName=BRANCH, jobId=job_id)["job"]["summary"]["status"]
        if status == "SUCCEED":
            break
        if status in ("FAILED", "CANCELLED"):
            raise RuntimeError(f"the web page deployment {job_id} ended {status}")
        time.sleep(3)
    else:
        raise TimeoutError("the web page deployment did not finish in 10 minutes")
    say(f"web page {page_hash}", f"published ({len(data) / 1e3:.0f} kB)")
    amplify.tag_resource(resourceArn=app["appArn"], tags={"PageHash": page_hash})
    return address


def delete(session, name: str, say) -> bool:
    amplify = session.client("amplify")
    app = find_app(amplify, name)
    if not app:
        say(f"web app {name}", "not there")
        return True
    amplify.delete_app(appId=app["appId"])
    say(f"web app {name}", "deleted")
    return True
