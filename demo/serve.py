#!/usr/bin/env python3
"""Serve demo HTML fixtures on http://localhost:8765/

Usage:
    python demo/serve.py

Then open any fixture in your browser, or point the agent at one of these URLs:
    http://localhost:8765/mail.html
    http://localhost:8765/food.html
    http://localhost:8765/jobs.html

Press Ctrl+C to stop.
"""
import http.server
import socketserver
import pathlib

PORT = 8765
FIXTURES_DIR = pathlib.Path(__file__).parent / "fixtures"


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    """SimpleHTTPRequestHandler that serves from the fixtures directory."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FIXTURES_DIR), **kwargs)

    def log_message(self, fmt, *args):  # silence per-request log noise
        pass


def main():
    with socketserver.TCPServer(("", PORT), _QuietHandler) as httpd:
        print(f"Demo fixture server running at http://localhost:{PORT}/")
        print(f"  http://localhost:{PORT}/mail.html  — Email inbox")
        print(f"  http://localhost:{PORT}/food.html  — Food ordering")
        print(f"  http://localhost:{PORT}/jobs.html  — Job listings")
        print("Press Ctrl+C to stop.")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nServer stopped.")


if __name__ == "__main__":
    main()
