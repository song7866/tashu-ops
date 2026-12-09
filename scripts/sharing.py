"""Start a temporary tunnel to this project's local server.

Email restrictions are the default; public sharing requires explicit --public.
Addresses are not written to files. The local server is not started or stopped.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from backend.paths import ROOT
ORIGIN = "http://127.0.0.1:8766"
ORIGIN_HOST = "localhost:8766"
MAX_EMAILS = 20
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+\Z")
TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com\b", re.I)


class ShareError(Exception):
    pass


def parse_emails(values):
    addresses, seen = [], set()
    for value in values:
        for address in re.split(r"[\s,;]+", value.strip()):
            if not address:
                continue
            if (len(address) > 254 or len(address.split("@", 1)[0]) > 64 or
                    "*" in address or not EMAIL.fullmatch(address)):
                raise ShareError("허용할 이메일 주소 형식을 확인하세요. 와일드카드는 사용할 수 없습니다.")
            local = address.split("@", 1)[0]
            if local.startswith(".") or local.endswith(".") or ".." in local:
                raise ShareError("허용할 이메일 주소 형식을 확인하세요.")
            key = address.lower()
            if key not in seen:
                addresses.append(address)
                seen.add(key)
    if not addresses:
        raise ShareError("이메일 인증 공유에는 허용할 이메일이 필요합니다. 공개 공유는 --public을 사용하세요.")
    if len(addresses) > MAX_EMAILS:
        raise ShareError(f"한 번에 최대 {MAX_EMAILS}개 이메일까지 허용합니다.")
    return addresses


def find_binary(explicit=None):
    if explicit:
        candidate = Path(explicit).expanduser().resolve()
    elif (ROOT / ".tools/cloudflared").is_file():
        candidate = ROOT / ".tools/cloudflared"
    else:
        installed = shutil.which("cloudflared")
        if not installed:
            raise ShareError("cloudflared가 없습니다. 공유 도구 설치 후 다시 실행하세요.")
        candidate = Path(installed)
    if not candidate.is_file() or not os.access(candidate, os.X_OK):
        raise ShareError("cloudflared 실행 파일을 확인하세요.")
    return str(candidate)


def check_capabilities(binary, *, require_email=True):
    try:
        result = subprocess.run([binary, "tunnel", "--help"], capture_output=True,
                                text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ShareError("cloudflared 실행을 확인할 수 없습니다.") from error
    help_text = result.stdout + result.stderr
    if result.returncode:
        raise ShareError("cloudflared 실행을 확인할 수 없습니다.")
    if require_email and "--allowed-mail" not in help_text:
        raise ShareError("이 cloudflared는 이메일 제한을 지원하지 않습니다. 최신 버전으로 업데이트하세요.")
    if "--http-host-header" not in help_text:
        raise ShareError("로컬 서버의 Host 설정을 지원하는 cloudflared가 필요합니다.")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check_server():
    opener = build_opener(NoRedirect())
    try:
        request = Request(ORIGIN + "/api/health", headers={"Host": ORIGIN_HOST})
        with opener.open(request, timeout=5) as response:
            if response.status != 200:
                raise ShareError("로컬 관제 서버 응답을 확인하세요.")
            body = response.read(65537)
        if len(body) > 65536:
            raise ShareError("로컬 관제 서버 응답 형식이 다릅니다.")
        health = json.loads(body)
    except (OSError, URLError, HTTPError, ValueError) as error:
        raise ShareError("먼저 start.command로 로컬 관제 서버를 실행하세요.") from error
    if (not isinstance(health, dict) or health.get("status") != "ok" or
            health.get("modelEndpoint") != "/api/predictions" or
            not isinstance(health.get("version"), str) or
            health.get("keyConfigured") is not True):
        raise ShareError("타슈 관제 서버와 API 키 준비 상태를 확인하세요.")
    return health


def build_command(binary, emails, *, public=False):
    if public and emails:
        raise ShareError("공개 공유와 이메일 인증을 동시에 선택할 수 없습니다.")
    addresses = [] if public else parse_emails(emails)
    command = [str(binary), "tunnel", "--url", ORIGIN,
               "--http-host-header", ORIGIN_HOST]
    for address in addresses:
        command.extend(["--allowed-mail", address])
    return command


def redact(line, emails):
    for address in emails:
        line = re.sub(re.escape(address), "[허용된 이메일]", line, flags=re.I)
    return line


def stop_owned(process):
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=5)
    except ProcessLookupError:
        pass
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()


def run_tunnel(command, emails, *, public=False):
    process = None
    handlers = {}
    def interrupt(signum, frame):
        raise KeyboardInterrupt
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            handlers[sig] = signal.signal(sig, interrupt)
        process = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, bufsize=1, start_new_session=True)
        if public:
            print("링크를 가진 누구나 접속할 수 있는 임시 공유를 연결합니다.", flush=True)
        else:
            print(f"이메일 {len(emails)}개만 허용하는 임시 공유를 연결합니다.", flush=True)
        print("이 창을 열어두세요. Ctrl+C를 누르면 공유만 종료됩니다.", flush=True)
        shown = set()
        for line in process.stdout:
            for url in TUNNEL_URL.findall(line):
                if url not in shown:
                    shown.add(url)
                    print(f"공유 주소: {url}", flush=True)
                    if not public:
                        print("허용된 이메일로 인증한 뒤 접속하세요.", flush=True)
            if re.search(r"\b(ERR|WRN|error|warning)\b", line, re.I):
                print(redact(line.rstrip(), emails), flush=True)
        code = process.wait()
        if code:
            raise ShareError(f"임시 공유 연결이 종료됐습니다. 종료 코드: {code}")
        return 0
    except KeyboardInterrupt:
        print("\n임시 공유를 종료합니다. 로컬 관제 서버는 계속 실행됩니다.", flush=True)
        return 0
    except OSError as error:
        raise ShareError("임시 공유 도구를 실행할 수 없습니다.") from error
    finally:
        if process is not None:
            stop_owned(process)
            if process.stdout is not None:
                process.stdout.close()
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description="타슈 임시 공유. 기본은 이메일 인증, --public은 공개 링크입니다.")
    access = parser.add_mutually_exclusive_group()
    access.add_argument("--email", action="append", default=[],
                        help="허용 이메일. 반복하거나 쉼표로 구분할 수 있습니다.")
    access.add_argument("--public", action="store_true", help="이메일 인증 없이 링크로 접속을 허용합니다.")
    parser.add_argument("--cloudflared", help="cloudflared 실행 파일 경로")
    parser.add_argument("--check", action="store_true", help="준비 상태만 검사하고 공유는 열지 않습니다.")
    args = parser.parse_args(argv)
    try:
        values = args.email
        if not args.public and not args.check and not values and sys.stdin.isatty():
            values = [input("허용할 본인·친구 이메일 (쉼표로 구분): ")]
        emails = parse_emails(values) if values or (not args.public and not args.check) else []
        binary = find_binary(args.cloudflared)
        check_capabilities(binary, require_email=not args.public)
        check_server()
        if args.check:
            mode = "공개 공유" if args.public else "이메일 인증 공유"
            print(f"검사 완료: {mode} 도구·로컬 서버·Host 설정이 준비됐습니다. 공유는 열지 않았습니다.")
            return 0
        command = build_command(binary, emails, public=args.public)
        return run_tunnel(command, emails, public=args.public)
    except (EOFError, KeyboardInterrupt):
        print("\n공유를 취소했습니다. 공유 주소를 열지 않았습니다.", file=sys.stderr)
        return 130
    except ShareError as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
