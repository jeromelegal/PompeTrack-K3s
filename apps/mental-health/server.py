import json
import os
import errno
import socket
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
AGENT_BACKEND_URL = os.environ.get("AGENT_BACKEND_URL", "http://agent-backend.llm-agent.svc.cluster.local:8000")
AGENT_BACKEND_API_KEY = os.environ.get("AGENT_BACKEND_API_KEY", "")
MAX_REQUEST_BYTES = 256 * 1024
LAN_HOST = os.environ.get("LAN_HOST", "0.0.0.0")
ALLOWED_HOSTS = {f"{LAN_HOST}:8000"}

def send_json(handler, status, payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.end_headers()
    handler.wfile.write(body)


def bounded_text(value, limit):
    if not isinstance(value, str):
        return ""
    return value[:limit]


def clean_questions(value):
    if not isinstance(value, list) or len(value) > 8:
        raise ValueError("Le format du carnet envoyé à l’analyse est invalide.")

    cleaned = []
    for entry in value:
        if not isinstance(entry, dict):
            continue
        question = bounded_text(entry.get("question"), 500)
        answer = bounded_text(entry.get("answer"), 12000)
        needs = entry.get("needs", [])
        if not isinstance(needs, list):
            needs = []
        clean_needs = []
        for need in needs[:20]:
            if not isinstance(need, dict):
                continue
            related = need.get("related", [])
            if not isinstance(related, list):
                related = []
            clean_needs.append({
                "title": bounded_text(need.get("title"), 200),
                "related": [bounded_text(word, 100) for word in related[:12]],
                "level": bounded_text(need.get("level"), 40),
                "reason": bounded_text(need.get("reason"), 4000),
            })
        if question and (answer.strip() or clean_needs):
            # Keep the API field names expected by agent-backend's Pydantic schema.
            cleaned.append({"question": question, "answer": answer, "needs": clean_needs})

    if not cleaned:
        raise ValueError("Ajoute une réponse ou une carte avant de lancer l’analyse.")
    return cleaned


class AppHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_POST(self):
        if self.path not in {"/api/analyze", "/api/upload-mental-health"}:
            send_json(self, 404, {"error": "Cette route n’existe pas."})
            return

        # host = self.headers.get("Host", "").lower()
        # if host not in ALLOWED_HOSTS:
        #     send_json(self, 403, {"error": "Cette requête locale n’est pas autorisée."})
        #     return

        # origin = self.headers.get("Origin")
        # if origin:
        #     parsed_origin = urlsplit(origin)
        #     if parsed_origin.scheme != "http" or parsed_origin.netloc.lower() not in ALLOWED_HOSTS:
        #         send_json(self, 403, {"error": "Cette requête locale n’est pas autorisée."})
        #         return

        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if size <= 0:
            send_json(self, 400, {"error": "La requête est vide."})
            return
        if size > MAX_REQUEST_BYTES:
            send_json(self, 413, {"error": "Le carnet est trop volumineux pour être analysé en une fois."})
            return

        if self.path == "/api/upload-mental-health":
            try:
                payload = json.loads(self.rfile.read(size))
                if not isinstance(payload, dict) or not isinstance(payload.get("questions"), list):
                    raise ValueError("Le JSON doit contenir une liste de questions.")
            except (json.JSONDecodeError, UnicodeDecodeError):
                send_json(self, 400, {"error": "Le contenu reçu n’est pas un JSON valide."})
                return
            except ValueError as error:
                send_json(self, 400, {"error": str(error)})
                return

            try:
                import requests
                from libs.get_medplum_token import TokenError
                from libs.minio_requests import upload_mental_health_json

                response = upload_mental_health_json(payload)
                try:
                    result = response.json()
                except ValueError:
                    result = {"message": response.text[:1000]}
                send_json(self, 200, {"ok": True, "result": result})
            except requests.RequestException as error:
                response = getattr(error, "response", None)
                detail = ""
                if response is not None:
                    try:
                        body = response.json()
                        detail = body.get("detail") or body.get("error") or ""
                    except ValueError:
                        detail = response.text[:500]
                message = detail or ("Erreur réseau lors de l’envoi à l’ingestion." if response is None else f"L’ingestion a répondu HTTP {response.status_code}.")
                send_json(self, 502, {"error": str(message)})
            except (TokenError, ValueError) as error:
                send_json(self, 502, {"error": str(error)})
            except Exception:
                send_json(self, 502, {"error": "L’envoi à l’ingestion a échoué. Vérifie la configuration du service et réessaie."})
            return

        try:
            payload = json.loads(self.rfile.read(size))
            questions = clean_questions(payload.get("questions") if isinstance(payload, dict) else None)
        except (json.JSONDecodeError, UnicodeDecodeError):
            send_json(self, 400, {"error": "Le contenu reçu n’est pas un JSON valide."})
            return
        except ValueError as error:
            send_json(self, 400, {"error": str(error)})
            return

        backend_body = json.dumps({"questions": questions}, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if AGENT_BACKEND_API_KEY:
            headers["Authorization"] = f"Bearer {AGENT_BACKEND_API_KEY}"
        request = Request(
            f"{AGENT_BACKEND_URL.rstrip('/')}/api/v1/mental-health/analyze",
            data=backend_body,
            headers=headers,
            method="POST",
        )

        try:
            with urlopen(request, timeout=240) as response:
                backend_result = json.loads(response.read())
            analysis = backend_result.get("analysis", "")
            if not isinstance(analysis, str) or not analysis.strip():
                send_json(self, 502, {"error": "Ollama n’a pas renvoyé de texte d’analyse."})
                return
            send_json(self, 200, {"analysis": analysis.strip(), "model": backend_result.get("model", "")})
        except HTTPError as error:
            try:
                error_payload = json.loads(error.read())
                detail = error_payload.get("detail", "")
                if isinstance(detail, list):
                    detail = "Le carnet envoyé n’a pas le format attendu."
            except (json.JSONDecodeError, AttributeError):
                detail = ""
            message = detail or f"Le service d’analyse a renvoyé une erreur (HTTP {error.code}). Réessaie dans un instant."
            send_json(self, 502, {"error": message})
        except (URLError, socket.timeout, TimeoutError):
            send_json(self, 503, {"error": "Impossible de joindre agent-backend. Vérifie sa disponibilité et la configuration réseau."})
        except (json.JSONDecodeError, OSError):
            send_json(self, 502, {"error": "La réponse d’Ollama n’a pas pu être lue. Réessaie dans un instant."})


if __name__ == "__main__":
    try:
        server = ThreadingHTTPServer((LAN_HOST, 8000), AppHandler)
    except OSError as error:
        if error.errno == errno.EADDRINUSE:
            print(
                "Le port 8000 est déjà utilisé. Une autre instance du serveur, "
                "ou un autre serveur local, est peut-être déjà lancé. "
                "Arrête-le avec Ctrl+C dans son terminal, puis relance python3 server.py."
            )
            raise SystemExit(1) from None
        raise

    print(f"Repères est disponible sur http://{LAN_HOST}:8000 (Ctrl+C pour arrêter).")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt du serveur local.")
    finally:
        server.server_close()
