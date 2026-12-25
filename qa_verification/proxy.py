"""可切換失敗模式的 HTTPS CONNECT 代理，用來模擬 Open-Meteo 不可用。

- 正常：純 TCP 隧道轉發
- 失敗：/tmp/verify/fail.flag 存在時，對所有 CONNECT 回 502

用法：python proxy.py 8899
"""
import os
import socket
import sys
import threading

FAIL_FLAG = "/tmp/verify/fail.flag"
COUNT_FILE = "/tmp/verify/connect_count.txt"


def bump():
    with open(COUNT_FILE, "a") as fh:
        fh.write("1\n")


def pump(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for sock in (src, dst):
            try:
                sock.close()
            except OSError:
                pass


def handle(client):
    try:
        client.settimeout(10)
        raw = b""
        while b"\r\n\r\n" not in raw:
            chunk = client.recv(4096)
            if not chunk:
                client.close()
                return
            raw += chunk
        head = raw.split(b"\r\n", 1)[0].decode("latin-1", "replace")
        bump()  # 統計所有 CONNECT 嘗試（含失敗模式），用於冷卻驗證
        if os.path.exists(FAIL_FLAG):
            client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            client.close()
            return
        parts = head.split()
        if len(parts) < 2 or parts[0] != "CONNECT":
            client.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
            client.close()
            return
        target = parts[1]
        host, _, port = target.rpartition(":")
        upstream_proxy = os.environ.get("UPSTREAM_PROXY")
        if upstream_proxy:
            # 沙箱只允許透過既有代理出網，這裡改為鏈式轉發
            uhost, _, uport = upstream_proxy.replace("http://", "").rpartition(":")
            upstream = socket.create_connection((uhost, int(uport)), timeout=15)
            upstream.sendall(
                f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode()
            )
            reply = b""
            while b"\r\n\r\n" not in reply:
                chunk = upstream.recv(4096)
                if not chunk:
                    break
                reply += chunk
            if b"200" not in reply.split(b"\r\n")[0]:
                client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
                upstream.close()
                client.close()
                return
        else:
            upstream = socket.create_connection((host, int(port)), timeout=10)
        upstream.settimeout(None)
        client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        if not upstream_proxy:
            bump()
        threading.Thread(target=pump, args=(client, upstream), daemon=True).start()
        threading.Thread(target=pump, args=(upstream, client), daemon=True).start()
    except OSError:
        try:
            client.close()
        except OSError:
            pass


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8899
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", port))
    server.listen(100)
    print(f"proxy listening on {port}", flush=True)
    while True:
        client, _ = server.accept()
        threading.Thread(target=handle, args=(client,), daemon=True).start()


if __name__ == "__main__":
    main()
