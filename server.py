"""
Chess WebSocket relay server — handles chat, givka, draw/undo requests, timers.
"""
import logging
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("chess")

app = FastAPI(title="Chess Server")
app.add_middleware(CORSMiddleware, allow_origins=["*"],
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

rooms: dict = {}

async def safe_send(ws, data: dict):
    try:
        await ws.send_json(data)
    except Exception:
        pass

@app.get("/")
def healthcheck():
    return {"status": "ok", "rooms": len(rooms)}

@app.websocket("/ws/{room_id}")
async def ws_endpoint(websocket: WebSocket, room_id: str):
    await websocket.accept()

    if room_id not in rooms:
        rooms[room_id] = {"white": None, "black": None, "chat": [], "timer_minutes": 0}

    room = rooms[room_id]

    if room["white"] is None:
        room["white"] = websocket
        my_color = "white"
    elif room["black"] is None:
        room["black"] = websocket
        my_color = "black"
    else:
        await safe_send(websocket, {"type": "error", "message": "Room is full"})
        await websocket.close()
        return

    log.info(f"Room {room_id}: {my_color} connected")
    await safe_send(websocket, {"type": "welcome", "color": my_color})
    if room["chat"]:
        await safe_send(websocket, {"type": "chat_history", "messages": room["chat"]})
    await safe_send(websocket, {"type": "timer_config", "minutes": room["timer_minutes"]})

    if room["white"] and room["black"]:
        for ws in (room["white"], room["black"]):
            await safe_send(ws, {"type": "start"})
            await safe_send(ws, {"type": "timer_config", "minutes": room["timer_minutes"]})
        log.info(f"Room {room_id}: game started (timer={room['timer_minutes']}m)")

    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type", "")
            opponent = room["black"] if my_color == "white" else room["white"]

            if msg_type in ("move", "reset", "timeout"):
                if opponent:
                    await safe_send(opponent, data)

            elif msg_type == "timer_config":
                room["timer_minutes"] = int(data.get("minutes", 0))

            elif msg_type == "chat":
                text = str(data.get("text", ""))[:200]
                entry = {"color": my_color, "text": text}
                room["chat"].append(entry)
                room["chat"] = room["chat"][-10:]
                if opponent:
                    await safe_send(opponent, {"type": "chat", "color": my_color, "text": text})

            elif msg_type == "givka":
                if opponent:
                    await safe_send(opponent, {"type": "givka", "emoji": data.get("emoji", "👏")})

            elif msg_type in ("draw_request", "draw_response", "undo_request", "undo_response"):
                if opponent:
                    await safe_send(opponent, data)

            elif msg_type == "resign":
                if opponent:
                    await safe_send(opponent, {"type": "resign", "color": my_color})

            elif msg_type == "ping":
                pass

    except (WebSocketDisconnect, Exception) as e:
        log.info(f"Room {room_id}: {my_color} disconnected ({type(e).__name__})")

    finally:
        room[my_color] = None
        opponent = room["black"] if my_color == "white" else room["white"]
        if opponent:
            await safe_send(opponent, {"type": "opponent_left"})
        if room["white"] is None and room["black"] is None:
            rooms.pop(room_id, None)
            log.info(f"Room {room_id}: removed")