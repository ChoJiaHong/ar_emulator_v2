import grpc
import gesture_pb2
import gesture_pb2_grpc
import base64
import json
service_ip = "172.22.9.141"
service_port = 30501
service_url = f"{service_ip}:{service_port}"
def run():
    # 建立 gRPC channel（請確認 port 與 server settings.gRPC_port 一致）
    channel = grpc.insecure_channel(service_url)  # 若 server 在遠端請改 IP
    stub = gesture_pb2_grpc.GestureRecognitionStub(channel)

    # 載入圖片並轉為 base64
    with open('your_image.jpg', 'rb') as f:
        image_bytes = f.read()
        image_base64 = base64.b64encode(image_bytes)

    # 構造 Request
    request = gesture_pb2.RecognitionRequest(image=image_base64)

    # 發送請求
    try:
        response = stub.Recognition(request)

        print(f"Frame index: {response.frame_index}")
        print(f"Timestamp: {response.timestamp}")

        # 解析回傳的 action JSON
        try:
            action = json.loads(response.action)
            print("Detected Actions:")
            for hand, act in action.items():
                print(f"  - {hand}: {act}")
        except json.JSONDecodeError:
            print(f"無法解析 action JSON：{response.action}")

    except grpc.RpcError as e:
        print(f"gRPC 錯誤：{e.code()} - {e.details()}")

if __name__ == "__main__":
    run()
