import argparse
import logging
import os


def main():
    parser = argparse.ArgumentParser(prog="mediarelay")
    parser.add_argument("service", choices=["edge", "network"])
    parser.add_argument(
        "--host", default=os.environ.get("MEDIARELAY_HOST", "127.0.0.1")
    )
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("MEDIARELAY_PORT", "8080"))
    )
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("websockets").setLevel(logging.WARNING)
    os.umask(0o077)

    if args.service == "network":
        from .network import run

        run()
        return

    import uvicorn

    uvicorn.run(
        f"mediarelay.{args.service}:app",
        host=args.host,
        port=args.port,
        access_log=False,
        proxy_headers=False,
        server_header=False,
        timeout_graceful_shutdown=20,
        ws_max_size=16_384,
    )


if __name__ == "__main__":
    main()
