import socket
import threading
import time

import uvicorn


class LiveServer:
    def __init__(self, app):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        config = uvicorn.Config(app, log_level="error")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(
            target=self.server.run, kwargs={"sockets": [self.sock]}, daemon=True
        )

    def start(self):
        self.thread.start()
        deadline = time.monotonic() + 10
        while not self.server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("server did not start")
            time.sleep(0.02)

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=10)
        self.sock.close()

    @property
    def url(self):
        return "http://127.0.0.1:" + str(self.port)


def break_refunds(app):
    @app.middleware("http")
    async def fail_refunds(request, call_next):
        response = await call_next(request)
        if request.url.path.endswith("/refund") and response.status_code == 200:
            from starlette.responses import JSONResponse

            return JSONResponse({"detail": "refund disabled"}, status_code=500)
        return response
