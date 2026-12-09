#!/usr/bin/env python3
"""Local Tashu API proxy with an explicit static-file allowlist."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs, unquote
from ipaddress import ip_address
import argparse
import json
import mimetypes
from threading import Thread
from .api_client import APIError, StationDailyLimitError, stations, route, read_key
from .paths import FRONTEND_ROOT

PUBLIC = {'index.html','app.js','styles.css','live.css','themes.css','planner.js','map-adapter.js','assessment.js','workflow.js',
          'assets/favicon.svg','assets/rag-evaluation.json','assets/model-evaluation.json',
          'assets/leaflet/leaflet.js','assets/leaflet/leaflet.css','assets/leaflet/LICENSE'}


def station_display():
    """Let the dashboard read the archive while the provider is quota-limited."""
    try:
        return stations()
    except StationDailyLimitError as error:
        from .model_runtime import runtime
        snapshot = runtime().history.latest_stock()
        if not snapshot:
            raise
        stamp = snapshot['receivedAt']
        rows = [{'id': row['id'], 'name': row.get('name') or row['id'], 'stock': row['parking_count'],
                 'address': row.get('address', ''), 'district': row.get('district') or '미분류',
                 'lat': row.get('lat'), 'lng': row.get('lng'), 'receivedAt': stamp}
                for row in snapshot['stations']]
        return {'dataMode': 'snapshot', 'source': 'Tashu stock archive', 'receivedAt': stamp,
                'count': len(rows), 'stations': rows, 'notice': str(error)}


class Handler(BaseHTTPRequestHandler):
    developer_access = False

    def log_message(self, *args):
        pass

    def send_data(self, status, body, content_type='application/json; charset=utf-8'):
        self.send_response(status)
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store' if 'json' in content_type else 'no-cache')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','strict-origin-when-cross-origin')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def json(self, status, value):
        self.send_data(status,json.dumps(value,ensure_ascii=False).encode())

    def do_HEAD(self):
        self.do_GET()

    def developer_allowed(self):
        return (self.developer_access and ip_address(self.client_address[0]).is_loopback
                and not any(name in self.headers for name in (
                    'Forwarded', 'X-Forwarded-For', 'X-Forwarded-Host', 'X-Forwarded-Proto', 'X-Real-IP')))

    def post_developer_settings(self):
        if not self.developer_allowed():
            return self.json(403, {'error':'개발자 콘솔은 SSH 포트 전달 주소에서 열어 주세요.'})
        if self.headers.get('Origin') != 'http://' + self.headers.get('Host', ''):
            return self.json(403, {'error':'개발자 콘솔과 같은 주소에서 설정을 바꿔 주세요.'})
        if self.headers.get_content_type() != 'application/json' or self.headers.get('Transfer-Encoding'):
            return self.json(415, {'error':'JSON 요청을 사용하세요.'})
        try:
            length = int(self.headers.get('Content-Length', ''))
            if not 0 < length <= 512:
                raise ValueError()
            self.connection.settimeout(7)
            payload = json.loads(self.rfile.read(length))
        except (ValueError, RecursionError):
            return self.json(400, {'error':'설정 입력을 확인하세요.'})
        except TimeoutError:
            self.close_connection = True
            return
        from .api_client import station_quota
        try:
            return self.json(200, station_quota.update(payload))
        except ValueError as error:
            return self.json(400, {'error': str(error)})
        except OSError:
            return self.json(500, {'error':'재시도 설정을 저장하지 못했습니다.'})

    def do_POST(self):
        if self.headers.get('Host','').split(':')[0] not in {'127.0.0.1','localhost'}:
            return self.json(403, {'error':'localhost only'})
        if self.headers.get('Sec-Fetch-Site') in {'cross-site', 'same-site'}:
            return self.json(403, {'error':'same-origin only'})
        path = urlsplit(self.path).path
        if path == '/api/developer/settings':
            return self.post_developer_settings()
        if path != '/api/assistant':
            return self.json(404, {'error':'Not found'})
        if self.headers.get_content_type() != 'application/json' or self.headers.get('Transfer-Encoding'):
            return self.json(415, {'error':'JSON 요청을 사용하세요.'})
        from .ops_assistant import MAX_BODY, AssistantInputError, answer_assistant, end_request, request_allowed, start_request
        try:
            length = int(self.headers.get('Content-Length', ''))
        except ValueError:
            return self.json(400, {'error':'요청 길이를 확인하세요.'})
        if not 0 < length <= MAX_BODY:
            return self.json(413, {'error':'질문 또는 작업안이 너무 깁니다.'})
        # Apache appends the connecting client's address to any existing chain.
        forwarded = self.headers.get('X-Forwarded-For', '').rsplit(',', 1)[-1].strip()
        try:
            client = str(ip_address(forwarded))
        except ValueError:
            client = self.client_address[0]
        if not request_allowed(client) or not start_request():
            return self.json(429, {'error':'요청이 몰려 있습니다. 잠시 후 다시 시도하세요.'})
        try:
            self.connection.settimeout(7)
            raw = self.rfile.read(length)
            if len(raw) != length:
                return self.json(400, {'error':'요청 내용을 끝까지 받지 못했습니다.'})
            result = answer_assistant(json.loads(raw))
            return self.json(200, result)
        except AssistantInputError as error:
            return self.json(400, {'error':str(error)})
        except (json.JSONDecodeError, UnicodeError, RecursionError):
            return self.json(400, {'error':'질문이나 작업안의 입력을 확인하세요.'})
        except TimeoutError:
            self.close_connection = True
        except Exception:
            return self.json(500, {'error':'답변을 준비하지 못했습니다.'})
        finally:
            end_request()

    def do_GET(self):
        if self.headers.get('Host','').split(':')[0] not in {'127.0.0.1','localhost'}:
            return self.json(403,{'error':'localhost only'})
        if self.headers.get('Sec-Fetch-Site') == 'cross-site':
            return self.json(403,{'error':'same-origin only'})
        url=urlsplit(self.path)
        try:
            if url.path == '/operation-guide':
                from .operation_documents import operation_guide_html
                return self.send_data(200, operation_guide_html().encode(), 'text/html; charset=utf-8')
            if url.path in {'/api/developer/status', '/api/developer/snapshots'}:
                from .developer_console import developer_status, snapshot_page
                if url.path.endswith('/status'):
                    return self.json(200, developer_status(can_edit=self.developer_allowed()))
                params = parse_qs(url.query)
                try:
                    return self.json(200, snapshot_page(params.get('kind', ['stock'])[0],
                                                        params.get('before', [None])[0]))
                except ValueError as error:
                    return self.json(400, {'error':str(error)})
            if url.path == '/api/health':
                try:
                    read_key(); configured=True
                except APIError:
                    configured=False
                return self.json(200,{'status':'ok','keyConfigured':configured,'version':'0.8','modelEndpoint':'/api/predictions'})
            if url.path == '/api/stations':
                return self.json(200,station_display())
            if url.path == '/api/predictions':
                from .model_runtime import predictions
                return self.json(200,predictions())
            if url.path == '/api/collection':
                from .model_runtime import collection_status
                return self.json(200,collection_status())
            if url.path == '/api/activity/today':
                from .model_runtime import runtime
                return self.json(200, runtime().history.today_activity())
            if url.path == '/api/weather':
                from .weather_client import current_weather
                return self.json(200,current_weather())
            if url.path == '/api/events':
                from .event_documents import search_events
                params = {name: values[0] for name, values in parse_qs(url.query, keep_blank_values=True).items()}
                try:
                    result = search_events(params)
                except ValueError as error:
                    return self.json(400, {'error': str(error)})
                return self.json(200, result)
            if url.path == '/api/routes':
                return self.json(200,route(parse_qs(url.query).get('points',[''])[0]))
        except APIError as error:
            return self.json(502,{'error':str(error)})
        except Exception:
            return self.json(500,{'error':'서버 처리 중 오류가 발생했습니다.'})
        relative=unquote(url.path).lstrip('/') or 'index.html'
        if relative not in PUBLIC:
            return self.json(404,{'error':'Not found'})
        path=FRONTEND_ROOT / relative
        try:
            body=path.read_bytes()
        except OSError:
            return self.json(404,{'error':'Not found'})
        kind=mimetypes.guess_type(path.name)[0] or 'text/plain'
        return self.send_data(200,body,kind+('; charset=utf-8' if kind.startswith('text/') or 'javascript' in kind else ''))


class DeveloperHandler(Handler):
    developer_access = True


def main():
    parser = argparse.ArgumentParser(description="Preview Tashu Control Center locally")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--developer-port", type=int, default=8767)
    args = parser.parse_args()
    if args.port == args.developer_port:
        parser.error('서비스 포트와 개발자 콘솔 포트는 서로 달라야 합니다.')
    from .model_runtime import start_collector, stop_collector
    with (ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server,
          ThreadingHTTPServer(("127.0.0.1", args.developer_port), DeveloperHandler) as developer):
        start_collector()
        thread = Thread(target=developer.serve_forever, name='tashu-developer-console', daemon=True)
        thread.start()
        print(f"Tashu UI preview: http://127.0.0.1:{args.port}", flush=True)
        print(f"Developer console: http://127.0.0.1:{args.developer_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            developer.shutdown()
            thread.join()
            stop_collector()


if __name__ == "__main__":
    main()
