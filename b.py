import requests

def test_http(ip, port):
    url = f"http://{ip}:{port}/"
    try:
        resp = requests.get(url, timeout=5)
        print(f"HTTP GET {url} status: {resp.status_code}")
        print(f"Response body: {resp.text[:200]}")  # 顯示前200字
    except Exception as e:
        print(f"Failed to connect to {url}: {e}")

if __name__ == "__main__":
    ip = "10.52.52.111"      # 改成你要測試的 IP
    port = 30007             # 改成你要測試的 Port (HTTP Port)
    test_http(ip, port)
