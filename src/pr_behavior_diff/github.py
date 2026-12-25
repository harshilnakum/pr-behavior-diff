import time

import httpx

API_URL = "https://api.github.com"
MARKER = "<!-- pr-behavior-diff -->"
BOT_LOGIN = "github-actions[bot]"
STATUS_CONTEXT = "behavior-diff"
RETRY_CODES = (429, 500, 502, 503, 504)
MAX_WAIT_SECONDS = 30
PAGE_SIZE = 100
MAX_PAGES = 10
MAX_FILE_PAGES = 3


class GitHubError(Exception):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


class GitHubClient:
    def __init__(
        self,
        token,
        repo,
        http=None,
        sleep=time.sleep,
        max_tries=3,
        base_url=API_URL,
    ):
        if token is None or token == "":
            raise GitHubError("no token")
        if repo.count("/") != 1:
            raise GitHubError("repo must look like owner/name")
        self.token = token
        self.repo = repo
        self.sleep = sleep
        self.max_tries = max_tries
        self.base_url = base_url
        self.http = http
        if self.http is None:
            self.http = httpx.Client(timeout=20.0)

    def close(self):
        self.http.close()

    def find_comment(self, pr_number, author=BOT_LOGIN):
        path = "/repos/" + self.repo + "/issues/" + str(pr_number) + "/comments"
        for page in range(1, MAX_PAGES + 1):
            params = {"per_page": PAGE_SIZE, "page": page}
            items = self.request("GET", path, params=params)
            for item in items:
                if is_ours(item, author):
                    return item["id"]
            if len(items) < PAGE_SIZE:
                return None
        return None

    def upsert_comment(self, pr_number, body, author=BOT_LOGIN):
        existing = self.find_comment(pr_number, author)
        if existing is not None:
            path = "/repos/" + self.repo + "/issues/comments/" + str(existing)
            self.request("PATCH", path, payload={"body": body})
            return "updated", existing
        path = "/repos/" + self.repo + "/issues/" + str(pr_number) + "/comments"
        made = self.request("POST", path, payload={"body": body})
        return "created", made["id"]

    def set_status(self, sha, state, description, target_url=None):
        path = "/repos/" + self.repo + "/statuses/" + sha
        payload = {
            "state": state,
            "description": description[:140],
            "context": STATUS_CONTEXT,
        }
        if target_url is not None:
            payload["target_url"] = target_url
        self.request("POST", path, payload=payload)

    def get_pull_request(self, pr_number):
        path = "/repos/" + self.repo + "/pulls/" + str(pr_number)
        return self.request("GET", path)

    def list_pull_request_files(self, pr_number):
        path = "/repos/" + self.repo + "/pulls/" + str(pr_number) + "/files"
        files = []
        for page in range(1, MAX_FILE_PAGES + 1):
            params = {"per_page": PAGE_SIZE, "page": page}
            items = self.request("GET", path, params=params)
            files.extend(items)
            if len(items) < PAGE_SIZE:
                break
        return files

    def request(self, method, path, payload=None, params=None):
        headers = self.headers()
        url = self.base_url + path
        last = None
        for attempt in range(self.max_tries):
            if attempt > 0:
                self.sleep(wait_time(last, attempt))
            try:
                response = self.http.request(
                    method, url, headers=headers, json=payload, params=params
                )
            except httpx.TransportError as error:
                last = GitHubError("network error: " + type(error).__name__)
                continue
            if response.status_code in RETRY_CODES:
                last = GitHubError(
                    "GitHub answered " + str(response.status_code),
                    response.status_code,
                )
                last.retry_after = response.headers.get("retry-after")
                continue
            if response.status_code >= 400:
                raise GitHubError(
                    describe(response, method, path), response.status_code
                )
            return response.json()
        raise last

    def headers(self):
        return {
            "Authorization": "Bearer " + self.token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }


def is_ours(item, author):
    body = item.get("body")
    if body is None or MARKER not in body:
        return False
    if author is None:
        return True
    user = item.get("user") or {}
    return user.get("login") == author


def wait_time(error, attempt):
    delay = 2 ** (attempt - 1)
    header = getattr(error, "retry_after", None)
    if header is not None and header.isdigit():
        delay = int(header)
    if delay > MAX_WAIT_SECONDS:
        return MAX_WAIT_SECONDS
    return delay


def describe(response, method, path):
    text = method + " " + path + " answered " + str(response.status_code)
    try:
        message = response.json().get("message")
    except ValueError:
        message = None
    if isinstance(message, str):
        text = text + ": " + message[:200]
    return text
