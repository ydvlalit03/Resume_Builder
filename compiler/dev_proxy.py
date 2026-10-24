"""Dev-only TCP forwarder: host 127.0.0.1:8080 -> compiler:8080 on the internal network.

The compiler sits on an internal-only Docker network with no published ports, so an API
running on the host (uvicorn) cannot reach it. This proxy is the only container on both
networks and only forwards inbound connections; the compiler itself still has no route
out. Production (T4.6) puts the API on compiler_net directly and does not run this.

    docker compose --profile dev up -d compiler-proxy
"""

import asyncio
import os

LISTEN_PORT = int(os.environ.get("LISTEN_PORT", "8080"))
TARGET_HOST = os.environ.get("TARGET_HOST", "compiler")
TARGET_PORT = int(os.environ.get("TARGET_PORT", "8080"))


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except ConnectionError:
        pass
    finally:
        writer.close()


async def handle(client_r: asyncio.StreamReader, client_w: asyncio.StreamWriter) -> None:
    try:
        target_r, target_w = await asyncio.open_connection(TARGET_HOST, TARGET_PORT)
    except OSError:
        client_w.close()
        return
    await asyncio.gather(pipe(client_r, target_w), pipe(target_r, client_w))


async def main() -> None:
    server = await asyncio.start_server(handle, "0.0.0.0", LISTEN_PORT)
    print(f"forwarding :{LISTEN_PORT} -> {TARGET_HOST}:{TARGET_PORT}", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
