import asyncio
import logging
import os
import struct
import sys
import threading
import time
import requests
import websockets
#import cv2

#send photo to server
async def send_messages(websocket):
    global SendFPS

    #vc = cv2.VideoCapture(0)
    #vc.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
    #vc.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    idx = 0
    next_send_time = time.time()
    while True:
        #cv2.destroyAllWindows()
        try:
            webcamimg = image_byte
            '''if vc.isOpened():
                rval, frame = vc.read()
                if rval:
                    #cv2.imwrite(f"{idx}.jpg", frame)
                    #cv2.imshow("webcam", frame)
                    ret, buffer = cv2.imencode('.jpg', frame)
                    if ret:
                        webcamimg = bytearray(buffer)'''
            message = webcamimg + struct.pack('I', idx)
            await websocket.send(message)
            idx += 1
            SendFPS += 1
            #1 / freq - time already used
            next_send_time += 1 / sending_freq
            sleep_time = sleep_time = next_send_time - time.time()
            if sleep_time > 0:
                #print(f"one interval = {1 / sending_freq}")
                #print(f"sleep time = {sleep_time}")
                await asyncio.sleep(sleep_time)
        except websockets.exceptions.ConnectionClosed:
            print("Connection closed by server.")
            break

#receive result from server
async def receive_messages(websocket):
    global RecvFPS
    global Agent_IP
    global Agent_Port
    global Agent_Websocket_Port
    global reconnect
    while True:
        try:
            response = await websocket.recv()
            if type(response) != str:
                response = response.decode('utf-8')
            RecvFPS += 1
            #print(f"Received: {response}")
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

#start connection
async def websocket_client(ip, port):
    uri = f"ws://{ip}:{port}"
    async with websockets.connect(uri) as websocket:
        print("Connected to the server")
        logging.info(f"Connected to ws://{ip}:{port}")

        send_task = asyncio.create_task(send_messages(websocket))
        receive_task = asyncio.create_task(receive_messages(websocket))

        await asyncio.gather(send_task, receive_task)

def countFPS():
    global SendFPS
    global RecvFPS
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
            await websocket_client(Agent_Manager_IP, Agent_Manager_Websocket_port)
        else:
            reconnect = False
            logging.info(f"Try to Connect to ws://{Agent_IP}:{Agent_Websocket_Port}")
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

    #read image to byte array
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


    #run websocket client
    asyncio.run(main())
