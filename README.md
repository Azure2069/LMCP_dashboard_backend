# LMCP Ground Station API

Local FastAPI backend for the LMCP ground-station interface. It exposes serial-port controls, streams board events over WebSocket, and reports network health state.

## Requirements

- Python 3.10 or newer
- A supported LMCP board and USB serial connection for hardware features

## Set up the environment

From this directory (`dashboard_backend`), create and activate a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install 'fastapi>=0.115,<1.0' 'pyserial>=3.5,<4.0' 'uvicorn[standard]>=0.30,<1.0'
```

If `.venv` already exists, just activate it and skip the creation and install steps.

## Run the API

The source uses package-relative imports. From the parent directory (`drone_tech`), start it with:

```bash
dashboard_backend/.venv/bin/python -m uvicorn dashboard_backend.main:app --host 127.0.0.1 --port 8000
```

Alternatively, while in `dashboard_backend`, run:

```bash
cd ..
source dashboard_backend/.venv/bin/activate
python -m uvicorn dashboard_backend.main:app --host 127.0.0.1 --port 8000
```

The API listens at <http://127.0.0.1:8000>. Interactive API documentation is available at <http://127.0.0.1:8000/docs>.

## API endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Check that the API is running |
| `GET` | `/api/serial/ports` | List available serial ports |
| `GET` | `/api/serial/status` | Read serial and LMCP attachment status |
| `POST` | `/api/serial/connect` | Connect to a selected port (`{"port":"/dev/cu..."}`) |
| `DELETE` | `/api/serial/connect` | Disconnect the active serial port |
| `GET` | `/api/network/state` | Read the latest network health state |
| WebSocket | `/api/serial/events` | Receive board events and periodic state updates |

The serial link uses 115200 baud. A board is not required to start the API, though serial and network data will be unavailable until a suitable port is connected.
