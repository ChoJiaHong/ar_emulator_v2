import asyncio
import websockets

async def test_ws():
    uri = "ws://172.22.9.249:50054"
    async with websockets.connect(uri) as websocket:
        print(f"✅ 連接成功 -> {uri}")

        # 傳一段訊息（若後端需要訊息處理）
        test_message = b"hello_server"
        await websocket.send(test_message)
        print(f"> 已傳送訊息: {test_message}")

        # 接收訊息
        response = await websocket.recv()
        print(f"< 接收訊息: {response}")

if __name__ == "__main__":
    asyncio.run(test_ws())
