import asyncio
import logging
import os
import struct
import sys
import threading
import time
import requests
import websockets

MAX_RETRIES = 10
RETRY_BASE_DELAY = 3  # seconds

# send photo to server
async def send_messages(websocket):
    global SendFPS
    idx = 0
    next_send_time = time.time()
    while True:
        try:
            webcamimg = image_byte
            message = webcamimg + struct.pack('I', idx)
            await websocket.send(message)
            idx += 1
            SendFPS += 1
            next_send_time += 1 / sending_freq
            sleep_time = next_send_time - time.time()
            if sleep_time > 0:
                await asyncio.sleep(sleep_time)
        except websockets.exceptions.ConnectionClosed:
            print("Connection closed by server.")
            break

# receive result from server
async def receive_messages(websocket):
    global RecvFPS, Agent_IP, Agent_Port, Agent_Websocket_Port, reconnect
    while True:
        try:
            response = await websocket.recv()
            if type(response) != str:
                response = response.decode('utf-8')
            RecvFPS += 1
            print(f"responde:{response}")
            result = response.split(' ')
            if len(result) == 3 and len(result[0]) > 3:
                print(response)
                Agent_IP = result[0]
                Agent_Port = result[1]
                Agent_Websocket_Port = result[2]
                logging.info(f"Receive new Agent, IP: {Agent_IP}, Port: {Agent_Port}, WebsocketPort: {Agent_Websocket_Port}")
                reconnect = True
                await websocket.close()
                break
        except websockets.exceptions.ConnectionClosed:
            print("Connection closed by server.")
            break

# start connection with retry
async def websocket_client(ip, port):
    await asyncio.sleep(1)  # Wait briefly before attempting connection
    uri = f"ws://{ip}:{port}"
    retry_count = 0
    while retry_count < MAX_RETRIES:
        try:
            async with websockets.connect(uri) as websocket:
                await asyncio.sleep(1)  # Delay after connection to allow server to stabilize
                print("Connected to the server")
                logging.info(f"Connected to ws://{ip}:{port}")
                send_task = asyncio.create_task(send_messages(websocket))
                receive_task = asyncio.create_task(receive_messages(websocket))
                try:
                    await asyncio.gather(send_task, receive_task)
                except Exception as e:
                    logging.error(f"WebSocket communication error: {e}")
                    print(f"WebSocket communication error: {e}")
                return
        except Exception as e:
            retry_delay = RETRY_BASE_DELAY * (retry_count + 1)
            logging.error(f"Connection failed to ws://{ip}:{port}, reason: {e}. Retrying in {retry_delay} seconds...")
            print(f"Connection failed to ws://{ip}:{port}, reason: {e}. Retrying in {retry_delay} seconds...")
            await asyncio.sleep(retry_delay)
            retry_count += 1
    logging.critical(f"Max retries reached. Failed to connect to ws://{ip}:{port}")
    print(f"Max retries reached. Failed to connect to ws://{ip}:{port}")

def countFPS():
    global SendFPS, RecvFPS
    while True:
        print(f"Sending FPS = {SendFPS}, Receiving FPS = {RecvFPS}")
        logging.info(f"Sending FPS = {SendFPS}, Receiving FPS = {RecvFPS}")
        SendFPS = 0
        RecvFPS = 0
        time.sleep(1)

async def main():
    global reconnect
    t = threading.Thread(target=countFPS)
    t.daemon = True
    t.start()
    while True:
        if not reconnect:
            logging.info(f"Try to Connect to ws://{Agent_Manager_IP}:{Agent_Manager_Websocket_port}")
            print(f"Try to Connect to ws://{Agent_Manager_IP}:{Agent_Manager_Websocket_port}")
            await websocket_client(Agent_Manager_IP, Agent_Manager_Websocket_port)
        else:
            reconnect = False
            logging.info(f"Try to Connect to ws://{Agent_IP}:{Agent_Websocket_Port}")
            print(f"reocnnect:{reconnect}，Try to Connect to ws://{Agent_IP}:{Agent_Websocket_Port}")
            await websocket_client(Agent_IP, Agent_Websocket_Port)

if __name__ == '__main__':
    number = sys.argv[1]

    Agent_Manager_IP = "10.52.52.111"
    Agent_Manager_Port = 30007
    Agent_Manager_Websocket_port = 30008

    Agent_IP = ""
    Agent_Port = 0
    Agent_Websocket_Port = 0

    reconnect = False

    target_width = 1280
    target_height = 720

    # read image to byte array
    with open("1280hand.jpg", "rb") as image:
        f = image.read()
        image_byte = bytearray(f)

    sending_freq = 15

    SendFPS = 0
    RecvFPS = 0

    log_dir = "logs"
    if not os.path.exists(log_dir):
        os.makedirs(log_dir)

    logging.basicConfig(filename=os.path.join(log_dir, f"AR_simulator_{number}.log"),
                        format='%(asctime)s %(levelname)s: %(message)s',
                        level=logging.INFO)

    asyncio.run(main())
