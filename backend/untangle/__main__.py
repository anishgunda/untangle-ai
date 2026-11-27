import argparse
import asyncio
import sys

import uvicorn


def main():
    parser = argparse.ArgumentParser(description="Run the Untangle AI API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--proxy-allow-ips", default="127.0.0.1",
                        help="Trusted proxy addresses, including for the demo request throttle.")
    args = parser.parse_args()
    config = uvicorn.Config("untangle.main:app", host=args.host, port=args.port, forwarded_allow_ips=args.proxy_allow_ips)
    server = uvicorn.Server(config)
    if sys.platform == "win32":
        asyncio.run(server.serve(), loop_factory=asyncio.SelectorEventLoop)
    else:
        server.run()


if __name__ == "__main__":
    main()
