import asyncio
import websockets
import traceback

async def test_connect(uri):
    try:
        async with websockets.connect(uri) as websocket:
            print(f"Successfully connected to {uri}")
    except Exception as e:
        print(f"Failed to connect: {e}")
        traceback.print_exc()

if __name__ == "__main__":
    uri = "ws://10.244.0.17:50051/"  # 請確定這是你要測試的地址
    asyncio.run(test_connect(uri))
